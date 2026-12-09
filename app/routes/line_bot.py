import json
import logging
from flask import Blueprint, render_template, request, jsonify, session, redirect, url_for, current_app
from extensions import csrf
from server import get_db_connection, close_db_connection
from app.services.line_bot_service import (
    NOTIFY_FUNCTIONS_META,
    ensure_line_bot_tables,
    ensure_notify_channel_column,
    get_line_bot_config,
    get_line_push_quota,
    parse_notify_routes,
    verify_line_signature,
    handle_webhook_events,
    push_to_group,
    ingest_workout_from_line,
    complete_web_verification,
    _build_team_summary_text,
    _build_upcoming_birthdays_text,
)
from app.services.line_rich_menu import deploy_default_rich_menu
from app.services.line_pdf_report import ensure_line_pdf_schedule_columns, send_pdf_report_to_line

logger = logging.getLogger(__name__)

line_bot_bp = Blueprint('line_bot', __name__)


def _mask_secret(val):
    s = (val or '').strip()
    if not s:
        return ''
    if len(s) <= 10:
        return '••••' + s[-2:]
    return f"{s[:6]}••••••••{s[-4:]}"


@line_bot_bp.route('/webhook/line', methods=['POST', 'GET'])
@csrf.exempt
def line_webhook():
    """Official LINE Messaging API Webhook endpoint (HTTPS https://dreamteam.nutthawut.dev/webhook/line)."""
    if request.method == 'GET':
        return jsonify({'status': 'ok', 'service': 'Dream Team LINE Chatbot Webhook'}), 200

    raw_body = request.get_data() or b''
    signature = request.headers.get('X-Line-Signature', '')

    cfg = get_line_bot_config() or {}
    channel_secret = (cfg.get('channel_secret') or '').strip()

    # Verify HMAC-SHA256 signature whenever channel_secret is configured
    if channel_secret:
        if not verify_line_signature(raw_body, signature, channel_secret):
            logger.warning("LINE webhook rejected: invalid X-Line-Signature")
            return jsonify({'status': 'error', 'message': 'Invalid signature'}), 403

    try:
        payload = json.loads(raw_body.decode('utf-8') or '{}')
    except Exception:
        return jsonify({'status': 'error', 'message': 'Invalid JSON'}), 400

    events = payload.get('events') or []
    # LINE Verify button sends empty events[] -> return 200 immediately
    if not events:
        return jsonify({'status': 'ok', 'processed': 0}), 200

    if not channel_secret:
        logger.warning("LINE webhook rejected: channel_secret is not configured")
        return jsonify({'status': 'error', 'message': 'Webhook secret not configured'}), 403

    processed = handle_webhook_events(events)
    return jsonify({'status': 'ok', 'processed': processed}), 200


