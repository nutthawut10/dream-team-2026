from flask import Blueprint, render_template ,request, redirect, url_for, session, flash, jsonify
from server import get_db_connection, close_db_connection, HOST, USER, PASS, DATABASE
import pymysql
import os
import json
import urllib.request

# Local get_db_connection removed, using server.get_db_connection

    

setting = Blueprint('setting',__name__)


_pwa_setting_cols_ready = False


def ensure_pwa_setting_columns(con):
    """Ensure PWA install prompt and LLM API settings exist on tb_setting (cached per process)."""
    global _pwa_setting_cols_ready
    if _pwa_setting_cols_ready:
        return
    try:
        with con.cursor() as cur:
            cur.execute("SHOW COLUMNS FROM tb_setting")
            existing = {r['Field'] for r in cur.fetchall()}
            added = False
            if 'set_pwa_prompt_enabled' not in existing:
                cur.execute("ALTER TABLE tb_setting ADD COLUMN set_pwa_prompt_enabled VARCHAR(10) NOT NULL DEFAULT 'on'")
                added = True
            if 'set_pwa_remind_days' not in existing:
                cur.execute("ALTER TABLE tb_setting ADD COLUMN set_pwa_remind_days INT NOT NULL DEFAULT 30")
                added = True
            if 'set_push_force_enabled' not in existing:
                cur.execute("ALTER TABLE tb_setting ADD COLUMN set_push_force_enabled VARCHAR(10) NOT NULL DEFAULT 'on'")
                added = True
            if 'set_llm_provider' not in existing:
                cur.execute("ALTER TABLE tb_setting ADD COLUMN set_llm_provider VARCHAR(30) NOT NULL DEFAULT 'groq'")
                added = True
            if 'set_llm_api_key' not in existing:
                cur.execute("ALTER TABLE tb_setting ADD COLUMN set_llm_api_key VARCHAR(255) NOT NULL DEFAULT ''")
                added = True
            if 'set_llm_base_url' not in existing:
                cur.execute("ALTER TABLE tb_setting ADD COLUMN set_llm_base_url VARCHAR(255) NOT NULL DEFAULT 'https://api.groq.com/openai/v1'")
                added = True
            if 'set_llm_vision_model' not in existing:
                cur.execute("ALTER TABLE tb_setting ADD COLUMN set_llm_vision_model VARCHAR(120) NOT NULL DEFAULT 'qwen/qwen3.8-27b'")
                added = True
            if 'set_llm_text_model' not in existing:
                cur.execute("ALTER TABLE tb_setting ADD COLUMN set_llm_text_model VARCHAR(120) NOT NULL DEFAULT 'openai/gpt-oss-120b'")
                added = True
            if 'set_nutrition_enabled' not in existing:
                cur.execute("ALTER TABLE tb_setting ADD COLUMN set_nutrition_enabled VARCHAR(10) NOT NULL DEFAULT 'on'")
                added = True
            if 'set_daily_step_goal' not in existing:
                cur.execute("ALTER TABLE tb_setting ADD COLUMN set_daily_step_goal INT NOT NULL DEFAULT 10000")
                added = True
            if added:
                con.commit()
            _pwa_setting_cols_ready = True
    except Exception as e:
        print(f"Error ensuring setting columns: {e}")


def mask_api_key(raw_key):
    k = (raw_key or '').strip()
    if not k:
        return ''
    if len(k) <= 10:
        return '••••' + k[-2:]
    return f"{k[:6]}••••••••{k[-4:]}"


@setting.route("/setting")
def setting_view():
    if 'username' not in session or session.get('class') != 'admin':
        return redirect(url_for('user.Login'))
    
    else:
        con = None
        try:
            con = get_db_connection()
            if not con:
                raise Exception("Cannot connect to database")

            ensure_pwa_setting_columns(con)
            cur = con.cursor()
            sql = "SELECT * FROM tb_setting"
            cur.execute(sql)
            setting_datas = cur.fetchall()

            # Get bot statuses
            try:
                from app.services import auto_approved
                from app.services import auto_report
                from app.services import auto_train
                
                bot_status = {
                    'approve': auto_approved.STATUS,
                    'report': auto_report.STATUS,
                    'train': auto_train.STATUS
                }
            except Exception as e:
                print(f"Error importing bots: {e}")
                bot_status = {
                    'approve': {'status': 'Error Config', 'message': str(e)},
                    'report': {'status': 'Error Config', 'message': str(e)},
                    'train': {'status': 'Error Config', 'message': str(e)}
                }

            for s_row in (setting_datas or []):
                s_row['masked_llm_key'] = mask_api_key(s_row.get('set_llm_api_key'))
                s_row['has_llm_key'] = bool((s_row.get('set_llm_api_key') or '').strip())
            return render_template('setting.html' , headername = 'Setting' , datas = setting_datas, bot_status=bot_status)
        except Exception as e:
            print(f"Error in setting_view: {str(e)}")
            flash("เกิดข้อผิดพลาดในการโหลดข้อมูล")
            return redirect(url_for('user.Login'))
        finally:
            if con:
                close_db_connection(con)
    
