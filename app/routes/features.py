import json
from datetime import datetime, date, timedelta
from flask import Blueprint, render_template, request, redirect, url_for, session, jsonify
from server import get_db_connection, close_db_connection
from extensions import limiter
from app.services.engagement_service import (
    ensure_engagement_tables,
    log_admin_action,
    get_streak_freeze_status,
    get_active_challenges_progress,
    compute_member_badges,
    extract_workout_ocr,
    extract_health_ocr,
)

features_bp = Blueprint('features', __name__)


@features_bp.route("/api_features/notifications")
def api_get_notifications():
    if 'username' not in session:
        return jsonify({'status': 'error', 'message': 'Unauthorized'}), 401
    username = session['username']
    con = None
    try:
        con = get_db_connection()
        if not con:
            return jsonify({'status': 'error', 'message': 'DB error'}), 500
        ensure_engagement_tables(con)
        with con.cursor() as cur:
            cur.execute("""
                SELECT n.*,
                       COALESCE(NULLIF(CONCAT(m.mem_fname, ' ', COALESCE(m.mem_lname, '')), ' '), n.actor_user) AS actor_name,
                       m.mem_pic AS actor_pic,
                       m.mem_fname AS actor_fname
                FROM tb_notifications n
                LEFT JOIN tb_member m ON LOWER(n.actor_user) = LOWER(m.mem_user)
                WHERE LOWER(n.target_user) = LOWER(%s)
                ORDER BY n.created_at DESC, n.id DESC
                LIMIT 20
            """, (username,))
            rows = cur.fetchall() or []
            cur.execute("""
                SELECT COUNT(*) AS cnt FROM tb_notifications
                WHERE LOWER(target_user) = LOWER(%s) AND is_read = 0
            """, (username,))
            unread_count = int((cur.fetchone() or {}).get('cnt') or 0)

        items = []
        for r in rows:
            dt = r.get('created_at')
            items.append({
                'id': r['id'],
                'n_type': r.get('n_type') or 'info',
                'title': r.get('title') or '',
                'body': r.get('body') or '',
                'link_url': r.get('link_url') or '/dashboard',
                'is_read': int(r.get('is_read') or 0),
                'actor_name': (r.get('actor_name') or r.get('actor_user') or 'ระบบ').strip(),
                'actor_pic': r.get('actor_pic') or '',
                'actor_initial': (r.get('actor_fname') or r.get('actor_user') or 'S')[:1].upper(),
                'time_label': dt.strftime('%d/%m %H:%M') if hasattr(dt, 'strftime') else str(dt or ''),
            })
        return jsonify({'status': 'success', 'unread_count': unread_count, 'items': items})
    except Exception as e:
        print(f"api_get_notifications error: {e}")
        return jsonify({'status': 'error', 'message': 'Error loading notifications'}), 500
    finally:
        if con:
            close_db_connection(con)


@features_bp.route("/api_features/notifications/read", methods=["POST"])
def api_mark_notifications_read():
    if 'username' not in session:
        return jsonify({'status': 'error', 'message': 'Unauthorized'}), 401
    username = session['username']
    data = request.get_json(silent=True) or {}
    nid = data.get('notification_id')
    con = None
    try:
        con = get_db_connection()
        if not con:
            return jsonify({'status': 'error', 'message': 'DB error'}), 500
        ensure_engagement_tables(con)
        with con.cursor() as cur:
            if nid:
                cur.execute(
                    "UPDATE tb_notifications SET is_read = 1 WHERE id = %s AND LOWER(target_user) = LOWER(%s)",
                    (int(nid), username)
                )
            else:
                cur.execute(
                    "UPDATE tb_notifications SET is_read = 1 WHERE LOWER(target_user) = LOWER(%s) AND is_read = 0",
                    (username,)
                )
        con.commit()
        return jsonify({'status': 'success'})
    except Exception as e:
        print(f"api_mark_notifications_read error: {e}")
        return jsonify({'status': 'error', 'message': 'Error updating notifications'}), 500
    finally:
        if con:
            close_db_connection(con)


@features_bp.route("/api_features/profile_reactions/<target_user>")
def api_profile_reactions_list(target_user):
    if 'username' not in session:
        return jsonify({'status': 'error', 'message': 'Unauthorized'}), 401
    con = None
    try:
        con = get_db_connection()
        if not con:
            return jsonify({'status': 'error', 'message': 'DB error'}), 500
        with con.cursor() as cur:
            cur.execute("""
                SELECT l.sender_user, l.reaction_type, l.created_at,
                       COALESCE(NULLIF(CONCAT(m.mem_fname, ' ', COALESCE(m.mem_lname, '')), ' '), l.sender_user) AS display_name,
                       m.mem_fname, m.mem_pic, m.mem_user
                FROM tb_profile_likes l
                LEFT JOIN tb_member m ON LOWER(l.sender_user) = LOWER(m.mem_user)
                WHERE LOWER(l.profile_user) = LOWER(%s)
                ORDER BY l.created_at DESC
            """, (target_user,))
            rows = cur.fetchall() or []
        users = [{
            'mem_user': r.get('mem_user') or r.get('sender_user'),
            'display_name': (r.get('display_name') or r.get('sender_user') or '').strip(),
            'mem_pic': r.get('mem_pic') or '',
            'initials': (r.get('mem_fname') or r.get('sender_user') or 'U')[:1].upper(),
            'reaction_type': r.get('reaction_type') or 'like',
        } for r in rows]
        return jsonify({'status': 'success', 'users': users})
    except Exception as e:
        print(f"api_profile_reactions_list error: {e}")
        return jsonify({'status': 'error', 'message': 'Error'}), 500
    finally:
        if con:
            close_db_connection(con)


@features_bp.route("/api_features/workout_cheers/<int:workout_id>")
def api_workout_cheers_list(workout_id):
    if 'username' not in session:
        return jsonify({'status': 'error', 'message': 'Unauthorized'}), 401
    con = None
    try:
        con = get_db_connection()
        if not con:
            return jsonify({'status': 'error', 'message': 'DB error'}), 500
        with con.cursor() as cur:
            cur.execute("""
                SELECT c.sender_user,
                       COALESCE(NULLIF(CONCAT(m.mem_fname, ' ', COALESCE(m.mem_lname, '')), ' '), c.sender_user) AS display_name,
                       m.mem_fname, m.mem_pic, m.mem_user
                FROM tb_workout_cheers c
                LEFT JOIN tb_member m ON LOWER(c.sender_user) = LOWER(m.mem_user)
                WHERE c.workout_id = %s
                ORDER BY c.id DESC
            """, (workout_id,))
            rows = cur.fetchall() or []
        users = [{
            'mem_user': r.get('mem_user') or r.get('sender_user'),
            'display_name': (r.get('display_name') or r.get('sender_user') or '').strip(),
            'mem_pic': r.get('mem_pic') or '',
            'initials': (r.get('mem_fname') or r.get('sender_user') or 'U')[:1].upper(),
            'reaction_type': 'heart',
        } for r in rows]
        return jsonify({'status': 'success', 'users': users})
    except Exception as e:
        print(f"api_workout_cheers_list error: {e}")
        return jsonify({'status': 'error', 'message': 'Error'}), 500
    finally:
        if con:
            close_db_connection(con)


