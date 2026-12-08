from flask import Flask, render_template, g, redirect, url_for, request, session, jsonify
from flask_ckeditor import CKEditor
from datetime import datetime, timedelta
from app.routes.member import *
from app.routes.dashboard import *
from app.routes.workout_input import *
from app.routes.user import *
from app.routes.mydata import *
from app.routes.approval import *
from app.routes.setting import *
from app.routes.content import *
from app.routes.announce import *
from config import *
from app.services.line_notify import *
from app.routes.profile_edit import *
from app.routes.report import *
import ssl
import os
import gzip
from flask_talisman import Talisman
import gc
import signal
import sys
from werkzeug.serving import run_simple
from server import cleanup_pool, cleanup_connections, return_thread_connection, start_background_cleanup
from extensions import oauth, limiter, csrf
from oauth_config import OAUTH_CONFIG
import logging
import time
from werkzeug.exceptions import RequestEntityTooLarge
from functools import wraps
import threading
from app.routes.health import health
from app.utils.common import timeout

# Setup logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Create Flask app
app = Flask(__name__)

# Security - Talisman
if os.environ.get('FLASK_ENV') != 'development':
    csp = {
        'default-src': '\'self\'',
        'script-src': [
            '\'self\'',
            '\'unsafe-inline\'',
            '\'unsafe-eval\'',
            'https://cdn.jsdelivr.net',
            'https://cdn.ckeditor.com',
            'https://code.jquery.com',
            'https://fonts.googleapis.com'
        ],
        'style-src': [
            '\'self\'',
            '\'unsafe-inline\'',
            'https://cdn.jsdelivr.net',
            'https://cdn.ckeditor.com',
            'https://fonts.googleapis.com'
        ],
        'font-src': [
            '\'self\'',
            'data:',
            'https://cdn.jsdelivr.net',
            'https://fonts.gstatic.com'
        ],
        'img-src': [
            '\'self\'',
            'data:',
            'blob:',
            'https:'
        ],
        'media-src': [
            '\'self\'',
            'data:',
            'blob:',
            'https:'
        ],
        'connect-src': [
            '\'self\'',
            'https://cdn.jsdelivr.net',
            'https://cdn.ckeditor.com',
            'https://code.jquery.com',
            'https://fonts.googleapis.com',
            'https://fonts.gstatic.com'
        ]
    }
    Talisman(app, force_https=True, content_security_policy=csp)

@app.after_request
def add_security_and_performance_headers(response):
    # Performance telemetry
    if hasattr(g, 'request_start_time'):
        elapsed = time.time() - g.request_start_time
        if elapsed > slow_request_threshold:
            logger.warning(f"Slow request: {request.path} took {elapsed:.2f}s")
        response.headers['X-Response-Time'] = str(int(elapsed * 1000))

    # Baseline security headers (single consolidated hook)
    response.headers['Server'] = ''
    response.headers['X-Content-Type-Options'] = 'nosniff'
    response.headers.setdefault('X-Frame-Options', 'SAMEORIGIN')
    response.headers.setdefault('Referrer-Policy', 'strict-origin-when-cross-origin')
    response.headers.setdefault('Permissions-Policy', 'geolocation=(), microphone=(), camera=(self)')
    response.headers.setdefault('X-XSS-Protection', '0')
    if os.environ.get('FLASK_ENV') != 'development':
        response.headers.setdefault('Strict-Transport-Security', 'max-age=31536000; includeSubDomains')

    # Static asset caching vs private dynamic caching
    path_lower = (request.path or '').lower()
    if path_lower.startswith('/static/'):
        if (
            path_lower.endswith(('sw.js', '.apk', '.aab'))
            or path_lower.startswith('/static/downloads/')
        ):
            response.headers['Cache-Control'] = 'no-store, no-cache, must-revalidate, max-age=0'
        elif request.args.get('v'):
            response.headers['Cache-Control'] = 'public, max-age=31536000, immutable'
        else:
            response.headers['Cache-Control'] = 'public, max-age=604800'
    elif response.mimetype in ('text/html', 'application/json'):
        if session.get('username'):
            response.headers.setdefault('Cache-Control', 'private, no-cache, no-store, must-revalidate')
        else:
            response.headers.setdefault('Cache-Control', 'no-cache, must-revalidate')

    # Built-in Gzip compression for compressible text/JSON/SVG payloads >= 1KB
    accept_enc = request.headers.get('Accept-Encoding', '')
    if (
        'gzip' in accept_enc.lower()
        and response.status_code in (200, 201)
        and not response.direct_passthrough
        and not response.is_streamed
        and 'Content-Encoding' not in response.headers
        and response.mimetype in (
            'text/html',
            'application/json',
            'application/manifest+json',
            'text/css',
            'application/javascript',
            'text/javascript',
            'text/plain',
            'image/svg+xml',
        )
    ):
        data = response.get_data()
        if data and len(data) >= 1024:
            gz = gzip.compress(data, compresslevel=5)
            if len(gz) < len(data):
                response.set_data(gz)
                response.headers['Content-Encoding'] = 'gzip'
                response.headers['Content-Length'] = len(gz)
                response.vary.add('Accept-Encoding')

    return response