@setting.route("/setting_updated", methods = ["POST"])
def setting_update():
    if 'username' not in session or session.get('class') != 'admin':
        flash("ไม่มีสิทธิ์เข้าถึง")
        return redirect(url_for('user.Login'))

    if request.method == "POST":
        id = request.form.get("id", "1")
        set_actmin = request.form.get("set_actmin", "30")
        set_lastdate = request.form.get("set_lastdate", "7")
        auto_approve = request.form.get("auto_approve", "off")
        set_interval = request.form.get("set_interval", "1")
        set_linetoken = request.form.get("set_linetoken", "")
        set_dayoperation = request.form.get("set_dayoperation", "350")

        con = None
        try:
            con = get_db_connection()
            if not con:
                raise Exception("Cannot connect to database")
                
            ensure_pwa_setting_columns(con)
            cur = con.cursor()
            set_disable_upload = 1 if request.form.get("set_disable_upload") == "on" else 0
            set_pwa_prompt_enabled = 'on' if request.form.get("set_pwa_prompt_enabled") == "on" else 'off'
            set_push_force_enabled = 'on' if request.form.get("set_push_force_enabled") == "on" else 'off'
            try:
                set_pwa_remind_days = max(1, min(365, int(request.form.get("set_pwa_remind_days", 30) or 30)))
            except (ValueError, TypeError):
                set_pwa_remind_days = 30
            try:
                set_ai_confidence = max(1, min(100, int(float(request.form.get("set_ai_confidence", 80) or 80))))
            except (ValueError, TypeError):
                set_ai_confidence = 80
            try:
                set_interval = max(1, int(float(set_interval or 1)))
            except (ValueError, TypeError):
                set_interval = 1

            set_llm_provider = (request.form.get("set_llm_provider") or "groq").strip()[:30]
            set_llm_base_url = (request.form.get("set_llm_base_url") or "https://api.groq.com/openai/v1").strip().rstrip('/')[:250]
            if not set_llm_base_url.startswith("https://"):
                set_llm_base_url = "https://api.groq.com/openai/v1"
            set_llm_vision_model = (request.form.get("set_llm_vision_model") or "qwen/qwen3.8-27b").strip()[:115]
            set_llm_text_model = (request.form.get("set_llm_text_model") or "openai/gpt-oss-120b").strip()[:115]
            set_nutrition_enabled = 'on' if request.form.get("set_nutrition_enabled") == "on" else 'off'
            try:
                set_daily_step_goal = int(request.form.get("set_daily_step_goal", 10000))
                set_daily_step_goal = max(1000, min(100000, set_daily_step_goal))
            except (ValueError, TypeError):
                set_daily_step_goal = 10000
            new_llm_api_key = (request.form.get("set_llm_api_key") or "").strip()

            sql = "UPDATE tb_setting set set_actmin = %s, set_lastdate = %s, set_autoapprove = %s, set_interval = %s, set_linetoken = %s, set_dayoperation = %s, set_health_force_enabled = %s, set_health_force_date = %s, set_disable_upload = %s, set_autoreport = %s, set_report_time = %s, set_report_year = %s, set_smtp_email = %s, set_smtp_password = %s, set_register_status = %s, set_ai_status = %s, set_ai_confidence = %s, set_ai_autotrain_days = %s, set_ai_autotrain_time = %s, set_notify_upload = %s, set_bd_notify = %s, set_bd_time = %s, set_pwa_prompt_enabled = %s, set_pwa_remind_days = %s, set_push_force_enabled = %s, set_llm_provider = %s, set_llm_base_url = %s, set_llm_vision_model = %s, set_llm_text_model = %s, set_nutrition_enabled = %s, set_daily_step_goal = %s WHERE id = %s"
            cur.execute(sql,(set_actmin, set_lastdate, auto_approve, set_interval, set_linetoken, set_dayoperation, request.form.get("set_health_force_enabled", "off"), request.form.get("set_health_force_date", "1"), set_disable_upload, request.form.get("auto_report", "off"), request.form.get("set_report_time", "09:00"), request.form.get("set_report_year", "2025"), request.form.get("set_smtp_email", ""), request.form.get("set_smtp_password", ""), request.form.get("set_register_status", "on"), request.form.get("set_ai_status", "off"), set_ai_confidence, request.form.get("set_ai_autotrain_days", 0), request.form.get("set_ai_autotrain_time", "00:00"), request.form.get("set_notify_upload", 0), request.form.get("set_bd_notify", 0), request.form.get("set_bd_time", "09:00"), set_pwa_prompt_enabled, set_pwa_remind_days, set_push_force_enabled, set_llm_provider, set_llm_base_url, set_llm_vision_model, set_llm_text_model, set_nutrition_enabled, set_daily_step_goal, id))

            if new_llm_api_key:
                cur.execute("UPDATE tb_setting SET set_llm_api_key = %s WHERE id = %s", (new_llm_api_key, id))

            con.commit()

            try:
                from app.services.engagement_service import log_admin_action
                log_admin_action(
                    con,
                    session.get('username'),
                    'UPDATE_SETTING',
                    'tb_setting',
                    id,
                    f"อัปเดตการตั้งค่าระบบ (เวลาขั้นต่ำ {set_actmin} นาที, ก้าวรายวัน {set_daily_step_goal:,}, Auto-Approve: {auto_approve}, LLM: {set_llm_provider}/{set_llm_vision_model})",
                    severity='warning',
                    meta={
                        'set_actmin': set_actmin,
                        'set_daily_step_goal': set_daily_step_goal,
                        'set_autoapprove': auto_approve,
                        'set_dayoperation': set_dayoperation,
                        'set_llm_provider': set_llm_provider,
                        'set_llm_vision_model': set_llm_vision_model,
                        'set_llm_text_model': set_llm_text_model,
                        'api_key_updated': bool(new_llm_api_key),
                    }
                )
            except Exception:
                pass

            # Invalidate in-memory settings caches across both 'view' and '__main__'
            try:
                import sys
                for _mname in ('view', '__main__'):
                    _v = sys.modules.get(_mname)
                    if _v and hasattr(_v, '_perf_cache'):
                        for _ck in ('health_force', 'pwa_cfg', 'pending_approvals'):
                            if _ck in _v._perf_cache:
                                _v._perf_cache[_ck]['ts'] = 0
                from app.utils.health_utils import invalidate_health_cache
                invalidate_health_cache()
            except Exception:
                pass

            flash("บันทึกข้อมูล สำเร็จ")
            return redirect(url_for('setting.setting_view'))
        except Exception as e:
            print(f"Error in setting_update: {str(e)}")
            flash("เกิดข้อผิดพลาดในการบันทึกข้อมูล")
            return redirect(url_for('setting.setting_view'))
        finally:
            if con:
                close_db_connection(con)