@features_bp.route("/api_features/streak_freeze", methods=["POST"])
def api_use_streak_freeze():
    if 'username' not in session:
        return jsonify({'status': 'error', 'message': 'Unauthorized'}), 401
    username = session['username']
    data = request.get_json(silent=True) or {}
    fdate_str = (data.get('freeze_date') or '').strip()
    reason = (data.get('reason') or 'วันพักฟื้น / ติดภารกิจ').strip()[:255]
    try:
        fdate = datetime.strptime(fdate_str, '%Y-%m-%d').date()
    except ValueError:
        return jsonify({'status': 'error', 'message': 'รูปแบบวันที่ไม่ถูกต้อง (YYYY-MM-DD)'}), 400

    today = date.today()
    if fdate > today:
        return jsonify({'status': 'error', 'message': 'ไม่สามารถใช้ Streak Freeze ล่วงหน้าได้'}), 400
    if fdate.year != today.year or fdate.month != today.month:
        return jsonify({'status': 'error', 'message': 'ใช้ Streak Freeze ได้เฉพาะวันที่ในเดือนปัจจุบันเท่านั้น'}), 400

    con = None
    try:
        con = get_db_connection()
        if not con:
            return jsonify({'status': 'error', 'message': 'DB error'}), 500
        ensure_engagement_tables(con)
        with con.cursor() as cur:
            status_info = get_streak_freeze_status(cur, username)
            if status_info['remaining'] <= 0:
                return jsonify({'status': 'error', 'message': 'ใช้สิทธิ์ Streak Freeze เดือนนี้ครบ 2 ครั้งแล้ว'}), 400

            cur.execute(
                "SELECT id FROM tb_streak_freezes WHERE LOWER(mem_user) = LOWER(%s) AND freeze_date = %s",
                (username, fdate)
            )
            if cur.fetchone():
                return jsonify({'status': 'error', 'message': 'วันที่นี้ใช้ Streak Freeze ไปแล้ว'}), 400

            cur.execute(
                "INSERT INTO tb_streak_freezes (mem_user, freeze_date, reason) VALUES (%s, %s, %s)",
                (username, fdate, reason)
            )
        con.commit()
        with con.cursor() as cur:
            updated = get_streak_freeze_status(cur, username)
        return jsonify({'status': 'success', 'freeze': updated})
    except Exception as e:
        print(f"api_use_streak_freeze error: {e}")
        return jsonify({'status': 'error', 'message': 'ไม่สามารถบันทึก Streak Freeze ได้'}), 500
    finally:
        if con:
            close_db_connection(con)


@features_bp.route("/api_features/challenges")
def api_get_challenges():
    if 'username' not in session:
        return jsonify({'status': 'error', 'message': 'Unauthorized'}), 401
    con = None
    try:
        con = get_db_connection()
        if not con:
            return jsonify({'status': 'error', 'message': 'DB error'}), 500
        ensure_engagement_tables(con)
        with con.cursor() as cur:
            items = get_active_challenges_progress(cur)
        return jsonify({'status': 'success', 'challenges': items})
    except Exception as e:
        print(f"api_get_challenges error: {e}")
        return jsonify({'status': 'error', 'message': 'Error'}), 500
    finally:
        if con:
            close_db_connection(con)


@features_bp.route("/api_features/challenges/create", methods=["POST"])
def api_create_challenge():
    if 'username' not in session or session.get('class') != 'admin':
        return jsonify({'status': 'error', 'message': 'Admin only'}), 403
    data = request.get_json(silent=True) or request.form
    title = (data.get('title') or '').strip()
    description = (data.get('description') or '').strip()
    metric_type = (data.get('metric_type') or 'distance').strip()
    if metric_type not in ('distance', 'time', 'sessions'):
        metric_type = 'distance'
    try:
        target_value = float(data.get('target_value') or 0)
        start_date = datetime.strptime((data.get('start_date') or '')[:10], '%Y-%m-%d').date()
        end_date = datetime.strptime((data.get('end_date') or '')[:10], '%Y-%m-%d').date()
    except (ValueError, TypeError):
        return jsonify({'status': 'error', 'message': 'ข้อมูลเป้าหมายหรือวันที่ไม่ถูกต้อง'}), 400
    if not title or target_value <= 0 or end_date < start_date:
        return jsonify({'status': 'error', 'message': 'กรุณากรอกข้อมูลภารกิจให้ครบถ้วน'}), 400

    con = None
    try:
        con = get_db_connection()
        if not con:
            return jsonify({'status': 'error', 'message': 'DB error'}), 500
        ensure_engagement_tables(con)
        with con.cursor() as cur:
            cur.execute("""
                INSERT INTO tb_team_challenges (title, description, metric_type, target_value, start_date, end_date, created_by)
                VALUES (%s, %s, %s, %s, %s, %s, %s)
            """, (title[:200], description[:500], metric_type, target_value, start_date, end_date, session['username']))
            cid = cur.lastrowid
        con.commit()
        log_admin_action(con, session['username'], 'CREATE_CHALLENGE', 'tb_team_challenges', cid, f"สร้างภารกิจทีม: {title} ({target_value} {metric_type})")
        return jsonify({'status': 'success', 'id': cid})
    except Exception as e:
        print(f"api_create_challenge error: {e}")
        return jsonify({'status': 'error', 'message': 'Error creating challenge'}), 500
    finally:
        if con:
            close_db_connection(con)


@features_bp.route("/api_features/challenges/toggle/<int:cid>", methods=["POST"])
def api_toggle_challenge(cid):
    if 'username' not in session or session.get('class') != 'admin':
        return jsonify({'status': 'error', 'message': 'Admin only'}), 403
    con = None
    try:
        con = get_db_connection()
        if not con:
            return jsonify({'status': 'error', 'message': 'DB error'}), 500
        ensure_engagement_tables(con)
        with con.cursor() as cur:
            cur.execute("UPDATE tb_team_challenges SET is_active = 0 WHERE id = %s", (cid,))
        con.commit()
        log_admin_action(con, session['username'], 'ARCHIVE_CHALLENGE', 'tb_team_challenges', cid, f"ปิดภารกิจทีม #{cid}")
        return jsonify({'status': 'success'})
    except Exception as e:
        print(f"api_toggle_challenge error: {e}")
        return jsonify({'status': 'error', 'message': 'Error'}), 500
    finally:
        if con:
            close_db_connection(con)


@features_bp.route("/api_features/health_goal", methods=["POST"])
def api_save_health_goal():
    if 'username' not in session:
        return jsonify({'status': 'error', 'message': 'Unauthorized'}), 401
    username = session['username']
    data = request.get_json(silent=True) or {}

    def _opt_float(val):
        if val is None or str(val).strip() == '':
            return None
        return round(float(val), 1)

    def _opt_int(val):
        if val is None or str(val).strip() == '':
            return None
        return int(float(val))

    try:
        tw = _opt_float(data.get('target_weight'))
        tf = _opt_float(data.get('target_body_fat'))
        tm = _opt_int(data.get('target_weekly_mins'))
    except (ValueError, TypeError):
        return jsonify({'status': 'error', 'message': 'กรุณากรอกตัวเลขให้ถูกต้อง'}), 400

    con = None
    try:
        con = get_db_connection()
        if not con:
            return jsonify({'status': 'error', 'message': 'DB error'}), 500
        ensure_engagement_tables(con)
        with con.cursor() as cur:
            cur.execute("""
                INSERT INTO tb_health_goals (mem_user, target_weight, target_body_fat, target_weekly_mins)
                VALUES (%s, %s, %s, %s)
                ON DUPLICATE KEY UPDATE
                    target_weight = VALUES(target_weight),
                    target_body_fat = VALUES(target_body_fat),
                    target_weekly_mins = VALUES(target_weekly_mins)
            """, (username, tw, tf, tm))
        con.commit()
        return jsonify({'status': 'success', 'goal': {'target_weight': tw, 'target_body_fat': tf, 'target_weekly_mins': tm}})
    except Exception as e:
        print(f"api_save_health_goal error: {e}")
        return jsonify({'status': 'error', 'message': 'Error saving goal'}), 500
    finally:
        if con:
            close_db_connection(con)


