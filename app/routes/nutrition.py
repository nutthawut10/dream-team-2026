import os
import io
import re
import json
import uuid
from datetime import date, datetime, timedelta
from flask import Blueprint, render_template, request, jsonify, session, redirect, url_for
from PIL import Image, ImageOps
from server import get_db_connection, close_db_connection
from extensions import limiter
from app.services.nutrition_service import (
    ACTIVITY_MULTIPLIERS,
    ensure_nutrition_tables,
    calculate_tdee_plan,
    analyze_food_with_llm,
)

nutrition_bp = Blueprint('nutrition', __name__)

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
NUTRITION_UPLOAD_ROOT = os.path.join(PROJECT_ROOT, 'static', 'uploads', 'nutrition')
ALLOWED_IMAGE_EXTS = {'.jpg', '.jpeg', '.png', '.webp', '.gif', '.heic', '.heif'}


def _get_or_init_nutrition_profile(con, username):
    """Fetch user's nutrition profile, auto-bootstrapping from tb_member + tb_health_data if first visit."""
    with con.cursor() as cur:
        cur.execute("SELECT * FROM tb_nutrition_profile WHERE LOWER(mem_user) = LOWER(%s) LIMIT 1", (username,))
        prof = cur.fetchone()

        # Always fetch latest weight from tb_health_data so profile stays synced
        latest_health_weight = None
        try:
            cur.execute("""
                SELECT weight FROM tb_health_data
                WHERE LOWER(mem_fname) IN (LOWER(%s), LOWER(%s))
                  AND weight IS NOT NULL AND weight > 15 AND weight <= 350
                  AND (health_status IS NULL OR health_status != 3)
                ORDER BY recorded_at DESC LIMIT 1
            """, (username, session.get('fname') or username))
            hr = cur.fetchone()
            if hr and hr.get('weight'):
                latest_health_weight = round(float(hr['weight']), 1)
        except Exception:
            pass

        if prof:
            plan = calculate_tdee_plan(
                prof['gender'], prof['age'], prof['height_cm'],
                latest_health_weight or prof['current_weight'],
                prof['target_weight'], prof['activity_level'], prof['weekly_loss_kg']
            )
            plan['synced_health_weight'] = latest_health_weight
            return plan

        # Bootstrap from tb_member + tb_health_goals
        gender = 'male'
        age = 30
        try:
            cur.execute("SELECT mem_sex, mem_age FROM tb_member WHERE LOWER(mem_user) = LOWER(%s) LIMIT 1", (username,))
            mr = cur.fetchone() or {}
            sex_raw = str(mr.get('mem_sex') or '').lower()
            if any(k in sex_raw for k in ('female', 'หญิง', 'f')):
                gender = 'female'
            if mr.get('mem_age') and int(mr['mem_age']) > 10:
                age = int(mr['mem_age'])
        except Exception:
            pass

        cur_w = latest_health_weight or 70.0
        tgt_w = round(max(45.0, cur_w - 5.0), 1)
        try:
            cur.execute("SELECT target_weight FROM tb_health_goals WHERE LOWER(mem_user) = LOWER(%s) LIMIT 1", (username,))
            gr = cur.fetchone()
            if gr and gr.get('target_weight') and float(gr['target_weight']) > 25:
                tgt_w = round(float(gr['target_weight']), 1)
        except Exception:
            pass

        plan = calculate_tdee_plan(gender, age, 170.0 if gender == 'male' else 160.0, cur_w, tgt_w, 'moderate', 0.5)
        cur.execute("""
            INSERT INTO tb_nutrition_profile
            (mem_user, gender, age, height_cm, current_weight, target_weight, activity_level,
             weekly_loss_kg, bmr, tdee, daily_calorie_target, protein_g, carbs_g, fat_g, water_goal_ml)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        """, (
            username, plan['gender'], plan['age'], plan['height_cm'], plan['current_weight'],
            plan['target_weight'], plan['activity_level'], plan['weekly_loss_kg'],
            plan['bmr'], plan['tdee'], plan['daily_calorie_target'],
            plan['protein_g'], plan['carbs_g'], plan['fat_g'], plan['water_goal_ml']
        ))
        con.commit()
        plan['synced_health_weight'] = latest_health_weight
        return plan