@line_bot_bp.route('/admin/line_bot', methods=['GET'])
def admin_line_bot_view():
    if 'username' not in session or session.get('class') != 'admin':
        return redirect(url_for('user.Login'))

    con = None
    try:
        con = get_db_connection()
        if not con:
            raise Exception("Database unavailable")
        ensure_line_bot_tables(con)
        ensure_notify_channel_column(con)
        ensure_line_pdf_schedule_columns(con)
        cfg = get_line_bot_config(con) or {}
        cfg['notify_channel'] = (cfg.get('notify_channel') or 'both').strip().lower()
        cfg['masked_secret'] = _mask_secret(cfg.get('channel_secret'))
        cfg['masked_token'] = _mask_secret(cfg.get('channel_access_token'))
        cfg['has_secret'] = bool((cfg.get('channel_secret') or '').strip())
        cfg['has_token'] = bool((cfg.get('channel_access_token') or '').strip())
        line_quota = get_line_push_quota(cfg.get('channel_access_token')) if cfg['has_token'] else None

        with con.cursor() as cur:
            cur.execute("""
                SELECT m.*, COALESCE(mb.mem_fname, '') AS linked_fname
                FROM tb_line_group_messages m
                LEFT JOIN tb_member mb ON LOWER(CONVERT(m.linked_mem_user USING utf8mb4)) = LOWER(CONVERT(mb.mem_user USING utf8mb4))
                ORDER BY m.created_at DESC, m.id DESC
                LIMIT 60
            """)
            messages = cur.fetchall() or []
            for m in messages:
                if m.get('ai_parsed_json'):
                    try:
                        m['parsed_obj'] = json.loads(m['ai_parsed_json'])
                    except Exception:
                        m['parsed_obj'] = None
                else:
                    m['parsed_obj'] = None

            cur.execute("""
                SELECT l.*, COALESCE(mb.mem_fname, '') AS linked_fname
                FROM tb_line_member_links l
                LEFT JOIN tb_member mb ON LOWER(CONVERT(l.mem_user USING utf8mb4)) = LOWER(CONVERT(mb.mem_user USING utf8mb4))
                ORDER BY l.updated_at DESC
                LIMIT 100
            """)
            links = cur.fetchall() or []

            cur.execute("SELECT mem_user, mem_fname, mem_lname FROM tb_member WHERE mem_status = 1 ORDER BY mem_fname ASC")
            members = cur.fetchall() or []

            cur.execute("SELECT * FROM tb_line_push_logs ORDER BY id DESC LIMIT 40")
            push_logs = cur.fetchall() or []

            cur.execute("""
                SELECT
                    (SELECT COUNT(*) FROM tb_line_group_messages) AS total_msgs,
                    (SELECT COUNT(*) FROM tb_line_group_messages WHERE ingest_status = 'ingested') AS ingested_count,
                    (SELECT COUNT(*) FROM tb_line_member_links WHERE mem_user IS NOT NULL AND mem_user != '') AS linked_count,
                    (SELECT COUNT(*) FROM tb_line_push_logs WHERE http_status = 200) AS push_ok_count,
                    (SELECT COUNT(*) FROM tb_line_image_queue WHERE status IN ('queued', 'processing')) AS queue_pending,
                    (SELECT COUNT(*) FROM tb_line_image_queue WHERE status = 'done') AS queue_done
            """)
            kpi = cur.fetchone() or {}

        webhook_url = "https://dreamteam.nutthawut.dev/webhook/line"
        return render_template(
            'admin/line_bot.html',
            headername='LINE Chatbot & Group Sync',
            cfg=cfg,
            messages=messages,
            links=links,
            members=members,
            push_logs=push_logs,
            kpi=kpi,
            webhook_url=webhook_url,
            line_quota=line_quota,
            notify_functions=NOTIFY_FUNCTIONS_META,
            notify_routes=parse_notify_routes(cfg),
        )
    except Exception as e:
        logger.error(f"admin_line_bot_view error: {e}")
        return redirect(url_for('dashboard.Dashboarddata'))
    finally:
        if con:
            close_db_connection(con)