@features_bp.route("/api_features/health_correlation")
def api_health_correlation():
    if 'username' not in session:
        return jsonify({'status': 'error', 'message': 'Unauthorized'}), 401
    username = session['username']
    granularity = (request.args.get('granularity') or 'monthly').strip().lower()
    raw_year = (request.args.get('year') or '').strip().lower()
    try:
        year = int(raw_year) if raw_year and raw_year != 'all' else datetime.now().year
    except (ValueError, TypeError):
        year = datetime.now().year
    try:
        days = int(request.args.get('days') or 30)
        days = max(7, min(60, days))
    except (ValueError, TypeError):
        days = 30

    con = None
    try:
        con = get_db_connection()
        if not con:
            return jsonify({'status': 'error', 'message': 'DB error'}), 500

        thai_months = ['', 'ม.ค.', 'ก.พ.', 'มี.ค.', 'เม.ย.', 'พ.ค.', 'มิ.ย.', 'ก.ค.', 'ส.ค.', 'ก.ย.', 'ต.ค.', 'พ.ย.', 'ธ.ค.']

        if granularity == 'daily':
            today_d = datetime.now().date()
            start_d = today_d - timedelta(days=days - 1)
            with con.cursor() as cur:
                cur.execute("""
                    SELECT DATE(wo_date) AS d, ROUND(SUM(wo_time), 1) AS total_mins
                    FROM tb_workout_inputdata
                    WHERE LOWER(mem_user) = LOWER(%s) AND wo_checking = 1
                      AND wo_date >= %s AND wo_date <= %s
                    GROUP BY DATE(wo_date)
                """, (username, start_d, today_d))
                wo_day_map = {}
                for r in (cur.fetchall() or []):
                    if r.get('d'):
                        ds = r['d'].isoformat() if hasattr(r['d'], 'isoformat') else str(r['d'])[:10]
                        wo_day_map[ds] = float(r['total_mins'] or 0)

                cur.execute("""
                    SELECT DATE(recorded_at) AS d,
                           ROUND(AVG(weight), 1) AS avg_weight,
                           ROUND(AVG(body_fat), 1) AS avg_fat
                    FROM tb_health_data
                    WHERE LOWER(mem_fname) = LOWER(%s)
                      AND DATE(recorded_at) >= %s AND DATE(recorded_at) <= %s
                      AND weight IS NOT NULL AND weight > 0
                      AND (health_status IS NULL OR health_status != 3)
                    GROUP BY DATE(recorded_at)
                """, (username, start_d, today_d))
                hl_day_map = {}
                for r in (cur.fetchall() or []):
                    if r.get('d'):
                        ds = r['d'].isoformat() if hasattr(r['d'], 'isoformat') else str(r['d'])[:10]
                        hl_day_map[ds] = r

            labels, mins_series, weight_series, fat_series = [], [], [], []
            for offset in range(days):
                cur_d = start_d + timedelta(days=offset)
                ds = cur_d.isoformat()
                labels.append(f"{cur_d.day} {thai_months[cur_d.month]}")
                mins_series.append(wo_day_map.get(ds, 0))
                hrec = hl_day_map.get(ds)
                weight_series.append(float(hrec['avg_weight']) if hrec and hrec.get('avg_weight') is not None else None)
                fat_series.append(float(hrec['avg_fat']) if hrec and hrec.get('avg_fat') is not None else None)

            return jsonify({
                'status': 'success',
                'granularity': 'daily',
                'days': days,
                'labels': labels,
                'workout_mins': mins_series,
                'avg_weight': weight_series,
                'avg_fat': fat_series,
            })

        with con.cursor() as cur:
            cur.execute("""
                SELECT MONTH(wo_date) AS m, ROUND(SUM(wo_time), 1) AS total_mins
                FROM tb_workout_inputdata
                WHERE LOWER(mem_user) = LOWER(%s) AND wo_checking = 1 AND YEAR(wo_date) = %s
                GROUP BY MONTH(wo_date)
            """, (username, year))
            wo_map = {int(r['m']): float(r['total_mins'] or 0) for r in (cur.fetchall() or []) if r.get('m')}

            cur.execute("""
                SELECT MONTH(recorded_at) AS m,
                       ROUND(AVG(weight), 1) AS avg_weight,
                       ROUND(AVG(body_fat), 1) AS avg_fat
                FROM tb_health_data
                WHERE LOWER(mem_fname) = LOWER(%s) AND YEAR(recorded_at) = %s
                  AND weight IS NOT NULL AND weight > 0
                  AND (health_status IS NULL OR health_status != 3)
                GROUP BY MONTH(recorded_at)
            """, (username, year))
            hl_map = {int(r['m']): r for r in (cur.fetchall() or []) if r.get('m')}

        labels = ['ม.ค.', 'ก.พ.', 'มี.ค.', 'เม.ย.', 'พ.ค.', 'มิ.ย.', 'ก.ค.', 'ส.ค.', 'ก.ย.', 'ต.ค.', 'พ.ย.', 'ธ.ค.']
        mins_series = [wo_map.get(i, 0) for i in range(1, 13)]
        weight_series = [float(hl_map[i]['avg_weight']) if i in hl_map and hl_map[i].get('avg_weight') is not None else None for i in range(1, 13)]
        fat_series = [float(hl_map[i]['avg_fat']) if i in hl_map and hl_map[i].get('avg_fat') is not None else None for i in range(1, 13)]

        return jsonify({
            'status': 'success',
            'granularity': 'monthly',
            'year': year,
            'labels': labels,
            'workout_mins': mins_series,
            'avg_weight': weight_series,
            'avg_fat': fat_series,
        })
    except Exception as e:
        print(f"api_health_correlation error: {e}")
        return jsonify({'status': 'error', 'message': 'Error'}), 500
    finally:
        if con:
            close_db_connection(con)


@features_bp.route("/api_features/ocr_workout", methods=["POST"])
@limiter.limit("15 per minute")
def api_ocr_workout():
    if 'username' not in session:
        return jsonify({'status': 'error', 'message': 'Unauthorized'}), 401
    file = request.files.get('image')
    if not file:
        return jsonify({'status': 'error', 'message': 'No file'}), 400
    img_bytes = file.read()
    ocr_res = extract_workout_ocr(img_bytes)

    warnings = []
    check_date = ocr_res.get('wo_date') or request.form.get('wo_date')
    if check_date:
        con = None
        try:
            con = get_db_connection()
            if con:
                with con.cursor() as cur:
                    cur.execute("""
                        SELECT id, wo_time, wo_distance FROM tb_workout_inputdata
                        WHERE LOWER(mem_user) = LOWER(%s) AND wo_date = %s AND wo_checking IN (0, 1)
                        LIMIT 1
                    """, (session['username'], check_date))
                    dup = cur.fetchone()
                    if dup:
                        warnings.append(f"คุณมีรายการออกกำลังกายวันที่ {check_date} อยู่แล้ว ({dup.get('wo_time')} นาที)")
        finally:
            if con:
                close_db_connection(con)

    if ocr_res.get('wo_time') and float(ocr_res['wo_time']) > 240:
        warnings.append(f"เวลาที่อ่านได้ ({ocr_res['wo_time']} นาที) สูงกว่าปกติ กรุณาตรวจสอบอีกครั้ง")
    if ocr_res.get('wo_distance') and float(ocr_res['wo_distance']) > 45:
        warnings.append(f"ระยะทางที่อ่านได้ ({ocr_res['wo_distance']} km) สูงกว่าปกติ กรุณาตรวจสอบอีกครั้ง")

    ocr_res['warnings'] = warnings
    ocr_res['status'] = 'success'
    return jsonify(ocr_res)


