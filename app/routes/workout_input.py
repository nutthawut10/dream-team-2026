from flask import Blueprint, render_template, request, redirect, url_for, session, flash, jsonify
from server import get_db_connection, close_db_connection
from extensions import limiter
from app.services.web_push import notify_admins_push_async
from app.services.engagement_service import ensure_engagement_tables, create_notification
import os
from datetime import datetime, timedelta
from werkzeug.utils import secure_filename
import html
import logging
import threading
import uuid

logger = logging.getLogger(__name__)

# Allowed file extensions
ALLOWED_EXTENSIONS = {'png', 'jpg', 'jpeg', 'gif', 'webp', 'heic', 'heif'}
MAX_FILE_SIZE = 15 * 1024 * 1024  # 15MB per image


def _save_image_heic_safe(file_storage, target_dir: str, filename: str):
    """Save uploaded image; convert iPhone HEIC/HEIF to JPEG for universal browser & OCR compatibility."""
    file_path = os.path.join(target_dir, filename)
    file_storage.save(file_path)
    base, ext = os.path.splitext(filename)
    if ext.lower() in ('.heic', '.heif'):
        try:
            import pillow_heif
            from PIL import Image, ImageOps
            pillow_heif.register_heif_opener()
            jpg_filename = f"{base}.jpg"
            jpg_path = os.path.join(target_dir, jpg_filename)
            with Image.open(file_path) as im:
                ImageOps.exif_transpose(im).convert('RGB').save(jpg_path, format='JPEG', quality=90, optimize=True)
            if os.path.exists(file_path) and file_path != jpg_path:
                try: os.remove(file_path)
                except Exception: pass
            return jpg_path, jpg_filename
        except Exception as e:
            logger.warning(f"HEIC convert fallback for {filename}: {e}")
    return file_path, filename


def _build_safe_image_filename(prefix: str, username: str, original_filename: str) -> str:
    """Build a collision-free filename that always preserves its image extension even for Thai/Unicode names."""
    raw_name = original_filename or 'image.jpg'
    base_part, ext_part = os.path.splitext(raw_name)
    ext = ext_part.lower()
    if ext.lstrip('.') not in ALLOWED_EXTENSIONS:
        ext = '.jpg'
    safe_base = secure_filename(base_part)[:40] or 'workout'
    safe_user = secure_filename(str(username)) or 'user'
    return f"{prefix}_{safe_user}_{safe_base}{ext}"


def allowed_file(filename):
    return '.' in filename and \
           filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS


def validate_file_size(file):
    """Validate file size"""
    file.seek(0, os.SEEK_END)
    file_size = file.tell()
    file.seek(0)
    return file_size <= MAX_FILE_SIZE


def _get_images_folder():
    current_dir = os.path.dirname(os.path.abspath(__file__))
    project_root = os.path.dirname(os.path.dirname(current_dir))
    img_folder = os.path.join(project_root, 'static', 'images')
    os.makedirs(img_folder, exist_ok=True)
    return img_folder


workout = Blueprint('workout', __name__)


