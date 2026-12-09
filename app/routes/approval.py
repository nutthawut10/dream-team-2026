from flask import Blueprint, render_template ,request, redirect, url_for, session, flash, jsonify
from server import get_db_connection, close_db_connection, HOST, USER, PASS, DATABASE
from app.services.auto_approved import ensure_auto_approve_columns, run_auto_approve_once, STATUS as AUTO_APPROVE_STATUS
from app.services.web_push import send_browser_push_async as _raw_send_browser_push_async


def send_browser_push_async(title, body, target_url='/dashboard', target_users=None, created_by='System'):
    """Route approval/reject notifications via per-function routing ('approval': off/line_group/inapp/both)."""
    try:
        from app.services.line_bot_service import dispatch_event_notification
        dispatch_event_notification(
            'approval',
            title=title,
            message_text=body,
            target_url=target_url,
            target_users=target_users,
            created_by=created_by,
        )
    except Exception:
        _raw_send_browser_push_async(title, body, target_url, target_users=target_users, created_by=created_by)
from app.services.engagement_service import create_notification, log_admin_action
import pymysql
import os

# Local get_db_connection removed, using server.get_db_connection

    

approval = Blueprint('approval',__name__)


def _invalidate_approval_caches():
    try:
        from app.routes.dashboard import invalidate_dashboard_cache
        invalidate_dashboard_cache()
    except Exception:
        pass
    try:
        import sys
        for _mname in ('view', '__main__'):
            _v = sys.modules.get(_mname)
            if _v and hasattr(_v, '_perf_cache') and 'pending_approvals' in _v._perf_cache:
                _v._perf_cache['pending_approvals']['ts'] = 0
    except Exception:
        pass

@approval.route("/approval_view")
def approval_view():
    if 'username' not in session or session.get('class') != 'admin':
        return redirect(url_for('user.Login'))
    
    else:
        con = None
        try:
            con = get_db_connection()
            if not con:
                raise Exception("Cannot connect to database")
                
            ensure_auto_approve_columns(con)
            cur = con.cursor()
            sql = """
                SELECT w.*, COALESCE(m.mem_pic, '') AS mem_pic
                FROM tb_workout_inputdata w
                LEFT JOIN tb_member m ON m.mem_user = w.mem_user
                WHERE w.wo_checking = 0
                ORDER BY w.wo_date DESC
            """
            cur.execute(sql)
            mydata_datas = cur.fetchall()

            # Fetch all health data, prioritize pending
            sql_health = """
                SELECT t1.*, 
                       t2.mem_fname as user_fname, 
                       t2.mem_lname as user_lname, 
                       t2.mem_company, 
                       t2.mem_sex, 
                       t2.mem_age,
                       COALESCE(t2.mem_pic, '') as mem_pic
                FROM tb_health_data as t1
                LEFT JOIN tb_member as t2 ON (LOWER(t1.mem_fname) = LOWER(t2.mem_user) OR LOWER(t1.mem_fname) = LOWER(t2.mem_fname))
                WHERE t1.health_status = 0
                ORDER BY t1.recorded_at DESC
            """
            cur.execute(sql_health)
            health_datas = cur.fetchall()

            cur.execute("SELECT * FROM tb_setting LIMIT 1")
            setting_row = cur.fetchone() or {}
            auto_cfg = {
                'wo_enabled': setting_row.get('set_autoapprove', 'off') == 'on',
                'wo_mode': setting_row.get('set_autoapprove_mode') or 'daily_time',
                'wo_time': setting_row.get('set_autoapprove_time') or '21:00',
                'wo_interval': setting_row.get('set_interval') or '1',
                'wo_last_run': setting_row.get('set_autoapprove_last_run') or '-',
                'health_enabled': setting_row.get('set_health_autoapprove', 'off') == 'on',
                'health_mode': setting_row.get('set_health_autoapprove_mode') or 'daily_time',
                'health_time': setting_row.get('set_health_autoapprove_time') or '21:00',
                'health_interval': setting_row.get('set_health_autoapprove_interval') or '1',
                'health_last_run': setting_row.get('set_health_autoapprove_last_run') or '-',
                'ai_status': setting_row.get('set_ai_status', 'off'),
                'ai_confidence': setting_row.get('set_ai_confidence', 80),
                'scheduler_status': AUTO_APPROVE_STATUS,
            }

            return render_template('approval.html', headername='ตรวจสอบผลการออกกำลังกาย', datas=mydata_datas, health_datas=health_datas, auto_cfg=auto_cfg)
        except Exception as e:
            print(f"Error in approval_view: {str(e)}")
            flash("เกิดข้อผิดพลาดในการโหลดข้อมูล")
            return redirect(url_for('user.Login'))
        finally:
            if con:
                close_db_connection(con)