@setting.route("/setting/test_llm", methods=["POST"])
def test_llm_connection():
    if 'username' not in session or session.get('class') != 'admin':
        return jsonify({'status': 'error', 'message': 'Unauthorized'}), 403
    data = request.get_json(silent=True) or {}
    api_key = (data.get('api_key') or '').strip()
    raw_base_url = (data.get('base_url') or '').strip().rstrip('/')
    base_url = raw_base_url or 'https://api.groq.com/openai/v1'
    if not base_url.startswith('https://'):
        return jsonify({'status': 'error', 'message': 'Base URL ต้องขึ้นต้นด้วย https:// เท่านั้น'}), 400
    con = None
    try:
        saved_base_url = 'https://api.groq.com/openai/v1'
        if not api_key:
            con = get_db_connection()
            if con:
                ensure_pwa_setting_columns(con)
                with con.cursor() as cur:
                    cur.execute("SELECT set_llm_api_key, set_llm_base_url FROM tb_setting LIMIT 1")
                    row = cur.fetchone() or {}
                    if row.get('set_llm_base_url'):
                        saved_base_url = str(row['set_llm_base_url']).strip().rstrip('/')
                    if not raw_base_url:
                        base_url = saved_base_url
                    # Never send stored secret API key to an unverified custom Base URL
                    if not raw_base_url or base_url == saved_base_url:
                        api_key = (row.get('set_llm_api_key') or os.environ.get('GROQ_API_KEY') or '').strip()
                    else:
                        return jsonify({'status': 'error', 'message': 'กรุณากรอก API Key ใหม่เมื่อทดสอบกับ Base URL ใหม่'}), 400
        if not base_url.startswith('https://'):
            return jsonify({'status': 'error', 'message': 'Base URL ต้องขึ้นต้นด้วย https:// เท่านั้น'}), 400
        import ipaddress
        import urllib.parse
        parsed_u = urllib.parse.urlparse(base_url)
        host_only = (parsed_u.hostname or '').strip().lower()
        if not host_only or host_only in ('localhost', '127.0.0.1', '::1', '0.0.0.0'):
            return jsonify({'status': 'error', 'message': 'ไม่อนุญาตให้เชื่อมต่อ Localhost'}), 400
        try:
            ip_obj = ipaddress.ip_address(host_only)
            if ip_obj.is_private or ip_obj.is_loopback or ip_obj.is_link_local or ip_obj.is_reserved:
                return jsonify({'status': 'error', 'message': 'ไม่อนุญาตให้เชื่อมต่อเครือข่ายภายใน'}), 400
        except ValueError:
            pass
        if not api_key:
            return jsonify({'status': 'error', 'message': 'ยังไม่ได้กรอก LLM API Key'}), 400

        class _NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, req, fp, code, msg, headers, newurl):
                return None

        opener = urllib.request.build_opener(_NoRedirect)
        req = urllib.request.Request(
            f"{base_url}/models",
            headers={'Authorization': f'Bearer {api_key}', 'User-Agent': 'DreamTeam/1.0'}
        )
        with opener.open(req, timeout=15) as resp:
            payload = json.loads(resp.read().decode('utf-8', errors='ignore'))
            models = [m.get('id') for m in payload.get('data', []) if m.get('id')]
            return jsonify({
                'status': 'success',
                'model_count': len(models),
                'models': sorted(models)[:15],
                'message': f'เชื่อมต่อสำเร็จ! พบ {len(models)} โมเดลพร้อมใช้งาน'
            })
    except Exception as e:
        return jsonify({'status': 'error', 'message': f'เชื่อมต่อไม่สำเร็จ ({type(e).__name__})'}), 400
    finally:
        if con:
            close_db_connection(con)