@line_bot_bp.route('/api_flask/admin/line_bot/config', methods=['POST'])
def api_line_bot_save_config():
    if 'username' not in session or session.get('class') != 'admin':
        return jsonify({'status': 'error', 'message': 'Unauthorized'}), 403

    data = request.get_json(silent=True) or {}
    con = None
    try:
        con = get_db_connection()
        if not con:
            return jsonify({'status': 'error', 'message': 'Database unavailable'}), 503
        ensure_line_bot_tables(con)
        ensure_notify_channel_column(con)
        cur_cfg = get_line_bot_config(con) or {}

        channel_id = (data.get('channel_id') if 'channel_id' in data else cur_cfg.get('channel_id') or '').strip()[:80]
        new_secret = (data.get('channel_secret') or '').strip()[:120]
        new_token = (data.get('channel_access_token') or '').strip()
        target_group_id = (data.get('target_group_id') if 'target_group_id' in data else cur_cfg.get('target_group_id') or '').strip()[:100]
        target_group_name = (data.get('target_group_name') or cur_cfg.get('target_group_name') or 'Dream Team').strip()[:160]
        notify_channel = (data.get('notify_channel') or cur_cfg.get('notify_channel') or 'both').strip().lower()
        if notify_channel not in ('line_group', 'inapp', 'both'):
            notify_channel = 'both'

        # Per-function routing matrix (off | line_group | inapp | both)
        routes_map = parse_notify_routes(cur_cfg)
        raw_routes = data.get('notify_routes')
        if isinstance(raw_routes, dict):
            for k, v in raw_routes.items():
                sv = str(v or '').strip().lower()
                if k in routes_map and sv in ('off', 'line_group', 'inapp', 'both'):
                    routes_map[k] = sv
        routes_json = json.dumps(routes_map, ensure_ascii=False)

        bot_enabled = 1 if data.get('bot_enabled') else 0
        auto_ingest = 1 if data.get('auto_ingest_workout', True) else 0
        auto_reply = 1 if data.get('auto_reply_enabled', True) else 0
        notify_workout = 0 if routes_map.get('workout') == 'off' else (1 if data.get('notify_workout', True) else 0)
        notify_report = 0 if routes_map.get('daily_report') == 'off' else (1 if data.get('notify_report', True) else 0)
        notify_birthday = 0 if routes_map.get('birthday') == 'off' else (1 if data.get('notify_birthday', True) else 0)

        with con.cursor() as cur:
            cur.execute("""
                UPDATE tb_line_bot_config
                SET channel_id = %s,
                    target_group_id = %s,
                    target_group_name = %s,
                    bot_enabled = %s,
                    auto_ingest_workout = %s,
                    auto_reply_enabled = %s,
                    notify_workout = %s,
                    notify_report = %s,
                    notify_birthday = %s,
                    notify_channel = %s,
                    notify_routes_json = %s
                WHERE id = 1
            """, (channel_id, target_group_id, target_group_name, bot_enabled, auto_ingest, auto_reply, notify_workout, notify_report, notify_birthday, notify_channel, routes_json))
            if new_secret:
                cur.execute("UPDATE tb_line_bot_config SET channel_secret = %s WHERE id = 1", (new_secret,))
            if new_token:
                cur.execute("UPDATE tb_line_bot_config SET channel_access_token = %s WHERE id = 1", (new_token,))
        con.commit()

        try:
            from app.services.engagement_service import log_admin_action
            log_admin_action(
                con,
                session.get('username'),
                'UPDATE_LINE_BOT',
                'tb_line_bot_config',
                '1',
                f"อัปเดตตั้งค่า LINE Chatbot (เปิดใช้งาน: {'ใช่' if bot_enabled else 'ไม่'}, กลุ่ม: {target_group_name})",
                severity='warning',
                meta={'bot_enabled': bot_enabled, 'auto_ingest': auto_ingest, 'target_group_name': target_group_name},
            )
        except Exception:
            pass

        return jsonify({'status': 'success', 'message': 'บันทึกการตั้งค่า LINE Chatbot เรียบร้อยแล้ว'})
    except Exception as e:
        logger.error(f"api_line_bot_save_config error: {e}")
        return jsonify({'status': 'error', 'message': 'บันทึกการตั้งค่าไม่สำเร็จ'}), 500
    finally:
        if con:
            close_db_connection(con)