# App configuration
app.config.from_object('config')

# Initialize Extensions
oauth.init_app(app)
limiter.init_app(app)
csrf.init_app(app)

# Session Security
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE='Lax',
    SESSION_COOKIE_SECURE=True if os.environ.get('FLASK_ENV') != 'development' else False
)

# Register OAuth Providers
for name, config in OAUTH_CONFIG.items():
    oauth.register(
        name=name,
        **config
    )

ckeditor = CKEditor(app)


def _load_or_create_secret_key():
    env_key = (os.environ.get('FLASK_SECRET_KEY') or '').strip()
    if env_key:
        return env_key
    key_file = os.path.join(os.path.dirname(os.path.abspath(__file__)), '.flask_secret_key')
    try:
        if os.path.exists(key_file):
            with open(key_file, 'r', encoding='utf-8') as f:
                val = f.read().strip()
                if len(val) >= 32:
                    return val
        import secrets
        new_key = secrets.token_hex(32)
        with open(key_file, 'w', encoding='utf-8') as f:
            f.write(new_key)
        return new_key
    except OSError:
        import secrets
        return secrets.token_hex(32)


app.secret_key = _load_or_create_secret_key()
app.permanent_session_lifetime = timedelta(days=30)

# Performance configurations
app.config['MAX_CONTENT_LENGTH'] = 200 * 1024 * 1024  # 200MB limit
app.config['SEND_FILE_MAX_AGE_DEFAULT'] = 0
app.config['TEMPLATES_AUTO_RELOAD'] = True
app.jinja_env.auto_reload = True
app.config['PROPAGATE_EXCEPTIONS'] = True


# Register blueprints
app.register_blueprint(member)
app.register_blueprint(dashboard)
app.register_blueprint(workout)
app.register_blueprint(user)
app.register_blueprint(mydata)
app.register_blueprint(approval)
app.register_blueprint(setting)
app.register_blueprint(content)
app.register_blueprint(announce)
app.register_blueprint(line)
app.register_blueprint(profile_edit)
app.register_blueprint(report)
app.register_blueprint(health)
from app.services.auto_gen import auto_gen
app.register_blueprint(auto_gen)
from app.routes.notify import notify_bp
app.register_blueprint(notify_bp)
from app.routes.features import features_bp
app.register_blueprint(features_bp)
from app.routes.stories import stories_bp
app.register_blueprint(stories_bp)
from app.routes.face_studio import face_studio_bp
app.register_blueprint(face_studio_bp)
from app.routes.fitness_coach import fitness_bp
app.register_blueprint(fitness_bp)
from app.routes.nutrition import nutrition_bp
app.register_blueprint(nutrition_bp)
from app.routes.health_sync import health_sync_bp
app.register_blueprint(health_sync_bp)
from app.routes.line_bot import line_bot_bp
app.register_blueprint(line_bot_bp)
from app.routes.admin_transactions import admin_tx_bp
app.register_blueprint(admin_tx_bp)
from app.routes.v14_features import v14_bp
app.register_blueprint(v14_bp)


_USER_PIC_CACHE = {}

@app.context_processor
def inject_lang():
    lang = session.get('lang') or request.cookies.get('dt_lang') or 'th'
    if lang not in ('th', 'en'):
        lang = 'th'
    current_user_pic = ''
    uname = (session.get('username') or '').strip()
    if uname:
        now_ts = time.time()
        cached = _USER_PIC_CACHE.get(uname.lower())
        if cached and (now_ts - cached[1]) < 60:
            current_user_pic = cached[0]
        else:
            con_pic = None
            try:
                from server import get_db_connection, close_db_connection
                con_pic = get_db_connection()
                if con_pic:
                    with con_pic.cursor() as cur_pic:
                        cur_pic.execute("SELECT mem_pic FROM tb_member WHERE LOWER(mem_user) = LOWER(%s) LIMIT 1", (uname,))
                        prow = cur_pic.fetchone() or {}
                        raw_p = (prow.get('mem_pic') or '').strip()
                        if raw_p:
                            current_user_pic = raw_p if raw_p.startswith(('http://', 'https://', '/')) else '/' + raw_p.lstrip('/')
            except Exception:
                pass
            finally:
                if con_pic:
                    close_db_connection(con_pic)
            if len(_USER_PIC_CACHE) > 500:
                _USER_PIC_CACHE.clear()
            _USER_PIC_CACHE[uname.lower()] = (current_user_pic, now_ts)
    return {'current_lang': lang, 'current_user_pic': current_user_pic}