@features_bp.route("/api_features/ocr_health", methods=["POST"])
@limiter.limit("15 per minute")
def api_ocr_health():
    if 'username' not in session:
        return jsonify({'status': 'error', 'message': 'Unauthorized'}), 401
    file = request.files.get('image')
    if not file:
        return jsonify({'status': 'error', 'message': 'No file'}), 400
    res = extract_health_ocr(file.read())
    res['status'] = 'success'
    return jsonify(res)


def _collect_recap_metrics(con, username, period):
    """Collect rich cross-module recap stats (workouts, streaks, deltas, steps, health, nutrition, cheers)."""
    today = date.today()
    if period == 'week':
        start_d = today - timedelta(days=today.weekday())
        prev_end = start_d - timedelta(days=1)
        prev_start = prev_end - timedelta(days=6)
        period_label = f"สัปดาห์นี้ ({start_d.strftime('%d/%m')} – {today.strftime('%d/%m/%Y')})"
        prev_label = "สัปดาห์ก่อน"
    elif period == 'year':
        start_d = date(today.year, 1, 1)
        prev_start = date(today.year - 1, 1, 1)
        try:
            prev_end = date(today.year - 1, today.month, today.day)
        except ValueError:
            prev_end = date(today.year - 1, today.month, 28)
        period_label = f"สรุปทั้งปี {today.year}"
        prev_label = f"ปี {today.year - 1}"
    else:
        period = 'month'
        start_d = date(today.year, today.month, 1)
        prev_end = start_d - timedelta(days=1)
        prev_start = date(prev_end.year, prev_end.month, 1)
        th_months = ['', 'มกราคม', 'กุมภาพันธ์', 'มีนาคม', 'เมษายน', 'พฤษภาคม', 'มิถุนายน',
                     'กรกฎาคม', 'สิงหาคม', 'กันยายน', 'ตุลาคม', 'พฤศจิกายน', 'ธันวาคม']
        period_label = f"เดือน{th_months[today.month]} {today.year}"
        prev_label = f"เดือน{th_months[prev_end.month]}"

    days_in_period = max(1, (today - start_d).days + 1)

    with con.cursor() as cur:
        cur.execute(
            "SELECT mem_fname, mem_lname, mem_pic, mem_user FROM tb_member WHERE LOWER(mem_user) = LOWER(%s) LIMIT 1",
            (username,)
        )
        member = cur.fetchone() or {
            'mem_fname': session.get('fname', username), 'mem_lname': '', 'mem_pic': '', 'mem_user': username
        }

        # 1. Current period workouts
        cur.execute("""
            SELECT wo_date, wo_time, wo_distance
            FROM tb_workout_inputdata
            WHERE LOWER(mem_user) = LOWER(%s) AND wo_checking = 1 AND wo_date BETWEEN %s AND %s
            ORDER BY wo_date ASC
        """, (username, start_d, today))
        rows = cur.fetchall() or []

        # 2. Previous period comparison
        cur.execute("""
            SELECT COUNT(DISTINCT DATE(wo_date)) AS p_days, COALESCE(SUM(wo_time), 0) AS p_mins, COALESCE(SUM(wo_distance), 0) AS p_dist
            FROM tb_workout_inputdata
            WHERE LOWER(mem_user) = LOWER(%s) AND wo_checking = 1 AND wo_date BETWEEN %s AND %s
        """, (username, prev_start, prev_end))
        prev_row = cur.fetchone() or {}
        prev_days = int(prev_row.get('p_days') or 0)
        prev_mins = float(prev_row.get('p_mins') or 0)

        total_sessions = len(rows)
        unique_dates = sorted({
            (r['wo_date'] if hasattr(r['wo_date'], 'weekday') else datetime.strptime(str(r['wo_date'])[:10], '%Y-%m-%d').date())
            for r in rows if r.get('wo_date')
        })
        active_days = len(unique_dates)
        consistency_pct = min(100, int(round((active_days / float(days_in_period)) * 100)))
        total_mins = round(sum(float(r.get('wo_time') or 0) for r in rows), 1)
        total_hours = round(total_mins / 60.0, 1)
        total_dist = round(sum(float(r.get('wo_distance') or 0) for r in rows), 1)
        avg_mins = round(total_mins / total_sessions, 1) if total_sessions else 0.0

        # Real consecutive best streak
        best_streak = 0
        if unique_dates:
            cur_s = 1
            best_streak = 1
            for i in range(1, len(unique_dates)):
                if (unique_dates[i] - unique_dates[i - 1]).days == 1:
                    cur_s += 1
                    if cur_s > best_streak:
                        best_streak = cur_s
                else:
                    cur_s = 1

        # Longest single session & weekday distribution
        longest_min = 0.0
        longest_date = ''
        wd_counts = [0] * 7
        for r in rows:
            t_val = float(r.get('wo_time') or 0)
            d_raw = r.get('wo_date')
            d_obj = d_raw if hasattr(d_raw, 'weekday') else datetime.strptime(str(d_raw)[:10], '%Y-%m-%d').date()
            wd_counts[d_obj.weekday()] += 1
            if t_val > longest_min:
                longest_min = t_val
                longest_date = d_obj.strftime('%d/%m/%Y')

        th_days = ['จันทร์', 'อังคาร', 'พุธ', 'พฤหัสฯ', 'ศุกร์', 'เสาร์', 'อาทิตย์']
        th_short = ['จ', 'อ', 'พ', 'พฤ', 'ศ', 'ส', 'อา']
        max_wd = max(wd_counts) if wd_counts else 0
        fav_wd_idx = wd_counts.index(max_wd) if max_wd > 0 else None
        fav_weekday = f"วัน{th_days[fav_wd_idx]}" if fav_wd_idx is not None else "-"
        fav_weekday_cnt = max_wd
        weekday_bars = [
            {
                'label': th_short[i],
                'count': wd_counts[i],
                'pct': int(round((wd_counts[i] / float(max_wd)) * 100)) if max_wd > 0 else 0,
                'is_peak': (i == fav_wd_idx and max_wd > 0),
            }
            for i in range(7)
        ]

        mins_delta_pct = None
        if prev_mins > 0:
            mins_delta_pct = int(round(((total_mins - prev_mins) / prev_mins) * 100))
        days_delta = active_days - prev_days

        # 3. Team rank & percentile in this period
        cur.execute("""
            SELECT mem_user, COUNT(DISTINCT DATE(wo_date)) AS d_cnt, SUM(wo_time) AS t
            FROM tb_workout_inputdata
            WHERE wo_checking = 1 AND wo_date BETWEEN %s AND %s
            GROUP BY mem_user
            ORDER BY d_cnt DESC, t DESC
        """, (start_d, today))
        ranks = cur.fetchall() or []
        team_size = len(ranks)
        my_rank = next((idx + 1 for idx, rk in enumerate(ranks) if (rk.get('mem_user') or '').lower() == username.lower()), None)
        team_avg_days = round(sum(int(rk.get('d_cnt') or 0) for rk in ranks) / float(team_size), 1) if team_size else 0.0
        top_percentile = max(1, int(round((my_rank / float(team_size)) * 100))) if (my_rank and team_size) else None

        # 4. External Health Sync Steps in this period
        steps_info = {'total_steps': 0, 'avg_steps': 0, 'best_steps': 0, 'best_date': '', 'goal_days': 0, 'step_goal': 10000}
        try:
            from app.routes.health_sync import ensure_health_sync_tables, get_admin_activity_rules, get_latest_synced_health_metrics
            ensure_health_sync_tables(con)
            _, admin_step_goal, _ = get_admin_activity_rules(con)
            steps_info['step_goal'] = int(admin_step_goal or 10000)
            cur.execute("""
                SELECT step_date, steps
                FROM tb_daily_steps
                WHERE LOWER(mem_user) = LOWER(%s) AND step_date BETWEEN %s AND %s AND steps > 0
            """, (username, start_d, today))
            s_rows = cur.fetchall() or []
            if s_rows:
                tot_s = sum(int(sr.get('steps') or 0) for sr in s_rows)
                best_r = max(s_rows, key=lambda x: int(x.get('steps') or 0))
                bd = best_r['step_date']
                steps_info['total_steps'] = tot_s
                steps_info['avg_steps'] = int(round(tot_s / float(len(s_rows))))
                steps_info['best_steps'] = int(best_r.get('steps') or 0)
                steps_info['best_date'] = bd.strftime('%d/%m') if hasattr(bd, 'strftime') else str(bd)[5:10]
                steps_info['goal_days'] = sum(1 for sr in s_rows if int(sr.get('steps') or 0) >= steps_info['step_goal'])
            synced_vitals = get_latest_synced_health_metrics(con, username)
        except Exception:
            synced_vitals = {}

        # 5. Body & Health Data delta in period
        health_info = {'latest_weight': None, 'weight_delta': None, 'latest_fat': None, 'fat_delta': None}
        try:
            cur.execute("""
                SELECT weight, body_fat
                FROM tb_health_data
                WHERE LOWER(mem_fname) IN (LOWER(%s), LOWER(%s))
                  AND (health_status IS NULL OR health_status != 3)
                  AND DATE(recorded_at) BETWEEN %s AND %s
                ORDER BY recorded_at ASC
            """, (username, member.get('mem_fname') or username, start_d, today))
            h_rows = cur.fetchall() or []
            w_vals = [float(h['weight']) for h in h_rows if h.get('weight') and float(h['weight']) > 0]
            f_vals = [float(h['body_fat']) for h in h_rows if h.get('body_fat') and float(h['body_fat']) > 0]
            if w_vals:
                health_info['latest_weight'] = round(w_vals[-1], 1)
                if len(w_vals) >= 2:
                    health_info['weight_delta'] = round(w_vals[-1] - w_vals[0], 1)
            elif synced_vitals.get('weight_kg'):
                health_info['latest_weight'] = synced_vitals['weight_kg']
            if f_vals:
                health_info['latest_fat'] = round(f_vals[-1], 1)
                if len(f_vals) >= 2:
                    health_info['fat_delta'] = round(f_vals[-1] - f_vals[0], 1)
            elif synced_vitals.get('body_fat_pct'):
                health_info['latest_fat'] = synced_vitals['body_fat_pct']
        except Exception:
            pass

        # Estimated calories burned using user's weight (MET ~ 7.0)
        ref_weight = float(health_info['latest_weight'] or 70.0)
        est_kcal = int(round((7.0 * 3.5 * ref_weight / 200.0) * total_mins))

        # 6. AI Nutrition summary in period
        nut_info = {'meals': 0, 'avg_kcal': 0, 'avg_protein': 0.0, 'avg_score': 0.0}
        try:
            cur.execute("""
                SELECT COUNT(*) AS cnt, ROUND(AVG(health_score), 1) AS avg_sc
                FROM tb_nutrition_meals
                WHERE LOWER(mem_user) = LOWER(%s) AND meal_date BETWEEN %s AND %s
            """, (username, start_d, today))
            nr = cur.fetchone() or {}
            if int(nr.get('cnt') or 0) > 0:
                nut_info['meals'] = int(nr['cnt'])
                nut_info['avg_score'] = float(nr.get('avg_sc') or 0)
                cur.execute("""
                    SELECT ROUND(AVG(dc), 0) AS ak, ROUND(AVG(dp), 1) AS ap
                    FROM (
                        SELECT meal_date, SUM(calories) AS dc, SUM(protein_g) AS dp
                        FROM tb_nutrition_meals
                        WHERE LOWER(mem_user) = LOWER(%s) AND meal_date BETWEEN %s AND %s
                        GROUP BY meal_date
                    ) sub
                """, (username, start_d, today))
                nd = cur.fetchone() or {}
                nut_info['avg_kcal'] = int(float(nd.get('ak') or 0))
                nut_info['avg_protein'] = float(nd.get('ap') or 0)
        except Exception:
            pass

        # 7. Cheers / social support received
        cheers_received = 0
        try:
            cur.execute("""
                SELECT COUNT(*) AS cnt
                FROM tb_workout_cheers c
                JOIN tb_workout_inputdata w ON w.id = c.workout_id
                WHERE LOWER(w.mem_user) = LOWER(%s) AND w.wo_date BETWEEN %s AND %s
            """, (username, start_d, today))
            cheers_received = int((cur.fetchone() or {}).get('cnt') or 0)
        except Exception:
            pass

        badges = compute_member_badges(cur, username, {
            'best_streak': best_streak,
            'total_days': active_days,
            'total_distance': total_dist,
            'total_hours': total_hours,
        })
        earned_badges = [b for b in badges if b['earned']]

    return {
        'member': member,
        'period': period,
        'period_label': period_label,
        'prev_label': prev_label,
        'stats': {
            'total_sessions': total_sessions,
            'active_days': active_days,
            'days_in_period': days_in_period,
            'consistency_pct': consistency_pct,
            'total_mins': int(round(total_mins)),
            'total_hours': total_hours,
            'total_dist': total_dist,
            'avg_mins': avg_mins,
            'best_streak': best_streak,
            'longest_min': int(round(longest_min)),
            'longest_date': longest_date,
            'fav_weekday': fav_weekday,
            'fav_weekday_cnt': fav_weekday_cnt,
            'weekday_bars': weekday_bars,
            'est_kcal': est_kcal,
            'my_rank': my_rank,
            'team_size': team_size,
            'team_avg_days': team_avg_days,
            'top_percentile': top_percentile,
            'prev_days': prev_days,
            'days_delta': days_delta,
            'mins_delta_pct': mins_delta_pct,
            'cheers_received': cheers_received,
        },
        'steps_info': steps_info,
        'health_info': health_info,
        'synced_vitals': synced_vitals,
        'nut_info': nut_info,
        'earned_badges': earned_badges[:6],
    }