@line_bot_bp.route('/api_flask/admin/line_bot/send', methods=['POST'])
def api_line_bot_send():
    """Send a manual message, live team report, or birthday check to the LINE group."""
    if 'username' not in session or session.get('class') != 'admin':
        return jsonify({'status': 'error', 'message': 'Unauthorized'}), 403

    data = request.get_json(silent=True) or {}
    mode = (data.get('mode') or 'custom').strip()
    custom_msg = (data.get('message') or '').strip()
    channel = (data.get('channel') or '').strip().lower() or None
    if channel and channel not in ('line_group', 'inapp', 'both'):
        channel = None

    con = None
    try:
        con = get_db_connection()
        if not con:
            return jsonify({'status': 'error', 'message': 'Database unavailable'}), 503
        ensure_line_bot_tables(con)
        ensure_notify_channel_column(con)
        if mode == 'report':
            text = _build_team_summary_text(con)
            ev_type = 'report'
        elif mode == 'birthday':
            text = _build_upcoming_birthdays_text(con)
            ev_type = 'birthday'
        elif mode == 'test':
            text = "🤖 ทดสอบการเชื่อมต่อ Dream Team Notification สำเร็จ! พร้อมแจ้งเตือนและรับข้อมูลเข้าเว็บแล้วครับ 🏃‍♂️🔥"
            ev_type = 'test'
        else:
            if not custom_msg:
                return jsonify({'status': 'error', 'message': 'กรุณากรอกข้อความ'}), 400
            text = custom_msg
            ev_type = 'manual'

        cfg_now = get_line_bot_config(con) or {}
        eff_ch = channel or (cfg_now.get('notify_channel') or 'both')
        ch_label = {'line_group': 'กลุ่ม LINE', 'inapp': 'In-App Notify', 'both': 'กลุ่ม LINE + In-App Notify'}.get(eff_ch, eff_ch)

        code, resp_text = push_to_group(text, event_type=ev_type, con=con, channel=eff_ch)
        if code == 200:
            if '429' in str(resp_text):
                return jsonify({'status': 'success', 'message': str(resp_text)})
            return jsonify({'status': 'success', 'message': f'ส่งแจ้งเตือนผ่าน {ch_label} สำเร็จแล้ว!'})
        return jsonify({'status': 'error', 'message': f'ส่งผ่าน {ch_label} ไม่สำเร็จ (HTTP {code}): {str(resp_text)[:180]}'}), 400
    finally:
        if con:
            close_db_connection(con)


@line_bot_bp.route('/api_flask/admin/line_bot/link_member', methods=['POST'])
def api_line_bot_link_member():
    if 'username' not in session or session.get('class') != 'admin':
        return jsonify({'status': 'error', 'message': 'Unauthorized'}), 403

    data = request.get_json(silent=True) or {}
    line_user_id = (data.get('line_user_id') or '').strip()
    mem_user = (data.get('mem_user') or '').strip() or None
    if not line_user_id:
        return jsonify({'status': 'error', 'message': 'Missing line_user_id'}), 400

    con = None
    try:
        con = get_db_connection()
        if not con:
            return jsonify({'status': 'error', 'message': 'Database unavailable'}), 503
        ensure_line_bot_tables(con)
        with con.cursor() as cur:
            if mem_user:
                cur.execute(
                    "UPDATE tb_line_member_links SET mem_user = %s, is_verified = 1, verified_at = COALESCE(verified_at, NOW()), linked_by = %s WHERE line_user_id = %s",
                    (mem_user, session.get('username') or 'admin', line_user_id)
                )
            else:
                cur.execute(
                    "UPDATE tb_line_member_links SET mem_user = NULL, is_verified = 0, verified_at = NULL, linked_by = 'unlinked' WHERE line_user_id = %s",
                    (line_user_id,)
                )
            cur.execute(
                "UPDATE tb_line_group_messages SET linked_mem_user = %s WHERE line_user_id = %s",
                (mem_user, line_user_id)
            )
        con.commit()
        return jsonify({'status': 'success', 'message': 'อัปเดตการเชื่อมโยงสมาชิกแล้ว'})
    finally:
        if con:
            close_db_connection(con)


