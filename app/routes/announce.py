from datetime import datetime
from flask import Blueprint, render_template, request, redirect, url_for, session, flash, jsonify
from server import get_db_connection, close_db_connection
from app.services.web_push import send_browser_push_async
import html as html_lib
import re

announce = Blueprint('announce', __name__)


def ensure_announce_history_schema(con):
    """Ensure tb_announce_history exists and seed initial active record from tb_announce if empty."""
    with con.cursor() as cur:
        cur.execute("""
            CREATE TABLE IF NOT EXISTS tb_announce_history (
                id INT AUTO_INCREMENT PRIMARY KEY,
                ann_year INT NOT NULL,
                ann_topic VARCHAR(255) NOT NULL,
                ann_detail LONGTEXT NOT NULL,
                is_active TINYINT(1) NOT NULL DEFAULT 0,
                created_by VARCHAR(100) DEFAULT '',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
                INDEX idx_ann_year (ann_year),
                INDEX idx_ann_active (is_active)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
        """)
        con.commit()

        cur.execute("SELECT COUNT(*) AS cnt FROM tb_announce_history")
        cnt = (cur.fetchone() or {}).get('cnt', 0)
        if cnt == 0:
            cur.execute("SELECT ann_topic, ann_detail FROM tb_announce ORDER BY id ASC LIMIT 1")
            cur_ann = cur.fetchone()
            if cur_ann:
                cur.execute(
                    """
                    INSERT INTO tb_announce_history (ann_year, ann_topic, ann_detail, is_active, created_by)
                    VALUES (%s, %s, %s, 1, 'System')
                    """,
                    (datetime.now().year, cur_ann.get('ann_topic') or 'ประกาศ', cur_ann.get('ann_detail') or '')
                )
                con.commit()


def _sync_active_to_tb_announce(cur, topic: str, detail: str):
    """Keep tb_announce (id=1) synchronized for /dashboard, /mydata_view, and /workout_input."""
    cur.execute("SELECT id FROM tb_announce ORDER BY id ASC LIMIT 1")
    row = cur.fetchone()
    if row:
        cur.execute(
            "UPDATE tb_announce SET ann_topic = %s, ann_detail = %s WHERE id = %s",
            (topic, detail, row['id'])
        )
    else:
        cur.execute(
            "INSERT INTO tb_announce (ann_topic, ann_detail) VALUES (%s, %s)",
            (topic, detail)
        )
    try:
        from view import invalidate_announcement_cache
        invalidate_announcement_cache()
    except Exception:
        pass


@announce.route("/announce_view")
def Announce_view():
    if 'username' not in session or session.get('class') != 'admin':
        return redirect(url_for('user.Login'))

    con = None
    try:
        con = get_db_connection()
        if not con:
            raise Exception("Cannot connect to database")

        ensure_announce_history_schema(con)
        with con.cursor() as cur:
            cur.execute("SELECT * FROM tb_announce ORDER BY id ASC LIMIT 1")
            datas = cur.fetchall()

            cur.execute("SELECT * FROM tb_announce_history ORDER BY is_active DESC, ann_year DESC, updated_at DESC, id DESC")
            history_list = cur.fetchall() or []

            # Year options for filter & selector
            cur_year = datetime.now().year
            years_set = {cur_year - 1, cur_year, cur_year + 1}
            for h in history_list:
                if h.get('ann_year'):
                    years_set.add(int(h['ann_year']))
                dt = h.get('updated_at') or h.get('created_at')
                h['date_label'] = dt.strftime('%d/%m/%Y %H:%M') if hasattr(dt, 'strftime') else str(dt or '')
                plain = re.sub(r'<[^>]+>', ' ', html_lib.unescape(h.get('ann_detail') or ''))
                h['plain_preview'] = re.sub(r'\s+', ' ', plain).strip()[:120]

            year_options = sorted(years_set, reverse=True)

            # Member Acknowledgment stats
            cur.execute("""
                SELECT mem_user, mem_fname, mem_lname, mem_company, mem_announce
                FROM tb_member
                WHERE mem_status = 1
                ORDER BY mem_announce ASC, mem_fname ASC
            """)
            members_ack = cur.fetchall() or []
            ack_done = sum(1 for m in members_ack if int(m.get('mem_announce') or 0) == 1)
            ack_total = len(members_ack)
            ack_pending = [m for m in members_ack if int(m.get('mem_announce') or 0) == 0]
            ack_percent = round((ack_done / ack_total) * 100, 1) if ack_total > 0 else 0

        return render_template(
            'announce.html',
            headername='จัดการประกาศ',
            datas=datas,
            history_list=history_list,
            year_options=year_options,
            current_year=cur_year,
            ack_done=ack_done,
            ack_total=ack_total,
            ack_percent=ack_percent,
            ack_pending=ack_pending
        )
    except Exception as e:
        print(f"Error in Announce_view: {str(e)}")
        flash("เกิดข้อผิดพลาดในการโหลดข้อมูล")
        return redirect(url_for('dashboard.Dashboarddata'))
    finally:
        if con:
            close_db_connection(con)