@workout.route("/workout_input")
def Workout_input():
    if 'username' not in session:
        return redirect(url_for('user.Login'))

    username = session['username']
    con = None
    try:
        con = get_db_connection()
        if not con:
            raise Exception("Cannot connect to database")

        with con.cursor() as cur:
            # Query member separately so empty tb_announce never locks out users
            cur.execute("SELECT mem_announce FROM tb_member WHERE mem_user = %s LIMIT 1", (username,))
            member_res = cur.fetchone()
            if not member_res:
                flash("ไม่พบข้อมูลสมาชิก")
                return redirect(url_for('user.Login'))

            mem_announce = member_res['mem_announce']

            cur.execute("SELECT ann_topic, ann_detail FROM tb_announce LIMIT 1")
            ann_res = cur.fetchone()
            if ann_res:
                if ann_res.get('ann_detail'):
                    ann_res['ann_detail'] = html.unescape(ann_res['ann_detail'])
                ann_res['mem_announce'] = mem_announce
                datas = [ann_res]
                datas_announce = [ann_res]
            else:
                datas = []
                datas_announce = []

            # Get settings
            cur.execute("SELECT set_actmin, set_lastdate, set_disable_upload FROM tb_setting LIMIT 1")
            setting_res = cur.fetchone()
            set_actmin = float(setting_res['set_actmin']) if setting_res and setting_res.get('set_actmin') is not None else 30
            set_lastdate = int(setting_res['set_lastdate']) if setting_res and setting_res.get('set_lastdate') is not None else 7
            disable_upload = int(setting_res['set_disable_upload']) if setting_res and setting_res.get('set_disable_upload') is not None else 0

            now_dt = datetime.now()
            today_date = now_dt.strftime('%Y-%m-%d')
            min_date = (now_dt - timedelta(days=set_lastdate)).strftime('%Y-%m-%d')

            cur.execute(
                "SELECT DATE_FORMAT(wo_date, '%%Y-%%m-%%d') as d FROM tb_workout_inputdata WHERE mem_user = %s AND wo_date >= %s",
                (username, min_date)
            )
            existing_dates = [r['d'] for r in cur.fetchall() if r.get('d')]

            cur.execute(
                "SELECT mem_user, mem_fname, mem_lname FROM tb_member WHERE mem_status = 1 AND LOWER(mem_user) != LOWER(%s) ORDER BY mem_fname ASC",
                (username,)
            )
            buddy_members = cur.fetchall() or []

        return render_template(
            'workout_input.html',
            headername='บันทึกผลการออกกำลังกาย',
            mem_announce=mem_announce,
            datas=datas,
            datas_announce=datas_announce,
            today_date=today_date,
            min_date=min_date,
            set_actmin=set_actmin,
            set_lastdate=set_lastdate,
            disable_upload=disable_upload,
            existing_dates=existing_dates,
            buddy_members=buddy_members
        )

    except Exception as e:
        logger.error(f"Error in Workout_input: {str(e)}")
        flash("เกิดข้อผิดพลาดในการโหลดข้อมูล")
        return redirect(url_for('user.Login'))
    finally:
        if con:
            close_db_connection(con)