@line_bot_bp.route('/api_flask/admin/line_bot/import_msg/<int:msg_id>', methods=['POST'])
def api_line_bot_import_msg(msg_id):
    """Manually pull a parsed LINE group message/image into tb_workout_inputdata."""
    if 'username' not in session or session.get('class') != 'admin':
        return jsonify({'status': 'error', 'message': 'Unauthorized'}), 403

    data = request.get_json(silent=True) or {}
    override_mem = (data.get('mem_user') or '').strip()

    con = None
    try:
        con = get_db_connection()
        if not con:
            return jsonify({'status': 'error', 'message': 'Database unavailable'}), 503
        ensure_line_bot_tables(con)
        with con.cursor() as cur:
            cur.execute("SELECT * FROM tb_line_group_messages WHERE id = %s LIMIT 1", (msg_id,))
            row = cur.fetchone()
            if not row:
                return jsonify({'status': 'error', 'message': 'ไม่พบข้อความนี้'}), 404
            mem_user = override_mem or row.get('linked_mem_user')
            if not mem_user:
                return jsonify({'status': 'error', 'message': 'กรุณาเชื่อมบัญชี LINE กับสมาชิกก่อนดึงข้อมูลเข้าเว็บ'}), 400

            parsed = {}
            if row.get('ai_parsed_json'):
                try:
                    parsed = json.loads(row['ai_parsed_json'])
                except Exception:
                    parsed = {}
            if data.get('duration_min'):
                parsed['duration_min'] = float(data['duration_min'])
            if data.get('distance_km') is not None:
                parsed['distance_km'] = float(data['distance_km'])
            if not parsed.get('duration_min'):
                parsed['duration_min'] = 30.0
            if not parsed.get('desc'):
                parsed['desc'] = (row.get('message_text') or 'ดึงข้อมูลจากกลุ่ม LINE')[:200]

            wo_id = ingest_workout_from_line(con, mem_user, parsed, image_path=row.get('image_path'))
            cur.execute(
                "UPDATE tb_line_group_messages SET ingested_workout_id = %s, ingest_status = 'ingested', linked_mem_user = %s WHERE id = %s",
                (wo_id, mem_user, msg_id)
            )
        con.commit()
        return jsonify({'status': 'success', 'workout_id': wo_id, 'message': f'ดึงข้อมูลเข้าเว็บสำเร็จ (#{wo_id})'})
    except Exception as e:
        logger.error(f"api_line_bot_import_msg error: {e}")
        return jsonify({'status': 'error', 'message': 'ดึงข้อมูลไม่สำเร็จ'}), 500
    finally:
        if con:
            close_db_connection(con)


@line_bot_bp.route('/line_verify', methods=['GET', 'POST'])
def line_verify_page():
    """1-click Web Identity Verification page for linking LINE account to logged-in Dream Team member."""
    prefill_code = (request.args.get('code') or request.form.get('code') or '').strip()
    if 'username' not in session:
        session['next_after_login'] = url_for('line_bot.line_verify_page', code=prefill_code) if prefill_code else url_for('line_bot.line_verify_page')
        return redirect(url_for('user.Login'))

    result_ok = False
    result_msg = ''
    if request.method == 'POST' and prefill_code:
        con = None
        try:
            con = get_db_connection()
            if not con:
                result_msg = 'ไม่สามารถเชื่อมต่อฐานข้อมูลได้ กรุณาลองใหม่'
            else:
                ok, msg = complete_web_verification(con, prefill_code, session['username'])
                result_ok = ok
                result_msg = msg
        finally:
            if con:
                close_db_connection(con)

    return render_template(
        'line_verify.html',
        headername='ยืนยันตัวตน LINE Chatbot',
        prefill_code=prefill_code,
        result_ok=result_ok,
        result_msg=result_msg,
    )