def _build_recap_fallback_ai(recap_data):
    """Rule-based smart Thai coaching fallback if LLM API is unavailable."""
    st = recap_data['stats']
    si = recap_data['steps_info']
    hi = recap_data['health_info']
    name = recap_data['member'].get('mem_fname') or 'คุณ'
    cons = st['consistency_pct']

    if cons >= 80:
        persona_emoji, persona_title = "🏆", "จอมอึดสายวินัยระดับ Elite"
        headline = f"ความสม่ำเสมอ {cons}% สุดยอดมาก รักษาจังหวะนี้ไว้ให้สุดปี!"
    elif cons >= 50:
        persona_emoji, persona_title = "⚡", "นักสู้สายสม่ำเสมอ"
        headline = f"สะสมแล้ว {st['active_days']} วัน ({st['total_hours']} ชม.) กำลังไต่ระดับอย่างมั่นคง"
    elif st['active_days'] > 0:
        persona_emoji, persona_title = "🌱", "นักเริ่มต้นพลังบวก"
        headline = f"เริ่มต้นได้ดีที่ {st['active_days']} วัน เพิ่มอีกนิดจะทะลุเป้าหมายแน่นอน"
    else:
        persona_emoji, persona_title = "🚀", "พร้อมออกสตาร์ตสู่ความฟิต"
        headline = "ทุกความสำเร็จเริ่มจากก้าวแรก มาเริ่มเก็บสถิติวันแรกกันเลย!"

    highlights = [
        f"ออกกำลังกาย {st['active_days']} วัน รวม {st['total_hours']} ชม. (เฉลี่ย {st['avg_mins']} นาที/ครั้ง, เผาผลาญ ~{st['est_kcal']:,} kcal)",
    ]
    if st['best_streak'] >= 2:
        highlights.append(f"ทำสถิติต่อเนื่องสูงสุด (Best Streak) {st['best_streak']} วันติด • ฟิตสุดคือ{st['fav_weekday']}")
    if si['total_steps'] > 0:
        highlights.append(f"สะสมก้าวเดิน {si['total_steps']:,} ก้าว (เฉลี่ย {si['avg_steps']:,} ก้าว/วัน • ผ่านเป้า {si['goal_days']} วัน)")
    elif st['total_dist'] > 0:
        highlights.append(f"สะสมระยะทางรวม {st['total_dist']} กม. อันดับ #{st['my_rank'] or '-'} จาก {st['team_size']} คน")

    plan = [
        f"ตั้งเป้าออกกำลังกายต่อเนื่องอย่างน้อย {max(3, min(7, st['best_streak'] + 1))} วันติดในรอบถัดไป",
        f"รักษาก้าวเดินให้ถึง {si['step_goal']:,} ก้าว/วัน เพื่อเก็บคะแนนรายวันอัตโนมัติ",
        "บันทึกข้อมูลสุขภาพและอาหารควบคู่กัน เพื่อให้เห็นผลลัพธ์น้ำหนักและไขมันชัดเจนขึ้น",
    ]

    story = (
        f"ในช่วง{recap_data['period_label']} {name}ทำผลงานได้ {st['active_days']} วัน "
        f"รวม {st['total_hours']} ชั่วโมง ({st['total_dist']} กม.) "
        + (f"ติดอันดับ #{st['my_rank']} ของทีม " if st['my_rank'] else "")
        + (f"และลดน้ำหนักได้ {abs(hi['weight_delta'])} กก. " if hi.get('weight_delta') and hi['weight_delta'] < 0 else "")
        + "ถือเป็นจังหวะที่ดีมากสำหรับการสร้างสุขภาพที่ยั่งยืน!"
    )

    caption = (
        f"{persona_emoji} Dream Team Recap ({recap_data['period_label']}) — {persona_title}\n"
        f"🔥 {st['active_days']} วัน • ⏱️ {st['total_hours']} ชม. • 🏃 {st['total_dist']} กม."
        + (f" • 👟 {si['total_steps']:,} ก้าว" if si['total_steps'] > 0 else "")
        + "\n#DreamTeam2027 #KeepMoving"
    )

    return {
        'persona_emoji': persona_emoji,
        'persona_title': persona_title,
        'headline': headline,
        'story_summary': story,
        'highlights': highlights[:3],
        'next_goal_plan': plan,
        'share_caption': caption,
        'engine': 'smart_fallback',
    }