@workout.route("/workout_input_batch", methods=["POST"])
def workout_input_batch():
    """Batch upload endpoint for multiple workout images and dates."""
    username = session.get('username')
    wo_fname = session.get('fname')

    if not username:
        return jsonify({'status': 'error', 'message': 'Session expired กรุณา login ใหม่'}), 401

    files = request.files.getlist('files[]')
    wo_dates = request.form.getlist('wo_date[]')
    wo_times = request.form.getlist('wo_time[]')
    wo_distances = request.form.getlist('wo_distance[]')
    client_ids = request.form.getlist('client_ids[]')

    if not files or len(files) == 0:
        return jsonify({'status': 'error', 'message': 'กรุณาเลือกไฟล์อย่างน้อย 1 ไฟล์'}), 400

    if not (len(files) == len(wo_dates) == len(wo_times) == len(wo_distances)):
        return jsonify({'status': 'error', 'message': 'ข้อมูลที่ส่งมาไม่ครบถ้วนหรือจำนวนไม่ตรงกัน'}), 400

    con = None
    try:
        con = get_db_connection()
        if not con:
            raise Exception("Cannot connect to database")

        with con.cursor() as cur:
            # Check member announcement acknowledgement & fallback fname
            cur.execute("SELECT mem_fname, mem_announce FROM tb_member WHERE mem_user = %s LIMIT 1", (username,))
            member_res = cur.fetchone()
            if not member_res or int(member_res.get('mem_announce', 0)) == 0:
                return jsonify({'status': 'error', 'message': 'กรุณากดรับทราบกติกาประกาศใหม่ก่อนบันทึกข้อมูล'}), 403
            if not wo_fname:
                wo_fname = member_res.get('mem_fname') or username
                session['fname'] = wo_fname

            # Get settings
            cur.execute("SELECT set_actmin, set_lastdate, set_disable_upload, set_notify_upload FROM tb_setting LIMIT 1")
            setting_datas = cur.fetchone()
            set_actmin = float(setting_datas['set_actmin']) if setting_datas and setting_datas.get('set_actmin') is not None else 30
            set_lastdate = int(setting_datas['set_lastdate']) if setting_datas and setting_datas.get('set_lastdate') is not None else 7
            disable_upload = int(setting_datas.get('set_disable_upload', 0) or 0) if setting_datas else 0
            notify_upload = int(setting_datas.get('set_notify_upload', 0) or 0) if setting_datas else 0

            if disable_upload == 1:
                return jsonify({'status': 'error', 'message': 'ระบบปิดรับข้อมูลชั่วคราว'}), 403

            img_folder = _get_images_folder()
            today_only = datetime.now().date()
            results = []
            saved_count = 0
            failed_count = 0
            seen_dates_in_batch = set()
            notify_queue = []

            for idx, file in enumerate(files):
                cid = client_ids[idx] if idx < len(client_ids) else str(idx)
                wo_date = (wo_dates[idx] or '').strip()
                raw_time = wo_times[idx]
                raw_dist = wo_distances[idx]

                # 1. Validate numeric values
                try:
                    wo_time = float(raw_time)
                    wo_distance = float(raw_dist) if raw_dist not in (None, '') else 0.0
                    if wo_time <= 0 or wo_distance < 0:
                        raise ValueError("Negative value")
                except (ValueError, TypeError):
                    failed_count += 1
                    results.append({'client_id': cid, 'success': False, 'wo_date': wo_date, 'message': 'ระยะเวลาหรือระยะทางไม่ถูกต้อง'})
                    continue

                if wo_time < set_actmin:
                    failed_count += 1
                    results.append({'client_id': cid, 'success': False, 'wo_date': wo_date, 'message': f'ออกกำลังกาย < {int(set_actmin) if set_actmin.is_integer() else set_actmin} นาที ไม่ได้!'})
                    continue

                # 2. Validate date
                try:
                    wo_date_only = datetime.strptime(wo_date, '%Y-%m-%d').date()
                    days_diff = (today_only - wo_date_only).days
                except ValueError:
                    failed_count += 1
                    results.append({'client_id': cid, 'success': False, 'wo_date': wo_date, 'message': 'รูปแบบวันที่ไม่ถูกต้อง'})
                    continue

                if days_diff < 0:
                    failed_count += 1
                    results.append({'client_id': cid, 'success': False, 'wo_date': wo_date, 'message': 'กรอกข้อมูลล่วงหน้า ไม่ได้!'})
                    continue

                if days_diff > set_lastdate:
                    failed_count += 1
                    results.append({'client_id': cid, 'success': False, 'wo_date': wo_date, 'message': f'กรอกข้อมูลย้อนหลังเกิน {set_lastdate} วัน ไม่ได้!'})
                    continue

                if wo_date in seen_dates_in_batch:
                    failed_count += 1
                    results.append({'client_id': cid, 'success': False, 'wo_date': wo_date, 'message': 'วันที่ซ้ำกับรายการอื่นในชุดเดียวกัน'})
                    continue

                # 3. Validate file
                if not file or file.filename == '':
                    failed_count += 1
                    results.append({'client_id': cid, 'success': False, 'wo_date': wo_date, 'message': 'ไม่พบไฟล์รูปภาพ'})
                    continue

                if not allowed_file(file.filename):
                    failed_count += 1
                    results.append({'client_id': cid, 'success': False, 'wo_date': wo_date, 'message': 'ไฟล์ต้องเป็น png, jpg, jpeg, gif, webp เท่านั้น'})
                    continue

                if not validate_file_size(file):
                    failed_count += 1
                    results.append({'client_id': cid, 'success': False, 'wo_date': wo_date, 'message': 'ไฟล์มีขนาดใหญ่เกิน 15MB'})
                    continue

                # 4. Check existing data in DB for that date
                cur.execute(
                    "SELECT COUNT(*) as count FROM tb_workout_inputdata WHERE wo_date = %s AND mem_user = %s",
                    (wo_date, username)
                )
                if cur.fetchone()['count'] > 0:
                    failed_count += 1
                    results.append({'client_id': cid, 'success': False, 'wo_date': wo_date, 'message': f'วันที่ {wo_date} มีข้อมูลในระบบแล้ว (บันทึกซ้ำไม่ได้)'})
                    continue

                # 5. Save file with unique name (always preserving extension even for Thai filenames)
                timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
                unique_suffix = uuid.uuid4().hex[:6]
                filename = _build_safe_image_filename(f"{timestamp}_{unique_suffix}", username, file.filename)

                try:
                    file_path, filename = _save_image_heic_safe(file, img_folder, filename)
                    db_path = f"static/images/{filename}"
                    cur.execute(
                        """
                        INSERT INTO tb_workout_inputdata
                        (mem_user, wo_fname, wo_pic, wo_time, wo_date, wo_distance)
                        VALUES (%s, %s, %s, %s, %s, %s)
                        """,
                        (username, wo_fname, db_path, wo_time, wo_date, wo_distance)
                    )
                    new_wo_id = cur.lastrowid
                    con.commit()
                    seen_dates_in_batch.add(wo_date)
                    saved_count += 1
                    results.append({'client_id': cid, 'success': True, 'wo_date': wo_date, 'message': 'บันทึกสำเร็จ'})

                    buddies_raw = request.form.get('buddies', '')
                    buddy_list = [b.strip() for b in buddies_raw.split(',') if b.strip()]
                    if buddy_list and new_wo_id:
                        ensure_engagement_tables(con)
                        for b_user in buddy_list[:10]:
                            try:
                                cur.execute(
                                    "INSERT IGNORE INTO tb_workout_buddies (workout_id, buddy_user) VALUES (%s, %s)",
                                    (new_wo_id, b_user)
                                )
                                create_notification(
                                    con, b_user, username, 'buddy_tag',
                                    f"{wo_fname} แท็กคุณเป็นเพื่อนออกกำลังกาย 🏃",
                                    f"วันที่ {wo_date} ({wo_time} นาที)",
                                    f"/profile/{username}"
                                )
                            except Exception:
                                pass
                        con.commit()

                    if notify_upload == 1:
                        notify_queue.append((wo_date, wo_time, wo_distance, db_path))
                except Exception as item_err:
                    con.rollback()
                    if os.path.exists(file_path):
                        try:
                            os.remove(file_path)
                        except OSError:
                            pass
                    logger.error(f"Batch item save error ({wo_date}): {item_err}")
                    failed_count += 1
                    results.append({'client_id': cid, 'success': False, 'wo_date': wo_date, 'message': 'เกิดข้อผิดพลาดในการบันทึกข้อมูล'})

        # Send LINE/Telegram notifications asynchronously in background thread so uploads never block or timeout
        if notify_queue:
            items_to_notify = list(notify_queue)
            notify_user = username
            notify_fname = wo_fname

            def _notify_bg():
                try:
                    from app.services.line_notify import send_workout_notification, convert_path_to_url
                    for n_date, n_time, n_dist, n_path in items_to_notify:
                        if n_dist > 0:
                            msg = f"🏃‍♂️ มีข้อมูลการออกกำลังกายใหม่!\n👤 {notify_fname} (Username: {notify_user})\n📅 วันที่: {n_date}\n⏱️ เวลา: {n_time} นาที\n📏 ระยะทาง: {n_dist} km"
                        else:
                            msg = f"🏃‍♂️ มีข้อมูลการออกกำลังกายใหม่!\n👤 {notify_fname} (Username: {notify_user})\n📅 วันที่: {n_date}\n⏱️ เวลา: {n_time} นาที"
                        image_url = convert_path_to_url(n_path)
                        send_workout_notification(msg, image_url)
                except Exception as notify_err:
                    logger.error(f"Auto-Notify Batch Error: {notify_err}")

            threading.Thread(target=_notify_bg, daemon=True).start()

        if saved_count > 0:
            notify_admins_push_async(
                'มีผลออกกำลังกายใหม่รอตรวจสอบ 🏃‍♂️',
                f'{wo_fname} ({username}) ส่งผลออกกำลังกาย {saved_count} รายการ',
                '/approval_view',
                created_by=username
            )

        overall_status = 'success' if failed_count == 0 else ('partial' if saved_count > 0 else 'error')
        return jsonify({
            'status': overall_status,
            'saved_count': saved_count,
            'failed_count': failed_count,
            'results': results
        }), 200 if saved_count > 0 else 400

    except Exception as e:
        logger.error(f"Error in workout_input_batch: {str(e)}")
        return jsonify({'status': 'error', 'message': 'เกิดข้อผิดพลาดในระบบ กรุณาลองใหม่'}), 500
    finally:
        if con:
            close_db_connection(con)