@approval.route("/approval_approved", methods = ["POST"])
def approval_approved():
    if 'username' not in session or session.get('class') != 'admin':
        flash("ไม่มีสิทธิ์เข้าถึง")
        return redirect(url_for('user.Login'))
    if request.method == "POST":
        id = request.form["id"]
        user_login = session['username']

        con = None
        try:
            con = get_db_connection()
            if not con:
                raise Exception("Cannot connect to database")
                
            cur = con.cursor()
            cur.execute("SELECT mem_user, wo_date FROM tb_workout_inputdata WHERE id = %s LIMIT 1", (id,))
            target_row = cur.fetchone()
            sql = "UPDATE tb_workout_inputdata set wo_checking = 1, wo_approvedby = %s WHERE id = %s"
            cur.execute(sql,(user_login,id))
            con.commit()
            _invalidate_approval_caches()

            if target_row and target_row.get('mem_user'):
                send_browser_push_async(
                    'อนุมัติผลออกกำลังกายแล้ว ✅',
                    f"ผลออกกำลังกายวันที่ {target_row.get('wo_date') or ''} ของคุณได้รับการอนุมัติเรียบร้อยแล้ว",
                    '/mydata_view',
                    target_users=[target_row['mem_user']],
                    created_by=user_login
                )
                create_notification(
                    con, target_row['mem_user'], user_login, 'approve',
                    'อนุมัติผลออกกำลังกายแล้ว ✅',
                    f"กิจกรรมวันที่ {target_row.get('wo_date') or ''} ได้รับการอนุมัติแล้ว",
                    '/mydata_view'
                )
            log_admin_action(con, user_login, 'APPROVE_WORKOUT', 'tb_workout_inputdata', id, f"อนุมัติกิจกรรมของ {target_row.get('mem_user') if target_row else id}")

            flash("Updated ข้อมูลเรียบร้อย")
            return redirect(url_for('approval.approval_view'))
        except Exception as e:
            print(f"Error in approval_approved: {str(e)}")
            flash("เกิดข้อผิดพลาดในการอัพเดทข้อมูล")
            return redirect(url_for('approval.approval_view'))
        finally:
            if con:
                close_db_connection(con)

@approval.route("/approval_cancel", methods = ["POST"])
def approval_cancel():
    if 'username' not in session or session.get('class') != 'admin':
        flash("ไม่มีสิทธิ์เข้าถึง")
        return redirect(url_for('user.Login'))
    if request.method == "POST":
        id = request.form["id"]
        wo_comment = request.form.get("wo_comment", "")
        user_login = session['username']

        con = None
        try:
            con = get_db_connection()
            if not con:
                raise Exception("Cannot connect to database")
                
            cur = con.cursor()
            cur.execute("SELECT mem_user, wo_date FROM tb_workout_inputdata WHERE id = %s LIMIT 1", (id,))
            target_row = cur.fetchone()
            sql = "UPDATE tb_workout_inputdata set wo_checking = 2, wo_comment = %s, wo_approvedby = %s WHERE id = %s"
            cur.execute(sql,(wo_comment,user_login,id))
            con.commit()
            _invalidate_approval_caches()

            if target_row and target_row.get('mem_user'):
                note = wo_comment.strip() if wo_comment else 'กรุณาตรวจสอบและส่งใหม่อีกครั้ง'
                send_browser_push_async(
                    'ผลออกกำลังกายไม่ผ่านการอนุมัติ ❌',
                    f"วันที่ {target_row.get('wo_date') or ''}: {note}",
                    '/mydata_view',
                    target_users=[target_row['mem_user']],
                    created_by=user_login
                )
                create_notification(
                    con, target_row['mem_user'], user_login, 'reject',
                    'ผลออกกำลังกายไม่ผ่านการอนุมัติ ❌',
                    f"วันที่ {target_row.get('wo_date') or ''}: {note}",
                    '/mydata_view'
                )
            log_admin_action(con, user_login, 'REJECT_WORKOUT', 'tb_workout_inputdata', id, f"ไม่อนุมัติกิจกรรมของ {target_row.get('mem_user') if target_row else id}: {wo_comment}")

            flash("Updated ข้อมูลเรียบร้อย")
            return redirect(url_for('approval.approval_view'))
        except Exception as e:
            print(f"Error in approval_cancel: {str(e)}")
            flash("เกิดข้อผิดพลาดในการอัพเดทข้อมูล")
            return redirect(url_for('approval.approval_view'))
        finally:
            if con:
                close_db_connection(con)
    
