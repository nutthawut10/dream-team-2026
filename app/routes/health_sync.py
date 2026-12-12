import csv
import io
import json
import logging
import math
import secrets
import time
import xml.etree.ElementTree as ET
from datetime import datetime, date, timedelta, timezone
from flask import Blueprint, render_template, request, jsonify, session, redirect, url_for
from server import get_db_connection, close_db_connection
from extensions import csrf, limiter

logger = logging.getLogger(__name__)
BKK_TZ = timezone(timedelta(hours=7))

health_sync_bp = Blueprint('health_sync', __name__)

_sync_tables_ready = False


def ensure_health_sync_tables(con):
    global _sync_tables_ready
    if _sync_tables_ready:
        return
    with con.cursor() as cur:
        cur.execute("""
            CREATE TABLE IF NOT EXISTS tb_health_sync_tokens (
                id INT AUTO_INCREMENT PRIMARY KEY,
                mem_user VARCHAR(100) NOT NULL UNIQUE,
                sync_token VARCHAR(64) NOT NULL UNIQUE,
                hc_connected TINYINT(1) NOT NULL DEFAULT 0,
                huawei_connected TINYINT(1) NOT NULL DEFAULT 0,
                auto_import_workout TINYINT(1) NOT NULL DEFAULT 1,
                step_goal INT NOT NULL DEFAULT 10000,
                last_sync_at DATETIME DEFAULT NULL,
                last_source VARCHAR(120) DEFAULT NULL,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
        """)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS tb_daily_steps (
                id INT AUTO_INCREMENT PRIMARY KEY,
                mem_user VARCHAR(100) NOT NULL,
                step_date DATE NOT NULL,
                steps INT NOT NULL DEFAULT 0,
                distance_km DECIMAL(6,2) NOT NULL DEFAULT 0.00,
                calories_kcal INT NOT NULL DEFAULT 0,
                source_app VARCHAR(120) NOT NULL DEFAULT 'Health Connect',
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
                UNIQUE KEY uq_user_step_date (mem_user, step_date),
                INDEX idx_steps_user_date (mem_user, step_date)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
        """)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS tb_synced_workouts (
                id INT AUTO_INCREMENT PRIMARY KEY,
                mem_user VARCHAR(100) NOT NULL,
                external_id VARCHAR(128) NOT NULL,
                activity_type VARCHAR(64) NOT NULL DEFAULT 'workout',
                title VARCHAR(160) NOT NULL DEFAULT 'Workout Session',
                duration_min DECIMAL(6,1) NOT NULL DEFAULT 0.0,
                distance_km DECIMAL(6,2) NOT NULL DEFAULT 0.00,
                calories_kcal INT NOT NULL DEFAULT 0,
                start_time DATETIME DEFAULT NULL,
                end_time DATETIME DEFAULT NULL,
                source_app VARCHAR(120) NOT NULL DEFAULT 'Health Connect',
                synced_workout_id INT DEFAULT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                UNIQUE KEY uq_user_ext (mem_user, external_id),
                INDEX idx_sw_user_start (mem_user, start_time)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
        """)
        # Safe migration for existing tb_synced_workouts table
        try:
            cur.execute("SHOW COLUMNS FROM tb_synced_workouts LIKE 'synced_workout_id'")
            if not cur.fetchone():
                cur.execute("ALTER TABLE tb_synced_workouts ADD COLUMN synced_workout_id INT DEFAULT NULL")
        except Exception:
            pass
        cur.execute("""
            CREATE TABLE IF NOT EXISTS tb_health_sync_diag (
                id BIGINT AUTO_INCREMENT PRIMARY KEY,
                mem_user VARCHAR(100) NOT NULL DEFAULT 'unknown',
                stage VARCHAR(40) NOT NULL DEFAULT 'unknown',
                sdk_int INT NOT NULL DEFAULT 0,
                hc_status INT NOT NULL DEFAULT 0,
                app_version VARCHAR(32) NOT NULL DEFAULT '',
                selected_app VARCHAR(40) NOT NULL DEFAULT 'all',
                granted_perms VARCHAR(255) NOT NULL DEFAULT '',
                steps_today INT NOT NULL DEFAULT 0,
                workouts_count INT NOT NULL DEFAULT 0,
                sources_seen VARCHAR(255) NOT NULL DEFAULT '',
                detail TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                INDEX idx_hsdiag_user_time (mem_user, created_at)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
        """)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS tb_synced_health_metrics (
                id INT AUTO_INCREMENT PRIMARY KEY,
                mem_user VARCHAR(100) NOT NULL,
                metric_date DATE NOT NULL,
                weight_kg DECIMAL(5,2) DEFAULT NULL,
                body_fat_pct DECIMAL(5,2) DEFAULT NULL,
                muscle_mass_kg DECIMAL(5,2) DEFAULT NULL,
                heart_rate_avg INT DEFAULT NULL,
                resting_hr INT DEFAULT NULL,
                bp_sys INT DEFAULT NULL,
                bp_dia INT DEFAULT NULL,
                spo2_pct DECIMAL(4,1) DEFAULT NULL,
                sleep_min INT DEFAULT NULL,
                water_ml INT DEFAULT NULL,
                bmr_kcal INT DEFAULT NULL,
                source_app VARCHAR(120) NOT NULL DEFAULT 'Health Connect',
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
                UNIQUE KEY uq_user_metric_date (mem_user, metric_date),
                INDEX idx_shm_user_date (mem_user, metric_date)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
        """)
    con.commit()
    _sync_tables_ready = True


_ADMIN_RULES_CACHE = {'ts': 0.0, 'val': (30.0, 10000, 7)}


def get_admin_activity_rules(con):
    """Fetch Admin-configured minimum workout minutes, daily step goal (default 10000), and backdate window (30s cache)."""
    now_ts = time.time()
    if (now_ts - _ADMIN_RULES_CACHE['ts']) < 30.0:
        return _ADMIN_RULES_CACHE['val']
    actmin = 30.0
    step_goal = 10000
    lastdate = 7
    if not con:
        return actmin, step_goal, lastdate
    try:
        from app.routes.setting import ensure_pwa_setting_columns
        ensure_pwa_setting_columns(con)
        with con.cursor() as cur:
            cur.execute("SELECT set_actmin, set_daily_step_goal, set_lastdate FROM tb_setting LIMIT 1")
            row = cur.fetchone() or {}
            if row.get('set_actmin') is not None:
                actmin = max(5.0, float(row['set_actmin']))
            if row.get('set_daily_step_goal') is not None:
                step_goal = max(1000, int(row['set_daily_step_goal']))
            if row.get('set_lastdate') is not None:
                lastdate = max(1, int(row['set_lastdate']))
        _ADMIN_RULES_CACHE['val'] = (actmin, step_goal, lastdate)
        _ADMIN_RULES_CACHE['ts'] = now_ts
    except Exception:
        pass
    return actmin, step_goal, lastdate


def _get_or_create_sync_profile(con, username):
    with con.cursor() as cur:
        cur.execute("""
            SELECT mem_user, sync_token, hc_connected, huawei_connected,
                   auto_import_workout, step_goal, last_sync_at, last_source
            FROM tb_health_sync_tokens
            WHERE LOWER(mem_user) = LOWER(%s)
            LIMIT 1
        """, (username,))
        row = cur.fetchone()
        if row:
            return row
        token = secrets.token_hex(24)
        cur.execute("""
            INSERT INTO tb_health_sync_tokens (mem_user, sync_token)
            VALUES (%s, %s)
        """, (username, token))
    con.commit()
    return {
        'mem_user': username,
        'sync_token': token,
        'hc_connected': 0,
        'huawei_connected': 0,
        'auto_import_workout': 1,
        'step_goal': 10000,
        'last_sync_at': None,
        'last_source': None,
    }


def _parse_iso_dt(val):
    """Parse ISO/datetime strings and convert timezone-aware timestamps to Asia/Bangkok (+07:00) wall time."""
    if not val:
        return None
    s = str(val).strip()
    if s.endswith('Z'):
        s = s[:-1] + '+00:00'
    try:
        dt = datetime.fromisoformat(s)
        if dt.tzinfo is not None:
            dt = dt.astimezone(BKK_TZ).replace(tzinfo=None)
        return dt
    except Exception:
        pass
    for fmt in ('%Y-%m-%dT%H:%M:%S.%f%z', '%Y-%m-%dT%H:%M:%S%z', '%Y-%m-%d %H:%M:%S', '%Y/%m/%d %H:%M:%S', '%Y-%m-%d', '%Y/%m/%d'):
        try:
            dt = datetime.strptime(s, fmt)
            if dt.tzinfo is not None:
                dt = dt.astimezone(BKK_TZ).replace(tzinfo=None)
            return dt
        except ValueError:
            continue
    return None


def _parse_date_str(val):
    """Flexible date parser for YYYY-MM-DD, YYYY/MM/DD, DD/MM/YYYY, or ISO timestamps."""
    if not val:
        return None
    s = str(val).strip()[:10]
    for fmt in ('%Y-%m-%d', '%Y/%m/%d', '%d/%m/%Y', '%d-%m-%Y'):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    dt = _parse_iso_dt(val)
    return dt.date() if dt else None


def _haversine_km(lat1, lon1, lat2, lon2):
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return r * 2 * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a)))


def _auto_post_to_web_workout(con, username, wo_date_str, wo_time_min, wo_distance_km, source_label='Health Connect', max_backdate_days=7):
    """
    Records a qualifying synced workout or daily steps into Dream Team's main tb_workout_inputdata.
    Enforces STRICT 1-record-per-day (max 1 daily score even if user logs multiple activities + steps).
    Returns (record_id, created_new_bool).
    """
    wo_time_int = max(1, min(600, int(round(float(wo_time_min or 0)))))
    wo_dist_val = max(0.0, min(300.0, round(float(wo_distance_km or 0), 2)))
    if not wo_date_str or wo_time_int < 5:
        return None, False

    d_obj = _parse_date_str(wo_date_str)
    if not d_obj:
        return None, False
    today_d = date.today()
    days_ago = (today_d - d_obj).days
    if days_ago < 0 or days_ago > max(7, int(max_backdate_days or 7)):
        return None, False

    wo_date_norm = d_obj.isoformat()
    with con.cursor() as cur:
        cur.execute("""
            SELECT id, wo_time, wo_distance, wo_comment
            FROM tb_workout_inputdata
            WHERE LOWER(mem_user) = LOWER(%s) AND wo_date = %s
            LIMIT 1
        """, (username, wo_date_norm))
        existing = cur.fetchone()
        if existing:
            # Keep strictly 1 row (= 1 point/day); if existing row was auto-synced, upgrade time/dist if higher
            ex_comment = str(existing.get('wo_comment') or '')
            if ex_comment.startswith('Synced:'):
                new_t = max(int(round(float(existing.get('wo_time') or 0))), wo_time_int)
                new_d = max(round(float(existing.get('wo_distance') or 0), 2), wo_dist_val)
                cur.execute("""
                    UPDATE tb_workout_inputdata
                    SET wo_time = %s, wo_distance = %s
                    WHERE id = %s
                """, (new_t, new_d, existing['id']))
            return existing.get('id'), False

        cur.execute("SELECT mem_fname FROM tb_member WHERE LOWER(mem_user) = LOWER(%s) LIMIT 1", (username,))
        mrow = cur.fetchone()
        wo_fname = (mrow.get('mem_fname') if mrow else None) or username
        comment = f"Synced: {str(source_label or 'Health Connect')[:160]}"

        cur.execute("""
            INSERT INTO tb_workout_inputdata
            (mem_user, wo_fname, wo_pic, wo_time, wo_date, wo_distance, wo_comment)
            VALUES (%s, %s, %s, %s, %s, %s, %s)
        """, (username, wo_fname, 'static/icons/icon-512.png', wo_time_int, wo_date_norm, wo_dist_val, comment))
        return cur.lastrowid, True


def get_user_steps_summary(username):
    """Lightweight helper for Dashboard & My Activity pages."""
    if not username:
        return None
    con = None
    try:
        con = get_db_connection()
        if not con:
            return None
        ensure_health_sync_tables(con)
        today = date.today()
        start_7d = today - timedelta(days=6)
        with con.cursor() as cur:
            cur.execute("""
                SELECT step_goal, hc_connected, huawei_connected, last_sync_at, last_source
                FROM tb_health_sync_tokens
                WHERE LOWER(mem_user) = LOWER(%s) LIMIT 1
            """, (username,))
            prof = cur.fetchone() or {}
            cur.execute("""
                SELECT step_date, steps, distance_km, calories_kcal, source_app
                FROM tb_daily_steps
                WHERE LOWER(mem_user) = LOWER(%s) AND step_date >= %s
                ORDER BY step_date DESC
            """, (username, start_7d))
            rows = cur.fetchall() or []

        _, admin_step_goal, _ = get_admin_activity_rules(con)
        goal = int(admin_step_goal or 10000)
        today_str = today.isoformat()
        today_steps = 0
        today_dist = 0.0
        today_kcal = 0
        today_src = prof.get('last_source') or ''
        total_7d = 0

        for r in rows:
            s = int(r.get('steps') or 0)
            total_7d += s
            d_str = r['step_date'].isoformat() if hasattr(r['step_date'], 'isoformat') else str(r['step_date'])
            if d_str == today_str:
                today_steps = s
                today_dist = round(float(r.get('distance_km') or 0), 2)
                today_kcal = int(r.get('calories_kcal') or 0)
                today_src = r.get('source_app') or today_src

        pct = min(100, int(round((today_steps / max(1, goal)) * 100)))
        last_sync_str = ''
        if prof.get('last_sync_at'):
            ls = prof['last_sync_at']
            last_sync_str = ls.strftime('%Y-%m-%d %H:%M') if hasattr(ls, 'strftime') else str(ls)
        return {
            'today_steps': today_steps,
            'step_goal': goal,
            'pct': pct,
            'passed_today': today_steps >= goal,
            'distance_km': today_dist,
            'calories_kcal': today_kcal,
            'avg_7d': int(round(total_7d / 7.0)),
            'total_7d': total_7d,
            'source_app': today_src,
            'last_sync_at': last_sync_str,
            'connected': bool(prof.get('hc_connected') or prof.get('huawei_connected') or total_7d > 0),
        }
    except Exception:
        return None
    finally:
        if con:
            close_db_connection(con)


def get_latest_synced_health_metrics(con, username):
    """Fetch latest non-null external health vitals/body metrics from tb_synced_health_metrics."""
    if not con or not username:
        return {}
    try:
        with con.cursor() as cur:
            cur.execute("""
                SELECT metric_date, weight_kg, body_fat_pct, muscle_mass_kg,
                       heart_rate_avg, resting_hr, bp_sys, bp_dia, spo2_pct,
                       sleep_min, water_ml, bmr_kcal, source_app
                FROM tb_synced_health_metrics
                WHERE LOWER(mem_user) = LOWER(%s)
                ORDER BY metric_date DESC
                LIMIT 14
            """, (username,))
            rows = cur.fetchall() or []
        if not rows:
            return {}
        merged = {
            'has_data': False,
            'metric_date': '',
            'source_app': '',
            'weight_kg': None,
            'body_fat_pct': None,
            'muscle_mass_kg': None,
            'heart_rate_avg': None,
            'resting_hr': None,
            'bp_sys': None,
            'bp_dia': None,
            'spo2_pct': None,
            'sleep_min': None,
            'water_ml': None,
            'bmr_kcal': None,
        }
        keys = (
            'weight_kg', 'body_fat_pct', 'muscle_mass_kg', 'heart_rate_avg',
            'resting_hr', 'bp_sys', 'bp_dia', 'spo2_pct', 'sleep_min', 'water_ml', 'bmr_kcal'
        )
        for r in rows:
            for k in keys:
                if merged[k] is None and r.get(k) is not None:
                    val = float(r[k])
                    if val > 0:
                        merged[k] = int(round(val)) if k in ('heart_rate_avg', 'resting_hr', 'bp_sys', 'bp_dia', 'sleep_min', 'water_ml', 'bmr_kcal') else round(val, 1)
                        merged['has_data'] = True
                        if not merged['metric_date']:
                            md = r.get('metric_date')
                            merged['metric_date'] = md.isoformat() if hasattr(md, 'isoformat') else str(md or '')[:10]
                        if not merged['source_app']:
                            merged['source_app'] = r.get('source_app') or 'Health Connect'
        return merged
    except Exception:
        return {}


def _query_synced_workouts_page(con, username, page=1, per_page=8, q='', source='', status_filter=''):
    """Server-side paginated query for tb_synced_workouts supporting large datasets."""
    page = max(1, int(page or 1))
    per_page = max(4, min(50, int(per_page or 8)))
    q_clean = (q or '').strip()[:80]
    src_clean = (source or '').strip()[:80]
    st_clean = (status_filter or '').strip().lower()

    where_clauses = ["LOWER(mem_user) = LOWER(%s)"]
    params = [username]

    if q_clean:
        like_v = f"%{q_clean}%"
        where_clauses.append("(title LIKE %s OR activity_type LIKE %s OR source_app LIKE %s OR DATE_FORMAT(start_time, '%%Y-%%m-%%d') LIKE %s)")
        params.extend([like_v, like_v, like_v, like_v])

    if src_clean and src_clean.lower() != 'all':
        where_clauses.append("LOWER(source_app) = LOWER(%s)")
        params.append(src_clean)

    if st_clean == 'posted':
        where_clauses.append("synced_workout_id IS NOT NULL")
    elif st_clean == 'unposted':
        where_clauses.append("synced_workout_id IS NULL")

    where_sql = " AND ".join(where_clauses)

    with con.cursor() as cur:
        cur.execute(f"SELECT COUNT(*) AS cnt FROM tb_synced_workouts WHERE {where_sql}", tuple(params))
        total = int((cur.fetchone() or {}).get('cnt') or 0)

        total_pages = max(1, int(math.ceil(total / float(per_page)))) if total > 0 else 1
        if page > total_pages:
            page = total_pages
        offset = (page - 1) * per_page

        cur.execute(f"""
            SELECT id, external_id, activity_type, title, duration_min, distance_km,
                   calories_kcal, start_time, end_time, source_app, synced_workout_id
            FROM tb_synced_workouts
            WHERE {where_sql}
            ORDER BY COALESCE(start_time, created_at) DESC, id DESC
            LIMIT %s OFFSET %s
        """, tuple(params) + (per_page, offset))
        workout_rows = cur.fetchall() or []

        cur.execute("""
            SELECT DISTINCT source_app
            FROM tb_synced_workouts
            WHERE LOWER(mem_user) = LOWER(%s) AND source_app IS NOT NULL AND source_app != ''
            ORDER BY source_app ASC
        """, (username,))
        sources = [r['source_app'] for r in (cur.fetchall() or []) if r.get('source_app')]

        # Check posted dates only for dates present in this page
        page_dates = set()
        for w in workout_rows:
            st = w.get('start_time')
            d_only = st.strftime('%Y-%m-%d') if hasattr(st, 'strftime') else str(st or '')[:10]
            if len(d_only) == 10:
                page_dates.add(d_only)

        posted_dates = set()
        if page_dates:
            placeholders = ','.join(['%s'] * len(page_dates))
            cur.execute(f"""
                SELECT wo_date FROM tb_workout_inputdata
                WHERE LOWER(mem_user) = LOWER(%s) AND wo_date IN ({placeholders})
            """, tuple([username] + list(page_dates)))
            posted_dates = {str(r['wo_date'])[:10] for r in (cur.fetchall() or [])}

    items = []
    for w in workout_rows:
        st = w.get('start_time')
        d_only = st.strftime('%Y-%m-%d') if hasattr(st, 'strftime') else str(st or '')[:10]
        items.append({
            'id': w['id'],
            'activity_type': w.get('activity_type') or 'workout',
            'title': w.get('title') or 'Workout',
            'duration_min': round(float(w.get('duration_min') or 0), 1),
            'distance_km': round(float(w.get('distance_km') or 0), 2),
            'calories_kcal': int(w.get('calories_kcal') or 0),
            'start_str': st.strftime('%Y-%m-%d %H:%M') if hasattr(st, 'strftime') else (str(st or '')[:16]),
            'date_only': d_only,
            'source_app': w.get('source_app') or 'Health Connect',
            'posted_to_web': bool(w.get('synced_workout_id') or (d_only and d_only in posted_dates)),
        })

    return {
        'items': items,
        'total': total,
        'page': page,
        'per_page': per_page,
        'total_pages': total_pages,
        'sources': sources,
    }


def _build_health_sync_snapshot(con, username):
    profile = _get_or_create_sync_profile(con, username)
    set_actmin, admin_step_goal, _ = get_admin_activity_rules(con)
    today = date.today()
    start_7d = today - timedelta(days=6)

    with con.cursor() as cur:
        cur.execute("""
            SELECT step_date, steps, distance_km, calories_kcal, source_app
            FROM tb_daily_steps
            WHERE LOWER(mem_user) = LOWER(%s) AND step_date >= %s
            ORDER BY step_date ASC
        """, (username, start_7d))
        step_rows = cur.fetchall() or []

        # Check which recent dates already have a record in tb_workout_inputdata
        cur.execute("""
            SELECT wo_date FROM tb_workout_inputdata
            WHERE LOWER(mem_user) = LOWER(%s) AND wo_date >= %s
        """, (username, start_7d.isoformat()))
        posted_dates = {str(r['wo_date'])[:10] for r in (cur.fetchall() or [])}

    by_date = {}
    for r in step_rows:
        d_str = r['step_date'].isoformat() if hasattr(r['step_date'], 'isoformat') else str(r['step_date'])
        by_date[d_str] = {
            'date': d_str,
            'steps': int(r['steps'] or 0),
            'distance_km': round(float(r['distance_km'] or 0), 2),
            'calories_kcal': int(r['calories_kcal'] or 0),
            'source_app': r.get('source_app') or 'Health Connect',
            'posted_to_web': d_str in posted_dates,
        }

    days_7 = []
    total_steps_7d = 0
    for i in range(7):
        d = start_7d + timedelta(days=i)
        d_str = d.isoformat()
        item = by_date.get(d_str, {'date': d_str, 'steps': 0, 'distance_km': 0.0, 'calories_kcal': 0, 'source_app': '', 'posted_to_web': d_str in posted_dates})
        item['label'] = d.strftime('%d/%m')
        total_steps_7d += item['steps']
        days_7.append(item)

    today_item = by_date.get(today.isoformat(), {
        'date': today.isoformat(), 'steps': 0, 'distance_km': 0.0, 'calories_kcal': 0,
        'source_app': '', 'posted_to_web': today.isoformat() in posted_dates
    })

    wk_page = _query_synced_workouts_page(con, username, page=1, per_page=8)

    last_sync_str = ''
    if profile.get('last_sync_at'):
        ls = profile['last_sync_at']
        last_sync_str = ls.strftime('%Y-%m-%d %H:%M') if hasattr(ls, 'strftime') else str(ls)

    latest_metrics = get_latest_synced_health_metrics(con, username)
    return {
        'sync_token': profile['sync_token'],
        'hc_connected': bool(profile.get('hc_connected')),
        'huawei_connected': bool(profile.get('huawei_connected')),
        'auto_import_workout': bool(profile.get('auto_import_workout', 1)),
        'step_goal': int(admin_step_goal or profile.get('step_goal') or 10000),
        'admin_step_goal': int(admin_step_goal or 10000),
        'admin_min_minutes': int(round(set_actmin or 30)),
        'last_sync_at': last_sync_str,
        'last_source': profile.get('last_source') or '',
        'today': today_item,
        'days_7': days_7,
        'total_steps_7d': total_steps_7d,
        'avg_steps_7d': int(round(total_steps_7d / 7.0)),
        'workouts': wk_page['items'],
        'workouts_total': wk_page['total'],
        'workouts_page': wk_page['page'],
        'workouts_per_page': wk_page['per_page'],
        'workouts_total_pages': wk_page['total_pages'],
        'workout_sources': wk_page['sources'],
        'health_metrics': latest_metrics,
    }


@health_sync_bp.route('/api_health_sync/workouts')
def api_health_sync_workouts():
    if 'username' not in session:
        return jsonify({'status': 'error', 'message': 'Unauthorized'}), 401
    con = None
    try:
        con = get_db_connection()
        if not con:
            return jsonify({'status': 'error', 'message': 'Database unavailable'}), 500
        ensure_health_sync_tables(con)
        page = request.args.get('page', 1, type=int)
        per_page = request.args.get('per_page', 8, type=int)
        q = request.args.get('q', '', type=str)
        source = request.args.get('source', '', type=str)
        status_f = request.args.get('status', '', type=str)
        res = _query_synced_workouts_page(con, session['username'], page=page, per_page=per_page, q=q, source=source, status_filter=status_f)
        return jsonify({'status': 'success', **res})
    finally:
        if con:
            close_db_connection(con)


@health_sync_bp.route('/health_sync')
def health_sync_page():
    if 'username' not in session:
        return redirect(url_for('user.Login'))
    username = session['username']
    con = None
    try:
        con = get_db_connection()
        if not con:
            return "Database unavailable", 500
        ensure_health_sync_tables(con)
        snap = _build_health_sync_snapshot(con, username)
        proto = (request.headers.get('X-Forwarded-Proto') or request.scheme or 'https').split(',')[0].strip().lower()
        host = (request.headers.get('X-Forwarded-Host') or request.host or '').split(',')[0].strip()
        is_local = host.startswith('127.0.0.1') or host.startswith('localhost')
        if not is_local:
            proto = 'https'
        origin = f"{proto}://{host}" if host else request.url_root.rstrip('/')
        return render_template(
            'health_sync.html',
            headername='เชื่อมต่อแอปสุขภาพ & ซิงก์ก้าวเดิน',
            sync_data=snap,
            api_origin=origin,
            today_str=date.today().isoformat(),
        )
    finally:
        if con:
            close_db_connection(con)


@health_sync_bp.route('/api_health_sync/status')
def api_health_sync_status():
    if 'username' not in session:
        return jsonify({'status': 'error', 'message': 'Unauthorized'}), 401
    con = None
    try:
        con = get_db_connection()
        if not con:
            return jsonify({'status': 'error', 'message': 'Database unavailable'}), 500
        ensure_health_sync_tables(con)
        snap = _build_health_sync_snapshot(con, session['username'])
        return jsonify({'status': 'success', 'data': snap})
    finally:
        if con:
            close_db_connection(con)


@health_sync_bp.route('/api_health_sync/push', methods=['POST'])
@csrf.exempt
@limiter.limit("30 per minute")
def api_health_sync_push():
    """
    Token-authenticated endpoint called by Android Native Health Connect Bridge,
    Huawei Health bridge, or iOS Apple Health Shortcuts.
    Auto-posts real daily workouts/steps to tb_workout_inputdata when enabled.
    """
    data = request.get_json(silent=True) or {}
    token = (request.headers.get('X-Sync-Token') or data.get('token') or '').strip()

    con = None
    try:
        con = get_db_connection()
        if not con:
            return jsonify({'status': 'error', 'message': 'Database unavailable'}), 500
        ensure_health_sync_tables(con)

        username = None
        auto_import = True
        if token:
            with con.cursor() as cur:
                cur.execute("SELECT mem_user, auto_import_workout FROM tb_health_sync_tokens WHERE sync_token = %s LIMIT 1", (token,))
                row = cur.fetchone()
                if row:
                    username = row['mem_user']
                    auto_import = bool(row.get('auto_import_workout', 1))
        elif 'username' in session:
            username = session['username']
            prof = _get_or_create_sync_profile(con, username)
            auto_import = bool(prof.get('auto_import_workout', 1))

        if not username:
            return jsonify({'status': 'error', 'message': 'Invalid or missing sync token'}), 401

        source = (data.get('source') or 'Health Connect').strip()[:120]
        daily_steps = data.get('daily_steps') or []
        workouts = data.get('workouts') or []
        health_metrics = data.get('health_metrics') or []

        set_actmin, admin_step_goal, set_lastdate = get_admin_activity_rules(con)

        synced_days = 0
        synced_workouts = 0
        synced_metrics = 0
        auto_posted_count = 0
        workouts_by_date = {}

        with con.cursor() as cur:
            for item in daily_steps[:31]:
                d_obj = _parse_date_str(item.get('date'))
                if not d_obj:
                    continue
                steps = max(0, min(250000, int(float(item.get('steps') or 0))))
                dist_km = max(0.0, min(500.0, round(float(item.get('distance_km') or 0), 2)))
                kcal = max(0, min(25000, int(float(item.get('calories_kcal') or 0))))
                src_app = (item.get('source_app') or source).strip()[:120]

                cur.execute("""
                    INSERT INTO tb_daily_steps (mem_user, step_date, steps, distance_km, calories_kcal, source_app)
                    VALUES (%s, %s, %s, %s, %s, %s)
                    ON DUPLICATE KEY UPDATE
                        source_app = IF(VALUES(steps) >= steps AND VALUES(steps) > 0, VALUES(source_app), source_app),
                        steps = GREATEST(steps, VALUES(steps)),
                        distance_km = GREATEST(distance_km, VALUES(distance_km)),
                        calories_kcal = GREATEST(calories_kcal, VALUES(calories_kcal))
                """, (username, d_obj, steps, dist_km, kcal, src_app))
                synced_days += 1

            for w in workouts[:50]:
                ext_id = str(w.get('external_id') or '').strip()[:128] or f"wk_{secrets.token_hex(8)}"
                act_type = (w.get('activity_type') or 'workout').strip()[:64]
                title = (w.get('title') or act_type.title()).strip()[:160]
                dur = max(0.0, min(1440.0, round(float(w.get('duration_min') or 0), 1)))
                dist = max(0.0, min(500.0, round(float(w.get('distance_km') or 0), 2)))
                kcal = max(0, min(20000, int(float(w.get('calories_kcal') or 0))))
                st_dt = _parse_iso_dt(w.get('start_time'))
                en_dt = _parse_iso_dt(w.get('end_time'))
                src_app = (w.get('source_app') or source).strip()[:120]

                wo_id = None
                if st_dt:
                    d_key = st_dt.strftime('%Y-%m-%d')
                    agg = workouts_by_date.setdefault(d_key, {'dur': 0.0, 'dist': 0.0, 'src': src_app})
                    agg['dur'] += dur
                    agg['dist'] += dist
                    if auto_import and dur >= set_actmin:
                        wo_id, created = _auto_post_to_web_workout(
                            con, username, d_key, dur, dist,
                            f"{src_app} ({title})", max_backdate_days=set_lastdate
                        )
                        if created:
                            auto_posted_count += 1

                cur.execute("""
                    INSERT INTO tb_synced_workouts
                    (mem_user, external_id, activity_type, title, duration_min, distance_km, calories_kcal, start_time, end_time, source_app, synced_workout_id)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    ON DUPLICATE KEY UPDATE
                        title = VALUES(title),
                        duration_min = GREATEST(duration_min, VALUES(duration_min)),
                        distance_km = GREATEST(distance_km, VALUES(distance_km)),
                        calories_kcal = GREATEST(calories_kcal, VALUES(calories_kcal)),
                        source_app = VALUES(source_app),
                        synced_workout_id = COALESCE(synced_workout_id, VALUES(synced_workout_id))
                """, (username, ext_id, act_type, title, dur, dist, kcal, st_dt, en_dt, src_app, wo_id))
                synced_workouts += 1

            # Aggregate multi-session workouts on the same day -> max 1 daily score if total >= set_actmin
            if auto_import:
                for d_key, agg in workouts_by_date.items():
                    if agg['dur'] >= set_actmin:
                        wo_id, created = _auto_post_to_web_workout(
                            con, username, d_key, agg['dur'], agg['dist'],
                            agg['src'], max_backdate_days=set_lastdate
                        )
                        if created:
                            auto_posted_count += 1

            # Auto-record ANY synced day within backdate window whose steps >= Admin's set_daily_step_goal (default 10,000)
            # Strict 1-record-per-day rule guarantees max 1 daily score even if user also did workouts!
            if auto_import:
                for item in daily_steps[:31]:
                    d_parsed = _parse_date_str(item.get('date'))
                    if not d_parsed:
                        continue
                    st_val = int(float(item.get('steps') or 0))
                    if st_val >= admin_step_goal:
                        est_min = max(int(round(set_actmin)), int(round(st_val / 100.0)))
                        est_km = round(float(item.get('distance_km') or (st_val * 0.00074)), 2)
                        step_src = f"{(item.get('source_app') or source).strip()} ({st_val:,} ก้าว)"
                        _, created = _auto_post_to_web_workout(
                            con, username, d_parsed.isoformat(), est_min, est_km,
                            step_src, max_backdate_days=set_lastdate
                        )
                        if created:
                            auto_posted_count += 1

            # Save comprehensive external health vitals & body metrics (weight, body fat, HR, BP, SpO2, sleep, water, BMR)
            def _opt_f(obj, key, lo, hi, dec=2):
                v = obj.get(key)
                if v is None or v == '':
                    return None
                try:
                    fv = float(v)
                    if lo <= fv <= hi:
                        return round(fv, dec) if dec > 0 else int(round(fv))
                except (TypeError, ValueError):
                    pass
                return None

            for hm in (health_metrics if isinstance(health_metrics, list) else [])[:31]:
                if not isinstance(hm, dict):
                    continue
                m_date = _parse_date_str(hm.get('date'))
                if not m_date:
                    continue
                w_kg = _opt_f(hm, 'weight_kg', 20, 350, 2)
                bf_p = _opt_f(hm, 'body_fat_pct', 2, 75, 2)
                mm_kg = _opt_f(hm, 'muscle_mass_kg', 10, 150, 2)
                hr_avg = _opt_f(hm, 'heart_rate_avg', 30, 230, 0)
                r_hr = _opt_f(hm, 'resting_hr', 30, 180, 0)
                bp_s = _opt_f(hm, 'bp_sys', 60, 260, 0)
                bp_d = _opt_f(hm, 'bp_dia', 30, 160, 0)
                spo2 = _opt_f(hm, 'spo2_pct', 50, 100, 1)
                slp_m = _opt_f(hm, 'sleep_min', 10, 1440, 0)
                wat_ml = _opt_f(hm, 'water_ml', 50, 15000, 0)
                bmr_k = _opt_f(hm, 'bmr_kcal', 500, 6000, 0)
                m_src = (hm.get('source_app') or source).strip()[:120]
                if not any(x is not None for x in (w_kg, bf_p, mm_kg, hr_avg, r_hr, bp_s, bp_d, spo2, slp_m, wat_ml, bmr_k)):
                    continue
                cur.execute("""
                    INSERT INTO tb_synced_health_metrics
                    (mem_user, metric_date, weight_kg, body_fat_pct, muscle_mass_kg,
                     heart_rate_avg, resting_hr, bp_sys, bp_dia, spo2_pct, sleep_min, water_ml, bmr_kcal, source_app)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    ON DUPLICATE KEY UPDATE
                        weight_kg = COALESCE(VALUES(weight_kg), weight_kg),
                        body_fat_pct = COALESCE(VALUES(body_fat_pct), body_fat_pct),
                        muscle_mass_kg = COALESCE(VALUES(muscle_mass_kg), muscle_mass_kg),
                        heart_rate_avg = COALESCE(VALUES(heart_rate_avg), heart_rate_avg),
                        resting_hr = COALESCE(VALUES(resting_hr), resting_hr),
                        bp_sys = COALESCE(VALUES(bp_sys), bp_sys),
                        bp_dia = COALESCE(VALUES(bp_dia), bp_dia),
                        spo2_pct = COALESCE(VALUES(spo2_pct), spo2_pct),
                        sleep_min = COALESCE(VALUES(sleep_min), sleep_min),
                        water_ml = GREATEST(COALESCE(water_ml, 0), COALESCE(VALUES(water_ml), 0)),
                        bmr_kcal = COALESCE(VALUES(bmr_kcal), bmr_kcal),
                        source_app = VALUES(source_app)
                """, (username, m_date, w_kg, bf_p, mm_kg, hr_avg, r_hr, bp_s, bp_d, spo2, slp_m, wat_ml, bmr_k, m_src))
                synced_metrics += 1

                # Progressive Auto-Bridge: pull ALL health vitals from external apps into tb_health_data
                # Whichever value arrives first fills in first; later syncs fill remaining NULL fields cleanly.
                if any(x is not None for x in (w_kg, bf_p, mm_kg, bp_s, bp_d, bmr_k, hr_avg, r_hr, spo2, slp_m, wat_ml)):
                    try:
                        cur.execute("""
                            SELECT id, health_approvedby, source_app
                            FROM tb_health_data
                            WHERE LOWER(mem_fname) = LOWER(%s) AND DATE(recorded_at) = %s
                            ORDER BY (health_approvedby = 'HealthSyncAuto') DESC, id DESC
                            LIMIT 1
                        """, (username, m_date))
                        ex_hd = cur.fetchone()

                        def _merge_sources(old_s, new_s):
                            parts = []
                            for chunk in (str(old_s or ''), str(new_s or '')):
                                for item in chunk.split(','):
                                    it = item.strip()
                                    if it and it.lower() not in [p.lower() for p in parts]:
                                        parts.append(it)
                            return ', '.join(parts)[:120] if parts else ''

                        if ex_hd:
                            merged_src = _merge_sources(ex_hd.get('source_app'), m_src)
                            auto_note = f"Auto-sync จาก {merged_src or m_src}"[:250]
                            is_auto_row = (ex_hd.get('health_approvedby') == 'HealthSyncAuto')
                            if is_auto_row:
                                cur.execute("""
                                    UPDATE tb_health_data
                                    SET weight = COALESCE(%s, weight),
                                        bp_sys = COALESCE(%s, bp_sys),
                                        bp_dia = COALESCE(%s, bp_dia),
                                        body_fat = COALESCE(%s, body_fat),
                                        muscle_mass = COALESCE(%s, muscle_mass),
                                        bmr = COALESCE(%s, bmr),
                                        heart_rate_avg = COALESCE(%s, heart_rate_avg),
                                        resting_hr = COALESCE(%s, resting_hr),
                                        spo2_pct = COALESCE(%s, spo2_pct),
                                        sleep_min = COALESCE(%s, sleep_min),
                                        water_ml = GREATEST(COALESCE(water_ml, 0), COALESCE(%s, 0)),
                                        source_app = %s,
                                        health_comment = %s
                                    WHERE id = %s
                                """, (w_kg, bp_s, bp_d, bf_p, mm_kg, bmr_k, hr_avg, r_hr, spo2, slp_m, wat_ml, merged_src, auto_note, ex_hd['id']))
                            else:
                                # Manual/photo row: only fill NULL/empty fields without overwriting user's manual entries!
                                cur.execute("""
                                    UPDATE tb_health_data
                                    SET weight = COALESCE(weight, %s),
                                        bp_sys = COALESCE(bp_sys, %s),
                                        bp_dia = COALESCE(bp_dia, %s),
                                        body_fat = COALESCE(body_fat, %s),
                                        muscle_mass = COALESCE(muscle_mass, %s),
                                        bmr = COALESCE(bmr, %s),
                                        heart_rate_avg = COALESCE(heart_rate_avg, %s),
                                        resting_hr = COALESCE(resting_hr, %s),
                                        spo2_pct = COALESCE(spo2_pct, %s),
                                        sleep_min = COALESCE(sleep_min, %s),
                                        water_ml = COALESCE(water_ml, %s),
                                        source_app = %s
                                    WHERE id = %s
                                """, (w_kg, bp_s, bp_d, bf_p, mm_kg, bmr_k, hr_avg, r_hr, spo2, slp_m, wat_ml, merged_src, ex_hd['id']))
                        else:
                            auto_note = f"Auto-sync จาก {m_src}"[:250]
                            rec_dt = f"{m_date} {datetime.now().strftime('%H:%M:%S')}"
                            cur.execute("""
                                INSERT INTO tb_health_data
                                    (mem_fname, weight, bp_sys, bp_dia, body_fat, muscle_mass, bmr,
                                     heart_rate_avg, resting_hr, spo2_pct, sleep_min, water_ml, source_app,
                                     recorded_at, health_status, health_approvedby, health_comment)
                                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 1, 'HealthSyncAuto', %s)
                            """, (username, w_kg, bp_s, bp_d, bf_p, mm_kg, bmr_k, hr_avg, r_hr, spo2, slp_m, wat_ml, m_src[:120], rec_dt, auto_note))
                    except Exception as _hd_err:
                        logger.warning(f"Auto-bridge tb_health_data failed for {username} {m_date}: {_hd_err}")

            sources_detected = data.get('sources_detected') or []
            if isinstance(sources_detected, list) and sources_detected:
                clean_srcs = [str(s).strip() for s in sources_detected if str(s).strip()]
                if clean_srcs and source.lower() in ('health connect', 'health_connect', ''):
                    source = ', '.join(clean_srcs[:3])[:120]

            all_src_text = ' '.join(
                [source]
                + [str(x.get('source_app', '')) for x in (daily_steps + workouts)]
                + ([str(s) for s in sources_detected] if isinstance(sources_detected, list) else [])
            ).lower()

            is_huawei = 1 if 'huawei' in all_src_text else 0
            hc_keywords = (
                'health connect', 'health_connect', 'samsung', 'shealth',
                'google fit', 'garmin', 'strava', 'xiaomi', 'mi fitness', 'mi scale',
                'zepp', 'zepp life', 'amazfit', 'withings', 'wiscale', 'fitbit',
                'huawei', 'heytap', 'oppo', 'wear'
            )
            is_hc = 1 if (data.get('via') == 'health_connect' or any(k in all_src_text for k in hc_keywords)) else 0

            cur.execute("""
                UPDATE tb_health_sync_tokens
                SET hc_connected = GREATEST(hc_connected, %s),
                    huawei_connected = GREATEST(huawei_connected, %s),
                    last_sync_at = NOW(),
                    last_source = %s
                WHERE LOWER(mem_user) = LOWER(%s)
            """, (is_hc, is_huawei, source, username))
        con.commit()

        logger.info(
            "HEALTH_SYNC_PUSH user=%s source=%s days=%s workouts=%s auto_posted=%s",
            username, source, synced_days, synced_workouts, auto_posted_count,
        )

        snap = _build_health_sync_snapshot(con, username)
        return jsonify({
            'status': 'success',
            'synced_days': synced_days,
            'synced_workouts': synced_workouts,
            'synced_metrics': synced_metrics,
            'auto_posted': auto_posted_count,
            'admin_step_goal': admin_step_goal,
            'today_steps': snap['today']['steps'],
            'message': f'ซิงก์สำเร็จ ({synced_days} วัน, {synced_workouts} กิจกรรม, {synced_metrics} ค่าสุขภาพ)',
            'data': snap,
        })
    finally:
        if con:
            close_db_connection(con)


@health_sync_bp.route('/api_health_sync/diag', methods=['POST'])
@csrf.exempt
@limiter.limit("30 per minute")
def api_health_sync_diag():
    """Lightweight diagnostic telemetry endpoint for Android Health Connect bridge (requires sync token or session)."""
    data = request.get_json(silent=True) or {}
    token = (request.headers.get('X-Sync-Token') or data.get('token') or '').strip()

    def _safe_int(val, default=0):
        try:
            return int(val)
        except (TypeError, ValueError):
            return default

    stage = str(data.get('stage') or 'unknown')[:40]
    sdk_int = _safe_int(data.get('sdk_int'), 0)
    hc_status = _safe_int(data.get('hc_status'), 0)
    app_version = str(data.get('app_version') or '')[:32]
    selected_app = str(data.get('selected_app') or 'all')[:40]
    granted_perms = str(data.get('granted_perms') or '')[:255]
    steps_today = _safe_int(data.get('steps_today'), 0)
    workouts_count = _safe_int(data.get('workouts_count'), 0)
    sources_seen = str(data.get('sources_seen') or '')[:255]
    detail = str(data.get('detail') or '')[:1500]

    con = None
    mem_user = session.get('username') or ''
    if not token and not mem_user:
        return jsonify({'status': 'error', 'message': 'Unauthorized'}), 401

    try:
        con = get_db_connection()
        if con:
            ensure_health_sync_tables(con)
            with con.cursor() as cur:
                if token:
                    cur.execute("SELECT mem_user FROM tb_health_sync_tokens WHERE sync_token = %s LIMIT 1", (token,))
                    row = cur.fetchone()
                    if row and row.get('mem_user'):
                        mem_user = row['mem_user']
                if not mem_user:
                    return jsonify({'status': 'error', 'message': 'Invalid sync token'}), 401
                cur.execute("""
                    INSERT INTO tb_health_sync_diag
                    (mem_user, stage, sdk_int, hc_status, app_version, selected_app,
                     granted_perms, steps_today, workouts_count, sources_seen, detail)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """, (
                    mem_user, stage, sdk_int, hc_status, app_version, selected_app,
                    granted_perms, steps_today, workouts_count, sources_seen, detail
                ))
            con.commit()
    except Exception as exc:
        logger.warning("HEALTH_SYNC_DIAG error: %s", exc)
    finally:
        if con:
            close_db_connection(con)

    logger.info(
        "HEALTH_SYNC_DIAG user=%s stage=%s ver=%s sdk=%s hc=%s app=%s perms=[%s] steps=%s wk=%s srcs=[%s] detail=%s",
        mem_user, stage, app_version, sdk_int, hc_status, selected_app,
        granted_perms, steps_today, workouts_count, sources_seen, detail[:240],
    )
    return jsonify({'status': 'ok'})


@health_sync_bp.route('/api_health_sync/post_to_web', methods=['POST'])
def api_health_sync_post_to_web():
    """1-click post a synced workout or daily steps into tb_workout_inputdata."""
    if 'username' not in session:
        return jsonify({'status': 'error', 'message': 'Unauthorized'}), 401
    username = session['username']
    data = request.get_json(silent=True) or {}
    wid = data.get('workout_id')
    step_date = (data.get('step_date') or '').strip()[:10]

    con = None
    try:
        con = get_db_connection()
        if not con:
            return jsonify({'status': 'error', 'message': 'Database unavailable'}), 500
        ensure_health_sync_tables(con)

        wo_date = None
        wo_min = 0
        wo_km = 0.0
        with con.cursor() as cur:
            if wid:
                cur.execute("""
                    SELECT id, duration_min, distance_km, start_time
                    FROM tb_synced_workouts
                    WHERE id = %s AND LOWER(mem_user) = LOWER(%s) LIMIT 1
                """, (int(wid), username))
                w = cur.fetchone()
                if not w:
                    return jsonify({'status': 'error', 'message': 'ไม่พบกิจกรรมนี้'}), 404
                st = w.get('start_time')
                wo_date = st.strftime('%Y-%m-%d') if hasattr(st, 'strftime') else date.today().isoformat()
                wo_min = max(10, int(round(float(w.get('duration_min') or 20))))
                wo_km = float(w.get('distance_km') or 0)
            elif step_date:
                cur.execute("""
                    SELECT step_date, steps, distance_km
                    FROM tb_daily_steps
                    WHERE step_date = %s AND LOWER(mem_user) = LOWER(%s) LIMIT 1
                """, (step_date, username))
                s = cur.fetchone()
                if not s or int(s.get('steps') or 0) < 500:
                    return jsonify({'status': 'error', 'message': 'ยังไม่มีข้อมูลก้าวเดินเพียงพอในวันนี้'}), 400
                wo_date = step_date
                wo_min = max(10, int(round(int(s['steps']) / 100.0)))
                wo_km = float(s.get('distance_km') or round(int(s['steps']) * 0.00074, 2))
            else:
                return jsonify({'status': 'error', 'message': 'ข้อมูลไม่ครบถ้วน'}), 400

            wo_id, _ = _auto_post_to_web_workout(con, username, wo_date, wo_min, wo_km)
            if wid and wo_id:
                cur.execute("UPDATE tb_synced_workouts SET synced_workout_id = %s WHERE id = %s", (wo_id, int(wid)))
        con.commit()
        snap = _build_health_sync_snapshot(con, username)
        return jsonify({
            'status': 'success',
            'wo_id': wo_id,
            'message': f'นำข้อมูลวันที่ {wo_date} ({wo_min} นาที • {wo_km:.2f} km) ลงบันทึกออกกำลังกายเรียบร้อยแล้ว!',
            'data': snap,
        })
    finally:
        if con:
            close_db_connection(con)


@health_sync_bp.route('/api_health_sync/settings', methods=['POST'])
def api_health_sync_settings():
    if 'username' not in session:
        return jsonify({'status': 'error', 'message': 'Unauthorized'}), 401
    username = session['username']
    data = request.get_json(silent=True) or {}
    action = (data.get('action') or 'update').strip()

    con = None
    try:
        con = get_db_connection()
        if not con:
            return jsonify({'status': 'error', 'message': 'Database unavailable'}), 500
        ensure_health_sync_tables(con)
        _get_or_create_sync_profile(con, username)

        with con.cursor() as cur:
            if action == 'regenerate_token':
                new_tok = secrets.token_hex(24)
                cur.execute("UPDATE tb_health_sync_tokens SET sync_token = %s WHERE LOWER(mem_user) = LOWER(%s)", (new_tok, username))
            elif action == 'disconnect_hc':
                cur.execute("UPDATE tb_health_sync_tokens SET hc_connected = 0 WHERE LOWER(mem_user) = LOWER(%s)", (username,))
            elif action == 'disconnect_huawei':
                cur.execute("UPDATE tb_health_sync_tokens SET huawei_connected = 0 WHERE LOWER(mem_user) = LOWER(%s)", (username,))
            else:
                step_goal = max(1000, min(100000, int(data.get('step_goal') or 10000)))
                auto_imp = 1 if data.get('auto_import_workout', True) else 0
                cur.execute("""
                    UPDATE tb_health_sync_tokens
                    SET step_goal = %s, auto_import_workout = %s
                    WHERE LOWER(mem_user) = LOWER(%s)
                """, (step_goal, auto_imp, username))
        con.commit()
        snap = _build_health_sync_snapshot(con, username)
        return jsonify({'status': 'success', 'data': snap})
    finally:
        if con:
            close_db_connection(con)


@health_sync_bp.route('/api_health_sync/import_file', methods=['POST'])
@limiter.limit("15 per minute")
def api_health_sync_import_file():
    """Import Huawei Health / Garmin / Strava exported GPX, TCX, or CSV workout & step files."""
    if 'username' not in session:
        return jsonify({'status': 'error', 'message': 'Unauthorized'}), 401
    username = session['username']
    f = request.files.get('file')
    source_label = (request.form.get('source') or 'Huawei Health').strip()[:120]
    if not f or not f.filename:
        return jsonify({'status': 'error', 'message': 'กรุณาเลือกไฟล์ .GPX, .TCX หรือ .CSV'}), 400

    fname = f.filename.lower()
    raw = f.read(10 * 1024 * 1024)
    workouts = []
    daily_steps = []

    try:
        text = raw.decode('utf-8-sig', errors='ignore')
        if fname.endswith('.gpx'):
            root = ET.fromstring(text)
            pts = []
            for el in root.iter():
                if el.tag.endswith('trkpt'):
                    lat = float(el.attrib.get('lat', 0))
                    lon = float(el.attrib.get('lon', 0))
                    t_el = None
                    for child in el:
                        if child.tag.endswith('time') and child.text:
                            t_el = _parse_iso_dt(child.text)
                    pts.append((lat, lon, t_el))
            dist_km = 0.0
            for i in range(1, len(pts)):
                dist_km += _haversine_km(pts[i - 1][0], pts[i - 1][1], pts[i][0], pts[i][1])
            times = [p[2] for p in pts if p[2] is not None]
            st_dt = min(times) if times else datetime.now()
            en_dt = max(times) if times else st_dt
            dur_min = max(1.0, round((en_dt - st_dt).total_seconds() / 60.0, 1)) if len(times) >= 2 else 30.0
            kcal = int(round(dist_km * 62)) if dist_km > 0 else int(round(dur_min * 6))
            workouts.append({
                'external_id': f"gpx_{st_dt.strftime('%Y%m%d%H%M')}_{round(dist_km, 2)}",
                'activity_type': 'running' if dist_km >= 1.5 else 'walking',
                'title': f'{source_label} GPX Activity',
                'duration_min': dur_min,
                'distance_km': round(dist_km, 2),
                'calories_kcal': kcal,
                'start_time': st_dt.isoformat(),
                'end_time': en_dt.isoformat(),
                'source_app': source_label,
            })
        elif fname.endswith('.tcx'):
            root = ET.fromstring(text)
            for act in root.iter():
                if act.tag.endswith('Activity'):
                    sport = act.attrib.get('Sport', 'Workout')
                    st_dt = None
                    dur_sec = 0.0
                    dist_m = 0.0
                    kcal = 0
                    for sub in act.iter():
                        if sub.tag.endswith('Id') and sub.text and not st_dt:
                            st_dt = _parse_iso_dt(sub.text)
                        elif sub.tag.endswith('TotalTimeSeconds') and sub.text:
                            dur_sec += float(sub.text)
                        elif sub.tag.endswith('DistanceMeters') and sub.text:
                            dist_m += float(sub.text)
                        elif sub.tag.endswith('Calories') and sub.text:
                            kcal += int(float(sub.text))
                    st_dt = st_dt or datetime.now()
                    workouts.append({
                        'external_id': f"tcx_{st_dt.strftime('%Y%m%d%H%M')}_{int(dist_m)}",
                        'activity_type': sport.lower(),
                        'title': f'{source_label} • {sport}',
                        'duration_min': round(dur_sec / 60.0, 1) if dur_sec > 0 else 20.0,
                        'distance_km': round(dist_m / 1000.0, 2),
                        'calories_kcal': kcal,
                        'start_time': st_dt.isoformat(),
                        'end_time': (st_dt + timedelta(seconds=dur_sec)).isoformat(),
                        'source_app': source_label,
                    })
        elif fname.endswith('.csv'):
            lines = [ln for ln in text.splitlines() if ln.strip()]
            # Samsung Health CSV exports often have a metadata comment line before headers
            if lines and ('com.samsung.' in lines[0].lower() or len(lines[0].split(',')) <= 2) and len(lines) > 1:
                lines = lines[1:]
            reader = csv.DictReader(io.StringIO('\n'.join(lines)))
            for row in reader:
                low = {str(k or '').strip().lower(): str(v or '').strip() for k, v in row.items()}
                d_raw = (
                    low.get('date') or low.get('step_date') or low.get('day')
                    or low.get('day_time') or low.get('activity date') or low.get('start_time')
                    or low.get('วันที่') or ''
                )
                # Samsung Health day_time can be epoch ms
                if d_raw.isdigit() and len(d_raw) >= 12:
                    try:
                        d_obj = datetime.fromtimestamp(int(d_raw) / 1000.0, BKK_TZ).date()
                    except Exception:
                        d_obj = None
                else:
                    d_obj = _parse_date_str(d_raw)
                s_raw = (
                    low.get('steps') or low.get('step_count') or low.get('step')
                    or low.get('count') or low.get('total steps') or low.get('ก้าว') or ''
                )
                if d_obj and s_raw:
                    st_val = int(float(s_raw.replace(',', '')))
                    dist_m = float((low.get('distance(m)') or low.get('distance_m') or '0').replace(',', '') or 0)
                    dist_km = float((low.get('distance_km') or low.get('distance(km)') or low.get('distance') or '0').replace(',', '') or 0)
                    if dist_km <= 0 and dist_m > 0:
                        dist_km = round(dist_m / 1000.0, 2)
                    elif dist_km > 100:  # likely meters in generic/Samsung 'distance' column
                        dist_km = round(dist_km / 1000.0, 2)
                    elif dist_km <= 0 and st_val > 0:
                        dist_km = round(st_val * 0.00074, 2)
                    kcal_raw = (
                        low.get('calories') or low.get('calories_kcal')
                        or low.get('calorie(kcal)') or low.get('calorie')
                        or low.get('calories burned') or '0'
                    )
                    kcal_val = int(float(kcal_raw.replace(',', '') or 0)) or int(round(st_val * 0.042))
                    daily_steps.append({
                        'date': d_obj.isoformat(),
                        'steps': st_val,
                        'distance_km': round(dist_km, 2),
                        'calories_kcal': kcal_val,
                        'source_app': source_label,
                    })
        elif fname.endswith('.json'):
            parsed = json.loads(text)
            items = parsed if isinstance(parsed, list) else (parsed.get('daily_steps') or parsed.get('workouts') or parsed.get('data') or [parsed])
            for obj in items:
                if not isinstance(obj, dict):
                    continue
                if 'steps' in obj or 'stepCount' in obj or 'totalSteps' in obj:
                    d_obj = _parse_date_str(obj.get('date') or obj.get('startTime') or obj.get('day'))
                    st_val = int(float(obj.get('steps') or obj.get('stepCount') or obj.get('totalSteps') or 0))
                    if d_obj and st_val > 0:
                        d_m = float(obj.get('totalDistance') or obj.get('distance_m') or 0)
                        d_km = float(obj.get('distance_km') or (d_m / 1000.0 if d_m > 0 else st_val * 0.00074))
                        daily_steps.append({
                            'date': d_obj.isoformat(),
                            'steps': st_val,
                            'distance_km': round(d_km, 2),
                            'calories_kcal': int(float(obj.get('calories_kcal') or obj.get('totalCalories') or (st_val * 0.042))),
                            'source_app': source_label,
                        })
                elif 'duration_min' in obj or 'totalTime' in obj:
                    st_dt = _parse_iso_dt(obj.get('start_time') or obj.get('startTime')) or datetime.now()
                    dur_m = float(obj.get('duration_min') or (float(obj.get('totalTime') or 0) / 60000.0))
                    dist_k = float(obj.get('distance_km') or (float(obj.get('totalDistance') or 0) / 1000.0))
                    workouts.append({
                        'external_id': str(obj.get('external_id') or f"json_{st_dt.strftime('%Y%m%d%H%M')}_{int(dur_m)}"),
                        'activity_type': str(obj.get('activity_type') or obj.get('sportType') or 'workout'),
                        'title': str(obj.get('title') or f'{source_label} Workout'),
                        'duration_min': round(max(1.0, dur_m), 1),
                        'distance_km': round(max(0.0, dist_k), 2),
                        'calories_kcal': int(float(obj.get('calories_kcal') or obj.get('totalCalories') or 0)),
                        'start_time': st_dt.isoformat(),
                        'end_time': (st_dt + timedelta(minutes=max(1.0, dur_m))).isoformat(),
                        'source_app': source_label,
                    })
        else:
            return jsonify({'status': 'error', 'message': 'รองรับเฉพาะไฟล์ .GPX, .TCX, .CSV และ .JSON'}), 400
    except Exception as e:
        return jsonify({'status': 'error', 'message': f'อ่านไฟล์ไม่สำเร็จ: {e}'}), 400

    if not workouts and not daily_steps:
        return jsonify({'status': 'error', 'message': 'ไม่พบข้อมูลก้าวเดินหรือกิจกรรมในไฟล์ที่อัปโหลด'}), 400

    con = None
    try:
        con = get_db_connection()
        if not con:
            return jsonify({'status': 'error', 'message': 'Database unavailable'}), 500
        ensure_health_sync_tables(con)
        prof = _get_or_create_sync_profile(con, username)
        auto_import = bool(prof.get('auto_import_workout', 1))

        with con.cursor() as cur:
            for item in daily_steps[:31]:
                try:
                    d_obj = datetime.strptime(item['date'], '%Y-%m-%d').date()
                except ValueError:
                    continue
                cur.execute("""
                    INSERT INTO tb_daily_steps (mem_user, step_date, steps, distance_km, calories_kcal, source_app)
                    VALUES (%s, %s, %s, %s, %s, %s)
                    ON DUPLICATE KEY UPDATE
                        steps = GREATEST(steps, VALUES(steps)),
                        distance_km = GREATEST(distance_km, VALUES(distance_km)),
                        calories_kcal = GREATEST(calories_kcal, VALUES(calories_kcal)),
                        source_app = VALUES(source_app)
                """, (username, d_obj, item['steps'], item['distance_km'], item['calories_kcal'], source_label))
            set_actmin, admin_step_goal, set_lastdate = get_admin_activity_rules(con)
            for w in workouts[:30]:
                st_dt = _parse_iso_dt(w['start_time'])
                wo_id = None
                if auto_import and w['duration_min'] >= set_actmin and st_dt:
                    wo_id, _ = _auto_post_to_web_workout(con, username, st_dt.strftime('%Y-%m-%d'), w['duration_min'], w['distance_km'], source_label, max_backdate_days=set_lastdate)
                cur.execute("""
                    INSERT INTO tb_synced_workouts
                    (mem_user, external_id, activity_type, title, duration_min, distance_km, calories_kcal, start_time, end_time, source_app, synced_workout_id)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    ON DUPLICATE KEY UPDATE
                        duration_min = VALUES(duration_min),
                        distance_km = VALUES(distance_km),
                        calories_kcal = VALUES(calories_kcal),
                        synced_workout_id = COALESCE(synced_workout_id, VALUES(synced_workout_id))
                """, (
                    username, w['external_id'], w['activity_type'], w['title'],
                    w['duration_min'], w['distance_km'], w['calories_kcal'],
                    st_dt, _parse_iso_dt(w['end_time']), source_label, wo_id
                ))
            is_hw = 1 if 'huawei' in source_label.lower() else 0
            cur.execute("""
                UPDATE tb_health_sync_tokens
                SET huawei_connected = GREATEST(huawei_connected, %s),
                    last_sync_at = NOW(),
                    last_source = %s
                WHERE LOWER(mem_user) = LOWER(%s)
            """, (is_hw, source_label, username))
        con.commit()
        snap = _build_health_sync_snapshot(con, username)
        return jsonify({
            'status': 'success',
            'message': f'นำเข้าข้อมูลจาก {source_label} สำเร็จ ({len(daily_steps)} วัน, {len(workouts)} กิจกรรม)',
            'data': snap,
        })
    finally:
        if con:
            close_db_connection(con)


@health_sync_bp.route('/api_health_sync/delete_workout/<int:wid>', methods=['POST'])
def api_health_sync_delete_workout(wid):
    if 'username' not in session:
        return jsonify({'status': 'error', 'message': 'Unauthorized'}), 401
    con = None
    try:
        con = get_db_connection()
        if not con:
            return jsonify({'status': 'error', 'message': 'Database unavailable'}), 500
        ensure_health_sync_tables(con)
        with con.cursor() as cur:
            cur.execute("DELETE FROM tb_synced_workouts WHERE id = %s AND LOWER(mem_user) = LOWER(%s)", (wid, session['username']))
        con.commit()
        snap = _build_health_sync_snapshot(con, session['username'])
        return jsonify({'status': 'success', 'data': snap})
    finally:
        if con:
            close_db_connection(con)
