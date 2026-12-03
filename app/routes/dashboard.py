from flask import Blueprint, render_template ,request, redirect, url_for, session, flash, jsonify
from app.services.line_notify import send_cheer_notification
from server import get_db_connection, close_db_connection, execute_query
import pymysql
from datetime import datetime, timedelta
import time
import logging
from app.utils.common import timeout

logger = logging.getLogger(__name__)

def date_now_convert():
    global date_now_convert1
    date_now = datetime.now() - timedelta(days=1)
    date_now_convert1 = datetime.strftime(date_now, '%Y')

def days_passed_in_year(date_str):
    # แปลงสตริงวันที่เป็นวัตถุ datetime
    date = datetime.strptime(date_str, "%Y-%m-%d")
    
    # หาวันที่แรกของปี
    first_day_of_year = datetime(date.year, 1, 1)
    
    # คำนวณจำนวนวันที่ผ่านไป
    days_passed = (date - first_day_of_year).days
    
    return days_passed

import copy

dashboard = Blueprint('dashboard',__name__)

# Short-lived (10s) team-wide aggregate cache keyed by selected_year to avoid 12+ heavy SQL scans on concurrent loads
_dash_team_cache = {}
_DASH_CACHE_TTL = 10.0

def invalidate_dashboard_cache():
    _dash_team_cache.clear()

