from flask import Blueprint, render_template, request, redirect, url_for, session, jsonify
from server import get_db_connection, close_db_connection
from app.services.web_push import (
    ensure_push_schema_and_keys,
    save_push_subscription,
    send_browser_push,
)
import hashlib
import logging

logger = logging.getLogger(__name__)

notify_bp = Blueprint('notify', __name__)


@notify_bp.route('/push_api/vapid_public_key', methods=['GET'])
def get_vapid_public_key():
    if 'username' not in session:
        return jsonify({'status': 'error', 'message': 'Unauthorized'}), 401
    pub_key, _ = ensure_push_schema_and_keys()
    if not pub_key:
        return jsonify({'status': 'error', 'message': 'VAPID key unavailable'}), 500
    return jsonify({'status': 'success', 'publicKey': pub_key})


@notify_bp.route('/push_api/subscribe', methods=['POST'])
def subscribe_push():
    if 'username' not in session:
        return jsonify({'status': 'error', 'message': 'Unauthorized'}), 401
    data = request.get_json(silent=True) or {}
    sub = data.get('subscription') or data
    ua = request.headers.get('User-Agent', '')
    ok = save_push_subscription(session['username'], sub, ua)
    if not ok:
        return jsonify({'status': 'error', 'message': 'ข้อมูลการสมัครรับแจ้งเตือนไม่ถูกต้อง'}), 400
    return jsonify({'status': 'success', 'message': 'เปิดรับการแจ้งเตือนผ่านเบราว์เซอร์เรียบร้อยแล้ว'})


@notify_bp.route('/push_api/unsubscribe', methods=['POST'])
def unsubscribe_push():
    if 'username' not in session:
        return jsonify({'status': 'error', 'message': 'Unauthorized'}), 401
    data = request.get_json(silent=True) or {}
    endpoint = (data.get('endpoint') or '').strip()
    if not endpoint:
        return jsonify({'status': 'success'})
    ep_hash = hashlib.sha256(endpoint.encode('utf-8')).hexdigest()
    con = get_db_connection()
    if con:
        try:
            with con.cursor() as cur:
                cur.execute(
                    "DELETE FROM tb_push_subscriptions WHERE endpoint_hash = %s AND mem_user = %s",
                    (ep_hash, session['username'])
                )
                con.commit()
        finally:
            close_db_connection(con)
    return jsonify({'status': 'success'})


@notify_bp.route('/admin/notify', methods=['GET'])
def admin_notify_view():
    if 'username' not in session or session.get('class') != 'admin':
        return redirect(url_for('user.Login'))

    con = get_db_connection()
    try:
        pub_key, _ = ensure_push_schema_and_keys(con)
        with con.cursor() as cur:
            cur.execute("SELECT mem_user, mem_fname, mem_lname FROM tb_member ORDER BY mem_fname")
            members = cur.fetchall()

            cur.execute("""
                SELECT s.*, m.mem_fname, m.mem_lname
                FROM tb_push_subscriptions s
                LEFT JOIN tb_member m ON s.mem_user = m.mem_user
                ORDER BY s.updated_at DESC
            """)
            subscriptions = cur.fetchall()

            cur.execute("SELECT * FROM tb_push_logs ORDER BY id DESC LIMIT 30")
            logs = cur.fetchall()

        unique_users = len({s['mem_user'] for s in subscriptions})
        return render_template(
            'admin/notify.html',
            headername='Browser Push Notification',
            members=members,
            subscriptions=subscriptions,
            logs=logs,
            unique_users=unique_users,
            vapid_public_key=pub_key or ''
        )
    finally:
        if con:
            close_db_connection(con)


@notify_bp.route('/admin/notify/send', methods=['POST'])
def admin_notify_send():
    if 'username' not in session or session.get('class') != 'admin':
        return jsonify({'status': 'error', 'message': 'ไม่มีสิทธิ์เข้าถึง'}), 403

    title = (request.form.get('title') or '').strip() or 'Dream Team 2027'
    body = (request.form.get('body') or '').strip()
    target_url = (request.form.get('target_url') or '/dashboard').strip() or '/dashboard'
    if not target_url.startswith('/') or target_url.startswith('//'):
        target_url = '/dashboard'
    target_mode = request.form.get('target_mode', 'all')  # all | self | selected

    if not body:
        return jsonify({'status': 'error', 'message': 'กรุณากรอกข้อความแจ้งเตือน'}), 400

    target_users = None
    if target_mode == 'self':
        target_users = [session['username']]
    elif target_mode == 'selected':
        target_users = [u.strip() for u in request.form.getlist('target_users[]') if u and u.strip()]
        if not target_users:
            return jsonify({'status': 'error', 'message': 'กรุณาเลือกสมาชิกปลายทางอย่างน้อย 1 คน'}), 400

    res = send_browser_push(
        title=title,
        body=body,
        target_url=target_url,
        target_users=target_users,
        created_by=session['username']
    )

    try:
        from app.services.engagement_service import log_admin_action
        con_audit = get_db_connection()
        if con_audit:
            try:
                log_admin_action(
                    con_audit,
                    session.get('username'),
                    'SEND_NOTIFY',
                    'tb_push_logs',
                    target_mode,
                    f"ส่ง Push Notification '{title[:60]}' (โหมด: {target_mode}, สำเร็จ {res.get('sent', 0)}/{res.get('total', 0)} อุปกรณ์)",
                    severity='warning',
                    meta={'title': title, 'target_mode': target_mode, 'target_url': target_url, 'sent': res.get('sent', 0), 'failed': res.get('failed', 0), 'total': res.get('total', 0)}
                )
            finally:
                close_db_connection(con_audit)
    except Exception:
        pass

    if res.get('total', 0) == 0:
        return jsonify({
            'status': 'warning',
            'sent': 0,
            'failed': 0,
            'total': 0,
            'message': 'ยังไม่มีอุปกรณ์ที่กดเปิดรับแจ้งเตือนในกลุ่มเป้าหมายนี้ (กรุณากด "เปิดรับแจ้งเตือนบนเครื่องนี้" ก่อนทดสอบ)'
        })

    return jsonify({
        'status': 'success',
        'sent': res.get('sent', 0),
        'failed': res.get('failed', 0),
        'total': res.get('total', 0),
        'message': f"ส่ง Browser Notification สำเร็จ {res.get('sent', 0)}/{res.get('total', 0)} อุปกรณ์"
    })


@notify_bp.route('/admin/notify/delete_sub', methods=['POST'])
def admin_notify_delete_sub():
    if 'username' not in session or session.get('class') != 'admin':
        return jsonify({'status': 'error', 'message': 'Unauthorized'}), 403
    sub_id = request.form.get('id')
    if sub_id:
        con = get_db_connection()
        try:
            with con.cursor() as cur:
                cur.execute("DELETE FROM tb_push_subscriptions WHERE id = %s", (sub_id,))
                con.commit()
        finally:
            close_db_connection(con)
    return jsonify({'status': 'success'})