@announce.route("/updated_announce", methods=["POST"])
def Updated_announce():
    if 'username' not in session or session.get('class') != 'admin':
        flash("ไม่มีสิทธิ์เข้าถึง")
        return redirect(url_for('user.Login'))

    topic = (request.form.get("topic") or "").strip()
    detail = request.form.get('ckeditor') or ''
    if not topic:
        flash("กรุณากรอกหัวข้อประกาศ")
        return redirect(url_for('announce.Announce_view'))

    try:
        ann_year = int(request.form.get('ann_year') or datetime.now().year)
    except (ValueError, TypeError):
        ann_year = datetime.now().year

    save_mode = request.form.get('save_mode', 'new_history')  # 'update_id' | 'new_history'
    history_id = request.form.get('history_id', '').strip()
    set_active = request.form.get('set_active', 'on') == 'on'
    reset_ack = request.form.get('know') == 'know'
    send_push = request.form.get('send_push') == 'on'

    con = None
    try:
        con = get_db_connection()
        if not con:
            raise Exception("Cannot connect to database")

        ensure_announce_history_schema(con)
        with con.cursor() as cur:
            if set_active:
                cur.execute("UPDATE tb_announce_history SET is_active = 0")

            if save_mode == 'update_id' and history_id.isdigit():
                cur.execute(
                    """
                    UPDATE tb_announce_history
                    SET ann_year = %s, ann_topic = %s, ann_detail = %s,
                        is_active = %s, created_by = %s
                    WHERE id = %s
                    """,
                    (ann_year, topic, detail, 1 if set_active else 0, session['username'], int(history_id))
                )
            else:
                cur.execute(
                    """
                    INSERT INTO tb_announce_history (ann_year, ann_topic, ann_detail, is_active, created_by)
                    VALUES (%s, %s, %s, %s, %s)
                    """,
                    (ann_year, topic, detail, 1 if set_active else 0, session['username'])
                )

            if set_active:
                _sync_active_to_tb_announce(cur, topic, detail)

            if reset_ack:
                cur.execute("UPDATE tb_member SET mem_announce = '0'")

            con.commit()

        try:
            from app.services.engagement_service import log_admin_action
            log_admin_action(
                con,
                session.get('username'),
                'UPDATE_ANNOUNCE',
                'tb_announce_history',
                history_id or ann_year,
                f"บันทึกประกาศปี {ann_year}: '{topic[:80]}' (Active: {'ใช่' if set_active else 'ไม่'}, รีเซ็ตการรับทราบ: {'ใช่' if reset_ack else 'ไม่'})",
                severity='warning',
                meta={'ann_year': ann_year, 'topic': topic, 'save_mode': save_mode, 'set_active': set_active, 'reset_ack': reset_ack, 'send_push': send_push}
            )
        except Exception:
            pass

        if send_push:
            try:
                from app.services.line_bot_service import dispatch_event_notification
                dispatch_event_notification(
                    'announce',
                    title=f"📢 ประกาศใหม่ ({ann_year}): {topic}"[:180],
                    message_text="มีประกาศและกติกาใหม่ กรุณาเข้ามาตรวจสอบและกดรับทราบครับ",
                    target_url='/dashboard',
                    target_users=None,
                    created_by=session['username'],
                    con=con,
                )
            except Exception:
                send_browser_push_async(
                    f"ประกาศใหม่ ({ann_year}): {topic}"[:180],
                    "มีประกาศและกติกาใหม่ กรุณาเข้ามาตรวจสอบและกดรับทราบครับ",
                    '/dashboard',
                    target_users=None,
                    created_by=session['username']
                )

        flash("บันทึกประกาศและจัดเก็บประวัติเรียบร้อยแล้ว")
        return redirect(url_for('announce.Announce_view'))
    except Exception as e:
        print(f"Error in Updated_announce: {str(e)}")
        flash("เกิดข้อผิดพลาดในการบันทึกข้อมูล")
        return redirect(url_for('announce.Announce_view'))
    finally:
        if con:
            close_db_connection(con)