@approval.route("/approval_all", methods = ["POST"])
def approval_all():
    if 'username' not in session or session.get('class') != 'admin':
        flash("ไม่มีสิทธิ์เข้าถึง")
        return redirect(url_for('user.Login'))
    if request.method == "POST":
        user_login = session['username']

        con = None
        try:
            con = get_db_connection()
            if not con:
                raise Exception("Cannot connect to database")
                
            cur = con.cursor()
            cur.execute("SELECT DISTINCT mem_user FROM tb_workout_inputdata WHERE wo_checking = 0")
            pending_users = [r['mem_user'] for r in (cur.fetchall() or []) if r.get('mem_user')]
            sql = "UPDATE tb_workout_inputdata SET wo_checking = 1, wo_approvedby = %s WHERE wo_checking = 0"
            cur.execute(sql, (user_login,))
            approved_count = cur.rowcount
            con.commit()
            _invalidate_approval_caches()

            if approved_count > 0 and pending_users:
                send_browser_push_async(
                    'อนุมัติผลออกกำลังกายแล้ว ✅',
                    'ผลออกกำลังกายของคุณได้รับการอนุมัติเรียบร้อยแล้ว',
                    '/mydata_view',
                    target_users=pending_users,
                    created_by=user_login
                )

            flash(f"อนุมัติข้อมูลการออกกำลังกายทั้งหมด {approved_count} รายการเรียบร้อย", "success")
            return redirect(url_for('approval.approval_view'))
        except Exception as e:
            print(f"Error in approval_all: {str(e)}")
            flash("เกิดข้อผิดพลาดในการอัพเดทข้อมูล")
            return redirect(url_for('approval.approval_view'))
        finally:
            if con:
                close_db_connection(con)
    
@approval.route("/approval_edit", methods = ["POST"])
def approval_edit():
    if 'username' not in session or session.get('class') != 'admin':
        flash("ไม่มีสิทธิ์เข้าถึง")
        return redirect(url_for('user.Login'))
    if request.method == "POST":
        id = request.form["id"]
        wo_time = request.form["wo_time"]
        wo_date = request.form["wo_date"]
        wo_distance = request.form.get("wo_distance", "0")
        file = request.files.get('files')

        if wo_distance =="":
            wo_distance = 0
        
        con = None
        try:
            con = get_db_connection()
            if not con:
                raise Exception("Cannot connect to database")
                
            cur = con.cursor()
            
            if not file or file.filename == "":
                sql = "UPDATE tb_workout_inputdata set wo_time = %s, wo_date = %s, wo_distance = %s WHERE id = %s"
                cur.execute(sql,(wo_time,wo_date,wo_distance, id))
                con.commit()

            else:
                from werkzeug.utils import secure_filename
                import uuid
                allowed_exts = {'.png', '.jpg', '.jpeg', '.gif', '.webp'}
                safe_name = secure_filename(file.filename)
                ext = os.path.splitext(safe_name)[1].lower()
                if ext not in allowed_exts:
                    flash("ไฟล์ต้องเป็น png, jpg, jpeg, gif หรือ webp เท่านั้น")
                    return redirect(url_for('approval.approval_view'))

                #update with pic
                upload_folder = 'static/images'
                current_dir = os.path.dirname(os.path.abspath(__file__))
                project_root = os.path.dirname(os.path.dirname(current_dir))
                img_folder = os.path.join(project_root, 'static', 'images')
                
                # Create directory if not exists
                os.makedirs(img_folder, exist_ok=True)
                
                unique_name = f"admin_{uuid.uuid4().hex[:8]}_{safe_name}"
                file.save(os.path.join(img_folder, unique_name))
                path = upload_folder + "/" + unique_name

                sql = "UPDATE tb_workout_inputdata set wo_pic = %s, wo_time = %s, wo_date = %s, wo_distance = %s WHERE id = %s"
                cur.execute(sql,(path,wo_time,wo_date,wo_distance,id))
                con.commit()

            flash("บันทึกข้อมูล สำเร็จ")
            return redirect(url_for('approval.approval_view'))
        except Exception as e:
            print(f"Error in approval_edit: {str(e)}")
            flash("เกิดข้อผิดพลาดในการบันทึกข้อมูล")
            return redirect(url_for('approval.approval_view'))
        finally:
            if con:
                close_db_connection(con)

