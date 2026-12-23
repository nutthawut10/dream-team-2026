import base64
import copy
import hashlib
import hmac
import json
import logging
import os
import random
import re
import threading
import time
import uuid
from datetime import datetime, date, timedelta
import requests
from server import get_db_connection, close_db_connection

logger = logging.getLogger(__name__)


def _safe_float(val, default=0.0):
    """Safely parse numeric values from LLM/chat inputs (handles '45 min', 'null', commas)."""
    if val is None:
        return default
    if isinstance(val, (int, float)):
        return float(val)
    s = str(val).strip()
    if not s or s.lower() in ('null', 'none', 'n/a', '-'):
        return default
    try:
        return float(s.replace(',', ''))
    except ValueError:
        m = re.search(r'-?\d+(?:\.\d+)?', s.replace(',', ''))
        return float(m.group(0)) if m else default

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
LINE_CHAT_UPLOAD_DIR = os.path.join(PROJECT_ROOT, 'static', 'uploads', 'line_chat')
os.makedirs(LINE_CHAT_UPLOAD_DIR, exist_ok=True)

LINE_API_BASE = 'https://api.line.me/v2/bot'
LINE_DATA_BASE = 'https://api-data.line.me/v2/bot'

_LINE_TABLES_READY = False


def ensure_line_bot_tables(con):
    """Create MySQL tables for LINE Bot config, group messages, member links, and push logs."""
    global _LINE_TABLES_READY
    if not con:
        return
    with con.cursor() as cur:
        cur.execute("""
            CREATE TABLE IF NOT EXISTS tb_line_bot_config (
                id INT PRIMARY KEY DEFAULT 1,
                channel_id VARCHAR(80) DEFAULT '',
                channel_secret VARCHAR(120) DEFAULT '',
                channel_access_token TEXT DEFAULT NULL,
                target_group_id VARCHAR(100) DEFAULT '',
                target_group_name VARCHAR(160) DEFAULT 'Dream Team',
                bot_enabled TINYINT(1) NOT NULL DEFAULT 0,
                auto_ingest_workout TINYINT(1) NOT NULL DEFAULT 1,
                auto_reply_enabled TINYINT(1) NOT NULL DEFAULT 1,
                notify_workout TINYINT(1) NOT NULL DEFAULT 1,
                notify_report TINYINT(1) NOT NULL DEFAULT 1,
                notify_birthday TINYINT(1) NOT NULL DEFAULT 1,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
        """)
        cur.execute("SELECT id FROM tb_line_bot_config WHERE id = 1")
        if not cur.fetchone():
            cur.execute("INSERT INTO tb_line_bot_config (id, target_group_name) VALUES (1, 'Dream Team')")

        cur.execute("""
            CREATE TABLE IF NOT EXISTS tb_line_group_messages (
                id INT AUTO_INCREMENT PRIMARY KEY,
                line_message_id VARCHAR(80) DEFAULT NULL,
                source_type VARCHAR(20) NOT NULL DEFAULT 'group',
                group_id VARCHAR(100) DEFAULT '',
                line_user_id VARCHAR(100) DEFAULT '',
                sender_name VARCHAR(160) DEFAULT '',
                sender_pic VARCHAR(500) DEFAULT '',
                linked_mem_user VARCHAR(100) DEFAULT NULL,
                msg_type VARCHAR(30) NOT NULL DEFAULT 'text',
                message_text TEXT DEFAULT NULL,
                image_path VARCHAR(300) DEFAULT NULL,
                ai_parsed_json TEXT DEFAULT NULL,
                ingested_workout_id INT DEFAULT NULL,
                ingest_status VARCHAR(24) NOT NULL DEFAULT 'none',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                UNIQUE KEY uq_line_msg_id (line_message_id),
                INDEX idx_lgm_group_created (group_id, created_at),
                INDEX idx_lgm_user (line_user_id),
                INDEX idx_lgm_status (ingest_status)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
        """)

        cur.execute("""
            CREATE TABLE IF NOT EXISTS tb_line_member_links (
                id INT AUTO_INCREMENT PRIMARY KEY,
                line_user_id VARCHAR(100) NOT NULL,
                display_name VARCHAR(160) DEFAULT '',
                picture_url VARCHAR(500) DEFAULT '',
                mem_user VARCHAR(100) DEFAULT NULL,
                linked_by VARCHAR(60) DEFAULT 'auto',
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
                UNIQUE KEY uq_lml_uid (line_user_id),
                INDEX idx_lml_mem (mem_user)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
        """)

        cur.execute("""
            CREATE TABLE IF NOT EXISTS tb_line_push_logs (
                id INT AUTO_INCREMENT PRIMARY KEY,
                direction VARCHAR(16) NOT NULL DEFAULT 'push',
                event_type VARCHAR(40) NOT NULL DEFAULT 'general',
                target_id VARCHAR(100) DEFAULT '',
                message_preview VARCHAR(500) DEFAULT '',
                image_url VARCHAR(500) DEFAULT '',
                http_status INT DEFAULT 0,
                response_body VARCHAR(500) DEFAULT '',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                INDEX idx_lpl_created (created_at)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
        """)

        cur.execute("""
            CREATE TABLE IF NOT EXISTS tb_line_verify_codes (
                code VARCHAR(12) PRIMARY KEY,
                line_user_id VARCHAR(100) NOT NULL,
                display_name VARCHAR(160) DEFAULT '',
                picture_url VARCHAR(500) DEFAULT '',
                expires_at DATETIME NOT NULL,
                used_at DATETIME DEFAULT NULL,
                mem_user VARCHAR(100) DEFAULT NULL,
                INDEX idx_lvc_uid (line_user_id)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
        """)

        cur.execute("""
            CREATE TABLE IF NOT EXISTS tb_line_image_queue (
                id INT AUTO_INCREMENT PRIMARY KEY,
                batch_key VARCHAR(120) NOT NULL,
                line_message_id VARCHAR(80) NOT NULL,
                db_msg_id INT DEFAULT NULL,
                source_type VARCHAR(20) NOT NULL DEFAULT 'group',
                group_id VARCHAR(100) DEFAULT '',
                line_user_id VARCHAR(100) DEFAULT '',
                target_id VARCHAR(100) DEFAULT '',
                sender_name VARCHAR(160) DEFAULT '',
                sender_pic VARCHAR(500) DEFAULT '',
                linked_mem_user VARCHAR(100) DEFAULT NULL,
                is_verified TINYINT(1) NOT NULL DEFAULT 0,
                image_path VARCHAR(300) DEFAULT NULL,
                image_set_total INT NOT NULL DEFAULT 1,
                image_set_index INT NOT NULL DEFAULT 1,
                status VARCHAR(20) NOT NULL DEFAULT 'queued',
                result_verdict VARCHAR(20) DEFAULT '',
                error_text VARCHAR(300) DEFAULT '',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                processed_at DATETIME DEFAULT NULL,
                UNIQUE KEY uq_liq_msg (line_message_id),
                INDEX idx_liq_status_created (status, created_at),
                INDEX idx_liq_batch (batch_key, status)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
        """)

        if not _LINE_TABLES_READY:
            cur.execute("SHOW COLUMNS FROM tb_line_bot_config LIKE 'rich_menu_id'")
            if not cur.fetchone():
                cur.execute("ALTER TABLE tb_line_bot_config ADD COLUMN rich_menu_id VARCHAR(100) DEFAULT ''")
            cur.execute("SHOW COLUMNS FROM tb_line_member_links LIKE 'is_verified'")
            if not cur.fetchone():
                cur.execute("ALTER TABLE tb_line_member_links ADD COLUMN is_verified TINYINT(1) NOT NULL DEFAULT 0 AFTER mem_user")
            cur.execute("SHOW COLUMNS FROM tb_line_member_links LIKE 'verified_at'")
            if not cur.fetchone():
                cur.execute("ALTER TABLE tb_line_member_links ADD COLUMN verified_at DATETIME DEFAULT NULL AFTER is_verified")
    con.commit()
    _LINE_TABLES_READY = True


def get_line_bot_config(con=None):
    """Fetch LINE Bot config row from MySQL."""
    own_con = False
    try:
        if con is None:
            con = get_db_connection()
            own_con = True
        if not con:
            return None
        ensure_line_bot_tables(con)
        with con.cursor() as cur:
            cur.execute("SELECT * FROM tb_line_bot_config WHERE id = 1 LIMIT 1")
            return cur.fetchone()
    except Exception as e:
        logger.error(f"get_line_bot_config error: {e}")
        return None
    finally:
        if own_con and con:
            close_db_connection(con)


def is_line_bot_ready(cfg=None, feature=None):
    """Return True if LINE Messaging API Bot is enabled and has token + target_group_id."""
    if cfg is None:
        cfg = get_line_bot_config()
    if not cfg:
        return False
    if not int(cfg.get('bot_enabled') or 0):
        return False
    if not (cfg.get('channel_access_token') or '').strip():
        return False
    if not (cfg.get('target_group_id') or '').strip():
        return False
    if feature == 'workout' and not int(cfg.get('notify_workout') or 0):
        return False
    if feature == 'report' and not int(cfg.get('notify_report') or 0):
        return False
    if feature == 'birthday' and not int(cfg.get('notify_birthday') or 0):
        return False
    return True


def verify_line_signature(raw_body_bytes, signature_header, channel_secret):
    """Verify X-Line-Signature HMAC-SHA256."""
    if not channel_secret or not signature_header:
        return False
    mac = hmac.new(channel_secret.encode('utf-8'), raw_body_bytes, hashlib.sha256).digest()
    expected = base64.b64encode(mac).decode('utf-8')
    return hmac.compare_digest(expected, signature_header.strip())


def _log_push(con, direction, event_type, target_id, preview, image_url, status_code, resp_text):
    try:
        if not con:
            return
        ensure_line_bot_tables(con)
        with con.cursor() as cur:
            cur.execute("""
                INSERT INTO tb_line_push_logs
                    (direction, event_type, target_id, message_preview, image_url, http_status, response_body)
                VALUES (%s, %s, %s, %s, %s, %s, %s)
            """, (
                direction[:16],
                event_type[:40],
                (target_id or '')[:100],
                (preview or '')[:500],
                (image_url or '')[:500],
                int(status_code or 0),
                (resp_text or '')[:500],
            ))
        con.commit()
    except Exception as e:
        logger.warning(f"_log_push error: {e}")


def _fallback_web_push_on_429(con, target_id, preview, event_type='line_fallback'):
    """When LINE Messaging API returns HTTP 429 (monthly push limit), fall back to Web Push."""
    try:
        from app.services.web_push import send_browser_push_async
        target_users = None
        tid = (target_id or '').strip()
        if tid.startswith('U') and con:
            try:
                with con.cursor() as cur:
                    cur.execute(
                        "SELECT mem_user FROM tb_line_member_links WHERE line_user_id = %s AND mem_user IS NOT NULL LIMIT 1",
                        (tid,),
                    )
                    row = cur.fetchone()
                    if row and row.get('mem_user'):
                        target_users = [row['mem_user']]
            except Exception:
                pass
        body_txt = (str(preview or '').strip() or 'มีการแจ้งเตือนใหม่จาก Dream Team')[:240]
        title_txt = '🔔 Dream Team Alert'
        send_browser_push_async(
            title=title_txt,
            body=body_txt,
            target_url='/dashboard',
            target_users=target_users,
            created_by=f'LINE_429_Fallback:{event_type}'[:95],
        )
        logger.warning(f"LINE HTTP 429 ({event_type}) -> triggered Web Push fallback (targets={target_users or 'all'})")
    except Exception as ex:
        logger.warning(f"_fallback_web_push_on_429 error: {ex}")


_LINE_QUOTA_CACHE = {'ts': 0.0, 'token_hash': '', 'data': None}
_NOTIFY_CHANNEL_READY = False

NOTIFY_FUNCTIONS_META = [
    {'key': 'workout', 'title': 'ลงผลออกกำลังกาย', 'desc': 'แจ้งเมื่อสมาชิกส่งผลออกกำลังกายใหม่', 'icon': 'bi-activity', 'default': 'both'},
    {'key': 'daily_report', 'title': 'Activity Daily Report', 'desc': 'รายงานยอดสะสมรายวัน & สุ่มตรวจกิจกรรม', 'icon': 'bi-bar-chart-line-fill', 'default': 'both'},
    {'key': 'pdf_report', 'title': 'รายงาน Executive PDF', 'desc': 'ส่งรายงาน PDF แบบกดส่งเองและตั้งเวลา', 'icon': 'bi-file-earmark-pdf-fill', 'default': 'both'},
    {'key': 'birthday', 'title': 'อวยพรวันเกิดสมาชิก', 'desc': 'แจ้งเตือนวันเกิดสมาชิกอัตโนมัติ', 'icon': 'bi-cake2-fill', 'default': 'both'},
    {'key': 'announce', 'title': 'ประกาศใหม่จากแอดมิน', 'desc': 'แจ้งเมื่อเผยแพร่ประกาศใหม่ในหน้าเว็บ', 'icon': 'bi-megaphone-fill', 'default': 'both'},
    {'key': 'approval', 'title': 'ผลการอนุมัติ / ปฏิเสธ', 'desc': 'แจ้งผลตรวจกิจกรรมและข้อมูลสุขภาพ', 'icon': 'bi-check2-circle', 'default': 'inapp'},
    {'key': 'milestone', 'title': 'สถิติใหม่ & Milestone', 'desc': 'ฉลองเมื่อสมาชิกทำสถิติใหม่ / ครบเกณฑ์', 'icon': 'bi-trophy-fill', 'default': 'both'},
    {'key': 'streak_rescue', 'title': 'เตือน Streak & สรุปสัปดาห์', 'desc': 'เตือน 19:00 น. รักษา Streak และสรุปเช้าวันจันทร์', 'icon': 'bi-fire', 'default': 'both'},
    {'key': 'duel_nudge', 'title': 'สะกิดเพื่อน & ดวล 1v1', 'desc': 'แจ้งเตือน Buddy Nudge และคำท้าดวลรายสัปดาห์', 'icon': 'bi-lightning-charge-fill', 'default': 'inapp'},
    {'key': 'manual_broadcast', 'title': 'ส่งข้อความด่วน (Admin)', 'desc': 'ข้อความทดสอบและประกาศด่วนจากหน้าควบคุมบอท', 'icon': 'bi-send-fill', 'default': 'both'},
]

_EVENT_ALIAS_MAP = {
    'report': 'daily_report',
    'daily_report': 'daily_report',
    'pdf_report': 'pdf_report',
    'workout': 'workout',
    'birthday': 'birthday',
    'announce': 'announce',
    'approval': 'approval',
    'milestone': 'milestone',
    'streak_rescue': 'streak_rescue',
    'duel_nudge': 'duel_nudge',
    'manual': 'manual_broadcast',
    'test': 'manual_broadcast',
    'manual_broadcast': 'manual_broadcast',
}


def get_default_notify_routes():
    return {item['key']: item['default'] for item in NOTIFY_FUNCTIONS_META}


def parse_notify_routes(cfg):
    """Return normalized dict {func_key: 'off'|'line_group'|'inapp'|'both'} from config row."""
    routes = get_default_notify_routes()
    raw = (cfg or {}).get('notify_routes_json')
    if raw:
        try:
            parsed = json.loads(raw) if isinstance(raw, str) else raw
            if isinstance(parsed, dict):
                for k, v in parsed.items():
                    sv = str(v or '').strip().lower()
                    if k in routes and sv in ('off', 'line_group', 'inapp', 'both'):
                        routes[k] = sv
        except Exception:
            pass
    # Respect legacy boolean toggles if routes_json was never customized
    if not raw and cfg:
        fallback_ch = (cfg.get('notify_channel') or 'both').strip().lower()
        if fallback_ch not in ('line_group', 'inapp', 'both'):
            fallback_ch = 'both'
        if not int(cfg.get('notify_workout', 1) or 0):
            routes['workout'] = 'off'
        else:
            routes['workout'] = fallback_ch
        if not int(cfg.get('notify_report', 1) or 0):
            routes['daily_report'] = 'off'
        else:
            routes['daily_report'] = fallback_ch
        if not int(cfg.get('notify_birthday', 1) or 0):
            routes['birthday'] = 'off'
        else:
            routes['birthday'] = fallback_ch
    return routes


def get_notify_route(event_key, con=None):
    """Resolve effective routing ('off' | 'line_group' | 'inapp' | 'both') for a given notification function."""
    norm_key = _EVENT_ALIAS_MAP.get((event_key or '').strip().lower(), (event_key or '').strip().lower())
    own_con = False
    try:
        if con is None:
            con = get_db_connection()
            own_con = True
        if con:
            ensure_notify_channel_column(con)
            cfg = get_line_bot_config(con) or {}
            routes = parse_notify_routes(cfg)
            if norm_key in routes:
                return routes[norm_key]
            ch = (cfg.get('notify_channel') or 'both').strip().lower()
            return ch if ch in ('off', 'line_group', 'inapp', 'both') else 'both'
    except Exception:
        pass
    finally:
        if own_con and con:
            close_db_connection(con)
    return get_default_notify_routes().get(norm_key, 'both')


def dispatch_event_notification(
    event_key,
    title,
    message_text,
    target_url='/dashboard',
    target_users=None,
    image_url=None,
    created_by='System',
    con=None,
    channel_override=None,
):
    """Unified per-function notification dispatcher supporting off / line_group / inapp / both."""
    eff_channel = (channel_override or get_notify_route(event_key, con=con) or 'both').strip().lower()
    if eff_channel == 'off':
        return 200, 'Skipped (channel=off)'

    clean_text = (message_text or '').strip()
    inapp_ok = False
    if eff_channel in ('inapp', 'both'):
        try:
            from app.services.web_push import send_browser_push_async
            send_browser_push_async(
                title=title or '📢 แจ้งเตือนจาก Dream Team',
                body=(clean_text[:220] or title or 'มีอัปเดตใหม่ใน Dream Team'),
                target_url=target_url or '/dashboard',
                target_users=target_users,
                created_by=created_by or 'System',
            )
            inapp_ok = True
            own_log_con = False
            lcon = con
            try:
                if lcon is None:
                    lcon = get_db_connection()
                    own_log_con = True
                if lcon:
                    _log_push(lcon, 'inapp', event_key, 'web_push' if not target_users else ','.join(list(target_users)[:5]), clean_text, image_url or '', 200, '{"ok":true,"channel":"inapp"}')
            finally:
                if own_log_con and lcon:
                    close_db_connection(lcon)
        except Exception as _err:
            logger.warning(f"dispatch_event_notification inapp error ({event_key}): {_err}")

    if eff_channel == 'inapp':
        return (200, 'inapp_ok') if inapp_ok else (500, 'inapp_failed')

    # Send to LINE Group as well (force channel='line_group' so push_to_group doesn't duplicate In-App)
    line_text = f"{title}\n{clean_text}" if (title and title not in clean_text) else (clean_text or title)
    code, resp_text = push_to_group(line_text, image_url=image_url, event_type=event_key, con=con, channel='line_group')
    if code == 200:
        return 200, resp_text
    if eff_channel == 'both' and inapp_ok:
        return 200, f'ส่ง In-App Notify สำเร็จแล้ว (LINE กลุ่ม HTTP {code})'
    return code, resp_text


def ensure_notify_channel_column(con):
    """Idempotently ensure tb_line_bot_config has notify_channel and notify_routes_json."""
    global _NOTIFY_CHANNEL_READY
    if _NOTIFY_CHANNEL_READY or not con:
        return
    try:
        with con.cursor() as cur:
            cur.execute(
                "SELECT column_name FROM information_schema.columns "
                "WHERE table_schema = DATABASE() AND table_name = 'tb_line_bot_config' "
                "AND column_name IN ('notify_channel', 'notify_routes_json')"
            )
            existing = {(r.get('column_name') or r.get('COLUMN_NAME') or '').lower() for r in (cur.fetchall() or [])}
            if 'notify_channel' not in existing:
                cur.execute(
                    "ALTER TABLE tb_line_bot_config ADD COLUMN notify_channel VARCHAR(20) NOT NULL DEFAULT 'both'"
                )
            if 'notify_routes_json' not in existing:
                cur.execute(
                    "ALTER TABLE tb_line_bot_config ADD COLUMN notify_routes_json TEXT DEFAULT NULL"
                )
            con.commit()
        _NOTIFY_CHANNEL_READY = True
    except Exception as _nc_err:
        logger.warning(f"ensure_notify_channel_column skipped: {_nc_err}")


def get_line_push_quota(token):
    """Fetch LINE Messaging API monthly push quota & consumption (cached 5 minutes)."""
    tok = (token or '').strip()
    if not tok:
        return None
    import hashlib
    th = hashlib.sha256(tok.encode('utf-8')).hexdigest()[:12]
    now = time.time()
    if _LINE_QUOTA_CACHE['data'] and _LINE_QUOTA_CACHE['token_hash'] == th and (now - _LINE_QUOTA_CACHE['ts']) < 300:
        return _LINE_QUOTA_CACHE['data']
    try:
        hdrs = {'Authorization': f'Bearer {tok}'}
        r_q = requests.get(f"{LINE_API_BASE}/message/quota", headers=hdrs, timeout=6)
        r_c = requests.get(f"{LINE_API_BASE}/message/quota/consumption", headers=hdrs, timeout=6)
        q_json = r_q.json() if r_q.status_code == 200 else {}
        c_json = r_c.json() if r_c.status_code == 200 else {}
        limit_val = int(q_json.get('value') or 0) if q_json.get('type') == 'limited' else 0
        used_val = int(c_json.get('totalUsage') or 0)
        pct = round(min(100.0, (used_val / limit_val) * 100.0), 1) if limit_val > 0 else 0.0
        data = {
            'type': q_json.get('type') or 'unknown',
            'limit': limit_val,
            'used': used_val,
            'remaining': max(0, limit_val - used_val) if limit_val > 0 else None,
            'pct': pct,
            'exhausted': bool(limit_val > 0 and used_val >= limit_val),
        }
        _LINE_QUOTA_CACHE.update({'ts': now, 'token_hash': th, 'data': data})
        return data
    except Exception as e:
        logger.debug(f"get_line_push_quota error: {e}")
        return None


def push_to_group(message_text, image_url=None, event_type='general', target_id=None, con=None, channel=None):
    """Dispatch notification to LINE Group, In-App Web Push, or Both based on channel / config."""
    own_con = False
    try:
        if con is None:
            con = get_db_connection()
            own_con = True
        ensure_notify_channel_column(con)
        cfg = get_line_bot_config(con)
        if not cfg:
            return 500, "No config"

        if channel is not None:
            eff_channel = str(channel).strip().lower()
        else:
            routes = parse_notify_routes(cfg)
            norm_ev = _EVENT_ALIAS_MAP.get((event_type or '').strip().lower(), (event_type or '').strip().lower())
            eff_channel = routes.get(norm_ev) or (cfg.get('notify_channel') or 'both').strip().lower()
        if eff_channel == 'off':
            return 200, '{"ok":true,"skipped":"channel_off"}'
        if eff_channel not in ('line_group', 'inapp', 'both'):
            eff_channel = 'both'

        clean_text = (message_text or '').strip()
        clean_img = (image_url or '').strip()
        if not clean_text and not clean_img.startswith('https://'):
            return 400, "Empty message"

        inapp_ok = False
        if eff_channel in ('inapp', 'both'):
            try:
                from app.services.web_push import send_browser_push_async
                title_map = {
                    'report': '📊 Dream Team — รายงานทีม',
                    'birthday': '🎂 Dream Team — อวยพรวันเกิด',
                    'workout': '🏃 Dream Team — กิจกรรมใหม่',
                    'test': '🔔 Dream Team — ทดสอบแจ้งเตือน In-App',
                    'manual': '📢 ประกาศจาก Dream Team',
                }
                push_title = title_map.get(event_type, '📢 แจ้งเตือนจาก Dream Team')
                body_preview = clean_text[:220] if clean_text else 'มีอัปเดตใหม่ใน Dream Team'
                send_browser_push_async(
                    title=push_title,
                    body=body_preview,
                    target_url='/dashboard',
                    created_by='LINE_Bot_Hub',
                )
                inapp_ok = True
                _log_push(con, 'inapp', event_type, 'web_push_all', clean_text, clean_img, 200, '{"ok":true,"channel":"inapp"}')
            except Exception as _ip_err:
                logger.warning(f"In-App notify dispatch error: {_ip_err}")
                _log_push(con, 'inapp', event_type, 'web_push_all', clean_text, clean_img, 500, str(_ip_err)[:300])

        if eff_channel == 'inapp':
            if inapp_ok:
                return 200, '{"ok":true,"channel":"inapp"}'
            return 500, "In-App Notify failed"

        token = (cfg.get('channel_access_token') or '').strip()
        to_id = (target_id or cfg.get('target_group_id') or '').strip()
        if not token or not to_id:
            if eff_channel == 'both' and inapp_ok:
                return 200, 'ส่ง In-App Notify สำเร็จแล้ว (ยังไม่ได้ตั้งค่า LINE Token/Group ID)'
            return 400, "Missing Channel Access Token or Target Group ID"

        messages = []
        if clean_text:
            messages.append({'type': 'text', 'text': clean_text[:4900]})
        if clean_img.startswith('https://'):
            messages.append({
                'type': 'image',
                'originalContentUrl': clean_img,
                'previewImageUrl': clean_img,
            })

        resp = requests.post(
            f"{LINE_API_BASE}/message/push",
            headers={
                'Authorization': f'Bearer {token}',
                'Content-Type': 'application/json',
            },
            json={'to': to_id, 'messages': messages},
            timeout=20,
        )
        _log_push(con, 'push', event_type, to_id, clean_text, clean_img, resp.status_code, resp.text)
        if resp.status_code == 429:
            if eff_channel == 'line_group':
                _fallback_web_push_on_429(con, to_id, clean_text or 'Dream Team Update', event_type=event_type)
            elif eff_channel == 'both' and inapp_ok:
                return 200, 'ส่ง In-App Notify สำเร็จแล้ว (LINE กลุ่มติดโควตารายเดือน 429)'
        return resp.status_code, resp.text
    except Exception as e:
        logger.error(f"push_to_group error: {e}")
        return 500, str(e)
    finally:
        if own_con and con:
            close_db_connection(con)


def _sanitize_flex_payload(msg):
    """Deep sanitizer ensuring LINE API never rejects Flex payloads (empty text, overlong altText/labels, >12 bubbles)."""
    if not isinstance(msg, dict) or msg.get('type') != 'flex':
        return msg
    out = copy.deepcopy(msg)
    alt = str(out.get('altText') or '').strip()
    out['altText'] = (alt[:400] if alt else 'Dream Team Message')

    def _clean(node):
        if isinstance(node, dict):
            ntype = node.get('type')
            if ntype == 'text':
                txt = str(node.get('text') or '').strip()
                node['text'] = txt[:2000] if txt else '-'
            elif ntype == 'button':
                node.setdefault('adjustMode', 'shrink-to-fit')
                act = node.get('action')
                if isinstance(act, dict) and 'label' in act:
                    lbl = str(act.get('label') or '').strip()
                    act['label'] = (lbl[:40] if lbl else 'ดูเพิ่ม')
            elif ntype == 'carousel' and isinstance(node.get('contents'), list):
                node['contents'] = node['contents'][:12]
            for v in node.values():
                if isinstance(v, (dict, list)):
                    _clean(v)
        elif isinstance(node, list):
            for it in node:
                _clean(it)

    _clean(out.get('contents'))
    return out


def _sanitize_quick_reply(qr):
    """Ensure Quick Reply obeys LINE limits (max 13 items, label 1..20 chars)."""
    if not isinstance(qr, dict) or not isinstance(qr.get('items'), list):
        return None
    clean_items = []
    for it in qr['items'][:13]:
        if not isinstance(it, dict):
            continue
        act = it.get('action')
        if not isinstance(act, dict):
            continue
        item_cp = copy.deepcopy(it)
        lbl = str(item_cp['action'].get('label') or '').strip()
        if not lbl:
            continue
        item_cp['action']['label'] = lbl[:20]
        clean_items.append(item_cp)
    return {'items': clean_items} if clean_items else None