def _estimate_workout_kcal_on_date(con, username, d_str, weight_kg):
    try:
        with con.cursor() as cur:
            cur.execute("""
                SELECT COALESCE(SUM(wo_time), 0) AS mins
                FROM tb_workout_inputdata
                WHERE LOWER(mem_user) = LOWER(%s) AND wo_date = %s AND wo_checking IN (0, 1)
            """, (username, d_str))
            mins = float((cur.fetchone() or {}).get('mins') or 0)
            return int(round((7.0 * 3.5 * float(weight_kg or 70.0) / 200.0) * mins))
    except Exception:
        return 0


@nutrition_bp.route('/nutrition')
def nutrition_view():
    if 'username' not in session:
        return redirect(url_for('user.Login'))
    username = session['username']
    raw_date = (request.args.get('date') or date.today().isoformat()).strip()
    try:
        sel_date = datetime.strptime(raw_date[:10], '%Y-%m-%d').date()
    except ValueError:
        sel_date = date.today()
    sel_date_str = sel_date.isoformat()

    con = None
    try:
        con = get_db_connection()
        if not con:
            return "Database error", 500
        ensure_nutrition_tables(con)
        profile = _get_or_init_nutrition_profile(con, username)

        with con.cursor() as cur:
            cur.execute("""
                SELECT * FROM tb_nutrition_meals
                WHERE LOWER(mem_user) = LOWER(%s) AND meal_date = %s
                ORDER BY created_at DESC, id DESC
            """, (username, sel_date_str))
            raw_meals = cur.fetchall() or []

            cur.execute("""
                SELECT water_ml FROM tb_nutrition_water
                WHERE LOWER(mem_user) = LOWER(%s) AND log_date = %s LIMIT 1
            """, (username, sel_date_str))
            w_row = cur.fetchone()
            water_ml = int((w_row or {}).get('water_ml') or 0)

        meals = []
        tot_cal, tot_p, tot_c, tot_f, tot_sugar, tot_sodium = 0, 0.0, 0.0, 0.0, 0.0, 0.0
        for m in raw_meals:
            items = []
            if m.get('items_json'):
                try:
                    items = json.loads(m['items_json'])
                except Exception:
                    items = []
            cal = int(m.get('calories') or 0)
            p_g = float(m.get('protein_g') or 0)
            c_g = float(m.get('carbs_g') or 0)
            f_g = float(m.get('fat_g') or 0)
            tot_cal += cal
            tot_p += p_g
            tot_c += c_g
            tot_f += f_g
            tot_sugar += float(m.get('sugar_g') or 0)
            tot_sodium += float(m.get('sodium_mg') or 0)
            meals.append({
                'id': m['id'],
                'meal_date': sel_date_str,
                'meal_type': m.get('meal_type') or 'lunch',
                'food_name': m.get('food_name') or '',
                'source_type': m.get('source_type') or 'food_photo',
                'calories': cal,
                'protein_g': round(p_g, 1),
                'carbs_g': round(c_g, 1),
                'fat_g': round(f_g, 1),
                'sugar_g': round(float(m.get('sugar_g') or 0), 1),
                'sodium_mg': int(round(float(m.get('sodium_mg') or 0))),
                'serving_desc': m.get('serving_desc') or '',
                'items': items,
                'health_score': int(m.get('health_score') or 7),
                'ai_advice': m.get('ai_advice') or '',
                'image_url': ('/' + str(m['image_path']).lstrip('/')) if m.get('image_path') else None,
                'time_str': m['created_at'].strftime('%H:%M') if hasattr(m.get('created_at'), 'strftime') else '',
            })

        workout_burned = _estimate_workout_kcal_on_date(con, username, sel_date_str, profile['current_weight'])
        effective_budget = profile['daily_calorie_target'] + workout_burned
        remaining_cal = effective_budget - tot_cal

        daily_summary = {
            'consumed': tot_cal,
            'target': profile['daily_calorie_target'],
            'workout_burned': workout_burned,
            'effective_budget': effective_budget,
            'remaining': remaining_cal,
            'pct': min(100, int(round((tot_cal / max(1, effective_budget)) * 100))),
            'protein_g': round(tot_p, 1),
            'carbs_g': round(tot_c, 1),
            'fat_g': round(tot_f, 1),
            'sugar_g': round(tot_sugar, 1),
            'sodium_mg': int(round(tot_sodium)),
            'water_ml': water_ml,
            'water_pct': min(100, int(round((water_ml / max(1, profile['water_goal_ml'])) * 100))),
        }

        return render_template(
            'nutrition.html',
            headername='AI Nutrition & Calorie Studio',
            profile=profile,
            daily_summary=daily_summary,
            meals=meals,
            selected_date=sel_date_str,
            today_str=date.today().isoformat(),
            activity_options=ACTIVITY_MULTIPLIERS,
        )
    finally:
        if con:
            close_db_connection(con)


