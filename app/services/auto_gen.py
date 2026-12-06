from flask import Blueprint, render_template, request, redirect, url_for, session, flash, jsonify
from werkzeug.utils import secure_filename
from server import get_db_connection, close_db_connection
import threading
import time
import random
import os
import uuid
from datetime import datetime, timedelta
import logging

logger = logging.getLogger(__name__)

auto_gen = Blueprint('auto_gen', __name__)

ALLOWED_GEN_EXTS = {'.png', '.jpg', '.jpeg', '.gif', '.webp'}


def _get_project_root():
    return os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


_wo_hide_col_ready = False


def _ensure_workout_hide_column(conn):
    """Ensure wo_hide_tx column exists on tb_workout_inputdata (cached per process)."""
    global _wo_hide_col_ready
    if _wo_hide_col_ready:
        return
    try:
        with conn.cursor() as cur:
            cur.execute("SHOW COLUMNS FROM tb_workout_inputdata LIKE 'wo_hide_tx'")
            if not cur.fetchone():
                cur.execute("ALTER TABLE tb_workout_inputdata ADD COLUMN wo_hide_tx TINYINT(1) NOT NULL DEFAULT 0")
                conn.commit()
            _wo_hide_col_ready = True
    except Exception as e:
        logger.warning(f"Could not ensure wo_hide_tx column: {e}")


def _get_image_pool():
    """Return list of relative static/images/... paths from existing workout images."""
    root = _get_project_root()
    img_dir = os.path.join(root, 'static', 'images')
    pool = []
    if os.path.exists(img_dir):
        for fname in os.listdir(img_dir):
            ext = os.path.splitext(fname)[1].lower()
            if ext in ALLOWED_GEN_EXTS and not fname.startswith('default_'):
                pool.append(f"static/images/{fname}")
    return pool


def _pick_workout_image(cur, mem_user, img_mode, custom_img_path=None, all_pool=None):
    """Select an evidence image path according to the chosen generation strategy."""
    if img_mode == 'custom' and custom_img_path:
        return custom_img_path

    if img_mode == 'user_history':
        try:
            cur.execute(
                """
                SELECT wo_pic FROM tb_workout_inputdata
                WHERE mem_user = %s AND wo_pic IS NOT NULL AND wo_pic != ''
                ORDER BY RAND() LIMIT 1
                """,
                (mem_user,)
            )
            row = cur.fetchone()
            if row and row.get('wo_pic'):
                return row['wo_pic']
        except Exception as img_err:
            logger.warning(f"User history image lookup failed: {img_err}")

    if img_mode in ('user_history', 'all_pool'):
        pool = all_pool if all_pool is not None else _get_image_pool()
        if pool:
            return random.choice(pool)

    default_path = os.path.join(_get_project_root(), 'static', 'images', 'default_workout.png')
    if os.path.exists(default_path):
        return 'static/images/default_workout.png'
    return 'static/login_logo.png'


# --- Background Task ---
def run_auto_gen_task():
    """Background task to check and run auto-generation of data."""
    logger.info("Starting Auto Gen Task...")
    # Ensure schema column on startup
    try:
        init_conn = get_db_connection()
        if init_conn:
            _ensure_workout_hide_column(init_conn)
            close_db_connection(init_conn)
    except Exception:
        pass

    while True:
        conn = None
        try:
            now = datetime.now()
            seconds_to_sleep = 60 - now.second
            time.sleep(seconds_to_sleep)

            check_time = datetime.now()
            current_time = check_time.strftime("%H:%M")
            current_date = check_time.strftime("%Y-%m-%d")

            conn = get_db_connection()
            if not conn:
                logger.error("Auto Gen Task: Cannot connect to DB")
                time.sleep(5)
                continue

            with conn.cursor() as cur:
                sql = """
                    SELECT * FROM tb_auto_gen_config 
                    WHERE enabled = 1 
                    AND auto_time <= %s 
                    AND (last_run_date IS NULL OR last_run_date < %s)
                """
                cur.execute(sql, (current_time, current_date))
                configs = cur.fetchall()

                for config in configs:
                    user_to_run = config['mem_user']
                    logger.info(f"Auto Gen Running for {user_to_run}")
                    process_auto_gen(user_to_run, conn)

                    update_sql = "UPDATE tb_auto_gen_config SET last_run_date = %s WHERE id = %s"
                    cur.execute(update_sql, (current_date, config['id']))
                    conn.commit()

        except Exception as e:
            logger.error(f"Error in Auto Gen Task: {e}")
            time.sleep(30)
        finally:
            if conn:
                close_db_connection(conn)