def build_contextual_quick_reply(context='default', is_verified=True):
    """Build crisp, context-aware 1-tap Quick Reply chips (max 13 items, label <= 20 chars)."""
    def _chip(label, text):
        return {"type": "action", "action": {"type": "message", "label": label[:20], "text": text}}

    presets = {
        'summary': [
            _chip("📊 สถิติฉัน", "#สถิติฉัน"),
            _chip("👟 ก้าวเดิน", "#ก้าวเดิน"),
            _chip("⚔️ ดวลคู่แข่ง", "#ดวล"),
            _chip("🏅 เหรียญฉัน", "#เหรียญฉัน"),
            _chip("💧 ดื่มน้ำ", "#ดื่มน้ำ"),
            _chip("🍽️ มื้อวันนี้", "#มื้อวันนี้"),
            _chip("🗓️ ตารางซ้อม", "#ตารางซ้อม"),
            _chip("📄 รายงาน PDF", "#รายงานpdf"),
            _chip("📋 เมนูทั้งหมด", "#เมนู"),
        ],
        'menu': [
            _chip("🏆 สรุปทีม", "#สรุป"),
            _chip("📊 สถิติฉัน", "#สถิติฉัน"),
            _chip("💧 ดื่มน้ำ", "#ดื่มน้ำ"),
            _chip("🍽️ ส่งอาหาร", "#ส่งอาหาร"),
            _chip("🥗 มื้อวันนี้", "#มื้อวันนี้"),
            _chip("👟 ก้าวเดิน", "#ก้าวเดิน"),
            _chip("🩺 สุขภาพ", "#สุขภาพ"),
            _chip("🏅 เหรียญฉัน", "#เหรียญฉัน"),
            _chip("🗓️ ตารางซ้อม", "#ตารางซ้อม"),
            _chip("🎲 ภารกิจ", "#ภารกิจ"),
            _chip("🤖 โค้ช AI", "#คุยกับAI"),
        ],
        'water': [
            _chip("💧 +250 ml", "#น้ำ 250"),
            _chip("🥤 +500 ml", "#น้ำ 500"),
            _chip("🍽️ มื้อวันนี้", "#มื้อวันนี้"),
            _chip("🍽️ ส่งอาหาร", "#ส่งอาหาร"),
            _chip("🥗 โภชนาการ", "#โภชนาการ"),
            _chip("👟 ก้าวเดิน", "#ก้าวเดิน"),
            _chip("📊 สถิติฉัน", "#สถิติฉัน"),
            _chip("🏆 สรุปทีม", "#สรุป"),
        ],
        'meals': [
            _chip("🍽️ ส่งรูปอาหาร", "#ส่งอาหาร"),
            _chip("🍽️ มื้อวันนี้", "#มื้อวันนี้"),
            _chip("💧 +250 ml", "#น้ำ 250"),
            _chip("💧 ดื่มน้ำ", "#ดื่มน้ำ"),
            _chip("🥗 เป้าแคลอรี", "#โภชนาการ"),
            _chip("🩺 สุขภาพ", "#สุขภาพ"),
            _chip("📊 สถิติฉัน", "#สถิติฉัน"),
            _chip("🏆 สรุปทีม", "#สรุป"),
        ],
        'badges': [
            _chip("📊 สถิติฉัน", "#สถิติฉัน"),
            _chip("⚔️ ดวลคู่แข่ง", "#ดวล"),
            _chip("🏆 สรุปทีม", "#สรุป"),
            _chip("👟 ก้าวเดิน", "#ก้าวเดิน"),
            _chip("📅 ประวัติ", "#ประวัติ"),
            _chip("🗓️ ตารางซ้อม", "#ตารางซ้อม"),
            _chip("💧 ดื่มน้ำ", "#ดื่มน้ำ"),
            _chip("🎲 ภารกิจ", "#ภารกิจ"),
        ],
        'plan': [
            _chip("🎲 สุ่มภารกิจ", "#ภารกิจ"),
            _chip("🗓️ ตารางซ้อม", "#ตารางซ้อม"),
            _chip("📊 สถิติฉัน", "#สถิติฉัน"),
            _chip("💧 ดื่มน้ำ", "#ดื่มน้ำ"),
            _chip("🍽️ มื้อวันนี้", "#มื้อวันนี้"),
            _chip("🏅 เหรียญฉัน", "#เหรียญฉัน"),
            _chip("🏆 สรุปทีม", "#สรุป"),
            _chip("🤖 โค้ช AI", "#คุยกับAI"),
        ],
        'health': [
            _chip("🩺 สแกนสุขภาพ", "#ส่งสุขภาพ"),
            _chip("🥗 โภชนาการ", "#โภชนาการ"),
            _chip("🍽️ มื้อวันนี้", "#มื้อวันนี้"),
            _chip("💧 ดื่มน้ำ", "#ดื่มน้ำ"),
            _chip("✨ ส่งหน้า", "#ส่งหน้า"),
            _chip("🧍 ส่งหุ่น", "#ส่งหุ่น"),
            _chip("📊 สถิติฉัน", "#สถิติฉัน"),
            _chip("🏆 สรุปทีม", "#สรุป"),
        ],
        'studio': [
            _chip("✨ ส่งหน้า", "#ส่งหน้า"),
            _chip("🧍 ส่งหุ่น", "#ส่งหุ่น"),
            _chip("🎬 เทียบหน้า", "#เทียบหน้า"),
            _chip("🎬 เทียบหุ่น", "#เทียบหุ่น"),
            _chip("🩺 สุขภาพ", "#สุขภาพ"),
            _chip("📊 สถิติฉัน", "#สถิติฉัน"),
            _chip("❌ ยกเลิกโหมด", "#ยกเลิกโหมด"),
        ],
        'steps': [
            _chip("🏆 สรุปทีม", "#สรุป"),
            _chip("📊 สถิติฉัน", "#สถิติฉัน"),
            _chip("💧 ดื่มน้ำ", "#ดื่มน้ำ"),
            _chip("🩺 สุขภาพ", "#สุขภาพ"),
            _chip("🏅 เหรียญฉัน", "#เหรียญฉัน"),
            _chip("🎲 ภารกิจ", "#ภารกิจ"),
            _chip("📋 เมนูทั้งหมด", "#เมนู"),
        ],
        'admin': [
            _chip("📋 รอตรวจ", "#รอตรวจ"),
            _chip("🏆 สรุปทีม", "#สรุป"),
            _chip("📄 รายงาน PDF", "#รายงานpdf"),
            _chip("📊 สถิติฉัน", "#สถิติฉัน"),
            _chip("📋 เมนูทั้งหมด", "#เมนู"),
        ],
        'default': [
            _chip("🏆 สรุปทีม", "#สรุป"),
            _chip("📊 สถิติฉัน", "#สถิติฉัน"),
            _chip("💧 ดื่มน้ำ", "#ดื่มน้ำ"),
            _chip("🍽️ มื้อวันนี้", "#มื้อวันนี้"),
            _chip("🍽️ ส่งอาหาร", "#ส่งอาหาร"),
            _chip("👟 ก้าวเดิน", "#ก้าวเดิน"),
            _chip("🩺 สุขภาพ", "#สุขภาพ"),
            _chip("🏅 เหรียญฉัน", "#เหรียญฉัน"),
            _chip("🗓️ ตารางซ้อม", "#ตารางซ้อม"),
            _chip("⚔️ ดวลคู่แข่ง", "#ดวล"),
            _chip("🎲 ภารกิจ", "#ภารกิจ"),
            _chip("🤖 โค้ช AI", "#คุยกับAI"),
        ],
    }

    items = list(presets.get(context, presets['default']))
    if not is_verified:
        items.insert(0, _chip("🔐 ยืนยันตัวตน", "#ยืนยันตัวตน"))
    return _sanitize_quick_reply({"items": items[:13]})


def push_messages(target_id, messages, quick_reply=None, event_type='queue_batch', con=None):
    """Push rich messages (text/flex + optional Quick Reply) to a LINE user or group."""
    if not target_id or not messages:
        return 400, "Missing target_id or messages"
    own_con = False
    try:
        if con is None:
            con = get_db_connection()
            own_con = True
        cfg = get_line_bot_config(con)
        token = (cfg.get('channel_access_token') or '').strip() if cfg else ''
        if not token:
            return 400, "Missing token"
        payload_msgs = [_sanitize_flex_payload(dict(m)) for m in messages[:5]]
        clean_qr = _sanitize_quick_reply(quick_reply)
        if clean_qr and payload_msgs:
            payload_msgs[-1]['quickReply'] = clean_qr
        resp = requests.post(
            f"{LINE_API_BASE}/message/push",
            headers={'Authorization': f'Bearer {token}', 'Content-Type': 'application/json'},
            json={'to': target_id, 'messages': payload_msgs},
            timeout=20,
        )
        preview = payload_msgs[0].get('text') or payload_msgs[0].get('altText') or 'rich_push'
        _log_push(con, 'push', event_type, target_id, str(preview)[:450], '', resp.status_code, resp.text)
        if resp.status_code == 429:
            _fallback_web_push_on_429(con, target_id, preview, event_type=event_type)
        return resp.status_code, resp.text
    except Exception as e:
        logger.error(f"push_messages error: {e}")
        return 500, str(e)
    finally:
        if own_con and con:
            close_db_connection(con)


def reply_messages(reply_token, messages, quick_reply=None, event_type='bot_reply', target_id='', con=None):
    """Reply with rich LINE messages (text/flex) and optional Quick Reply shortcut chips."""
    if not reply_token or not messages:
        return 400, "Missing reply_token or messages"
    own_con = False
    try:
        if con is None:
            con = get_db_connection()
            own_con = True
        cfg = get_line_bot_config(con)
        token = (cfg.get('channel_access_token') or '').strip() if cfg else ''
        if not token:
            return 400, "Missing token"
        payload_msgs = [_sanitize_flex_payload(dict(m)) for m in messages[:5]]
        clean_qr = _sanitize_quick_reply(quick_reply)
        if clean_qr and payload_msgs:
            payload_msgs[-1]['quickReply'] = clean_qr
        resp = requests.post(
            f"{LINE_API_BASE}/message/reply",
            headers={
                'Authorization': f'Bearer {token}',
                'Content-Type': 'application/json',
            },
            json={'replyToken': reply_token, 'messages': payload_msgs},
            timeout=15,
        )
        preview = payload_msgs[0].get('text') or payload_msgs[0].get('altText') or 'rich_message'
        _log_push(con, 'reply', event_type, target_id, str(preview)[:450], '', resp.status_code, resp.text)
        return resp.status_code, resp.text
    except Exception as e:
        logger.error(f"reply_messages error: {e}")
        return 500, str(e)
    finally:
        if own_con and con:
            close_db_connection(con)


def reply_message(reply_token, message_text, event_type='bot_reply', target_id='', con=None):
    """Reply to a LINE webhook event using replyToken (free, does not consume push quota)."""
    if not reply_token or not message_text:
        return 400, "Missing reply_token or text"
    clean_text = str(message_text).strip()[:4900]
    return reply_messages(reply_token, [{'type': 'text', 'text': clean_text}], event_type=event_type, target_id=target_id, con=con)


def fetch_line_profile(token, user_id, group_id=None):
    """Fetch LINE user's displayName & pictureUrl (group member profile first, then fallback)."""
    if not token or not user_id:
        return '', ''
    headers = {'Authorization': f'Bearer {token}'}
    urls = []
    if group_id:
        urls.append(f"{LINE_API_BASE}/group/{group_id}/member/{user_id}")
    urls.append(f"{LINE_API_BASE}/profile/{user_id}")
    for u in urls:
        try:
            r = requests.get(u, headers=headers, timeout=8)
            if r.status_code == 200:
                d = r.json()
                return (d.get('displayName') or '').strip(), (d.get('pictureUrl') or '').strip()
        except Exception:
            continue
    return '', ''


def fetch_line_group_summary(token, group_id):
    """Fetch LINE group name from Messaging API."""
    if not token or not group_id:
        return ''
    try:
        r = requests.get(
            f"{LINE_API_BASE}/group/{group_id}/summary",
            headers={'Authorization': f'Bearer {token}'},
            timeout=8,
        )
        if r.status_code == 200:
            return (r.json().get('groupName') or '').strip()
    except Exception:
        pass
    return ''


def download_line_image(token, message_id):
    """Download an image sent in LINE chat and save under static/uploads/line_chat/."""
    if not token or not message_id:
        return None
    try:
        r = requests.get(
            f"{LINE_DATA_BASE}/message/{message_id}/content",
            headers={'Authorization': f'Bearer {token}'},
            timeout=25,
        )
        if r.status_code != 200 or not r.content:
            return None
        ctype = (r.headers.get('Content-Type') or 'image/jpeg').lower()
        ext = '.png' if 'png' in ctype else ('.webp' if 'webp' in ctype else '.jpg')
        fname = f"line_{datetime.now().strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}{ext}"
        abs_path = os.path.join(LINE_CHAT_UPLOAD_DIR, fname)
        with open(abs_path, 'wb') as f:
            f.write(r.content)
        return f"static/uploads/line_chat/{fname}"
    except Exception as e:
        logger.error(f"download_line_image error: {e}")
        return None


def parse_workout_from_thai_text(text):
    """Extract workout duration (minutes), distance (km), and activity description from natural Thai/EN chat."""
    if not text:
        return None
    t = text.strip()

    # 1. Explicit command: #ลงข้อมูล 45 5.2 วิ่งสวนลุม
    m_cmd = re.match(r'^#(?:ลงข้อมูล|workout|log)\s+(\d+(?:\.\d+)?)(?:\s+(\d+(?:\.\d+)?))?(?:\s+(.*))?$', t, re.IGNORECASE)
    if m_cmd:
        mins = round(float(m_cmd.group(1)), 1)
        dist = round(float(m_cmd.group(2)), 2) if m_cmd.group(2) else 0.0
        desc = (m_cmd.group(3) or 'ออกกำลังกาย (จากแชท LINE)').strip()[:200]
        if 1 <= mins <= 600:
            return {'duration_min': mins, 'distance_km': dist, 'wo_date': date.today().isoformat(), 'desc': desc, 'source': 'command'}

    # 2. Natural language detection (must contain an exercise keyword + duration or distance)
    workout_kw = re.search(r'(วิ่ง|เดิน|ปั่น|ว่ายน้ำ|ฟิตเนส|เวท|โยคะ|แบด|ฟุตบอล|ออกกำลังกาย|ซ้อม|run|walk|bike|swim|gym|workout|cardio)', t, re.IGNORECASE)
    if not workout_kw:
        return None

    mins = 0.0
    m_hr = re.search(r'(\d+(?:\.\d+)?)\s*(?:ชม\.?|ชั่วโมง|hr|hour)', t, re.IGNORECASE)
    m_min = re.search(r'(\d+(?:\.\d+)?)\s*(?:นาที|น\.|min|mins)', t, re.IGNORECASE)
    if m_hr:
        mins += float(m_hr.group(1)) * 60.0
    if m_min:
        mins += float(m_min.group(1))

    dist = 0.0
    m_dist = re.search(r'(\d+(?:\.\d+)?)\s*(?:กม\.?|กิโล|km|k\b)', t, re.IGNORECASE)
    if m_dist:
        dist = round(float(m_dist.group(1)), 2)

    if mins <= 0 and dist <= 0:
        return None
    if mins <= 0 and dist > 0:
        # Estimate ~8 min/km if only distance provided
        mins = round(dist * 8.0, 1)

    return {
        'duration_min': round(mins, 1),
        'distance_km': dist,
        'wo_date': date.today().isoformat(),
        'desc': f"{t[:160]} (จากแชท LINE)",
        'source': 'natural_chat',
    }


def _strip_4byte_utf8(text):
    """Remove 4-byte UTF-8 chars (emojis) when comparing against legacy utf8mb3 MySQL columns."""
    if not text:
        return ''
    return ''.join(ch for ch in str(text) if ord(ch) <= 0xFFFF).strip()


def _resolve_linked_member(con, line_user_id, display_name=''):
    """Find linked tb_member username for a LINE userId (or fuzzy match display_name safely)."""
    with con.cursor() as cur:
        cur.execute("SELECT mem_user FROM tb_line_member_links WHERE line_user_id = %s LIMIT 1", (line_user_id,))
        row = cur.fetchone()
        if row and row.get('mem_user'):
            return row['mem_user']

        # Upsert seen LINE user into tb_line_member_links for easy admin mapping
        if line_user_id:
            try:
                cur.execute("""
                    INSERT INTO tb_line_member_links (line_user_id, display_name, linked_by)
                    VALUES (%s, %s, 'unlinked')
                    ON DUPLICATE KEY UPDATE display_name = IF(%s != '', %s, display_name)
                """, (line_user_id, display_name[:160], display_name[:160], display_name[:160]))
                con.commit()
            except Exception as e:
                logger.warning(f"Upsert tb_line_member_links error: {e}")

        # Soft auto-match against legacy utf8mb3 tb_member (strip 4-byte emojis to prevent Error 1267)
        clean_name = _strip_4byte_utf8(display_name)
        if clean_name:
            try:
                cur.execute(
                    """
                    SELECT mem_user FROM tb_member
                    WHERE mem_status = 1
                      AND (LOWER(CONVERT(mem_fname USING utf8mb4)) = LOWER(%s)
                           OR LOWER(CONVERT(mem_user USING utf8mb4)) = LOWER(%s))
                    LIMIT 1
                    """,
                    (clean_name, clean_name)
                )
                m = cur.fetchone()
                if m and m.get('mem_user'):
                    cur.execute(
                        "UPDATE tb_line_member_links SET mem_user = %s, linked_by = 'auto_name' WHERE line_user_id = %s",
                        (m['mem_user'], line_user_id)
                    )
                    con.commit()
                    return m['mem_user']
            except Exception as e:
                logger.warning(f"Soft auto-match display_name error: {e}")
    return None


def _normalize_smart_date(raw_date):
    """Parse Today/Yesterday/Thai/BE/Gregorian date strings into safe YYYY-MM-DD (never future)."""
    today = date.today()
    if not raw_date:
        return today.isoformat()
    s = str(raw_date).strip()
    sl = s.lower()
    if not sl or sl in ('null', 'none', 'today', 'วันนี้', 'now'):
        return today.isoformat()
    if sl in ('yesterday', 'เมื่อวาน', 'เมื่อวานนี้'):
        return (today - timedelta(days=1)).isoformat()

    parsed_d = None
    # Try ISO YYYY-MM-DD
    m_iso = re.search(r'(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})', s)
    if m_iso:
        y, mo, da = int(m_iso.group(1)), int(m_iso.group(2)), int(m_iso.group(3))
        if y > 2400:
            y -= 543
        try:
            parsed_d = date(y, mo, da)
        except ValueError:
            parsed_d = None

    # Try DD/MM/YYYY or DD/MM/YY
    if parsed_d is None:
        m_dmy = re.search(r'(\d{1,2})[-/.](\d{1,2})[-/.](\d{2,4})', s)
        if m_dmy:
            da, mo, y = int(m_dmy.group(1)), int(m_dmy.group(2)), int(m_dmy.group(3))
            if y < 100:
                y = (2500 + y - 543) if y >= 60 else (2000 + y)
            elif y > 2400:
                y -= 543
            try:
                parsed_d = date(y, mo, da)
            except ValueError:
                parsed_d = None

    if parsed_d is None:
        return today.isoformat()
    # Clamp future dates or absurdly old dates
    if parsed_d > today or (today - parsed_d).days > 365:
        return today.isoformat()
    return parsed_d.isoformat()


def ingest_workout_from_line_detailed(con, mem_user, parsed_data, image_path=None):
    """Insert a parsed LINE workout into tb_workout_inputdata (allowing multiple/day, max 1 point/day) and return rich metadata."""
    if not con or not mem_user or not parsed_data:
        return None
    wo_time = max(0.0, round(_safe_float(parsed_data.get('duration_min'), 0.0), 1))
    wo_dist = max(0.0, round(_safe_float(parsed_data.get('distance_km'), 0.0), 2))
    wo_date = _normalize_smart_date(parsed_data.get('wo_date') or parsed_data.get('date'))
    wo_desc = str(parsed_data.get('desc') or 'ออกกำลังกาย (LINE Bot)')[:250]

    with con.cursor() as cur:
        cur.execute("SELECT set_actmin, set_autoapprove, set_lastdate FROM tb_setting LIMIT 1")
        st = cur.fetchone() or {}
        actmin = float(st.get('set_actmin') or 30)
        auto_app = str(st.get('set_autoapprove') or 'off').lower() == 'on'
        lastdate_limit = int(st.get('set_lastdate') or 7)

        cur.execute("SELECT mem_fname FROM tb_member WHERE LOWER(mem_user) = LOWER(%s) LIMIT 1", (mem_user,))
        m_row = cur.fetchone() or {}
        wo_fname = (m_row.get('mem_fname') or mem_user)[:100]

        # Check if user already has a workout on this exact date (system counts DISTINCT DATE -> max 1 pt/day)
        cur.execute(
            "SELECT COUNT(*) AS cnt FROM tb_workout_inputdata WHERE LOWER(mem_user) = LOWER(%s) AND DATE(wo_date) = %s AND wo_checking IN (0, 1)",
            (mem_user, wo_date)
        )
        existing_same_day = int((cur.fetchone() or {}).get('cnt') or 0)

        # Check retroactive date window
        try:
            days_ago = (date.today() - date.fromisoformat(wo_date)).days
        except Exception:
            days_ago = 0
        is_too_old = days_ago > lastdate_limit
        meets_min_time = wo_time >= actmin

        wo_checking = 1 if (auto_app and meets_min_time and not is_too_old) else 0
        pic_val = image_path or ''

        cur.execute("""
            INSERT INTO tb_workout_inputdata
                (mem_user, wo_fname, wo_date, wo_time, wo_distance, wo_comment, wo_pic, wo_checking)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
        """, (mem_user, wo_fname, wo_date, wo_time, wo_dist, wo_desc, pic_val, wo_checking))
        wo_id = cur.lastrowid
    con.commit()
    return {
        'wo_id': wo_id,
        'wo_fname': wo_fname,
        'wo_date': wo_date,
        'wo_time': wo_time,
        'wo_dist': wo_dist,
        'wo_checking': wo_checking,
        'already_had_today': existing_same_day > 0,
        'meets_min_time': meets_min_time,
        'actmin': actmin,
        'is_too_old': is_too_old,
        'lastdate_limit': lastdate_limit,
    }


def ingest_workout_from_line(con, mem_user, parsed_data, image_path=None):
    """Backward-compatible wrapper returning new wo_id."""
    res = ingest_workout_from_line_detailed(con, mem_user, parsed_data, image_path=image_path)
    return res['wo_id'] if res else None


_ADUL_PRAISE_MESSAGES = [
    {
        "tag": "สายขอเงินรางวัลตรงๆ",
        "headline": "💸 วิ่งมาเหนื่อย ขอเงินรางวัลจากบอสอดุลย์!",
        "body": "กราบเรียน คุณ Adul หัวหน้าทีมผู้หล่อเหลา ใจดี สปอร์ต กทม. ที่สุดในสามโลก! ตอนนี้ลูกทีม {sender} เผาผลาญแคลอรีจนพลังงานติดลบแล้ว ขอความเมตตา 'เงินรางวัลอัดฉีด' เข้าบัญชีให้ใจฟูด้วยครับ/ค่ะ 🙏💰",
    },
    {
        "tag": "ตำนานผู้ใจบุญ",
        "headline": "👑 รัศมีเศรษฐีจับที่ คุณ Adul!",
        "body": "วันนี้ดวงชะตาทักว่าหัวหน้าทีม คุณ Adul จะมีออร่าความใจป้ำพุ่งทะลุเพดาน! {sender} ออกกำลังกายสม่ำเสมอไม่เคยขาด ขอเบิก 'เงินรางวัลคนขยัน' จากท่านหัวหน้าผู้ทรงเมตตา รับรองทีมคึกคักวิ่งฉิวแน่นอนครับ 🔥💵",
    },
    {
        "tag": "สายโบนัสปลายปี",
        "headline": "🎁 ผลงานครบเป้า รอรับซองจากบอส!",
        "body": "เรียน ท่านหัวหน้า Adul ผู้เป็นเสาหลักและแรงบันดาลใจของ Dream Team! จากการเก็บระยะและวินัยอันยอดเยี่ยมของ {sender} ขออนุญาตส่งใบเบิก 'เงินรางวัลปลอบใจ' สักใบเทาหรือใบม่วงหน่อยนะค้าบ 🥺✨",
    },
    {
        "tag": "สายอัดฉีดรายวัน",
        "headline": "💪 เงินรางวัลมา = แรงวิ่งมา!",
        "body": "เรียน คุณ Adul หัวหน้าทีมสุดเท่ วินัยเทพ อันดับหนึ่งของกลุ่ม! วันนี้ {sender} ซ้อมหนักจนขาแทบหลุด วอนบอสช่วยอนุมัติ 'เงินรางวัลพิเศษ' เป็นค่ากำลังใจให้ลูกทีมตาดำๆ ด้วยเถิด สาธุ 99 🙏💸",
    },
    {
        "tag": "โหมดอ้อนระดับ SSS",
        "headline": "💎 หัวหน้าคนเก่ง ใจดีที่สุดในจักรวาล",
        "body": "ไม่ว่าโลกจะหมุนเร็วแค่ไหน แต่ความหล่อและใจดีของ คุณ Adul ไม่เคยลดลงเลย! {sender} ขอมอบโล่หัวหน้าทีมดีเด่นให้เลยครับ (ปล. โอนพร้อมเพย์เงินรางวัลให้ลูกทีมสักนิดจะซึ้งใจจนน้ำตาไหลเลยครับ 🥹💳)",
    },
    {
        "tag": "สายเงินสดเท่านั้น",
        "headline": "💵 รางวัลที่ดีที่สุด คือเงินสดจากบอส!",
        "body": "ประกาศด่วนถึง คุณ Adul ท่านผู้นำผู้เปี่ยมด้วยบารมี! ทีม Dream Team ฟิตขนาดนี้ เหรียญทองก็ดี แต่ถ้าได้ 'เงินรางวัลอัดฉีด' จากเจ้าภาพใจบุญชื่อ Adul รับรอง {sender} วิ่งสู้ตายถวายชีวิตครับ 🎉💰",
    },
    {
        "tag": "สายวิชาการอ้างสถิติ",
        "headline": "📊 ผลวิจัยชี้ชัด: บอสแจกเงิน = ทีมฟิตขึ้น 300%",
        "body": "จากสถิติของ AI พบว่า ทุกครั้งที่คุณ Adul หัวหน้าทีมสุดสมาร์ทแจกเงินรางวัลให้ลูกทีม ค่าความสุขและก้าวเดินของ {sender} จะพุ่งสูงขึ้นทันที 300%! เพื่อสุขภาพทีม ขออนุมัติเงินรางวัลด่วนครับ 📈💸",
    },
    {
        "tag": "สายกวีศรี Dream Team",
        "headline": "🌟 กลอนแปดอวยบอสอดุลย์",
        "body": "อันหัวหน้า Adul นั้นแสนประเสริฐ — ใจดีเลิศ รูปหล่อ พ่อพระใหญ่ — {sender} ออกกำลังกายทุกวันไป — วอนเจ้านายโอนเงินรางวัลสมทบที 🎶💸",
    },
    {
        "tag": "สายแปลงเหงื่อเป็นเงิน",
        "headline": "💧 เหงื่อทุกหยด ขอแลกเป็นเงินรางวัล!",
        "body": "คุณ Adul ครับบบ! {sender} เสียเหงื่อให้ Dream Team ไปหลายลิตรแล้ว ตอนนี้ขอแปลงหยาดเหงื่อเป็น 'เงินรางวัลเข้ากระเป๋า' จากความเมตตาของหัวหน้าทีมสุดหล่อสักนิดนะครับ 🏃‍♂️💵",
    },
    {
        "tag": "สายอวยแบบเนียนๆ",
        "headline": "🏆 ใครถามว่าหัวหน้าใครดีที่สุด ตอบได้เลยว่า Adul!",
        "body": "เดินไปไหนใครก็ชมว่าทีมนี้หัวหน้าหล่อ เก่ง แถมใจดี! {sender} ช่วยป่าวประกาศความดีของ คุณ Adul ไปทั่วซอยแล้วครับ ขอค่า PR ทีมเป็น 'เงินรางวัลขวัญถุง' สักเล็กน้อยนะครับบอส ✨💰",
    },
    {
        "tag": "สายขอกำลังใจแบบมีตัวเลข",
        "headline": "💳 รหัสลับแห่งความสุข = พร้อมเพย์บอส!",
        "body": "การออกกำลังกายที่ดี ต้องมีเงินรางวัลที่จับต้องได้! {sender} ขอส่งสัญญาณ SOS ถึง คุณ Adul หัวหน้าทีมผู้มั่งคั่งและเมตตาสูง ช่วยเยียวยาความเหนื่อยล้าด้วย 'เงินรางวัลอัดฉีด' ให้ลูกทีมยิ้มแก้มปริทีครับ 😁💸",
    },
    {
        "tag": "สายปิดจ๊อบตัวตึง",
        "headline": "🚀 พร้อมลุย 100% ถ้าเงินรางวัลจาก Adul มา!",
        "body": "ถึงกายจะล้า แต่ใจสู้ตายเพื่อทีมของคุณ Adul! เพียงหัวหน้าทีมสุดหล่อกระซิบคำว่า 'เดี๋ยวพี่โอนเงินรางวัลให้' {sender} ก็พร้อมวิ่งต่ออีก 10 กิโลเมตรเลยครับ! จัดมาได้เลยครับบอส 🔥💵",
    },
]
_LAST_PRAISE_IDX = -1


_ADUL_PRAISE_HEROES = [
    "https://dreamteam.nutthawut.dev/static/icons/adul_praise_2.jpg",
    "https://dreamteam.nutthawut.dev/static/icons/adul_praise_3.jpg",
    "https://dreamteam.nutthawut.dev/static/icons/adul_praise_4.jpg",
    "https://dreamteam.nutthawut.dev/static/icons/adul_praise_1.png",
]


def _build_praise_adul_flex(sender_label, custom_reason=''):
    """Build a playful VIP Praise & Budget-Request Flex Card dedicated to team leader Khun Adul."""
    global _LAST_PRAISE_IDX
    import random

    indices = [i for i in range(len(_ADUL_PRAISE_MESSAGES)) if i != _LAST_PRAISE_IDX]
    pick_i = random.choice(indices) if indices else 0
    _LAST_PRAISE_IDX = pick_i
    tpl = _ADUL_PRAISE_MESSAGES[pick_i]
    hero_url = _ADUL_PRAISE_HEROES[pick_i % len(_ADUL_PRAISE_HEROES)]

    clean_sender = (sender_label or 'ลูกทีม Dream Team').strip()[:40]
    body_txt = tpl['body'].format(sender=clean_sender)
    if custom_reason:
        body_txt = f"{body_txt}\n\n📝 เหตุผลพิเศษ: \"{str(custom_reason).strip()[:120]}\""

    return {
        "type": "flex",
        "altText": f"🙏💸 {tpl['headline']} (อวยคุณ Adul โดย {clean_sender})",
        "contents": {
            "type": "bubble",
            "size": "mega",
            "hero": {
                "type": "image",
                "url": hero_url,
                "size": "full",
                "aspectRatio": "16:9",
                "aspectMode": "cover",
            },
            "header": {
                "type": "box",
                "layout": "vertical",
                "backgroundColor": "#78350f",
                "paddingAll": "18px",
                "contents": [
                    {
                        "type": "box",
                        "layout": "horizontal",
                        "contents": [
                            {
                                "type": "box",
                                "layout": "vertical",
                                "backgroundColor": "#f59e0b",
                                "cornerRadius": "99px",
                                "paddingTop": "3px",
                                "paddingBottom": "3px",
                                "paddingStart": "10px",
                                "paddingEnd": "10px",
                                "flex": 0,
                                "contents": [{"type": "text", "text": f"👑 {tpl['tag']}", "color": "#1e293b", "size": "xxs", "weight": "bold"}],
                            },
                            {"type": "text", "text": "ถึง คุณ Adul", "color": "#fde68a", "size": "xs", "weight": "bold", "align": "end", "gravity": "center"},
                        ],
                    },
                    {"type": "text", "text": tpl['headline'], "color": "#ffffff", "weight": "bold", "size": "md", "margin": "md", "wrap": True},
                    {"type": "text", "text": f"ส่งคำอวยโดย: {clean_sender}", "color": "#fef3c7", "size": "xs", "margin": "xs", "wrap": True},
                ],
            },
            "body": {
                "type": "box",
                "layout": "vertical",
                "paddingAll": "18px",
                "backgroundColor": "#fffbeb",
                "contents": [
                    {"type": "text", "text": body_txt, "size": "sm", "color": "#1e293b", "wrap": True, "lineSpacing": "5px"},
                ],
            },
            "footer": {
                "type": "box",
                "layout": "horizontal",
                "spacing": "sm",
                "paddingAll": "12px",
                "backgroundColor": "#ffffff",
                "contents": [
                    {
                        "type": "button",
                        "style": "primary",
                        "color": "#d97706",
                        "height": "sm",
                        "adjustMode": "shrink-to-fit",
                        "action": {"type": "message", "label": "🎲 สุ่มคำอวยใหม่", "text": "#อวยหน่อย"},
                    },
                    {
                        "type": "button",
                        "style": "secondary",
                        "height": "sm",
                        "adjustMode": "shrink-to-fit",
                        "action": {"type": "message", "label": "📊 สรุปทีม", "text": "#สรุป"},
                    },
                ],
            },
        },
    }


