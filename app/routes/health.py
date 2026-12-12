from flask import Blueprint, render_template, request, redirect, url_for, session, flash, jsonify
from datetime import datetime, timedelta
from server import get_db_connection, close_db_connection, execute_query
import logging
from app.utils.common import timeout
from extensions import limiter

logger = logging.getLogger(__name__)

def safe_float(val):
    try:
        return float(val)
    except (ValueError, TypeError):
        return 0.0

def safe_int(val):
    try:
        return int(val)
    except (ValueError, TypeError):
        return 0


health = Blueprint('health', __name__)

@health.route("/health/input", methods=['GET', 'POST'])
def health_input():
    if 'username' not in session:
        return redirect(url_for('user.Login'))
    
    if request.method == 'POST':
        is_ajax = (request.headers.get('X-Requested-With') == 'XMLHttpRequest' or request.form.get('ajax') == '1')
        con = None
        try:
            mem_fname = session['username']
            weight = request.form.get('weight')
            bp_sys = request.form.get('bp_sys')
            bp_dia = request.form.get('bp_dia')
            body_fat = request.form.get('body_fat')
            muscle_mass = request.form.get('muscle_mass')
            visceral_fat = request.form.get('visceral_fat')
            bmr = request.form.get('bmr')
            metabolic_age = request.form.get('metabolic_age')
            recorded_at = request.form.get('recorded_at')
            
            # Determine Action and Status
            action = request.form.get('action')
            # If draft, status=3. If save (default), status=0
            health_status = 3 if action == 'draft' else 0

            # Conversion Logic for Muscle Mass
            muscle_mass_unit = request.form.get('muscle_mass_unit', 'pct')
            if muscle_mass_unit == 'kg' and muscle_mass and weight:
                try:
                    mm_kg = float(muscle_mass)
                    w_kg = float(weight)
                    if w_kg > 0:
                        muscle_mass = (mm_kg / w_kg) * 100
                        # Round to 1 decimal place
                        muscle_mass = round(muscle_mass, 1)
                except ValueError:
                    pass # Keep original value if conversion fails

            # Validation: Only strict validation if NOT draft
            if health_status == 0:
                required_fields = {
                    'Weight': weight,
                    'Systolic BP': bp_sys,
                    'Diastolic BP': bp_dia,
                    'Body Fat': body_fat,
                    'Muscle Mass': muscle_mass,
                    'Visceral Fat': visceral_fat,
                    'BMR': bmr,
                    'Metabolic Age': metabolic_age
                }
                
                missing = [k for k, v in required_fields.items() if not v]
                if missing:
                    msg = f'กรุณากรอกข้อมูลให้ครบ: {", ".join(missing)}'
                    if is_ajax:
                        return jsonify({'status': 'error', 'message': msg}), 400
                    flash(msg, 'danger')
                    return redirect(url_for('health.health_input'))

            # Handle File Upload (strict image allowlist + Pillow validation to prevent Stored XSS)
            health_pic_path = None
            if 'health_pic' in request.files:
                file = request.files['health_pic']
                if file and file.filename != '':
                    import os, uuid, re
                    from PIL import Image, ImageOps
                    try:
                        import pillow_heif
                        pillow_heif.register_heif_opener()
                    except Exception:
                        pass
                    raw_ext = os.path.splitext(file.filename or '')[1].lower()
                    allowed_exts = {'.png', '.jpg', '.jpeg', '.gif', '.webp', '.heic', '.heif'}
                    if raw_ext not in allowed_exts:
                        msg = 'รองรับเฉพาะไฟล์รูปภาพ JPG, PNG, GIF, WEBP, HEIC เท่านั้น'
                        if is_ajax:
                            return jsonify({'status': 'error', 'message': msg}), 400
                        flash(msg, 'danger')
                        return redirect(url_for('health.health_input'))
                    raw_bytes = file.read()
                    if len(raw_bytes) > 15 * 1024 * 1024:
                        msg = 'ขนาดรูปภาพต้องไม่เกิน 15 MB'
                        if is_ajax:
                            return jsonify({'status': 'error', 'message': msg}), 400
                        flash(msg, 'danger')
                        return redirect(url_for('health.health_input'))
                    project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
                    upload_folder = os.path.join(project_root, 'static', 'images', 'health')
                    os.makedirs(upload_folder, exist_ok=True)
                    safe_user = re.sub(r'[^A-Za-z0-9_-]', '_', str(session.get('username') or 'member'))
                    out_name = f"health_{safe_user}_{datetime.now().strftime('%Y%m%d%H%M%S')}_{uuid.uuid4().hex[:6]}.jpg"
                    out_path = os.path.join(upload_folder, out_name)
                    try:
                        import io as _io
                        with Image.open(_io.BytesIO(raw_bytes)) as im:
                            ImageOps.exif_transpose(im).convert('RGB').save(out_path, format='JPEG', quality=92, optimize=True)
                    except Exception:
                        msg = 'ไฟล์ที่อัปโหลดไม่ใช่รูปภาพที่ถูกต้อง'
                        if is_ajax:
                            return jsonify({'status': 'error', 'message': msg}), 400
                        flash(msg, 'danger')
                        return redirect(url_for('health.health_input'))
                    health_pic_path = f"static/images/health/{out_name}"

            con = get_db_connection()
            if not con:
                msg = 'ไม่สามารถเชื่อมต่อฐานข้อมูลได้ กรุณาลองใหม่'
                if is_ajax:
                    return jsonify({'status': 'error', 'message': msg}), 500
                flash(msg, 'danger')
                return redirect(url_for('health.health_input'))
            with con.cursor() as cursor:
                sql = """
                    INSERT INTO tb_health_data 
                    (mem_fname, weight, bp_sys, bp_dia, body_fat, muscle_mass, visceral_fat, bmr, metabolic_age, recorded_at, health_pic, health_status)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """
                cursor.execute(sql, (
                    mem_fname, 
                    safe_float(weight),
                    safe_int(bp_sys),
                    safe_int(bp_dia),
                    safe_float(body_fat),
                    safe_float(muscle_mass),
                    safe_int(visceral_fat),
                    safe_int(bmr),
                    safe_int(metabolic_age),
                    recorded_at.replace("T", " ") if recorded_at else datetime.now(),
                    health_pic_path,
                    health_status
                ))
                con.commit()
            from app.utils.health_utils import invalidate_health_cache
            invalidate_health_cache(mem_fname)
            
            ok_msg = 'บันทึกแบบร่างข้อมูลสุขภาพเรียบร้อยแล้ว' if health_status == 3 else 'บันทึกข้อมูลสุขภาพเรียบร้อยแล้ว (ซิงก์ไปที่ My Health และ Face Studio อัตโนมัติ)'
            if is_ajax:
                return jsonify({
                    'status': 'success',
                    'message': ok_msg,
                    'health_status': health_status,
                    'my_health_url': url_for('health.my_health')
                })
            if health_status == 3:
                flash('Health data drafted successfully!', 'info')
            else:
                flash('Health data saved successfully!', 'success')
            return redirect(url_for('health.my_health'))
            
        except Exception as e:
            logger.error(f"Error saving health data: {e}")
            if is_ajax:
                return jsonify({'status': 'error', 'message': 'เกิดข้อผิดพลาดในการบันทึกข้อมูลสุขภาพ'}), 500
            flash('เกิดข้อผิดพลาดในการบันทึกข้อมูลสุขภาพ', 'danger')
            return redirect(url_for('health.health_input'))
        finally:
            close_db_connection(con)
    
    # GET Request: Show form
    return render_template('health/input.html', headername='Daily Health Input')