def process_auto_gen(username, conn=None):
    """Generates and inserts a single daily workout record for a user."""
    should_close_conn = False
    if not conn:
        conn = get_db_connection()
        should_close_conn = True

    try:
        _ensure_workout_hide_column(conn)
        distance = round(random.uniform(3.0, 10.0), 2)
        duration = random.randint(30, 90)
        today = datetime.now().strftime("%Y-%m-%d")

        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) as count FROM tb_workout_inputdata WHERE mem_user = %s AND wo_date = %s", (username, today))
            if cur.fetchone()['count'] > 0:
                logger.info(f"Data already exists for {username} today. Skipping.")
                return

            img_path = _pick_workout_image(cur, username, 'user_history')
            cur.execute("SELECT mem_fname FROM tb_member WHERE mem_user = %s", (username,))
            res = cur.fetchone()
            fname = res['mem_fname'] if res else username

            insert_sql = """
                INSERT INTO tb_workout_inputdata
                (mem_user, wo_fname, wo_pic, wo_time, wo_date, wo_distance, wo_checking, wo_approvedby, wo_comment, wo_hide_tx)
                VALUES (%s, %s, %s, %s, %s, %s, 1, 'AutoBot', 'Auto Generated', 0)
            """
            cur.execute(insert_sql, (username, fname, img_path, duration, today, distance))
            conn.commit()
            logger.info(f"Auto Gen Success for {username}")

    except Exception as e:
        logger.error(f"Error process_auto_gen: {e}")
    finally:
        if should_close_conn and conn:
            close_db_connection(conn)


# --- Routes ---

@auto_gen.route("/admin/auto_gen")
def auto_gen_view():
    if 'username' not in session or session.get('class') != 'admin':
        return redirect(url_for('user.Login'))

    conn = get_db_connection()
    try:
        _ensure_workout_hide_column(conn)
        cur = conn.cursor()

        cur.execute("SELECT mem_user, mem_fname, mem_lname, mem_company, mem_status FROM tb_member ORDER BY mem_fname")
        members = cur.fetchall()

        cur.execute("""
            SELECT c.*, m.mem_fname, m.mem_lname
            FROM tb_auto_gen_config c
            LEFT JOIN tb_member m ON c.mem_user = m.mem_user
            ORDER BY c.created_at DESC
        """)
        configs = cur.fetchall()

        cur.execute("""
            SELECT id, mem_user, wo_fname, wo_pic, wo_time, wo_date, wo_distance,
                   wo_checking, wo_approvedby, wo_comment, COALESCE(wo_hide_tx, 0) as wo_hide_tx,
                   wo_datetimestamp
            FROM tb_workout_inputdata
            WHERE wo_approvedby IN ('AdminGen', 'AdminManual', 'AutoBot')
               OR wo_comment LIKE '[GEN]%%'
            ORDER BY id DESC
            LIMIT 40
        """)
        recent_generated = cur.fetchall()

        pool_count = len(_get_image_pool())
        now_date = datetime.now().strftime('%Y-%m-%d')

        return render_template(
            'admin/auto_gen.html',
            headername='Workout Generator Studio',
            members=members,
            configs=configs,
            recent_generated=recent_generated,
            pool_count=pool_count,
            now_date=now_date
        )
    except Exception as e:
        logger.error(f"Error loading auto gen view: {e}")
        flash("เกิดข้อผิดพลาดในการโหลดข้อมูล", "danger")
        return redirect(url_for('dashboard.Dashboarddata'))
    finally:
        close_db_connection(conn)