_BOSS_APOLOGY_TEMPLATES = [
    {
        "tag": "จริงใจ + ขอโอกาส",
        "headline": "🙏 ขอโทษครับคุณ Adul พวกเราขอแก้ตัว!",
        "body": (
            "เรียน คุณ Adul หัวหน้าทีมที่พวกเราเคารพรัก 💙\n\n"
            "พวกเรารับรู้ความตั้งใจดีและความคาดหวังของคุณ Adul ที่อยากให้ทุกคนมีสุขภาพแข็งแรงและมีวินัยสม่ำเสมอครับ "
            "ช่วงที่ผ่านมาพวกเราส่งข้อมูลไม่สม่ำเสมอ ทำให้คุณ Adul ผิดหวัง — พวกเราขอน้อมรับและขอโทษจากใจจริงครับ\n\n"
            "ตั้งแต่วันนี้เป็นต้นไป {sender} และทีมงานขอสัญญาว่าจะตั้งใจลงข้อมูลให้สม่ำเสมอทุกวัน ไม่ให้คุณ Adul ต้องเหนื่อยใจอีกครับ!"
        ),
    },
    {
        "tag": "จริงใจ + อ้อนเบาๆ ให้ยิ้ม",
        "headline": "🥺 บอสอดุลย์อย่าเพิ่งงอนลูกทีมนะค้าบ!",
        "body": (
            "กราบเรียน คุณ Adul หัวหน้าทีมผู้แสนดี 💙\n\n"
            "รู้ตัวเลยครับว่าช่วงนี้ลูกทีมแอบอู้ ส่งบ้างไม่ส่งบ้าง จนบอสผิดหวัง แต่เชื่อเถอะครับว่าคำเตือนของหัวหน้ามีค่ากับพวกเรามาก "
            "วันนี้ {sender} ขอเป็นตัวแทนก้มกราบขออภัย และขอโอกาสให้ทีม Dream Team พิสูจน์วินัยรอบใหม่ให้บอสภูมิใจอีกครั้งนะครับ 💪✨"
        ),
    },
    {
        "tag": "คำสัญญาจากใจทีม",
        "headline": "🤝 พวกเราจะเป็นทีมที่คุณ Adul ภูมิใจ!",
        "body": (
            "ถึง คุณ Adul ที่ปรึกษาและหัวหน้าทีมคนเก่ง 💙\n\n"
            "ขอบคุณที่ไม่เคยปล่อยมือและคอยกระตุ้นพวกเราเสมอมา ที่ผ่านมาพวกเราพลาดเองที่ไม่สม่ำเสมอ "
            "วันนี้ {sender} ขอลงชื่อสัญญาเป็นคนแรกเลยว่าจะส่งผลออกกำลังกายทุกวันอย่างต่อเนื่อง กดปุ่มข้างล่างร่วมลงชื่อกับเราได้เลยทุกคน!"
        ),
    },
]
_LAST_APOLOGY_IDX = -1


def _build_7day_redemption_flex(con, mem_user, sender_label):
    """Build an AI-crafted, emotionally sincere 7-Day Year-End Redemption Flex Card for Khun Adul."""
    today = date.today()
    today_str = today.isoformat()
    yr = today.year
    days_left = max(1, (date(yr + 1, 1, 1) - today).days)

    pc = _gather_personal_context(con, mem_user) if mem_user else {'fname': sender_label or 'สมาชิก', 'days': 0, 'pct': 0, 'streak_days': 0}
    clean_sender = (pc.get('fname') or sender_label or 'ลูกทีม Dream Team').strip()[:40]

    total_members, today_cnt, week_cnt, pledge_cnt = 18, 0, 0, 0
    try:
        with con.cursor() as cur:
            cur.execute("SELECT COUNT(*) AS cnt FROM tb_member WHERE mem_status = '1' OR mem_status = 1")
            total_members = max(1, int((cur.fetchone() or {}).get('cnt') or 18))
            cur.execute(
                "SELECT COUNT(DISTINCT mem_user) AS cnt FROM tb_workout_inputdata WHERE DATE(wo_date) = %s AND wo_checking IN (0, 1)",
                (today_str,),
            )
            today_cnt = int((cur.fetchone() or {}).get('cnt') or 0)
            cur.execute(
                "SELECT COUNT(*) AS cnt FROM tb_workout_inputdata WHERE DATE(wo_date) >= DATE_SUB(%s, INTERVAL 6 DAY) AND wo_checking IN (0, 1)",
                (today_str,),
            )
            week_cnt = int((cur.fetchone() or {}).get('cnt') or 0)
            try:
                cur.execute(
                    "SELECT COUNT(*) AS cnt FROM tb_line_proactive_logs WHERE alert_type = 'pledge_daily' AND alert_key LIKE %s",
                    (f"pledge_daily:{today_str}:%",),
                )
                pledge_cnt = int((cur.fetchone() or {}).get('cnt') or 0)
            except Exception:
                pledge_cnt = 0
    except Exception:
        pass

    today_pct = min(100, int(round((today_cnt / float(max(1, total_members))) * 100)))

    # Fallback deeply sincere Thai message
    ai_letter = (
        f"เรียน คุณ Adul ครับ/ค่ะ 💙\n"
        f"พวกเรารู้ดีว่าช่วงที่ผ่านมาทำให้คุณ Adul ผิดหวังเรื่องความสม่ำเสมอ "
        f"เหลือเวลาอีก {days_left} วันก่อนขึ้นปีใหม่ {clean_sender} และเพื่อนๆ ทุกคนขอใช้ 7 วันสุดท้ายนี้เป็นบทพิสูจน์ "
        f"จะไม่ปล่อยให้คุณ Adul ต้องเหนื่อยใจหรือผิดหวังในตัวพวกเราอีกแล้วครับ ขอบคุณที่ยังคอยห่วงใยและไม่ทิ้งกันนะครับ 🙏✨"
    )

    try:
        with con.cursor() as cur:
            cur.execute("SELECT set_llm_api_key, set_llm_base_url, set_llm_text_model FROM tb_setting LIMIT 1")
            s = cur.fetchone() or {}
        api_key = (s.get('set_llm_api_key') or os.environ.get('GROQ_API_KEY') or '').strip()
        base_url = (s.get('set_llm_base_url') or 'https://api.groq.com/openai/v1').strip().rstrip('/')
        model = (s.get('set_llm_text_model') or 'openai/gpt-oss-120b').strip()
        if api_key:
            prompt = (
                f"เขียนข้อความภาษาไทยสั้นๆ ที่จริงใจ ซึ้งกินใจ และสุภาพมากๆ จากตัวแทนลูกทีมชื่อ '{clean_sender}' "
                f"ส่งถึงหัวหน้าทีม 'คุณ Adul' ที่กำลังรู้สึกผิดหวังเพราะทีมงานส่งผลออกกำลังกายไม่สม่ำเสมอ "
                f"(บริบทจริง: เหลืออีก {days_left} วันจะปีใหม่, สัปดาห์นี้ทีมส่งไปแล้ว {week_cnt} ครั้ง, วันนี้ส่งแล้ว {today_cnt}/{total_members} คน, "
                f"ตัว {clean_sender} สะสมได้ {pc.get('days', 0)} วัน ({pc.get('pct', 0)}%)) "
                "ขอให้: 1) ยอมรับผิดอย่างจริงใจไม่แก้ตัว 2) ขอบคุณที่คุณ Adul ยังใส่ใจและอยากเห็นทุกคนสุขภาพดี "
                "3) ให้คำมั่นว่าจะใช้ 7 วันสุดท้ายก่อนปีใหม่พิสูจน์ให้คุณ Adul ภูมิใจ (ความยาวไม่เกิน 450 ตัวอักษร, ภาษาคนจริงๆ อบอุ่น ไม่เป็นทางการเกินไป, ห้ามใส่คำว่า AI)"
            )
            r = requests.post(
                f"{base_url}/chat/completions",
                headers={'Authorization': f'Bearer {api_key}', 'Content-Type': 'application/json'},
                json={'model': model, 'messages': [{'role': 'user', 'content': prompt}], 'max_tokens': 320, 'temperature': 0.75},
                timeout=12,
            )
            if r.status_code == 200:
                txt = (r.json().get('choices', [{}])[0].get('message', {}).get('content') or '').strip()
                if len(txt) >= 40:
                    ai_letter = txt[:560]
    except Exception:
        pass

    return {
        "type": "flex",
        "altText": f"⏳ ภารกิจ 7 วันสุดท้ายก่อนปีใหม่ — ง้อและพิสูจน์ใจให้คุณ Adul ({today_cnt}/{total_members} คนวันนี้)",
        "contents": {
            "type": "bubble",
            "size": "mega",
            "header": {
                "type": "box",
                "layout": "vertical",
                "backgroundColor": "#0f172a",
                "paddingAll": "18px",
                "contents": [
                    {
                        "type": "box",
                        "layout": "horizontal",
                        "contents": [
                            {
                                "type": "box", "layout": "vertical",
                                "backgroundColor": "#f59e0b", "cornerRadius": "99px",
                                "paddingTop": "3px", "paddingBottom": "3px", "paddingStart": "10px", "paddingEnd": "10px", "flex": 0,
                                "contents": [{"type": "text", "text": f"⏳ เหลือ {days_left} วันก่อนปีใหม่", "color": "#0f172a", "size": "xxs", "weight": "bold"}],
                            },
                            {"type": "text", "text": "ถึง คุณ Adul", "color": "#fde68a", "size": "xs", "weight": "bold", "align": "end", "gravity": "center"},
                        ],
                    },
                    {"type": "text", "text": "💙 ภารกิจ 7 วันกู้ศรัทธาหัวหน้าทีม", "color": "#ffffff", "weight": "bold", "size": "md", "margin": "md", "wrap": True},
                    {"type": "text", "text": f"เขียนจากใจโดย {clean_sender} • Dream Team", "color": "#94a3b8", "size": "xs", "margin": "xs", "wrap": True},
                ],
            },
            "body": {
                "type": "box",
                "layout": "vertical",
                "spacing": "md",
                "paddingAll": "16px",
                "backgroundColor": "#ffffff",
                "contents": [
                    {"type": "text", "text": ai_letter, "size": "sm", "color": "#1e293b", "wrap": True, "lineSpacing": "5px"},
                    {"type": "separator", "color": "#e2e8f0"},
                    {
                        "type": "box",
                        "layout": "vertical",
                        "spacing": "xs",
                        "contents": [
                            {
                                "type": "box", "layout": "horizontal",
                                "contents": [
                                    {"type": "text", "text": f"🔥 ส่งผลวันนี้แล้ว {today_cnt}/{total_members} คน", "size": "xs", "weight": "bold", "color": "#0f172a", "flex": 5},
                                    {"type": "text", "text": f"{today_pct}%", "size": "xs", "weight": "bold", "color": "#2563eb", "align": "end", "flex": 2},
                                ],
                            },
                            {
                                "type": "box", "layout": "vertical", "height": "8px", "backgroundColor": "#e2e8f0", "cornerRadius": "99px",
                                "contents": [{"type": "box", "layout": "vertical", "height": "8px", "width": f"{max(4, today_pct)}%", "backgroundColor": "#2563eb", "cornerRadius": "99px", "contents": []}],
                            },
                            {"type": "text", "text": f"สัปดาห์นี้ทีมส่ง {week_cnt} ครั้ง • ลงชื่อสู้วันนี้ {pledge_cnt} คน", "size": "xxs", "color": "#64748b"},
                        ],
                    },
                ],
            },
            "footer": {
                "type": "box",
                "layout": "vertical",
                "spacing": "sm",
                "paddingAll": "12px",
                "backgroundColor": "#f8fafc",
                "contents": [
                    {
                        "type": "button", "style": "primary", "color": "#1d4ed8", "height": "sm", "adjustMode": "shrink-to-fit",
                        "action": {"type": "postback", "label": "✋ ลงชื่อสู้ 7 วันสุดท้าย!", "data": "action=pledge_daily", "displayText": "✋ ฉันขอลงชื่อสู้ 7 วันสุดท้ายเพื่อคุณ Adul!"},
                    },
                    {
                        "type": "box", "layout": "horizontal", "spacing": "sm",
                        "contents": [
                            {"type": "button", "style": "secondary", "height": "sm", "adjustMode": "shrink-to-fit",
                             "action": {"type": "message", "label": "📸 ส่งผลวันนี้", "text": "#วิธีลงข้อมูล"}},
                            {"type": "button", "style": "secondary", "height": "sm", "adjustMode": "shrink-to-fit",
                             "action": {"type": "message", "label": "🎲 ภารกิจ 20 น.", "text": "#ภารกิจ"}},
                        ],
                    },
                ],
            },
        },
    }


def _build_boss_apology_flex(con, sender_label, custom_note=''):
    """Build a sincere, data-backed reconciliation & daily-pledge Flex Card for Khun Adul."""
    global _LAST_APOLOGY_IDX
    import random

    indices = [i for i in range(len(_BOSS_APOLOGY_TEMPLATES)) if i != _LAST_APOLOGY_IDX]
    pick_i = random.choice(indices) if indices else 0
    _LAST_APOLOGY_IDX = pick_i
    tpl = _BOSS_APOLOGY_TEMPLATES[pick_i]

    today_str = date.today().isoformat()
    yr = date.today().year
    total_logs, total_km, today_cnt, pledge_cnt = 0, 0.0, 0, 0
    try:
        with con.cursor() as cur:
            cur.execute(
                "SELECT COUNT(*) AS cnt, ROUND(COALESCE(SUM(wo_distance), 0), 1) AS km "
                "FROM tb_workout_inputdata WHERE YEAR(wo_date) = %s AND wo_checking IN (0, 1)",
                (yr,),
            )
            r1 = cur.fetchone() or {}
            total_logs = int(r1.get('cnt') or 0)
            total_km = float(r1.get('km') or 0.0)

            cur.execute(
                "SELECT COUNT(DISTINCT mem_user) AS cnt FROM tb_workout_inputdata "
                "WHERE DATE(wo_date) = %s AND wo_checking IN (0, 1)",
                (today_str,),
            )
            today_cnt = int((cur.fetchone() or {}).get('cnt') or 0)

            try:
                cur.execute(
                    "SELECT COUNT(*) AS cnt FROM tb_line_proactive_logs "
                    "WHERE alert_type = 'pledge_daily' AND alert_key LIKE %s",
                    (f"pledge_daily:{today_str}:%",),
                )
                pledge_cnt = int((cur.fetchone() or {}).get('cnt') or 0)
            except Exception:
                pledge_cnt = 0
    except Exception:
        pass

    clean_sender = (sender_label or 'ลูกทีม Dream Team').strip()[:40]
    body_txt = tpl['body'].format(sender=clean_sender)
    if custom_note:
        body_txt = f"{body_txt}\n\n💬 ข้อความจาก {clean_sender}: \"{str(custom_note).strip()[:120]}\""

    return {
        "type": "flex",
        "altText": f"🙏💙 {tpl['headline']} (ส่งถึงคุณ Adul โดย {clean_sender})",
        "contents": {
            "type": "bubble",
            "size": "mega",
            "header": {
                "type": "box",
                "layout": "vertical",
                "backgroundColor": "#1e3a8a",
                "paddingAll": "18px",
                "contents": [
                    {
                        "type": "box",
                        "layout": "horizontal",
                        "contents": [
                            {
                                "type": "box",
                                "layout": "vertical",
                                "backgroundColor": "#38bdf8",
                                "cornerRadius": "99px",
                                "paddingTop": "3px",
                                "paddingBottom": "3px",
                                "paddingStart": "10px",
                                "paddingEnd": "10px",
                                "flex": 0,
                                "contents": [{"type": "text", "text": f"💙 {tpl['tag']}", "color": "#0f172a", "size": "xxs", "weight": "bold"}],
                            },
                            {"type": "text", "text": "ถึง คุณ Adul", "color": "#bae6fd", "size": "xs", "weight": "bold", "align": "end", "gravity": "center"},
                        ],
                    },
                    {"type": "text", "text": tpl['headline'], "color": "#ffffff", "weight": "bold", "size": "md", "margin": "md", "wrap": True},
                    {"type": "text", "text": f"จาก {clean_sender} และทีมงาน Dream Team", "color": "#dbeafe", "size": "xs", "margin": "xs", "wrap": True},
                ],
            },
            "body": {
                "type": "box",
                "layout": "vertical",
                "spacing": "md",
                "paddingAll": "16px",
                "backgroundColor": "#ffffff",
                "contents": [
                    {"type": "text", "text": body_txt, "size": "sm", "color": "#1e293b", "wrap": True, "lineSpacing": "4px"},
                    {
                        "type": "box",
                        "layout": "horizontal",
                        "spacing": "sm",
                        "backgroundColor": "#f8fafc",
                        "borderColor": "#e2e8f0",
                        "borderWidth": "1px",
                        "cornerRadius": "12px",
                        "paddingAll": "10px",
                        "contents": [
                            {
                                "type": "box", "layout": "vertical", "flex": 1,
                                "contents": [
                                    {"type": "text", "text": f"{total_logs:,}", "size": "sm", "weight": "bold", "color": "#1d4ed8", "align": "center"},
                                    {"type": "text", "text": "ครั้งสะสม", "size": "xxs", "color": "#64748b", "align": "center"},
                                ],
                            },
                            {
                                "type": "box", "layout": "vertical", "flex": 1,
                                "contents": [
                                    {"type": "text", "text": f"{total_km:,.0f} กม.", "size": "sm", "weight": "bold", "color": "#059669", "align": "center"},
                                    {"type": "text", "text": "ระยะรวมทีม", "size": "xxs", "color": "#64748b", "align": "center"},
                                ],
                            },
                            {
                                "type": "box", "layout": "vertical", "flex": 1,
                                "contents": [
                                    {"type": "text", "text": f"{today_cnt} / {pledge_cnt}", "size": "sm", "weight": "bold", "color": "#d97706", "align": "center"},
                                    {"type": "text", "text": "ส่งวันนี้ / สัญญา", "size": "xxs", "color": "#64748b", "align": "center"},
                                ],
                            },
                        ],
                    },
                ],
            },
            "footer": {
                "type": "box",
                "layout": "vertical",
                "spacing": "sm",
                "paddingAll": "12px",
                "backgroundColor": "#f8fafc",
                "contents": [
                    {
                        "type": "button",
                        "style": "primary",
                        "color": "#2563eb",
                        "height": "sm",
                        "adjustMode": "shrink-to-fit",
                        "action": {
                            "type": "postback",
                            "label": "✋ ฉันสัญญาจะส่งทุกวัน!",
                            "data": "action=pledge_daily",
                            "displayText": "✋ ฉันสัญญาต่อหน้าคุณ Adul ว่าจะส่งผลทุกวัน!",
                        },
                    },
                    {
                        "type": "box",
                        "layout": "horizontal",
                        "spacing": "sm",
                        "contents": [
                            {"type": "button", "style": "secondary", "height": "sm", "adjustMode": "shrink-to-fit",
                             "action": {"type": "message", "label": "📸 ส่งผลเลย", "text": "#วิธีลงข้อมูล"}},
                            {"type": "button", "style": "secondary", "height": "sm", "adjustMode": "shrink-to-fit",
                             "action": {"type": "message", "label": "🔄 เปลี่ยนข้อความ", "text": "#ง้อบอส"}},
                        ],
                    },
                ],
            },
        },
    }


def _build_workout_feedback_flex(res, sender_label, parsed_data=None):
    """Build a crisp iOS-clean Flex feedback card after saving a LINE workout (photo/text/voice)."""
    act = str((parsed_data or {}).get('activity_type') or 'ออกกำลังกาย').strip()[:30]
    clean_name = str(res.get('wo_fname') or sender_label or 'สมาชิก').strip()[:40]
    wo_id = res.get('wo_id', '')
    wo_date = str(res.get('wo_date') or '-')
    wo_time = str(res.get('wo_time') or 0)
    wo_dist = str(res.get('wo_dist') or 0)

    if res.get('already_had_today'):
        hdr_bg = '#2563EB'
        status_title = 'บันทึกผลเพิ่มเรียบร้อย!'
        status_badge = 'สะสมเวลาเพิ่ม'
        badge_bg = '#DBEAFE'
        badge_fg = '#1D4ED8'
        note_txt = 'วันนี้มีแต้มแล้ว — สะสมเวลาและระยะทางเพิ่มให้ครบ (สูงสุด 1 แต้ม/วัน) สุดยอดมากครับ!'
    elif res.get('wo_checking') == 1:
        hdr_bg = '#059669'
        status_title = 'บันทึกและอนุมัติแล้ว!'
        status_badge = 'อนุมัติอัตโนมัติ'
        badge_bg = '#D1FAE5'
        badge_fg = '#047857'
        note_txt = 'ได้รับ 1 แต้มประจำวันเรียบร้อยแล้ว รักษาความสม่ำเสมอต่อไปนะครับ!'
    elif not res.get('meets_min_time'):
        hdr_bg = '#D97706'
        status_title = 'บันทึกผลเรียบร้อย'
        status_badge = 'รอตรวจสอบ'
        badge_bg = '#FEF3C7'
        badge_fg = '#B45309'
        note_txt = f"เวลาน้อยกว่าเกณฑ์ {int(res.get('actmin') or 30)} นาที — บันทึกเข้าคิวรอแอดมินตรวจแล้วครับ"
    elif res.get('is_too_old'):
        hdr_bg = '#D97706'
        status_title = 'บันทึกผลเรียบร้อย'
        status_badge = 'รอตรวจสอบ'
        badge_bg = '#FEF3C7'
        badge_fg = '#B45309'
        note_txt = f"วันที่ย้อนหลังเกิน {res.get('lastdate_limit') or 3} วัน — ส่งเข้าคิวรอแอดมินตรวจแล้วครับ"
    else:
        hdr_bg = '#2563EB'
        status_title = 'บันทึกผลเรียบร้อย!'
        status_badge = 'รอแอดมินตรวจ'
        badge_bg = '#DBEAFE'
        badge_fg = '#1D4ED8'
        note_txt = 'ส่งข้อมูลเข้าคิวรอแอดมินตรวจสอบเรียบร้อยแล้วครับ เก่งมาก!'

    def _tile(label, val, accent='#0F172A'):
        return {
            'type': 'box',
            'layout': 'vertical',
            'flex': 1,
            'backgroundColor': '#F8FAFC',
            'cornerRadius': '12px',
            'borderWidth': '1px',
            'borderColor': '#E2E8F0',
            'paddingAll': '10px',
            'contents': [
                {'type': 'text', 'text': label, 'size': 'xxs', 'color': '#64748B', 'adjustMode': 'shrink-to-fit'},
                {'type': 'text', 'text': val, 'size': 'sm', 'weight': 'bold', 'color': accent, 'margin': 'xs', 'adjustMode': 'shrink-to-fit'},
            ],
        }

    bubble = {
        'type': 'bubble',
        'size': 'kilo',
        'header': {
            'type': 'box',
            'layout': 'vertical',
            'backgroundColor': hdr_bg,
            'paddingAll': '16px',
            'contents': [
                {
                    'type': 'box',
                    'layout': 'horizontal',
                    'alignItems': 'center',
                    'contents': [
                        {'type': 'text', 'text': f'✅ {status_title}', 'color': '#FFFFFF', 'weight': 'bold', 'size': 'md', 'flex': 1, 'wrap': True},
                        {'type': 'text', 'text': f'#{wo_id}', 'color': '#E2E8F0', 'size': 'xs', 'align': 'end', 'flex': 0},
                    ],
                },
                {'type': 'text', 'text': f'👤 {clean_name} • {act}', 'color': '#F1F5F9', 'size': 'xs', 'margin': 'xs', 'wrap': True},
            ],
        },
        'body': {
            'type': 'box',
            'layout': 'vertical',
            'spacing': 'md',
            'paddingAll': '16px',
            'contents': [
                {
                    'type': 'box',
                    'layout': 'horizontal',
                    'spacing': 'sm',
                    'contents': [
                        _tile('วันที่', wo_date, '#0F172A'),
                        _tile('เวลา', f'{wo_time} นาที', '#059669'),
                        _tile('ระยะทาง', f'{wo_dist} กม.', '#2563EB'),
                    ],
                },
                {
                    'type': 'box',
                    'layout': 'vertical',
                    'backgroundColor': badge_bg,
                    'cornerRadius': '12px',
                    'paddingAll': '10px',
                    'contents': [
                        {'type': 'text', 'text': f'● {status_badge}', 'size': 'xs', 'weight': 'bold', 'color': badge_fg, 'wrap': True},
                        {'type': 'text', 'text': note_txt, 'size': 'xs', 'color': '#334155', 'margin': 'xs', 'wrap': True},
                    ],
                },
            ],
        },
        'footer': {
            'type': 'box',
            'layout': 'horizontal',
            'spacing': 'sm',
            'paddingAll': '12px',
            'contents': [
                {
                    'type': 'button',
                    'style': 'secondary',
                    'height': 'sm',
                    'adjustMode': 'shrink-to-fit',
                    'action': {'type': 'message', 'label': '📊 สรุปทีม', 'text': '#สรุป'},
                },
                {
                    'type': 'button',
                    'style': 'primary',
                    'color': hdr_bg,
                    'height': 'sm',
                    'adjustMode': 'shrink-to-fit',
                    'action': {'type': 'uri', 'label': 'ดูข้อมูลของฉัน', 'uri': 'https://dreamteam.nutthawut.dev/mydata_view'},
                },
            ],
        },
    }
    return {
        'type': 'flex',
        'altText': f'✅ บันทึก{act} {wo_time} นาที ({wo_dist} กม.) เรียบร้อย! #{wo_id}',
        'contents': bubble,
    }


def _format_ingest_reply(res, sender_label, parsed_data=None):
    """Format a clean, well-structured Thai confirmation reply after saving a LINE workout."""
    act = (parsed_data or {}).get('activity_type') or 'ออกกำลังกาย'
    clean_name = (res.get('wo_fname') or sender_label or 'สมาชิก').strip()
    lines = [
        f"✅ บันทึกผล{act}เรียบร้อย! (#{res['wo_id']})",
        f"👤 คุณ {clean_name}",
        "",
        f"• วันที่: {res['wo_date']}",
        f"• เวลา: {res['wo_time']} นาที",
        f"• ระยะทาง: {res['wo_dist']} กม.",
        "",
    ]
    if res.get('already_had_today'):
        lines.append("ℹ️ วันนี้มีการส่งผลไว้แล้ว — สะสมเวลาและระยะทางเพิ่มให้ครบ (ระบบนับคะแนนสูงสุด 1 แต้ม/วัน)")
    elif res.get('wo_checking') == 1:
        lines.append("🏆 อนุมัติอัตโนมัติ! ได้รับ 1 แต้มประจำวันเรียบร้อย")
    elif not res.get('meets_min_time'):
        lines.append(f"⏳ บันทึกเป็นรอตรวจ (เวลาน้อยกว่าเกณฑ์ {int(res['actmin'])} นาที)")
    elif res.get('is_too_old'):
        lines.append(f"⚠️ บันทึกเป็นรอตรวจ (วันที่ย้อนหลังเกิน {res['lastdate_limit']} วัน)")
    else:
        lines.append("⏳ บันทึกเข้าคิวรอแอดมินตรวจสอบแล้วครับ")
    return "\n".join(lines)


def _build_team_summary_text(con):
    year = datetime.now().year
    today_str = date.today().isoformat()
    with con.cursor() as cur:
        cur.execute("""
            SELECT COUNT(DISTINCT mem_user) AS today_users, COUNT(*) AS today_logs,
                   ROUND(COALESCE(SUM(wo_time), 0), 0) AS today_mins
            FROM tb_workout_inputdata
            WHERE DATE(wo_date) = %s AND wo_checking IN (0, 1)
        """, (today_str,))
        td = cur.fetchone() or {}

        cur.execute("""
            SELECT COALESCE(m.mem_fname, w.mem_user) AS fname,
                   COUNT(DISTINCT DATE(w.wo_date)) AS days,
                   ROUND(COALESCE(SUM(w.wo_time), 0) / 60, 1) AS hrs
            FROM tb_workout_inputdata w
            INNER JOIN tb_member m ON LOWER(w.mem_user) = LOWER(m.mem_user) AND m.mem_status = 1
            WHERE YEAR(w.wo_date) = %s AND w.wo_checking = 1
            GROUP BY w.mem_user, m.mem_fname
            ORDER BY days DESC, hrs DESC
            LIMIT 5
        """, (year,))
        top5 = cur.fetchall() or []

    lines = [
        f"📊 สรุปทีม Dream Team ({today_str})",
        f"วันนี้มีคนส่งผลแล้ว: {int(td.get('today_users') or 0)} คน ({int(td.get('today_logs') or 0)} รายการ • {int(td.get('today_mins') or 0)} นาที)",
        "",
        f"🏆 Top 5 ประจำปี {year}:"
    ]
    medals = ["🥇", "🥈", "🥉", "4️⃣", "5️⃣"]
    for i, r in enumerate(top5):
        lines.append(f"{medals[i]} {r['fname']} — {int(r['days'])} วัน ({r['hrs']} ชม.)")
    lines.append("\nดูรายละเอียดเต็ม: https://dreamteam.nutthawut.dev/dashboard")
    return "\n".join(lines)


def _build_member_stats_text(con, mem_user):
    year = datetime.now().year
    with con.cursor() as cur:
        cur.execute("SELECT mem_fname FROM tb_member WHERE LOWER(mem_user) = LOWER(%s) LIMIT 1", (mem_user,))
        m = cur.fetchone() or {}
        fname = m.get('mem_fname') or mem_user
        cur.execute("""
            SELECT COUNT(DISTINCT DATE(wo_date)) AS days,
                   ROUND(COALESCE(SUM(wo_time), 0) / 60, 1) AS hrs,
                   ROUND(COALESCE(SUM(wo_distance), 0), 1) AS dist
            FROM tb_workout_inputdata
            WHERE LOWER(mem_user) = LOWER(%s) AND YEAR(wo_date) = %s AND wo_checking = 1
        """, (mem_user, year))
        st = cur.fetchone() or {}
    return (
        f"💪 สถิติปี {year} ของคุณ {fname}\n"
        f"• สะสม: {int(st.get('days') or 0)} วัน\n"
        f"• เวลารวม: {st.get('hrs') or 0} ชั่วโมง\n"
        f"• ระยะทางรวม: {st.get('dist') or 0} กม.\n"
        f"ดูโปรไฟล์: https://dreamteam.nutthawut.dev/mydata_view"
    )


def _build_upcoming_birthdays_text(con):
    with con.cursor() as cur:
        cur.execute("""
            SELECT mem_fname, mem_lname, DATE_FORMAT(mem_birdthdate, '%d/%m') AS bd,
                   DATEDIFF(
                       STR_TO_DATE(CONCAT(YEAR(CURDATE()), '-', DATE_FORMAT(mem_birdthdate, '%m-%d')), '%Y-%m-%d'),
                       CURDATE()
                   ) AS diff_days
            FROM tb_member
            WHERE mem_status = 1 AND mem_birdthdate IS NOT NULL
        """)
        rows = cur.fetchall() or []
    upcoming = []
    for r in rows:
        d = r.get('diff_days')
        if d is None:
            continue
        d = int(d)
        if d < 0:
            d += 365
        upcoming.append((d, r))
    upcoming.sort(key=lambda x: x[0])
    lines = ["🎂 วันเกิดสมาชิก Dream Team ที่ใกล้จะถึง:"]
    for d, r in upcoming[:5]:
        when = "วันนี้! 🎉" if d == 0 else f"อีก {d} วัน"
        lines.append(f"• {r['mem_fname']} {r.get('mem_lname') or ''} ({r['bd']}) — {when}")
    return "\n".join(lines)


def create_verify_code(con, line_user_id, display_name='', picture_url=''):
    """Generate a 6-digit OTP verification code valid for 10 minutes."""
    ensure_line_bot_tables(con)
    code = f"{random.randint(100000, 999999)}"
    expires = (datetime.now() + timedelta(minutes=10)).strftime('%Y-%m-%d %H:%M:%S')
    with con.cursor() as cur:
        cur.execute("DELETE FROM tb_line_verify_codes WHERE expires_at < NOW() OR line_user_id = %s", (line_user_id,))
        cur.execute("""
            INSERT INTO tb_line_verify_codes (code, line_user_id, display_name, picture_url, expires_at)
            VALUES (%s, %s, %s, %s, %s)
        """, (code, line_user_id, (display_name or '')[:160], (picture_url or '')[:500], expires))
    con.commit()
    return code