@approval.route("/approval_health_approve", methods=["POST"])
def approval_health_approve():
    if 'username' not in session or session.get('class') != 'admin':
        flash("ไม่มีสิทธิ์เข้าถึง")
        return redirect(url_for('user.Login'))
    if request.method == "POST":
        id = request.form["id"]
        user_login = session['username']

        con = None
        try:
            con = get_db_connection()
            if not con:
                raise Exception("Cannot connect to database")
            
            with con.cursor() as cur:
                cur.execute("SELECT mem_fname FROM tb_health_data WHERE id = %s LIMIT 1", (id,))
                target_row = cur.fetchone()
                sql = "UPDATE tb_health_data SET health_status = 1, health_approvedby = %s WHERE id = %s"
                cur.execute(sql, (user_login, id))
                con.commit()
            from app.utils.health_utils import invalidate_health_cache
            invalidate_health_cache(target_row.get('mem_fname') if target_row else None)
            _invalidate_approval_caches()

            if target_row and target_row.get('mem_fname'):
                send_browser_push_async(
                    'อนุมัติผลตรวจสุขภาพแล้ว 💚',
                    'ข้อมูลสุขภาพของคุณได้รับการอนุมัติเรียบร้อยแล้ว',
                    '/health/my_health',
                    target_users=[target_row['mem_fname']],
                    created_by=user_login
                )
                create_notification(
                    con, target_row['mem_fname'], user_login, 'approve',
                    'อนุมัติผลตรวจสุขภาพแล้ว 💚',
                    'ข้อมูลสุขภาพของคุณได้รับการอนุมัติเรียบร้อยแล้ว',
                    '/health/my_health'
                )

            log_admin_action(con, user_login, 'APPROVE_HEALTH', 'tb_health_data', id, f"อนุมัติผลสุขภาพของ {target_row.get('mem_fname') if target_row else id}")
            flash("อนุมัติผลสุขภาพเรียบร้อย", "success")
        except Exception as e:
            print(f"Error in approval_health_approve: {str(e)}")
            flash("เกิดข้อผิดพลาดในการอัพเดทข้อมูล", "danger")
        finally:
            if con:
                close_db_connection(con)
    return redirect(url_for('approval.approval_view'))