@nutrition_bp.route('/api_nutrition/profile', methods=['POST'])
def api_nutrition_save_profile():
    if 'username' not in session:
        return jsonify({'status': 'error', 'message': 'Unauthorized'}), 401
    username = session['username']
    data = request.get_json(silent=True) or {}
    plan = calculate_tdee_plan(
        data.get('gender', 'male'),
        data.get('age', 30),
        data.get('height_cm', 170),
        data.get('current_weight', 70),
        data.get('target_weight', 65),
        data.get('activity_level', 'moderate'),
        data.get('weekly_loss_kg', 0.5),
    )
    con = None
    try:
        con = get_db_connection()
        if not con:
            return jsonify({'status': 'error', 'message': 'DB error'}), 500
        ensure_nutrition_tables(con)
        with con.cursor() as cur:
            cur.execute("""
                INSERT INTO tb_nutrition_profile
                (mem_user, gender, age, height_cm, current_weight, target_weight, activity_level,
                 weekly_loss_kg, bmr, tdee, daily_calorie_target, protein_g, carbs_g, fat_g, water_goal_ml)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON DUPLICATE KEY UPDATE
                    gender=VALUES(gender), age=VALUES(age), height_cm=VALUES(height_cm),
                    current_weight=VALUES(current_weight), target_weight=VALUES(target_weight),
                    activity_level=VALUES(activity_level), weekly_loss_kg=VALUES(weekly_loss_kg),
                    bmr=VALUES(bmr), tdee=VALUES(tdee), daily_calorie_target=VALUES(daily_calorie_target),
                    protein_g=VALUES(protein_g), carbs_g=VALUES(carbs_g), fat_g=VALUES(fat_g),
                    water_goal_ml=VALUES(water_goal_ml)
            """, (
                username, plan['gender'], plan['age'], plan['height_cm'], plan['current_weight'],
                plan['target_weight'], plan['activity_level'], plan['weekly_loss_kg'],
                plan['bmr'], plan['tdee'], plan['daily_calorie_target'],
                plan['protein_g'], plan['carbs_g'], plan['fat_g'], plan['water_goal_ml']
            ))
        con.commit()
        return jsonify({'status': 'success', 'profile': plan, 'message': 'บันทึกเป้าหมายและคำนวณ TDEE เรียบร้อยแล้ว'})
    finally:
        if con:
            close_db_connection(con)