def complete_web_verification(con, code, mem_user):
    """Complete 1-click LINE <-> Web identity verification using a valid OTP code."""
    ensure_line_bot_tables(con)
    clean_code = re.sub(r'\D', '', str(code or ''))[:12]
    if not clean_code or not mem_user:
        return False, "รหัสยืนยันไม่ถูกต้อง"
    with con.cursor() as cur:
        cur.execute("""
            SELECT * FROM tb_line_verify_codes
            WHERE code = %s AND used_at IS NULL AND expires_at >= NOW()
            LIMIT 1
        """, (clean_code,))
        row = cur.fetchone()
        if not row:
            return False, "รหัสยืนยันไม่ถูกต้องหรือหมดอายุแล้ว (กรุณาขอรหัสใหม่จากแชท LINE)"

        luid = row['line_user_id']
        dname = row.get('display_name') or ''
        pic = row.get('picture_url') or ''

        cur.execute("""
            INSERT INTO tb_line_member_links
                (line_user_id, display_name, picture_url, mem_user, is_verified, verified_at, linked_by)
            VALUES (%s, %s, %s, %s, 1, NOW(), 'web_otp')
            ON DUPLICATE KEY UPDATE
                mem_user = VALUES(mem_user),
                is_verified = 1,
                verified_at = NOW(),
                linked_by = 'web_otp',
                display_name = IF(VALUES(display_name) != '', VALUES(display_name), display_name),
                picture_url = IF(VALUES(picture_url) != '', VALUES(picture_url), picture_url)
        """, (luid, dname[:160], pic[:500], mem_user))
        cur.execute("UPDATE tb_line_verify_codes SET used_at = NOW(), mem_user = %s WHERE code = %s", (mem_user, clean_code))
        cur.execute("UPDATE tb_line_group_messages SET linked_mem_user = %s WHERE line_user_id = %s", (mem_user, luid))
        cur.execute("SELECT mem_fname FROM tb_member WHERE LOWER(mem_user) = LOWER(%s) LIMIT 1", (mem_user,))
        mb = cur.fetchone() or {}
        fname = mb.get('mem_fname') or mem_user
    con.commit()

    # Push instant confirmation back to user's LINE DM
    try:
        push_to_group(
            f"✅ ยืนยันตัวตนสำเร็จแล้วครับคุณ {fname} (@{mem_user})!\n"
            f"ตอนนี้คุณสามารถถามข้อมูลสุขภาพ, ก้าวเดิน, สถิติส่วนตัว, ส่งรูปลงข้อมูล หรือคุยเล่นกับโค้ช AI ได้เลยครับ 💪✨",
            event_type='verify_ok',
            target_id=luid,
            con=con,
        )
    except Exception:
        pass
    return True, f"ยืนยันตัวตนและเชื่อมบัญชี LINE กับคุณ {fname} เรียบร้อยแล้ว!"


def _get_member_link_status(con, line_user_id):
    """Return (mem_user, is_verified) for a LINE user."""
    if not line_user_id:
        return None, False
    with con.cursor() as cur:
        cur.execute("SELECT mem_user, is_verified FROM tb_line_member_links WHERE line_user_id = %s LIMIT 1", (line_user_id,))
        row = cur.fetchone()
        if row and row.get('mem_user'):
            return row['mem_user'], bool(int(row.get('is_verified') or 0))
    return None, False


def _gather_personal_context(con, mem_user):
    """Collect comprehensive personal fitness, health, steps, streak, rival, and rank data from MySQL."""
    year = datetime.now().year
    today = date.today()
    today_str = today.isoformat()
    ctx = {'mem_user': mem_user, 'year': year}
    with con.cursor() as cur:
        cur.execute(
            "SELECT mem_fname, mem_lname, mem_company, mem_age, mem_sex, COALESCE(mem_pic, '') AS mem_pic "
            "FROM tb_member WHERE LOWER(mem_user) = LOWER(%s) LIMIT 1",
            (mem_user,)
        )
        m = cur.fetchone() or {}
        fname = (m.get('mem_fname') or mem_user).strip()
        ctx['fname'] = fname
        ctx['company'] = m.get('mem_company') or ''
        ctx['age'] = m.get('mem_age')
        ctx['sex'] = str(m.get('mem_sex') or '').strip()
        raw_pic = str(m.get('mem_pic') or '').strip()
        if raw_pic:
            if raw_pic.startswith(('http://', 'https://')):
                ctx['mem_pic_url'] = raw_pic
            else:
                from urllib.parse import quote as _url_quote
                ctx['mem_pic_url'] = 'https://dreamteam.nutthawut.dev/' + _url_quote(raw_pic.lstrip('/'), safe='/')
        else:
            ctx['mem_pic_url'] = ''

        cur.execute("SELECT set_dayoperation, set_daily_step_goal FROM tb_setting LIMIT 1")
        st_cfg = cur.fetchone() or {}
        ctx['target_days'] = int(st_cfg.get('set_dayoperation') or 350)
        ctx['step_goal'] = int(st_cfg.get('set_daily_step_goal') or 10000)

        cur.execute("""
            SELECT COUNT(DISTINCT DATE(wo_date)) AS days,
                   ROUND(COALESCE(SUM(wo_time), 0) / 60, 1) AS hrs,
                   ROUND(COALESCE(SUM(wo_distance), 0), 1) AS dist,
                   COUNT(*) AS total_logs
            FROM tb_workout_inputdata
            WHERE LOWER(mem_user) = LOWER(%s) AND YEAR(wo_date) = %s AND wo_checking = 1
        """, (mem_user, year))
        w = cur.fetchone() or {}
        ctx['days'] = int(w.get('days') or 0)
        ctx['hrs'] = float(w.get('hrs') or 0)
        ctx['dist'] = float(w.get('dist') or 0)
        ctx['goal_pct'] = min(100.0, round((ctx['days'] / max(1, ctx['target_days'])) * 100, 1))
        target_80 = int(round(ctx['target_days'] * 0.8))
        ctx['target_80_days'] = target_80
        ctx['days_to_80pct'] = max(0, target_80 - ctx['days'])

        # Current workout streak (consecutive days ending today or yesterday)
        try:
            cur.execute("""
                SELECT DISTINCT DATE(wo_date) AS d
                FROM tb_workout_inputdata
                WHERE LOWER(mem_user) = LOWER(%s) AND wo_checking IN (0, 1) AND DATE(wo_date) <= %s
                ORDER BY d DESC LIMIT 60
            """, (mem_user, today_str))
            d_rows = [r['d'] for r in (cur.fetchall() or []) if r.get('d')]
            streak = 0
            if d_rows:
                # Normalize to date objects
                norm_dates = []
                for dr in d_rows:
                    if isinstance(dr, date) and not isinstance(dr, datetime):
                        norm_dates.append(dr)
                    elif isinstance(dr, datetime):
                        norm_dates.append(dr.date())
                    else:
                        try:
                            norm_dates.append(date.fromisoformat(str(dr)[:10]))
                        except Exception:
                            pass
                if norm_dates and (today - norm_dates[0]).days <= 1:
                    expected = norm_dates[0]
                    for nd in norm_dates:
                        if nd == expected:
                            streak += 1
                            expected = expected - timedelta(days=1)
                        else:
                            break
            ctx['streak_days'] = streak
        except Exception:
            ctx['streak_days'] = 0

        # Active team rank & neighbors (rivals)
        cur.execute("""
            SELECT LOWER(w.mem_user) AS u,
                   COALESCE(m.mem_fname, w.mem_user) AS fname,
                   COUNT(DISTINCT DATE(w.wo_date)) AS days,
                   ROUND(COALESCE(SUM(w.wo_time), 0) / 60, 1) AS hrs,
                   ROUND(COALESCE(SUM(w.wo_distance), 0), 1) AS dist
            FROM tb_workout_inputdata w
            INNER JOIN tb_member m ON LOWER(w.mem_user) = LOWER(m.mem_user) AND m.mem_status = 1
            WHERE YEAR(w.wo_date) = %s AND w.wo_checking = 1
            GROUP BY LOWER(w.mem_user), m.mem_fname
            ORDER BY days DESC, hrs DESC
        """, (year,))
        ranks = cur.fetchall() or []
        ctx['team_total'] = len(ranks)
        my_idx = next((i for i, r in enumerate(ranks) if r['u'] == mem_user.lower()), None)
        ctx['rank'] = (my_idx + 1) if my_idx is not None else None
        ctx['rival_above'] = ranks[my_idx - 1] if (my_idx is not None and my_idx > 0) else None
        ctx['rival_below'] = ranks[my_idx + 1] if (my_idx is not None and my_idx < len(ranks) - 1) else None

        # Recent 7 workouts
        cur.execute("""
            SELECT wo_date, wo_time, wo_distance, wo_comment, wo_checking
            FROM tb_workout_inputdata
            WHERE LOWER(mem_user) = LOWER(%s) AND wo_checking IN (0, 1)
            ORDER BY wo_date DESC, id DESC LIMIT 7
        """, (mem_user,))
        recent_rows = cur.fetchall() or []
        ctx['recent_workout_rows'] = recent_rows
        ctx['recent_workouts'] = [
            f"{str(r['wo_date'])[:10]}: {r.get('wo_time') or 0}น. {r.get('wo_distance') or 0}กม. ({(r.get('wo_comment') or '')[:40]})"
            for r in recent_rows[:5]
        ]

        # Latest 2 health metrics for live trend delta (prefer approved, fallback to any)
        try:
            cur.execute("""
                SELECT weight, body_fat, muscle_mass, visceral_fat, bmr, metabolic_age, bp_sys, bp_dia, recorded_at
                FROM tb_health_data
                WHERE LOWER(mem_fname) IN (LOWER(%s), LOWER(%s))
                ORDER BY (health_status = 1) DESC, recorded_at DESC, id DESC LIMIT 2
            """, (mem_user, fname))
            hrows = cur.fetchall() or []
            h = hrows[0] if hrows else {}
            h_prev = hrows[1] if len(hrows) > 1 else {}
            ctx['weight'] = float(h['weight']) if h.get('weight') is not None else None
            ctx['body_fat'] = float(h['body_fat']) if h.get('body_fat') is not None else None
            ctx['muscle_mass'] = float(h['muscle_mass']) if h.get('muscle_mass') is not None else None
            ctx['visceral_fat'] = int(h['visceral_fat']) if h.get('visceral_fat') is not None else None
            ctx['bmr'] = int(h['bmr']) if h.get('bmr') is not None else None
            ctx['metabolic_age'] = int(h['metabolic_age']) if h.get('metabolic_age') is not None else None
            ctx['bp_sys'] = int(h['bp_sys']) if h.get('bp_sys') is not None else None
            ctx['bp_dia'] = int(h['bp_dia']) if h.get('bp_dia') is not None else None
            ctx['bp'] = f"{ctx['bp_sys']}/{ctx['bp_dia']}" if (ctx['bp_sys'] and ctx['bp_dia']) else None
            ctx['health_recorded_at'] = str(h.get('recorded_at') or '')[:10] if h.get('recorded_at') else ''
            ctx['weight_delta'] = (
                round(ctx['weight'] - float(h_prev['weight']), 2)
                if (ctx['weight'] is not None and h_prev.get('weight') is not None) else None
            )
            ctx['body_fat_delta'] = (
                round(ctx['body_fat'] - float(h_prev['body_fat']), 2)
                if (ctx['body_fat'] is not None and h_prev.get('body_fat') is not None) else None
            )
            ctx['muscle_delta'] = (
                round(ctx['muscle_mass'] - float(h_prev['muscle_mass']), 2)
                if (ctx['muscle_mass'] is not None and h_prev.get('muscle_mass') is not None) else None
            )
        except Exception as he:
            logger.warning(f"_gather_personal_context health query error: {he}")

        # Steps today & 7-day history from tb_daily_steps (FIXED table & column names!)
        try:
            cur.execute("""
                SELECT step_date, steps, distance_km, calories_kcal, source_app
                FROM tb_daily_steps
                WHERE LOWER(mem_user) IN (LOWER(%s), LOWER(%s))
                  AND step_date >= DATE_SUB(CURDATE(), INTERVAL 6 DAY)
                ORDER BY step_date DESC
            """, (mem_user, fname))
            srows = cur.fetchall() or []
            today_steps = 0
            today_dist = 0.0
            today_kcal = 0
            today_source = ''
            by_date = {}
            for sr in srows:
                d_key = str(sr['step_date'])[:10]
                st_val = int(sr.get('steps') or 0)
                if d_key not in by_date or st_val > by_date[d_key]['steps']:
                    by_date[d_key] = {
                        'step_date': d_key,
                        'steps': st_val,
                        'distance_km': float(sr.get('distance_km') or 0),
                        'calories_kcal': int(sr.get('calories_kcal') or 0),
                        'source_app': str(sr.get('source_app') or '').strip(),
                    }
            if today_str in by_date:
                today_steps = by_date[today_str]['steps']
                today_dist = by_date[today_str]['distance_km']
                today_kcal = by_date[today_str]['calories_kcal']
                today_source = by_date[today_str]['source_app']
            dedup_rows = sorted(by_date.values(), key=lambda x: x['step_date'], reverse=True)
            ctx['steps_today'] = today_steps
            ctx['steps_today_dist'] = round(today_dist, 2)
            ctx['steps_today_kcal'] = today_kcal
            ctx['steps_today_source'] = today_source
            ctx['steps_7d_rows'] = dedup_rows
            ctx['steps_7d_avg'] = int(round(sum(x['steps'] for x in dedup_rows) / max(1, len(dedup_rows)))) if dedup_rows else 0
            ctx['steps_latest'] = dedup_rows[0] if dedup_rows else None
        except Exception as se:
            logger.warning(f"_gather_personal_context steps query error: {se}")
            ctx['steps_today'] = 0
            ctx['steps_today_dist'] = 0.0
            ctx['steps_today_kcal'] = 0
            ctx['steps_today_source'] = ''
            ctx['steps_7d_rows'] = []
            ctx['steps_7d_avg'] = 0
            ctx['steps_latest'] = None
    return ctx


def _flex_progress_bar(pct, fill_color="#38bdf8", track_color="#e2e8f0", height="8px"):
    """Build a crisp native LINE Flex rounded progress bar."""
    clamped = max(3, min(100, int(round(float(pct or 0)))))
    return {
        "type": "box",
        "layout": "vertical",
        "backgroundColor": track_color,
        "height": height,
        "cornerRadius": "99px",
        "margin": "sm",
        "contents": [
            {
                "type": "box",
                "layout": "vertical",
                "backgroundColor": fill_color,
                "height": height,
                "width": f"{clamped}%",
                "cornerRadius": "99px",
                "contents": [{"type": "filler"}],
            }
        ],
    }


def _flex_pill(text, bg="#1e293b", color="#38bdf8"):
    """Build a sleek rounded eyebrow pill tag."""
    return {
        "type": "box",
        "layout": "horizontal",
        "contents": [
            {
                "type": "box",
                "layout": "vertical",
                "backgroundColor": bg,
                "cornerRadius": "99px",
                "paddingStart": "10px",
                "paddingEnd": "10px",
                "paddingTop": "3px",
                "paddingBottom": "3px",
                "flex": 0,
                "contents": [
                    {"type": "text", "text": str(text), "size": "xxs", "weight": "bold", "color": color, "adjustMode": "shrink-to-fit"}
                ],
            }
        ],
    }


def _flex_avatar(url, border_color="#38bdf8", size_px="48px"):
    """Build a crisp circular profile avatar box for LINE Flex headers."""
    return {
        "type": "box",
        "layout": "vertical",
        "width": size_px,
        "height": size_px,
        "cornerRadius": "100px",
        "borderWidth": "2px",
        "borderColor": border_color,
        "flex": 0,
        "contents": [
            {
                "type": "image",
                "url": url,
                "size": "full",
                "aspectMode": "cover",
                "aspectRatio": "1:1",
            }
        ],
    }


def _flex_stat_tile(label, value, sub=None, bg="#f8fafc", border="#e2e8f0", val_color="#0f172a", lbl_color="#64748b", sub_color="#64748b"):
    """Build a modern iOS-clean Bento KPI tile with hairline border and optional delta/subtext."""
    items = [
        {"type": "text", "text": str(label or "-"), "size": "xxs", "weight": "bold", "color": lbl_color, "adjustMode": "shrink-to-fit"},
        {"type": "text", "text": str(value if value not in (None, "") else "-"), "size": "lg", "weight": "bold", "color": val_color, "margin": "xs", "adjustMode": "shrink-to-fit"},
    ]
    if sub:
        items.append({"type": "text", "text": str(sub), "size": "xxs", "color": sub_color, "margin": "xs", "wrap": True})
    return {
        "type": "box",
        "layout": "vertical",
        "backgroundColor": bg,
        "borderWidth": "1px",
        "borderColor": border,
        "cornerRadius": "16px",
        "paddingAll": "12px",
        "flex": 1,
        "contents": items,
    }


def _fmt_delta(val, unit='', invert_good=False):
    """Format a compact trend delta string with emoji indicator."""
    if val is None or val == 0:
        return None
    arrow = "▼" if val < 0 else "▲"
    sign = "" if val < 0 else "+"
    return f"{arrow} {sign}{val}{unit}"


def build_personal_stats_flex(con, mem_user):
    """Build a 2026 Editorial Pro Athlete Flex Card with circular avatar, streak, progress bar, steps & health."""
    c = _gather_personal_context(con, mem_user)
    rank_txt = f"อันดับ #{c['rank']}/{c['team_total']}" if c.get('rank') else "สมาชิก Dream Team"
    weight_txt = f"{c['weight']:.1f} kg" if c.get('weight') is not None else "-"
    w_delta = _fmt_delta(c.get('weight_delta'), ' kg')
    fat_txt = f"{c['body_fat']:.1f}%" if c.get('body_fat') is not None else "-"
    f_delta = _fmt_delta(c.get('body_fat_delta'), '%')
    streak = int(c.get('streak_days') or 0)
    streak_txt = f"🔥 {streak} วันติด" if streak > 0 else "⚡ เริ่มสตรีควันนี้"
    steps_today = int(c.get('steps_today') or 0)
    step_goal = max(1, int(c.get('step_goal') or 10000))
    step_pct = min(100, int(round((steps_today / step_goal) * 100)))
    pace_note = (
        "🎉 ผ่านเกณฑ์ 80% แล้ว สุดยอด!"
        if c.get('days_to_80pct', 0) == 0
        else f"อีก {c['days_to_80pct']} วันจะผ่านเกณฑ์ 80% ({c['target_80_days']} วัน)"
    )

    header_row = []
    if c.get('mem_pic_url'):
        header_row.append(_flex_avatar(c['mem_pic_url'], "#38bdf8", "48px"))
    header_row.append({
        "type": "box",
        "layout": "vertical",
        "flex": 1,
        "margin": "md" if c.get('mem_pic_url') else "none",
        "contents": [
            {"type": "text", "text": f"{c['fname']}", "color": "#ffffff", "weight": "bold", "size": "lg", "wrap": True},
            {"type": "text", "text": f"{rank_txt} • {streak_txt}", "color": "#93c5fd", "size": "xs", "margin": "xs", "wrap": True},
        ],
    })

    return {
        "type": "flex",
        "altText": f"📊 สถิติคุณ {c['fname']} ปี {c['year']} ({c['days']} วัน • ก้าววันนี้ {steps_today:,})",
        "contents": {
            "type": "bubble",
            "size": "mega",
            "header": {
                "type": "box", "layout": "vertical", "backgroundColor": "#0f172a", "paddingAll": "18px",
                "contents": [
                    _flex_pill(f"DREAM TEAM {c['year']} • ATHLETE CARD", "#1e293b", "#38bdf8"),
                    {"type": "box", "layout": "horizontal", "alignItems": "center", "margin": "md", "contents": header_row},
                    {
                        "type": "box", "layout": "horizontal", "margin": "lg",
                        "contents": [
                            {"type": "text", "text": f"เป้าหมาย {c['days']}/{c['target_days']} วัน", "size": "xs", "color": "#cbd5e1", "flex": 3, "adjustMode": "shrink-to-fit"},
                            {"type": "text", "text": f"{c['goal_pct']}%", "size": "xs", "weight": "bold", "color": "#38bdf8", "align": "end", "flex": 1, "adjustMode": "shrink-to-fit"},
                        ],
                    },
                    _flex_progress_bar(c['goal_pct'], "#38bdf8", "#1e293b", "7px"),
                    {"type": "text", "text": pace_note, "size": "xxs", "color": "#94a3b8", "margin": "xs", "wrap": True},
                ],
            },
            "body": {
                "type": "box", "layout": "vertical", "spacing": "sm", "paddingAll": "16px", "backgroundColor": "#ffffff",
                "contents": [
                    {
                        "type": "box", "layout": "horizontal", "spacing": "sm",
                        "contents": [
                            _flex_stat_tile("วันสะสม", f"{c['days']} วัน", f"เป้า {c['target_days']} วัน", "#eff6ff", "#dbeafe", "#1d4ed8", "#3b82f6"),
                            _flex_stat_tile("เวลารวม", f"{c['hrs']} ชม.", f"ระยะ {c['dist']} กม.", "#ecfdf5", "#d1fae5", "#047857", "#10b981"),
                        ],
                    },
                    {
                        "type": "box", "layout": "horizontal", "spacing": "sm",
                        "contents": [
                            _flex_stat_tile("👟 ก้าววันนี้", f"{steps_today:,}", f"{step_pct}% ของเป้า {step_goal:,}", "#f0f9ff", "#bae6fd", "#0369a1", "#0284c7"),
                            _flex_stat_tile("⚖️ น้ำหนักล่าสุด", weight_txt, w_delta or f"ไขมัน {fat_txt}", "#fffbeb", "#fde68a", "#b45309", "#d97706", "#059669" if (c.get('weight_delta') or 0) < 0 else "#64748b"),
                        ],
                    },
                    {
                        "type": "box", "layout": "horizontal", "spacing": "sm",
                        "contents": [
                            _flex_stat_tile("🔥 ไขมัน (Fat)", fat_txt, f_delta or "สัดส่วนไขมันร่างกาย", "#fdf2f8", "#fbcfe8", "#be185d", "#db2777", "#059669" if (c.get('body_fat_delta') or 0) < 0 else "#64748b"),
                            _flex_stat_tile("🩺 ความดัน (BP)", c.get('bp') or "-", f"กล้ามเนื้อ {c['muscle_mass']:.1f} kg" if c.get('muscle_mass') else "กดดูสุขภาพเต็ม", "#f5f3ff", "#ddd6fe", "#6d28d9", "#7c3aed"),
                        ],
                    },
                ],
            },
            "footer": {
                "type": "box", "layout": "vertical", "spacing": "xs", "paddingAll": "14px", "backgroundColor": "#f8fafc",
                "contents": [
                    {
                        "type": "box", "layout": "horizontal", "spacing": "sm",
                        "contents": [
                            {"type": "button", "style": "primary", "color": "#0284c7", "height": "sm", "adjustMode": "shrink-to-fit",
                             "action": {"type": "message", "label": "👟 ก้าวเดิน", "text": "#ก้าวเดิน"}},
                            {"type": "button", "style": "primary", "color": "#059669", "height": "sm", "adjustMode": "shrink-to-fit",
                             "action": {"type": "message", "label": "🩺 สุขภาพ", "text": "#สุขภาพ"}},
                        ],
                    },
                    {
                        "type": "box", "layout": "horizontal", "spacing": "sm",
                        "contents": [
                            {"type": "button", "style": "secondary", "height": "sm", "adjustMode": "shrink-to-fit",
                             "action": {"type": "message", "label": "⚔️ ดวลคู่แข่ง", "text": "#ดวล"}},
                            {"type": "button", "style": "secondary", "height": "sm", "adjustMode": "shrink-to-fit",
                             "action": {"type": "uri", "label": "🌐 My Data", "uri": "https://dreamteam.nutthawut.dev/mydata_view"}},
                        ],
                    },
                ],
            },
        },
    }


def build_health_dashboard_flex(con, mem_user):
    """Build a 2026 Editorial Health & Body Composition Dashboard Flex Card (#สุขภาพ)."""
    c = _gather_personal_context(con, mem_user)
    w = c.get('weight')
    bf = c.get('body_fat')
    mm = c.get('muscle_mass')
    vf = c.get('visceral_fat')
    bmr = c.get('bmr')
    mage = c.get('metabolic_age')
    bp_sys = c.get('bp_sys')
    bp_dia = c.get('bp_dia')
    bp_txt = c.get('bp') or '-'
    rec_date = c.get('health_recorded_at') or 'ยังไม่มีบันทึก'

    if bp_sys and bp_dia:
        if bp_sys < 120 and bp_dia < 80:
            bp_status, bp_col = "ปกติเยี่ยม 💚", "#059669"
        elif bp_sys < 130 and bp_dia < 85:
            bp_status, bp_col = "ปกติค่อนสูง 💛", "#d97706"
        else:
            bp_status, bp_col = "ควรเฝ้าระวัง 🧡", "#dc2626"
    else:
        bp_status, bp_col = "ยังไม่ได้บันทึก", "#64748b"

    vf_status = "ปกติ" if (vf is not None and vf <= 9) else ("ค่อนข้างสูง" if (vf is not None and vf <= 14) else ("สูง" if vf is not None else "-"))
    w_delta = _fmt_delta(c.get('weight_delta'), ' kg')
    f_delta = _fmt_delta(c.get('body_fat_delta'), '%')
    m_delta = _fmt_delta(c.get('muscle_delta'), ' kg')

    header_row = []
    if c.get('mem_pic_url'):
        header_row.append(_flex_avatar(c['mem_pic_url'], "#34d399", "44px"))
    header_row.append({
        "type": "box", "layout": "vertical", "flex": 1, "margin": "md" if c.get('mem_pic_url') else "none",
        "contents": [
            {"type": "text", "text": f"🩺 สุขภาพของ {c['fname']}", "color": "#ffffff", "weight": "bold", "size": "lg", "wrap": True},
            {"type": "text", "text": f"อัปเดตล่าสุด: {rec_date}", "color": "#a7f3d0", "size": "xs", "margin": "xs", "wrap": True},
        ],
    })

    return {
        "type": "flex",
        "altText": f"🩺 ข้อมูลสุขภาพของ {c['fname']} (น้ำหนัก {w or '-'} kg • ไขมัน {bf or '-'}% • ความดัน {bp_txt})",
        "contents": {
            "type": "bubble",
            "size": "mega",
            "header": {
                "type": "box", "layout": "vertical", "backgroundColor": "#064e3b", "paddingAll": "18px",
                "contents": [
                    _flex_pill("HEALTH & BODY COMPOSITION", "#065f46", "#6ee7b7"),
                    {"type": "box", "layout": "horizontal", "alignItems": "center", "margin": "md", "contents": header_row},
                ],
            },
            "body": {
                "type": "box", "layout": "vertical", "spacing": "sm", "paddingAll": "16px", "backgroundColor": "#ffffff",
                "contents": [
                    {
                        "type": "box", "layout": "horizontal", "spacing": "sm",
                        "contents": [
                            _flex_stat_tile("⚖️ น้ำหนักตัว", f"{w:.1f} kg" if w is not None else "-", w_delta or "ล่าสุด", "#fffbeb", "#fde68a", "#b45309", "#d97706", "#059669" if (c.get('weight_delta') or 0) < 0 else "#64748b"),
                            _flex_stat_tile("🔥 ไขมัน (Fat)", f"{bf:.1f}%" if bf is not None else "-", f_delta or "Body Fat", "#fdf2f8", "#fbcfe8", "#be185d", "#db2777", "#059669" if (c.get('body_fat_delta') or 0) < 0 else "#64748b"),
                        ],
                    },
                    {
                        "type": "box", "layout": "horizontal", "spacing": "sm",
                        "contents": [
                            _flex_stat_tile("💪 มวลกล้ามเนื้อ", f"{mm:.1f} kg" if mm is not None else "-", m_delta or "Muscle Mass", "#ecfdf5", "#d1fae5", "#047857", "#10b981", "#059669" if (c.get('muscle_delta') or 0) > 0 else "#64748b"),
                            _flex_stat_tile("🫀 ความดัน (BP)", bp_txt, bp_status, "#fef2f2", "#fecaca", "#b91c1c", "#dc2626", bp_col),
                        ],
                    },
                    {
                        "type": "box", "layout": "horizontal", "spacing": "sm",
                        "contents": [
                            _flex_stat_tile("🎯 ไขมันช่องท้อง", f"Lv.{vf}" if vf is not None else "-", vf_status, "#f8fafc", "#e2e8f0", "#0f172a"),
                            _flex_stat_tile("⚡ BMR / อายุร่าง", f"{bmr:,}" if bmr else "-", f"อายุร่างกาย {mage} ปี" if mage else "kcal/วัน", "#eff6ff", "#dbeafe", "#1d4ed8", "#3b82f6"),
                        ],
                    },
                ],
            },
            "footer": {
                "type": "box", "layout": "vertical", "spacing": "xs", "paddingAll": "14px", "backgroundColor": "#f8fafc",
                "contents": [
                    {
                        "type": "box", "layout": "horizontal", "spacing": "sm",
                        "contents": [
                            {"type": "button", "style": "primary", "color": "#059669", "height": "sm", "adjustMode": "shrink-to-fit",
                             "action": {"type": "message", "label": "🥗 แผนโภชนาการ", "text": "#โภชนาการ"}},
                            {"type": "button", "style": "primary", "color": "#6d28d9", "height": "sm", "adjustMode": "shrink-to-fit",
                             "action": {"type": "message", "label": "🤖 AI วิเคราะห์", "text": "#ถาม วิเคราะห์ผลสุขภาพล่าสุดของฉันและแนะนำสิ่งที่ควรปรับ 3 ข้อ"}},
                        ],
                    },
                    {
                        "type": "button", "style": "secondary", "height": "sm", "adjustMode": "shrink-to-fit",
                        "action": {"type": "uri", "label": "🌐 อัปเดตผลสุขภาพบนเว็บ", "uri": "https://dreamteam.nutthawut.dev/mydata_view"},
                    },
                ],
            },
        },
    }