@features_bp.route("/recap")
def workout_recap():
    if 'username' not in session:
        return redirect(url_for('user.Login'))
    username = session['username']
    period = (request.args.get('period') or 'month').lower()
    if period not in ('week', 'month', 'year'):
        period = 'month'

    con = None
    try:
        con = get_db_connection()
        if not con:
            raise Exception("Cannot connect to DB")
        ensure_engagement_tables(con)
        recap = _collect_recap_metrics(con, username, period)
        fallback_ai = _build_recap_fallback_ai(recap)
        return render_template(
            'recap.html',
            headername='Workout Recap',
            **recap,
            fallback_ai=fallback_ai,
        )
    except Exception as e:
        print(f"workout_recap error: {e}")
        return redirect(url_for('dashboard.Dashboarddata'))
    finally:
        if con:
            close_db_connection(con)


@features_bp.route("/api_flask/recap/ai_coach", methods=["POST"])
@limiter.limit("15 per minute")
def api_recap_ai_coach():
    """Generate personalized Thai Workout Recap Persona, Story, Highlights, Coaching Plan & Share Caption via LLM."""
    if 'username' not in session:
        return jsonify({'status': 'error', 'message': 'Unauthorized'}), 401
    username = session['username']
    data = request.get_json(silent=True) or {}
    period = (data.get('period') or 'month').strip().lower()
    if period not in ('week', 'month', 'year'):
        period = 'month'

    con = None
    try:
        con = get_db_connection()
        if not con:
            return jsonify({'status': 'error', 'message': 'Database unavailable'}), 500
        ensure_engagement_tables(con)
        recap = _collect_recap_metrics(con, username, period)
        fallback = _build_recap_fallback_ai(recap)

        from app.services.nutrition_service import get_llm_config, _extract_json_from_llm_text
        import json
        import urllib.request

        cfg = get_llm_config(con)
        if not cfg.get('api_key') or not str(cfg.get('base_url') or '').startswith('https://'):
            return jsonify({'status': 'success', 'data': fallback})

        model_name = (cfg.get('text_model') or cfg.get('vision_model') or '').strip()
        if not model_name:
            return jsonify({'status': 'success', 'data': fallback})

        st = recap['stats']
        si = recap['steps_info']
        hi = recap['health_info']
        ni = recap['nut_info']
        sv = recap['synced_vitals'] or {}
        name = recap['member'].get('mem_fname') or username

        metrics_summary = {
            'member_name': name,
            'period': recap['period_label'],
            'active_days': st['active_days'],
            'days_in_period': st['days_in_period'],
            'consistency_pct': st['consistency_pct'],
            'total_hours': st['total_hours'],
            'total_mins': st['total_mins'],
            'avg_mins_per_session': st['avg_mins'],
            'total_distance_km': st['total_dist'],
            'est_calories_burned': st['est_kcal'],
            'best_streak_days': st['best_streak'],
            'longest_session_min': st['longest_min'],
            'favorite_weekday': st['fav_weekday'],
            'team_rank': st['my_rank'],
            'team_size': st['team_size'],
            'team_avg_days': st['team_avg_days'],
            'days_delta_vs_prev': st['days_delta'],
            'mins_delta_pct_vs_prev': st['mins_delta_pct'],
            'total_steps': si['total_steps'],
            'avg_daily_steps': si['avg_steps'],
            'step_goal_days': si['goal_days'],
            'admin_step_goal': si['step_goal'],
            'latest_weight_kg': hi['latest_weight'],
            'weight_change_kg': hi['weight_delta'],
            'latest_body_fat_pct': hi['latest_fat'],
            'body_fat_change_pct': hi['fat_delta'],
            'resting_hr': sv.get('resting_hr'),
            'sleep_min': sv.get('sleep_min'),
            'nutrition_meals': ni['meals'],
            'nutrition_avg_kcal': ni['avg_kcal'],
            'nutrition_avg_protein_g': ni['avg_protein'],
            'cheers_received': st['cheers_received'],
        }

        system_prompt = (
            "You are an energetic, warm, elite Thai sports & wellness coach writing a Spotify-Wrapped style personal workout recap for a Dream Team 2027 member. "
            "Analyze the member's real JSON metrics accurately (never invent numbers not present in the input). "
            "Respond ONLY with a single valid JSON object in natural, inspiring Thai with these exact keys:\n"
            "{\n"
            '  "persona_emoji": "single emoji like 🔥 or ⚡ or 🏆",\n'
            '  "persona_title": "ฉายานักกีฬาภาษาไทยสั้นๆ เท่ๆ ไม่เกิน 28 ตัวอักษร",\n'
            '  "headline": "พาดหัวสรุปผลงาน 1 ประโยคสั้นกระชับทรงพลัง (ไม่เกิน 75 ตัวอักษร) สำหรับโชว์บนการ์ดแชร์",\n'
            '  "story_summary": "บทวิเคราะห์ผลงานและพัฒนาการ 2-3 ประโยคภาษาไทยที่เป็นกันเอง มีพลังบวก อ้างอิงตัวเลขจริง",\n'
            '  "highlights": ["จุดเด่นข้อที่ 1 อ้างอิงตัวเลขจริง", "จุดเด่นข้อที่ 2", "จุดเด่นข้อที่ 3"],\n'
            '  "next_goal_plan": ["คำแนะนำที่ทำได้จริงข้อ 1 สำหรับรอบถัดไป", "ข้อ 2", "ข้อ 3"],\n'
            '  "share_caption": "แคปชันพร้อมอีโมจิและแฮชแท็ก #DreamTeam2027 สำหรับคัดลอกไปแชร์ในกลุ่ม LINE"\n'
            "}"
        )

        req_body = json.dumps({
            'model': model_name,
            'messages': [
                {'role': 'system', 'content': system_prompt},
                {'role': 'user', 'content': f"ข้อมูลสถิติของสมาชิก:\n{json.dumps(metrics_summary, ensure_ascii=False)}"},
            ],
            'temperature': 0.55,
            'max_tokens': 2200,
            'response_format': {'type': 'json_object'},
        }).encode('utf-8')

        req = urllib.request.Request(
            f"{cfg['base_url']}/chat/completions",
            data=req_body,
            headers={
                'Authorization': f"Bearer {cfg['api_key']}",
                'Content-Type': 'application/json',
                'User-Agent': 'DreamTeam/2027',
            }
        )

        try:
            with urllib.request.urlopen(req, timeout=22) as resp:
                raw_resp = json.loads(resp.read().decode('utf-8', errors='ignore'))
            content = raw_resp['choices'][0]['message']['content']
            parsed = _extract_json_from_llm_text(content)
            if not isinstance(parsed, dict) or not parsed.get('persona_title'):
                raise ValueError("Invalid LLM JSON")

            hl = parsed.get('highlights') if isinstance(parsed.get('highlights'), list) else fallback['highlights']
            pl = parsed.get('next_goal_plan') if isinstance(parsed.get('next_goal_plan'), list) else fallback['next_goal_plan']
            ai_result = {
                'persona_emoji': str(parsed.get('persona_emoji') or fallback['persona_emoji']).strip()[:6],
                'persona_title': str(parsed.get('persona_title') or fallback['persona_title']).strip()[:60],
                'headline': str(parsed.get('headline') or fallback['headline']).strip()[:140],
                'story_summary': str(parsed.get('story_summary') or fallback['story_summary']).strip()[:600],
                'highlights': [str(x).strip()[:180] for x in hl if str(x).strip()][:3] or fallback['highlights'],
                'next_goal_plan': [str(x).strip()[:180] for x in pl if str(x).strip()][:3] or fallback['next_goal_plan'],
                'share_caption': str(parsed.get('share_caption') or fallback['share_caption']).strip()[:450],
                'engine': 'llm',
                'model_used': model_name,
            }
            return jsonify({'status': 'success', 'data': ai_result})
        except Exception as llm_err:
            print(f"Recap LLM fallback ({type(llm_err).__name__}): {llm_err}")
            return jsonify({'status': 'success', 'data': fallback})
    except Exception as e:
        print(f"api_recap_ai_coach error: {e}")
        return jsonify({'status': 'error', 'message': 'ไม่สามารถสร้างบทวิเคราะห์ได้'}), 500
    finally:
        if con:
            close_db_connection(con)


