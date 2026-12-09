import calendar
import io
import json
import logging
import math
import os
import re
import time
from datetime import datetime, date, timedelta, timezone
from PIL import Image, ImageOps

logger = logging.getLogger(__name__)
BKK_TZ = timezone(timedelta(hours=7))

_AUDIT_SCHEMA_MIGRATED = False
_V14_TABLES_READY = False
_AI_COACH_CACHE = {}
_AI_COACH_TTL_SEC = 6 * 3600  # 6 hours per user

try:
    import pytesseract
    from app.services.ai_service import OCR_AVAILABLE
except Exception:
    pytesseract = None
    OCR_AVAILABLE = False


def ensure_engagement_tables(con):
    """Create engagement, gamification, notification, goal, buddy, and audit log tables if missing."""
    with con.cursor() as cur:
        cur.execute("""
            CREATE TABLE IF NOT EXISTS tb_notifications (
                id INT AUTO_INCREMENT PRIMARY KEY,
                target_user VARCHAR(100) NOT NULL,
                actor_user VARCHAR(100) DEFAULT NULL,
                n_type VARCHAR(40) NOT NULL DEFAULT 'info',
                title VARCHAR(200) NOT NULL,
                body VARCHAR(500) DEFAULT NULL,
                link_url VARCHAR(255) DEFAULT NULL,
                is_read TINYINT(1) NOT NULL DEFAULT 0,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                INDEX idx_notif_target (target_user, is_read, created_at)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
        """)

        cur.execute("""
            CREATE TABLE IF NOT EXISTS tb_team_challenges (
                id INT AUTO_INCREMENT PRIMARY KEY,
                title VARCHAR(200) NOT NULL,
                description VARCHAR(500) DEFAULT NULL,
                metric_type VARCHAR(30) NOT NULL DEFAULT 'distance',
                target_value FLOAT NOT NULL DEFAULT 1000,
                start_date DATE NOT NULL,
                end_date DATE NOT NULL,
                is_active TINYINT(1) NOT NULL DEFAULT 1,
                created_by VARCHAR(100) DEFAULT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
        """)

        cur.execute("""
            CREATE TABLE IF NOT EXISTS tb_streak_freezes (
                id INT AUTO_INCREMENT PRIMARY KEY,
                mem_user VARCHAR(100) NOT NULL,
                freeze_date DATE NOT NULL,
                reason VARCHAR(255) DEFAULT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                UNIQUE KEY uq_freeze_user_date (mem_user, freeze_date),
                INDEX idx_freeze_user (mem_user, freeze_date)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
        """)

        cur.execute("""
            CREATE TABLE IF NOT EXISTS tb_health_goals (
                mem_user VARCHAR(100) PRIMARY KEY,
                target_weight FLOAT DEFAULT NULL,
                target_body_fat FLOAT DEFAULT NULL,
                target_weekly_mins INT DEFAULT NULL,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
        """)

        cur.execute("""
            CREATE TABLE IF NOT EXISTS tb_audit_logs (
                id INT AUTO_INCREMENT PRIMARY KEY,
                actor_user VARCHAR(100) NOT NULL,
                action_type VARCHAR(50) NOT NULL,
                target_table VARCHAR(80) NOT NULL,
                target_id VARCHAR(80) DEFAULT NULL,
                summary VARCHAR(500) NOT NULL,
                ip_address VARCHAR(64) DEFAULT '',
                user_agent VARCHAR(255) DEFAULT '',
                severity VARCHAR(20) NOT NULL DEFAULT 'info',
                meta_json TEXT DEFAULT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                INDEX idx_audit_created (created_at),
                INDEX idx_audit_action (action_type),
                INDEX idx_audit_actor (actor_user)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
        """)

        global _AUDIT_SCHEMA_MIGRATED
        if not _AUDIT_SCHEMA_MIGRATED:
            cur.execute("SHOW COLUMNS FROM tb_audit_logs")
            existing_cols = {r['Field'] for r in (cur.fetchall() or [])}
            if 'ip_address' not in existing_cols:
                cur.execute("ALTER TABLE tb_audit_logs ADD COLUMN ip_address VARCHAR(64) DEFAULT '' AFTER summary")
            if 'user_agent' not in existing_cols:
                cur.execute("ALTER TABLE tb_audit_logs ADD COLUMN user_agent VARCHAR(255) DEFAULT '' AFTER ip_address")
            if 'severity' not in existing_cols:
                cur.execute("ALTER TABLE tb_audit_logs ADD COLUMN severity VARCHAR(20) NOT NULL DEFAULT 'info' AFTER user_agent")
            if 'meta_json' not in existing_cols:
                cur.execute("ALTER TABLE tb_audit_logs ADD COLUMN meta_json TEXT DEFAULT NULL AFTER severity")
            _AUDIT_SCHEMA_MIGRATED = True

        cur.execute("""
            CREATE TABLE IF NOT EXISTS tb_workout_buddies (
                id INT AUTO_INCREMENT PRIMARY KEY,
                workout_id INT NOT NULL,
                buddy_user VARCHAR(100) NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                UNIQUE KEY uq_wb (workout_id, buddy_user),
                INDEX idx_wb_buddy (buddy_user)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
        """)
    con.commit()


def create_notification(con, target_user, actor_user, n_type, title, body="", link_url="/dashboard"):
    """Insert a personal notification for target_user (skipping self-notifications)."""
    if not target_user or not con:
        return
    if actor_user and target_user.lower() == actor_user.lower():
        return
    try:
        ensure_engagement_tables(con)
        with con.cursor() as cur:
            cur.execute("""
                INSERT INTO tb_notifications (target_user, actor_user, n_type, title, body, link_url)
                VALUES (%s, %s, %s, %s, %s, %s)
            """, (target_user, actor_user, n_type, (title or "")[:200], (body or "")[:500], (link_url or "/dashboard")[:255]))
        con.commit()
    except Exception as e:
        print(f"create_notification error: {e}")


def _infer_audit_severity(action_type):
    a = (action_type or "").upper()
    if any(k in a for k in ("DELETE", "REJECT", "FAIL", "REMOVE", "BAN")):
        return "danger"
    if any(k in a for k in ("SETTING", "NOTIFY", "ANNOUNCE", "AUTO_GEN", "ARCHIVE", "RESET")):
        return "warning"
    if any(k in a for k in ("APPROVE", "CREATE", "ADD", "LOGIN", "ACTIVATE")):
        return "success"
    return "info"


def log_admin_action(con, actor_user, action_type, target_table, target_id, summary, severity=None, meta=None):
    """Record an admin/security audit trail entry with automatic IP, User-Agent, severity, and JSON metadata."""
    if not con or not actor_user:
        return
    try:
        ensure_engagement_tables(con)
        ip_addr = ""
        user_agent = ""
        try:
            from flask import has_request_context, request
            if has_request_context():
                xff = (request.headers.get("X-Forwarded-For") or "").strip()
                ip_addr = (xff.split(",")[0].strip() if xff else (request.remote_addr or "")).strip()[:64]
                user_agent = (request.headers.get("User-Agent") or "").strip()[:255]
        except Exception:
            pass

        sev = (severity or _infer_audit_severity(action_type))[:20]
        meta_str = None
        if meta is not None:
            try:
                meta_str = json.dumps(meta, ensure_ascii=False, default=str)[:3000]
            except Exception:
                meta_str = str(meta)[:1000]

        with con.cursor() as cur:
            cur.execute("""
                INSERT INTO tb_audit_logs
                    (actor_user, action_type, target_table, target_id, summary, ip_address, user_agent, severity, meta_json)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
            """, (
                str(actor_user)[:100],
                str(action_type or "ACTION")[:50],
                str(target_table or "-")[:80],
                str(target_id or "")[:80],
                str(summary or "")[:500],
                ip_addr,
                user_agent,
                sev,
                meta_str,
            ))
        con.commit()
    except Exception as e:
        print(f"log_admin_action error: {e}")


def get_streak_freeze_status(cur, mem_user, max_per_month=2):
    """Return monthly streak freeze usage and dates for mem_user."""
    today = date.today()
    cur.execute("""
        SELECT freeze_date, reason
        FROM tb_streak_freezes
        WHERE LOWER(mem_user) = LOWER(%s)
          AND YEAR(freeze_date) = %s AND MONTH(freeze_date) = %s
        ORDER BY freeze_date DESC
    """, (mem_user, today.year, today.month))
    rows = cur.fetchall() or []
    dates = [r['freeze_date'].strftime('%Y-%m-%d') if hasattr(r['freeze_date'], 'strftime') else str(r['freeze_date']) for r in rows]

    cur.execute("SELECT freeze_date FROM tb_streak_freezes WHERE LOWER(mem_user) = LOWER(%s)", (mem_user,))
    all_rows = cur.fetchall() or []
    all_dates = [r['freeze_date'].strftime('%Y-%m-%d') if hasattr(r['freeze_date'], 'strftime') else str(r['freeze_date']) for r in all_rows]

    used = len(dates)
    return {
        'used_this_month': used,
        'max_per_month': max_per_month,
        'remaining': max(0, max_per_month - used),
        'month_dates': dates,
        'all_dates': all_dates,
    }


