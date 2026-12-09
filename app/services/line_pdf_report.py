import logging
import os
import threading
import time
from datetime import datetime, date
import pdfkit
from flask import render_template
from server import get_db_connection, close_db_connection
from app.services.line_bot_service import (
    ensure_line_bot_tables,
    get_line_bot_config,
    push_messages,
)

logger = logging.getLogger(__name__)

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
LINE_REPORTS_DIR = os.path.join(PROJECT_ROOT, 'static', 'uploads', 'line_reports')
os.makedirs(LINE_REPORTS_DIR, exist_ok=True)

WKHTMLTOPDF_PATH = r"C:\Program Files\wkhtmltopdf\bin\wkhtmltopdf.exe"

_PDF_SCHEMA_READY = False
_PDF_SCHEDULER_STARTED = False
_PDF_SCHED_LOCK = threading.Lock()


def ensure_line_pdf_schedule_columns(con):
    """Safely add PDF export schedule columns to tb_line_bot_config."""
    global _PDF_SCHEMA_READY
    if not con or _PDF_SCHEMA_READY:
        return
    ensure_line_bot_tables(con)
    with con.cursor() as cur:
        cur.execute("SHOW COLUMNS FROM tb_line_bot_config")
        cols = {r['Field'] for r in (cur.fetchall() or [])}
        if 'pdf_schedule_enabled' not in cols:
            cur.execute("ALTER TABLE tb_line_bot_config ADD COLUMN pdf_schedule_enabled TINYINT(1) NOT NULL DEFAULT 0")
        if 'pdf_schedule_mode' not in cols:
            cur.execute("ALTER TABLE tb_line_bot_config ADD COLUMN pdf_schedule_mode VARCHAR(20) NOT NULL DEFAULT 'weekly'")
        if 'pdf_schedule_day' not in cols:
            cur.execute("ALTER TABLE tb_line_bot_config ADD COLUMN pdf_schedule_day VARCHAR(20) NOT NULL DEFAULT 'mon'")
        if 'pdf_schedule_time' not in cols:
            cur.execute("ALTER TABLE tb_line_bot_config ADD COLUMN pdf_schedule_time VARCHAR(10) NOT NULL DEFAULT '08:00'")
        if 'pdf_schedule_year' not in cols:
            cur.execute("ALTER TABLE tb_line_bot_config ADD COLUMN pdf_schedule_year INT NOT NULL DEFAULT 2026")
        if 'pdf_last_sent_at' not in cols:
            cur.execute("ALTER TABLE tb_line_bot_config ADD COLUMN pdf_last_sent_at VARCHAR(32) DEFAULT ''")
    con.commit()
    _PDF_SCHEMA_READY = True


def generate_line_pdf_report(flask_app, year_report=None):
    """Generate the exact modern Executive Activity PDF using report._generate_activity_pdf_bytes and save to static/uploads/line_reports/."""
    from app.routes.report import _generate_activity_pdf_bytes, date_now_convert

    yr = int(year_report or datetime.now().year)
    con = None
    try:
        con = get_db_connection()
        if not con:
            return None, "Cannot connect to database"
        date_now_convert()
        config = (
            pdfkit.configuration(wkhtmltopdf=WKHTMLTOPDF_PATH)
            if os.path.exists(WKHTMLTOPDF_PATH)
            else pdfkit.configuration()
        )
        with con.cursor() as cur:
            with flask_app.test_request_context('/'):
                ctx, pdf_bytes = _generate_activity_pdf_bytes(cur, yr, config)

            cur.execute("""
                SELECT COALESCE(m.mem_fname, w.mem_user) AS fname,
                       COUNT(DISTINCT DATE(w.wo_date)) AS days,
                       ROUND(COALESCE(SUM(w.wo_time), 0) / 60, 1) AS hrs
                FROM tb_workout_inputdata w
                INNER JOIN tb_member m ON LOWER(w.mem_user) = LOWER(m.mem_user) AND m.mem_status = 1
                WHERE YEAR(w.wo_date) = %s AND w.wo_checking = 1
                GROUP BY w.mem_user, m.mem_fname
                ORDER BY days DESC, hrs DESC
                LIMIT 3
            """, (yr,))
            top3 = cur.fetchall() or []

        ts = datetime.now().strftime('%Y%m%d_%H%M%S')
        fname = f"DreamTeam_Report_{yr}_{ts}.pdf"
        abs_path = os.path.join(LINE_REPORTS_DIR, fname)
        with open(abs_path, 'wb') as f:
            f.write(pdf_bytes)

        size_kb = round(os.path.getsize(abs_path) / 1024.0, 1)
        pdf_url = f"https://dreamteam.nutthawut.dev/static/uploads/line_reports/{fname}"
        ss = ctx.get('summary_stats') or {}
        return {
            'year': yr,
            'filename': fname,
            'abs_path': abs_path,
            'pdf_url': pdf_url,
            'size_kb': size_kb,
            'generated_at': datetime.now().strftime('%d/%m/%Y %H:%M'),
            'total_members': ss.get('total_members') or len(ctx.get('datas') or []),
            'total_team_hours': ss.get('total_hours') or '0',
            'total_team_dist': ss.get('total_distance') or '0',
            'avg_team_percent': ss.get('avg_percent') or '0',
            'top3': top3,
        }, None
    except Exception as e:
        logger.error(f"generate_line_pdf_report error: {e}")
        return None, str(e)
    finally:
        if con:
            close_db_connection(con)