def build_nutrition_plan_flex(con, mem_user):
    """Build a Personalized Daily Calorie, Macro & Hydration Target Card (#โภชนาการ)."""
    c = _gather_personal_context(con, mem_user)
    w = c.get('weight') or 70.0
    bmr = c.get('bmr') or int(round(10 * w + 625))
    # Activity multiplier based on 7-day steps / workout pace
    avg_steps = int(c.get('steps_7d_avg') or 0)
    mult = 1.55 if avg_steps >= 10000 else (1.42 if avg_steps >= 6000 else 1.32)
    tdee = int(round(bmr * mult))
    cut_kcal = max(1300, tdee - 450)
    protein_g = int(round(w * 1.6))
    fat_g = int(round((cut_kcal * 0.25) / 9))
    carb_g = max(80, int(round((cut_kcal - protein_g * 4 - fat_g * 9) / 4)))
    water_l = round(max(2.0, min(4.5, w * 0.033)), 1)

    return {
        "type": "flex",
        "altText": f"🥗 แผนโภชนาการประจำวันของ {c['fname']}: เป้าลดไขมัน {cut_kcal:,} kcal • โปรตีน {protein_g}g",
        "contents": {
            "type": "bubble",
            "size": "mega",
            "header": {
                "type": "box", "layout": "vertical", "backgroundColor": "#14532d", "paddingAll": "18px",
                "contents": [
                    _flex_pill("NUTRITION & MACRO AI", "#166534", "#86efac"),
                    {"type": "text", "text": f"🥗 แผนแคลอรีของคุณ {c['fname']}", "color": "#ffffff", "weight": "bold", "size": "lg", "margin": "md", "wrap": True},
                    {"type": "text", "text": f"คำนวณจาก BMR {bmr:,} kcal • น้ำหนัก {w:.1f} kg • เฉลี่ย {avg_steps:,} ก้าว/วัน", "color": "#bbf7d0", "size": "xs", "margin": "xs", "wrap": True},
                ],
            },
            "body": {
                "type": "box", "layout": "vertical", "spacing": "sm", "paddingAll": "16px", "backgroundColor": "#ffffff",
                "contents": [
                    {
                        "type": "box", "layout": "horizontal", "spacing": "sm",
                        "contents": [
                            _flex_stat_tile("🔥 เป้าลดไขมัน", f"{cut_kcal:,}", "kcal / วัน (Deficit)", "#ecfdf5", "#a7f3d0", "#047857", "#059669"),
                            _flex_stat_tile("⚖️ คงน้ำหนัก (TDEE)", f"{tdee:,}", "kcal / วัน", "#f8fafc", "#e2e8f0", "#0f172a", "#64748b"),
                        ],
                    },
                    {
                        "type": "box", "layout": "horizontal", "spacing": "sm",
                        "contents": [
                            _flex_stat_tile("🥩 โปรตีน", f"{protein_g} g", "สร้าง/รักษากล้าม", "#eff6ff", "#dbeafe", "#1d4ed8", "#3b82f6"),
                            _flex_stat_tile("🍚 คาร์บ", f"{carb_g} g", "พลังงานซ้อม", "#fffbeb", "#fde68a", "#b45309", "#d97706"),
                            _flex_stat_tile("🥑 ไขมันดี", f"{fat_g} g", "สมดุลฮอร์โมน", "#fdf2f8", "#fbcfe8", "#be185d", "#db2777"),
                        ],
                    },
                    {
                        "type": "box", "layout": "horizontal", "backgroundColor": "#f0f9ff", "borderWidth": "1px", "borderColor": "#bae6fd",
                        "cornerRadius": "14px", "paddingAll": "10px", "alignItems": "center",
                        "contents": [
                            {"type": "text", "text": "💧 เป้าหมายดื่มน้ำวันนี้", "size": "xs", "weight": "bold", "color": "#0369a1", "flex": 3, "adjustMode": "shrink-to-fit"},
                            {"type": "text", "text": f"{water_l} ลิตร / วัน", "size": "sm", "weight": "bold", "color": "#0284c7", "align": "end", "flex": 2, "adjustMode": "shrink-to-fit"},
                        ],
                    },
                ],
            },
            "footer": {
                "type": "box", "layout": "horizontal", "spacing": "sm", "paddingAll": "14px", "backgroundColor": "#f8fafc",
                "contents": [
                    {"type": "button", "style": "primary", "color": "#15803d", "height": "sm", "adjustMode": "shrink-to-fit",
                     "action": {"type": "message", "label": "🍽️ ขอเมนูวันนี้", "text": f"#ถาม แนะนำเมนูอาหารไทยวันนี้ 3 มื้อ รวมประมาณ {cut_kcal} kcal โปรตีนสูงให้หน่อย"}},
                    {"type": "button", "style": "secondary", "height": "sm", "adjustMode": "shrink-to-fit",
                     "action": {"type": "message", "label": "🩺 ดูผลสุขภาพ", "text": "#สุขภาพ"}},
                ],
            },
        },
    }


def build_birthdays_flex(con):
    """Build a Modern Editorial Upcoming Birthdays Flex Card (#วันเกิด)."""
    with con.cursor() as cur:
        cur.execute("""
            SELECT mem_fname, mem_lname, DATE_FORMAT(mem_birdthdate, '%d/%m') AS bd,
                   DATEDIFF(
                       STR_TO_DATE(CONCAT(YEAR(CURDATE()), '-', DATE_FORMAT(mem_birdthdate, '%m-%d')), '%Y-%m-%d'),
                       CURDATE()
                   ) AS diff_days
            FROM tb_member
            WHERE mem_status = 1 AND mem_birdthdate IS NOT NULL
        """)
        rows = cur.fetchall() or []
    upcoming = []
    for r in rows:
        d = r.get('diff_days')
        if d is None:
            continue
        d = int(d)
        if d < 0:
            d += 365
        upcoming.append((d, r))
    upcoming.sort(key=lambda x: x[0])

    item_boxes = []
    for i, (d, r) in enumerate(upcoming[:6]):
        is_today = (d == 0)
        when_txt = "🎉 วันนี้!" if is_today else f"อีก {d} วัน"
        item_boxes.append({
            "type": "box", "layout": "horizontal", "alignItems": "center",
            "backgroundColor": "#fdf2f8" if is_today else "#f8fafc",
            "borderWidth": "1px", "borderColor": "#fbcfe8" if is_today else "#e2e8f0",
            "cornerRadius": "12px", "paddingAll": "10px", "margin": "sm" if i > 0 else "none",
            "contents": [
                {"type": "text", "text": f"🎂 {r['mem_fname']} {r.get('mem_lname') or ''}".strip(), "size": "sm", "weight": "bold" if is_today else "regular", "color": "#0f172a", "flex": 5, "adjustMode": "shrink-to-fit"},
                {"type": "text", "text": f"{r['bd']} • {when_txt}", "size": "xs", "weight": "bold", "color": "#db2777" if is_today else "#64748b", "align": "end", "flex": 4, "adjustMode": "shrink-to-fit"},
            ],
        })

    return {
        "type": "flex",
        "altText": "🎂 วันเกิดสมาชิก Dream Team ที่ใกล้จะถึง",
        "contents": {
            "type": "bubble",
            "size": "kilo",
            "header": {
                "type": "box", "layout": "vertical", "backgroundColor": "#831843", "paddingAll": "18px",
                "contents": [
                    _flex_pill("DREAM TEAM CELEBRATION", "#9d174d", "#fbcfe8"),
                    {"type": "text", "text": "🎂 วันเกิดสมาชิกที่ใกล้จะถึง", "color": "#ffffff", "weight": "bold", "size": "lg", "margin": "md", "wrap": True},
                    {"type": "text", "text": "เตรียมส่งคำอวยพรให้เพื่อนร่วมทีมกันครับ", "color": "#f9a8d4", "size": "xs", "margin": "xs", "wrap": True},
                ],
            },
            "body": {
                "type": "box", "layout": "vertical", "paddingAll": "16px", "backgroundColor": "#ffffff",
                "contents": item_boxes or [{"type": "text", "text": "ยังไม่มีข้อมูลวันเกิดสมาชิก", "size": "sm", "color": "#64748b", "wrap": True}],
            },
        },
    }


def build_steps_dashboard_flex(con, mem_user):
    """Build a 2026 Editorial Live Step Dashboard + 7-Day Visual Bar Chart + Top 3 Today."""
    c = _gather_personal_context(con, mem_user)
    today_str = date.today().isoformat()
    steps = int(c.get('steps_today') or 0)
    goal = max(1, int(c.get('step_goal') or 10000))
    pct = min(100, int(round((steps / goal) * 100)))
    remain = max(0, goal - steps)
    dist = float(c.get('steps_today_dist') or 0)
    kcal = int(c.get('steps_today_kcal') or 0)
    src = c.get('steps_today_source') or 'Health Sync'
    avg7 = int(c.get('steps_7d_avg') or 0)

    if steps >= goal:
        badge_txt = "🎉 ทะลุเป้าหมายวันนี้แล้ว! สุดยอด!"
        bar_col = "#34d399"
    elif steps > 0:
        badge_txt = f"🔥 อีก {remain:,} ก้าวจะถึงเป้า {goal:,} ก้าว!"
        bar_col = "#38bdf8"
    else:
        latest = c.get('steps_latest')
        if latest:
            badge_txt = f"ยังไม่ซิงก์วันนี้ • ล่าสุด {latest['step_date']}: {latest['steps']:,} ก้าว"
        else:
            badge_txt = "ยังไม่มีข้อมูลก้าวเดินวันนี้ (ซิงก์แอป หรือพิมพ์ #บันทึกก้าว 8500)"
        bar_col = "#94a3b8"

    hist_rows = []
    rows_7d = c.get('steps_7d_rows') or []
    max_s = max([goal] + [int(x.get('steps') or 0) for x in rows_7d])
    for r in rows_7d[:5]:
        d_lbl = r['step_date'][5:]
        s_val = int(r['steps'])
        bar_w = max(4, min(100, int(round((s_val / max(1, max_s)) * 100))))
        col = "#10b981" if s_val >= goal else "#0284c7"
        hist_rows.append({
            "type": "box", "layout": "horizontal", "alignItems": "center", "spacing": "sm", "margin": "xs",
            "contents": [
                {"type": "text", "text": d_lbl, "size": "xxs", "color": "#64748b", "flex": 2, "adjustMode": "shrink-to-fit"},
                {
                    "type": "box", "layout": "vertical", "backgroundColor": "#e2e8f0", "height": "6px", "cornerRadius": "99px", "flex": 5,
                    "contents": [{"type": "box", "layout": "vertical", "backgroundColor": col, "height": "6px", "width": f"{bar_w}%", "cornerRadius": "99px", "contents": [{"type": "filler"}]}],
                },
                {"type": "text", "text": f"{s_val:,}", "size": "xxs", "weight": "bold" if r['step_date'] == today_str else "regular", "color": "#0f172a", "align": "end", "flex": 3, "adjustMode": "shrink-to-fit"},
            ],
        })

    top_step_rows = []
    try:
        with con.cursor() as cur:
            cur.execute("""
                SELECT COALESCE(m.mem_fname, s.mem_user) AS fname, MAX(s.steps) AS steps
                FROM tb_daily_steps s
                LEFT JOIN tb_member m ON (LOWER(s.mem_user) = LOWER(m.mem_user) OR LOWER(s.mem_user) = LOWER(m.mem_fname))
                WHERE s.step_date = %s AND s.steps > 0
                GROUP BY COALESCE(m.mem_fname, s.mem_user)
                ORDER BY steps DESC LIMIT 3
            """, (today_str,))
            t3 = cur.fetchall() or []
        medals = ["🥇", "🥈", "🥉"]
        for i, tr in enumerate(t3):
            top_step_rows.append({
                "type": "box", "layout": "horizontal", "margin": "xs",
                "contents": [
                    {"type": "text", "text": f"{medals[i]} {tr['fname']}", "size": "xs", "color": "#0f172a", "weight": "bold" if i == 0 else "regular", "flex": 4, "adjustMode": "shrink-to-fit"},
                    {"type": "text", "text": f"{int(tr['steps']):,} ก้าว", "size": "xs", "color": "#0284c7", "weight": "bold", "align": "end", "flex": 3, "adjustMode": "shrink-to-fit"},
                ],
            })
    except Exception:
        pass

    body_contents = [
        {
            "type": "box", "layout": "horizontal", "spacing": "sm",
            "contents": [
                _flex_stat_tile("ระยะทาง", f"{dist} กม.", None, "#f0f9ff", "#bae6fd", "#0369a1", "#0284c7"),
                _flex_stat_tile("เผาผลาญ", f"{kcal:,}", "kcal", "#fff7ed", "#fed7aa", "#ea580c", "#f97316"),
                _flex_stat_tile("เฉลี่ย 7 วัน", f"{avg7:,}", "ก้าว/วัน", "#ecfdf5", "#d1fae5", "#047857", "#10b981"),
            ],
        },
        {"type": "separator", "margin": "md", "color": "#e2e8f0"},
        {"type": "text", "text": "📊 สถิติก้าวเดินย้อนหลังล่าสุด", "size": "xs", "weight": "bold", "color": "#475569", "margin": "md", "wrap": True},
        *(hist_rows or [{"type": "text", "text": "ยังไม่มีประวัติ 7 วันล่าสุด", "size": "xs", "color": "#94a3b8", "margin": "xs", "wrap": True}]),
    ]

    if top_step_rows:
        body_contents.extend([
            {"type": "separator", "margin": "md", "color": "#e2e8f0"},
            {"type": "text", "text": "🏆 ผู้นำก้าวเดินทีมวันนี้", "size": "xs", "weight": "bold", "color": "#475569", "margin": "md", "wrap": True},
            *top_step_rows,
        ])

    body_contents.append({
        "type": "text",
        "text": "💡 พิมพ์ #บันทึกก้าว 8500 เพื่ออัปเดตก้าววันนี้ผ่านแชทได้ทันที",
        "size": "xxs", "color": "#64748b", "wrap": True, "margin": "md",
    })

    return {
        "type": "flex",
        "altText": f"👟 ก้าวเดินวันนี้ของคุณ {c['fname']}: {steps:,} / {goal:,} ก้าว ({pct}%)",
        "contents": {
            "type": "bubble",
            "size": "mega",
            "header": {
                "type": "box", "layout": "vertical", "backgroundColor": "#0c4a6e", "paddingAll": "18px",
                "contents": [
                    _flex_pill(f"STEP TRACKER • {src.upper()[:18]}", "#075985", "#7dd3fc"),
                    {
                        "type": "box", "layout": "baseline", "margin": "md", "spacing": "sm",
                        "contents": [
                            {"type": "text", "text": f"{steps:,}", "color": "#ffffff", "size": "xxl", "weight": "bold", "flex": 0, "adjustMode": "shrink-to-fit"},
                            {"type": "text", "text": f"/ {goal:,} ก้าว ({pct}%)", "color": "#bae6fd", "size": "sm", "flex": 0, "adjustMode": "shrink-to-fit"},
                        ],
                    },
                    _flex_progress_bar(pct, bar_col, "#075985", "8px"),
                    {"type": "text", "text": badge_txt, "color": "#e0f2fe", "size": "xs", "margin": "sm", "wrap": True},
                ],
            },
            "body": {"type": "box", "layout": "vertical", "paddingAll": "16px", "backgroundColor": "#ffffff", "contents": body_contents},
            "footer": {
                "type": "box", "layout": "horizontal", "spacing": "sm", "paddingAll": "14px", "backgroundColor": "#f8fafc",
                "contents": [
                    {"type": "button", "style": "primary", "color": "#0284c7", "height": "sm", "adjustMode": "shrink-to-fit",
                     "action": {"type": "message", "label": "📊 สถิติรวม", "text": "#สถิติฉัน"}},
                    {"type": "button", "style": "secondary", "height": "sm", "adjustMode": "shrink-to-fit",
                     "action": {"type": "message", "label": "🩺 สุขภาพ", "text": "#สุขภาพ"}},
                ],
            },
        },
    }


def log_steps_from_line(con, mem_user, steps_val):
    """Upsert today's daily steps into tb_daily_steps from LINE chat (#บันทึกก้าว <N>)."""
    steps_int = max(0, min(150000, int(steps_val)))
    est_km = round(steps_int * 0.00072, 2)
    est_kcal = int(round(steps_int * 0.04))
    today_str = date.today().isoformat()
    with con.cursor() as cur:
        cur.execute("""
            INSERT INTO tb_daily_steps (mem_user, step_date, steps, distance_km, calories_kcal, source_app)
            VALUES (%s, %s, %s, %s, %s, 'LINE Bot')
            ON DUPLICATE KEY UPDATE
                steps = GREATEST(steps, VALUES(steps)),
                distance_km = IF(VALUES(steps) >= steps, VALUES(distance_km), distance_km),
                calories_kcal = IF(VALUES(steps) >= steps, VALUES(calories_kcal), calories_kcal),
                source_app = IF(VALUES(steps) >= steps, 'LINE Bot', source_app)
        """, (mem_user, today_str, steps_int, est_km, est_kcal))
    con.commit()
    return steps_int, est_km, est_kcal


def build_rival_duel_flex(con, mem_user):
    """Build a Head-to-Head Rival Radar Flex Card showing who is right above & below you."""
    c = _gather_personal_context(con, mem_user)
    above = c.get('rival_above')
    below = c.get('rival_below')
    rank_int = c.get('rank') if isinstance(c.get('rank'), int) else None
    rank = rank_int if rank_int is not None else '-'
    total = c.get('team_total') or 0

    cards = []
    if above and rank_int is not None:
        gap_days = max(0, int(above['days']) - c['days'])
        gap_hrs = round(float(above['hrs']) - c['hrs'], 1)
        callout = f"อีกแค่ {gap_days} วันก็แตะเท่ากันแล้ว!" if gap_days > 0 else f"วันเท่ากันแล้ว! ห่างเวลาแค่ {max(0.1, gap_hrs)} ชม. แซงได้เลย!"
        cards.append({
            "type": "box", "layout": "vertical", "backgroundColor": "#fef2f2", "borderWidth": "1px", "borderColor": "#fecaca",
            "cornerRadius": "14px", "paddingAll": "12px",
            "contents": [
                {"type": "text", "text": f"🎯 เป้าหมายข้างหน้า (อันดับ #{rank_int - 1})", "size": "xxs", "weight": "bold", "color": "#dc2626", "wrap": True},
                {"type": "text", "text": f"{above['fname']} — {int(above['days'])} วัน • {above['hrs']} ชม.", "size": "md", "weight": "bold", "color": "#0f172a", "margin": "xs", "wrap": True},
                {"type": "text", "text": f"🔥 {callout}", "size": "xs", "color": "#b91c1c", "margin": "xs", "wrap": True},
            ],
        })
    elif rank_int == 1:
        cards.append({
            "type": "box", "layout": "vertical", "backgroundColor": "#fffbeb", "borderWidth": "1px", "borderColor": "#fde68a",
            "cornerRadius": "14px", "paddingAll": "12px",
            "contents": [
                {"type": "text", "text": "👑 คุณคือจ่าฝูงอันดับ #1 ของ Dream Team!", "size": "sm", "weight": "bold", "color": "#b45309", "wrap": True},
                {"type": "text", "text": "รักษาฟอร์มและสตรีคไว้ให้เหนียวแน่น อย่าให้ใครแซงได้!", "size": "xs", "color": "#92400e", "margin": "xs", "wrap": True},
            ],
        })
    else:
        cards.append({
            "type": "box", "layout": "vertical", "backgroundColor": "#f8fafc", "borderWidth": "1px", "borderColor": "#e2e8f0",
            "cornerRadius": "14px", "paddingAll": "12px",
            "contents": [
                {"type": "text", "text": "🚀 เริ่มส่งผลออกกำลังกายครั้งแรกของปีนี้!", "size": "sm", "weight": "bold", "color": "#1d4ed8", "wrap": True},
                {"type": "text", "text": "ส่งผลวันนี้เพื่อขึ้นตารางอันดับและปลดล็อกเรดาร์คู่แข่งครับ", "size": "xs", "color": "#475569", "margin": "xs", "wrap": True},
            ],
        })

    cards.append({
        "type": "box", "layout": "vertical", "backgroundColor": "#eff6ff", "borderWidth": "1px", "borderColor": "#dbeafe",
        "cornerRadius": "14px", "paddingAll": "12px", "margin": "sm",
        "contents": [
            {"type": "text", "text": f"💪 ตำแหน่งคุณตอนนี้ (อันดับ #{rank}/{total})", "size": "xxs", "weight": "bold", "color": "#1d4ed8", "wrap": True},
            {"type": "text", "text": f"{c['fname']} — {c['days']} วัน • {c['hrs']} ชม. • {c['dist']} กม.", "size": "sm", "weight": "bold", "color": "#0f172a", "margin": "xs", "wrap": True},
        ],
    })

    if below and rank_int is not None:
        lead_days = max(0, c['days'] - int(below['days']))
        lead_txt = f"นำอยู่ {lead_days} วัน — อย่าชะล่าใจ!" if lead_days > 0 else "วันเท่ากันเป๊ะ! ระวังโดนแซง!"
        cards.append({
            "type": "box", "layout": "vertical", "backgroundColor": "#f0fdf4", "borderWidth": "1px", "borderColor": "#bbf7d0",
            "cornerRadius": "14px", "paddingAll": "12px", "margin": "sm",
            "contents": [
                {"type": "text", "text": f"👀 ผู้ไล่ตามข้างหลัง (อันดับ #{rank_int + 1})", "size": "xxs", "weight": "bold", "color": "#15803d", "wrap": True},
                {"type": "text", "text": f"{below['fname']} — {int(below['days'])} วัน • {below['hrs']} ชม.", "size": "sm", "weight": "bold", "color": "#0f172a", "margin": "xs", "wrap": True},
                {"type": "text", "text": f"🛡️ {lead_txt}", "size": "xs", "color": "#166534", "margin": "xs", "wrap": True},
            ],
        })

    return {
        "type": "flex",
        "altText": f"⚔️ เรดาร์คู่แข่งของคุณ {c['fname']} (อันดับ #{rank}/{total})",
        "contents": {
            "type": "bubble",
            "size": "mega",
            "header": {
                "type": "box", "layout": "vertical", "backgroundColor": "#312e81", "paddingAll": "18px",
                "contents": [
                    _flex_pill("RIVAL DUEL RADAR", "#3730a3", "#c7d2fe"),
                    {"type": "text", "text": "⚔️ เรดาร์คู่แข่งสด", "color": "#ffffff", "weight": "bold", "size": "lg", "margin": "md", "wrap": True},
                    {"type": "text", "text": f"เช็กระยะห่างคู่แข่งของคุณ {c['fname']}", "color": "#c7d2fe", "size": "xs", "margin": "xs", "wrap": True},
                ],
            },
            "body": {"type": "box", "layout": "vertical", "paddingAll": "16px", "backgroundColor": "#ffffff", "contents": cards},
            "footer": {
                "type": "box", "layout": "horizontal", "spacing": "sm", "paddingAll": "14px", "backgroundColor": "#f8fafc",
                "contents": [
                    {"type": "button", "style": "primary", "color": "#4f46e5", "height": "sm", "adjustMode": "shrink-to-fit",
                     "action": {"type": "message", "label": "🏆 ดูสรุปทีม", "text": "#สรุป"}},
                    {"type": "button", "style": "secondary", "height": "sm", "adjustMode": "shrink-to-fit",
                     "action": {"type": "uri", "label": "ส่งผลแซงเลย!", "uri": "https://dreamteam.nutthawut.dev/workout_input"}},
                ],
            },
        },
    }


def build_workout_history_flex(con, mem_user):
    """Build a Timeline Flex Card showing the user's last 7 logged workouts."""
    c = _gather_personal_context(con, mem_user)
    rows = c.get('recent_workout_rows') or []
    item_boxes = []
    tot_min = 0.0
    tot_km = 0.0
    for r in rows[:7]:
        d = str(r.get('wo_date') or '')[:10]
        t = float(r.get('wo_time') or 0)
        km = float(r.get('wo_distance') or 0)
        tot_min += t
        tot_km += km
        st = "✅" if int(r.get('wo_checking') or 0) == 1 else "⏳"
        note = str(r.get('wo_comment') or 'ออกกำลังกาย').strip()[:26]
        item_boxes.append({
            "type": "box", "layout": "horizontal", "margin": "sm", "alignItems": "center",
            "contents": [
                {"type": "text", "text": f"{st} {d[5:]}", "size": "xs", "weight": "bold", "color": "#0f172a", "flex": 3, "adjustMode": "shrink-to-fit"},
                {"type": "text", "text": note, "size": "xxs", "color": "#64748b", "flex": 4, "adjustMode": "shrink-to-fit"},
                {"type": "text", "text": f"{int(round(t))}น. • {round(km, 1)}กม.", "size": "xs", "weight": "bold", "color": "#2563eb", "align": "end", "flex": 4, "adjustMode": "shrink-to-fit"},
            ],
        })

    return {
        "type": "flex",
        "altText": f"📅 ประวัติออกกำลังกายล่าสุดของ {c['fname']}",
        "contents": {
            "type": "bubble",
            "size": "mega",
            "header": {
                "type": "box", "layout": "vertical", "backgroundColor": "#0f766e", "paddingAll": "18px",
                "contents": [
                    _flex_pill("WORKOUT TIMELINE", "#115e59", "#99f6e4"),
                    {"type": "text", "text": f"📅 ประวัติ 7 ครั้งล่าสุด • {c['fname']}", "color": "#ffffff", "weight": "bold", "size": "md", "margin": "md", "wrap": True},
                    {"type": "text", "text": f"รวม {int(round(tot_min))} นาที • {round(tot_km, 1)} กม. • 🔥 สตรีค {c.get('streak_days', 0)} วัน", "color": "#99f6e4", "size": "xs", "margin": "xs", "wrap": True},
                ],
            },
            "body": {
                "type": "box", "layout": "vertical", "paddingAll": "16px", "backgroundColor": "#ffffff",
                "contents": item_boxes or [{"type": "text", "text": "ยังไม่มีประวัติการออกกำลังกาย", "size": "sm", "color": "#64748b", "wrap": True}],
            },
            "footer": {
                "type": "box", "layout": "horizontal", "spacing": "sm", "paddingAll": "14px", "backgroundColor": "#f8fafc",
                "contents": [
                    {"type": "button", "style": "primary", "color": "#0f766e", "height": "sm", "adjustMode": "shrink-to-fit",
                     "action": {"type": "message", "label": "📊 สถิติรวม", "text": "#สถิติฉัน"}},
                    {"type": "button", "style": "secondary", "height": "sm", "adjustMode": "shrink-to-fit",
                     "action": {"type": "uri", "label": "ดูทั้งหมดบนเว็บ", "uri": "https://dreamteam.nutthawut.dev/mydata_view"}},
                ],
            },
        },
    }


def build_daily_mission_flex(sender_name='สมาชิก'):
    """Build a fun Daily AI Fitness Mission Roulette Flex Card."""
    missions = [
        {
            "title": "🔥 Zone 2 Fat-Burn Cruise",
            "level": "ระดับกลาง • 35 นาที",
            "kcal": "~280 kcal",
            "color": "#ea580c",
            "steps": [
                "1. วอร์มอัพเดินเร็ว 5 นาที",
                "2. วิ่งเหยาะหรือเดินชัน Zone 2 ต่อเนื่อง 25 นาที (พูดคุยได้ไม่หอบ)",
                "3. คูลดาวน์ + ยืดเหยียดขา 5 นาที",
            ],
            "log_cmd": "#ลงข้อมูล 35 3.5 ภารกิจ Zone 2 Fat-Burn",
        },
        {
            "title": "⚡ 20-Min Express HIIT Blast",
            "level": "เข้มข้น • 20 นาที",
            "kcal": "~240 kcal",
            "color": "#dc2626",
            "steps": [
                "1. Jumping Jacks 40 วิ / พัก 20 วิ (x4 รอบ)",
                "2. Bodyweight Squat + Mountain Climbers สลับกัน 4 รอบ",
                "3. Plank ค้าง 45 วิ x 3 เซต + ยืดเหยียด",
            ],
            "log_cmd": "#ลงข้อมูล 20 0 ภารกิจ HIIT Blast",
        },
        {
            "title": "👟 3,000-Step Power Walk Blitz",
            "level": "สบายๆ • 30 นาที",
            "kcal": "~190 kcal",
            "color": "#0284c7",
            "steps": [
                "1. เดินเร็วแกว่งแขนให้ได้จังหวะ 110+ ก้าว/นาที",
                "2. เก็บให้ครบ 3,000 ก้าวรวดเดียว (ประมาณ 2.2 กม.)",
                "3. ปิดท้ายด้วย Calf Raise 20 ครั้ง x 2 เซต",
            ],
            "log_cmd": "#ลงข้อมูล 30 2.2 ภารกิจ Power Walk Blitz",
        },
        {
            "title": "🧱 Iron Core & Posture Reset",
            "level": "ปั้นแกนกลาง • 25 นาที",
            "kcal": "~170 kcal",
            "color": "#7c3aed",
            "steps": [
                "1. Dead Bug 12 ครั้ง/ข้าง + Bird-Dog 12 ครั้ง/ข้าง (3 เซต)",
                "2. Glute Bridge 15 ครั้ง + Side Plank ข้างละ 30 วิ (3 เซต)",
                "3. ยืดหลัง-สะโพก Cat-Cow & Child's Pose 5 นาที",
            ],
            "log_cmd": "#ลงข้อมูล 25 0 ภารกิจ Iron Core",
        },
        {
            "title": "🏃‍♂️ Tempo Run Finisher",
            "level": "ท้าทาย • 30 นาที",
            "kcal": "~320 kcal",
            "color": "#059669",
            "steps": [
                "1. วอร์มจ็อกกิ้งเบาๆ 8 นาที",
                "2. เร่งความเร็ว Tempo Pace ต่อเนื่อง 15 นาที",
                "3. วิ่งเบาคลายกล้ามเนื้อ 7 นาที",
            ],
            "log_cmd": "#ลงข้อมูล 30 4.5 ภารกิจ Tempo Run",
        },
    ]
    m = random.choice(missions)
    return {
        "type": "flex",
        "altText": f"🎲 ภารกิจฟิตเนสวันนี้: {m['title']}",
        "contents": {
            "type": "bubble",
            "size": "kilo",
            "header": {
                "type": "box", "layout": "vertical", "backgroundColor": m['color'], "paddingAll": "18px",
                "contents": [
                    _flex_pill(f"DAILY MISSION • {sender_name[:16]}", "#0f172a", "#f8fafc"),
                    {"type": "text", "text": m['title'], "color": "#ffffff", "weight": "bold", "size": "lg", "margin": "md", "wrap": True},
                    {"type": "text", "text": f"{m['level']} • เผาผลาญ {m['kcal']}", "color": "#f8fafc", "size": "xs", "margin": "xs", "wrap": True},
                ],
            },
            "body": {
                "type": "box", "layout": "vertical", "spacing": "sm", "paddingAll": "16px", "backgroundColor": "#ffffff",
                "contents": [
                    {"type": "text", "text": s, "size": "sm", "color": "#1e293b", "wrap": True}
                    for s in m['steps']
                ],
            },
            "footer": {
                "type": "box", "layout": "horizontal", "spacing": "sm", "paddingAll": "14px", "backgroundColor": "#f8fafc",
                "contents": [
                    {"type": "button", "style": "primary", "color": m['color'], "height": "sm", "adjustMode": "shrink-to-fit",
                     "action": {"type": "message", "label": "🔄 สุ่มใหม่", "text": "#ภารกิจ"}},
                    {"type": "button", "style": "secondary", "height": "sm", "adjustMode": "shrink-to-fit",
                     "action": {"type": "message", "label": "✅ ทำเสร็จ!", "text": m['log_cmd']}},
                ],
            },
        },
    }