def compute_member_badges(cur, mem_user, analytics_summary):
    """Compute achievement badges for a member from workout, cheer, and health stats."""
    best_streak = int(analytics_summary.get('best_streak') or 0)
    total_days = int(analytics_summary.get('total_days') or 0)
    total_distance = float(analytics_summary.get('total_distance') or 0)
    total_hours = float(analytics_summary.get('total_hours') or 0)

    cur.execute("SELECT COUNT(*) AS cnt FROM tb_workout_cheers WHERE LOWER(sender_user) = LOWER(%s)", (mem_user,))
    cheers_given = int((cur.fetchone() or {}).get('cnt') or 0)

    cur.execute("SELECT COUNT(*) AS cnt FROM tb_health_data WHERE LOWER(mem_fname) = LOWER(%s) AND health_status = 1", (mem_user,))
    health_ok = int((cur.fetchone() or {}).get('cnt') or 0)

    specs = [
        {
            'id': 'streak_7', 'title': '7-Day Spark', 'desc': 'ออกกำลังกายต่อเนื่อง 7 วัน',
            'icon': 'bi-fire', 'color': '#f97316',
            'earned': best_streak >= 7, 'progress': f"{min(best_streak, 7)}/7 วัน"
        },
        {
            'id': 'streak_30', 'title': '30-Day Habit', 'desc': 'ออกกำลังกายต่อเนื่อง 30 วัน',
            'icon': 'bi-lightning-charge-fill', 'color': '#eab308',
            'earned': best_streak >= 30, 'progress': f"{min(best_streak, 30)}/30 วัน"
        },
        {
            'id': 'days_100', 'title': 'Century Club', 'desc': 'ออกกำลังกายครบ 100 วันในปีนี้',
            'icon': 'bi-trophy-fill', 'color': '#2563eb',
            'earned': total_days >= 100, 'progress': f"{min(total_days, 100)}/100 วัน"
        },
        {
            'id': 'dist_100', 'title': '100 km Runner', 'desc': 'ระยะทางสะสม 100 กม.',
            'icon': 'bi-signpost-split-fill', 'color': '#10b981',
            'earned': total_distance >= 100, 'progress': f"{min(round(total_distance, 1), 100)}/100 km"
        },
        {
            'id': 'dist_500', 'title': '500 km Endurance', 'desc': 'ระยะทางสะสม 500 กม.',
            'icon': 'bi-award-fill', 'color': '#8b5cf6',
            'earned': total_distance >= 500, 'progress': f"{min(round(total_distance, 1), 500)}/500 km"
        },
        {
            'id': 'dist_1000', 'title': '1,000 km Legend', 'desc': 'ระยะทางสะสม 1,000 กม.',
            'icon': 'bi-gem', 'color': '#ec4899',
            'earned': total_distance >= 1000, 'progress': f"{min(round(total_distance, 1), 1000)}/1000 km"
        },
        {
            'id': 'hours_100', 'title': '100 Hours Club', 'desc': 'เวลาออกกำลังกายสะสม 100 ชม.',
            'icon': 'bi-stopwatch-fill', 'color': '#0ea5e9',
            'earned': total_hours >= 100, 'progress': f"{min(round(total_hours, 1), 100)}/100 ชม."
        },
        {
            'id': 'cheer_10', 'title': 'Team Supporter', 'desc': 'ส่งกำลังใจให้เพื่อน 10+ ครั้ง',
            'icon': 'bi-heart-fill', 'color': '#ef4444',
            'earned': cheers_given >= 10, 'progress': f"{min(cheers_given, 10)}/10 ครั้ง"
        },
        {
            'id': 'health_pro', 'title': 'Health Tracker', 'desc': 'บันทึกผลสุขภาพที่ผ่าน 3+ ครั้ง',
            'icon': 'bi-heart-pulse-fill', 'color': '#14b8a6',
            'earned': health_ok >= 3, 'progress': f"{min(health_ok, 3)}/3 ครั้ง"
        },
    ]
    return specs


def get_active_challenges_progress(cur):
    """Fetch active team challenges and calculate real progress from tb_workout_inputdata."""
    cur.execute("""
        SELECT * FROM tb_team_challenges
        WHERE is_active = 1
        ORDER BY end_date ASC, id DESC
    """)
    challenges = cur.fetchall() or []
    today = date.today()
    out = []
    for ch in challenges:
        sd = ch['start_date']
        ed = ch['end_date']
        metric = ch.get('metric_type') or 'distance'
        if metric == 'time':
            agg_sql = "COALESCE(SUM(wo_time), 0) AS val"
            unit = "นาที"
        elif metric == 'sessions':
            agg_sql = "COUNT(*) AS val"
            unit = "ครั้ง"
        else:
            agg_sql = "COALESCE(SUM(wo_distance), 0) AS val"
            unit = "km"

        cur.execute(f"""
            SELECT {agg_sql}
            FROM tb_workout_inputdata
            WHERE wo_checking = 1 AND wo_date BETWEEN %s AND %s
        """, (sd, ed))
        current_val = float((cur.fetchone() or {}).get('val') or 0)
        target_val = float(ch.get('target_value') or 1)
        pct = min(round((current_val / target_val) * 100, 1), 100.0) if target_val > 0 else 0.0
        ed_date = ed if isinstance(ed, date) else datetime.strptime(str(ed)[:10], '%Y-%m-%d').date()
        days_left = max(0, (ed_date - today).days)
        out.append({
            'id': ch['id'],
            'title': ch['title'],
            'description': ch.get('description') or '',
            'metric_type': metric,
            'unit': unit,
            'current_value': round(current_val, 1),
            'target_value': round(target_val, 1),
            'pct': pct,
            'start_date': str(sd)[:10],
            'end_date': str(ed)[:10],
            'days_left': days_left,
            'completed': current_val >= target_val,
        })
    return out


def _run_ocr_text(image_bytes):
    if not OCR_AVAILABLE or pytesseract is None:
        return ""
    img = Image.open(io.BytesIO(image_bytes)).convert("RGB")
    w, h = img.size
    if max(w, h) > 1600:
        scale = 1600.0 / max(w, h)
        img = img.resize((int(w * scale), int(h * scale)))
    gray = ImageOps.grayscale(img)
    return pytesseract.image_to_string(gray, lang="eng") or ""


def extract_workout_ocr(image_bytes):
    """Best-effort OCR extraction of workout minutes, distance (km), and date."""
    text = _run_ocr_text(image_bytes)
    result = {'raw_text': text[:400], 'wo_time': None, 'wo_distance': None, 'wo_date': None, 'ocr_available': OCR_AVAILABLE}
    if not text:
        return result

    # 1. Time: HH:MM:SS or MM:SS or "45 min" / "45 นาที"
    hms = re.search(r'\b(\d{1,2}):(\d{2}):(\d{2})\b', text)
    if hms:
        total_mins = int(hms.group(1)) * 60 + int(hms.group(2)) + round(int(hms.group(3)) / 60.0, 1)
        if 1 <= total_mins <= 600:
            result['wo_time'] = round(total_mins, 1)
    if result['wo_time'] is None:
        ms = re.search(r'\b(\d{1,3}):(\d{2})\b', text)
        if ms:
            m_val = int(ms.group(1)) + round(int(ms.group(2)) / 60.0, 1)
            if 5 <= m_val <= 360:
                result['wo_time'] = round(m_val, 1)
    if result['wo_time'] is None:
        min_m = re.search(r'(\d{1,3}(?:\.\d+)?)\s*(?:min|mins|minutes)\b', text, re.I)
        if min_m:
            v = float(min_m.group(1))
            if 1 <= v <= 600:
                result['wo_time'] = round(v, 1)

    # 2. Distance: e.g. "5.42 km"
    dist_m = re.search(r'(\d{1,3}(?:\.\d{1,2})?)\s*(?:km|กม\.?)', text, re.I)
    if dist_m:
        d_val = float(dist_m.group(1))
        if 0.1 <= d_val <= 200:
            result['wo_distance'] = round(d_val, 2)

    # 3. Date: YYYY-MM-DD or DD/MM/YYYY
    iso_d = re.search(r'\b(202\d)-(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])\b', text)
    if iso_d:
        result['wo_date'] = iso_d.group(0)
    else:
        dmy = re.search(r'\b(0?[1-9]|[12]\d|3[01])[/\-](0?[1-9]|1[0-2])[/\-](202\d)\b', text)
        if dmy:
            result['wo_date'] = f"{dmy.group(3)}-{int(dmy.group(2)):02d}-{int(dmy.group(1)):02d}"

    return result


def extract_health_ocr(image_bytes):
    """Best-effort OCR extraction of scale/health metrics."""
    text = _run_ocr_text(image_bytes)
    result = {
        'raw_text': text[:400], 'ocr_available': OCR_AVAILABLE,
        'weight': None, 'body_fat': None, 'muscle_mass': None,
        'visceral_fat': None, 'bmr': None, 'bp_sys': None, 'bp_dia': None
    }
    if not text:
        return result

    w_m = re.search(r'(\d{2,3}\.\d{1,2})\s*kg\b', text, re.I)
    if w_m:
        v = float(w_m.group(1))
        if 30 <= v <= 250:
            result['weight'] = round(v, 1)

    bf_m = re.search(r'(?:fat|body\s*fat)\D{0,10}(\d{1,2}(?:\.\d)?)\s*%?', text, re.I)
    if bf_m:
        v = float(bf_m.group(1))
        if 3 <= v <= 65:
            result['body_fat'] = round(v, 1)

    mm_m = re.search(r'(?:muscle)\D{0,10}(\d{1,2}(?:\.\d)?)', text, re.I)
    if mm_m:
        v = float(mm_m.group(1))
        if 15 <= v <= 85:
            result['muscle_mass'] = round(v, 1)

    vf_m = re.search(r'(?:visceral)\D{0,10}(\d{1,2})', text, re.I)
    if vf_m:
        v = int(vf_m.group(1))
        if 1 <= v <= 40:
            result['visceral_fat'] = v

    bmr_m = re.search(r'(?:bmr|kcal)\D{0,10}(\d{3,4})', text, re.I)
    if bmr_m:
        v = int(bmr_m.group(1))
        if 800 <= v <= 4500:
            result['bmr'] = v

    bp_m = re.search(r'\b(9\d|1\d{2}|2\d{2})\s*/\s*(\d{2,3})\b', text)
    if bp_m:
        result['bp_sys'] = int(bp_m.group(1))
        result['bp_dia'] = int(bp_m.group(2))

    return result


# =============================================================================
# v1.4.0 Engagement, Gamification, Analytics & Integration Engines
# =============================================================================

def _bkk_today():
    """Return today's date in Asia/Bangkok (+07:00)."""
    return datetime.now(BKK_TZ).date()


def _date_str(val):
    if val is None:
        return None
    if hasattr(val, 'strftime'):
        return val.strftime('%Y-%m-%d')
    return str(val)[:10]