@app.route('/set_lang', methods=['POST'])
@csrf.exempt
def set_language_pref():
    data = request.get_json(silent=True) or {}
    lang = (data.get('lang') or 'th').strip().lower()
    if lang not in ('th', 'en'):
        lang = 'th'
    session['lang'] = lang
    resp = app.make_response({'status': 'success', 'lang': lang})
    resp.set_cookie('dt_lang', lang, max_age=31536000, samesite='Lax')
    return resp

try:
    from server import ensure_performance_indexes
    ensure_performance_indexes()
except Exception:
    pass

# Request tracking
request_counter = 0
slow_request_threshold = 5  # seconds



# Error handlers
@app.errorhandler(413)
@app.errorhandler(RequestEntityTooLarge)
def request_entity_too_large(error):
    if (
        request.path.startswith(('/workout_input_batch', '/api_', '/stories/', '/push_api/'))
        or request.headers.get('X-Requested-With') == 'XMLHttpRequest'
        or request.accept_mimetypes.best == 'application/json'
    ):
        return jsonify({
            'status': 'error',
            'message': 'ขนาดไฟล์รวมใหญ่เกินกำหนด (สูงสุด 200MB) กรุณาลดขนาดไฟล์หรือแบ่งอัปโหลด'
        }), 413
    return "413 Payload Too Large (Maximum size is 200MB)", 413

@app.errorhandler(404)
def not_found(error):
    return render_template('404.html'), 404

@app.errorhandler(500)
def internal_error(error):
    logger.error(f"Internal error: {error}")
    cleanup_connections()
    return "500 Internal Server Error", 500

@app.errorhandler(Exception)
def handle_exception(e):
    """Handle all unhandled exceptions while preserving HTTPException status codes (400/403/405/429)."""
    from werkzeug.exceptions import HTTPException
    if isinstance(e, HTTPException):
        return e
    logger.error(f'Unhandled exception: {e}', exc_info=True)
    return_thread_connection()
    return "Internal Server Error", 500

# Routes
@app.route("/")
def index():
    return redirect(url_for('user.Login'))


@app.route("/privacy")
def privacy_policy():
    """Public Privacy Policy page required by Google Play Console."""
    return render_template('privacy.html')


@app.route("/delete-account")
def delete_account_info():
    """Public Account & Data Deletion page required by Google Play Data Safety."""
    return render_template('delete_account.html')

@app.route("/health")
def health_check():
    """Minimal health check endpoint (no internal pool/exception disclosure)"""
    from server import check_db_health
    try:
        db_healthy = check_db_health()
        if db_healthy:
            return {'status': 'healthy'}, 200
        return {'status': 'unhealthy'}, 503
    except Exception as e:
        logger.error(f"Health check error: {e}")
        return {'status': 'unhealthy'}, 503

@app.route("/status")
def status():
    """Detailed status endpoint (Admin only)"""
    if session.get('class') != 'admin':
        return {'status': 'error', 'message': 'Forbidden'}, 403
    from server import connection_pool
    
    pool_status = connection_pool.get_pool_status() if connection_pool else {}
    
    # Collect garbage before checking memory
    gc.collect()
    
    try:
        import psutil
        process = psutil.Process()
        memory_info = {
            'rss_mb': process.memory_info().rss / 1024 / 1024,
            'percent': process.memory_percent()
        }
    except:
        memory_info = {'rss_mb': 0, 'percent': 0}
    
    return {
        'pool': pool_status,
        'memory': memory_info,
        'threads': threading.active_count(),
        'gc_stats': gc.get_stats() if hasattr(gc, 'get_stats') else []
    }

_perf_cache = {
    'health_force': {'ts': 0, 'enabled': 'off', 'date': 1},
    'pending_approvals': {'ts': 0, 'val': 0},
    'pwa_cfg': {'ts': 0, 'val': {'enabled': 'on', 'remind_days': 30, 'push_force_enabled': 'on', 'vapid_public_key': ''}},
}


def _is_api_or_static():
    p = request.path or ''
    return (
        p.startswith('/static')
        or p.startswith('/api_')
        or p.startswith('/api/')
        or p.startswith('/push_api/')
        or p.startswith('/dashboard/cheer')
        or p.startswith('/.well-known/')
        or p.startswith('/download/')
        or p.startswith('/face_share/')
    )