@auto_gen.route("/admin/auto_gen/generate", methods=['POST'])
def batch_generate():
    if 'username' not in session or session.get('class') != 'admin':
        return jsonify({'status': 'error', 'message': 'ไม่มีสิทธิ์เข้าถึง'}), 403

    mem_users = request.form.getlist('mem_users[]') or request.form.getlist('mem_users')
    if not mem_users:
        single_user = (request.form.get('mem_user') or '').strip()
        if single_user:
            mem_users = [single_user]
    mem_users = [u.strip() for u in mem_users if u and u.strip()]

    if not mem_users:
        return jsonify({'status': 'error', 'message': 'กรุณาเลือกสมาชิกอย่างน้อย 1 คน'}), 400

    try:
        count = max(1, min(200, int(request.form.get('count', 1))))
    except (ValueError, TypeError):
        count = 1

    date_mode = request.form.get('date_mode', 'backward')  # backward | forward | random_range
    today_dt = datetime.now().date()
    try:
        start_dt = datetime.strptime((request.form.get('start_date') or '').strip(), '%Y-%m-%d').date()
    except ValueError:
        start_dt = today_dt - timedelta(days=30)
    try:
        end_dt = datetime.strptime((request.form.get('end_date') or '').strip(), '%Y-%m-%d').date()
    except ValueError:
        end_dt = today_dt

    if start_dt > end_dt:
        start_dt, end_dt = end_dt, start_dt

    weekday_filter = request.form.get('weekday_filter', 'all')  # all | weekdays | weekends
    skip_existing = request.form.get('skip_existing', '1') == '1'

    try:
        min_time = max(1, float(request.form.get('min_time', 30)))
        max_time = max(min_time, float(request.form.get('max_time', 60)))
    except (ValueError, TypeError):
        min_time, max_time = 30.0, 60.0

    dist_mode = request.form.get('dist_mode', 'random')  # random | auto_from_time | zero
    try:
        min_dist = max(0.0, float(request.form.get('min_dist', 3.0)))
        max_dist = max(min_dist, float(request.form.get('max_dist', 8.0)))
    except (ValueError, TypeError):
        min_dist, max_dist = 3.0, 8.0

    img_mode = request.form.get('img_mode', 'user_history')  # user_history | all_pool | custom | default
    hide_tx = 1 if request.form.get('hide_tx', '1') == '1' else 0
    wo_checking = 1 if request.form.get('wo_checking', '1') == '1' else 0
    send_notify = request.form.get('send_notify', '0') == '1'
    wo_comment = (request.form.get('wo_comment') or '').strip() or '[GEN] Admin Generated'
    if not wo_comment.startswith('[GEN]'):
        wo_comment = f"[GEN] {wo_comment}"
    wo_comment = wo_comment[:195]

    # Handle optional custom uploaded image
    custom_img_path = None
    if img_mode == 'custom':
        custom_file = request.files.get('custom_image')
        if custom_file and custom_file.filename:
            ext = os.path.splitext(custom_file.filename)[1].lower()
            if ext not in ALLOWED_GEN_EXTS:
                return jsonify({'status': 'error', 'message': 'ไฟล์รูปต้องเป็น png, jpg, jpeg, gif หรือ webp เท่านั้น'}), 400
            img_dir = os.path.join(_get_project_root(), 'static', 'images')
            os.makedirs(img_dir, exist_ok=True)
            safe_base = secure_filename(os.path.splitext(custom_file.filename)[0])[:30] or 'custom'
            fname = f"gen_{datetime.now().strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}_{safe_base}{ext}"
            custom_file.save(os.path.join(img_dir, fname))
            custom_img_path = f"static/images/{fname}"
        else:
            img_mode = 'all_pool'

    def _matches_weekday(dt):
        wd = dt.weekday()  # 0=Mon .. 6=Sun
        if weekday_filter == 'weekdays':
            return wd < 5
        if weekday_filter == 'weekends':
            return wd >= 5
        return True

    conn = None
    try:
        conn = get_db_connection()
        if not conn:
            raise Exception("Cannot connect to database")
        _ensure_workout_hide_column(conn)

        all_pool = _get_image_pool() if img_mode in ('user_history', 'all_pool') else []
        created_total = 0
        skipped_total = 0
        created_records = []
        notify_items = []

        with conn.cursor() as cur:
            for mem_user in mem_users:
                cur.execute("SELECT mem_fname FROM tb_member WHERE mem_user = %s LIMIT 1", (mem_user,))
                m_row = cur.fetchone()
                if not m_row:
                    continue
                wo_fname = m_row.get('mem_fname') or mem_user

                existing_dates = set()
                if skip_existing:
                    cur.execute(
                        "SELECT DATE_FORMAT(wo_date, '%%Y-%%m-%%d') AS d FROM tb_workout_inputdata WHERE mem_user = %s",
                        (mem_user,)
                    )
                    existing_dates = {r['d'] for r in cur.fetchall() if r.get('d')}

                # Build candidate dates according to date_mode
                chosen_dates = []
                if date_mode == 'random_range':
                    pool_dates = []
                    cur_d = start_dt
                    while cur_d <= end_dt:
                        d_str = cur_d.strftime('%Y-%m-%d')
                        if _matches_weekday(cur_d) and (not skip_existing or d_str not in existing_dates):
                            pool_dates.append(d_str)
                        cur_d += timedelta(days=1)
                    random.shuffle(pool_dates)
                    chosen_dates = sorted(pool_dates[:count], reverse=True)
                elif date_mode == 'forward':
                    cur_d = start_dt
                    max_scan = 730
                    scanned = 0
                    while len(chosen_dates) < count and scanned < max_scan:
                        d_str = cur_d.strftime('%Y-%m-%d')
                        if _matches_weekday(cur_d) and (not skip_existing or d_str not in existing_dates):
                            chosen_dates.append(d_str)
                        cur_d += timedelta(days=1)
                        scanned += 1
                else:  # backward from end_dt
                    cur_d = end_dt
                    max_scan = 730
                    scanned = 0
                    while len(chosen_dates) < count and scanned < max_scan:
                        d_str = cur_d.strftime('%Y-%m-%d')
                        if _matches_weekday(cur_d) and (not skip_existing or d_str not in existing_dates):
                            chosen_dates.append(d_str)
                        cur_d -= timedelta(days=1)
                        scanned += 1

                if len(chosen_dates) < count:
                    skipped_total += (count - len(chosen_dates))

                for wo_date_str in chosen_dates:
                    wo_time = int(round(random.uniform(min_time, max_time)))
                    if dist_mode == 'zero':
                        wo_distance = 0.0
                    elif dist_mode == 'auto_from_time':
                        # ~6.5 - 9.5 min/km realistic pace
                        pace = random.uniform(6.5, 9.5)
                        wo_distance = round(wo_time / pace, 2)
                    else:
                        wo_distance = round(random.uniform(min_dist, max_dist), 2)

                    img_path = _pick_workout_image(cur, mem_user, img_mode, custom_img_path, all_pool)

                    approved_by = 'AdminGen' if wo_checking == 1 else '-'
                    cur.execute(
                        """
                        INSERT INTO tb_workout_inputdata
                        (mem_user, wo_fname, wo_pic, wo_time, wo_date, wo_distance, wo_checking, wo_approvedby, wo_comment, wo_hide_tx)
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                        """,
                        (mem_user, wo_fname, img_path, wo_time, wo_date_str, wo_distance, wo_checking, approved_by, wo_comment, hide_tx)
                    )
                    new_id = cur.lastrowid
                    created_total += 1
                    created_records.append({
                        'id': new_id,
                        'mem_user': mem_user,
                        'wo_fname': wo_fname,
                        'wo_date': wo_date_str,
                        'wo_time': wo_time,
                        'wo_distance': wo_distance,
                        'wo_pic': img_path,
                        'wo_hide_tx': hide_tx,
                        'wo_checking': wo_checking,
                    })
                    if send_notify:
                        notify_items.append((mem_user, wo_fname, wo_date_str, wo_time, wo_distance, img_path))

            conn.commit()

        if send_notify and notify_items:
            def _notify_bg():
                try:
                    from app.services.line_notify import send_workout_notification, convert_path_to_url
                    for u_id, u_fname, n_date, n_time, n_dist, n_pic in notify_items[:15]:
                        msg = f"🏃‍♂️ มีข้อมูลการออกกำลังกายใหม่!\n👤 {u_fname} (Username: {u_id})\n📅 วันที่: {n_date}\n⏱️ เวลา: {n_time} นาที"
                        if n_dist > 0:
                            msg += f"\n📏 ระยะทาง: {n_dist} km"
                        send_workout_notification(msg, convert_path_to_url(n_pic))
                except Exception as ne:
                    logger.error(f"Batch gen notify error: {ne}")

            threading.Thread(target=_notify_bg, daemon=True).start()

        return jsonify({
            'status': 'success',
            'created_count': created_total,
            'skipped_count': skipped_total,
            'records': created_records[:30],
            'message': f"สร้างข้อมูลการออกกำลังกายสำเร็จ {created_total} รายการ" + (f" (ข้าม {skipped_total} รายการเนื่องจากไม่มีวันว่างในช่วงที่เลือก)" if skipped_total else "")
        })
    except Exception as e:
        logger.error(f"Error in batch_generate: {e}")
        return jsonify({'status': 'error', 'message': 'เกิดข้อผิดพลาดในการสร้างข้อมูล กรุณาลองใหม่อีกครั้ง'}), 500
    finally:
        if conn:
            close_db_connection(conn)