@dashboard.route("/dashboard")
@timeout(60)  # 60 second timeout for heavy dashboard
def Dashboarddata():
    if 'username' not in session:
        return redirect(url_for('user.Login'))
    
    con = None
    try:
        start_time = time.time()
        
        # Determine year to show
        selected_year = request.args.get('year')
        if not selected_year:
            # Default to current year (User request)
            selected_year = str(datetime.now().year)
        
        # Ensure year is integer for some logic, but keep as string for DB if needed (PyMySQL handles types well)
        # year_list for dropdown
        current_db_year = int(datetime.now().year)
        # Generate range of years, e.g., 2024 to current + 1
        year_list = [str(y) for y in range(2024, current_db_year + 2)]

        # Initialize default values
        data = {
            'datas_monthly_count': [],
            'datas_sum_num_dt': [],
            'datas_announce': [],
            'member_datas': [],
            'SUM_wo_time': 0,
            'mydata_datas': [],
            'member': [],
            'datas_setting': [],
            'datas_top6_time': [],
            'datas_all_mem_time': [],
            'datas_top6_distance': [],
            'datas_total_distance': 0,
            'datas_total_distance_percent': 0,
            'approve_count': 0,
            'reject_count': 0,
            'reject_list': [],
            'continue_day': [],
            'member_regis_data_list': [],
            'member_datas_count': 0,
            'percent_dt': 0,
            'datas_sum_num_dt_list_sumValue': 0,
            'datas_top6_time_list': [],
            'mem_top6_time_list': [],
            'datas_top6_distance_list': [],
            'mem_top6_distance_list': [],
            'operation_day': 350
        }

        # Start database operations
        con = get_db_connection()
        if not con:
            raise Exception("Cannot connect to database")
            
        cur = con.cursor()
        year_int = int(selected_year) if str(selected_year).isdigit() else current_db_year
        year_start = f"{year_int}-01-01"
        year_end = f"{year_int}-12-31"
        ts_start = f"{year_int}-01-01 00:00:00"
        ts_end = f"{year_int}-12-31 23:59:59"

        # Always fetch per-user recent transactions fresh so `is_cheered` & latest uploads are immediate
        try:
            cur.execute("""SELECT w.*, 
                (SELECT COUNT(*) FROM tb_workout_cheers c WHERE c.workout_id = w.id) as cheer_count,
                (SELECT COUNT(*) FROM tb_workout_cheers c WHERE c.workout_id = w.id AND c.sender_user = %s) as is_cheered
                FROM tb_workout_inputdata w
                WHERE w.wo_checking != 2 AND COALESCE(w.wo_hide_tx, 0) = 0
                ORDER BY w.wo_datetimestamp DESC LIMIT 50""", (session['username'],))
            data['mydata_datas'] = cur.fetchall() or []
        except Exception as tx_err:
            logger.error(f"Error fetching recent transactions: {tx_err}")
            data['mydata_datas'] = []

        now_mono = time.monotonic()
        cached_entry = _dash_team_cache.get(str(year_int))
        team_challenges = []

        if cached_entry and (now_mono - cached_entry['ts']) < _DASH_CACHE_TTL:
            cached_data = copy.deepcopy(cached_entry['data'])
            cached_data['mydata_datas'] = data['mydata_datas']
            data = cached_data
            team_challenges = copy.deepcopy(cached_entry['team_challenges'])
        else:
            queries = [
                # 1. Monthly count (strictly max 1 point per calendar day per member)
                ("""SELECT /*+ INDEX(tb_workout_inputdata idx_date_checking) */ 
                    wo_fname AS 'member', 
                    COUNT(DISTINCT CASE WHEN MONTH(`wo_date`)=1 THEN DATE(`wo_date`) END) AS `Jan`, 
                    COUNT(DISTINCT CASE WHEN MONTH(`wo_date`)=2 THEN DATE(`wo_date`) END) AS `Feb`, 
                    COUNT(DISTINCT CASE WHEN MONTH(`wo_date`)=3 THEN DATE(`wo_date`) END) AS `Mar`, 
                    COUNT(DISTINCT CASE WHEN MONTH(`wo_date`)=4 THEN DATE(`wo_date`) END) AS `Apr`, 
                    COUNT(DISTINCT CASE WHEN MONTH(`wo_date`)=5 THEN DATE(`wo_date`) END) AS `May`, 
                    COUNT(DISTINCT CASE WHEN MONTH(`wo_date`)=6 THEN DATE(`wo_date`) END) AS `Jun`, 
                    COUNT(DISTINCT CASE WHEN MONTH(`wo_date`)=7 THEN DATE(`wo_date`) END) AS `Jul`, 
                    COUNT(DISTINCT CASE WHEN MONTH(`wo_date`)=8 THEN DATE(`wo_date`) END) AS `Aug`, 
                    COUNT(DISTINCT CASE WHEN MONTH(`wo_date`)=9 THEN DATE(`wo_date`) END) AS `Sep`, 
                    COUNT(DISTINCT CASE WHEN MONTH(`wo_date`)=10 THEN DATE(`wo_date`) END) AS `Oct`, 
                    COUNT(DISTINCT CASE WHEN MONTH(`wo_date`)=11 THEN DATE(`wo_date`) END) AS `Nov`, 
                    COUNT(DISTINCT CASE WHEN MONTH(`wo_date`)=12 THEN DATE(`wo_date`) END) AS `Dec`, 
                    COUNT(DISTINCT DATE(`wo_date`)) AS `Total` 
                    FROM tb_workout_inputdata 
                    WHERE wo_date >= %s AND wo_date <= %s AND wo_checking = 1 
                    GROUP BY wo_fname ORDER BY Total DESC""", (year_start, year_end), 'datas_monthly_count'),

                # 2. Latest announcement
                ("SELECT * FROM tb_announce ORDER BY id DESC LIMIT 1", (), 'datas_announce'),

                # 3. Active members
                ("SELECT * FROM tb_member WHERE mem_status = 1", (), 'member_datas'),

                # 4. Consolidated single-pass KPI totals (approve_cnt counts distinct member+day = max 1 pt/day)
                ("""SELECT
                        COALESCE(SUM(CASE WHEN wo_checking = 1 THEN wo_time ELSE 0 END), 0) AS sum_time,
                        COALESCE(SUM(CASE WHEN wo_checking = 1 THEN wo_distance ELSE 0 END), 0) AS sum_dist,
                        COUNT(DISTINCT CASE WHEN wo_checking = 1 THEN CONCAT(LOWER(COALESCE(mem_user, wo_fname)), '|', DATE(wo_date)) END) AS approve_cnt,
                        COALESCE(SUM(CASE WHEN wo_checking = 0 THEN 1 ELSE 0 END), 0) AS pending_cnt
                    FROM tb_workout_inputdata
                    WHERE wo_date >= %s AND wo_date <= %s""", (year_start, year_end), 'kpi_totals_result'),

                # 5. Member consistency counts (strictly max 1 point per calendar day)
                ("""SELECT wo_fname, COUNT(DISTINCT DATE(wo_date)) as NUM, 
                    COALESCE(y.mem_class1, tb_member.mem_class1) as mem_class1,
                    tb_member.mem_pic
                    FROM tb_workout_inputdata 
                    LEFT JOIN tb_member ON tb_member.mem_fname = tb_workout_inputdata.wo_fname 
                    LEFT JOIN tb_member_class_yearly y ON y.mem_fname = tb_workout_inputdata.wo_fname AND y.mem_year = %s
                    WHERE wo_checking = 1 AND wo_date >= %s AND wo_date <= %s 
                    GROUP BY wo_fname, mem_class1, tb_member.mem_pic ORDER BY NUM DESC""", (selected_year, year_start, year_end), 'member'),

                # 6. Settings
                ("SELECT * FROM tb_setting LIMIT 1", (), 'datas_setting'),

                # 7. All active member time & distance (also used to derive Top 10 time & Top 10 distance in Python!)
                ("""SELECT w.wo_fname, SUM(ROUND(w.wo_time,1)) AS SUM_wo_time,
                           SUM(ROUND(w.wo_distance,1)) AS SUM_wo_distance,
                           COUNT(w.id) AS total_sessions,
                           MAX(m.mem_user) AS mem_user,
                           MAX(m.mem_lname) AS mem_lname,
                           MAX(m.mem_pic) AS mem_pic
                    FROM tb_workout_inputdata w
                    INNER JOIN tb_member m ON m.mem_fname = w.wo_fname
                    WHERE w.wo_date >= %s AND w.wo_date <= %s AND w.wo_checking = 1 AND m.mem_status = 1
                    GROUP BY w.wo_fname ORDER BY SUM_wo_time DESC""", (year_start, year_end), 'datas_all_mem_time'),

                # 8. Top 10 time (includes inactive/legacy if any, sargable)
                ("""SELECT wo_fname, SUM(wo_time) AS SUM_wo_time FROM tb_workout_inputdata 
                    WHERE wo_date >= %s AND wo_date <= %s AND wo_checking = 1 
                    GROUP BY wo_fname ORDER BY SUM_wo_time DESC LIMIT 10""", (year_start, year_end), 'datas_top6_time'),

                # 9. Top 10 distance (sargable)
                ("""SELECT wo_fname, SUM(wo_distance) AS SUM_wo_distance FROM tb_workout_inputdata 
                    WHERE wo_date >= %s AND wo_date <= %s AND wo_checking = 1 
                    GROUP BY wo_fname ORDER BY SUM_wo_distance DESC LIMIT 10""", (year_start, year_end), 'datas_top6_distance'),

                # 10. Reject list & count
                ("""SELECT * FROM tb_workout_inputdata 
                    WHERE wo_date >= %s AND wo_date <= %s AND wo_checking = 2 
                    ORDER BY wo_date DESC LIMIT 20""", (year_start, year_end), 'reject_list'),

                # 11. Health Comparison Data - Sargable timestamp range
                ("""
                    SELECT 
                        h_latest.*, 
                        COALESCE(m.mem_fname, h_latest.mem_fname) as member_name,
                        m.mem_user,
                        m.mem_pic,
                        (h_earliest.body_fat - h_latest.body_fat) as fat_change
                    FROM tb_health_data h_latest
                    INNER JOIN (
                        SELECT mem_fname, MAX(recorded_at) as max_date
                        FROM tb_health_data
                        WHERE recorded_at >= %s AND recorded_at <= %s AND health_status = 1
                        GROUP BY mem_fname
                    ) latest_meta ON h_latest.mem_fname = latest_meta.mem_fname AND h_latest.recorded_at = latest_meta.max_date
                    INNER JOIN (
                        SELECT mem_fname, MIN(recorded_at) as min_date
                        FROM tb_health_data
                        WHERE recorded_at >= %s AND recorded_at <= %s AND health_status = 1
                        GROUP BY mem_fname
                    ) earliest_meta ON h_latest.mem_fname = earliest_meta.mem_fname
                    INNER JOIN tb_health_data h_earliest ON earliest_meta.mem_fname = h_earliest.mem_fname AND earliest_meta.min_date = h_earliest.recorded_at
                    LEFT JOIN tb_member m ON (LOWER(h_latest.mem_fname) = LOWER(m.mem_user) OR LOWER(h_latest.mem_fname) = LOWER(m.mem_fname))
                    WHERE h_latest.health_status = 1 AND h_earliest.health_status = 1
                    ORDER BY fat_change DESC
                """, (ts_start, ts_end, ts_start, ts_end), 'datas_health_comparison')
            ]

            for query, params, key in queries:
                try:
                    cur.execute(query, params)
                    result = cur.fetchall()
                    if key == 'kpi_totals_result':
                        if result:
                            r0 = result[0]
                            data['SUM_wo_time'] = round(float(r0.get('sum_time') or 0) / 60)
                            data['datas_total_distance'] = int(float(r0.get('sum_dist') or 0))
                            data['datas_total_distance_percent'] = min((data['datas_total_distance'] / 10000) * 100, 100)
                            data['approve_count'] = int(r0.get('approve_cnt') or 0)
                            data['pending_count'] = int(r0.get('pending_cnt') or 0)
                    else:
                        data[key] = result or []
                except Exception as e:
                    logger.error(f"Error executing query for {key}: {e}")
                    data[key] = []

            data['datas_sum_num_dt'] = [{'NUM': r.get('NUM', 0)} for r in data['member']]
            data['continue_day'] = [
                {
                    'wo_fname': r.get('wo_fname', ''),
                    'days_in_streak': r.get('NUM', 0),
                    'streaks_summary': f"จำนวน {r.get('NUM', 0)} วัน"
                }
                for r in data['member']
            ]

            today = datetime.now()
            first_day_of_year = datetime(year_int, 1, 1)
            if year_int < today.year:
                last_day_of_year = datetime(year_int, 12, 31)
                days_passed = (last_day_of_year - first_day_of_year).days + 1
            elif year_int > today.year:
                days_passed = 0
            else:
                days_passed = (today - first_day_of_year).days + 1

            data['member_datas_count'] = len(data['member_datas'])
            data['reject_count'] = len(data['reject_list'])

            if data['datas_setting']:
                data['operation_day'] = int(data['datas_setting'][0].get('set_dayoperation', 350))

            if days_passed > data['operation_day']:
                days_passed = data['operation_day']

            for i, m in enumerate(data['member']):
                member_regis = m.get('wo_fname', '')
                NUM_approved = m.get('NUM', 0)
                mem_class1 = m.get('mem_class1', '')
                mem_pic = m.get('mem_pic', '')
                NUM_approved_cal = round((NUM_approved / days_passed) * 100, 1) if days_passed > 0 else 0
                data['member_regis_data_list'].append({
                    'count': i,
                    'wo_fname': member_regis,
                    'NUM_approved_cal': NUM_approved_cal,
                    'NUM_approved': NUM_approved,
                    'mem_class1': mem_class1,
                    'mem_pic': mem_pic
                })

            datas_sum_num_dt_list = [int(r.get('NUM', 0)) for r in data['datas_sum_num_dt']]
            count_datas_sum_num_dt = len(datas_sum_num_dt_list)
            data['datas_sum_num_dt_list_sumValue'] = sum(datas_sum_num_dt_list) if datas_sum_num_dt_list else 0

            if count_datas_sum_num_dt > 0 and data['operation_day'] > 0:
                data['percent_dt'] = round((data['datas_sum_num_dt_list_sumValue'] / (data['operation_day'] * count_datas_sum_num_dt)) * 100, 1)

            for i in range(min(len(data['datas_top6_time']), 10)):
                data['datas_top6_time_list'].append(int(data['datas_top6_time'][i].get('SUM_wo_time', 0)))
                data['mem_top6_time_list'].append(data['datas_top6_time'][i].get('wo_fname', ''))

            for i in range(min(len(data['datas_top6_distance']), 10)):
                data['datas_top6_distance_list'].append(round(float(data['datas_top6_distance'][i].get('SUM_wo_distance', 0)), 2))
                data['mem_top6_distance_list'].append(data['datas_top6_distance'][i].get('wo_fname', ''))

            # Reuse open DB connection `con` for active team challenges instead of opening a 2nd connection
            try:
                from app.services.engagement_service import ensure_engagement_tables, get_active_challenges_progress
                ensure_engagement_tables(con)
                team_challenges = get_active_challenges_progress(cur)
            except Exception as ch_err:
                logger.warning(f"Failed loading challenges: {ch_err}")

            cache_snapshot = copy.deepcopy(data)
            cache_snapshot['mydata_datas'] = []
            _dash_team_cache[str(year_int)] = {
                'ts': now_mono,
                'data': cache_snapshot,
                'team_challenges': copy.deepcopy(team_challenges),
            }

        elapsed = time.time() - start_time
        if elapsed > 3:
            logger.warning(f"Dashboard loading took {elapsed:.2f} seconds")
        else:
            logger.info(f"Dashboard loaded in {elapsed:.2f} seconds")

        return render_template('dashboard.html', 
            headername='Dashboard', 
            team_challenges=team_challenges, 
            datas=data['mydata_datas'], 
            member=data['member_regis_data_list'], 
            member_datas_count=data['member_datas_count'], 
            SUM_wo_time=data['SUM_wo_time'],
            datas_announce=data['datas_announce'], 
            datas_top6_time_list=data['datas_top6_time_list'], 
            mem_top6_time_list=data['mem_top6_time_list'],
            approve_count=data['approve_count'],
            pending_count=data.get('pending_count', 0),
            reject_count=data['reject_count'],
            datas_top6_distance_list=data['datas_top6_distance_list'],
            mem_top6_distance_list=data['mem_top6_distance_list'],
            member_datas=data['member_datas'],
            datas_all_mem_time=data['datas_all_mem_time'],
            percent_dt=data['percent_dt'],
            datas_sum_num_dt_list_sumValue=data['datas_sum_num_dt_list_sumValue'],
            datas_monthly_count=data['datas_monthly_count'],
            reject_list=data['reject_list'],
            continue_day=data['continue_day'],
            datas_total_distance=data['datas_total_distance'],
            datas_total_distance_percent=data['datas_total_distance_percent'],
            selected_year=selected_year,
            year_list=year_list,
            datas_health_comparison=data['datas_health_comparison']
        )
    
    except Exception as e:
        logger.error(f"Dashboard error: {str(e)}", exc_info=True)
        flash("เกิดข้อผิดพลาดในการโหลดข้อมูล กรุณาลองใหม่")
        return redirect(url_for('user.Login'))
    
    finally:
        # Always close connection
        close_db_connection(con)