def build_pdf_report_flex(info, custom_note=''):
    """Build a modern iOS-clean Executive PDF Report Flex Card for LINE."""
    info = info or {}
    yr = info.get('year') or datetime.now().year
    medals = ["🥇", "🥈", "🥉"]
    top_rows = []
    for i, r in enumerate((info.get('top3') or [])[:3]):
        top_rows.append({
            "type": "box", "layout": "horizontal", "margin": "xs", "alignItems": "center",
            "contents": [
                {"type": "text", "text": f"{medals[i]} {r.get('fname') or '-'}", "size": "xs", "weight": "bold", "color": "#0f172a", "flex": 4, "adjustMode": "shrink-to-fit"},
                {"type": "text", "text": f"{int(r.get('days') or 0)} วัน • {r.get('hrs') or 0} ชม.", "size": "xs", "color": "#1d4ed8", "align": "end", "flex": 3, "adjustMode": "shrink-to-fit"},
            ],
        })

    size_kb = float(info.get('size_kb') or 0)
    size_label = f"{round(size_kb / 1024, 2)} MB" if size_kb >= 1024 else f"{size_kb} KB"
    body_contents = [
        {
            "type": "box", "layout": "horizontal", "spacing": "sm",
            "contents": [
                {
                    "type": "box", "layout": "vertical", "backgroundColor": "#eff6ff",
                    "borderWidth": "1px", "borderColor": "#dbeafe",
                    "cornerRadius": "16px", "paddingAll": "11px", "flex": 1,
                    "contents": [
                        {"type": "text", "text": "สมาชิก", "size": "xxs", "weight": "bold", "color": "#3b82f6", "adjustMode": "shrink-to-fit"},
                        {"type": "text", "text": f"{info.get('total_members') or 0} คน", "size": "lg", "weight": "bold", "color": "#1d4ed8", "margin": "xs", "adjustMode": "shrink-to-fit"},
                    ],
                },
                {
                    "type": "box", "layout": "vertical", "backgroundColor": "#ecfdf5",
                    "borderWidth": "1px", "borderColor": "#d1fae5",
                    "cornerRadius": "16px", "paddingAll": "11px", "flex": 1,
                    "contents": [
                        {"type": "text", "text": "เวลารวมทีม", "size": "xxs", "weight": "bold", "color": "#10b981", "adjustMode": "shrink-to-fit"},
                        {"type": "text", "text": f"{info.get('total_team_hours') or 0} ชม.", "size": "lg", "weight": "bold", "color": "#047857", "margin": "xs", "adjustMode": "shrink-to-fit"},
                    ],
                },
            ],
        },
        {"type": "separator", "margin": "md", "color": "#e2e8f0"},
        {"type": "text", "text": f"Top 3 ประจำปี {yr}", "size": "xs", "weight": "bold", "color": "#64748b", "margin": "sm", "wrap": True},
        *(top_rows or [{"type": "text", "text": "ยังไม่มีข้อมูลอันดับในปีนี้", "size": "xs", "color": "#94a3b8", "wrap": True}]),
        {"type": "text", "text": f"ไฟล์ PDF ({size_label}) • สร้างเมื่อ {info.get('generated_at') or '-'}", "size": "xxs", "color": "#94a3b8", "margin": "md", "wrap": True},
    ]
    if custom_note:
        body_contents.insert(0, {"type": "text", "text": str(custom_note)[:200], "wrap": True, "size": "sm", "color": "#334155", "margin": "none"})

    pdf_url = str(info.get('pdf_url') or 'https://dreamteam.nutthawut.dev/dashboard')
    return {
        "type": "flex",
        "altText": f"📄 รายงานสรุป Dream Team ปี {yr} (PDF)",
        "contents": {
            "type": "bubble",
            "size": "kilo",
            "header": {
                "type": "box", "layout": "vertical", "backgroundColor": "#0f172a", "paddingAll": "18px",
                "contents": [
                    {
                        "type": "box", "layout": "horizontal",
                        "contents": [{
                            "type": "box", "layout": "vertical", "backgroundColor": "#1e293b", "cornerRadius": "99px",
                            "paddingStart": "10px", "paddingEnd": "10px", "paddingTop": "3px", "paddingBottom": "3px", "flex": 0,
                            "contents": [{"type": "text", "text": f"EXECUTIVE PDF • {yr}", "size": "xxs", "weight": "bold", "color": "#38bdf8", "adjustMode": "shrink-to-fit"}],
                        }],
                    },
                    {"type": "text", "text": f"📄 Executive Report ปี {yr}", "color": "#ffffff", "weight": "bold", "size": "lg", "margin": "md", "wrap": True},
                    {"type": "text", "text": "รายงานสรุปผลงานและสุขภาพทีม Dream Team (PDF)", "color": "#94a3b8", "size": "xs", "margin": "xs", "wrap": True},
                ],
            },
            "body": {"type": "box", "layout": "vertical", "spacing": "sm", "paddingAll": "16px", "backgroundColor": "#ffffff", "contents": body_contents},
            "footer": {
                "type": "box", "layout": "vertical", "spacing": "xs", "paddingAll": "14px", "backgroundColor": "#f8fafc",
                "contents": [
                    {"type": "button", "style": "primary", "color": "#dc2626", "height": "sm", "adjustMode": "shrink-to-fit",
                     "action": {"type": "uri", "label": "📄 เปิด / โหลด PDF", "uri": pdf_url}},
                    {"type": "button", "style": "secondary", "height": "sm", "adjustMode": "shrink-to-fit",
                     "action": {"type": "uri", "label": "🌐 เปิด Dashboard", "uri": "https://dreamteam.nutthawut.dev/dashboard"}},
                ],
            },
        },
    }