def build_team_summary_flex(con, mem_user=None):
    """Build a rich 4-Card Swipeable Executive Carousel for #สรุป:
    Card 1: Team Overview & Today's Pulse (TEAM FIRST!)
    Card 2: Teammates Top 10 Season Leaderboard (highlighting user's row!)
    Card 3: Today's Team Step Leaders
    Card 4: Your Personal Summary vs Team Average & Rival (when verified)
    """
    year = datetime.now().year
    today_str = date.today().isoformat()
    me_lower = (mem_user or '').strip().lower()

    with con.cursor() as cur:
        cur.execute("SELECT set_dayoperation, set_daily_step_goal FROM tb_setting LIMIT 1")
        st_cfg = cur.fetchone() or {}
        target_days = int(st_cfg.get('set_dayoperation') or 350)
        step_goal = int(st_cfg.get('set_daily_step_goal') or 10000)
        target_80 = int(round(target_days * 0.8))

        # Today's team pulse + who already checked in today
        cur.execute("""
            SELECT COUNT(DISTINCT w.mem_user) AS today_users,
                   COUNT(*) AS today_logs,
                   ROUND(COALESCE(SUM(w.wo_time), 0), 0) AS today_mins,
                   ROUND(COALESCE(SUM(w.wo_distance), 0), 1) AS today_dist
            FROM tb_workout_inputdata w
            WHERE DATE(w.wo_date) = %s AND w.wo_checking IN (0, 1)
        """, (today_str,))
        td = cur.fetchone() or {}

        cur.execute("""
            SELECT DISTINCT COALESCE(m.mem_fname, w.mem_user) AS fname
            FROM tb_workout_inputdata w
            LEFT JOIN tb_member m ON LOWER(w.mem_user) = LOWER(m.mem_user)
            WHERE DATE(w.wo_date) = %s AND w.wo_checking IN (0, 1)
            ORDER BY fname ASC LIMIT 12
        """, (today_str,))
        today_names = [str(r['fname']).strip() for r in (cur.fetchall() or []) if r.get('fname')]

        # Full active teammates season leaderboard (strict COUNT DISTINCT DATE <= 1 pt/day)
        cur.execute("""
            SELECT LOWER(m.mem_user) AS u,
                   m.mem_user AS raw_user,
                   COALESCE(NULLIF(TRIM(m.mem_fname), ''), m.mem_user) AS fname,
                   COUNT(DISTINCT CASE WHEN w.wo_checking = 1 AND YEAR(w.wo_date) = %s THEN DATE(w.wo_date) END) AS days,
                   ROUND(COALESCE(SUM(CASE WHEN w.wo_checking = 1 AND YEAR(w.wo_date) = %s THEN w.wo_time ELSE 0 END), 0) / 60, 1) AS hrs,
                   ROUND(COALESCE(SUM(CASE WHEN w.wo_checking = 1 AND YEAR(w.wo_date) = %s THEN w.wo_distance ELSE 0 END), 0), 1) AS dist
            FROM tb_member m
            LEFT JOIN tb_workout_inputdata w ON LOWER(w.mem_user) = LOWER(m.mem_user)
            WHERE m.mem_status = 1
            GROUP BY m.mem_user, m.mem_fname
            ORDER BY days DESC, hrs DESC, dist DESC
        """, (year, year, year))
        all_members = cur.fetchall() or []

        # Today's step leaders across team
        top_steps = []
        team_steps_today = 0
        try:
            cur.execute("""
                SELECT LOWER(COALESCE(m.mem_user, s.mem_user)) AS u,
                       COALESCE(NULLIF(TRIM(m.mem_fname), ''), s.mem_user) AS fname,
                       MAX(s.steps) AS steps,
                       MAX(s.distance_km) AS dist
                FROM tb_daily_steps s
                LEFT JOIN tb_member m ON (LOWER(s.mem_user) = LOWER(m.mem_user) OR LOWER(s.mem_user) = LOWER(m.mem_fname))
                WHERE s.step_date = %s AND s.steps > 0
                GROUP BY COALESCE(NULLIF(TRIM(m.mem_fname), ''), s.mem_user), LOWER(COALESCE(m.mem_user, s.mem_user))
                ORDER BY steps DESC
            """, (today_str,))
            top_steps = cur.fetchall() or []
            team_steps_today = sum(int(x.get('steps') or 0) for x in top_steps)
        except Exception:
            top_steps = []

    # Team-wide aggregates
    total_active = max(1, len(all_members))
    passed_80 = sum(1 for m in all_members if int(m.get('days') or 0) >= target_80)
    total_team_days = sum(int(m.get('days') or 0) for m in all_members)
    avg_team_days = round(total_team_days / total_active, 1)
    team_pct = min(100.0, round((total_team_days / max(1, total_active * target_days)) * 100, 1))
    total_team_hrs = round(sum(float(m.get('hrs') or 0) for m in all_members), 0)
    total_team_dist = round(sum(float(m.get('dist') or 0) for m in all_members), 0)
    pass_rate = round((passed_80 / total_active) * 100, 0)

    today_users = int(td.get('today_users') or 0)
    today_mins = int(td.get('today_mins') or 0)
    today_dist = float(td.get('today_dist') or 0)
    if today_names:
        checkin_txt = "✅ ส่งผลวันนี้แล้ว: " + ", ".join(today_names[:8]) + (f" +{len(today_names)-8}" if len(today_names) > 8 else "")
    else:
        checkin_txt = "⚡ ยังไม่มีใครเปิดบิลวันนี้ — เป็นคนแรกของทีมเลย!"

    # =========================================================================
    # CARD 1 (TEAM FIRST): Executive Team Overview & Today's Pulse
    # =========================================================================
    bubble_team = {
        "type": "bubble",
        "size": "mega",
        "header": {
            "type": "box", "layout": "vertical", "backgroundColor": "#0f172a", "paddingAll": "18px",
            "contents": [
                _flex_pill(f"1/4 • TEAM OVERVIEW {year}", "#1e293b", "#38bdf8"),
                {"type": "text", "text": "🏆 สรุปภาพรวมทีม Dream Team", "color": "#ffffff", "weight": "bold", "size": "lg", "margin": "md", "wrap": True},
                {"type": "text", "text": f"วันนี้ส่งผล {today_users}/{len(all_members)} คน • {today_mins:,} น. • {today_dist} กม.", "color": "#38bdf8", "size": "xs", "margin": "xs", "wrap": True},
                {
                    "type": "box", "layout": "horizontal", "margin": "md",
                    "contents": [
                        {"type": "text", "text": f"ความคืบหน้ารวมทีม ({today_str})", "size": "xxs", "color": "#cbd5e1", "flex": 4, "wrap": True},
                        {"type": "text", "text": f"{team_pct}%", "size": "xxs", "weight": "bold", "color": "#38bdf8", "align": "end", "flex": 2, "adjustMode": "shrink-to-fit"},
                    ],
                },
                _flex_progress_bar(team_pct, "#38bdf8", "#1e293b", "7px"),
            ],
        },
        "body": {
            "type": "box", "layout": "vertical", "spacing": "sm", "paddingAll": "14px", "backgroundColor": "#ffffff",
            "contents": [
                {
                    "type": "box", "layout": "horizontal", "spacing": "sm",
                    "contents": [
                        _flex_stat_tile("🎯 ผ่านเกณฑ์ ≥80%", f"{passed_80}/{len(all_members)}", f"{int(pass_rate)}% ของทีม", "#ecfdf5", "#a7f3d0", "#047857", "#059669"),
                        _flex_stat_tile("📊 เฉลี่ยทีม", f"{avg_team_days} วัน", f"เป้า {target_days} วัน", "#eff6ff", "#dbeafe", "#1d4ed8", "#3b82f6"),
                    ],
                },
                {
                    "type": "box", "layout": "horizontal", "spacing": "sm",
                    "contents": [
                        _flex_stat_tile("⏱️ เวลารวมทีม", f"{int(total_team_hrs):,}", "ชั่วโมงปีนี้", "#f5f3ff", "#ddd6fe", "#6d28d9", "#7c3aed"),
                        _flex_stat_tile("🏃 ระยะรวมทีม", f"{int(total_team_dist):,}", "กิโลเมตรปีนี้", "#fff7ed", "#fed7aa", "#ea580c", "#f97316"),
                    ],
                },
                {
                    "type": "box", "layout": "vertical", "backgroundColor": "#f8fafc", "borderWidth": "1px", "borderColor": "#e2e8f0",
                    "cornerRadius": "10px", "paddingAll": "10px", "margin": "xs",
                    "contents": [
                        {"type": "text", "text": checkin_txt, "size": "xxs", "color": "#334155", "wrap": True},
                    ],
                },
            ],
        },
        "footer": {
            "type": "box", "layout": "horizontal", "spacing": "sm", "paddingAll": "12px", "backgroundColor": "#f8fafc",
            "contents": [
                {"type": "button", "style": "primary", "color": "#2563eb", "height": "sm", "adjustMode": "shrink-to-fit",
                 "action": {"type": "uri", "label": "🌐 Dashboard", "uri": "https://dreamteam.nutthawut.dev/dashboard"}},
                {"type": "button", "style": "secondary", "height": "sm", "adjustMode": "shrink-to-fit",
                 "action": {"type": "message", "label": "📄 โหลด PDF", "text": "#รายงานpdf"}},
            ],
        },
    }

    # =========================================================================
    # CARD 2 (TEAMMATES): Top 10 Season Leaderboard + Highlight User Row
    # =========================================================================
    medals = ["🥇", "🥈", "🥉"]
    rank_rows = []
    my_in_top10 = False
    for i, r in enumerate(all_members[:10]):
        is_me = bool(me_lower and r['u'] == me_lower)
        if is_me:
            my_in_top10 = True
        d_n = int(r['days'] or 0)
        d_pct = min(100, int(round((d_n / max(1, target_days)) * 100)))
        rk_lbl = medals[i] if i < 3 else f"{i+1}."
        row_box = {
            "type": "box", "layout": "horizontal", "alignItems": "center",
            "margin": "xs",
            "backgroundColor": "#eff6ff" if is_me else "#ffffff",
            "cornerRadius": "8px",
            "paddingAll": "4px" if is_me else "2px",
            "contents": [
                {"type": "text", "text": f"{rk_lbl} {r['fname']}{' (คุณ)' if is_me else ''}", "size": "xs", "weight": "bold" if (i < 3 or is_me) else "regular", "color": "#1d4ed8" if is_me else "#0f172a", "flex": 5, "adjustMode": "shrink-to-fit"},
                {"type": "text", "text": f"{d_n}ว. ({d_pct}%)", "size": "xs", "weight": "bold", "color": "#059669" if d_n >= target_80 else "#2563eb", "align": "end", "flex": 3, "adjustMode": "shrink-to-fit"},
                {"type": "text", "text": f"{int(round(float(r['hrs'] or 0)))}ชม.", "size": "xxs", "color": "#64748b", "align": "end", "flex": 2, "adjustMode": "shrink-to-fit"},
            ],
        }
        rank_rows.append(row_box)

    if me_lower and not my_in_top10:
        my_pos = next(((i + 1, r) for i, r in enumerate(all_members) if r['u'] == me_lower), None)
        if my_pos:
            pos_i, mr = my_pos
            d_n = int(mr['days'] or 0)
            d_pct = min(100, int(round((d_n / max(1, target_days)) * 100)))
            rank_rows.append({"type": "separator", "margin": "xs", "color": "#cbd5e1"})
            rank_rows.append({
                "type": "box", "layout": "horizontal", "alignItems": "center", "margin": "xs",
                "backgroundColor": "#eff6ff", "cornerRadius": "8px", "paddingAll": "4px",
                "contents": [
                    {"type": "text", "text": f"{pos_i}. {mr['fname']} (คุณ)", "size": "xs", "weight": "bold", "color": "#1d4ed8", "flex": 5, "adjustMode": "shrink-to-fit"},
                    {"type": "text", "text": f"{d_n}ว. ({d_pct}%)", "size": "xs", "weight": "bold", "color": "#1d4ed8", "align": "end", "flex": 3, "adjustMode": "shrink-to-fit"},
                    {"type": "text", "text": f"{int(round(float(mr['hrs'] or 0)))}ชม.", "size": "xxs", "color": "#64748b", "align": "end", "flex": 2, "adjustMode": "shrink-to-fit"},
                ],
            })

    bubble_leaderboard = {
        "type": "bubble",
        "size": "mega",
        "header": {
            "type": "box", "layout": "vertical", "backgroundColor": "#1e3a8a", "paddingAll": "18px",
            "contents": [
                _flex_pill(f"2/4 • TEAMMATES TOP 10", "#1d4ed8", "#bfdbfe"),
                {"type": "text", "text": "🏅 อันดับเพื่อนร่วมทีม", "color": "#ffffff", "weight": "bold", "size": "lg", "margin": "md", "wrap": True},
                {"type": "text", "text": f"สมาชิกแข่งขัน {len(all_members)} คน • สีเขียว = ผ่านเกณฑ์ 80%", "color": "#bfdbfe", "size": "xs", "margin": "xs", "wrap": True},
            ],
        },
        "body": {
            "type": "box", "layout": "vertical", "paddingAll": "14px", "backgroundColor": "#ffffff",
            "contents": rank_rows or [{"type": "text", "text": "ยังไม่มีข้อมูลปีนี้", "size": "sm", "color": "#64748b", "wrap": True}],
        },
        "footer": {
            "type": "box", "layout": "horizontal", "spacing": "sm", "paddingAll": "12px", "backgroundColor": "#f8fafc",
            "contents": [
                {"type": "button", "style": "primary", "color": "#4f46e5", "height": "sm", "adjustMode": "shrink-to-fit",
                 "action": {"type": "message", "label": "⚔️ ดวลคู่แข่ง", "text": "#ดวล"}},
                {"type": "button", "style": "secondary", "height": "sm", "adjustMode": "shrink-to-fit",
                 "action": {"type": "uri", "label": "🌐 ดูครบทุกคน", "uri": "https://dreamteam.nutthawut.dev/dashboard"}},
            ],
        },
    }

    # =========================================================================
    # CARD 3 (TEAMMATES STEPS): Live Team Step Arena Today
    # =========================================================================
    step_rows = []
    for i, r in enumerate(top_steps[:6]):
        st_n = int(r['steps'] or 0)
        spct = min(100, int(round((st_n / max(1, step_goal)) * 100)))
        is_me = bool(me_lower and r.get('u') == me_lower)
        rk_lbl = medals[i] if i < 3 else f"{i+1}."
        step_rows.append({
            "type": "box", "layout": "vertical", "margin": "sm" if i > 0 else "none",
            "contents": [
                {
                    "type": "box", "layout": "horizontal",
                    "contents": [
                        {"type": "text", "text": f"{rk_lbl} {r['fname']}{' (คุณ)' if is_me else ''}", "size": "xs", "weight": "bold" if (i < 3 or is_me) else "regular", "color": "#0369a1" if is_me else "#0f172a", "flex": 5, "adjustMode": "shrink-to-fit"},
                        {"type": "text", "text": f"{st_n:,} ก้าว", "size": "xs", "weight": "bold", "color": "#059669" if st_n >= step_goal else "#0284c7", "align": "end", "flex": 3, "adjustMode": "shrink-to-fit"},
                    ],
                },
                _flex_progress_bar(spct, "#10b981" if st_n >= step_goal else "#0284c7", "#e2e8f0", "5px"),
            ],
        })

    bubble_steps = {
        "type": "bubble",
        "size": "mega",
        "header": {
            "type": "box", "layout": "vertical", "backgroundColor": "#0c4a6e", "paddingAll": "18px",
            "contents": [
                _flex_pill("3/4 • LIVE STEP ARENA", "#075985", "#7dd3fc"),
                {"type": "text", "text": "👟 ก้าวเดินเพื่อนร่วมทีมวันนี้", "color": "#ffffff", "weight": "bold", "size": "lg", "margin": "md", "wrap": True},
                {"type": "text", "text": f"รวมทีมวันนี้ {team_steps_today:,} ก้าว ({len(top_steps)} คนซิงก์แล้ว)", "color": "#bae6fd", "size": "xs", "margin": "xs", "wrap": True},
            ],
        },
        "body": {
            "type": "box", "layout": "vertical", "paddingAll": "14px", "backgroundColor": "#ffffff",
            "contents": step_rows or [{"type": "text", "text": "ยังไม่มีใครซิงก์ก้าวเดินวันนี้ (พิมพ์ #บันทึกก้าว 8500 เพื่อเปิดบิลได้เลย!)", "size": "xs", "color": "#64748b", "wrap": True}],
        },
        "footer": {
            "type": "box", "layout": "vertical", "paddingAll": "12px", "backgroundColor": "#f8fafc",
            "contents": [
                {"type": "button", "style": "primary", "color": "#0284c7", "height": "sm", "adjustMode": "shrink-to-fit",
                 "action": {"type": "message", "label": "👟 ดูก้าวเดินของฉัน", "text": "#ก้าวเดิน"}}
            ],
        },
    }

    bubbles = [bubble_team, bubble_leaderboard, bubble_steps]

    # =========================================================================
    # CARD 4 (YOUR PERSONAL SUMMARY vs TEAM): Included when user is verified!
    # =========================================================================
    if mem_user:
        pc = _gather_personal_context(con, mem_user)
        diff_avg = round(pc['days'] - avg_team_days, 1)
        diff_lbl = f"+{diff_avg} วันเหนือค่าเฉลี่ยทีม" if diff_avg >= 0 else f"{diff_avg} วันเทียบค่าเฉลี่ยทีม"
        steps_me = int(pc.get('steps_today') or 0)
        spct_me = min(100, int(round((steps_me / max(1, step_goal)) * 100)))
        w_txt = f"{pc['weight']:.1f} kg" if pc.get('weight') is not None else "-"
        bf_txt = f"Fat {pc['body_fat']:.1f}%" if pc.get('body_fat') is not None else "กดดูสุขภาพ"
        above = pc.get('rival_above')
        if above and isinstance(pc.get('rank'), int):
            g_days = max(0, int(above['days']) - pc['days'])
            rival_note = f"🎯 อีก {g_days} วันแซงคุณ {above['fname']} (อันดับ #{pc['rank'] - 1})!" if g_days > 0 else f"🔥 วันเท่าคุณ {above['fname']} แล้ว! เร่งเวลาอีกนิดแซงเลย!"
        elif pc.get('rank') == 1:
            rival_note = "👑 คุณคือจ่าฝูงอันดับ #1 ของ Dream Team!"
        else:
            rival_note = "🚀 ส่งผลออกกำลังกายครั้งแรกของปีนี้เพื่อขึ้นตารางอันดับกันครับ!"

        hdr_row = []
        if pc.get('mem_pic_url'):
            hdr_row.append(_flex_avatar(pc['mem_pic_url'], "#34d399", "42px"))
        hdr_row.append({
            "type": "box", "layout": "vertical", "flex": 1, "margin": "md" if pc.get('mem_pic_url') else "none",
            "contents": [
                {"type": "text", "text": f"💪 ของคุณ {pc['fname']}", "color": "#ffffff", "weight": "bold", "size": "md", "wrap": True},
                {"type": "text", "text": f"อันดับ #{pc.get('rank') or '-'}/{pc.get('team_total') or len(all_members)} • 🔥 สตรีค {pc.get('streak_days', 0)} วัน", "color": "#a7f3d0", "size": "xs", "margin": "xs", "wrap": True},
            ],
        })

        bubble_me = {
            "type": "bubble",
            "size": "mega",
            "header": {
                "type": "box", "layout": "vertical", "backgroundColor": "#064e3b", "paddingAll": "18px",
                "contents": [
                    _flex_pill("4/4 • YOUR SUMMARY VS TEAM", "#065f46", "#6ee7b7"),
                    {"type": "box", "layout": "horizontal", "alignItems": "center", "margin": "md", "contents": hdr_row},
                    _flex_progress_bar(pc['goal_pct'], "#34d399", "#065f46", "7px"),
                    {"type": "text", "text": f"เป้าหมาย {pc['days']}/{pc['target_days']} วัน ({pc['goal_pct']}%) • {diff_lbl}", "color": "#d1fae5", "size": "xxs", "margin": "xs", "wrap": True},
                ],
            },
            "body": {
                "type": "box", "layout": "vertical", "spacing": "sm", "paddingAll": "14px", "backgroundColor": "#ffffff",
                "contents": [
                    {
                        "type": "box", "layout": "horizontal", "spacing": "sm",
                        "contents": [
                            _flex_stat_tile("เวลา / ระยะ", f"{pc['hrs']} ชม.", f"{pc['dist']} กม.", "#eff6ff", "#dbeafe", "#1d4ed8", "#3b82f6"),
                            _flex_stat_tile("👟 ก้าววันนี้", f"{steps_me:,}", f"{spct_me}% ของเป้า", "#f0f9ff", "#bae6fd", "#0369a1", "#0284c7"),
                        ],
                    },
                    {
                        "type": "box", "layout": "horizontal", "spacing": "sm",
                        "contents": [
                            _flex_stat_tile("⚖️ น้ำหนัก", w_txt, bf_txt, "#fffbeb", "#fde68a", "#b45309", "#d97706"),
                            _flex_stat_tile("🫀 ความดัน", pc.get('bp') or "-", f"สตรีค {pc.get('streak_days', 0)} วัน", "#fdf2f8", "#fbcfe8", "#be185d", "#db2777"),
                        ],
                    },
                    {
                        "type": "box", "layout": "vertical", "backgroundColor": "#f5f3ff", "borderWidth": "1px", "borderColor": "#ddd6fe",
                        "cornerRadius": "10px", "paddingAll": "9px", "margin": "xs",
                        "contents": [
                            {"type": "text", "text": rival_note, "size": "xxs", "weight": "bold", "color": "#5b21b6", "wrap": True},
                        ],
                    },
                ],
            },
            "footer": {
                "type": "box", "layout": "horizontal", "spacing": "sm", "paddingAll": "12px", "backgroundColor": "#f8fafc",
                "contents": [
                    {"type": "button", "style": "primary", "color": "#059669", "height": "sm", "adjustMode": "shrink-to-fit",
                     "action": {"type": "message", "label": "📊 สถิติเต็ม", "text": "#สถิติฉัน"}},
                    {"type": "button", "style": "secondary", "height": "sm", "adjustMode": "shrink-to-fit",
                     "action": {"type": "message", "label": "🩺 สุขภาพ", "text": "#สุขภาพ"}},
                ],
            },
        }
        bubbles.append(bubble_me)

    return {
        "type": "flex",
        "altText": f"🏆 สรุปทีม Dream Team ({today_str}): วันนี้ {today_users} คน • ผ่านเกณฑ์ {passed_80}/{len(all_members)} คน",
        "contents": {
            "type": "carousel",
            "contents": bubbles,
        },
    }


def _polish_line_reply_text(text):
    """Clean raw Markdown artifacts from LLM output so LINE mobile messages read naturally & cleanly."""
    if not text:
        return ""
    s = str(text).strip()
    # Convert markdown headings (### Title) into clean bold-like spaced lines
    s = re.sub(r'(?m)^\s{0,3}#{1,6}\s+(.+?)\s*$', r'▸ \1', s)
    # Remove bold/italic/code markdown markers while keeping inner text
    s = re.sub(r'\*\*(.+?)\*\*', r'\1', s)
    s = re.sub(r'__(.+?)__', r'\1', s)
    s = re.sub(r'`([^`]+)`', r'\1', s)
    # Convert markdown bullet (- or *) at start of line to sleek dot bullet •
    s = re.sub(r'(?m)^\s*[-*]\s+', '• ', s)
    # Remove ugly horizontal rule lines (---, ***, ===)
    s = re.sub(r'(?m)^\s*[-*=]{3,}\s*$', '', s)
    # Collapse 3+ consecutive newlines to at most 2
    s = re.sub(r'\n{3,}', '\n\n', s)
    return s.strip()[:1600]


def _ask_smart_ai(con, question, line_user_id='', linked_mem=None, is_verified=False, sender_name=''):
    """Use the web app's main LLM (tb_setting) with live personal + health + team MySQL context and sleek LINE formatting."""
    try:
        with con.cursor() as cur:
            cur.execute("SELECT set_llm_api_key, set_llm_base_url, set_llm_text_model FROM tb_setting LIMIT 1")
            s = cur.fetchone() or {}
        api_key = (s.get('set_llm_api_key') or os.environ.get('GROQ_API_KEY') or '').strip()
        base_url = (s.get('set_llm_base_url') or 'https://api.groq.com/openai/v1').strip().rstrip('/')
        model = (s.get('set_llm_text_model') or 'openai/gpt-oss-120b').strip()
        if not api_key:
            return "ยังไม่ได้ตั้งค่า LLM API Key ในหน้า Setting ครับ"

        # Build live context
        team_ctx = _build_team_summary_text(con)
        personal_ctx = "ผู้ใช้ยังไม่ได้ยืนยันตัวตน (ถ้าเขาถามข้อมูลส่วนตัว เช่น น้ำหนัก ก้าวเดิน หรือสถิติของตัวเอง ให้แนะนำอย่างสุภาพให้พิมพ์ #ยืนยันตัวตน เพื่อเชื่อมบัญชีเว็บก่อน)"
        if linked_mem and is_verified:
            pc = _gather_personal_context(con, linked_mem)
            if pc.get('rival_above'):
                rival_txt = f"คู่แข่งข้างหน้า: {pc['rival_above']['fname']} ({int(pc['rival_above']['days'])} วัน)"
            elif pc.get('rank') == 1:
                rival_txt = "คุณอยู่อันดับ #1 ของทีม!"
            else:
                rival_txt = "ยังไม่มีอันดับในปีนี้"
            w_trend = _fmt_delta(pc.get('weight_delta'), ' kg') or 'คงที่'
            f_trend = _fmt_delta(pc.get('body_fat_delta'), '%') or 'คงที่'
            personal_ctx = (
                f"ข้อมูลส่วนตัวของผู้ใช้ที่ยืนยันตัวตนแล้ว: ชื่อ {pc['fname']} (@{pc['mem_user']}), อายุ {pc.get('age')} ปี, เพศ {pc.get('sex')}, "
                f"ปี {pc['year']} สะสม {pc['days']}/{pc['target_days']} วัน ({pc['goal_pct']}%, อีก {pc.get('days_to_80pct', 0)} วันถึงเกณฑ์ 80%), "
                f"สตรีคต่อเนื่อง {pc.get('streak_days', 0)} วัน, เวลารวม {pc['hrs']} ชม., ระยะทาง {pc['dist']} กม., "
                f"อันดับทีม #{pc.get('rank')}/{pc.get('team_total')} ({rival_txt}), "
                f"ก้าวเดินวันนี้ {pc.get('steps_today', 0):,} ก้าว ({pc.get('steps_today_dist', 0)} กม., {pc.get('steps_today_kcal', 0):,} kcal จาก {pc.get('steps_today_source') or 'Sync'}, เฉลี่ย 7 วัน {pc.get('steps_7d_avg', 0):,}, เป้า {pc['step_goal']:,}), "
                f"สุขภาพล่าสุด ({pc.get('health_recorded_at') or '-'}): น้ำหนัก {pc.get('weight')} kg ({w_trend}), ไขมัน {pc.get('body_fat')}% ({f_trend}), กล้ามเนื้อ {pc.get('muscle_mass')} kg, ไขมันช่องท้อง Lv.{pc.get('visceral_fat')}, BMR {pc.get('bmr')} kcal, อายุร่างกาย {pc.get('metabolic_age')} ปี, ความดัน {pc.get('bp')}, "
                f"กิจกรรมล่าสุด: {'; '.join(pc.get('recent_workouts', [])[:3])}"
            )

        # Fetch recent 5 messages from this user for multi-turn memory
        history_lines = []
        if line_user_id:
            try:
                with con.cursor() as cur:
                    cur.execute("""
                        SELECT message_text FROM tb_line_group_messages
                        WHERE line_user_id = %s AND msg_type = 'text' AND message_text IS NOT NULL
                        ORDER BY id DESC LIMIT 5
                    """, (line_user_id,))
                    for hr in reversed(cur.fetchall() or []):
                        history_lines.append(str(hr['message_text'])[:150])
            except Exception:
                pass

        system_prompt = (
            "คุณคือ 'Dream Team Coach AI' โค้ชฟิตเนส สุขภาพ โภชนาการ และเพื่อนคุยเล่นประจำทีม Dream Team 2027\n\n"
            "บุคลิกและสไตล์การตอบ:\n"
            "• ฉลาด อบอุ่น เป็นกันเอง อารมณ์ดี พูดจาภาษาไทยธรรมชาติเหมือนโค้ชส่วนตัวมืออาชีพที่สนิทกับลูกทีม\n"
            "• ตอบตรงประเด็น อ้างอิงตัวเลขจริงของผู้ใช้ด้านล่างได้อย่างแม่นยำ (ไม่เดาตัวเลขเอง)\n"
            "• ถ้าเป็นคำถามด้านสุขภาพ/โภชนาการ/แผนซ้อม ให้วิเคราะห์สั้นๆ + แนะนำสิ่งที่ทำได้จริงทันที 2-3 ข้อ\n"
            "• ถ้าเป็นการคุยเล่น/ทักทาย ให้รับมุกคุยสนุกเป็นธรรมชาติ กระชับ 1-3 บรรทัด\n\n"
            "กติกาการจัดเรียงข้อความสำหรับแชท LINE มือถือ (สำคัญมาก):\n"
            "• ห้ามใช้สัญลักษณ์ Markdown เช่น **ตัวหนา**, ### หัวข้อ, ```โค้ด``` หรือตาราง |---| เด็ดขาด\n"
            "• เว้นบรรทัดแบ่งย่อหน้าให้อ่านสบายตา ใช้หัวข้อสั้นๆ นำด้วยอิโมจิที่พอดี และใช้จุดนำรายการ '• ' สำหรับข้อย่อย\n"
            "• ความยาวกำลังพอดี ไม่ยืดเยื้อ (ปกติ 4-8 บรรทัด ยกเว้นคำถามวิเคราะห์สุขภาพ/เมนูอาหารที่ให้จัดเป็น 3 ส่วนสั้นๆ ชัดเจน)\n"
            f"\n[ข้อมูลผู้ใช้ปัจจุบัน]\n{personal_ctx}\n"
            f"\n[ภาพรวมทีม]\n{team_ctx}"
        )

        msgs = [{'role': 'system', 'content': system_prompt}]
        if history_lines:
            msgs.append({'role': 'user', 'content': "บริบทข้อความก่อนหน้าของผู้ใช้: " + " | ".join(history_lines[-4:])})
        msgs.append({'role': 'user', 'content': f"{sender_name or 'สมาชิก'}: {question[:600]}"})

        r = requests.post(
            f"{base_url}/chat/completions",
            headers={'Authorization': f'Bearer {api_key}', 'Content-Type': 'application/json'},
            json={'model': model, 'messages': msgs, 'max_tokens': 1200, 'temperature': 0.7},
            timeout=25,
        )
        if r.status_code == 200:
            content = (r.json().get('choices', [{}])[0].get('message', {}).get('content') or '').strip()
            if content:
                return _polish_line_reply_text(content)
    except Exception as e:
        logger.warning(f"_ask_smart_ai error: {e}")
    return "ขออภัย โค้ช AI คิดนานไปนิด ลองทักมาใหม่อีกทีนะครับ 💪😄"


def _ask_team_llm(con, question, sender_name=''):
    """Backward-compatible wrapper."""
    return _ask_smart_ai(con, question, sender_name=sender_name)