@app.before_request
def before_request():
    """Before each request"""
    g.request_start_time = time.time()
    g.request_id = id(request)
    g.force_health_popup = False

    if _is_api_or_static():
        return

    # Cleanup stale connections periodically without blocking with gc.collect()
    global request_counter
    request_counter += 1
    if request_counter >= 100:
        cleanup_connections()
        request_counter = 0

    # Health Data Enforcement Logic (cached tb_setting lookup for 60s)
    if (session.get('username') and
        request.endpoint and
        request.endpoint not in ['user.Login', 'health.health_input', 'health.edit_health', 'user.logoff']):
        try:
            now_ts = time.time()
            hf = _perf_cache['health_force']
            if now_ts - hf['ts'] > 60:
                from server import get_db_connection, close_db_connection
                con = get_db_connection()
                if con:
                    try:
                        with con.cursor() as cur:
                            cur.execute("SELECT set_health_force_enabled, set_health_force_date FROM tb_setting LIMIT 1")
                            result = cur.fetchone()
                            if result:
                                hf['enabled'] = result.get('set_health_force_enabled') or 'off'
                                hf['date'] = int(result.get('set_health_force_date') or 1)
                            hf['ts'] = now_ts
                    finally:
                        close_db_connection(con)

            if hf['enabled'] == 'on' and int(datetime.now().day) >= hf['date']:
                from app.utils.health_utils import check_monthly_health_data
                if not check_monthly_health_data(session['username']):
                    g.force_health_popup = True
        except Exception as e:
            logger.error(f"Health check enforcement error: {e}")


@app.context_processor
def inject_pending_approvals():
    """Inject pending approval count for admins (cached 15s, skipped on API/static)"""
    if session.get('class') != 'admin' or _is_api_or_static():
        return dict(pending_approvals=0)
    now_ts = time.time()
    cache = _perf_cache['pending_approvals']
    if now_ts - cache['ts'] <= 15:
        return dict(pending_approvals=cache['val'])
    try:
        from server import get_db_connection, close_db_connection
        con = get_db_connection()
        if con:
            try:
                with con.cursor() as cur:
                    cur.execute("SELECT COUNT(*) as count FROM tb_workout_inputdata WHERE wo_checking = 0")
                    workout_count = cur.fetchone()['count']
                    cur.execute("SELECT COUNT(*) as count FROM tb_health_data WHERE health_status = 0")
                    health_count = cur.fetchone()['count']
                    cache['val'] = workout_count + health_count
                    cache['ts'] = now_ts
            finally:
                close_db_connection(con)
            return dict(pending_approvals=cache['val'])
    except Exception as e:
        logger.error(f"Error checking pending approvals: {e}")
    return dict(pending_approvals=cache['val'])


@app.context_processor
def inject_pwa_config():
    """Inject PWA install guide & force push prompt config (cached 60s, skipped on API/static)."""
    cache = _perf_cache['pwa_cfg']
    if _is_api_or_static():
        return dict(pwa_cfg=cache['val'])
    now_ts = time.time()
    if now_ts - cache['ts'] <= 60:
        return dict(pwa_cfg=cache['val'])

    cfg = {'enabled': 'on', 'remind_days': 30, 'push_force_enabled': 'on', 'vapid_public_key': ''}
    try:
        from server import get_db_connection, close_db_connection
        from app.routes.setting import ensure_pwa_setting_columns
        from app.services.web_push import ensure_push_schema_and_keys
        con = get_db_connection()
        if con:
            try:
                ensure_pwa_setting_columns(con)
                pub_key, _ = ensure_push_schema_and_keys(con)
                cfg['vapid_public_key'] = pub_key or ''
                with con.cursor() as cur:
                    cur.execute("SELECT set_pwa_prompt_enabled, set_pwa_remind_days, set_push_force_enabled FROM tb_setting LIMIT 1")
                    row = cur.fetchone()
                    if row:
                        cfg['enabled'] = row.get('set_pwa_prompt_enabled') or 'on'
                        cfg['push_force_enabled'] = row.get('set_push_force_enabled') or 'on'
                        try:
                            cfg['remind_days'] = max(1, int(row.get('set_pwa_remind_days') or 30))
                        except (ValueError, TypeError):
                            cfg['remind_days'] = 30
                cache['val'] = cfg
                cache['ts'] = now_ts
            finally:
                close_db_connection(con)
    except Exception as e:
        logger.warning(f"PWA config lookup warning: {e}")
    return dict(pwa_cfg=cache['val'])


_apk_meta_cache = {'sig': None, 'val': None}