@auto_gen.route("/admin/auto_gen/delete_generated", methods=['POST'])
def delete_generated():
    if 'username' not in session or session.get('class') != 'admin':
        return jsonify({'status': 'error', 'message': 'ไม่มีสิทธิ์เข้าถึง'}), 403

    rec_id = request.form.get('id')
    mode = request.form.get('mode', 'single')  # single | clear_all_gen
    conn = None
    try:
        conn = get_db_connection()
        with conn.cursor() as cur:
            if mode == 'clear_all_gen':
                cur.execute("""
                    DELETE FROM tb_workout_inputdata
                    WHERE wo_approvedby IN ('AdminGen', 'AdminManual', 'AutoBot')
                       OR wo_comment LIKE '[GEN]%%'
                """)
                deleted = cur.rowcount
            elif rec_id:
                cur.execute("DELETE FROM tb_workout_inputdata WHERE id = %s", (rec_id,))
                deleted = cur.rowcount
            else:
                deleted = 0
            conn.commit()
        return jsonify({'status': 'success', 'deleted': deleted})
    except Exception as e:
        logger.error(f"Error deleting generated record: {e}")
        return jsonify({'status': 'error', 'message': 'ลบข้อมูลไม่สำเร็จ'}), 500
    finally:
        if conn:
            close_db_connection(conn)