@dashboard.route("/dashboard/api/health_history/<username>")
def get_health_history(username):
    """API to get approved health history timeline for any member shown in Dashboard Health Comparison"""
    if 'username' not in session:
        return {'error': 'Unauthorized'}, 401

    con = None
    try:
        con = get_db_connection()
        with con.cursor() as cur:
            cur.execute("SELECT mem_user, mem_fname, mem_lname, mem_pic FROM tb_member WHERE mem_user = %s", (username,))
            user_info = cur.fetchone()

            if not user_info:
                cur.execute("SELECT mem_user, mem_fname, mem_lname, mem_pic FROM tb_member WHERE mem_fname = %s", (username,))
                user_info = cur.fetchone()
                if not user_info:
                    user_info = {'mem_user': username, 'mem_fname': username, 'mem_lname': '', 'mem_pic': ''}

            lookup_user = user_info.get('mem_user') or username
            lookup_fname = user_info.get('mem_fname') or username

            cur.execute("""
                SELECT 
                    recorded_at, weight, bp_sys, bp_dia, body_fat, 
                    muscle_mass, visceral_fat, metabolic_age, bmr, 
                    health_status
                FROM tb_health_data 
                WHERE LOWER(mem_fname) IN (LOWER(%s), LOWER(%s)) AND health_status = 1 
                ORDER BY recorded_at ASC
            """, (lookup_user, lookup_fname))
            history = cur.fetchall()
            
            # Format dates for JSON
            formatted_history = []
            if history:
                for record in history:
                    if record.get('recorded_at'):
                        record['date_str'] = record['recorded_at'].strftime('%Y-%m-%d')
                        record['recorded_at'] = record['recorded_at'].isoformat()
                    else:
                        record['date_str'] = '-'
                        record['recorded_at'] = None
                    formatted_history.append(record)
                
            return {
                'user': user_info,
                'history': formatted_history
            }
            
    except Exception as e:
        logger.error(f"API Error: {str(e)}", exc_info=True)
        return {'error': f"Server Error: {str(e)}"}, 500
    finally:
        if con:
            close_db_connection(con)
            