@health.route("/health/edit/<int:id>", methods=['GET', 'POST'])
def edit_health(id):
    if 'username' not in session:
        return redirect(url_for('user.Login'))
        
    mem_fname = session['username']
    con = None
    
    try:
        con = get_db_connection()
        if not con:
            flash("ไม่สามารถเชื่อมต่อฐานข้อมูลได้ กรุณาลองใหม่", "danger")
            return redirect(url_for('health.my_health'))
        
        # Check ownership first
        with con.cursor() as cursor:
            cursor.execute("SELECT * FROM tb_health_data WHERE id = %s AND mem_fname = %s", (id, mem_fname))
            record = cursor.fetchone()
            
        if not record:
            flash("Record not found or access denied.", "danger")
            return redirect(url_for('health.my_health'))
            
        if request.method == 'POST':
            try:
                weight = request.form.get('weight')
                bp_sys = request.form.get('bp_sys')
                bp_dia = request.form.get('bp_dia')
                body_fat = request.form.get('body_fat')
                muscle_mass = request.form.get('muscle_mass')
                visceral_fat = request.form.get('visceral_fat')
                bmr = request.form.get('bmr')
                metabolic_age = request.form.get('metabolic_age')
                recorded_at = request.form.get('recorded_at')

                # Determine Action and Status
                action = request.form.get('action')
                # If draft, status=3. If save (default), status=0
                health_status = 3 if action == 'draft' else 0

                # Conversion Logic for Muscle Mass
                muscle_mass_unit = request.form.get('muscle_mass_unit', 'pct')
                if muscle_mass_unit == 'kg' and muscle_mass and weight:
                    try:
                        mm_kg = float(muscle_mass)
                        w_kg = float(weight)
                        if w_kg > 0:
                            muscle_mass = (mm_kg / w_kg) * 100
                            # Round to 1 decimal place
                            muscle_mass = round(muscle_mass, 1)
                    except ValueError:
                        pass # Keep original value if conversion fails (validation will catch it)

                # Validation: Only strict validation if NOT draft
                if health_status == 0:
                    required_fields = {
                        'Weight': weight,
                        'Systolic BP': bp_sys,
                        'Diastolic BP': bp_dia,
                        'Body Fat': body_fat,
                        'Muscle Mass': muscle_mass,
                        'Visceral Fat': visceral_fat,
                        'BMR': bmr,
                        'Metabolic Age': metabolic_age
                    }
                    
                    missing = [k for k, v in required_fields.items() if not v]
                    if missing:
                        flash(f'Please fill in all required fields: {", ".join(missing)}', 'danger')
                        return redirect(url_for('health.edit_health', id=id))
                
                # Handle File Upload (strict image allowlist + Pillow validation to prevent Stored XSS)
                health_pic_path = record.get('health_pic') # Default to existing
                if 'health_pic' in request.files:
                    file = request.files['health_pic']
                    if file and file.filename != '':
                        import os, uuid, re, io as _io
                        from PIL import Image, ImageOps
                        try:
                            import pillow_heif
                            pillow_heif.register_heif_opener()
                        except Exception:
                            pass
                        raw_ext = os.path.splitext(file.filename or '')[1].lower()
                        allowed_exts = {'.png', '.jpg', '.jpeg', '.gif', '.webp', '.heic', '.heif'}
                        if raw_ext not in allowed_exts:
                            flash('รองรับเฉพาะไฟล์รูปภาพ JPG, PNG, GIF, WEBP, HEIC เท่านั้น', 'danger')
                            return redirect(url_for('health.edit_health', id=id))
                        raw_bytes = file.read()
                        if len(raw_bytes) > 15 * 1024 * 1024:
                            flash('ขนาดรูปภาพต้องไม่เกิน 15 MB', 'danger')
                            return redirect(url_for('health.edit_health', id=id))
                        project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
                        upload_folder = os.path.join(project_root, 'static', 'images', 'health')
                        os.makedirs(upload_folder, exist_ok=True)
                        safe_user = re.sub(r'[^A-Za-z0-9_-]', '_', str(session.get('username') or 'member'))
                        out_name = f"health_{safe_user}_{datetime.now().strftime('%Y%m%d%H%M%S')}_{uuid.uuid4().hex[:6]}.jpg"
                        out_path = os.path.join(upload_folder, out_name)
                        try:
                            with Image.open(_io.BytesIO(raw_bytes)) as im:
                                ImageOps.exif_transpose(im).convert('RGB').save(out_path, format='JPEG', quality=92, optimize=True)
                        except Exception:
                            flash('ไฟล์ที่อัปโหลดไม่ใช่รูปภาพที่ถูกต้อง', 'danger')
                            return redirect(url_for('health.edit_health', id=id))
                        health_pic_path = f"static/images/health/{out_name}"

                with con.cursor() as cursor:
                    sql = """
                        UPDATE tb_health_data 
                        SET weight=%s, bp_sys=%s, bp_dia=%s, body_fat=%s, muscle_mass=%s, 
                            visceral_fat=%s, bmr=%s, metabolic_age=%s, recorded_at=%s, health_pic=%s,
                            health_status=%s, health_approvedby=NULL, health_comment=NULL
                        WHERE id=%s AND mem_fname=%s
                    """
                    cursor.execute(sql, (
                        safe_float(weight),
                        safe_int(bp_sys),
                        safe_int(bp_dia),
                        safe_float(body_fat),
                        safe_float(muscle_mass),
                        safe_int(visceral_fat),
                        safe_int(bmr),
                        safe_int(metabolic_age),
                        recorded_at.replace("T", " ") if recorded_at else datetime.now(),
                        health_pic_path,
                        health_status,
                        id,
                        mem_fname
                    ))
                    con.commit()
                from app.utils.health_utils import invalidate_health_cache
                invalidate_health_cache(mem_fname)
                
                if health_status == 3:
                     flash('Health data drafted successfully!', 'info')
                else:
                     flash('Health data updated successfully!', 'success')
                return redirect(url_for('health.my_health'))
                
            except Exception as e:
                logger.error(f"Error updating health data: {e}")
                flash("เกิดข้อผิดพลาดในการอัปเดตข้อมูลสุขภาพ", "danger")
                
        # GET: Show form with pre-filled data
        return render_template('health/input.html', headername='Edit Health Data', record=record)
        
    except Exception as e:
        logger.error(f"Error in edit_health: {e}")
        flash("เกิดข้อผิดพลาดในการโหลดข้อมูลสุขภาพ", "danger")
        return redirect(url_for('health.my_health'))
    finally:
        close_db_connection(con)