def _get_android_apk_meta():
    import json
    base_dir = os.path.dirname(os.path.abspath(__file__))
    twa_dir = os.path.join(base_dir, 'android-twa')
    downloads_dir = os.path.join(base_dir, 'static', 'downloads')
    manifest_path = os.path.join(twa_dir, 'twa-manifest.json')
    notes_path = os.path.join(twa_dir, 'release-notes.json')

    # Discover newest signed APK across android-twa/ and static/downloads/
    candidate_apks = []
    twa_apk = os.path.join(twa_dir, 'app-release-signed.apk')
    if os.path.isfile(twa_apk):
        candidate_apks.append((os.path.getmtime(twa_apk), twa_apk))
    if os.path.isdir(downloads_dir):
        try:
            for fname in os.listdir(downloads_dir):
                if fname.lower().endswith('.apk'):
                    fpath = os.path.join(downloads_dir, fname)
                    if os.path.isfile(fpath):
                        candidate_apks.append((os.path.getmtime(fpath), fpath))
        except OSError:
            pass
    candidate_apks.sort(key=lambda x: x[0], reverse=True)
    apk_path = candidate_apks[0][1] if candidate_apks else twa_apk

    sig = (
        os.path.getmtime(manifest_path) if os.path.exists(manifest_path) else 0,
        os.path.getmtime(notes_path) if os.path.exists(notes_path) else 0,
        tuple((p, mt) for mt, p in candidate_apks),
    )
    if _apk_meta_cache['sig'] == sig and _apk_meta_cache['val'] is not None:
        return _apk_meta_cache['val']

    version_name = '1.0.0'
    version_code = 1
    package_id = 'com.quehome.dreamteam'
    if os.path.exists(manifest_path):
        try:
            with open(manifest_path, 'r', encoding='utf-8') as f:
                m = json.load(f)
            version_name = str(m.get('appVersionName') or m.get('appVersion') or version_name)
            version_code = int(m.get('appVersionCode') or version_code)
            package_id = str(m.get('packageId') or package_id)
        except Exception as e:
            logger.warning(f"Failed to parse twa-manifest.json: {e}")

    release_notes = 'รองรับเปิดใช้งานเต็มจอแบบ Native App ล็อกการซูม และแจ้งเตือนอัปเดตอัตโนมัติ'
    release_notes_en = 'Full-screen Native Android experience with zoom lock and automatic update notifications.'
    if os.path.exists(notes_path):
        try:
            with open(notes_path, 'r', encoding='utf-8') as f:
                n = json.load(f)
            if n.get('th'):
                release_notes = str(n['th'])
            if n.get('en'):
                release_notes_en = str(n['en'])
        except Exception:
            pass

    available = os.path.isfile(apk_path)
    apk_size_mb = 0.0
    updated_at = ''
    if available:
        st = os.stat(apk_path)
        apk_size_mb = round(st.st_size / (1024 * 1024), 2)
        updated_at = datetime.fromtimestamp(st.st_mtime).strftime('%Y-%m-%d %H:%M')

    res_meta = {
        'available': available,
        'package_id': package_id,
        'version_name': version_name,
        'version_code': version_code,
        'apk_size_mb': apk_size_mb,
        'updated_at': updated_at,
        'release_notes': release_notes,
        'release_notes_en': release_notes_en,
        'download_url': '/download/android-apk',
        'apk_path': apk_path,
    }
    _apk_meta_cache['sig'] = sig
    _apk_meta_cache['val'] = res_meta
    return res_meta


_ANNOUNCE_CACHE = {'ts': 0.0, 'val': None}


def invalidate_announcement_cache():
    _ANNOUNCE_CACHE['ts'] = 0.0
    _ANNOUNCE_CACHE['val'] = None


@app.context_processor
def inject_active_announcement():
    """Inject latest active announcement (cached 30s, skipped on API/static/anon)."""
    if _is_api_or_static() or not session.get('username'):
        return dict(active_announcement=None)
    now_ts = time.time()
    if (now_ts - _ANNOUNCE_CACHE['ts']) < 30.0:
        return dict(active_announcement=_ANNOUNCE_CACHE['val'])

    ann = None
    con_ann = None
    try:
        import hashlib, html as _html_lib, re as _re
        from server import get_db_connection, close_db_connection
        con_ann = get_db_connection()
        if con_ann:
            with con_ann.cursor() as cur:
                row = None
                try:
                    cur.execute(
                        "SELECT id, ann_topic, ann_detail, updated_at FROM tb_announce_history "
                        "WHERE is_active = 1 ORDER BY id DESC LIMIT 1"
                    )
                    row = cur.fetchone()
                except Exception:
                    row = None
                if not row:
                    cur.execute("SELECT id, ann_topic, ann_detail FROM tb_announce ORDER BY id ASC LIMIT 1")
                    row = cur.fetchone()
                if row and (row.get('ann_topic') or row.get('ann_detail')):
                    topic = str(row.get('ann_topic') or 'ประกาศจากทีม').strip()
                    detail = str(row.get('ann_detail') or '').strip()
                    plain = _re.sub(r'<[^>]+>', ' ', detail)
                    plain = _re.sub(r'\s+', ' ', _html_lib.unescape(plain)).strip()
                    summary = (plain[:150] + '…') if len(plain) > 150 else plain
                    upd = row.get('updated_at')
                    upd_str = upd.strftime('%d/%m/%Y %H:%M') if hasattr(upd, 'strftime') else str(upd or '')
                    key_src = f"{row.get('id')}|{topic}|{detail[:200]}"
                    key = hashlib.sha1(key_src.encode('utf-8', errors='ignore')).hexdigest()[:12]
                    ann = {
                        'id': row.get('id'),
                        'key': key,
                        'topic': topic,
                        'detail': detail,
                        'summary': summary,
                        'updated_at': upd_str,
                    }
    except Exception:
        ann = None
    finally:
        if con_ann:
            try:
                close_db_connection(con_ann)
            except Exception:
                pass
    _ANNOUNCE_CACHE['ts'] = now_ts
    _ANNOUNCE_CACHE['val'] = ann
    return dict(active_announcement=ann)