@auto_gen.route("/admin/auto_gen/add", methods=['POST'])
def add_config():
    if 'username' not in session or session.get('class') != 'admin':
        return redirect(url_for('user.Login'))

    mem_user = request.form.get('mem_user')
    auto_time = request.form.get('auto_time')

    if not mem_user or not auto_time:
        flash("กรุณากรอกข้อมูลให้ครบถ้วน", "warning")
        return redirect(url_for('auto_gen.auto_gen_view'))

    conn = get_db_connection()
    try:
        cur = conn.cursor()
        cur.execute("SELECT id FROM tb_auto_gen_config WHERE mem_user = %s", (mem_user,))
        existing = cur.fetchone()

        if existing:
            cur.execute("UPDATE tb_auto_gen_config SET auto_time = %s, enabled = 1 WHERE mem_user = %s", (auto_time, mem_user))
        else:
            cur.execute("INSERT INTO tb_auto_gen_config (mem_user, auto_time) VALUES (%s, %s)", (mem_user, auto_time))

        conn.commit()
        flash("บันทึกการตั้งค่า Auto Daily เรียบร้อย", "success")
    except Exception as e:
        logger.error(f"Error saving config: {e}")
        flash("เกิดข้อผิดพลาด", "danger")
    finally:
        close_db_connection(conn)

    return redirect(url_for('auto_gen.auto_gen_view'))