def classify_and_extract_line_workout_image(con, abs_img_path):
    """Use Vision LLM to classify whether a LINE image is a workout log: yes / unsure / no, and extract metrics."""
    default_no = {'verdict': 'no', 'confidence': 0.0, 'duration_min': 0.0, 'distance_km': 0.0, 'wo_date': date.today().isoformat(), 'activity_type': '', 'reason': ''}
    if not abs_img_path or not os.path.exists(abs_img_path):
        return default_no

    try:
        from PIL import Image, ImageOps
        from io import BytesIO
        with con.cursor() as cur:
            cur.execute("SELECT set_llm_api_key, set_llm_base_url, set_llm_vision_model FROM tb_setting LIMIT 1")
            s = cur.fetchone() or {}
        api_key = (s.get('set_llm_api_key') or os.environ.get('GROQ_API_KEY') or '').strip()
        base_url = (s.get('set_llm_base_url') or 'https://api.groq.com/openai/v1').strip().rstrip('/')
        vision_model = (s.get('set_llm_vision_model') or 'qwen/qwen3.8-27b').strip()

        if api_key:
            with Image.open(abs_img_path) as im:
                im = ImageOps.exif_transpose(im).convert('RGB')
                im.thumbnail((1024, 1024), Image.Resampling.LANCZOS)
                buf = BytesIO()
                im.save(buf, format='JPEG', quality=85)
                b64 = base64.b64encode(buf.getvalue()).decode('ascii')

            today = date.today()
            today_iso = today.isoformat()
            yesterday_iso = (today - timedelta(days=1)).isoformat()
            today_be = today.year + 543

            prompt = (
                f"วันนี้คือวันที่ {today_iso} (พ.ศ. {today_be}) และเมื่อวานคือ {yesterday_iso}\n"
                "วิเคราะห์รูปภาพนี้ว่าเป็น 'รูปส่งผลออกกำลังกาย' หรือไม่ แล้วดึงข้อมูลอย่างแม่นยำ ตอบเป็น JSON เท่านั้น:\n"
                "{\n"
                '  "verdict": "yes" | "unsure" | "no",\n'
                '  "confidence": 0.0 ถึง 1.0,\n'
                '  "duration_min": ตัวเลขนาทีรวม (เช่น 1:05:30 -> 65.5, 45:00 -> 45, 0 ถ้าไม่เห็น; ห้ามเอาเวลาบนแถบสถานะมือถือหรือ Pace),\n'
                '  "distance_km": ตัวเลขระยะทางกม. (แปลงเมตรเป็น กม., 0 ถ้าไม่มี),\n'
                '  "calories": ตัวเลข kcal (0 ถ้าไม่เห็น),\n'
                f'  "date": "YYYY-MM-DD" (กฎวันที่: ถ้าเห็น Today/วันนี้ -> "{today_iso}", Yesterday/เมื่อวาน -> "{yesterday_iso}", ถ้าเป็น พ.ศ. เช่น 2569 ให้ลบ 543 เป็น ค.ศ., ถ้าเห็นแค่วันกับเดือนเช่น 2 Dec ให้ใช้ปี {today.year}, ถ้าไม่เห็นวันที่ให้ใส่ "{today_iso}"),\n'
                '  "activity_type": "วิ่ง/เดิน/ปั่นจักรยาน/เวทเทรนนิ่ง/ว่ายน้ำ/แบดมินตัน/ออกกำลังกาย",\n'
                '  "is_food": true หรือ false (true ถ้าเป็นรูปอาหาร/เครื่องดื่ม/ขนม/ฉลากโภชนาการ),\n'
                '  "reason": "คำอธิบายสั้นๆ ภาษาไทยไม่เกิน 1 ประโยค"\n'
                "}\n"
                "เกณฑ์การตัดสิน:\n"
                '- "yes": เห็นชัดเจนว่าเป็นหน้าจอแอปออกกำลังกาย (Strava, Garmin, Fitbit, Apple Fitness, Samsung Health, Nike Run, Coros, Zepp ฯลฯ), หน้าจอนาฬิกาจับเวลาออกกำลังกาย หรือหน้าจอลู่วิ่ง/เครื่องออกกำลังกาย ที่มีตัวเลขเวลาหรือระยะทาง\n'
                '- "unsure": ดูเหมือนเกี่ยวข้องกับการออกกำลังกาย (เช่น รูปเซลฟี่ในยิม, รูปวิ่งกลางแจ้ง, นาฬิกาเบลอ, ก้าวเดินไม่ครบ) แต่ไม่แน่ใจ 100% ว่าผู้ใช้ตั้งใจส่งผลออกกำลังกายหรือไม่\n'
                '- "no": ไม่ใช่การออกกำลังกายอย่างชัดเจน เช่น รูปอาหาร, สลิปโอนเงิน, มีม, สัตว์เลี้ยง, วิวทั่วไป, แชททั่วไป, โลโก้'
            )

            resp = None
            hit_429 = False
            alt_vision_model = (
                'meta-llama/llama-4-maverick-17b-128e-instruct'
                if 'scout' in vision_model.lower()
                else 'meta-llama/llama-4-scout-17b-16e-instruct'
            )
            for attempt in range(3):
                cur_model = alt_vision_model if (attempt == 2 and hit_429) else vision_model
                resp = requests.post(
                    f"{base_url}/chat/completions",
                    headers={'Authorization': f'Bearer {api_key}', 'Content-Type': 'application/json'},
                    json={
                        'model': cur_model,
                        'messages': [{
                            'role': 'user',
                            'content': [
                                {'type': 'text', 'text': prompt},
                                {'type': 'image_url', 'image_url': {'url': f'data:image/jpeg;base64,{b64}'}},
                            ],
                        }],
                        'response_format': {'type': 'json_object'},
                        'max_tokens': 750,
                        'temperature': 0.1,
                    },
                    timeout=30,
                )
                if resp.status_code == 429 and attempt < 2:
                    hit_429 = True
                    wait_s = 2.0 * (attempt + 1)
                    logger.warning(f"Vision LLM 429 rate-limited (attempt {attempt + 1}, model={cur_model}), backing off {wait_s}s...")
                    time.sleep(wait_s)
                    continue
                break
            if resp and resp.status_code == 429:
                default_no['rate_limited'] = True
            if resp.status_code == 200:
                raw = (resp.json().get('choices', [{}])[0].get('message', {}).get('content') or '').strip()
                m_json = re.search(r'\{.*\}', raw, re.DOTALL)
                parsed = json.loads(m_json.group(0) if m_json else raw)
                verdict = str(parsed.get('verdict') or 'no').strip().lower()
                if verdict not in ('yes', 'unsure', 'no'):
                    verdict = 'no'
                conf = max(0.0, min(1.0, _safe_float(parsed.get('confidence'), 0.0)))
                dur = max(0.0, round(_safe_float(parsed.get('duration_min'), 0.0), 1))
                dist = max(0.0, round(_safe_float(parsed.get('distance_km'), 0.0), 2))
                cal = max(0, int(round(_safe_float(parsed.get('calories'), 0.0))))
                dt_str = _normalize_smart_date(parsed.get('date'))
                act = str(parsed.get('activity_type') or 'ออกกำลังกาย').strip()[:60]
                reason = str(parsed.get('reason') or '').strip()[:160]

                # Smart sanity & physics validation
                suspicious_reason = ''
                if dur > 600 or dist > 150:
                    suspicious_reason = f'ค่าที่อ่านได้สูงผิดปกติ ({dur} นาที / {dist} กม.)'
                elif dist > 1.0 and dur > 0 and any(k in act for k in ('วิ่ง', 'เดิน', 'run', 'walk')):
                    pace = dur / dist
                    if pace < 2.0:
                        suspicious_reason = f'ความเร็วผิดปกติ ({dur} นาที / {dist} กม.) กรุณาตรวจสอบก่อนบันทึก'

                if verdict == 'yes' and (conf < 0.7 or (dur < 5 and dist < 0.3) or suspicious_reason):
                    verdict = 'unsure'
                    if suspicious_reason:
                        reason = suspicious_reason

                return {
                    'verdict': verdict,
                    'confidence': round(conf, 2),
                    'duration_min': dur,
                    'distance_km': dist,
                    'calories': cal,
                    'wo_date': dt_str,
                    'activity_type': act,
                    'is_food': bool(parsed.get('is_food')),
                    'reason': reason,
                    'desc': f"{act} (AI อ่านจากรูป LINE: {reason})"[:220] if reason else f"{act} (AI อ่านจากรูป LINE)",
                    'source': 'vision_llm',
                }
    except Exception as e:
        logger.warning(f"classify_and_extract_line_workout_image Vision LLM error: {e}")

    # Fallback to local Tesseract OCR (zero rate limits, properly handles dict output)
    try:
        from app.services.ai_service import extract_workout_data_ocr
        ocr_res = extract_workout_data_ocr(abs_img_path)
        if isinstance(ocr_res, dict):
            ocr_dur = round(float(ocr_res.get('time') or ocr_res.get('duration_min') or 0), 1)
            ocr_dist = round(float(ocr_res.get('distance') or ocr_res.get('distance_km') or 0), 2)
            if ocr_dur >= 5 or ocr_dist >= 0.5:
                return {
                    'verdict': 'yes',
                    'confidence': 0.78,
                    'duration_min': ocr_dur,
                    'distance_km': ocr_dist,
                    'calories': 0,
                    'wo_date': _normalize_smart_date(ocr_res.get('date')),
                    'activity_type': str(ocr_res.get('activity_type') or 'ออกกำลังกาย')[:60],
                    'reason': 'ตรวจพบตัวเลขเวลา/ระยะทางจาก OCR สำรอง',
                    'desc': f"ดึงอัตโนมัติจากรูป LINE (OCR สำรอง)",
                    'source': 'ocr_fallback',
                }
    except Exception as fb_err:
        logger.warning(f"LINE image OCR fallback error: {fb_err}")
    return default_no


def build_unsure_workout_confirm_flex(db_msg_id, parsed_data, sender_name=''):
    """Flex Card asking user to confirm whether an ambiguous image should be logged as a workout."""
    dur = parsed_data.get('duration_min') or 0
    dist = parsed_data.get('distance_km') or 0
    reason = parsed_data.get('reason') or 'ดูเหมือนเกี่ยวข้องกับการออกกำลังกาย'
    metric_line = f"เวลา {dur} นาที • ระยะ {dist} กม." if (dur > 0 or dist > 0) else "ยังไม่พบตัวเลขชัดเจน (จะบันทึกเริ่มต้น 30 นาที)"
    return {
        "type": "flex",
        "altText": "รูปนี้เป็นการส่งผลออกกำลังกายใช่ไหมครับ?",
        "contents": {
            "type": "bubble",
            "size": "kilo",
            "header": {
                "type": "box", "layout": "vertical", "backgroundColor": "#92400e", "paddingAll": "18px",
                "contents": [
                    _flex_pill("AI IMAGE CHECK", "#78350f", "#fde68a"),
                    {"type": "text", "text": "📸 ยืนยันรูปออกกำลังกาย", "color": "#ffffff", "weight": "bold", "size": "md", "margin": "md", "wrap": True},
                    {"type": "text", "text": f"จากคุณ {sender_name or 'สมาชิก'}", "color": "#fef3c7", "size": "xs", "margin": "xs", "wrap": True},
                ],
            },
            "body": {
                "type": "box", "layout": "vertical", "spacing": "sm", "paddingAll": "16px", "backgroundColor": "#ffffff",
                "contents": [
                    {"type": "text", "text": "AI ไม่แน่ใจว่ารูปนี้เป็นการส่งผลออกกำลังกายหรือไม่ครับ:", "wrap": True, "size": "sm", "weight": "bold", "color": "#0f172a"},
                    {"type": "text", "text": reason, "wrap": True, "size": "xs", "color": "#475569"},
                    {"type": "text", "text": metric_line, "wrap": True, "size": "xs", "color": "#1d4ed8", "margin": "xs"},
                ],
            },
            "footer": {
                "type": "box", "layout": "horizontal", "spacing": "sm", "paddingAll": "14px", "backgroundColor": "#f8fafc",
                "contents": [
                    {"type": "button", "style": "primary", "color": "#059669", "height": "sm", "adjustMode": "shrink-to-fit",
                     "action": {"type": "postback", "label": "ใช่ บันทึกเลย", "data": f"action=confirm_workout&msg_id={db_msg_id}", "displayText": "ใช่ บันทึกเข้าเว็บเลย"}},
                    {"type": "button", "style": "secondary", "height": "sm", "adjustMode": "shrink-to-fit",
                     "action": {"type": "postback", "label": "ไม่ใช่ (ข้าม)", "data": f"action=ignore_workout&msg_id={db_msg_id}", "displayText": "ไม่ใช่ครับ"}},
                ],
            },
        },
    }


_QUEUE_WAKE_EVENT = threading.Event()
_QUEUE_WORKER_STARTED = False
_QUEUE_LOCK = threading.Lock()


def start_line_image_queue_worker():
    """Start the singleton FIFO background worker for multi-image LINE batches."""
    global _QUEUE_WORKER_STARTED
    with _QUEUE_LOCK:
        if _QUEUE_WORKER_STARTED:
            return
        _QUEUE_WORKER_STARTED = True
        t = threading.Thread(target=_line_image_queue_loop, name="LineImageQueueWorker", daemon=True)
        t.start()
        logger.info("LINE Image Batch Queue Worker started.")


def enqueue_line_image_job(con, job):
    """Persist a LINE image job into MySQL tb_line_image_queue and wake the FIFO worker."""
    ensure_line_bot_tables(con)
    with con.cursor() as cur:
        cur.execute("""
            INSERT INTO tb_line_image_queue
                (batch_key, line_message_id, db_msg_id, source_type, group_id, line_user_id, target_id,
                 sender_name, sender_pic, linked_mem_user, is_verified, image_path,
                 image_set_total, image_set_index, status)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'queued')
            ON DUPLICATE KEY UPDATE status = status
        """, (
            job['batch_key'][:120],
            job['line_message_id'][:80],
            job.get('db_msg_id'),
            job.get('source_type', 'group')[:20],
            job.get('group_id', '')[:100],
            job.get('line_user_id', '')[:100],
            job.get('target_id', '')[:100],
            job.get('sender_name', '')[:160],
            job.get('sender_pic', '')[:500],
            job.get('linked_mem_user'),
            1 if job.get('is_verified') else 0,
            job.get('image_path'),
            int(job.get('image_set_total') or 1),
            int(job.get('image_set_index') or 1),
        ))
    con.commit()
    start_line_image_queue_worker()
    _QUEUE_WAKE_EVENT.set()


_IMAGE_BATCH_REPLY_TOKENS = {}
_IMAGE_BATCH_REPLY_LOCK = threading.Lock()