@app.context_processor
def inject_android_apk_meta():
    if _is_api_or_static():
        return dict(android_apk_meta=None, user_steps_summary=None)
    meta = _get_android_apk_meta()
    steps_sum = None
    if session.get('username') and request.path in ('/dashboard', '/mydata_view'):
        try:
            from app.routes.health_sync import get_user_steps_summary
            steps_sum = get_user_steps_summary(session['username'])
        except Exception:
            steps_sum = None
    return dict(
        android_apk_meta={k: v for k, v in meta.items() if k != 'apk_path'},
        user_steps_summary=steps_sum,
    )


@app.route('/app-version.json')
@app.route('/api_app_version')
def api_app_version():
    meta = _get_android_apk_meta()
    payload = {k: v for k, v in meta.items() if k != 'apk_path'}
    resp = jsonify(payload)
    resp.headers['Cache-Control'] = 'no-store, no-cache, must-revalidate, max-age=0'
    return resp


@app.route('/download/android-apk')
def download_android_apk():
    import re
    from flask import send_file
    meta = _get_android_apk_meta()
    if not meta['available']:
        return jsonify({'status': 'error', 'message': 'Android APK file not found'}), 404
    safe_ver = re.sub(r'[^0-9A-Za-z._-]', '', meta['version_name']) or '1.0.0'
    resp = send_file(
        meta['apk_path'],
        mimetype='application/vnd.android.package-archive',
        as_attachment=True,
        download_name=f'DreamTeam-2027-v{safe_ver}.apk'
    )
    resp.headers['Cache-Control'] = 'no-store, no-cache, must-revalidate, max-age=0'
    return resp


@app.route('/.well-known/assetlinks.json')
def android_assetlinks():
    import json
    assetlinks_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'android-twa', 'assetlinks.json')
    if os.path.exists(assetlinks_path):
        with open(assetlinks_path, 'r', encoding='utf-8') as f:
            data = json.load(f)
    else:
        fp = os.getenv('ANDROID_TWA_SHA256', '').strip()
        data = [{
            "relation": ["delegate_permission/common.handle_all_urls"],
            "target": {
                "namespace": "android_app",
                "package_name": "com.quehome.dreamteam",
                "sha256_cert_fingerprints": [fp] if fp else []
            }
        }]
    resp = jsonify(data)
    resp.headers['Content-Type'] = 'application/json; charset=utf-8'
    resp.headers['Cache-Control'] = 'public, max-age=300'
    return resp


@app.route('/manifest.json')
def pwa_manifest():
    manifest = {
        "name": "Dream Team 2027",
        "short_name": "Dream Team",
        "description": "Workout & Wellness Tracking Platform",
        "start_url": "/dashboard",
        "scope": "/",
        "display": "standalone",
        "background_color": "#f8fafc",
        "theme_color": "#2563eb",
        "orientation": "portrait-primary",
        "icons": [
            {
                "src": "/static/icons/icon-192.png?v=2027_1",
                "sizes": "192x192",
                "type": "image/png",
                "purpose": "any"
            },
            {
                "src": "/static/icons/icon-512.png?v=2027_1",
                "sizes": "512x512",
                "type": "image/png",
                "purpose": "any"
            },
            {
                "src": "/static/icons/icon-512.png?v=2027_1",
                "sizes": "512x512",
                "type": "image/png",
                "purpose": "maskable"
            }
        ]
    }
    resp = jsonify(manifest)
    resp.headers['Content-Type'] = 'application/manifest+json; charset=utf-8'
    return resp


