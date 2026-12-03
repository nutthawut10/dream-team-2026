import io
import json
import re
from datetime import datetime, date
from PIL import Image, ImageOps

_AUDIT_SCHEMA_MIGRATED = False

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