@approval.route("/approval_health_reject", methods=["POST"])
def approval_health_reject():
    if 'username' not in session or session.get('class') != 'admin':
        flash("ไม่มีสิทธิ์เข้าถึง")
        return redirect(url_for('user.Login'))
    if request.method == "POST":
        id = request.form["id"]
        health_comment = request.form.get("health_comment", "")
        user_login = session['username']

        con = None
        try:
            con = get_db_connection()
            if not con:
                raise Exception("Cannot connect to database")
            
            with con.cursor() as cur:
                cur.execute("SELECT mem_fname FROM tb_health_data WHERE id = %s LIMIT 1", (id,))
                target_row = cur.fetchone()
                sql = "UPDATE tb_health_data SET health_status = 2, health_comment = %s, health_approvedby = %s WHERE id = %s"
                cur.execute(sql, (health_comment, user_login, id))
                con.commit()
            from app.utils.health_utils import invalidate_health_cache
            invalidate_health_cache(target_row.get('mem_fname') if target_row else None)
            _invalidate_approval_caches()

            if target_row and target_row.get('mem_fname'):
                note = health_comment.strip() if health_comment else 'กรุณาตรวจสอบข้อมูลอีกครั้ง'
                send_browser_push_async(
                    'ผลตรวจสุขภาพไม่ผ่านการอนุมัติ ❌',
                    f'หมายเหตุ: {note}',
                    '/health/my_health',
                    target_users=[target_row['mem_fname']],
                    created_by=user_login
                )
                create_notification(
                    con, target_row['mem_fname'], user_login, 'reject',
                    'ผลตรวจสุขภาพไม่ผ่านการอนุมัติ ❌',
                    f'หมายเหตุ: {note}',
                    '/health/my_health'
                )

            log_admin_action(con, user_login, 'REJECT_HEALTH', 'tb_health_data', id, f"ไม่อนุมัติผลสุขภาพของ {target_row.get('mem_fname') if target_row else id}: {health_comment}")
            flash("ไม่อนุมัติผลสุขภาพเรียบร้อย", "success")
        except Exception as e:
            print(f"Error in approval_health_reject: {str(e)}")
            flash("เกิดข้อผิดพลาดในการอัพเดทข้อมูล", "danger")
        finally:
            if con:
                close_db_connection(con)
    return redirect(url_for('approval.approval_view'))


@approval.route("/approval_health_all", methods=["POST"])
def approval_health_all():
    if 'username' not in session or session.get('class') != 'admin':
        flash("ไม่มีสิทธิ์เข้าถึง", "danger")
        return redirect(url_for('user.Login'))
    user_login = session['username']

    con = None
    try:
        con = get_db_connection()
        if not con:
            raise Exception("Cannot connect to database")

        with con.cursor() as cur:
            cur.execute("SELECT DISTINCT mem_fname FROM tb_health_data WHERE health_status = 0")
            pending_users = [r['mem_fname'] for r in (cur.fetchall() or []) if r.get('mem_fname')]
            sql = "UPDATE tb_health_data SET health_status = 1, health_approvedby = %s WHERE health_status = 0"
            cur.execute(sql, (user_login,))
            approved_count = cur.rowcount
            con.commit()
        from app.utils.health_utils import invalidate_health_cache
        invalidate_health_cache()
        _invalidate_approval_caches()

        if approved_count > 0 and pending_users:
            send_browser_push_async(
                'อนุมัติผลตรวจสุขภาพแล้ว 💚',
                'ข้อมูลสุขภาพของคุณได้รับการอนุมัติเรียบร้อยแล้ว',
                '/health/my_health',
                target_users=pending_users,
                created_by=user_login
            )

        flash(f"อนุมัติผลตรวจสุขภาพทั้งหมด {approved_count} รายการเรียบร้อย", "success")
    except Exception as e:
        print(f"Error in approval_health_all: {str(e)}")
        flash("เกิดข้อผิดพลาดในการอัพเดทข้อมูล", "danger")
    finally:
        if con:
            close_db_connection(con)
    return redirect(url_for('approval.approval_view'))