@app.route('/sw.js')
def pwa_service_worker():
    sw_code = """
self.addEventListener('install', (event) => {
  self.skipWaiting();
});
self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys().then((keys) => Promise.all(keys.map((k) => caches.delete(k))))
      .then(() => self.clients.claim())
  );
});
self.addEventListener('fetch', (event) => {
  // Network-first passthrough so dynamic pages stay always up to date
});
self.addEventListener('push', (event) => {
  let data = { title: 'Dream Team 2027', body: 'คุณมีการแจ้งเตือนใหม่', url: '/dashboard', icon: '/static/icons/icon-192.png?v=2027_1' };
  try {
    if (event.data) {
      const parsed = event.data.json();
      data = Object.assign(data, parsed);
    }
  } catch (e) {
    if (event.data) data.body = event.data.text();
  }
  event.waitUntil(
    self.registration.showNotification(data.title || 'Dream Team 2027', {
      body: data.body || '',
      icon: data.icon || '/static/icons/icon-192.png?v=2027_1',
      badge: data.badge || '/static/icons/icon-192.png?v=2027_1',
      data: { url: data.url || '/dashboard' },
      vibrate: [150, 80, 150]
    })
  );
});
self.addEventListener('notificationclick', (event) => {
  event.notification.close();
  const targetUrl = (event.notification.data && event.notification.data.url) || '/dashboard';
  let fullUrl = new URL('/dashboard', self.location.origin).href;
  try {
    const parsed = new URL(targetUrl, self.location.origin);
    if (parsed.origin === self.location.origin) fullUrl = parsed.href;
  } catch (_) {}
  event.waitUntil(
    clients.matchAll({ type: 'window', includeUncontrolled: true }).then((clientList) => {
      for (const client of clientList) {
        if ('focus' in client) {
          if ('navigate' in client) {
            return client.navigate(fullUrl).catch(() => client).then(() => client.focus());
          }
          return client.focus();
        }
      }
      if (clients.openWindow) {
        return clients.openWindow(fullUrl);
      }
    })
  );
});
"""
    from flask import Response
    resp = Response(sw_code.strip(), mimetype='application/javascript')
    resp.headers['Service-Worker-Allowed'] = '/'
    resp.headers['Cache-Control'] = 'no-cache'
    return resp


@app.teardown_request
def teardown_request(exception):
    """Cleanup after request"""
    if exception:
        logger.error(f"Request error: {exception}")
        return_thread_connection()

@app.teardown_appcontext
def teardown_db(exception):
    """Return any leaked thread-local DB connection on app context teardown"""
    return_thread_connection()

# Signal handlers
def signal_handler(sig, frame):
    """Handle shutdown signals gracefully"""
    logger.info('Shutting down gracefully...')
    cleanup_pool()
    sys.exit(0)

if threading.current_thread() is threading.main_thread():
    signal.signal(signal.SIGINT, signal_handler)
    signal.signal(signal.SIGTERM, signal_handler)

# Cleanup when app shuts down
import atexit
atexit.register(cleanup_pool)

# Application factory pattern for better resource management
def create_app():
    """Create and configure the Flask application"""
    # Start background tasks
    start_background_cleanup(interval=300)  # Every 5 minutes
    
    return app