@workout.route("/workout_input_adddata", methods=["POST"])
def Workout_input_adddata():
    if request.method == "POST":
        username = session.get('username')
        wo_fname = session.get('fname')

        if not username or not wo_fname:
            flash("Session expired กรุณา login ใหม่")
            return redirect(url_for('user.Login'))

        # Validate form data
        try:
            wo_time = float(request.form.get('wo_time', 0))
            wo_date = request.form.get('wo_date')
            wo_distance = float(request.form.get('wo_distance', 0) or 0)
            if wo_time <= 0 or wo_distance < 0:
                raise ValueError("Invalid negative values")
        except (ValueError, TypeError):
            flash("ข้อมูลไม่ถูกต้อง")
            return redirect(url_for('workout.Workout_input'))

        # Validate date using .date() to avoid midnight/timezone off-by-one errors
        try:
            wo_date_convert = datetime.strptime(wo_date, '%Y-%m-%d').date()
            lastdate_int = (datetime.now().date() - wo_date_convert).days
        except (ValueError, TypeError):
            flash("วันที่ไม่ถูกต้อง")
            return redirect(url_for('workout.Workout_input'))

        # Handle file upload
        if 'files' not in request.files:
            flash("กรุณาเลือกไฟล์")
            return redirect(url_for('workout.Workout_input'))

        file = request.files['files']
        if file.filename == '':
            flash("กรุณาเลือกไฟล์")
            return redirect(url_for('workout.Workout_input'))

        if not allowed_file(file.filename):
            flash("ไฟล์ต้องเป็น png, jpg, jpeg, gif เท่านั้น")
            return redirect(url_for('workout.Workout_input'))

        if not validate_file_size(file):
            flash("ไฟล์ใหญ่เกิน 15MB")
            return redirect(url_for('workout.Workout_input'))

        raw_ext = os.path.splitext(file.filename or '')[1].lower()
        safe_base = secure_filename(file.filename or '')
        if not safe_base or not os.path.splitext(safe_base)[1]:
            safe_base = f"workout{raw_ext or '.jpg'}"
        timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
        filename = f"{timestamp}_{secure_filename(username) or 'user'}_{safe_base}"

        upload_folder = 'static/images'
        img_folder = _get_images_folder()

        try:
            file_path, filename = _save_image_heic_safe(file, img_folder, filename)
            path = f"{upload_folder}/{filename}"
        except Exception as e:
            logger.error(f"File save error: {e}")
            flash("เกิดข้อผิดพลาดในการบันทึกไฟล์")
            return redirect(url_for('workout.Workout_input'))

        con = None
        try:
            con = get_db_connection()
            if not con:
                raise Exception("Cannot connect to database")

            cur = con.cursor()

            # Check existing data
            sql = "SELECT COUNT(*) as count FROM tb_workout_inputdata WHERE wo_date = %s AND mem_user = %s"
            cur.execute(sql, (wo_date, username))
            result = cur.fetchone()

            if result['count'] > 0:
                flash("บันทึกซ้ำวันที่ ไม่ได้!")
                try:
                    os.remove(file_path)
                except OSError:
                    pass
                return redirect(url_for('workout.Workout_input'))

            # Get settings
            sql = "SELECT set_actmin, set_lastdate, set_disable_upload FROM tb_setting LIMIT 1"
            cur.execute(sql)
            setting_datas = cur.fetchone()

            if not setting_datas:
                set_actmin = 30
                set_lastdate = 7
                disable_upload = 0
            else:
                set_actmin = setting_datas['set_actmin']
                set_lastdate = setting_datas['set_lastdate']
                disable_upload = setting_datas.get('set_disable_upload', 0)

            if disable_upload == 1:
                flash("ระบบปิดรับข้อมูลชั่วคราว")
                try:
                    os.remove(file_path)
                except OSError:
                    pass
                return redirect(url_for('workout.Workout_input'))

            if wo_time < set_actmin:
                flash(f"ออกกำลังกาย < {set_actmin} นาที ไม่ได้!")
                try:
                    os.remove(file_path)
                except OSError:
                    pass
                return redirect(url_for('workout.Workout_input'))

            if lastdate_int > set_lastdate:
                flash(f"กรอกข้อมูลย้อนหลัง {set_lastdate} วัน ไม่ได้!")
                try:
                    os.remove(file_path)
                except OSError:
                    pass
                return redirect(url_for('workout.Workout_input'))

            if lastdate_int < 0:
                flash("กรอกข้อมูลล่วงหน้า ไม่ได้!")
                try:
                    os.remove(file_path)
                except OSError:
                    pass
                return redirect(url_for('workout.Workout_input'))

            # Insert data
            sql_insert = """
                INSERT INTO tb_workout_inputdata
                (mem_user, wo_fname, wo_pic, wo_time, wo_date, wo_distance)
                VALUES (%s,%s,%s,%s,%s,%s)
            """
            cur.execute(sql_insert, (username, wo_fname, path, wo_time, wo_date, wo_distance))
            con.commit()

            notify_admins_push_async(
                'มีผลออกกำลังกายใหม่รอตรวจสอบ 🏃‍♂️',
                f'{wo_fname} ({username}) ส่งผลออกกำลังกายวันที่ {wo_date} ({wo_time} นาที)',
                '/approval_view',
                created_by=username
            )

            # --- Line Notify Trigger ---
            try:
                sql_check = "SELECT set_notify_upload FROM tb_setting LIMIT 1"
                cur.execute(sql_check)
                notify_row = cur.fetchone()

                if notify_row and notify_row.get('set_notify_upload') == 1:
                    from app.services.line_notify import send_workout_notification, convert_path_to_url

                    if wo_distance > 0:
                        msg = f"🏃‍♂️ มีข้อมูลการออกกำลังกายใหม่!\n👤 {wo_fname} (Username: {username})\n📅 วันที่: {wo_date}\n⏱️ เวลา: {wo_time} นาที\n📏 ระยะทาง: {wo_distance} km"
                    else:
                        msg = f"🏃‍♂️ มีข้อมูลการออกกำลังกายใหม่!\n👤 {wo_fname} (Username: {username})\n📅 วันที่: {wo_date}\n⏱️ เวลา: {wo_time} นาที"

                    image_url = convert_path_to_url(path)
                    send_workout_notification(msg, image_url)

            except Exception as e:
                logger.error(f"Auto-Notify Error: {e}")

            flash("บันทึกข้อมูล สำเร็จ")
            return redirect(url_for('mydata.mydata_view'))

        except Exception as e:
            logger.error(f"Error in Workout_input_adddata: {str(e)}")
            try:
                if 'file_path' in locals() and os.path.exists(file_path):
                    os.remove(file_path)
            except OSError:
                pass
            flash("เกิดข้อผิดพลาดในการบันทึกข้อมูล")
            return redirect(url_for('workout.Workout_input'))

        finally:
            if con:
                close_db_connection(con)