@announce.route("/announce/activate/<int:history_id>", methods=["POST"])
def activate_announce_history(history_id):
    if 'username' not in session or session.get('class') != 'admin':
        return jsonify({'status': 'error', 'message': 'Unauthorized'}), 403

    reset_ack = request.form.get('reset_ack') == '1'
    con = None
    try:
        con = get_db_connection()
        if not con:
            return jsonify({'status': 'error', 'message': 'DB error'}), 500
        ensure_announce_history_schema(con)

        with con.cursor() as cur:
            cur.execute("SELECT * FROM tb_announce_history WHERE id = %s LIMIT 1", (history_id,))
            row = cur.fetchone()
            if not row:
                return jsonify({'status': 'error', 'message': 'ไม่พบประวัติประกาศ'}), 404

            cur.execute("UPDATE tb_announce_history SET is_active = 0")
            cur.execute("UPDATE tb_announce_history SET is_active = 1 WHERE id = %s", (history_id,))
            _sync_active_to_tb_announce(cur, row['ann_topic'], row['ann_detail'])
            if reset_ack:
                cur.execute("UPDATE tb_member SET mem_announce = '0'")
            con.commit()

        try:
            from app.services.engagement_service import log_admin_action
            log_admin_action(
                con,
                session.get('username'),
                'ACTIVATE_ANNOUNCE',
                'tb_announce_history',
                history_id,
                f"เปิดใช้งานประกาศหลัก: '{row['ann_topic'][:80]}' (รีเซ็ตการรับทราบ: {'ใช่' if reset_ack else 'ไม่'})",
                severity='success',
                meta={'history_id': history_id, 'topic': row['ann_topic'], 'reset_ack': reset_ack}
            )
        except Exception:
            pass

        return jsonify({'status': 'success', 'message': f"ตั้ง '{row['ann_topic']}' เป็นประกาศหลักเรียบร้อยแล้ว"})
    except Exception as e:
        print(f"Error activating announce history: {e}")
        return jsonify({'status': 'error', 'message': 'เกิดข้อผิดพลาด'}), 500
    finally:
        if con:
            close_db_connection(con)


@announce.route("/announce/delete/<int:history_id>", methods=["POST"])
def delete_announce_history(history_id):
    if 'username' not in session or session.get('class') != 'admin':
        return jsonify({'status': 'error', 'message': 'Unauthorized'}), 403

    con = None
    try:
        con = get_db_connection()
        if not con:
            return jsonify({'status': 'error', 'message': 'DB error'}), 500
        ensure_announce_history_schema(con)

        with con.cursor() as cur:
            cur.execute("SELECT is_active FROM tb_announce_history WHERE id = %s LIMIT 1", (history_id,))
            row = cur.fetchone()
            if not row:
                return jsonify({'status': 'error', 'message': 'ไม่พบรายการ'}), 404
            if int(row.get('is_active') or 0) == 1:
                return jsonify({'status': 'error', 'message': 'ไม่สามารถลบประกาศที่กำลังใช้งานอยู่ได้'}), 400
            cur.execute("DELETE FROM tb_announce_history WHERE id = %s", (history_id,))
            con.commit()

        return jsonify({'status': 'success'})
    except Exception as e:
        print(f"Error deleting announce history: {e}")
        return jsonify({'status': 'error', 'message': 'เกิดข้อผิดพลาด'}), 500
    finally:
        if con:
            close_db_connection(con)


@announce.route("/announcecheck", methods=["POST"])
def Announce_check():
    if 'username' not in session:
        return redirect(url_for('user.Login'))

    username = session['username']
    checked = request.form.get("know", "dont know")

    con = None
    try:
        if checked == 'know':
            con = get_db_connection()
            if not con:
                raise Exception("Cannot connect to database")

            with con.cursor() as cur:
                cur.execute("UPDATE tb_member SET mem_announce = %s WHERE mem_user = %s", ('1', username))
                con.commit()

        return redirect(url_for('workout.Workout_input'))
    except Exception as e:
        print(f"Error in Announce_check: {str(e)}")
        return redirect(url_for('workout.Workout_input'))
    finally:
        if con:
            close_db_connection(con)