@setting.route("/setting/train_ai/<training_type>", methods=["POST"])
def train_ai(training_type):
    if 'username' not in session or session.get('class') != 'admin':
        return redirect(url_for('user.Login'))
        
    try:
        from app.services.ai_service import start_training_async
        
        # Defaults
        if training_type not in ['approval', 'autofill']:
            training_type = 'approval'
            
        start_training_async(training_type)
        return redirect(url_for('setting.ai_training_page'))
    except Exception as e:
        print(f"Training error: {e}")
        flash(f"Training Failed: {e}")
        return redirect(url_for('setting.setting_view'))

@setting.route("/setting/ai_training_page")
def ai_training_page():
    if 'username' not in session or session.get('class') != 'admin':
        return redirect(url_for('user.Login'))
    return render_template('ai_training.html', headername='AI Training Progress')

@setting.route("/setting/ai_progress")
def ai_progress():
    if 'username' not in session or session.get('class') != 'admin':
        return {'status': 'error', 'message': 'Unauthorized'}, 401
    
    from app.services.ai_service import get_training_status
    return get_training_status()

@setting.route("/setting/bot_status")
def setting_bot_status():
    if 'username' not in session or session.get('class') != 'admin':
        return {'status': 'error', 'message': 'Unauthorized'}, 401
    try:
        from app.services import auto_approved, auto_report, auto_train
        return {
            'status': 'success',
            'approve': auto_approved.STATUS,
            'report': auto_report.STATUS,
            'train': auto_train.STATUS,
        }
    except Exception as e:
        print(f"Error in setting_bot_status: {e}")
        return {'status': 'error', 'message': 'Failed to load bot status'}, 500


@setting.route("/setting/stop_training", methods=["POST"])
def stop_training_route():
    if 'username' not in session or session.get('class') != 'admin':
        return {'status': 'error', 'message': 'Unauthorized'}, 401
        
    from app.services.ai_service import stop_training
    stop_training()
    return {'status': 'success'}

@setting.route("/setting/check_birthdays")
def check_birthdays():
    if 'username' not in session or session.get('class') != 'admin':
        return {'status': 'error', 'message': 'Unauthorized'}, 401
    
    from app.services.birthday_service import get_upcoming_birthdays
    members = get_upcoming_birthdays()
    
    # Format for JSON response
    # Members is a list of dicts (pymysql DictCursor? No, earlier I saw fetching rows. Let's assume dicts if DictCursor used globally, or handle tuples)
    # The get_upcoming_birthdays uses fetchall(). server.get_db_connection uses RealDictCursor?
    # Actually, looking at setting.py line 26: setting_datas = cur.fetchall(). In template it uses row.id.
    # So it returns dictionaries (RealDictCursor).
    
    # We need to return JSON
    result = []
    for m in members:
        result.append({
            'name': f"{m['mem_fname']} {m['mem_lname']}",
            'bdate': str(m['bdate']),
            'next_birthday': str(m['next_birthday'])
        })
        
    return {'status': 'success', 'data': result}