@nutrition_bp.route('/api_nutrition/analyze', methods=['POST'])
@limiter.limit("15 per minute")
def api_nutrition_analyze():
    if 'username' not in session:
        return jsonify({'status': 'error', 'message': 'Unauthorized'}), 401
    text_hint = (request.form.get('text_hint') or '').strip()[:300]
    meal_type = (request.form.get('meal_type') or 'lunch').strip().lower()
    file_obj = request.files.get('photo')
    raw_bytes = None
    if file_obj and file_obj.filename:
        ext = os.path.splitext(file_obj.filename)[1].lower()
        if ext not in ALLOWED_IMAGE_EXTS:
            return jsonify({'status': 'error', 'message': 'รองรับเฉพาะไฟล์รูปภาพ JPG, PNG, WEBP, GIF, HEIC เท่านั้น'}), 400
        raw_bytes = file_obj.read()
        if len(raw_bytes) > 15 * 1024 * 1024:
            return jsonify({'status': 'error', 'message': 'ขนาดรูปภาพต้องไม่เกิน 15 MB'}), 400

    con = None
    try:
        con = get_db_connection()
        if not con:
            return jsonify({'status': 'error', 'message': 'DB error'}), 500
        ensure_nutrition_tables(con)
        result, err = analyze_food_with_llm(con, image_bytes=raw_bytes, text_hint=text_hint, meal_type=meal_type)
        if err:
            return jsonify({'status': 'error', 'message': err}), 400
        return jsonify({'status': 'success', 'analysis': result})
    finally:
        if con:
            close_db_connection(con)


@nutrition_bp.route('/api_nutrition/save_meal', methods=['POST'])
def api_nutrition_save_meal():
    if 'username' not in session:
        return jsonify({'status': 'error', 'message': 'Unauthorized'}), 401
    username = session['username']

    meal_date_str = (request.form.get('meal_date') or date.today().isoformat()).strip()
    try:
        meal_date = datetime.strptime(meal_date_str[:10], '%Y-%m-%d').date()
    except ValueError:
        meal_date = date.today()
    meal_type = (request.form.get('meal_type') or 'lunch').strip().lower()
    if meal_type not in ('breakfast', 'lunch', 'dinner', 'snack'):
        meal_type = 'lunch'

    food_name = (request.form.get('food_name') or '').strip()[:240]
    if not food_name:
        return jsonify({'status': 'error', 'message': 'กรุณาระบุชื่ออาหาร'}), 400

    def _f(k, dec=1):
        try:
            v = max(0.0, float(request.form.get(k) or 0))
            return round(v, dec) if dec > 0 else int(round(v))
        except (TypeError, ValueError):
            return 0 if dec == 0 else 0.0

    calories = _f('calories', 0)
    protein_g = _f('protein_g', 1)
    carbs_g = _f('carbs_g', 1)
    fat_g = _f('fat_g', 1)
    sugar_g = _f('sugar_g', 1)
    sodium_mg = _f('sodium_mg', 0)
    fiber_g = _f('fiber_g', 1)
    health_score = max(1, min(10, _f('health_score', 0) or 7))
    serving_desc = (request.form.get('serving_desc') or '').strip()[:150]
    source_type = (request.form.get('source_type') or 'food_photo').strip()[:28]
    ai_advice = (request.form.get('ai_advice') or '').strip()[:480]
    items_raw = request.form.get('items_json') or '[]'
    try:
        items_clean = json.dumps(json.loads(items_raw), ensure_ascii=False)
    except Exception:
        items_clean = '[]'

    rel_img = None
    file_obj = request.files.get('photo')
    if file_obj and file_obj.filename:
        ext = os.path.splitext(file_obj.filename)[1].lower()
        if ext not in ALLOWED_IMAGE_EXTS:
            return jsonify({'status': 'error', 'message': 'รองรับเฉพาะไฟล์รูปภาพ JPG, PNG, WEBP, GIF, HEIC เท่านั้น'}), 400
        raw_bytes = file_obj.read()
        if len(raw_bytes) > 15 * 1024 * 1024:
            return jsonify({'status': 'error', 'message': 'ขนาดรูปภาพต้องไม่เกิน 15 MB'}), 400
        try:
            safe_u = re.sub(r'[^A-Za-z0-9_-]', '_', str(username)) or 'member'
            user_dir = os.path.join(NUTRITION_UPLOAD_ROOT, safe_u)
            os.makedirs(user_dir, exist_ok=True)
            fname = f"meal_{meal_date.strftime('%Y%m%d')}_{uuid.uuid4().hex[:8]}.jpg"
            abs_p = os.path.join(user_dir, fname)
            with Image.open(io.BytesIO(raw_bytes)) as im:
                im = ImageOps.exif_transpose(im).convert('RGB')
                im.thumbnail((1280, 1280), Image.Resampling.LANCZOS)
                im.save(abs_p, format='JPEG', quality=88, optimize=True)
            rel_img = f"static/uploads/nutrition/{safe_u}/{fname}"
        except Exception:
            return jsonify({'status': 'error', 'message': 'ไฟล์ที่อัปโหลดไม่ใช่รูปภาพที่ถูกต้อง'}), 400

    con = None
    try:
        con = get_db_connection()
        if not con:
            return jsonify({'status': 'error', 'message': 'DB error'}), 500
        ensure_nutrition_tables(con)
        with con.cursor() as cur:
            cur.execute("""
                INSERT INTO tb_nutrition_meals
                (mem_user, meal_date, meal_type, food_name, source_type, calories,
                 protein_g, carbs_g, fat_g, sugar_g, sodium_mg, fiber_g,
                 serving_desc, items_json, health_score, ai_advice, image_path)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            """, (
                username, meal_date.isoformat(), meal_type, food_name, source_type, calories,
                protein_g, carbs_g, fat_g, sugar_g, sodium_mg, fiber_g,
                serving_desc, items_clean, health_score, ai_advice, rel_img
            ))
            meal_id = cur.lastrowid
        con.commit()
        return jsonify({
            'status': 'success',
            'meal_id': meal_id,
            'message': f'บันทึก "{food_name}" ({calories} kcal) เรียบร้อยแล้ว'
        })
    finally:
        if con:
            close_db_connection(con)