@workout.route("/api_flask/workout/autofill", methods=["POST"])
@limiter.limit("15 per minute")
def workout_autofill():
    if 'username' not in session:
        return {'status': 'error', 'message': 'Unauthorized'}, 401

    if 'file' not in request.files:
        return {'status': 'error', 'message': 'No file uploaded'}, 400

    file = request.files['file']
    if file.filename == '':
        return {'status': 'error', 'message': 'No file selected'}, 400

    if not allowed_file(file.filename):
        return {'status': 'error', 'message': 'Invalid file type (png, jpg, jpeg, gif, webp only)'}, 400

    if not validate_file_size(file):
        return {'status': 'error', 'message': 'File too large (max 15MB)'}, 400

    file_path = None
    try:
        temp_dir = os.path.join("static", "temp_ai")
        os.makedirs(temp_dir, exist_ok=True)

        filename = _build_safe_image_filename(
            f"temp_{datetime.now().strftime('%H%M%S')}_{uuid.uuid4().hex[:4]}",
            session['username'],
            file.filename
        )
        file_path, filename = _save_image_heic_safe(file, temp_dir, filename)

        engine_pref = (request.form.get('engine') or request.args.get('engine') or 'auto').strip().lower()
        prefer_llm = (engine_pref != 'ocr')

        from app.services.ai_service import extract_workout_data
        result = extract_workout_data(file_path, prefer_llm=prefer_llm)

        return {'status': 'success', 'data': result}

    except Exception as e:
        logger.error(f"Autofill error: {e}")
        return {'status': 'error', 'message': 'AI analysis failed'}, 500
    finally:
        if file_path and os.path.exists(file_path):
            try:
                os.remove(file_path)
            except Exception as cleanup_e:
                logger.error(f"Error during cleanup of temp file {file_path}: {cleanup_e}")