@auto_gen.route("/admin/auto_gen/toggle", methods=['POST'])
def toggle_config():
    if 'username' not in session or session.get('class') != 'admin':
        return redirect(url_for('user.Login'))
    config_id = request.form.get('id')
    conn = get_db_connection()
    try:
        cur = conn.cursor()
        cur.execute("UPDATE tb_auto_gen_config SET enabled = IF(enabled = 1, 0, 1) WHERE id = %s", (config_id,))
        conn.commit()
        flash("สลับสถานะเรียบร้อย", "success")
    except Exception as e:
        logger.error(f"Error toggling config: {e}")
        flash("เกิดข้อผิดพลาด", "danger")
    finally:
        close_db_connection(conn)
    return redirect(url_for('auto_gen.auto_gen_view'))


@auto_gen.route("/admin/auto_gen/delete", methods=['POST'])
def delete_config():
    if 'username' not in session or session.get('class') != 'admin':
        return redirect(url_for('user.Login'))

    config_id = request.form.get('id')

    conn = get_db_connection()
    try:
        cur = conn.cursor()
        cur.execute("DELETE FROM tb_auto_gen_config WHERE id = %s", (config_id,))
        conn.commit()
        flash("ลบการตั้งค่าเรียบร้อย", "success")
    except Exception as e:
        logger.error(f"Error delete config: {e}")
        flash("เกิดข้อผิดพลาด", "danger")
    finally:
        close_db_connection(conn)

    return redirect(url_for('auto_gen.auto_gen_view'))


@auto_gen.route("/admin/auto_gen/manual", methods=['POST'])
def manual_input():
    if 'username' not in session or session.get('class') != 'admin':
        return redirect(url_for('user.Login'))

    mem_user = request.form.get('mem_user')
    date = request.form.get('date')
    time_min = request.form.get('time')
    distance = request.form.get('distance') or 0

    if not mem_user or not date or not time_min:
        flash("กรุณากรอกข้อมูลให้ครบถ้วน", "warning")
        return redirect(url_for('auto_gen.auto_gen_view'))

    conn = get_db_connection()
    try:
        _ensure_workout_hide_column(conn)
        with conn.cursor() as cur:
            img_path = _pick_workout_image(cur, mem_user, 'user_history')
            cur.execute("SELECT mem_fname FROM tb_member WHERE mem_user = %s", (mem_user,))
            res = cur.fetchone()
            fname = res['mem_fname'] if res else mem_user

            sql = """
                INSERT INTO tb_workout_inputdata
                (mem_user, wo_fname, wo_pic, wo_time, wo_date, wo_distance, wo_checking, wo_approvedby, wo_comment, wo_hide_tx)
                VALUES (%s, %s, %s, %s, %s, %s, 1, 'AdminManual', '[GEN] Admin Created', 0)
            """
            cur.execute(sql, (mem_user, fname, img_path, time_min, date, distance))
        conn.commit()
        flash("สร้างข้อมูลเรียบร้อย", "success")

    except Exception as e:
        logger.error(f"Error manual input: {e}")
        flash("เกิดข้อผิดพลาดในการบันทึกข้อมูล กรุณาลองใหม่อีกครั้ง", "danger")
    finally:
        close_db_connection(conn)

    return redirect(url_for('auto_gen.auto_gen_view'))