# -------------------------------------------------------------
# Integrated Application Runner (Flask + FastAPI)
# -------------------------------------------------------------
if __name__ == '__main__':
    import uvicorn
    from fastapi import FastAPI
    from fastapi.middleware.gzip import GZipMiddleware
    from fastapi.middleware.wsgi import WSGIMiddleware
    from fastapi.responses import RedirectResponse
    from fastapi.staticfiles import StaticFiles
    from API.api import app as fastapi_api_app

    # -------------------------------------------------------------
    # Parent Process Monitor (Graceful Shutdown)
    # -------------------------------------------------------------
    def monitor_parent_death():
        """Reads from stdin. If parent closes pipe (exits), kill self."""
        try:
            # This read blocks until the pipe is closed (EOF)
            sys.stdin.read() 
        except Exception:
            pass
        finally:
            print(f"[{datetime.now()}] Parent process died. Shutting down...")
            os._exit(0) # Force kill self

    if os.environ.get("DT_WATCH_PARENT") == "1":
        t_monitor = threading.Thread(target=monitor_parent_death, daemon=True)
        t_monitor.start()
        print("Parent monitor started.")

    # Create the root FastAPI app (Acts as the dispatcher)
    root_app = FastAPI(title="Dream Team Gateway", docs_url=None, redoc_url=None, openapi_url=None)
    root_app.add_middleware(GZipMiddleware, minimum_size=512)

    @root_app.middleware("http")
    async def static_cache_headers_middleware(req, call_next):
        resp = await call_next(req)
        path = (req.url.path or "").lower()
        if path.startswith("/static/"):
            resp.headers.setdefault("X-Content-Type-Options", "nosniff")
            if path.endswith(("sw.js", ".apk", ".aab")) or path.startswith("/static/downloads/"):
                resp.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
            elif req.query_params.get("v"):
                resp.headers.setdefault("Cache-Control", "public, max-age=31536000, immutable")
            elif "Cache-Control" not in resp.headers:
                resp.headers["Cache-Control"] = "public, max-age=604800"
        return resp

    # Mount static files to ensure they are accessible by FastAPI components
    root_app.mount("/static", StaticFiles(directory="static"), name="static")

    # Handle /api redirect explicitly to avoid fallthrough to Flask
    @root_app.get("/api")
    async def redirect_api():
        return RedirectResponse(url="/api/")

    # Mount the specific API app at /api
    # This keeps the FastAPI docs at /api/docs
    root_app.mount("/api", fastapi_api_app)

    # Mount the Flask app at root /
    # ProxyFix ensures X-Forwarded-Proto/Host from Nginx resolve to https://dreamteam.nutthawut.dev
    from werkzeug.middleware.proxy_fix import ProxyFix
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1, x_prefix=1)
    # WSGIMiddleware wraps the Flask app to make it ASGI-compatible
    root_app.mount("/", WSGIMiddleware(app))

    # SSL & Bind configuration for production (supports running behind Nginx reverse proxy)
    ssl_keyfile = None
    ssl_certfile = None
    bind_host = os.environ.get('BIND_HOST', '0.0.0.0').strip() or '0.0.0.0'
    port = int(os.environ.get('PORT', '1000'))
    behind_proxy = os.environ.get('BEHIND_PROXY', '').strip().lower() in ('1', 'true', 'yes')
    is_production = os.environ.get('FLASK_ENV', '').strip().lower() == 'production'

    if not behind_proxy and not os.environ.get('PORT') and os.path.exists('/etc/letsencrypt/live/xn--l3cg3abh2ic.com/fullchain.pem'):
        is_production = True
        ssl_certfile = '/etc/letsencrypt/live/xn--l3cg3abh2ic.com/fullchain.pem'
        ssl_keyfile = '/etc/letsencrypt/live/xn--l3cg3abh2ic.com/privkey.pem'
        port = 443
    
    # Run idempotent database auto-migrations on startup
    try:
        from app.utils.auto_migrate import run_auto_migrations
        _mig_res = run_auto_migrations()
        print(f"Auto-migration status: {_mig_res}")
    except Exception as _mig_err:
        print(f"Auto-migration warning: {_mig_err}")

    # Start background threads (isolated so one optional worker can never block the others)
    if is_production or os.environ.get('RUN_MAIN') == 'true' or True:
        if threading.active_count() < 5:
            def _safe_start_worker(label, fn):
                try:
                    t = threading.Thread(target=fn, daemon=True)
                    t.start()
                    print(f"Started background worker: {label}")
                except Exception as _we:
                    print(f"Background worker '{label}' skipped: {_we}")

            try:
                from app.services.auto_approved import start_auto_approve_loop
                _safe_start_worker("auto_approved", start_auto_approve_loop)
            except Exception as _e:
                print(f"auto_approved init error: {_e}")

            try:
                from app.services.auto_report import start_auto_report_loop
                _safe_start_worker("auto_report", start_auto_report_loop)
            except Exception as _e:
                print(f"auto_report init error: {_e}")

            try:
                from app.services.auto_train import start_auto_train_loop
                _safe_start_worker("auto_train", start_auto_train_loop)
            except Exception as _e:
                print(f"auto_train init error: {_e}")

            try:
                from app.services.auto_gen import run_auto_gen_task
                _safe_start_worker("auto_gen", run_auto_gen_task)
            except Exception as _e:
                print(f"auto_gen init error: {_e}")

            try:
                from app.services.birthday_service import check_birthday_task
                def run_birthday_loop():
                    import time
                    print("Birthday Check Loop Started")
                    while True:
                        try:
                            check_birthday_task()
                        except Exception as e:
                            print(f"Birthday loop error: {e}")
                        time.sleep(60)
                _safe_start_worker("birthday", run_birthday_loop)
            except Exception as _e:
                print(f"birthday init error: {_e}")

            try:
                from app.services.line_bot_service import start_line_image_queue_worker
                from app.services.line_pdf_report import start_line_pdf_scheduler
                from app.services.line_power_features import start_line_proactive_worker
                start_line_image_queue_worker()
                start_line_pdf_scheduler(app)
                start_line_proactive_worker()
            except Exception as _lb_err:
                print(f"LINE background workers init error: {_lb_err}")

            print("Auto-run background threads started.")

    # Run using Uvicorn
    # Note: reloader is disabled by default in uvicorn.run for programmatic usage unless proper string passing
    # but we use 'app' object directly here.
    
    print(f"Starting Integrated Server on port {port}...")
    print(f"Flask available at /")
    print(f"FastAPI available at /api")
    
    uvicorn.run(
        root_app,
        host=bind_host,
        port=port,
        ssl_keyfile=ssl_keyfile,
        ssl_certfile=ssl_certfile,
        proxy_headers=True,
        forwarded_allow_ips='127.0.0.1',
        log_level="info"
    )