def _build_audit_where(q="", category="ALL", actor="ALL", severity="ALL", date_from="", date_to=""):
    """Build parameterized SQL WHERE clause for tb_audit_logs queries."""
    clauses = ["1=1"]
    params = []

    q_clean = (q or "").strip()
    if q_clean:
        like = f"%{q_clean}%"
        clauses.append(
            "(a.actor_user LIKE %s OR COALESCE(m.mem_fname, '') LIKE %s OR a.action_type LIKE %s "
            "OR a.target_table LIKE %s OR COALESCE(a.target_id, '') LIKE %s "
            "OR a.summary LIKE %s OR COALESCE(a.ip_address, '') LIKE %s)"
        )
        params.extend([like] * 7)

    cat = (category or "ALL").strip().upper()
    if cat and cat != "ALL":
        if cat == "AUTH":
            clauses.append("(a.action_type LIKE %s OR a.action_type LIKE %s)")
            params.extend(["%LOGIN%", "%AUTH%"])
        elif cat == "DELETE":
            clauses.append("(a.action_type LIKE %s OR a.action_type LIKE %s)")
            params.extend(["%DELETE%", "%ARCHIVE%"])
        else:
            clauses.append("a.action_type LIKE %s")
            params.append(f"%{cat}%")

    actor_clean = (actor or "ALL").strip()
    if actor_clean and actor_clean.upper() != "ALL":
        clauses.append("LOWER(a.actor_user) = LOWER(%s)")
        params.append(actor_clean)

    sev = (severity or "ALL").strip().lower()
    if sev in ("danger", "warning", "success", "info"):
        clauses.append("COALESCE(NULLIF(a.severity, ''), 'info') = %s")
        params.append(sev)

    df = (date_from or "").strip()[:10]
    if df and len(df) == 10:
        clauses.append("DATE(a.created_at) >= %s")
        params.append(df)

    dt = (date_to or "").strip()[:10]
    if dt and len(dt) == 10:
        clauses.append("DATE(a.created_at) <= %s")
        params.append(dt)

    return " AND ".join(clauses), params


def _serialize_audit_row(row):
    created = row.get("created_at")
    created_str = created.strftime("%Y-%m-%d %H:%M:%S") if hasattr(created, "strftime") else str(created or "")
    created_date = created.strftime("%d/%m/%Y") if hasattr(created, "strftime") else created_str[:10]
    created_time = created.strftime("%H:%M:%S") if hasattr(created, "strftime") else created_str[11:19]
    meta_raw = row.get("meta_json")
    meta_obj = None
    if meta_raw:
        try:
            meta_obj = json.loads(meta_raw)
        except Exception:
            meta_obj = {"raw": str(meta_raw)}
    sev = (row.get("severity") or "").strip().lower()
    if not sev:
        act = (row.get("action_type") or "").upper()
        if any(k in act for k in ("DELETE", "REJECT", "FAIL")):
            sev = "danger"
        elif any(k in act for k in ("SETTING", "NOTIFY", "ANNOUNCE", "ARCHIVE")):
            sev = "warning"
        elif any(k in act for k in ("APPROVE", "CREATE", "LOGIN", "ACTIVATE")):
            sev = "success"
        else:
            sev = "info"
    raw_pic = (row.get("actor_pic") or "").strip()
    actor_pic = (raw_pic if raw_pic.startswith(("http://", "https://", "/")) else "/" + raw_pic.lstrip("/")) if raw_pic else ""
    return {
        "id": int(row.get("id") or 0),
        "actor_user": row.get("actor_user") or "",
        "actor_fname": row.get("actor_fname") or row.get("actor_user") or "",
        "actor_pic": actor_pic,
        "action_type": row.get("action_type") or "",
        "target_table": row.get("target_table") or "",
        "target_id": row.get("target_id") or "",
        "summary": row.get("summary") or "",
        "ip_address": row.get("ip_address") or "",
        "user_agent": row.get("user_agent") or "",
        "severity": sev,
        "meta": meta_obj,
        "created_at": created_str,
        "created_date": created_date,
        "created_time": created_time,
    }