@health.route("/health/delete/<int:id>", methods=['POST'])
def delete_health(id):
    if 'username' not in session:
        return redirect(url_for('user.Login'))
        
    mem_fname = session['username']
    con = None
    
    try:
        con = get_db_connection()
        if not con:
            flash("ไม่สามารถเชื่อมต่อฐานข้อมูลได้ กรุณาลองใหม่", "danger")
            return redirect(url_for('health.my_health'))
        with con.cursor() as cursor:
            # Check if exists and belongs to user
            cursor.execute("SELECT id FROM tb_health_data WHERE id = %s AND mem_fname = %s", (id, mem_fname))
            if not cursor.fetchone():
                flash("Record not found or access denied.", "danger")
            else:
                cursor.execute("DELETE FROM tb_health_data WHERE id = %s AND mem_fname = %s", (id, mem_fname))
                con.commit()
                from app.utils.health_utils import invalidate_health_cache
                invalidate_health_cache(mem_fname)
                flash("Record deleted successfully.", "success")
                
    except Exception as e:
        logger.error(f"Error deleting health data: {e}")
        flash("เกิดข้อผิดพลาดในการลบข้อมูลสุขภาพ", "danger")
    finally:
        close_db_connection(con)
        
    return redirect(url_for('health.my_health'))