@nutrition_bp.route('/api_nutrition/delete_meal/<int:meal_id>', methods=['POST'])
def api_nutrition_delete_meal(meal_id):
    if 'username' not in session:
        return jsonify({'status': 'error', 'message': 'Unauthorized'}), 401
    username = session['username']
    con = None
    try:
        con = get_db_connection()
        if not con:
            return jsonify({'status': 'error', 'message': 'DB error'}), 500
        ensure_nutrition_tables(con)
        with con.cursor() as cur:
            cur.execute("SELECT id, image_path FROM tb_nutrition_meals WHERE id = %s AND LOWER(mem_user) = LOWER(%s)", (meal_id, username))
            row = cur.fetchone()
            if not row:
                return jsonify({'status': 'error', 'message': 'ไม่พบรายการนี้'}), 404
            cur.execute("DELETE FROM tb_nutrition_meals WHERE id = %s", (meal_id,))
        con.commit()
        img_rel = row.get('image_path') or ''
        if img_rel.startswith('static/uploads/nutrition/'):
            abs_p = os.path.join(PROJECT_ROOT, img_rel.replace('/', os.sep))
            if os.path.exists(abs_p):
                try:
                    os.remove(abs_p)
                except OSError:
                    pass
        return jsonify({'status': 'success'})
    finally:
        if con:
            close_db_connection(con)


@nutrition_bp.route('/api_nutrition/water', methods=['POST'])
def api_nutrition_water():
    if 'username' not in session:
        return jsonify({'status': 'error', 'message': 'Unauthorized'}), 401
    username = session['username']
    data = request.get_json(silent=True) or {}
    d_str = (data.get('log_date') or date.today().isoformat()).strip()[:10]
    try:
        delta_ml = int(data.get('delta_ml') or 250)
    except (TypeError, ValueError):
        delta_ml = 250
    reset = bool(data.get('reset'))

    con = None
    try:
        con = get_db_connection()
        if not con:
            return jsonify({'status': 'error', 'message': 'DB error'}), 500
        ensure_nutrition_tables(con)
        with con.cursor() as cur:
            if reset:
                new_val = 0
                cur.execute("""
                    INSERT INTO tb_nutrition_water (mem_user, log_date, water_ml)
                    VALUES (%s, %s, 0)
                    ON DUPLICATE KEY UPDATE water_ml = 0
                """, (username, d_str))
            else:
                cur.execute("SELECT water_ml FROM tb_nutrition_water WHERE LOWER(mem_user) = LOWER(%s) AND log_date = %s", (username, d_str))
                row = cur.fetchone()
                cur_val = int((row or {}).get('water_ml') or 0)
                new_val = max(0, min(10000, cur_val + delta_ml))
                cur.execute("""
                    INSERT INTO tb_nutrition_water (mem_user, log_date, water_ml)
                    VALUES (%s, %s, %s)
                    ON DUPLICATE KEY UPDATE water_ml = VALUES(water_ml)
                """, (username, d_str, new_val))
        con.commit()
        return jsonify({'status': 'success', 'water_ml': new_val})
    finally:
        if con:
            close_db_connection(con)