def send_pdf_report_to_line(flask_app, year_report=None, target_id=None, custom_note='', trigger='manual'):
    """Generate fresh PDF report and push the Executive PDF Flex Card to LINE."""
    from app.services.line_bot_service import build_contextual_quick_reply

    info, err = generate_line_pdf_report(flask_app, year_report=year_report)
    if err or not info:
        return False, None, f"สร้างไฟล์ PDF ไม่สำเร็จ: {err}"

    con = None
    try:
        con = get_db_connection()
        ensure_line_pdf_schedule_columns(con)
        cfg = get_line_bot_config(con) or {}
        to_id = (target_id or cfg.get('target_group_id') or '').strip()
        if not to_id:
            return False, info, "ยังไม่มี Target Group ID ของกลุ่ม LINE"

        flex_msg = build_pdf_report_flex(info, custom_note=custom_note)
        from app.services.line_bot_service import get_notify_route, _log_push
        pdf_route = get_notify_route('pdf_report', con=con)
        if pdf_route == 'off':
            return True, info, f"สร้างไฟล์ PDF ปี {info['year']} สำเร็จ (ปิดการแจ้งเตือนอัตโนมัติไว้)"

        inapp_sent = False
        if pdf_route in ('inapp', 'both'):
            try:
                from app.services.web_push import send_browser_push_async
                send_browser_push_async(
                    title=f"📄 รายงาน Executive PDF ปี {info['year']}",
                    body=(custom_note or f"สรุปผลงานทีม ({info['size_kb']} KB) พร้อมเปิดดูและดาวน์โหลดแล้ว"),
                    target_url=info.get('pdf_url') or '/dashboard',
                    created_by='PDF_Report',
                )
                inapp_sent = True
                _log_push(con, 'inapp', f'pdf_report_{trigger}', 'web_push_all', f"PDF {info['year']} ({info['size_kb']} KB)", '', 200, '{"ok":true,"channel":"inapp"}')
            except Exception as _pe:
                logger.warning(f"PDF In-App push error: {_pe}")

        if pdf_route == 'inapp':
            with con.cursor() as cur:
                cur.execute(
                    "UPDATE tb_line_bot_config SET pdf_last_sent_at = %s WHERE id = 1",
                    (datetime.now().strftime('%Y-%m-%d %H:%M'),)
                )
            con.commit()
            return True, info, f"สร้าง PDF ปี {info['year']} ({info['size_kb']} KB) และส่งผ่าน In-App Notify เรียบร้อยแล้ว!"

        code, resp_text = push_messages(
            to_id,
            [flex_msg],
            quick_reply=build_contextual_quick_reply('summary', True),
            event_type=f'pdf_report_{trigger}',
            con=con,
        )
        if code == 200:
            with con.cursor() as cur:
                cur.execute(
                    "UPDATE tb_line_bot_config SET pdf_last_sent_at = %s WHERE id = 1",
                    (datetime.now().strftime('%Y-%m-%d %H:%M'),)
                )
            con.commit()
            ch_txt = "กลุ่ม LINE + In-App Notify" if pdf_route == 'both' else "กลุ่ม LINE"
            return True, info, f"ส่งรายงาน PDF ปี {info['year']} ({info['size_kb']} KB) ผ่าน {ch_txt} เรียบร้อยแล้ว!"
        if pdf_route == 'both' and inapp_sent:
            return True, info, f"ส่ง PDF ปี {info['year']} ผ่าน In-App Notify สำเร็จแล้ว (LINE กลุ่ม HTTP {code})"
        return False, info, f"ส่งเข้า LINE ไม่สำเร็จ (HTTP {code}): {resp_text[:160]}"
    finally:
        if con:
            close_db_connection(con)