@health.route("/health/my_health")
@timeout(30)
def my_health():
    if 'username' not in session:
        return redirect(url_for('user.Login'))
    
    mem_fname = session['username']
    cur_year = datetime.now().year
    raw_year = (request.args.get('year') or str(cur_year)).strip().lower()
    if raw_year == 'all':
        selected_year = 'all'
    else:
        try:
            selected_year = int(raw_year)
        except (ValueError, TypeError):
            selected_year = cur_year

    con = None
    try:
        con = get_db_connection()
        if not con:
            flash("ไม่สามารถเชื่อมต่อฐานข้อมูลได้ กรุณาลองใหม่", "danger")
            return redirect(url_for('dashboard.Dashboarddata'))
        with con.cursor() as cursor:
            # Available years for this member
            cursor.execute("""
                SELECT DISTINCT YEAR(recorded_at) AS y
                FROM tb_health_data
                WHERE mem_fname = %s AND recorded_at IS NOT NULL
                ORDER BY y DESC
            """, (mem_fname,))
            year_list = [int(r['y']) for r in (cursor.fetchall() or []) if r.get('y')]
            if cur_year not in year_list:
                year_list.insert(0, cur_year)
            if selected_year != 'all' and selected_year not in year_list:
                year_list.append(selected_year)
            year_list = sorted(set(year_list), reverse=True)

            if selected_year == 'all':
                cursor.execute("""
                    SELECT * FROM tb_health_data 
                    WHERE mem_fname = %s 
                    ORDER BY recorded_at DESC LIMIT 120
                """, (mem_fname,))
                history = cursor.fetchall() or []
            else:
                cursor.execute("""
                    SELECT * FROM tb_health_data 
                    WHERE mem_fname = %s AND YEAR(recorded_at) = %s
                    ORDER BY recorded_at DESC
                """, (mem_fname, selected_year))
                history = cursor.fetchall() or []

            # Exclude drafts (status=3) when computing KPI latest & previous comparison
            non_drafts = [r for r in history if r.get('health_status') != 3]
            latest = dict(non_drafts[0]) if non_drafts else (dict(history[0]) if history else None)
            prev_record = non_drafts[1] if len(non_drafts) > 1 else None

            # Progressive fill: pull the latest non-null value per metric across recent rows
            # so partial auto-synced rows (e.g. BP arrived first, Body Fat later) always show complete cards!
            if latest and len(non_drafts) > 1:
                fill_fields = (
                    'weight', 'body_fat', 'muscle_mass', 'visceral_fat',
                    'bp_sys', 'bp_dia', 'bmr', 'metabolic_age',
                    'heart_rate_avg', 'resting_hr', 'spo2_pct', 'sleep_min', 'water_ml', 'source_app',
                )
                for field in fill_fields:
                    if latest.get(field) is None or latest.get(field) == '':
                        for rec in non_drafts[1:]:
                            val = rec.get(field)
                            if val is not None and val != '':
                                latest[field] = val
                                break

            from app.services.engagement_service import ensure_engagement_tables
            ensure_engagement_tables(con)
            cursor.execute("SELECT * FROM tb_health_goals WHERE LOWER(mem_user) = LOWER(%s) LIMIT 1", (mem_fname,))
            health_goal = cursor.fetchone() or {}
            
        return render_template('health/my_health.html', 
                             headername='My Health Dashboard',
                             latest=latest,
                             prev_record=prev_record,
                             history=history,
                             health_goal=health_goal,
                             year_list=year_list,
                             selected_year=selected_year)
    except Exception as e:
        logger.error(f"Error loading health dashboard: {e}")
        flash("เกิดข้อผิดพลาดในการโหลดข้อมูลสุขภาพ", 'danger')
        return redirect(url_for('dashboard.Dashboarddata'))
    finally:
        close_db_connection(con)