@nutrition_bp.route('/api_nutrition/trend')
def api_nutrition_trend():
    if 'username' not in session:
        return jsonify({'status': 'error', 'message': 'Unauthorized'}), 401
    username = session['username']
    try:
        days = max(7, min(60, int(request.args.get('days') or 14)))
    except (TypeError, ValueError):
        days = 14

    con = None
    try:
        con = get_db_connection()
        if not con:
            return jsonify({'status': 'error', 'message': 'DB error'}), 500
        ensure_nutrition_tables(con)
        profile = _get_or_init_nutrition_profile(con, username)
        today_d = date.today()
        start_d = today_d - timedelta(days=days - 1)
        thai_m = ['', 'ม.ค.', 'ก.พ.', 'มี.ค.', 'เม.ย.', 'พ.ค.', 'มิ.ย.', 'ก.ค.', 'ส.ค.', 'ก.ย.', 'ต.ค.', 'พ.ย.', 'ธ.ค.']

        with con.cursor() as cur:
            cur.execute("""
                SELECT meal_date, SUM(calories) AS cal, ROUND(SUM(protein_g), 1) AS prot
                FROM tb_nutrition_meals
                WHERE LOWER(mem_user) = LOWER(%s) AND meal_date >= %s AND meal_date <= %s
                GROUP BY meal_date
            """, (username, start_d, today_d))
            meal_map = {}
            for r in (cur.fetchall() or []):
                ds = r['meal_date'].isoformat() if hasattr(r['meal_date'], 'isoformat') else str(r['meal_date'])[:10]
                meal_map[ds] = (int(r.get('cal') or 0), float(r.get('prot') or 0))

            cur.execute("""
                SELECT DATE(wo_date) AS d, COALESCE(SUM(wo_time), 0) AS mins
                FROM tb_workout_inputdata
                WHERE LOWER(mem_user) = LOWER(%s) AND wo_checking IN (0, 1)
                  AND wo_date >= %s AND wo_date <= %s
                GROUP BY DATE(wo_date)
            """, (username, start_d, today_d))
            wo_map = {}
            for r in (cur.fetchall() or []):
                if r.get('d'):
                    ds = r['d'].isoformat() if hasattr(r['d'], 'isoformat') else str(r['d'])[:10]
                    wo_map[ds] = int(round((7.0 * 3.5 * float(profile['current_weight']) / 200.0) * float(r.get('mins') or 0)))

        labels, consumed_s, target_s, tdee_s, burned_s, net_s = [], [], [], [], [], []
        for off in range(days):
            cd = start_d + timedelta(days=off)
            ds = cd.isoformat()
            labels.append(f"{cd.day} {thai_m[cd.month]}")
            c_val = meal_map.get(ds, (0, 0))[0]
            b_val = wo_map.get(ds, 0)
            consumed_s.append(c_val)
            burned_s.append(b_val)
            target_s.append(profile['daily_calorie_target'] + b_val)
            tdee_s.append(profile['tdee'])
            net_s.append(max(0, c_val - b_val))

        return jsonify({
            'status': 'success',
            'days': days,
            'labels': labels,
            'consumed': consumed_s,
            'target': target_s,
            'tdee': tdee_s,
            'burned': burned_s,
            'net': net_s,
            'base_target': profile['daily_calorie_target'],
        })
    finally:
        if con:
            close_db_connection(con)