def ensure_v14_tables(con):
    """Auto-create v1.4.0 tables (water logs, buddy nudges, weekly duels, Strava tokens) if missing."""
    global _V14_TABLES_READY
    if _V14_TABLES_READY or not con:
        return
    with con.cursor() as cur:
        cur.execute("""
            CREATE TABLE IF NOT EXISTS tb_water_logs (
                id INT AUTO_INCREMENT PRIMARY KEY,
                mem_user VARCHAR(100) NOT NULL,
                log_date DATE NOT NULL,
                glasses INT NOT NULL DEFAULT 0,
                goal_glasses INT NOT NULL DEFAULT 8,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
                UNIQUE KEY uq_water_user_date (mem_user, log_date),
                INDEX idx_water_user_date (mem_user, log_date)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
        """)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS tb_buddy_nudges (
                id INT AUTO_INCREMENT PRIMARY KEY,
                sender_user VARCHAR(100) NOT NULL,
                target_user VARCHAR(100) NOT NULL,
                message VARCHAR(300) DEFAULT '',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                INDEX idx_nudge_pair (sender_user, target_user, created_at),
                INDEX idx_nudge_target (target_user, created_at)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
        """)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS tb_weekly_duels (
                id INT AUTO_INCREMENT PRIMARY KEY,
                challenger_user VARCHAR(100) NOT NULL,
                opponent_user VARCHAR(100) NOT NULL,
                metric VARCHAR(20) NOT NULL DEFAULT 'distance',
                start_date DATE NOT NULL,
                end_date DATE NOT NULL,
                status VARCHAR(20) NOT NULL DEFAULT 'active',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                INDEX idx_duel_users (challenger_user, opponent_user, status),
                INDEX idx_duel_dates (start_date, end_date)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
        """)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS tb_strava_tokens (
                id INT AUTO_INCREMENT PRIMARY KEY,
                mem_user VARCHAR(100) NOT NULL UNIQUE,
                athlete_id BIGINT DEFAULT NULL,
                athlete_name VARCHAR(160) DEFAULT '',
                access_token TEXT DEFAULT NULL,
                refresh_token TEXT DEFAULT NULL,
                expires_at BIGINT DEFAULT 0,
                last_sync_at DATETIME DEFAULT NULL,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
        """)
    con.commit()
    _V14_TABLES_READY = True


def _resolve_member(cur, username):
    """Look up member row by mem_user or mem_fname (case-insensitive)."""
    u = str(username or '').strip()
    if not u:
        return None
    cur.execute("""
        SELECT mem_user, mem_fname, mem_lname, mem_pic, mem_class1, mem_status
        FROM tb_member
        WHERE LOWER(mem_user) = LOWER(%s) OR LOWER(mem_fname) = LOWER(%s)
        ORDER BY (LOWER(mem_user) = LOWER(%s)) DESC
        LIMIT 1
    """, (u, u, u))
    row = cur.fetchone()
    if row:
        return row
    return {
        'mem_user': u,
        'mem_fname': u,
        'mem_lname': '',
        'mem_pic': '',
        'mem_class1': '',
        'mem_status': 1,
    }


def _compute_streaks_from_dates(date_list, today=None):
    """Compute (current_streak, longest_streak) from sorted/unsorted list of date objects or YYYY-MM-DD strings."""
    today = today or _bkk_today()
    parsed = set()
    for d in date_list or []:
        if isinstance(d, datetime):
            parsed.add(d.date())
        elif isinstance(d, date):
            parsed.add(d)
        elif d:
            try:
                parsed.add(datetime.strptime(str(d)[:10], '%Y-%m-%d').date())
            except ValueError:
                pass
    if not parsed:
        return 0, 0

    sorted_dates = sorted(parsed)
    longest = 1
    run = 1
    for i in range(1, len(sorted_dates)):
        if (sorted_dates[i] - sorted_dates[i - 1]).days == 1:
            run += 1
            if run > longest:
                longest = run
        else:
            run = 1

    # Current streak: active if worked out today or yesterday
    current = 0
    cursor_day = today if today in parsed else (today - timedelta(days=1) if (today - timedelta(days=1)) in parsed else None)
    if cursor_day is not None:
        while cursor_day in parsed:
            current += 1
            cursor_day -= timedelta(days=1)

    return current, longest


# -----------------------------------------------------------------------------
# 1. Activity Rings & Water Logger
# -----------------------------------------------------------------------------
def get_activity_rings(con, username):
    """Return today's 3 activity rings: workout (0/1 strict daily), steps vs goal, water glasses vs 8."""
    ensure_v14_tables(con)
    today = _bkk_today()
    today_str = today.strftime('%Y-%m-%d')

    with con.cursor() as cur:
        mem = _resolve_member(cur, username)
        mem_user = mem['mem_user']
        mem_fname = mem['mem_fname'] or mem_user

        # Workout ring (strict daily 0/1 approved, plus pending count for UX)
        cur.execute("""
            SELECT
                COUNT(DISTINCT CASE WHEN wo_checking = 1 THEN DATE(wo_date) END) AS approved_day,
                COUNT(CASE WHEN wo_checking = 0 THEN 1 END) AS pending_cnt,
                COALESCE(SUM(CASE WHEN wo_checking = 1 THEN wo_time ELSE 0 END), 0) AS mins,
                COALESCE(SUM(CASE WHEN wo_checking = 1 THEN wo_distance ELSE 0 END), 0) AS dist
            FROM tb_workout_inputdata
            WHERE (LOWER(COALESCE(mem_user, '')) = LOWER(%s) OR LOWER(wo_fname) = LOWER(%s))
              AND DATE(wo_date) = %s
        """, (mem_user, mem_fname, today_str))
        wo_row = cur.fetchone() or {}
        workout_done = 1 if int(wo_row.get('approved_day') or 0) > 0 else 0
        wo_mins = round(float(wo_row.get('mins') or 0), 1)
        wo_dist = round(float(wo_row.get('dist') or 0), 2)
        wo_pending = int(wo_row.get('pending_cnt') or 0)

        # Steps ring from tb_daily_steps + goal from tb_health_sync_tokens / tb_setting
        steps_today = 0
        step_goal = 10000
        try:
            cur.execute("""
                SELECT steps FROM tb_daily_steps
                WHERE LOWER(mem_user) = LOWER(%s) AND step_date = %s
                LIMIT 1
            """, (mem_user, today_str))
            srow = cur.fetchone()
            if srow:
                steps_today = int(srow.get('steps') or 0)
        except Exception:
            pass

        try:
            cur.execute("""
                SELECT step_goal FROM tb_health_sync_tokens
                WHERE LOWER(mem_user) = LOWER(%s) LIMIT 1
            """, (mem_user,))
            grow = cur.fetchone()
            if grow and grow.get('step_goal'):
                step_goal = max(1000, int(grow['step_goal']))
            else:
                cur.execute("SELECT set_daily_step_goal FROM tb_setting LIMIT 1")
                st = cur.fetchone()
                if st and st.get('set_daily_step_goal'):
                    step_goal = max(1000, int(st['set_daily_step_goal']))
        except Exception:
            pass

        # Water ring from tb_water_logs
        cur.execute("""
            SELECT glasses, goal_glasses FROM tb_water_logs
            WHERE LOWER(mem_user) = LOWER(%s) AND log_date = %s
            LIMIT 1
        """, (mem_user, today_str))
        wrow = cur.fetchone() or {}
        water_glasses = int(wrow.get('glasses') or 0)
        water_goal = max(1, int(wrow.get('goal_glasses') or 8))

    wo_pct = 100.0 if workout_done >= 1 else 0.0
    steps_pct = min(100.0, round((steps_today / step_goal) * 100.0, 1)) if step_goal > 0 else 0.0
    water_pct = min(100.0, round((water_glasses / water_goal) * 100.0, 1)) if water_goal > 0 else 0.0

    return {
        'date': today_str,
        'workout': {
            'current': workout_done,
            'goal': 1,
            'pct': wo_pct,
            'minutes': wo_mins,
            'distance': wo_dist,
            'pending': wo_pending,
        },
        'steps': {
            'current': steps_today,
            'goal': step_goal,
            'pct': steps_pct,
        },
        'water': {
            'current': water_glasses,
            'goal': water_goal,
            'pct': water_pct,
        },
        'all_closed': bool(workout_done >= 1 and steps_today >= step_goal and water_glasses >= water_goal),
    }


def add_water_glasses(con, username, amount=1):
    """Increment/decrement today's water glass count in tb_water_logs and return updated ring."""
    ensure_v14_tables(con)
    try:
        delta = int(amount)
    except (TypeError, ValueError):
        delta = 1
    delta = max(-8, min(8, delta))

    today_str = _bkk_today().strftime('%Y-%m-%d')
    with con.cursor() as cur:
        mem = _resolve_member(cur, username)
        mem_user = mem['mem_user']
        cur.execute("""
            SELECT glasses, goal_glasses FROM tb_water_logs
            WHERE LOWER(mem_user) = LOWER(%s) AND log_date = %s
            LIMIT 1
        """, (mem_user, today_str))
        row = cur.fetchone()
        cur_val = int((row or {}).get('glasses') or 0)
        goal_val = max(1, int((row or {}).get('goal_glasses') or 8))
        new_val = max(0, min(30, cur_val + delta))

        cur.execute("""
            INSERT INTO tb_water_logs (mem_user, log_date, glasses, goal_glasses)
            VALUES (%s, %s, %s, %s)
            ON DUPLICATE KEY UPDATE glasses = VALUES(glasses)
        """, (mem_user, today_str, new_val, goal_val))
    con.commit()
    return {
        'date': today_str,
        'glasses': new_val,
        'goal': goal_val,
        'pct': min(100.0, round((new_val / goal_val) * 100.0, 1)),
    }


# -----------------------------------------------------------------------------
# 2. 80% Risk Radar & Buddy Nudge
# -----------------------------------------------------------------------------
def get_risk_radar(con, current_username=None):
    """Calculate 80% annual consistency risk radar for active premiere members."""
    ensure_v14_tables(con)
    today = _bkk_today()
    year = today.year
    year_start = f"{year}-01-01"
    year_end = f"{year}-12-31"
    days_in_year = 366 if calendar.isleap(year) else 365
    target_80_days = int(math.ceil(days_in_year * 0.80))
    days_elapsed = max(1, (today - date(year, 1, 1)).days + 1)
    days_remaining = max(0, (date(year, 12, 31) - today).days)

    with con.cursor() as cur:
        # Fetch active premiere members (respecting yearly class override if table exists)
        try:
            cur.execute("""
                SELECT m.mem_user, m.mem_fname, m.mem_lname, m.mem_pic,
                       COALESCE(y.mem_class1, m.mem_class1) AS eff_class
                FROM tb_member m
                LEFT JOIN tb_member_class_yearly y
                  ON y.mem_fname = m.mem_fname AND y.mem_year = %s
                WHERE m.mem_status = 1
                  AND LOWER(COALESCE(y.mem_class1, m.mem_class1, '')) = 'premiere'
                ORDER BY m.mem_fname ASC
            """, (year,))
            premiere_members = cur.fetchall() or []
        except Exception:
            cur.execute("""
                SELECT mem_user, mem_fname, mem_lname, mem_pic, mem_class1 AS eff_class
                FROM tb_member
                WHERE mem_status = 1 AND LOWER(COALESCE(mem_class1, '')) = 'premiere'
                ORDER BY mem_fname ASC
            """)
            premiere_members = cur.fetchall() or []

        # Aggregate approved workout days & last workout date per member in current year
        cur.execute("""
            SELECT LOWER(wo_fname) AS fname_l,
                   LOWER(COALESCE(mem_user, '')) AS user_l,
                   COUNT(DISTINCT DATE(wo_date)) AS wo_days,
                   MAX(DATE(wo_date)) AS last_wo_date
            FROM tb_workout_inputdata
            WHERE wo_checking = 1 AND wo_date >= %s AND wo_date <= %s
            GROUP BY LOWER(wo_fname), LOWER(COALESCE(mem_user, ''))
        """, (year_start, year_end))
        wo_rows = cur.fetchall() or []

        # Merge stats keyed by fname_l and user_l (keeping max if split across user_l nulls)
        # Better: query per distinct member date set for 100% accuracy
        cur.execute("""
            SELECT LOWER(wo_fname) AS fname_l,
                   LOWER(COALESCE(mem_user, '')) AS user_l,
                   DATE(wo_date) AS d
            FROM tb_workout_inputdata
            WHERE wo_checking = 1 AND wo_date >= %s AND wo_date <= %s
            GROUP BY LOWER(wo_fname), LOWER(COALESCE(mem_user, '')), DATE(wo_date)
        """, (year_start, year_end))
        date_rows = cur.fetchall() or []

        dates_by_fname = {}
        dates_by_user = {}
        for r in date_rows:
            d = r.get('d')
            if not d:
                continue
            fl = r.get('fname_l') or ''
            ul = r.get('user_l') or ''
            if fl:
                dates_by_fname.setdefault(fl, set()).add(d)
            if ul:
                dates_by_user.setdefault(ul, set()).add(d)

        # Recent nudges sent by current_username in last 24h
        nudged_set = set()
        if current_username:
            cur.execute("""
                SELECT LOWER(target_user) AS tu
                FROM tb_buddy_nudges
                WHERE LOWER(sender_user) = LOWER(%s)
                  AND created_at >= (NOW() - INTERVAL 24 HOUR)
            """, (current_username,))
            nudged_set = {r['tu'] for r in (cur.fetchall() or []) if r.get('tu')}

    members_out = []
    counts = {'danger': 0, 'warning': 0, 'safe': 0}

    for m in premiere_members:
        mu = (m.get('mem_user') or '').strip()
        mf = (m.get('mem_fname') or '').strip()
        ml = (m.get('mem_lname') or '').strip()
        dset = set()
        if mu.lower() in dates_by_user:
            dset |= dates_by_user[mu.lower()]
        if mf.lower() in dates_by_fname:
            dset |= dates_by_fname[mf.lower()]

        wo_days = len(dset)
        pct = round((wo_days / days_elapsed) * 100.0, 1)
        year_pct = round((wo_days / days_in_year) * 100.0, 1)
        max_possible = wo_days + days_remaining
        safe_skip_days_left = max_possible - target_80_days

        if dset:
            last_wo = max(dset)
            last_wo_d = last_wo if isinstance(last_wo, date) else datetime.strptime(str(last_wo)[:10], '%Y-%m-%d').date()
            days_since_last = max(0, (today - last_wo_d).days)
            last_wo_str = last_wo_d.strftime('%Y-%m-%d')
        else:
            days_since_last = days_elapsed
            last_wo_str = None

        if safe_skip_days_left < 5 or pct < 75.0 or days_since_last >= 4:
            risk_level = 'danger'
        elif safe_skip_days_left < 15 or pct < 82.0 or days_since_last >= 2:
            risk_level = 'warning'
        else:
            risk_level = 'safe'
        counts[risk_level] += 1

        members_out.append({
            'mem_user': mu,
            'mem_fname': mf,
            'display_name': f"{mf} {ml}".strip() or mu,
            'mem_pic': m.get('mem_pic') or '',
            'wo_days': wo_days,
            'pct': pct,
            'year_pct': year_pct,
            'target_80_days': target_80_days,
            'safe_skip_days_left': safe_skip_days_left,
            'can_reach_80': safe_skip_days_left >= 0,
            'days_since_last_workout': days_since_last,
            'last_workout_date': last_wo_str,
            'risk_level': risk_level,
            'nudged_recently': mu.lower() in nudged_set,
            'is_self': bool(current_username and mu.lower() == current_username.lower()),
        })

    rank_order = {'danger': 0, 'warning': 1, 'safe': 2}
    members_out.sort(key=lambda x: (rank_order[x['risk_level']], x['safe_skip_days_left'], -x['days_since_last_workout']))

    return {
        'year': year,
        'days_in_year': days_in_year,
        'days_elapsed': days_elapsed,
        'days_remaining_in_year': days_remaining,
        'target_80_days': target_80_days,
        'summary': {
            'total': len(members_out),
            'danger': counts['danger'],
            'warning': counts['warning'],
            'safe': counts['safe'],
        },
        'members': members_out,
    }


def send_buddy_nudge(con, sender_user, target_user, custom_message=''):
    """Send a buddy nudge with 24h anti-spam cooldown + Web Push notification."""
    ensure_v14_tables(con)
    sender = str(sender_user or '').strip()
    target = str(target_user or '').strip()
    if not sender or not target:
        return False, 'กรุณาระบุชื่อเพื่อนที่ต้องการสะกิด', 400
    if sender.lower() == target.lower():
        return False, 'ไม่สามารถสะกิดตัวเองได้', 400

    with con.cursor() as cur:
        cur.execute("""
            SELECT mem_user, mem_fname, mem_lname
            FROM tb_member
            WHERE LOWER(mem_user) = LOWER(%s) OR LOWER(mem_fname) = LOWER(%s)
            LIMIT 1
        """, (target, target))
        t_row = cur.fetchone()
        if not t_row:
            return False, 'ไม่พบสมาชิกปลายทาง', 404
        target_mem_user = t_row['mem_user']
        if target_mem_user.lower() == sender.lower():
            return False, 'ไม่สามารถสะกิดตัวเองได้', 400

        cur.execute("""
            SELECT id, created_at FROM tb_buddy_nudges
            WHERE LOWER(sender_user) = LOWER(%s)
              AND LOWER(target_user) = LOWER(%s)
              AND created_at >= (NOW() - INTERVAL 24 HOUR)
            LIMIT 1
        """, (sender, target_mem_user))
        if cur.fetchone():
            return False, 'คุณเพิ่งสะกิดเพื่อนคนนี้ไปแล้ว (รอครบ 24 ชม. ก่อนส่งใหม่)', 429

        s_mem = _resolve_member(cur, sender)
        sender_name = s_mem.get('mem_fname') or sender
        msg = (custom_message or '').strip()[:250]
        if not msg:
            msg = f"🔥 {sender_name} ส่งแรงเชียร์! ออกไปขยับร่างกายกันวันนี้ รักษาสถิติ 80% ไปด้วยกันนะ!"

        cur.execute("""
            INSERT INTO tb_buddy_nudges (sender_user, target_user, message)
            VALUES (%s, %s, %s)
        """, (sender, target_mem_user, msg))
    con.commit()

    # In-app notification + Web Push async
    create_notification(
        con,
        target_user=target_mem_user,
        actor_user=sender,
        n_type='nudge',
        title=f"🔥 {sender_name} สะกิดชวนออกกำลังกาย!",
        body=msg,
        link_url='/workout_input',
    )
    try:
        from app.services.line_bot_service import dispatch_event_notification
        dispatch_event_notification(
            'duel_nudge',
            title=f"🔥 {sender_name} ส่งแรงเชียร์ถึง {t_row.get('mem_fname') or target_mem_user}!",
            message_text=msg,
            target_url='/workout_input',
            target_users=[target_mem_user],
            created_by=sender,
            con=con,
        )
    except Exception as e:
        logger.warning(f"send_buddy_nudge notify error: {e}")

    return True, f"ส่งแรงเชียร์ให้ {t_row.get('mem_fname') or target_mem_user} เรียบร้อยแล้ว!", 200


# -----------------------------------------------------------------------------
# 3. 1v1 Weekly Duels
# -----------------------------------------------------------------------------
def _duel_score_for_user(cur, mem_user, mem_fname, metric, start_date, end_date):
    if metric == 'steps':
        try:
            cur.execute("""
                SELECT COALESCE(SUM(steps), 0) AS val
                FROM tb_daily_steps
                WHERE LOWER(mem_user) = LOWER(%s)
                  AND step_date >= %s AND step_date <= %s
            """, (mem_user, start_date, end_date))
            return int(round(float((cur.fetchone() or {}).get('val') or 0)))
        except Exception:
            return 0
    elif metric == 'time':
        cur.execute("""
            SELECT COALESCE(SUM(wo_time), 0) AS val
            FROM tb_workout_inputdata
            WHERE wo_checking = 1
              AND (LOWER(COALESCE(mem_user, '')) = LOWER(%s) OR LOWER(wo_fname) = LOWER(%s))
              AND DATE(wo_date) >= %s AND DATE(wo_date) <= %s
        """, (mem_user, mem_fname, start_date, end_date))
        return round(float((cur.fetchone() or {}).get('val') or 0), 1)
    else:  # distance
        cur.execute("""
            SELECT COALESCE(SUM(wo_distance), 0) AS val
            FROM tb_workout_inputdata
            WHERE wo_checking = 1
              AND (LOWER(COALESCE(mem_user, '')) = LOWER(%s) OR LOWER(wo_fname) = LOWER(%s))
              AND DATE(wo_date) >= %s AND DATE(wo_date) <= %s
        """, (mem_user, mem_fname, start_date, end_date))
        return round(float((cur.fetchone() or {}).get('val') or 0), 2)


def get_weekly_duels(con, username):
    """Return user's active & recent 1v1 weekly duels with live 7-day scores."""
    ensure_v14_tables(con)
    today = _bkk_today()
    unit_map = {'distance': 'km', 'time': 'นาที', 'steps': 'ก้าว'}

    with con.cursor() as cur:
        mem = _resolve_member(cur, username)
        me = mem['mem_user']

        cur.execute("""
            SELECT * FROM tb_weekly_duels
            WHERE LOWER(challenger_user) = LOWER(%s) OR LOWER(opponent_user) = LOWER(%s)
            ORDER BY (end_date >= %s) DESC, created_at DESC
            LIMIT 20
        """, (me, me, today.strftime('%Y-%m-%d')))
        rows = cur.fetchall() or []

        cur.execute("""
            SELECT mem_user, mem_fname, mem_lname, mem_pic
            FROM tb_member
            WHERE mem_status = 1 AND LOWER(mem_user) != LOWER(%s)
            ORDER BY mem_fname ASC
        """, (me,))
        opponents = [
            {
                'mem_user': r['mem_user'],
                'display_name': f"{r.get('mem_fname') or ''} {r.get('mem_lname') or ''}".strip() or r['mem_user'],
                'mem_pic': r.get('mem_pic') or '',
            }
            for r in (cur.fetchall() or [])
        ]

        duels = []
        for r in rows:
            c_mem = _resolve_member(cur, r['challenger_user'])
            o_mem = _resolve_member(cur, r['opponent_user'])
            sd = _date_str(r['start_date'])
            ed = _date_str(r['end_date'])
            ed_date = datetime.strptime(ed, '%Y-%m-%d').date()
            metric = r.get('metric') or 'distance'

            c_score = _duel_score_for_user(cur, c_mem['mem_user'], c_mem['mem_fname'], metric, sd, ed)
            o_score = _duel_score_for_user(cur, o_mem['mem_user'], o_mem['mem_fname'], metric, sd, ed)

            status = 'completed' if today > ed_date else (r.get('status') or 'active')
            days_left = max(0, (ed_date - today).days)
            if c_score > o_score:
                leader = 'challenger'
            elif o_score > c_score:
                leader = 'opponent'
            else:
                leader = 'tie'

            duels.append({
                'id': r['id'],
                'metric': metric,
                'unit': unit_map.get(metric, 'km'),
                'start_date': sd,
                'end_date': ed,
                'status': status,
                'days_left': days_left,
                'leader': leader,
                'challenger': {
                    'mem_user': c_mem['mem_user'],
                    'display_name': f"{c_mem.get('mem_fname') or ''} {c_mem.get('mem_lname') or ''}".strip() or c_mem['mem_user'],
                    'mem_pic': c_mem.get('mem_pic') or '',
                    'score': c_score,
                },
                'opponent': {
                    'mem_user': o_mem['mem_user'],
                    'display_name': f"{o_mem.get('mem_fname') or ''} {o_mem.get('mem_lname') or ''}".strip() or o_mem['mem_user'],
                    'mem_pic': o_mem.get('mem_pic') or '',
                    'score': o_score,
                },
            })

    return {'duels': duels, 'available_opponents': opponents}


def create_weekly_duel(con, challenger_user, opponent_user, metric='distance'):
    """Create a 7-day 1v1 duel between challenger_user and opponent_user."""
    ensure_v14_tables(con)
    metric = str(metric or 'distance').strip().lower()
    if metric not in ('distance', 'time', 'steps'):
        return False, 'ประเภทการดวลต้องเป็น distance, time หรือ steps เท่านั้น', None, 400

    today = _bkk_today()
    end_date = today + timedelta(days=6)

    with con.cursor() as cur:
        c_mem = _resolve_member(cur, challenger_user)
        cur.execute("""
            SELECT mem_user, mem_fname, mem_lname
            FROM tb_member
            WHERE (LOWER(mem_user) = LOWER(%s) OR LOWER(mem_fname) = LOWER(%s))
              AND mem_status = 1
            LIMIT 1
        """, (str(opponent_user or '').strip(), str(opponent_user or '').strip()))
        o_row = cur.fetchone()
        if not o_row:
            return False, 'ไม่พบคู่แข่งในระบบสมาชิก', None, 404

        c_user = c_mem['mem_user']
        o_user = o_row['mem_user']
        if c_user.lower() == o_user.lower():
            return False, 'ไม่สามารถท้าดวลกับตัวเองได้', None, 400

        cur.execute("""
            SELECT id FROM tb_weekly_duels
            WHERE metric = %s AND end_date >= %s
              AND (
                (LOWER(challenger_user) = LOWER(%s) AND LOWER(opponent_user) = LOWER(%s))
                OR (LOWER(challenger_user) = LOWER(%s) AND LOWER(opponent_user) = LOWER(%s))
              )
            LIMIT 1
        """, (metric, today.strftime('%Y-%m-%d'), c_user, o_user, o_user, c_user))
        if cur.fetchone():
            return False, 'มีการดวลประเภทนี้กับเพื่อนคนนี้อยู่แล้วในสัปดาห์นี้', None, 409

        cur.execute("""
            INSERT INTO tb_weekly_duels (challenger_user, opponent_user, metric, start_date, end_date, status)
            VALUES (%s, %s, %s, %s, %s, 'active')
        """, (c_user, o_user, metric, today.strftime('%Y-%m-%d'), end_date.strftime('%Y-%m-%d')))
        duel_id = cur.lastrowid
    con.commit()

    metric_th = {'distance': 'ระยะทาง (km)', 'time': 'เวลาออกกำลังกาย (นาที)', 'steps': 'ก้าวเดิน'}.get(metric, metric)
    c_name = c_mem.get('mem_fname') or c_user
    create_notification(
        con,
        target_user=o_user,
        actor_user=c_user,
        n_type='duel',
        title=f"⚔️ {c_name} ท้าดวล 7 วัน!",
        body=f"หัวข้อ: {metric_th} ({today.strftime('%d/%m')} - {end_date.strftime('%d/%m')})",
        link_url='/dashboard',
    )
    try:
        from app.services.line_bot_service import dispatch_event_notification
        dispatch_event_notification(
            'duel_nudge',
            title=f"⚔️ {c_name} ท้าดวล 1v1!",
            message_text=f"ดวล 7 วัน หัวข้อ {metric_th} มาลุยกัน!",
            target_url='/dashboard',
            target_users=[o_user],
            created_by=c_user,
            con=con,
        )
    except Exception:
        pass

    return True, 'สร้างการดวล 7 วันเรียบร้อยแล้ว!', duel_id, 201


# -----------------------------------------------------------------------------
# 4. Personal Bests (PB)
# -----------------------------------------------------------------------------
def get_personal_bests(con, username):
    """Return user's personal bests: single distance, single duration, daily steps, lowest 90d weight, streaks."""
    today = _bkk_today()
    with con.cursor() as cur:
        mem = _resolve_member(cur, username)
        mu = mem['mem_user']
        mf = mem['mem_fname'] or mu

        # Best single workout distance
        cur.execute("""
            SELECT wo_distance, wo_date FROM tb_workout_inputdata
            WHERE wo_checking = 1
              AND (LOWER(COALESCE(mem_user, '')) = LOWER(%s) OR LOWER(wo_fname) = LOWER(%s))
              AND wo_distance > 0
            ORDER BY wo_distance DESC, wo_date DESC
            LIMIT 1
        """, (mu, mf))
        best_dist_row = cur.fetchone() or {}

        # Best single workout duration
        cur.execute("""
            SELECT wo_time, wo_date FROM tb_workout_inputdata
            WHERE wo_checking = 1
              AND (LOWER(COALESCE(mem_user, '')) = LOWER(%s) OR LOWER(wo_fname) = LOWER(%s))
              AND wo_time > 0
            ORDER BY wo_time DESC, wo_date DESC
            LIMIT 1
        """, (mu, mf))
        best_time_row = cur.fetchone() or {}

        # All distinct workout dates for streaks
        cur.execute("""
            SELECT DISTINCT DATE(wo_date) AS d
            FROM tb_workout_inputdata
            WHERE wo_checking = 1
              AND (LOWER(COALESCE(mem_user, '')) = LOWER(%s) OR LOWER(wo_fname) = LOWER(%s))
            ORDER BY d ASC
        """, (mu, mf))
        all_dates = [r['d'] for r in (cur.fetchall() or []) if r.get('d')]
        current_streak, longest_streak = _compute_streaks_from_dates(all_dates, today=today)

        # Best daily steps
        best_steps_row = {}
        try:
            cur.execute("""
                SELECT steps, step_date FROM tb_daily_steps
                WHERE LOWER(mem_user) = LOWER(%s) AND steps > 0
                ORDER BY steps DESC, step_date DESC
                LIMIT 1
            """, (mu,))
            best_steps_row = cur.fetchone() or {}
        except Exception:
            pass

        # Lowest 90-day weight
        since_90 = (today - timedelta(days=90)).strftime('%Y-%m-%d 00:00:00')
        cur.execute("""
            SELECT weight, recorded_at FROM tb_health_data
            WHERE (LOWER(mem_fname) = LOWER(%s) OR LOWER(mem_fname) = LOWER(%s))
              AND weight > 0 AND health_status = 1 AND recorded_at >= %s
            ORDER BY weight ASC, recorded_at DESC
            LIMIT 1
        """, (mu, mf, since_90))
        low_w_row = cur.fetchone()
        if not low_w_row:
            cur.execute("""
                SELECT weight, recorded_at FROM tb_health_data
                WHERE (LOWER(mem_fname) = LOWER(%s) OR LOWER(mem_fname) = LOWER(%s))
                  AND weight > 0 AND recorded_at >= %s
                ORDER BY weight ASC, recorded_at DESC
                LIMIT 1
            """, (mu, mf, since_90))
            low_w_row = cur.fetchone() or {}

    return {
        'username': mu,
        'display_name': f"{mf} {mem.get('mem_lname') or ''}".strip() or mu,
        'best_distance': {
            'value': round(float(best_dist_row.get('wo_distance') or 0), 2),
            'unit': 'km',
            'date': _date_str(best_dist_row.get('wo_date')),
        },
        'best_duration': {
            'value': round(float(best_time_row.get('wo_time') or 0), 1),
            'unit': 'นาที',
            'date': _date_str(best_time_row.get('wo_date')),
        },
        'best_daily_steps': {
            'value': int(best_steps_row.get('steps') or 0),
            'unit': 'ก้าว',
            'date': _date_str(best_steps_row.get('step_date')),
        },
        'lowest_weight_90d': {
            'value': round(float(low_w_row['weight']), 1) if low_w_row.get('weight') else None,
            'unit': 'kg',
            'date': _date_str(low_w_row.get('recorded_at')),
        },
        'current_streak': current_streak,
        'longest_streak': longest_streak,
        'total_workout_days': len(all_dates),
    }


# -----------------------------------------------------------------------------
# 5. 365-Day Workout Heatmap
# -----------------------------------------------------------------------------
def get_workout_heatmap(con, username):
    """Return past 365 days workout map: date -> {count, minutes, distance}."""
    today = _bkk_today()
    start_date = today - timedelta(days=364)

    with con.cursor() as cur:
        mem = _resolve_member(cur, username)
        mu = mem['mem_user']
        mf = mem['mem_fname'] or mu

        cur.execute("""
            SELECT DATE(wo_date) AS d,
                   COUNT(*) AS cnt,
                   COALESCE(SUM(wo_time), 0) AS mins,
                   COALESCE(SUM(wo_distance), 0) AS dist
            FROM tb_workout_inputdata
            WHERE wo_checking = 1
              AND (LOWER(COALESCE(mem_user, '')) = LOWER(%s) OR LOWER(wo_fname) = LOWER(%s))
              AND DATE(wo_date) >= %s AND DATE(wo_date) <= %s
            GROUP BY DATE(wo_date)
            ORDER BY d ASC
        """, (mu, mf, start_date.strftime('%Y-%m-%d'), today.strftime('%Y-%m-%d')))
        rows = cur.fetchall() or []

    days_map = {}
    total_sessions = 0
    total_mins = 0.0
    total_dist = 0.0
    for r in rows:
        ds = _date_str(r.get('d'))
        if not ds:
            continue
        cnt = int(r.get('cnt') or 0)
        mins = round(float(r.get('mins') or 0), 1)
        dist = round(float(r.get('dist') or 0), 2)
        days_map[ds] = {'count': cnt, 'minutes': mins, 'distance': dist}
        total_sessions += cnt
        total_mins += mins
        total_dist += dist

    return {
        'username': mu,
        'display_name': f"{mf} {mem.get('mem_lname') or ''}".strip() or mu,
        'start_date': start_date.strftime('%Y-%m-%d'),
        'end_date': today.strftime('%Y-%m-%d'),
        'total_active_days': len(days_map),
        'total_sessions': total_sessions,
        'total_minutes': round(total_mins, 1),
        'total_distance': round(total_dist, 2),
        'days': days_map,
    }


# -----------------------------------------------------------------------------
# 6. Weekly Wrapped (9:16 Shareable Card Data)
# -----------------------------------------------------------------------------
def get_weekly_wrapped(con, username):
    """Return last-7-day summary stats for client-side 9:16 Weekly Wrapped canvas card."""
    today = _bkk_today()
    start_7d = today - timedelta(days=6)
    year_start = f"{today.year}-01-01"
    year_end = f"{today.year}-12-31"

    with con.cursor() as cur:
        mem = _resolve_member(cur, username)
        mu = mem['mem_user']
        mf = mem['mem_fname'] or mu

        cur.execute("""
            SELECT COUNT(DISTINCT DATE(wo_date)) AS wo_days,
                   COUNT(*) AS sessions,
                   COALESCE(SUM(wo_time), 0) AS mins,
                   COALESCE(SUM(wo_distance), 0) AS dist,
                   COALESCE(MAX(wo_distance), 0) AS max_dist,
                   COALESCE(MAX(wo_time), 0) AS max_time
            FROM tb_workout_inputdata
            WHERE wo_checking = 1
              AND (LOWER(COALESCE(mem_user, '')) = LOWER(%s) OR LOWER(wo_fname) = LOWER(%s))
              AND DATE(wo_date) >= %s AND DATE(wo_date) <= %s
        """, (mu, mf, start_7d.strftime('%Y-%m-%d'), today.strftime('%Y-%m-%d')))
        w7 = cur.fetchone() or {}

        # Steps last 7 days
        steps_7d = 0
        try:
            cur.execute("""
                SELECT COALESCE(SUM(steps), 0) AS s
                FROM tb_daily_steps
                WHERE LOWER(mem_user) = LOWER(%s)
                  AND step_date >= %s AND step_date <= %s
            """, (mu, start_7d.strftime('%Y-%m-%d'), today.strftime('%Y-%m-%d')))
            steps_7d = int((cur.fetchone() or {}).get('s') or 0)
        except Exception:
            pass

        # Current streak
        cur.execute("""
            SELECT DISTINCT DATE(wo_date) AS d
            FROM tb_workout_inputdata
            WHERE wo_checking = 1
              AND (LOWER(COALESCE(mem_user, '')) = LOWER(%s) OR LOWER(wo_fname) = LOWER(%s))
            ORDER BY d ASC
        """, (mu, mf))
        all_dates = [r['d'] for r in (cur.fetchall() or []) if r.get('d')]
        current_streak, longest_streak = _compute_streaks_from_dates(all_dates, today=today)

        # Weight delta (latest vs earliest in last 30 days)
        since_30 = (today - timedelta(days=30)).strftime('%Y-%m-%d 00:00:00')
        cur.execute("""
            SELECT weight, recorded_at FROM tb_health_data
            WHERE (LOWER(mem_fname) = LOWER(%s) OR LOWER(mem_fname) = LOWER(%s))
              AND weight > 0 AND recorded_at >= %s
            ORDER BY recorded_at ASC
        """, (mu, mf, since_30))
        w_rows = cur.fetchall() or []
        weight_delta = None
        latest_weight = None
        if w_rows:
            latest_weight = round(float(w_rows[-1]['weight']), 1)
            if len(w_rows) >= 2:
                weight_delta = round(float(w_rows[-1]['weight']) - float(w_rows[0]['weight']), 1)

        # Team rank in current year (by distinct workout days)
        cur.execute("""
            SELECT LOWER(wo_fname) AS fn, COUNT(DISTINCT DATE(wo_date)) AS days
            FROM tb_workout_inputdata
            WHERE wo_checking = 1 AND wo_date >= %s AND wo_date <= %s
            GROUP BY LOWER(wo_fname)
            ORDER BY days DESC
        """, (year_start, year_end))
        board = cur.fetchall() or []
        rank = None
        total_ranked = len(board)
        for idx, row in enumerate(board, start=1):
            if row['fn'] in (mf.lower(), mu.lower()):
                rank = idx
                break

        # All-time best distance to see if user hit a PB this week
        cur.execute("""
            SELECT COALESCE(MAX(wo_distance), 0) AS all_max_dist
            FROM tb_workout_inputdata
            WHERE wo_checking = 1
              AND (LOWER(COALESCE(mem_user, '')) = LOWER(%s) OR LOWER(wo_fname) = LOWER(%s))
        """, (mu, mf))
        all_max_dist = float((cur.fetchone() or {}).get('all_max_dist') or 0)

    wo_days = int(w7.get('wo_days') or 0)
    hours = round(float(w7.get('mins') or 0) / 60.0, 1)
    km = round(float(w7.get('dist') or 0), 2)
    max_dist_7d = float(w7.get('max_dist') or 0)

    if max_dist_7d > 0 and all_max_dist > 0 and max_dist_7d >= all_max_dist:
        pb_badge = f"🏅 New Distance PB ({round(max_dist_7d, 1)} km)"
    elif current_streak >= 7:
        pb_badge = f"🔥 {current_streak}-Day Unstoppable Streak"
    elif wo_days >= 5:
        pb_badge = "⚡ Consistency Champion"
    elif km >= 20:
        pb_badge = f"🏃 Distance Crusher ({km} km)"
    elif steps_7d >= 50000:
        pb_badge = "👟 50K+ Steps Walker"
    else:
        pb_badge = "💪 Dream Team Mover"

    return {
        'username': mu,
        'display_name': f"{mf} {mem.get('mem_lname') or ''}".strip() or mu,
        'mem_pic': mem.get('mem_pic') or '',
        'period': {
            'start': start_7d.strftime('%Y-%m-%d'),
            'end': today.strftime('%Y-%m-%d'),
        },
        'workouts': wo_days,
        'sessions': int(w7.get('sessions') or 0),
        'hours': hours,
        'km': km,
        'steps': steps_7d,
        'streak': current_streak,
        'longest_streak': longest_streak,
        'latest_weight': latest_weight,
        'weight_delta': weight_delta,
        'rank': rank,
        'total_ranked': total_ranked,
        'pb_badge': pb_badge,
    }


# -----------------------------------------------------------------------------
# 7. AI Weekly Health Coach (Groq LLM + 6h Cache + Deterministic Fallback)
# -----------------------------------------------------------------------------
def _build_deterministic_coach(metrics):
    w7 = metrics['workouts_7d']
    km7 = metrics['km_7d']
    mins7 = metrics['minutes_7d']
    steps_avg = metrics['avg_daily_steps_7d']
    w_delta = metrics['weight_delta_30d']
    avg_kcal = metrics['avg_kcal_7d']

    if w7 >= 6:
        headline = "ฟอร์มกำลังร้อนแรงสุดๆ สัปดาห์นี้ออกกำลังกายแทบทุกวัน!"
        tone = "fire"
    elif w7 >= 4:
        headline = "จังหวะสม่ำเสมอดีมาก รักษามาตรฐานระดับ Premiere ได้สบาย!"
        tone = "strong"
    elif w7 >= 2:
        headline = "เริ่มต้นสัปดาห์ได้ดี เพิ่มอีกนิดจะทะลุเป้า 80% แน่นอน!"
        tone = "steady"
    else:
        headline = "สัปดาห์นี้พักค่อนข้างเยอะ มาเริ่มขยับเบาๆ 30 นาทีวันนี้กันเถอะ!"
        tone = "boost"

    tips = []
    if w7 < 5:
        need = 5 - w7
        tips.append(f"ตั้งเป้าเพิ่มอีก {need} วันในสัปดาห์หน้า (อย่างน้อยวันละ 30 นาที) เพื่อรักษาอัตราความสม่ำเสมอเหนือ 80%")
    else:
        tips.append(f"ยอดเยี่ยมมาก! ทำได้ถึง {w7} วัน ({round(mins7)} นาที / {km7} กม.) อย่าลืมวัน Active Recovery และยืดเหยียดกล้ามเนื้อ")

    if steps_avg > 0 and steps_avg < 8000:
        tips.append(f"ก้าวเดินเฉลี่ย {steps_avg:,} ก้าว/วัน ลองเดินเพิ่มหลังมื้ออาหาร 10-15 นาที เพื่อขยับแตะ 8,000–10,000 ก้าว")
    elif steps_avg >= 8000:
        tips.append(f"ก้าวเดินเฉลี่ย {steps_avg:,} ก้าว/วัน อยู่ในเกณฑ์ดีมาก ช่วยเผาผลาญพลังงานพื้นฐานได้ต่อเนื่อง")
    else:
        tips.append("เชื่อมต่อ Health Connect หรือบันทึกก้าวเดินรายวัน เพื่อให้โค้ชช่วยประเมินการเผาผลาญ NEAT ได้แม่นยำขึ้น")

    if w_delta is not None:
        if w_delta < -0.2:
            tips.append(f"น้ำหนักลดลง {abs(w_delta):.1f} กก. ใน 30 วัน แนวโน้มดีมาก เน้นโปรตีนให้เพียงพอเพื่อรักษามวลกล้ามเนื้อ")
        elif w_delta > 0.5:
            tips.append(f"น้ำหนักขยับขึ้น +{w_delta:.1f} กก. ใน 30 วัน ลองคุมของหวาน/เครื่องดื่มแคลอรีสูง และเพิ่มคาร์ดิโอโซน 2")
        else:
            tips.append("น้ำหนักค่อนข้างนิ่งและสมดุลดีมาก สามารถเพิ่มความเข้มข้นเวทเทรนนิ่งเพื่อปั้นกล้ามเนื้อได้")
    elif avg_kcal:
        tips.append(f"พลังงานเฉลี่ยที่บันทึก {avg_kcal:,} kcal/วัน บันทึกน้ำหนักสม่ำเสมอสัปดาห์ละ 1 ครั้งเพื่อดูแนวโน้มร่วมกัน")
    else:
        tips.append("ลองบันทึกมื้ออาหารและน้ำหนักอย่างน้อยสัปดาห์ละ 1-2 ครั้ง เพื่อให้โค้ช AI วิเคราะห์สมดุลโภชนาการได้ครบถ้วน")

    summary = (
        f"สรุป 7 วันล่าสุด: ออกกำลังกาย {w7} วัน ({round(mins7)} นาที, {km7} กม.) "
        + (f"| ก้าวเฉลี่ย {steps_avg:,} ก้าว/วัน " if steps_avg else "")
        + (f"| โภชนาการเฉลี่ย {avg_kcal:,} kcal/วัน" if avg_kcal else "")
    ).strip()

    return {
        'source': 'deterministic',
        'tone': tone,
        'headline': headline,
        'summary': summary,
        'tips': tips[:3],
    }


def get_ai_weekly_coach(con, username, force_refresh=False):
    """Combine 7d/30d workouts, steps, weight trend & nutrition; call Groq LLM with 6h cache or deterministic fallback."""
    cache_key = str(username or '').strip().lower()
    now_ts = time.time()
    cached = _AI_COACH_CACHE.get(cache_key)
    if not force_refresh and cached and (now_ts - cached['ts']) < _AI_COACH_TTL_SEC:
        out = dict(cached['data'])
        out['cached'] = True
        return out

    today = _bkk_today()
    d7 = (today - timedelta(days=6)).strftime('%Y-%m-%d')
    d30 = (today - timedelta(days=29)).strftime('%Y-%m-%d')
    today_str = today.strftime('%Y-%m-%d')

    with con.cursor() as cur:
        mem = _resolve_member(cur, username)
        mu = mem['mem_user']
        mf = mem['mem_fname'] or mu

        cur.execute("""
            SELECT COUNT(DISTINCT DATE(wo_date)) AS days,
                   COALESCE(SUM(wo_time), 0) AS mins,
                   COALESCE(SUM(wo_distance), 0) AS dist
            FROM tb_workout_inputdata
            WHERE wo_checking = 1
              AND (LOWER(COALESCE(mem_user, '')) = LOWER(%s) OR LOWER(wo_fname) = LOWER(%s))
              AND DATE(wo_date) >= %s AND DATE(wo_date) <= %s
        """, (mu, mf, d7, today_str))
        r7 = cur.fetchone() or {}

        cur.execute("""
            SELECT COUNT(DISTINCT DATE(wo_date)) AS days,
                   COALESCE(SUM(wo_time), 0) AS mins,
                   COALESCE(SUM(wo_distance), 0) AS dist
            FROM tb_workout_inputdata
            WHERE wo_checking = 1
              AND (LOWER(COALESCE(mem_user, '')) = LOWER(%s) OR LOWER(wo_fname) = LOWER(%s))
              AND DATE(wo_date) >= %s AND DATE(wo_date) <= %s
        """, (mu, mf, d30, today_str))
        r30 = cur.fetchone() or {}

        steps_7d_avg = 0
        try:
            cur.execute("""
                SELECT COALESCE(AVG(steps), 0) AS avg_s
                FROM tb_daily_steps
                WHERE LOWER(mem_user) = LOWER(%s)
                  AND step_date >= %s AND step_date <= %s AND steps > 0
            """, (mu, d7, today_str))
            steps_7d_avg = int(round(float((cur.fetchone() or {}).get('avg_s') or 0)))
        except Exception:
            pass

        cur.execute("""
            SELECT weight, recorded_at FROM tb_health_data
            WHERE (LOWER(mem_fname) = LOWER(%s) OR LOWER(mem_fname) = LOWER(%s))
              AND weight > 0 AND recorded_at >= %s
            ORDER BY recorded_at ASC
        """, (mu, mf, f"{d30} 00:00:00"))
        w_rows = cur.fetchall() or []
        latest_weight = round(float(w_rows[-1]['weight']), 1) if w_rows else None
        weight_delta_30d = round(float(w_rows[-1]['weight']) - float(w_rows[0]['weight']), 1) if len(w_rows) >= 2 else None

        avg_kcal_7d = None
        try:
            cur.execute("""
                SELECT AVG(day_kcal) AS avg_kcal FROM (
                    SELECT meal_date, SUM(calories) AS day_kcal
                    FROM tb_nutrition_meals
                    WHERE LOWER(mem_user) = LOWER(%s)
                      AND meal_date >= %s AND meal_date <= %s
                    GROUP BY meal_date
                ) t
            """, (mu, d7, today_str))
            krow = cur.fetchone()
            if krow and krow.get('avg_kcal'):
                avg_kcal_7d = int(round(float(krow['avg_kcal'])))
        except Exception:
            pass

    metrics = {
        'workouts_7d': int(r7.get('days') or 0),
        'minutes_7d': round(float(r7.get('mins') or 0), 1),
        'km_7d': round(float(r7.get('dist') or 0), 2),
        'workouts_30d': int(r30.get('days') or 0),
        'minutes_30d': round(float(r30.get('mins') or 0), 1),
        'km_30d': round(float(r30.get('dist') or 0), 2),
        'avg_daily_steps_7d': steps_7d_avg,
        'latest_weight': latest_weight,
        'weight_delta_30d': weight_delta_30d,
        'avg_kcal_7d': avg_kcal_7d,
    }

    coaching = None
    groq_key = (os.environ.get('GROQ_API_KEY') or '').strip()
    if groq_key and groq_key != 'your-groq-api-key':
        try:
            import requests
            prompt = (
                f"คุณคือโค้ชสุขภาพ AI ของคลับออกกำลังกาย Dream Team 2026 วิเคราะห์ข้อมูลสมาชิกชื่อ {mf} ดังนี้:\n"
                f"- ออกกำลังกาย 7 วันล่าสุด: {metrics['workouts_7d']} วัน, {metrics['minutes_7d']} นาที, {metrics['km_7d']} กม.\n"
                f"- ออกกำลังกาย 30 วันล่าสุด: {metrics['workouts_30d']} วัน, {metrics['minutes_30d']} นาที, {metrics['km_30d']} กม.\n"
                f"- ก้าวเดินเฉลี่ย 7 วัน: {metrics['avg_daily_steps_7d']} ก้าว/วัน\n"
                f"- น้ำหนักล่าสุด: {metrics['latest_weight']} กก. (เปลี่ยนแปลง 30 วัน: {metrics['weight_delta_30d']} กก.)\n"
                f"- แคลอรีเฉลี่ย 7 วัน: {metrics['avg_kcal_7d']} kcal/วัน\n\n"
                "ตอบกลับเป็น JSON ภาษาไทยเท่านั้นในรูปแบบ:\n"
                '{"headline":"พาดหัวสั้นๆ กระตุ้นใจไม่เกิน 1 ประโยค","summary":"สรุปภาพรวม 1-2 ประโยคแบบมีตัวเลขจริง","tips":["คำแนะนำข้อ 1","คำแนะนำข้อ 2","คำแนะนำข้อ 3"]}'
            )
            resp = requests.post(
                'https://api.groq.com/openai/v1/chat/completions',
                headers={
                    'Authorization': f'Bearer {groq_key}',
                    'Content-Type': 'application/json',
                },
                json={
                    'model': 'llama-3.3-70b-versatile',
                    'messages': [
                        {'role': 'system', 'content': 'You are a concise, data-driven Thai fitness and health coach. Reply ONLY with valid JSON.'},
                        {'role': 'user', 'content': prompt},
                    ],
                    'temperature': 0.5,
                    'max_tokens': 450,
                    'response_format': {'type': 'json_object'},
                },
                timeout=15,
            )
            if resp.status_code == 200:
                content = resp.json()['choices'][0]['message']['content']
                parsed = json.loads(content)
                if parsed.get('headline') and isinstance(parsed.get('tips'), list):
                    coaching = {
                        'source': 'groq_llm',
                        'tone': 'ai',
                        'headline': str(parsed['headline'])[:200],
                        'summary': str(parsed.get('summary') or '')[:400],
                        'tips': [str(t)[:250] for t in parsed['tips'][:3]],
                    }
        except Exception as e:
            logger.warning(f"AI Weekly Coach Groq fallback triggered: {e}")

    if not coaching:
        coaching = _build_deterministic_coach(metrics)

    result = {
        'username': mu,
        'display_name': mf,
        'generated_at': datetime.now(BKK_TZ).strftime('%Y-%m-%d %H:%M'),
        'cached': False,
        'metrics': metrics,
        'coaching': coaching,
    }
    _AI_COACH_CACHE[cache_key] = {'ts': now_ts, 'data': result}
    return result


# -----------------------------------------------------------------------------
# 8. Strava OAuth Integration Helpers
# -----------------------------------------------------------------------------
def get_strava_config():
    client_id = (os.environ.get('STRAVA_CLIENT_ID') or '').strip()
    client_secret = (os.environ.get('STRAVA_CLIENT_SECRET') or '').strip()
    base_url = (os.environ.get('APP_BASE_URL') or '').strip().rstrip('/')
    return {
        'configured': bool(client_id and client_secret),
        'client_id': client_id,
        'client_secret': client_secret,
        'base_url': base_url,
    }


def get_strava_status(con, username):
    ensure_v14_tables(con)
    cfg = get_strava_config()
    if not cfg['configured']:
        return {
            'configured': False,
            'connected': False,
            'athlete_name': '',
            'last_sync_at': None,
            'message': 'ยังไม่ได้ตั้งค่า STRAVA_CLIENT_ID และ STRAVA_CLIENT_SECRET บนเซิร์ฟเวอร์',
        }
    with con.cursor() as cur:
        cur.execute("""
            SELECT athlete_id, athlete_name, expires_at, last_sync_at
            FROM tb_strava_tokens
            WHERE LOWER(mem_user) = LOWER(%s)
            LIMIT 1
        """, (username,))
        row = cur.fetchone()
    if not row:
        return {
            'configured': True,
            'connected': False,
            'athlete_name': '',
            'last_sync_at': None,
            'message': 'พร้อมเชื่อมต่อบัญชี Strava',
        }
    return {
        'configured': True,
        'connected': True,
        'athlete_id': row.get('athlete_id'),
        'athlete_name': row.get('athlete_name') or '',
        'last_sync_at': row['last_sync_at'].strftime('%Y-%m-%d %H:%M') if hasattr(row.get('last_sync_at'), 'strftime') else str(row.get('last_sync_at') or ''),
        'message': 'เชื่อมต่อ Strava แล้ว',
    }


def exchange_strava_code(con, username, code):
    ensure_v14_tables(con)
    cfg = get_strava_config()
    if not cfg['configured']:
        return False, 'Strava OAuth ยังไม่ได้ตั้งค่า'
    import requests
    resp = requests.post(
        'https://www.strava.com/oauth/token',
        data={
            'client_id': cfg['client_id'],
            'client_secret': cfg['client_secret'],
            'code': code,
            'grant_type': 'authorization_code',
        },
        timeout=15,
    )
    if resp.status_code != 200:
        return False, f"Strava token exchange failed ({resp.status_code})"
    data = resp.json()
    athlete = data.get('athlete') or {}
    athlete_name = f"{athlete.get('firstname') or ''} {athlete.get('lastname') or ''}".strip()
    with con.cursor() as cur:
        cur.execute("""
            INSERT INTO tb_strava_tokens (mem_user, athlete_id, athlete_name, access_token, refresh_token, expires_at)
            VALUES (%s, %s, %s, %s, %s, %s)
            ON DUPLICATE KEY UPDATE
                athlete_id = VALUES(athlete_id),
                athlete_name = VALUES(athlete_name),
                access_token = VALUES(access_token),
                refresh_token = VALUES(refresh_token),
                expires_at = VALUES(expires_at)
        """, (
            username,
            athlete.get('id'),
            athlete_name[:160],
            data.get('access_token'),
            data.get('refresh_token'),
            int(data.get('expires_at') or 0),
        ))
    con.commit()
    return True, f"เชื่อมต่อ Strava ({athlete_name or 'Athlete'}) สำเร็จ!"


def sync_strava_activities(con, username):
    ensure_v14_tables(con)
    cfg = get_strava_config()
    if not cfg['configured']:
        return False, {'configured': False, 'message': 'ยังไม่ได้ตั้งค่า Strava API บนเซิร์ฟเวอร์'}, 200

    with con.cursor() as cur:
        cur.execute("SELECT * FROM tb_strava_tokens WHERE LOWER(mem_user) = LOWER(%s) LIMIT 1", (username,))
        tok = cur.fetchone()
    if not tok or not tok.get('access_token'):
        return False, {'configured': True, 'connected': False, 'message': 'กรุณาเชื่อมต่อบัญชี Strava ก่อนซิงค์'}, 400

    import requests
    access_token = tok['access_token']
    refresh_token = tok.get('refresh_token')
    expires_at = int(tok.get('expires_at') or 0)

    if expires_at and time.time() >= (expires_at - 120) and refresh_token:
        r_ref = requests.post(
            'https://www.strava.com/oauth/token',
            data={
                'client_id': cfg['client_id'],
                'client_secret': cfg['client_secret'],
                'grant_type': 'refresh_token',
                'refresh_token': refresh_token,
            },
            timeout=15,
        )
        if r_ref.status_code != 200:
            return False, {'configured': True, 'message': 'ต่ออายุ Strava Token ไม่สำเร็จ กรุณาเชื่อมต่อใหม่'}, 401
        rdata = r_ref.json()
        access_token = rdata.get('access_token') or access_token
        refresh_token = rdata.get('refresh_token') or refresh_token
        expires_at = int(rdata.get('expires_at') or expires_at)
        with con.cursor() as cur:
            cur.execute("""
                UPDATE tb_strava_tokens
                SET access_token = %s, refresh_token = %s, expires_at = %s
                WHERE LOWER(mem_user) = LOWER(%s)
            """, (access_token, refresh_token, expires_at, username))
        con.commit()

    after_ts = int((datetime.now(timezone.utc) - timedelta(days=14)).timestamp())
    r_act = requests.get(
        'https://www.strava.com/api/v3/athlete/activities',
        headers={'Authorization': f'Bearer {access_token}'},
        params={'after': after_ts, 'per_page': 30},
        timeout=20,
    )
    if r_act.status_code != 200:
        return False, {'configured': True, 'message': f'ดึงข้อมูลกิจกรรมจาก Strava ไม่สำเร็จ ({r_act.status_code})'}, 502

    activities = r_act.json() or []
    imported = 0
    try:
        from app.routes.health_sync import ensure_health_sync_tables
        ensure_health_sync_tables(con)
    except Exception:
        pass

    with con.cursor() as cur:
        for act in activities:
            act_id = act.get('id')
            if not act_id:
                continue
            ext_id = f"strava_{act_id}"
            title = str(act.get('name') or 'Strava Activity')[:160]
            act_type = str(act.get('type') or act.get('sport_type') or 'workout')[:64]
            dur_min = round(float(act.get('moving_time') or act.get('elapsed_time') or 0) / 60.0, 1)
            dist_km = round(float(act.get('distance') or 0) / 1000.0, 2)
            kcal = int(round(float(act.get('calories') or 0)))
            start_local = str(act.get('start_date_local') or '')[:19].replace('T', ' ') or None
            try:
                cur.execute("""
                    INSERT INTO tb_synced_workouts
                        (mem_user, external_id, activity_type, title, duration_min, distance_km, calories_kcal, start_time, source_app)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, 'Strava')
                    ON DUPLICATE KEY UPDATE
                        duration_min = VALUES(duration_min),
                        distance_km = VALUES(distance_km),
                        calories_kcal = VALUES(calories_kcal)
                """, (username, ext_id, act_type, title, dur_min, dist_km, kcal, start_local))
                imported += 1
            except Exception:
                pass
        cur.execute("UPDATE tb_strava_tokens SET last_sync_at = NOW() WHERE LOWER(mem_user) = LOWER(%s)", (username,))
    con.commit()

    return True, {
        'configured': True,
        'connected': True,
        'synced_count': imported,
        'message': f'ซิงค์กิจกรรมจาก Strava สำเร็จ {imported} รายการ',
    }, 200