@health.route("/health/api/history")
@limiter.limit("30 per minute")
def health_history_api():
    if 'username' not in session:
        return jsonify({'error': 'Unauthorized'}), 401
    
    mem_fname = session['username']
    raw_year = (request.args.get('year') or '').strip().lower()
    year_int = None
    if raw_year and raw_year != 'all':
        try:
            year_int = int(raw_year)
        except (ValueError, TypeError):
            year_int = None
    
    con = None
    try:
        con = get_db_connection()
        if not con:
            return jsonify({'error': 'Database unavailable'}), 503
        with con.cursor() as cursor:
            if year_int is not None:
                cursor.execute("""
                    SELECT DATE_FORMAT(recorded_at, '%%Y-%%m-%%d') as date,
                           DATE_FORMAT(recorded_at, '%%H:%%i') as time,
                           weight, body_fat, muscle_mass, bp_sys, bp_dia,
                           visceral_fat, bmr, metabolic_age, health_pic
                    FROM tb_health_data 
                    WHERE mem_fname = %s AND YEAR(recorded_at) = %s
                      AND (health_status IS NULL OR health_status != 3)
                    ORDER BY recorded_at ASC
                """, (mem_fname, year_int))
            else:
                cursor.execute("""
                    SELECT DATE_FORMAT(recorded_at, '%%Y-%%m-%%d') as date,
                           DATE_FORMAT(recorded_at, '%%H:%%i') as time,
                           weight, body_fat, muscle_mass, bp_sys, bp_dia,
                           visceral_fat, bmr, metabolic_age, health_pic
                    FROM tb_health_data 
                    WHERE mem_fname = %s
                      AND (health_status IS NULL OR health_status != 3)
                    ORDER BY recorded_at ASC
                """, (mem_fname,))
            data = cursor.fetchall()
            
        return jsonify(data)
    except Exception as e:
        logger.error(f"Health API Error: {e}")
        return jsonify({'error': 'Failed to load health history'}), 500
    finally:
        close_db_connection(con)


@health.route("/health/api/weight_predict")
@limiter.limit("15 per minute")
@timeout(20)
def api_weight_predict():
    """High-accuracy Multi-Signal ML Ensemble Weight Prediction API (Hall-NIH + Damped Holt + Huber ML)."""
    if 'username' not in session:
        return jsonify({'status': 'error', 'message': 'Unauthorized'}), 401

    try:
        months = max(1, min(24, int(request.args.get('months') or 3)))
    except (ValueError, TypeError):
        months = 3

    con = None
    try:
        con = get_db_connection()
        if not con:
            return jsonify({'status': 'error', 'message': 'Database unavailable'}), 503
        from app.services.weight_predictor import predict_user_weight
        res = predict_user_weight(con, session['username'], months_ahead=months)
        return jsonify(res)
    except Exception as e:
        logger.error(f"Weight predict API error: {e}")
        return jsonify({'status': 'error', 'message': 'ไม่สามารถคำนวณพยากรณ์น้ำหนักได้'}), 500
    finally:
        if con:
            close_db_connection(con)