@line_bot_bp.route('/api_flask/admin/line_bot/deploy_rich_menu', methods=['POST'])
def api_line_bot_deploy_rich_menu():
    """Generate and deploy the 6-tile Dream Team Rich Menu to LINE Messaging API."""
    if 'username' not in session or session.get('class') != 'admin':
        return jsonify({'status': 'error', 'message': 'Unauthorized'}), 403
    con = None
    try:
        con = get_db_connection()
        if not con:
            return jsonify({'status': 'error', 'message': 'Database unavailable'}), 503
        ensure_line_bot_tables(con)
        ensure_line_pdf_schedule_columns(con)
        cfg = get_line_bot_config(con) or {}
        token = (cfg.get('channel_access_token') or '').strip()
        ok, rm_id, msg = deploy_default_rich_menu(token)
        if ok and rm_id:
            with con.cursor() as cur:
                cur.execute("UPDATE tb_line_bot_config SET rich_menu_id = %s WHERE id = 1", (rm_id[:100],))
            con.commit()
            return jsonify({'status': 'success', 'rich_menu_id': rm_id, 'message': msg})
        return jsonify({'status': 'error', 'message': msg}), 400
    except Exception as e:
        logger.error(f"api_line_bot_deploy_rich_menu error: {e}")
        return jsonify({'status': 'error', 'message': 'ไม่สามารถติดตั้ง Rich Menu ได้'}), 500
    finally:
        if con:
            close_db_connection(con)


@line_bot_bp.route('/api_flask/admin/line_bot/send_pdf', methods=['POST'])
def api_line_bot_send_pdf():
    """Generate and push the Executive PDF report to the Dream Team LINE group immediately."""
    if 'username' not in session or session.get('class') != 'admin':
        return jsonify({'status': 'error', 'message': 'Unauthorized'}), 403
    data = request.get_json(silent=True) or {}
    year_report = data.get('year') or None
    custom_note = (data.get('note') or '').strip()[:200]
    ok, info, msg = send_pdf_report_to_line(
        current_app._get_current_object(),
        year_report=year_report,
        custom_note=custom_note,
        trigger='manual',
    )
    if ok:
        return jsonify({
            'status': 'success',
            'message': msg,
            'pdf_url': info.get('pdf_url') if info else '',
            'filename': info.get('filename') if info else '',
        })
    return jsonify({'status': 'error', 'message': msg}), 400


@line_bot_bp.route('/api_flask/admin/line_bot/pdf_schedule', methods=['POST'])
def api_line_bot_pdf_schedule():
    """Save scheduled PDF export settings (daily / weekly / monthly / once) in MySQL."""
    if 'username' not in session or session.get('class') != 'admin':
        return jsonify({'status': 'error', 'message': 'Unauthorized'}), 403
    data = request.get_json(silent=True) or {}
    enabled = 1 if data.get('pdf_schedule_enabled') else 0
    mode = str(data.get('pdf_schedule_mode') or 'weekly').strip().lower()
    if mode not in ('daily', 'weekly', 'monthly', 'once'):
        mode = 'weekly'
    day_val = str(data.get('pdf_schedule_day') or 'mon').strip()[:20]
    time_val = str(data.get('pdf_schedule_time') or '08:00').strip()[:5]
    try:
        yr_val = int(data.get('pdf_schedule_year') or 2026)
    except (ValueError, TypeError):
        yr_val = 2026

    con = None
    try:
        con = get_db_connection()
        if not con:
            return jsonify({'status': 'error', 'message': 'Database unavailable'}), 503
        ensure_line_pdf_schedule_columns(con)
        with con.cursor() as cur:
            cur.execute("""
                UPDATE tb_line_bot_config
                SET pdf_schedule_enabled = %s,
                    pdf_schedule_mode = %s,
                    pdf_schedule_day = %s,
                    pdf_schedule_time = %s,
                    pdf_schedule_year = %s
                WHERE id = 1
            """, (enabled, mode, day_val, time_val, yr_val))
        con.commit()
        return jsonify({
            'status': 'success',
            'message': f"บันทึกตารางส่งรายงาน PDF อัตโนมัติแล้ว ({'เปิดใช้งาน' if enabled else 'ปิดใช้งาน'})",
        })
    except Exception as e:
        logger.error(f"api_line_bot_pdf_schedule error: {e}")
        return jsonify({'status': 'error', 'message': 'บันทึกตารางเวลาไม่สำเร็จ'}), 500
    finally:
        if con:
            close_db_connection(con)