@approval.route("/approval_auto_approve_settings", methods=["POST"])
def approval_auto_approve_settings():
    if 'username' not in session or session.get('class') != 'admin':
        return jsonify({'status': 'error', 'message': 'ไม่มีสิทธิ์เข้าถึง'}), 403

    wo_enabled = 'on' if request.form.get('wo_enabled') in ('on', '1', 'true') else 'off'
    wo_mode = request.form.get('wo_mode', 'daily_time')
    if wo_mode not in ('daily_time', 'interval'):
        wo_mode = 'daily_time'
    wo_time = (request.form.get('wo_time') or '21:00').strip()[:5]
    try:
        wo_interval = str(max(0.1, float(request.form.get('wo_interval') or 1)))
    except (ValueError, TypeError):
        wo_interval = '1'
    wo_ai_filter = 'on' if request.form.get('wo_ai_filter') in ('on', '1', 'true') else 'off'

    health_enabled = 'on' if request.form.get('health_enabled') in ('on', '1', 'true') else 'off'
    health_mode = request.form.get('health_mode', 'daily_time')
    if health_mode not in ('daily_time', 'interval'):
        health_mode = 'daily_time'
    health_time = (request.form.get('health_time') or '21:00').strip()[:5]
    try:
        health_interval = str(max(0.1, float(request.form.get('health_interval') or 1)))
    except (ValueError, TypeError):
        health_interval = '1'

    con = None
    try:
        con = get_db_connection()
        if not con:
            raise Exception("Cannot connect to database")
        ensure_auto_approve_columns(con)

        with con.cursor() as cur:
            cur.execute("SELECT id, set_autoapprove_time, set_health_autoapprove_time FROM tb_setting LIMIT 1")
            row = cur.fetchone()
            if not row:
                return jsonify({'status': 'error', 'message': 'ไม่พบข้อมูลการตั้งค่าระบบ'}), 404

            reset_wo_last = ", set_autoapprove_daily_done = NULL" if row.get('set_autoapprove_time') != wo_time else ""
            reset_h_last = ", set_health_autoapprove_daily_done = NULL" if row.get('set_health_autoapprove_time') != health_time else ""

            sql = f"""
                UPDATE tb_setting
                SET set_autoapprove = %s,
                    set_autoapprove_mode = %s,
                    set_autoapprove_time = %s,
                    set_interval = %s,
                    set_ai_status = %s,
                    set_health_autoapprove = %s,
                    set_health_autoapprove_mode = %s,
                    set_health_autoapprove_time = %s,
                    set_health_autoapprove_interval = %s
                    {reset_wo_last}
                    {reset_h_last}
                WHERE id = %s
            """
            cur.execute(sql, (
                wo_enabled, wo_mode, wo_time, wo_interval, wo_ai_filter,
                health_enabled, health_mode, health_time, health_interval,
                row['id']
            ))
            con.commit()

        return jsonify({
            'status': 'success',
            'message': 'บันทึกการตั้งค่า Auto Approve เรียบร้อยแล้ว'
        })
    except Exception as e:
        print(f"Error in approval_auto_approve_settings: {str(e)}")
        return jsonify({'status': 'error', 'message': 'ไม่สามารถบันทึกการตั้งค่า Auto Approve ได้'}), 500
    finally:
        if con:
            close_db_connection(con)


@approval.route("/approval_auto_approve_run", methods=["POST"])
def approval_auto_approve_run():
    if 'username' not in session or session.get('class') != 'admin':
        return jsonify({'status': 'error', 'message': 'ไม่มีสิทธิ์เข้าถึง'}), 403

    target = request.form.get('target', 'both')
    if target not in ('both', 'workout', 'health'):
        target = 'both'

    res = run_auto_approve_once(target=target, force=True)
    wo_cnt = res.get('workout_approved', 0)
    wo_skipped = res.get('workout_skipped_ai', 0)
    ai_conf = res.get('ai_confidence', 80)
    h_cnt = res.get('health_approved', 0)

    if target == 'workout':
        msg = f'รัน Auto Approve ออกกำลังกายสำเร็จ: อนุมัติ {wo_cnt} รายการ'
        if wo_skipped > 0:
            msg += f' (ข้าม {wo_skipped} รายการเนื่องจากคะแนน AI ต่ำกว่าเกณฑ์ {ai_conf}%)'
    elif target == 'health':
        msg = f'รัน Auto Approve ตรวจสุขภาพสำเร็จ: อนุมัติ {h_cnt} รายการ'
    else:
        msg = f'รัน Auto Approve สำเร็จ: ออกกำลังกาย {wo_cnt} รายการ, สุขภาพ {h_cnt} รายการ'
        if wo_skipped > 0:
            msg += f' (ข้าม {wo_skipped} รายการเนื่องจากคะแนน AI < {ai_conf}%)'

    return jsonify({
        'status': 'success',
        'workout_approved': wo_cnt,
        'workout_skipped_ai': wo_skipped,
        'health_approved': h_cnt,
        'message': msg
    })