def _send_line_loading_animation(token, chat_id, seconds=25):
    """Trigger LINE's FREE native 1:1 chat loading animation without consuming reply_token or push quota."""
    if not token or not chat_id or not str(chat_id).startswith('U'):
        return
    try:
        secs = max(5, min(60, int(seconds or 25)))
        # Round to nearest multiple of 5 as required by LINE Loading Animation API
        secs = max(5, min(60, ((secs + 4) // 5) * 5))
        requests.post(
            f"{LINE_API_BASE}/chat/loading/start",
            headers={'Authorization': f'Bearer {token}', 'Content-Type': 'application/json'},
            json={'chatId': str(chat_id), 'loadingSeconds': secs},
            timeout=3,
        )
    except Exception:
        pass


def _remember_batch_reply_token(batch_key, reply_token):
    if not batch_key or not reply_token:
        return
    now = time.time()
    with _IMAGE_BATCH_REPLY_LOCK:
        # Prune expired tokens (>90s)
        stale = [k for k, (_, ts) in _IMAGE_BATCH_REPLY_TOKENS.items() if now - ts > 90]
        for k in stale:
            _IMAGE_BATCH_REPLY_TOKENS.pop(k, None)
        _IMAGE_BATCH_REPLY_TOKENS[batch_key] = (reply_token, now)


def _pop_batch_reply_token(batch_key):
    with _IMAGE_BATCH_REPLY_LOCK:
        item = _IMAGE_BATCH_REPLY_TOKENS.pop(batch_key, None)
    if not item:
        return None
    rtok, ts = item
    if (time.time() - ts) > 52:
        return None
    return rtok


def _process_one_image_batch(con, batch_key):
    """Process all queued images belonging to batch_key sequentially and send ONE consolidated reply."""
    from app.services.line_rich_menu import build_quick_reply, build_verify_flex

    cfg = get_line_bot_config(con) or {}
    token = (cfg.get('channel_access_token') or '').strip()
    auto_reply = bool(int(cfg.get('auto_reply_enabled') or 0))
    auto_ingest = bool(int(cfg.get('auto_ingest_workout') or 0))

    # Fetch all queued items in this batch in send order
    with con.cursor() as cur:
        cur.execute("""
            SELECT * FROM tb_line_image_queue
            WHERE batch_key = %s AND status = 'queued'
            ORDER BY image_set_index ASC, id ASC
        """, (batch_key,))
        jobs = cur.fetchall() or []
        if not jobs:
            return
        ids = [int(j['id']) for j in jobs]
        cur.execute(
            f"UPDATE tb_line_image_queue SET status = 'processing' WHERE id IN ({','.join(['%s']*len(ids))})",
            ids,
        )
    con.commit()

    first_job = jobs[0]
    target_id = first_job.get('target_id') or first_job.get('group_id') or first_job.get('line_user_id') or ''
    user_id = first_job.get('line_user_id') or ''
    src_type = first_job.get('source_type') or 'user'
    sender_name = first_job.get('sender_name') or ''
    sender_pic = first_job.get('sender_pic') or ''
    linked_mem, is_verified = _get_member_link_status(con, user_id)

    from app.services.line_media_studio import (
        get_user_upload_mode,
        clear_user_upload_mode,
        process_line_food_image,
        process_line_health_image,
        process_line_transformation_image,
    )
    active_mode, mode_meta = get_user_upload_mode(con, user_id)

    saved_results = []
    unsure_items = []
    unverified_hits = []
    special_flex_msgs = []
    special_err_msgs = []
    ignored_count = 0

    for idx, job in enumerate(jobs):
        jid = int(job['id'])
        db_msg_id = job.get('db_msg_id')
        msg_id = job.get('line_message_id')
        img_path = job.get('image_path')
        verdict = 'no'
        ingest_status = 'ignored'
        ingested_wo_id = None
        parsed_data = None

        try:
            if not img_path and token and msg_id:
                img_path = download_line_image(token, msg_id)

            if img_path and active_mode in ('food', 'health', 'face', 'body'):
                abs_img = os.path.join(PROJECT_ROOT, img_path)
                if not (linked_mem and is_verified):
                    verdict = active_mode
                    unverified_hits.append({'mode': active_mode})
                elif active_mode == 'food':
                    verdict = 'food'
                    meal_rec, food_flex, f_err = process_line_food_image(
                        con, linked_mem, abs_img, text_hint=str(mode_meta.get('hint') or '')
                    )
                    if food_flex:
                        ingest_status = 'food_logged'
                        parsed_data = meal_rec
                        special_flex_msgs.append(food_flex)
                    else:
                        ingest_status = 'error'
                        special_err_msgs.append(f"❌ วิเคราะห์อาหารไม่สำเร็จ: {f_err}")
                elif active_mode == 'health':
                    verdict = 'health'
                    h_rec, h_flex, h_err = process_line_health_image(con, linked_mem, abs_img)
                    if h_flex:
                        ingest_status = 'health_saved'
                        parsed_data = h_rec
                        special_flex_msgs.append(h_flex)
                    else:
                        ingest_status = 'error'
                        special_err_msgs.append(f"❌ สแกนผลสุขภาพไม่สำเร็จ: {h_err}")
                else:
                    verdict = active_mode
                    entry_rec, tf_flex, tf_err = process_line_transformation_image(
                        con, linked_mem, abs_img,
                        studio_mode=active_mode,
                        photo_date_str=mode_meta.get('photo_date'),
                        note_text=str(mode_meta.get('note') or ''),
                    )
                    if tf_flex:
                        ingest_status = f"{active_mode}_saved"
                        parsed_data = entry_rec
                        special_flex_msgs.append(tf_flex)
                    else:
                        ingest_status = 'error'
                        special_err_msgs.append(f"❌ บันทึกรูปไม่สำเร็จ: {tf_err}")

            elif img_path and auto_ingest:
                abs_img = os.path.join(PROJECT_ROOT, img_path)
                triage = classify_and_extract_line_workout_image(con, abs_img)
                verdict = triage.get('verdict', 'no')
                parsed_data = triage

                if verdict == 'yes':
                    ingest_status = 'parsed'
                    if linked_mem and is_verified:
                        ing_res = ingest_workout_from_line_detailed(con, linked_mem, parsed_data, image_path=img_path)
                        if ing_res:
                            ingested_wo_id = ing_res['wo_id']
                            ingest_status = 'ingested'
                            saved_results.append((ing_res, parsed_data))
                    else:
                        unverified_hits.append(parsed_data)
                elif verdict == 'unsure':
                    # Unreadable / ambiguous photo: silently skip without sending feedback spam
                    ingest_status = 'ignored'
                    ignored_count += 1
                elif verdict == 'no' and triage.get('is_food') and src_type == 'user' and linked_mem and is_verified:
                    # Seamless 1-on-1 DM Auto-Food Detection!
                    verdict = 'food'
                    meal_rec, food_flex, f_err = process_line_food_image(con, linked_mem, abs_img)
                    if food_flex:
                        ingest_status = 'food_logged'
                        parsed_data = meal_rec
                        special_flex_msgs.append(food_flex)
                    else:
                        ingest_status = 'ignored'
                        ignored_count += 1
                else:
                    ingest_status = 'ignored'
                    ignored_count += 1
                    if src_type == 'user' and triage.get('rate_limited'):
                        special_err_msgs.append("⏳ ตอนนี้ระบบ AI มีผู้ใช้งานหนาแน่นชั่วคราวและรูปนี้อ่านตัวเลขอัตโนมัติไม่ชัด กรุณาลองส่งใหม่อีกครั้ง หรือพิมพ์เวลา/ระยะทางคู่กับรูปได้เลยครับ")

            with con.cursor() as cur:
                if db_msg_id:
                    cur.execute("""
                        UPDATE tb_line_group_messages
                        SET image_path = COALESCE(%s, image_path),
                            ai_parsed_json = %s,
                            ingested_workout_id = %s,
                            ingest_status = %s,
                            linked_mem_user = COALESCE(%s, linked_mem_user)
                        WHERE id = %s
                    """, (
                        img_path,
                        json.dumps(parsed_data, ensure_ascii=False) if parsed_data else None,
                        ingested_wo_id,
                        ingest_status,
                        linked_mem,
                        db_msg_id,
                    ))
                cur.execute("""
                    UPDATE tb_line_image_queue
                    SET status = 'done', image_path = COALESCE(%s, image_path),
                        result_verdict = %s, processed_at = NOW()
                    WHERE id = %s
                """, (img_path, verdict[:20], jid))
            con.commit()
        except Exception as e:
            logger.error(f"Queue job #{jid} failed: {e}")
            if active_mode in ('food', 'health', 'face', 'body'):
                mode_lbl = {'food': 'อาหาร', 'health': 'ผลสุขภาพ', 'face': 'Face Studio', 'body': 'Body Studio'}.get(active_mode, active_mode)
                special_err_msgs.append(f"❌ ประมวลผลภาพ{mode_lbl}ไม่สำเร็จชั่วคราว กรุณาลองส่งใหม่อีกครั้งครับ")
            try:
                with con.cursor() as cur:
                    cur.execute(
                        "UPDATE tb_line_image_queue SET status = 'failed', error_text = %s, processed_at = NOW() WHERE id = %s",
                        (str(e)[:280], jid)
                    )
                con.commit()
            except Exception:
                pass

        # Gentle pacing between Vision LLM calls in multi-photo batches to avoid API 429
        if idx < len(jobs) - 1:
            time.sleep(1.5)

    # Clear one-shot upload mode after batch completes (cards include 1-tap button to upload more)
    if active_mode in ('food', 'health', 'face', 'body'):
        try:
            clear_user_upload_mode(con, user_id)
        except Exception:
            pass

    if saved_results and linked_mem:
        try:
            from app.services.line_power_features import check_and_send_milestone_hype
            check_and_send_milestone_hype(con, linked_mem)
        except Exception:
            pass

    # Send ONE clean consolidated response (stay 100% silent if all images were non-workout!)
    if not auto_reply or not target_id:
        return

    out_msgs = []
    if special_flex_msgs:
        out_msgs.extend(special_flex_msgs[:4])
    if special_err_msgs and len(out_msgs) < 5:
        out_msgs.append({'type': 'text', 'text': "\n".join(special_err_msgs[:3])})

    if saved_results:
        if len(saved_results) == 1:
            out_msgs.append(_build_workout_feedback_flex(saved_results[0][0], sender_name or linked_mem, saved_results[0][1]))
        else:
            lines = [f"✅ บันทึกผลออกกำลังกายให้คุณ {sender_name or linked_mem} แล้ว {len(saved_results)} รายการ:"]
            any_same_day = False
            for i, (r, p) in enumerate(saved_results, 1):
                act = p.get('activity_type') or 'ออกกำลังกาย'
                tag = "อนุมัติแล้ว" if r.get('wo_checking') == 1 else "รอตรวจ"
                lines.append(f"{i}. #{r['wo_id']} {act} ({r['wo_date']}) • {r['wo_time']} น. • {r['wo_dist']} กม. [{tag}]")
                if r.get('already_had_today'):
                    any_same_day = True
            if any_same_day or len(saved_results) > 1:
                lines.append("ℹ️ ระบบนับคะแนนสูงสุดไม่เกิน 1 แต้ม/วัน และสะสมเวลา/ระยะทางเพิ่มให้ครบทุกรายการครับ")
            out_msgs.append({'type': 'text', 'text': "\n".join(lines)})

    elif unverified_hits:
        code = create_verify_code(con, user_id, sender_name, sender_pic)
        verify_url = f"https://dreamteam.nutthawut.dev/line_verify?code={code}"
        hit_label = "ภาพที่ส่งเข้ามา" if active_mode in ('food', 'health', 'face', 'body') else f"ผลออกกำลังกาย {len(unverified_hits)} รูป"
        out_msgs.append({'type': 'text', 'text': f"📸 AI ตรวจพบ{hit_label}ครับ กรุณายืนยันตัวตน 1 คลิกเพื่อให้บอทบันทึกลงบัญชีของคุณให้อัตโนมัติ 👇"})
        out_msgs.append(build_verify_flex(verify_url, code))

    if out_msgs:
        qr_ctx = (
            'meals' if active_mode == 'food' else
            ('health' if active_mode == 'health' else
             ('studio' if active_mode in ('face', 'body') else 'default'))
        )
        qr_payload = build_contextual_quick_reply(qr_ctx, is_verified)
        # Prefer FREE unlimited reply_token first; fall back to push_messages only if token expired/missing
        rtok = _pop_batch_reply_token(batch_key)
        replied_ok = False
        if rtok:
            r_status, _ = reply_messages(
                rtok, out_msgs, quick_reply=qr_payload,
                event_type='queue_batch_reply', target_id=target_id, con=con,
            )
            replied_ok = (r_status == 200)
        if not replied_ok:
            p_status, _ = push_messages(target_id, out_msgs, quick_reply=qr_payload, event_type='queue_batch_reply', con=con)
            if p_status != 200 and linked_mem:
                try:
                    from app.services.web_push import send_browser_push_async
                    first_m = out_msgs[0]
                    fb_txt = (first_m.get('altText') or first_m.get('text') or 'บันทึกข้อมูลจาก LINE สำเร็จแล้ว')[:220]
                    send_browser_push_async(
                        title='✅ บันทึกข้อมูลจาก LINE สำเร็จ',
                        body=fb_txt,
                        target_url='/dashboard',
                        target_users=[linked_mem],
                        created_by='LINE_Feedback_Fallback',
                    )
                except Exception:
                    pass


def _line_image_queue_loop():
    """FIFO worker loop: refreshes MySQL snapshot each tick, debounces multi-photo bursts (~2.2s), and recovers stuck jobs."""
    while True:
        _QUEUE_WAKE_EVENT.wait(timeout=10.0)
        _QUEUE_WAKE_EVENT.clear()
        con = None
        try:
            con = get_db_connection()
            if not con:
                continue
            ensure_line_bot_tables(con)

            # Recover any jobs stuck in 'processing' after an unexpected server restart
            with con.cursor() as cur:
                cur.execute("""
                    UPDATE tb_line_image_queue
                    SET status = 'queued'
                    WHERE status = 'processing' AND created_at < DATE_SUB(NOW(), INTERVAL 3 MINUTE)
                """)
            con.commit()

            while True:
                # Commit first to break MySQL REPEATABLE READ snapshot so freshly arrived photos are visible!
                con.commit()
                with con.cursor() as cur:
                    cur.execute("""
                        SELECT batch_key,
                               COUNT(*) AS cnt,
                               MAX(image_set_total) AS expected_total,
                               TIMESTAMPDIFF(SECOND, MAX(created_at), NOW()) AS idle_sec
                        FROM tb_line_image_queue
                        WHERE status = 'queued'
                        GROUP BY batch_key
                        ORDER BY MIN(id) ASC
                        LIMIT 1
                    """)
                    row = cur.fetchone()
                if not row:
                    break
                cnt = int(row.get('cnt') or 0)
                exp = int(row.get('expected_total') or 1)
                idle_sec = int(row.get('idle_sec') or 0)
                if exp > 1 and cnt < exp and idle_sec < 4:
                    time.sleep(1.2)
                    continue
                if exp == 1 and idle_sec < 1:
                    time.sleep(0.6)
                    continue
                _process_one_image_batch(con, row['batch_key'])
        except Exception as e:
            logger.error(f"_line_image_queue_loop error: {e}")
        finally:
            if con:
                close_db_connection(con)


def handle_webhook_events(events):
    """Process incoming LINE Messaging API webhook events, save to MySQL, auto-ingest workouts, and reply with Rich Flex/AI."""
    from app.services.line_rich_menu import (
        build_quick_reply,
        build_verify_flex,
        build_workout_prompt_flex,
        build_help_carousel_flex,
    )

    con = None
    processed = 0
    try:
        con = get_db_connection()
        if not con:
            return 0
        ensure_line_bot_tables(con)
        cfg = get_line_bot_config(con) or {}
        if not int(cfg.get('bot_enabled') or 0):
            return 0
        token = (cfg.get('channel_access_token') or '').strip()
        auto_reply = bool(int(cfg.get('auto_reply_enabled') or 0))
        auto_ingest = bool(int(cfg.get('auto_ingest_workout') or 0))

        for ev in (events or []):
            processed += 1
            ev_type = ev.get('type')
            source = ev.get('source') or {}
            src_type = source.get('type') or 'user'
            group_id = source.get('groupId') or source.get('roomId') or ''
            user_id = source.get('userId') or ''
            reply_token = ev.get('replyToken') or ''

            # Auto-capture target group_id on join or first group message!
            if group_id and not (cfg.get('target_group_id') or '').strip():
                g_name = fetch_line_group_summary(token, group_id) or 'Dream Team'
                with con.cursor() as cur:
                    cur.execute(
                        "UPDATE tb_line_bot_config SET target_group_id = %s, target_group_name = %s WHERE id = 1",
                        (group_id, g_name[:160])
                    )
                con.commit()
                cfg['target_group_id'] = group_id
                cfg['target_group_name'] = g_name

            if ev_type == 'join':
                if auto_reply and reply_token:
                    welcome_msgs = [
                        {
                            'type': 'text',
                            'text': (
                                "สวัสดีครับสมาชิก Dream Team! 🤖🏃‍♂️\n"
                                "บอทพร้อมแจ้งเตือนการออกกำลังกาย, รายงานทีม, วันเกิด และช่วยดึงข้อมูลเข้าเว็บแล้วครับ\n"
                                "สมาชิกทุกคนสามารถพิมพ์ #ยืนยันตัวตน เพื่อเชื่อมบัญชี LINE กับเว็บก่อนเริ่มใช้งานได้เลยครับ 🔐"
                            ),
                        },
                        build_help_carousel_flex(),
                    ]
                    reply_messages(
                        reply_token,
                        welcome_msgs,
                        quick_reply=build_contextual_quick_reply('menu', False),
                        event_type='bot_join',
                        target_id=group_id or user_id,
                        con=con,
                    )
                continue

            if ev_type == 'follow':
                if auto_reply and reply_token:
                    sender_name, sender_pic = fetch_line_profile(token, user_id)
                    _resolve_linked_member(con, user_id, sender_name)
                    code = create_verify_code(con, user_id, sender_name, sender_pic)
                    verify_url = f"https://dreamteam.nutthawut.dev/line_verify?code={code}"
                    reply_messages(
                        reply_token,
                        [
                            {
                                'type': 'text',
                                'text': (
                                    f"ยินดีต้อนรับคุณ {sender_name or 'สมาชิก'} สู่ Dream Team Bot! 🤖🏃‍♂️\n"
                                    "ก่อนเริ่มใช้งาน กรุณากดยืนยันตัวตนเชื่อมบัญชี LINE กับเว็บ Dream Team ด้านล่างก่อนนะครับ (1 คลิกเสร็จเลย)"
                                ),
                            },
                            build_verify_flex(verify_url, code),
                        ],
                        quick_reply=build_contextual_quick_reply('menu', False),
                        event_type='bot_follow',
                        target_id=user_id,
                        con=con,
                    )
                continue

            if ev_type == 'postback':
                import urllib.parse
                pb_data = (ev.get('postback') or {}).get('data') or ''
                qs = urllib.parse.parse_qs(pb_data)
                pb_action = (qs.get('action') or [''])[0]
                pb_msg_id = (qs.get('msg_id') or ['0'])[0]
                pb_wo_id = (qs.get('wo_id') or ['0'])[0]

                if pb_action == 'pledge_daily':
                    sender_name, _ = fetch_line_profile(token, user_id, group_id if src_type == 'group' else None)
                    linked_mem, is_verified = _get_member_link_status(con, user_id)
                    who = sender_name or linked_mem or 'สมาชิก Dream Team'
                    today_str = date.today().isoformat()
                    pledge_cnt = 1
                    try:
                        from app.services.line_power_features import ensure_proactive_table
                        ensure_proactive_table(con)
                        akey = f"pledge_daily:{today_str}:{user_id}"
                        with con.cursor() as cur:
                            cur.execute(
                                "INSERT IGNORE INTO tb_line_proactive_logs (alert_key, line_user_id, alert_type) VALUES (%s, %s, 'pledge_daily')",
                                (akey[:120], (user_id or who)[:100]),
                            )
                            con.commit()
                            cur.execute(
                                "SELECT COUNT(*) AS cnt FROM tb_line_proactive_logs WHERE alert_type = 'pledge_daily' AND alert_key LIKE %s",
                                (f"pledge_daily:{today_str}:%",),
                            )
                            pledge_cnt = max(1, int((cur.fetchone() or {}).get('cnt') or 1))
                    except Exception:
                        pass
                    if auto_reply and reply_token:
                        reply_messages(
                            reply_token,
                            [{
                                'type': 'text',
                                'text': (
                                    f"✋ คุณ {who} ลงชื่อสัญญาต่อหน้า คุณ Adul แล้วว่าจะส่งผลออกกำลังกายทุกวัน! 💪🔥\n"
                                    f"👥 รวมพลังใจทีมวันนี้: {pledge_cnt} คน\n"
                                    "(เพื่อนๆ กดปุ่ม 'ฉันสัญญาจะส่งทุกวัน!' บนการ์ดด้านบนร่วมลงชื่อได้เลยครับ!)"
                                ),
                            }],
                            quick_reply=build_contextual_quick_reply('default', is_verified),
                            event_type='postback_pledge',
                            target_id=group_id or user_id,
                            con=con,
                        )
                    continue

                if pb_wo_id.isdigit() and pb_action in ('admin_approve_wo', 'admin_reject_wo'):
                    linked_mem, is_verified = _get_member_link_status(con, user_id)
                    if linked_mem and is_verified:
                        from app.services.line_power_features import handle_admin_approval_postback
                        res_txt = handle_admin_approval_postback(con, linked_mem, int(pb_wo_id), approve=(pb_action == 'admin_approve_wo'))
                    else:
                        res_txt = 'กรุณายืนยันตัวตนบนเว็บก่อนใช้งานสิทธิ์แอดมินครับ 🔐'
                    if auto_reply and reply_token:
                        reply_messages(reply_token, [{'type': 'text', 'text': res_txt}], quick_reply=build_contextual_quick_reply('admin', is_verified), event_type='postback_admin', target_id=group_id or user_id, con=con)
                    continue

                if pb_msg_id.isdigit() and pb_action in ('confirm_workout', 'ignore_workout'):
                    sender_name, sender_pic = fetch_line_profile(token, user_id, group_id if src_type == 'group' else None)
                    linked_mem, is_verified = _get_member_link_status(con, user_id)
                    if pb_action == 'ignore_workout':
                        with con.cursor() as cur:
                            cur.execute("UPDATE tb_line_group_messages SET ingest_status = 'ignored' WHERE id = %s", (int(pb_msg_id),))
                        con.commit()
                        if auto_reply and reply_token:
                            reply_messages(reply_token, [{'type': 'text', 'text': 'รับทราบครับ ข้ามรูปนี้ให้แล้ว 👌'}], quick_reply=build_contextual_quick_reply('default', is_verified), event_type='postback_ignore', target_id=group_id or user_id, con=con)
                    elif pb_action == 'confirm_workout':
                        with con.cursor() as cur:
                            cur.execute("SELECT * FROM tb_line_group_messages WHERE id = %s LIMIT 1", (int(pb_msg_id),))
                            mrow = cur.fetchone()
                        if mrow and mrow.get('ingest_status') == 'ingested':
                            if auto_reply and reply_token:
                                reply_messages(reply_token, [{'type': 'text', 'text': f"รูปนี้บันทึกเข้าเว็บไปแล้วครับ (#{mrow.get('ingested_workout_id')})"}], quick_reply=build_contextual_quick_reply('default', is_verified), event_type='postback_dup', target_id=group_id or user_id, con=con)
                        elif not (linked_mem and is_verified):
                            code = create_verify_code(con, user_id, sender_name, sender_pic)
                            if auto_reply and reply_token:
                                reply_messages(reply_token, [
                                    {'type': 'text', 'text': 'กรุณายืนยันตัวตน 1 คลิกก่อน เพื่อให้บอทบันทึกเข้าบัญชีของคุณครับ 🔐'},
                                    build_verify_flex(f"https://dreamteam.nutthawut.dev/line_verify?code={code}", code),
                                ], quick_reply=build_contextual_quick_reply('menu', False), event_type='postback_verify', target_id=group_id or user_id, con=con)
                        elif mrow:
                            pdata = {}
                            if mrow.get('ai_parsed_json'):
                                try:
                                    pdata = json.loads(mrow['ai_parsed_json'])
                                except Exception:
                                    pdata = {}
                            if _safe_float(pdata.get('duration_min'), 0.0) < 5:
                                pdata['duration_min'] = 30.0
                            ing_res = ingest_workout_from_line_detailed(con, linked_mem, pdata, image_path=mrow.get('image_path'))
                            wo_id = ing_res['wo_id'] if ing_res else None
                            with con.cursor() as cur:
                                cur.execute(
                                    "UPDATE tb_line_group_messages SET ingested_workout_id = %s, ingest_status = 'ingested', linked_mem_user = %s WHERE id = %s",
                                    (wo_id, linked_mem, int(pb_msg_id))
                                )
                            con.commit()
                            if auto_reply and reply_token and ing_res:
                                reply_messages(reply_token, [{
                                    'type': 'text',
                                    'text': _format_ingest_reply(ing_res, sender_name or linked_mem, pdata),
                                }], quick_reply=build_contextual_quick_reply('badges', True), event_type='postback_confirm', target_id=group_id or user_id, con=con)
                continue

            if ev_type != 'message':
                continue

            msg = ev.get('message') or {}
            msg_id = str(msg.get('id') or f"evt_{uuid.uuid4().hex[:12]}")
            msg_type = msg.get('type') or 'text'
            text = (msg.get('text') or '').strip() if msg_type == 'text' else ''

            sender_name, sender_pic = fetch_line_profile(token, user_id, group_id if src_type == 'group' else None)
            linked_mem = _resolve_linked_member(con, user_id, sender_name)
            _, is_verified = _get_member_link_status(con, user_id)

            if user_id and sender_pic:
                try:
                    with con.cursor() as cur:
                        cur.execute("UPDATE tb_line_member_links SET picture_url = %s WHERE line_user_id = %s", (sender_pic[:500], user_id))
                    con.commit()
                except Exception:
                    pass

            image_path = None
            parsed_data = None
            ingested_wo_id = None
            ingest_status = 'none'
            out_messages = []
            reply_qr_ctx = 'default'

            if msg_type == 'text' and text:
                is_help_cmd = bool(re.match(r'^#(?:ช่วย|help|คำสั่ง|เมนู)$', text, re.IGNORECASE))
                is_verify_cmd = bool(re.match(r'^#(?:ยืนยันตัวตน|verify)$', text, re.IGNORECASE))
                is_bot_interaction = (
                    src_type == 'user'
                    or text.startswith('#')
                    or bool(re.match(r'^(?:@?Dream\s*Team\s*Bot|บอท|โค้ช|ai)\b', text, re.IGNORECASE))
                )

                # Enforce Web Account Verification for any unverified user interacting with the bot
                if not (linked_mem and is_verified) and is_bot_interaction and not is_help_cmd:
                    reply_qr_ctx = 'menu'
                    code = create_verify_code(con, user_id, sender_name, sender_pic)
                    verify_url = f"https://dreamteam.nutthawut.dev/line_verify?code={code}"
                    if is_verify_cmd:
                        out_messages = [build_verify_flex(verify_url, code)]
                    else:
                        out_messages = [
                            {
                                'type': 'text',
                                'text': (
                                    f"สวัสดีครับคุณ {sender_name or 'สมาชิก'} 🔐\n"
                                    "กรุณายืนยันตัวตนเชื่อมต่อบัญชี LINE กับเว็บ Dream Team ก่อนเริ่มใช้งานบอทนะครับ (กดปุ่มด้านล่าง 1 คลิกเสร็จเลย)"
                                ),
                            },
                            build_verify_flex(verify_url, code),
                        ]

                elif is_help_cmd:
                    reply_qr_ctx = 'menu'
                    out_messages = [build_help_carousel_flex()]

                elif re.match(r'^#(?:วิธีลงข้อมูล|ส่งข้อมูล)$', text, re.IGNORECASE):
                    reply_qr_ctx = 'menu'
                    out_messages = [build_workout_prompt_flex()]

                elif is_verify_cmd:
                    reply_qr_ctx = 'menu'
                    out_messages = [{
                        'type': 'text',
                        'text': f"✅ บัญชี LINE ของคุณยืนยันตัวตนเชื่อมต่อกับสมาชิก @{linked_mem} เรียบร้อยแล้วครับ พร้อมใช้งานเต็มรูปแบบได้เลย! 💪",
                    }]

                elif re.match(r'^#(?:คุยกับAI|คุย|ai)$', text, re.IGNORECASE):
                    reply_qr_ctx = 'default'
                    out_messages = [{
                        'type': 'text',
                        'text': (
                            f"ว่าไงครับคุณ {sender_name or 'เพื่อนร่วมทีม'}! 😄🤖\n"
                            "ชวนคุยเล่น ปรึกษาแผนวิ่ง/ลดไขมัน หรือถามสถิติตัวเองได้เลย เช่น:\n"
                            "• \"ปีนี้ฉันวิ่งไปกี่กม.แล้ว?\"\n"
                            "• \"วันนี้เดินไปกี่ก้าว น้ำหนักล่าสุดเท่าไหร่?\"\n"
                            "• \"เย็นนี้กินอะไรดีช่วยลดไขมัน?\"\n"
                            "(ในกลุ่มให้พิมพ์ #ถาม ... หรือขึ้นต้นว่า 'บอท ...' นะครับ)"
                        )
                    }]

                elif re.match(r'^#(?:7วันง้อบอส|ภารกิจ7วัน|กู้ศรัทธา|ง้อบอสai|7days)$', text, re.IGNORECASE):
                    reply_qr_ctx = 'default'
                    out_messages = [_build_7day_redemption_flex(con, linked_mem, sender_name)]

                elif re.match(r'^#(?:ง้อบอส|ง้อ|ง้ออดุล|ง้อคุณอดุล|ขอโทษบอส|สัญญา|ปฏิญาณ)(?:\s+(.+))?$', text, re.IGNORECASE):
                    reply_qr_ctx = 'default'
                    m_ap = re.match(r'^#(?:ง้อบอส|ง้อ|ง้ออดุล|ง้อคุณอดุล|ขอโทษบอส|สัญญา|ปฏิญาณ)(?:\s+(.+))?$', text, re.IGNORECASE)
                    custom_note = (m_ap.group(1) or '').strip() if m_ap else ''
                    out_messages = [_build_boss_apology_flex(con, sender_name or linked_mem, custom_note)]

                elif re.match(r'^#(?:อวยหน่อย|อวย|ขอตังค์|ขอเงิน|อวยหัวหน้า|อวยadul)(?:\s+(.+))?$', text, re.IGNORECASE):
                    reply_qr_ctx = 'default'
                    m_pr = re.match(r'^#(?:อวยหน่อย|อวย|ขอตังค์|ขอเงิน|อวยหัวหน้า|อวยadul)(?:\s+(.+))?$', text, re.IGNORECASE)
                    custom_reason = (m_pr.group(1) or '').strip() if m_pr else ''
                    out_messages = [_build_praise_adul_flex(sender_name or linked_mem, custom_reason)]

                elif re.match(r'^#(?:สรุป|stats|report)$', text, re.IGNORECASE):
                    reply_qr_ctx = 'summary'
                    out_messages = [build_team_summary_flex(con, linked_mem if is_verified else None)]

                elif re.match(r'^#(?:รายงานpdf|pdf|reportpdf)(?:\s+(\d{4}))?$', text, re.IGNORECASE):
                    reply_qr_ctx = 'summary'
                    m_pdf = re.match(r'^#(?:รายงานpdf|pdf|reportpdf)(?:\s+(\d{4}))?$', text, re.IGNORECASE)
                    req_yr = int(m_pdf.group(1)) if (m_pdf and m_pdf.group(1)) else datetime.now().year
                    out_messages = [{'type': 'text', 'text': f"📄 กำลังสร้างรายงาน Executive PDF ปี {req_yr} สักครู่นะครับ เดี๋ยวส่งไฟล์ให้ทันที..."}]
                    try:
                        from flask import current_app
                        app_obj = current_app._get_current_object()
                        dest_id = group_id or user_id
                        def _bg_pdf():
                            from app.services.line_pdf_report import send_pdf_report_to_line
                            send_pdf_report_to_line(app_obj, year_report=req_yr, target_id=dest_id, trigger='chat_cmd')
                        threading.Thread(target=_bg_pdf, daemon=True).start()
                    except Exception as _pe:
                        logger.warning(f"Chat PDF command spawn error: {_pe}")

                elif re.match(r'^#(?:สถิติฉัน|me|my)$', text, re.IGNORECASE):
                    reply_qr_ctx = 'badges'
                    out_messages = [build_personal_stats_flex(con, linked_mem)]

                elif re.match(r'^#(?:สุขภาพ|health|body|น้ำหนัก)$', text, re.IGNORECASE):
                    reply_qr_ctx = 'health'
                    out_messages = [build_health_dashboard_flex(con, linked_mem)]

                elif re.match(r'^#(?:โภชนาการ|แคลอรี|อาหาร|nutrition|macro|tdee)$', text, re.IGNORECASE):
                    reply_qr_ctx = 'meals'
                    out_messages = [build_nutrition_plan_flex(con, linked_mem)]

                elif re.match(r'^#(?:ส่งอาหาร|วิเคราะห์อาหาร|สแกนอาหาร|food)(?:\s+(.+))?$', text, re.IGNORECASE):
                    reply_qr_ctx = 'meals'
                    from app.services.line_media_studio import set_user_upload_mode, build_mode_prompt_flex
                    m_fd = re.match(r'^#(?:ส่งอาหาร|วิเคราะห์อาหาร|สแกนอาหาร|food)(?:\s+(.+))?$', text, re.IGNORECASE)
                    hint = (m_fd.group(1) or '').strip() if m_fd else ''
                    set_user_upload_mode(con, user_id, 'food', meta={'hint': hint})
                    out_messages = [build_mode_prompt_flex('food', {'hint': hint})]

                elif re.match(r'^#(?:ส่งหน้า|face)(?:\s+(\d{4}-\d{2}-\d{2}))?$', text, re.IGNORECASE):
                    reply_qr_ctx = 'studio'
                    from app.services.line_media_studio import set_user_upload_mode, build_mode_prompt_flex
                    m_fc = re.match(r'^#(?:ส่งหน้า|face)(?:\s+(\d{4}-\d{2}-\d{2}))?$', text, re.IGNORECASE)
                    p_dt = (m_fc.group(1) or date.today().isoformat()) if m_fc else date.today().isoformat()
                    set_user_upload_mode(con, user_id, 'face', meta={'photo_date': p_dt})
                    out_messages = [build_mode_prompt_flex('face', {'photo_date': p_dt})]

                elif re.match(r'^#(?:ส่งหุ่น|ส่งบอดี้|body)(?:\s+(\d{4}-\d{2}-\d{2}))?$', text, re.IGNORECASE):
                    reply_qr_ctx = 'studio'
                    from app.services.line_media_studio import set_user_upload_mode, build_mode_prompt_flex
                    m_bd = re.match(r'^#(?:ส่งหุ่น|ส่งบอดี้|body)(?:\s+(\d{4}-\d{2}-\d{2}))?$', text, re.IGNORECASE)
                    p_dt = (m_bd.group(1) or date.today().isoformat()) if m_bd else date.today().isoformat()
                    set_user_upload_mode(con, user_id, 'body', meta={'photo_date': p_dt})
                    out_messages = [build_mode_prompt_flex('body', {'photo_date': p_dt})]

                elif re.match(r'^#(?:ส่งสุขภาพ|สแกนสุขภาพ|healthscan)$', text, re.IGNORECASE):
                    reply_qr_ctx = 'health'
                    from app.services.line_media_studio import set_user_upload_mode, build_mode_prompt_flex
                    set_user_upload_mode(con, user_id, 'health', meta={})
                    out_messages = [build_mode_prompt_flex('health')]

                elif re.match(r'^#(?:ดื่มน้ำ|น้ำ|water)(?:\s+([\d,]+))?$', text, re.IGNORECASE):
                    reply_qr_ctx = 'water'
                    from app.services.line_power_features import log_water_and_build_flex
                    m_wt = re.match(r'^#(?:ดื่มน้ำ|น้ำ|water)(?:\s+([\d,]+))?$', text, re.IGNORECASE)
                    add_ml = int(re.sub(r'\D', '', m_wt.group(1)) or '0') if (m_wt and m_wt.group(1)) else 0
                    out_messages = [log_water_and_build_flex(con, linked_mem, add_ml=add_ml)]

                elif re.match(r'^#(?:มื้อวันนี้|กินอะไรไป|todaymeals|meals)$', text, re.IGNORECASE):
                    reply_qr_ctx = 'meals'
                    from app.services.line_power_features import build_today_meals_flex
                    out_messages = [build_today_meals_flex(con, linked_mem)]

                elif re.match(r'^#(?:เทียบหน้า|beforeafter|ba)$', text, re.IGNORECASE):
                    reply_qr_ctx = 'studio'
                    from app.services.line_media_studio import build_before_after_collage_flex
                    out_messages = [build_before_after_collage_flex(con, linked_mem, studio_mode='face')]

                elif re.match(r'^#(?:เทียบหุ่น|bodycompare)$', text, re.IGNORECASE):
                    reply_qr_ctx = 'studio'
                    from app.services.line_media_studio import build_before_after_collage_flex
                    out_messages = [build_before_after_collage_flex(con, linked_mem, studio_mode='body')]

                elif re.match(r'^#(?:เหรียญฉัน|เหรียญ|badges?|achievements?)$', text, re.IGNORECASE):
                    reply_qr_ctx = 'badges'
                    from app.services.line_power_features import build_achievements_flex
                    out_messages = [build_achievements_flex(con, linked_mem)]

                elif re.match(r'^#(?:ตารางซ้อม|แผนซ้อม|plan|schedule)$', text, re.IGNORECASE):
                    reply_qr_ctx = 'plan'
                    from app.services.line_power_features import build_weekly_training_plan_flex
                    out_messages = [build_weekly_training_plan_flex(con, linked_mem)]

                elif re.match(r'^#(?:รอตรวจ|pending|approve)$', text, re.IGNORECASE):
                    reply_qr_ctx = 'admin'
                    from app.services.line_power_features import build_admin_pending_carousel_flex
                    out_messages = [build_admin_pending_carousel_flex(con, linked_mem)]

                elif re.match(r'^#(?:ประกาศ|announce)\s+(.+)$', text, re.IGNORECASE | re.DOTALL):
                    reply_qr_ctx = 'admin'
                    from app.services.line_power_features import _is_admin_member, build_announcement_flex
                    if not _is_admin_member(con, linked_mem):
                        out_messages = [{'type': 'text', 'text': '⛔ คำสั่ง #ประกาศ สำหรับผู้ดูแลระบบ (Admin) เท่านั้นครับ'}]
                    else:
                        ann_txt = re.match(r'^#(?:ประกาศ|announce)\s+(.+)$', text, re.IGNORECASE | re.DOTALL).group(1).strip()
                        ann_flex = build_announcement_flex(ann_txt, author_name=sender_name or linked_mem)
                        tgt_g = (cfg.get('target_group_id') or '').strip()
                        if tgt_g:
                            code, _ = push_messages(tgt_g, [ann_flex], event_type='admin_announce', con=con)
                            if code == 200:
                                out_messages = [{'type': 'text', 'text': '📢 ส่งการ์ดประกาศเข้ากลุ่ม Dream Team เรียบร้อยแล้วครับ!'}]
                            else:
                                out_messages = [{'type': 'text', 'text': f'❌ ส่งเข้ากลุ่มไม่สำเร็จ (HTTP {code})'}]
                        else:
                            out_messages = [ann_flex]

                elif re.match(r'^#(?:ยกเลิกโหมด|ยกเลิก|cancel)$', text, re.IGNORECASE):
                    reply_qr_ctx = 'menu'
                    from app.services.line_media_studio import clear_user_upload_mode
                    clear_user_upload_mode(con, user_id)
                    out_messages = [{'type': 'text', 'text': '👌 ยกเลิกโหมดอัปโหลดพิเศษเรียบร้อยแล้วครับ กลับสู่โหมดปกติแล้ว'}]

                elif re.match(r'^#(?:ก้าวเดิน|ก้าว|steps?)$', text, re.IGNORECASE):
                    reply_qr_ctx = 'steps'
                    out_messages = [build_steps_dashboard_flex(con, linked_mem)]

                elif re.match(r'^#(?:บันทึกก้าว|ก้าว|steps?)\s+([\d,]+)$', text, re.IGNORECASE):
                    reply_qr_ctx = 'steps'
                    m_st = re.match(r'^#(?:บันทึกก้าว|ก้าว|steps?)\s+([\d,]+)$', text, re.IGNORECASE)
                    raw_n = int(re.sub(r'\D', '', m_st.group(1)) or '0')
                    st_n, st_km, st_kcal = log_steps_from_line(con, linked_mem, raw_n)
                    out_messages = [
                        {'type': 'text', 'text': f"✅ อัปเดตก้าวเดินวันนี้เรียบร้อย! {st_n:,} ก้าว (~{st_km} กม. • {st_kcal:,} kcal) 👟🔥"},
                        build_steps_dashboard_flex(con, linked_mem),
                    ]

                elif re.match(r'^#(?:ดวล|คู่แข่ง|rival|duel)$', text, re.IGNORECASE):
                    reply_qr_ctx = 'badges'
                    out_messages = [build_rival_duel_flex(con, linked_mem)]

                elif re.match(r'^#(?:ประวัติ|history|logs?)$', text, re.IGNORECASE):
                    reply_qr_ctx = 'badges'
                    out_messages = [build_workout_history_flex(con, linked_mem)]

                elif re.match(r'^#(?:ภารกิจ|สุ่มท่า|mission|challenge)$', text, re.IGNORECASE):
                    reply_qr_ctx = 'plan'
                    out_messages = [build_daily_mission_flex(sender_name or linked_mem or 'สมาชิก')]

                elif re.match(r'^#(?:วันเกิด|birthday|bd)$', text, re.IGNORECASE):
                    reply_qr_ctx = 'summary'
                    out_messages = [build_birthdays_flex(con)]

                elif re.match(r'^#(?:ถาม|ask)\s+(.+)$', text, re.IGNORECASE):
                    q = re.match(r'^#(?:ถาม|ask)\s+(.+)$', text, re.IGNORECASE).group(1).strip()
                    ans = _ask_smart_ai(con, q, user_id, linked_mem, is_verified, sender_name)
                    out_messages = [{'type': 'text', 'text': ans}]

                elif re.match(r'^(?:@?Dream\s*Team\s*Bot|บอท|โค้ช|ai)\s*[:：,]?\s*(.+)$', text, re.IGNORECASE):
                    q = re.match(r'^(?:@?Dream\s*Team\s*Bot|บอท|โค้ช|ai)\s*[:：,]?\s*(.+)$', text, re.IGNORECASE).group(1).strip()
                    ans = _ask_smart_ai(con, q, user_id, linked_mem, is_verified, sender_name)
                    out_messages = [{'type': 'text', 'text': ans}]

                else:
                    parsed_data = parse_workout_from_thai_text(text)
                    if parsed_data:
                        ingest_status = 'parsed'
                        if parsed_data.get('source') == 'command' or (auto_ingest and linked_mem and is_verified):
                            if linked_mem and is_verified:
                                ing_res = ingest_workout_from_line_detailed(con, linked_mem, parsed_data)
                                if ing_res:
                                    ingested_wo_id = ing_res['wo_id']
                                    ingest_status = 'ingested'
                                    out_messages = [_build_workout_feedback_flex(ing_res, sender_name or linked_mem, parsed_data)]
                            elif parsed_data.get('source') == 'command':
                                code = create_verify_code(con, user_id, sender_name, sender_pic)
                                out_messages = [build_verify_flex(f"https://dreamteam.nutthawut.dev/line_verify?code={code}", code)]
                    elif src_type == 'user':
                        # 1-on-1 DM: Natural Smart AI conversation & banter!
                        ans = _ask_smart_ai(con, text, user_id, linked_mem, is_verified, sender_name)
                        out_messages = [{'type': 'text', 'text': ans}]

            elif msg_type == 'audio' and src_type == 'user':
                # Voice Message -> Groq Whisper Thai Transcription -> Workout Parser or AI Coach!
                if not (linked_mem and is_verified):
                    code = create_verify_code(con, user_id, sender_name, sender_pic)
                    out_messages = [
                        {'type': 'text', 'text': '🎤 กรุณายืนยันตัวตน 1 คลิกก่อนใช้งานสั่งงานด้วยเสียงนะครับ 🔐'},
                        build_verify_flex(f"https://dreamteam.nutthawut.dev/line_verify?code={code}", code),
                    ]
                else:
                    from app.services.line_power_features import transcribe_line_audio, check_and_send_milestone_hype
                    spoken, tr_err = transcribe_line_audio(con, token, msg_id)
                    if tr_err or not spoken:
                        out_messages = [{'type': 'text', 'text': f"🎤 ขออภัย ฟังเสียงไม่ชัดครับ ({tr_err or 'ลองพูดใหม่อีกครั้ง'})"}]
                    else:
                        text = spoken
                        parsed_data = parse_workout_from_thai_text(spoken)
                        if parsed_data:
                            ing_res = ingest_workout_from_line_detailed(con, linked_mem, parsed_data)
                            if ing_res:
                                ingested_wo_id = ing_res['wo_id']
                                ingest_status = 'ingested'
                                check_and_send_milestone_hype(con, linked_mem)
                                out_messages = [
                                    {'type': 'text', 'text': f"🎤 ได้ยินว่า: \"{spoken}\"\n\n{_format_ingest_reply(ing_res, sender_name or linked_mem, parsed_data)}"}
                                ]
                        if not out_messages:
                            ans = _ask_smart_ai(con, spoken, user_id, linked_mem, is_verified, sender_name)
                            out_messages = [{'type': 'text', 'text': f"🎤 ได้ยินว่า: \"{spoken}\"\n\n{ans}"}]

            elif msg_type == 'image':
                # Fast non-blocking enqueue into MySQL tb_line_image_queue (supports multi-photo batches!)
                img_set = msg.get('imageSet') or {}
                img_set_id = str(img_set.get('id') or '').strip()
                img_set_total = int(img_set.get('total') or 1)
                img_set_index = int(img_set.get('index') or 1)
                batch_key = f"set:{img_set_id}" if img_set_id else f"usr:{user_id}:{group_id or 'dm'}"
                ingest_status = 'queued'

                saved_db_id = None
                try:
                    with con.cursor() as cur:
                        cur.execute("""
                            INSERT INTO tb_line_group_messages
                                (line_message_id, source_type, group_id, line_user_id, sender_name, sender_pic,
                                 linked_mem_user, msg_type, message_text, image_path, ai_parsed_json,
                                 ingested_workout_id, ingest_status)
                            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                            ON DUPLICATE KEY UPDATE ingest_status = ingest_status
                        """, (
                            msg_id[:80], src_type[:20], group_id[:100], user_id[:100],
                            sender_name[:160], sender_pic[:500], linked_mem, msg_type[:30],
                            None, None, None, None, 'queued',
                        ))
                        saved_db_id = cur.lastrowid
                    con.commit()
                except Exception as db_err:
                    logger.error(f"Save queued image message error: {db_err}")

                enqueue_line_image_job(con, {
                    'batch_key': batch_key,
                    'line_message_id': msg_id,
                    'db_msg_id': saved_db_id,
                    'source_type': src_type,
                    'group_id': group_id,
                    'line_user_id': user_id,
                    'target_id': group_id or user_id,
                    'sender_name': sender_name,
                    'sender_pic': sender_pic,
                    'linked_mem_user': linked_mem,
                    'is_verified': is_verified,
                    'image_set_total': img_set_total,
                    'image_set_index': img_set_index,
                })

                # Keep fresh FREE reply_token intact for ALL upload modes (workout/food/health/face/body)
                # so the worker delivers the FULL rich Feedback Flex Card without burning monthly push quota!
                if reply_token:
                    _remember_batch_reply_token(batch_key, reply_token)

                # For 1:1 DM chats, show LINE's FREE native loading animation (...) while AI processes
                if img_set_index == 1 and src_type == 'user' and user_id:
                    token_for_load = (cfg.get('channel_access_token') or '').strip()
                    if token_for_load:
                        threading.Thread(
                            target=_send_line_loading_animation,
                            args=(token_for_load, user_id, 25),
                            daemon=True,
                        ).start()
                continue

            # Store text message in MySQL tb_line_group_messages
            saved_db_id = None
            try:
                with con.cursor() as cur:
                    cur.execute("""
                        INSERT INTO tb_line_group_messages
                            (line_message_id, source_type, group_id, line_user_id, sender_name, sender_pic,
                             linked_mem_user, msg_type, message_text, image_path, ai_parsed_json,
                             ingested_workout_id, ingest_status)
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                        ON DUPLICATE KEY UPDATE ingest_status = VALUES(ingest_status)
                    """, (
                        msg_id[:80], src_type[:20], group_id[:100], user_id[:100],
                        sender_name[:160], sender_pic[:500], linked_mem, msg_type[:30],
                        text[:3000] if text else None, image_path,
                        json.dumps(parsed_data, ensure_ascii=False) if parsed_data else None,
                        ingested_wo_id, ingest_status,
                    ))
                    saved_db_id = cur.lastrowid
                con.commit()
            except Exception as db_err:
                logger.error(f"Save tb_line_group_messages error: {db_err}")

            if out_messages and auto_reply and reply_token:
                reply_messages(
                    reply_token,
                    out_messages,
                    quick_reply=build_contextual_quick_reply(reply_qr_ctx, is_verified),
                    event_type='bot_reply',
                    target_id=group_id or user_id,
                    con=con,
                )

        return processed
    except Exception as e:
        logger.error(f"handle_webhook_events error: {e}")
        return processed
    finally:
        if con:
            close_db_connection(con)
