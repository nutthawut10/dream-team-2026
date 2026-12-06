import json
from datetime import datetime, date, timedelta
from flask import Blueprint, render_template, request, jsonify, session, redirect, url_for
from server import get_db_connection, close_db_connection

fitness_bp = Blueprint('fitness', __name__)

_fitness_tables_ready = False


def ensure_fitness_tables(con):
    global _fitness_tables_ready
    if _fitness_tables_ready:
        return
    with con.cursor() as cur:
        cur.execute("""
            CREATE TABLE IF NOT EXISTS tb_fitness_logs (
                id INT AUTO_INCREMENT PRIMARY KEY,
                mem_user VARCHAR(100) NOT NULL,
                exercise_id VARCHAR(64) NOT NULL,
                exercise_name VARCHAR(140) NOT NULL,
                muscle_group VARCHAR(48) NOT NULL DEFAULT 'fullbody',
                equipment_type VARCHAR(32) NOT NULL DEFAULT 'machine',
                weight_kg DECIMAL(6,2) NOT NULL DEFAULT 0.00,
                reps INT NOT NULL DEFAULT 10,
                sets_count INT NOT NULL DEFAULT 3,
                rpe DECIMAL(3,1) DEFAULT NULL,
                est_1rm DECIMAL(6,2) NOT NULL DEFAULT 0.00,
                total_volume DECIMAL(9,2) NOT NULL DEFAULT 0.00,
                notes VARCHAR(255) DEFAULT NULL,
                logged_date DATE NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                INDEX idx_fit_user_ex (mem_user, exercise_id, logged_date),
                INDEX idx_fit_user_date (mem_user, logged_date)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
        """)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS tb_fitness_routines (
                id INT AUTO_INCREMENT PRIMARY KEY,
                mem_user VARCHAR(100) NOT NULL,
                routine_name VARCHAR(140) NOT NULL,
                goal_type VARCHAR(48) NOT NULL DEFAULT 'hypertrophy',
                level_type VARCHAR(32) NOT NULL DEFAULT 'intermediate',
                days_per_week INT NOT NULL DEFAULT 4,
                equipment_pref VARCHAR(32) NOT NULL DEFAULT 'full_gym',
                plan_json MEDIUMTEXT NOT NULL,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
                INDEX idx_fit_routine_user (mem_user, updated_at)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
        """)
    con.commit()
    _fitness_tables_ready = True


def _calc_epley_1rm(weight_kg, reps):
    w = float(weight_kg or 0)
    r = max(1, int(reps or 1))
    if w <= 0:
        return 0.0
    if r == 1:
        return round(w, 2)
    return round(w * (1.0 + min(r, 30) / 30.0), 2)


def _compute_progressive_suggestion(last_w, last_reps, equipment_type):
    w = float(last_w or 0)
    r = int(last_reps or 10)
    if equipment_type == 'bodyweight' or w <= 0:
        next_reps = r + 2
        return 0.0, f"ครั้งก่อนทำได้ {r} ครั้ง • วันนี้ลองเพิ่มเป็น {next_reps} ครั้ง/เซต หรือชะลอจังหวะลง (Tempo 3 วินาที)"
    if r >= 12:
        step = 2.5 if w >= 15 else 1.25
        next_w = round(w + step, 2)
        return next_w, f"ครั้งก่อน {w:g} kg × {r} ครั้ง ถึงเกณฑ์เพิ่มน้ำหนัก! แนะนำขยับเป็น {next_w:g} kg × 8-10 ครั้ง"
    return w, f"ครั้งก่อน {w:g} kg × {r} ครั้ง • วันนี้ใช้น้ำหนัก {w:g} kg แล้วปั้นให้ถึง {min(12, r + 1)}-{min(15, r + 2)} ครั้ง"


def _build_user_fitness_snapshot(con, username, include_routines=True):
    with con.cursor() as cur:
        cur.execute("""
            SELECT id, exercise_id, exercise_name, muscle_group, equipment_type,
                   weight_kg, reps, sets_count, rpe, est_1rm, total_volume, notes, logged_date, created_at
            FROM tb_fitness_logs
            WHERE LOWER(mem_user) = LOWER(%s)
            ORDER BY logged_date DESC, id DESC
            LIMIT 400
        """, (username,))
        logs = cur.fetchall() or []

        routines_raw = []
        if include_routines:
            cur.execute("""
                SELECT id, routine_name, goal_type, level_type, days_per_week, equipment_pref, plan_json, updated_at
                FROM tb_fitness_routines
                WHERE LOWER(mem_user) = LOWER(%s)
                ORDER BY updated_at DESC, id DESC
                LIMIT 20
            """, (username,))
            routines_raw = cur.fetchall() or []

    memory_map = {}
    cutoff_30d = date.today() - timedelta(days=30)
    vol_30d = 0.0
    sets_30d = 0
    active_days_30d = set()
    muscle_sets = {'chest': 0, 'back': 0, 'legs': 0, 'glutes': 0, 'shoulders': 0, 'arms': 0, 'core': 0}

    for row in logs:
        ex_id = row['exercise_id']
        w = float(row['weight_kg'] or 0)
        r = int(row['reps'] or 0)
        s = int(row['sets_count'] or 1)
        rm = float(row['est_1rm'] or _calc_epley_1rm(w, r))
        vol = float(row['total_volume'] or 0)
        ldate = row['logged_date']
        d_str = ldate.isoformat() if hasattr(ldate, 'isoformat') else str(ldate)

        if hasattr(ldate, 'year') and ldate >= cutoff_30d:
            vol_30d += vol
            sets_30d += s
            active_days_30d.add(d_str)
            mg = (row.get('muscle_group') or 'core').lower()
            if mg in muscle_sets:
                muscle_sets[mg] += s

        if ex_id not in memory_map:
            sug_w, sug_tip = _compute_progressive_suggestion(w, r, row.get('equipment_type') or 'machine')
            memory_map[ex_id] = {
                'last_weight': w,
                'last_reps': r,
                'last_sets': s,
                'last_rpe': float(row['rpe']) if row.get('rpe') is not None else None,
                'last_date': d_str,
                'max_weight_pr': w,
                'best_1rm': rm,
                'sessions_count': 1,
                'suggested_weight': sug_w,
                'suggested_tip': sug_tip,
                'history': [{
                    'date': d_str, 'weight_kg': w, 'reps': r, 'sets': s, 'est_1rm': rm
                }]
            }
        else:
            m = memory_map[ex_id]
            m['sessions_count'] += 1
            if w > m['max_weight_pr']:
                m['max_weight_pr'] = w
            if rm > m['best_1rm']:
                m['best_1rm'] = rm
            if len(m['history']) < 8:
                m['history'].append({
                    'date': d_str, 'weight_kg': w, 'reps': r, 'sets': s, 'est_1rm': rm
                })

    recent_logs = [{
        'id': r['id'],
        'exercise_id': r['exercise_id'],
        'exercise_name': r['exercise_name'],
        'muscle_group': r['muscle_group'],
        'equipment_type': r['equipment_type'],
        'weight_kg': float(r['weight_kg'] or 0),
        'reps': int(r['reps'] or 0),
        'sets_count': int(r['sets_count'] or 1),
        'est_1rm': float(r['est_1rm'] or 0),
        'total_volume': float(r['total_volume'] or 0),
        'notes': r.get('notes') or '',
        'logged_date': r['logged_date'].isoformat() if hasattr(r['logged_date'], 'isoformat') else str(r['logged_date']),
    } for r in logs[:35]]

    saved_routines = []
    for rt in routines_raw:
        try:
            plan = json.loads(rt['plan_json'] or '[]')
        except Exception:
            plan = []
        saved_routines.append({
            'id': rt['id'],
            'routine_name': rt['routine_name'],
            'goal_type': rt['goal_type'],
            'level_type': rt['level_type'],
            'days_per_week': int(rt['days_per_week'] or 3),
            'equipment_pref': rt['equipment_pref'],
            'plan': plan,
        })

    analytics = {
        'volume_30d': round(vol_30d, 1),
        'sets_30d': sets_30d,
        'workout_days_30d': len(active_days_30d),
        'tracked_exercises': len(memory_map),
        'muscle_sets': muscle_sets,
    }
    return memory_map, analytics, recent_logs, saved_routines


@fitness_bp.route('/fitness')
def fitness_coach_view():
    if 'username' not in session:
        return redirect(url_for('user.Login'))
    username = session['username']
    con = None
    try:
        con = get_db_connection()
        if not con:
            return "Database unavailable", 503
        ensure_fitness_tables(con)
        memory_map, analytics, recent_logs, saved_routines = _build_user_fitness_snapshot(con, username)
        return render_template(
            'fitness_coach.html',
            headername='Smart Fitness Coach & Studio',
            memory_map=memory_map,
            analytics=analytics,
            recent_logs=recent_logs,
            saved_routines=saved_routines,
            today_str=date.today().isoformat(),
        )
    finally:
        if con:
            close_db_connection(con)


@fitness_bp.route('/api_fitness/log_set', methods=['POST'])
def api_fitness_log_set():
    if 'username' not in session:
        return jsonify({'status': 'error', 'message': 'Unauthorized'}), 401

    username = session['username']
    data = request.get_json(silent=True) or {}
    ex_id = (data.get('exercise_id') or '').strip()[:64]
    ex_name = (data.get('exercise_name') or ex_id).strip()[:140]
    muscle = (data.get('muscle_group') or 'fullbody').strip()[:48]
    equip = (data.get('equipment_type') or 'machine').strip()[:32]

    if not ex_id:
        return jsonify({'status': 'error', 'message': 'กรุณาเลือกท่าออกกำลังกาย'}), 400

    try:
        weight_kg = max(0.0, min(999.0, round(float(data.get('weight_kg') or 0), 2)))
        reps = max(1, min(500, int(data.get('reps') or 10)))
        sets_count = max(1, min(30, int(data.get('sets_count') or 3)))
    except (ValueError, TypeError):
        return jsonify({'status': 'error', 'message': 'ข้อมูลน้ำหนักหรือจำนวนครั้งไม่ถูกต้อง'}), 400

    rpe_val = None
    if data.get('rpe') not in (None, ''):
        try:
            rpe_val = max(1.0, min(10.0, round(float(data.get('rpe')), 1)))
        except (ValueError, TypeError):
            rpe_val = None

    notes = (data.get('notes') or '').strip()[:240]
    date_str = (data.get('logged_date') or date.today().isoformat()).strip()
    try:
        logged_date = datetime.strptime(date_str, '%Y-%m-%d').date()
    except ValueError:
        logged_date = date.today()

    est_1rm = _calc_epley_1rm(weight_kg, reps)
    effective_w = weight_kg if weight_kg > 0 else 1.0
    total_volume = round(effective_w * reps * sets_count, 2) if weight_kg > 0 else 0.0

    con = None
    try:
        con = get_db_connection()
        if not con:
            return jsonify({'status': 'error', 'message': 'ไม่สามารถเชื่อมต่อฐานข้อมูลได้ กรุณาลองใหม่'}), 500
        ensure_fitness_tables(con)
        with con.cursor() as cur:
            cur.execute("""
                SELECT MAX(weight_kg) AS prev_max_w, MAX(est_1rm) AS prev_max_1rm
                FROM tb_fitness_logs
                WHERE LOWER(mem_user) = LOWER(%s) AND exercise_id = %s
            """, (username, ex_id))
            prev = cur.fetchone() or {}
            prev_max_w = float(prev.get('prev_max_w') or 0)
            prev_max_1rm = float(prev.get('prev_max_1rm') or 0)

            is_new_pr = (weight_kg > 0 and (weight_kg > prev_max_w or est_1rm > prev_max_1rm))

            cur.execute("""
                INSERT INTO tb_fitness_logs
                (mem_user, exercise_id, exercise_name, muscle_group, equipment_type,
                 weight_kg, reps, sets_count, rpe, est_1rm, total_volume, notes, logged_date)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            """, (
                username, ex_id, ex_name, muscle, equip,
                weight_kg, reps, sets_count, rpe_val, est_1rm, total_volume, notes, logged_date
            ))
            log_id = cur.lastrowid
        con.commit()

        memory_map, analytics, recent_logs, _ = _build_user_fitness_snapshot(con, username, include_routines=False)
        return jsonify({
            'status': 'success',
            'is_new_pr': is_new_pr,
            'log_id': log_id,
            'est_1rm': est_1rm,
            'total_volume': total_volume,
            'exercise_memory': memory_map.get(ex_id),
            'analytics': analytics,
            'recent_logs': recent_logs[:35],
            'message': ('🏆 สถิติใหม่ (New PR)! บันทึกน้ำหนักเรียบร้อยแล้ว' if is_new_pr else 'บันทึกน้ำหนักและจำนวนเซตเรียบร้อยแล้ว ระบบจำค่าไว้ให้ในครั้งถัดไป!')
        })
    finally:
        if con:
            close_db_connection(con)


@fitness_bp.route('/api_fitness/delete_log/<int:log_id>', methods=['POST'])
def api_fitness_delete_log(log_id):
    if 'username' not in session:
        return jsonify({'status': 'error', 'message': 'Unauthorized'}), 401
    username = session['username']
    con = None
    try:
        con = get_db_connection()
        if not con:
            return jsonify({'status': 'error', 'message': 'ไม่สามารถเชื่อมต่อฐานข้อมูลได้'}), 500
        ensure_fitness_tables(con)
        with con.cursor() as cur:
            cur.execute("DELETE FROM tb_fitness_logs WHERE id = %s AND LOWER(mem_user) = LOWER(%s)", (log_id, username))
        con.commit()
        memory_map, analytics, recent_logs, _ = _build_user_fitness_snapshot(con, username, include_routines=False)
        return jsonify({
            'status': 'success',
            'memory_map': memory_map,
            'analytics': analytics,
            'recent_logs': recent_logs[:35],
        })
    finally:
        if con:
            close_db_connection(con)


@fitness_bp.route('/api_fitness/save_routine', methods=['POST'])
def api_fitness_save_routine():
    if 'username' not in session:
        return jsonify({'status': 'error', 'message': 'Unauthorized'}), 401
    username = session['username']
    data = request.get_json(silent=True) or {}
    routine_name = (data.get('routine_name') or 'โปรแกรมออกกำลังกายของฉัน').strip()[:130]
    goal_type = (data.get('goal_type') or 'hypertrophy').strip()[:40]
    level_type = (data.get('level_type') or 'intermediate').strip()[:30]
    try:
        days_per_week = max(1, min(7, int(data.get('days_per_week') or 4)))
    except (TypeError, ValueError):
        days_per_week = 4
    equipment_pref = (data.get('equipment_pref') or 'full_gym').strip()[:30]
    plan = data.get('plan') or []
    if not isinstance(plan, (list, dict)):
        return jsonify({'status': 'error', 'message': 'รูปแบบตารางออกกำลังกายไม่ถูกต้อง'}), 400
    plan_json_str = json.dumps(plan, ensure_ascii=False)
    if len(plan_json_str.encode('utf-8')) > 200 * 1024:
        return jsonify({'status': 'error', 'message': 'ขนาดข้อมูลตารางใหญ่เกินกำหนด'}), 400

    con = None
    try:
        con = get_db_connection()
        if not con:
            return jsonify({'status': 'error', 'message': 'Database connection error'}), 500
        ensure_fitness_tables(con)
        with con.cursor() as cur:
            cur.execute("""
                INSERT INTO tb_fitness_routines
                (mem_user, routine_name, goal_type, level_type, days_per_week, equipment_pref, plan_json)
                VALUES (%s, %s, %s, %s, %s, %s, %s)
            """, (username, routine_name, goal_type, level_type, days_per_week, equipment_pref, plan_json_str))
            rid = cur.lastrowid
        con.commit()
        return jsonify({
            'status': 'success',
            'routine_id': rid,
            'message': f'บันทึกตาราง "{routine_name}" เรียบร้อยแล้ว'
        })
    finally:
        if con:
            close_db_connection(con)


@fitness_bp.route('/api_fitness/delete_routine/<int:routine_id>', methods=['POST'])
def api_fitness_delete_routine(routine_id):
    if 'username' not in session:
        return jsonify({'status': 'error', 'message': 'Unauthorized'}), 401
    username = session['username']
    con = None
    try:
        con = get_db_connection()
        if not con:
            return jsonify({'status': 'error', 'message': 'ไม่สามารถเชื่อมต่อฐานข้อมูลได้'}), 500
        ensure_fitness_tables(con)
        with con.cursor() as cur:
            cur.execute("DELETE FROM tb_fitness_routines WHERE id = %s AND LOWER(mem_user) = LOWER(%s)", (routine_id, username))
        con.commit()
        return jsonify({'status': 'success'})
    finally:
        if con:
            close_db_connection(con)