def _query_audit_logs(con, page=1, per_page=25, q="", category="ALL", actor="ALL", severity="ALL", date_from="", date_to=""):
    page = max(1, int(page or 1))
    per_page = min(100, max(10, int(per_page or 25)))
    where_sql, params = _build_audit_where(q, category, actor, severity, date_from, date_to)

    with con.cursor() as cur:
        # Global KPI stats
        cur.execute("""
            SELECT
                COUNT(*) AS total_all,
                SUM(CASE WHEN DATE(created_at) = CURDATE() THEN 1 ELSE 0 END) AS today_count,
                COUNT(DISTINCT CASE WHEN DATE(created_at) = CURDATE() THEN LOWER(actor_user) ELSE NULL END) AS active_admins_today,
                SUM(CASE WHEN COALESCE(severity, '') = 'danger' OR action_type LIKE '%%DELETE%%' OR action_type LIKE '%%REJECT%%' OR action_type LIKE '%%FAIL%%' THEN 1 ELSE 0 END) AS critical_count
            FROM tb_audit_logs
        """)
        st_row = cur.fetchone() or {}
        stats = {
            "total_all": int(st_row.get("total_all") or 0),
            "today_count": int(st_row.get("today_count") or 0),
            "active_admins_today": int(st_row.get("active_admins_today") or 0),
            "critical_count": int(st_row.get("critical_count") or 0),
        }

        # Distinct actors for filter dropdown
        cur.execute("""
            SELECT DISTINCT a.actor_user, COALESCE(m.mem_fname, a.actor_user) AS actor_fname
            FROM tb_audit_logs a
            LEFT JOIN tb_member m ON LOWER(a.actor_user) = LOWER(m.mem_user)
            ORDER BY actor_fname ASC
            LIMIT 100
        """)
        actors = cur.fetchall() or []

        # Filtered total count
        cur.execute(
            f"""
            SELECT COUNT(*) AS cnt
            FROM tb_audit_logs a
            LEFT JOIN tb_member m ON LOWER(a.actor_user) = LOWER(m.mem_user)
            WHERE {where_sql}
            """,
            params,
        )
        total = int((cur.fetchone() or {}).get("cnt") or 0)
        total_pages = max(1, (total + per_page - 1) // per_page)
        if page > total_pages:
            page = total_pages
        offset = (page - 1) * per_page

        cur.execute(
            f"""
            SELECT a.*, COALESCE(m.mem_fname, a.actor_user) AS actor_fname, COALESCE(m.mem_pic, '') AS actor_pic
            FROM tb_audit_logs a
            LEFT JOIN tb_member m ON LOWER(a.actor_user) = LOWER(m.mem_user)
            WHERE {where_sql}
            ORDER BY a.created_at DESC, a.id DESC
            LIMIT %s OFFSET %s
            """,
            params + [per_page, offset],
        )
        rows = cur.fetchall() or []
        items = [_serialize_audit_row(r) for r in rows]

    return {
        "items": items,
        "total": total,
        "page": page,
        "per_page": per_page,
        "total_pages": total_pages,
        "stats": stats,
        "actors": actors,
    }


@features_bp.route("/admin/audit_log")
def admin_audit_log():
    if 'username' not in session or session.get('class') != 'admin':
        return redirect(url_for('dashboard.Dashboarddata'))
    con = None
    try:
        con = get_db_connection()
        if not con:
            raise Exception("Cannot connect to DB")
        ensure_engagement_tables(con)
        data = _query_audit_logs(
            con,
            page=request.args.get("page", 1, type=int),
            per_page=request.args.get("per_page", 25, type=int),
            q=request.args.get("q", ""),
            category=request.args.get("category", "ALL"),
            actor=request.args.get("actor", "ALL"),
            severity=request.args.get("severity", "ALL"),
            date_from=request.args.get("date_from", ""),
            date_to=request.args.get("date_to", ""),
        )
        return render_template(
            'admin/audit_log.html',
            headername='Admin Audit Log',
            initial_data=data,
            stats=data["stats"],
            actors=data["actors"],
        )
    except Exception as e:
        print(f"admin_audit_log error: {e}")
        return redirect(url_for('dashboard.Dashboarddata'))
    finally:
        if con:
            close_db_connection(con)


@features_bp.route("/api_flask/admin/audit_logs", methods=["GET"])
def api_admin_audit_logs():
    if 'username' not in session or session.get('class') != 'admin':
        return jsonify({"status": "error", "message": "Unauthorized"}), 403
    con = None
    try:
        con = get_db_connection()
        if not con:
            return jsonify({"status": "error", "message": "Database unavailable"}), 500
        ensure_engagement_tables(con)
        data = _query_audit_logs(
            con,
            page=request.args.get("page", 1, type=int),
            per_page=request.args.get("per_page", 25, type=int),
            q=request.args.get("q", ""),
            category=request.args.get("category", "ALL"),
            actor=request.args.get("actor", "ALL"),
            severity=request.args.get("severity", "ALL"),
            date_from=request.args.get("date_from", ""),
            date_to=request.args.get("date_to", ""),
        )
        return jsonify({"status": "success", **data})
    except Exception as e:
        print(f"api_admin_audit_logs error: {e}")
        return jsonify({"status": "error", "message": "ไม่สามารถโหลด Audit Log ได้"}), 500
    finally:
        if con:
            close_db_connection(con)


@features_bp.route("/admin/audit_log/export_csv", methods=["GET"])
def admin_audit_log_export_csv():
    if 'username' not in session or session.get('class') != 'admin':
        return redirect(url_for('dashboard.Dashboarddata'))
    import csv
    import io
    from flask import Response

    con = None
    try:
        con = get_db_connection()
        if not con:
            return Response("Database unavailable", status=500)
        ensure_engagement_tables(con)
        where_sql, params = _build_audit_where(
            q=request.args.get("q", ""),
            category=request.args.get("category", "ALL"),
            actor=request.args.get("actor", "ALL"),
            severity=request.args.get("severity", "ALL"),
            date_from=request.args.get("date_from", ""),
            date_to=request.args.get("date_to", ""),
        )
        with con.cursor() as cur:
            cur.execute(
                f"""
                SELECT a.*, COALESCE(m.mem_fname, a.actor_user) AS actor_fname
                FROM tb_audit_logs a
                LEFT JOIN tb_member m ON LOWER(a.actor_user) = LOWER(m.mem_user)
                WHERE {where_sql}
                ORDER BY a.created_at DESC, a.id DESC
                LIMIT 5000
                """,
                params,
            )
            rows = cur.fetchall() or []

        buf = io.StringIO()
        buf.write("\ufeff")  # UTF-8 BOM for Excel Thai compatibility
        writer = csv.writer(buf)
        writer.writerow(["ID", "วันเวลา", "ผู้ดำเนินการ", "Username", "กิจกรรม", "ระดับ", "ตารางเป้าหมาย", "Target ID", "รายละเอียด", "IP Address", "User-Agent", "Metadata JSON"])
        for r in rows:
            item = _serialize_audit_row(r)
            writer.writerow([
                item["id"],
                item["created_at"],
                item["actor_fname"],
                item["actor_user"],
                item["action_type"],
                item["severity"],
                item["target_table"],
                item["target_id"],
                item["summary"],
                item["ip_address"],
                item["user_agent"],
                json.dumps(item["meta"], ensure_ascii=False) if item["meta"] else "",
            ])
        filename = f"audit_log_{datetime.now().strftime('%Y%m%d_%H%M')}.csv"
        return Response(
            buf.getvalue(),
            mimetype="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )
    except Exception as e:
        print(f"admin_audit_log_export_csv error: {e}")
        return Response("Export failed", status=500)
    finally:
        if con:
            close_db_connection(con)