@dashboard.route("/dashboard/cheer/toggle", methods=["POST"])
def toggle_cheer():
    """Toggle cheer status for a workout"""
    if 'username' not in session:
        return jsonify({'status': 'error', 'message': 'Unauthorized'}), 401
    
    try:
        data = request.get_json(silent=True) or {}
        workout_id = data.get('workout_id')
        sender_user = session['username']
        
        if not workout_id:
            return jsonify({'status': 'error', 'message': 'Missing workout_id'}), 400
            
        con = get_db_connection()
        if not con:
            return jsonify({'status': 'error', 'message': 'Database error'}), 500
            
        try:
            with con.cursor() as cur:
                # Check if already cheered
                cur.execute("SELECT id FROM tb_workout_cheers WHERE workout_id = %s AND sender_user = %s", (workout_id, sender_user))
                existing = cur.fetchone()
                
                if existing:
                    # Remove cheer
                    cur.execute("DELETE FROM tb_workout_cheers WHERE id = %s", (existing['id'],))
                    action = 'removed'
                    
                    # Update count
                    cur.execute("SELECT COUNT(*) as count FROM tb_workout_cheers WHERE workout_id = %s", (workout_id,))
                    new_count = cur.fetchone()['count']
                    
                    con.commit()
                    return jsonify({'status': 'success', 'action': action, 'new_count': new_count})
                else:
                    # Add cheer
                    cur.execute("INSERT INTO tb_workout_cheers (workout_id, sender_user) VALUES (%s, %s)", (workout_id, sender_user))
                    action = 'added'
                    
                    # Get workout info for notification
                    cur.execute("SELECT wo_fname, wo_date, wo_distance, wo_time, mem_user FROM tb_workout_inputdata WHERE id = %s", (workout_id,))
                    workout = cur.fetchone()
                    
                    # Update count
                    cur.execute("SELECT COUNT(*) as count FROM tb_workout_cheers WHERE workout_id = %s", (workout_id,))
                    new_count = cur.fetchone()['count']
                    
                    con.commit()
                    
                    # Send notification if cheering someone else
                    user_fname = session.get('fname', sender_user)
                    if workout and workout['mem_user'] != sender_user:
                        dist_val = workout.get('wo_distance') or 0
                        activity_desc = f"{dist_val} km ({workout['wo_time']} min)" if dist_val > 0 else f"{workout['wo_time']} min"
                        try:
                            send_cheer_notification(user_fname, workout['wo_fname'], str(workout['wo_date']), activity_desc)
                        except Exception as e:
                            logger.error(f"Failed to send cheer notification: {e}")
                        try:
                            from app.services.engagement_service import create_notification
                            create_notification(
                                con, workout['mem_user'], sender_user, 'workout_cheer',
                                f"{user_fname} ส่งกำลังใจให้กิจกรรมของคุณ ❤️",
                                f"วันที่ {workout['wo_date']} • {activity_desc}",
                                f"/profile/{workout['mem_user']}"
                            )
                        except Exception:
                            pass
                            
                    return jsonify({'status': 'success', 'action': action, 'new_count': new_count})
                    
        finally:
            close_db_connection(con)
            
    except Exception as e:
        logger.error(f"Toggle cheer error: {e}")
        return jsonify({'status': 'error', 'message': str(e)}), 500