def _should_run_pdf_schedule(cfg, now_dt):
    """Check whether the configured PDF schedule matches now_dt and hasn't run today."""
    if not cfg or not int(cfg.get('pdf_schedule_enabled') or 0):
        return False
    if not int(cfg.get('bot_enabled') or 0) or not (cfg.get('target_group_id') or '').strip():
        return False

    today_str = now_dt.strftime('%Y-%m-%d')
    last_sent = str(cfg.get('pdf_last_sent_at') or '')[:10]
    if last_sent == today_str:
        return False

    target_time = (cfg.get('pdf_schedule_time') or '08:00').strip()[:5]
    if now_dt.strftime('%H:%M') < target_time:
        return False

    mode = (cfg.get('pdf_schedule_mode') or 'weekly').strip().lower()
    day_val = (cfg.get('pdf_schedule_day') or 'mon').strip().lower()

    if mode == 'daily':
        return True
    if mode == 'weekly':
        wd_map = ['mon', 'tue', 'wed', 'thu', 'fri', 'sat', 'sun']
        return wd_map[now_dt.weekday()] == day_val
    if mode == 'monthly':
        try:
            return now_dt.day == int(day_val)
        except ValueError:
            return now_dt.day == 1
    if mode == 'once':
        return today_str == day_val[:10]
    return False


def start_line_pdf_scheduler(flask_app):
    """Start background daemon thread checking scheduled PDF report deliveries every 30s."""
    global _PDF_SCHEDULER_STARTED
    with _PDF_SCHED_LOCK:
        if _PDF_SCHEDULER_STARTED:
            return
        _PDF_SCHEDULER_STARTED = True

    def _loop():
        while True:
            time.sleep(30)
            con = None
            try:
                con = get_db_connection()
                if not con:
                    continue
                ensure_line_pdf_schedule_columns(con)
                cfg = get_line_bot_config(con)
                now_dt = datetime.now()
                if _should_run_pdf_schedule(cfg, now_dt):
                    yr = int(cfg.get('pdf_schedule_year') or now_dt.year)
                    mode = (cfg.get('pdf_schedule_mode') or 'weekly').strip().lower()
                    logger.info(f"Running scheduled LINE PDF report ({mode}, year={yr})...")
                    ok, info, msg = send_pdf_report_to_line(flask_app, year_report=yr, trigger='scheduled')
                    logger.info(f"Scheduled LINE PDF report result: ok={ok} {msg}")
                    if ok and mode == 'once':
                        with con.cursor() as cur:
                            cur.execute("UPDATE tb_line_bot_config SET pdf_schedule_enabled = 0 WHERE id = 1")
                        con.commit()
            except Exception as e:
                logger.error(f"LINE PDF scheduler error: {e}")
            finally:
                if con:
                    close_db_connection(con)

    t = threading.Thread(target=_loop, name="LinePdfScheduler", daemon=True)
    t.start()
    logger.info("LINE Scheduled PDF Report Worker started.")
