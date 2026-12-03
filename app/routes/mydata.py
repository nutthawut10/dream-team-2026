from flask import Blueprint, render_template ,request, redirect, url_for, session, flash, jsonify
from server import get_db_connection, close_db_connection, HOST, USER, PASS, DATABASE
import pymysql
import os
from datetime import datetime, timedelta
import calendar

# Local get_db_connection removed, using server.get_db_connection

    

mydata = Blueprint('mydata',__name__)

def date_now_convert():
        global date_now_convert1
        date_now = datetime.now() - timedelta(days=1)
        date_now_convert1 = datetime.strftime(date_now, '%Y')

@mydata.route("/mydata_view")
def mydata_view():
    if 'username' not in session:
        return redirect(url_for('user.Login'))
    
    else:
        username = session['username'] 
        
        # Determine year to show
        selected_year = request.args.get('year')
        if not selected_year:
            # Default to current year (User request)
            selected_year = str(datetime.now().year)
            
        # year_list for dropdown
        current_db_year = int(datetime.now().year)
        # Generate range of years, e.g., 2024 to current + 1
        year_list = [str(y) for y in range(2024, current_db_year + 2)]

        con = None
        try:
            con = get_db_connection()
            if not con:
                raise Exception("Cannot connect to database")
                
            cur = con.cursor()
            
            year_int = int(selected_year) if str(selected_year).isdigit() else current_db_year
            selected_year = str(year_int)
            year_start = f"{year_int}-01-01"
            year_end = f"{year_int}-12-31"

            # 1. Get filtered data for the table using sargable index range instead of YEAR(wo_date)
            sql = "SELECT * FROM tb_workout_inputdata WHERE mem_user = %s AND wo_date >= %s AND wo_date <= %s ORDER BY wo_date DESC"
            cur.execute(sql, (username, year_start, year_end))
            mydata_datas = cur.fetchall()

            # 2. Get Announce (Latest)
            sql = "SELECT * FROM tb_announce ORDER BY id DESC LIMIT 1"
            cur.execute(sql)
            datas_announce = cur.fetchall()

            # 3. Compute Approved Sum Time directly in Python (avoids redundant SQL scan)
            approved_minutes_sum = sum(float(r.get('wo_time') or 0) for r in mydata_datas if r.get('wo_checking') == 1)
            mydata_datas_num = str(len(mydata_datas))
            total_time = round(approved_minutes_sum / 60) if approved_minutes_sum > 0 else 0

            # ---------------------------------------------------------
            # NEW: Dashboard Analysis Logic
            # ---------------------------------------------------------
            
            # 1. Monthly Statistics (For Bar/Line Chart)
            # Initialize dict for all 12 months
            monthly_stats = {i: {'month': calendar.month_name[i], 'distance': 0, 'time': 0, 'count': 0} for i in range(1, 13)}
            
            # 2. Activity Distribution (Day of Week)
            weekday_stats = {i: 0 for i in range(7)} # 0=Monday, 6=Sunday
            
            # 3. Streak Calculation
            dates_list = []
            
            total_distance = 0
            
            # Process data (approved records only for KPIs, streaks, and charts)
            for row in mydata_datas:
                if row.get('wo_checking') != 1:
                    continue
                # Ensure wo_date is a date object
                if isinstance(row['wo_date'], str):
                    w_date = datetime.strptime(row['wo_date'], '%Y-%m-%d').date()
                else:
                    w_date = row['wo_date']
                
                # Filter for monthly stats (Already filtered by year in SQL, but good to be safe)
                if str(w_date.year) == selected_year:
                    m = w_date.month
                    dist = float(row['wo_distance'] or 0)
                    monthly_stats[m]['distance'] += dist
                    monthly_stats[m]['time'] += float(row['wo_time'] or 0)
                    monthly_stats[m]['count'] += 1
                    
                    weekday_stats[w_date.weekday()] += 1
                    dates_list.append(w_date)
                    total_distance += dist

            # Convert to list for template
            monthly_data = [monthly_stats[i] for i in range(1, 13)]
            weekday_data = list(weekday_stats.values()) # [Mon_count, Tue_count, ...]

            # Calculate Streaks
            dates_list = sorted(list(set(dates_list))) # Unique sorted dates
            current_streak = 0
            longest_streak = 0
            total_active_days = len(dates_list)
            mydata_datas_num = str(total_active_days)
            
            if dates_list:
                # Longest Streak
                temp_streak = 1
                max_streak = 1
                for i in range(1, len(dates_list)):
                    delta = dates_list[i] - dates_list[i-1]
                    if delta.days == 1:
                        temp_streak += 1
                    else:
                        max_streak = max(max_streak, temp_streak)
                        temp_streak = 1
                longest_streak = max(max_streak, temp_streak)

                # Current Streak
                today = datetime.now().date()
                last_activity = dates_list[-1]
                
                # If last activity was today or yesterday, streak is alive
                if (today - last_activity).days <= 1:
                    # backtrack to find current streak
                    current_streak = 1
                    for i in range(len(dates_list)-2, -1, -1):
                        if (dates_list[i+1] - dates_list[i]).days == 1:
                            current_streak += 1
                        else:
                            break
                else:
                    current_streak = 0

            # 4. Fetch Full Health & Body Composition Data (not draft)
            cur.execute("""
                SELECT recorded_at, weight, body_fat, muscle_mass, visceral_fat,
                       bp_sys, bp_dia, bmr, metabolic_age
                FROM tb_health_data 
                WHERE LOWER(mem_fname) IN (LOWER(%s), LOWER(%s))
                  AND (health_status IS NULL OR health_status != 3)
                ORDER BY recorded_at ASC
            """, (username, session.get('fname') or username))
            health_rows = cur.fetchall() or []
            
            health_labels = []
            health_weight = []
            health_fat = []
            valid_health_records = []
            
            for h in health_rows:
                rec_at = h.get('recorded_at')
                if not rec_at:
                    continue
                d_str = rec_at.strftime('%Y-%m-%d') if hasattr(rec_at, 'strftime') else str(rec_at)[:10]
                w_num = float(h['weight']) if h.get('weight') and float(h['weight']) > 0 else None
                bf_num = float(h['body_fat']) if h.get('body_fat') and float(h['body_fat']) > 0 else None
                mm_num = float(h['muscle_mass']) if h.get('muscle_mass') and float(h['muscle_mass']) > 0 else None
                vf_num = int(h['visceral_fat']) if h.get('visceral_fat') and int(h['visceral_fat']) > 0 else None
                bmr_num = int(h['bmr']) if h.get('bmr') and int(h['bmr']) > 0 else None
                age_num = int(h['metabolic_age']) if h.get('metabolic_age') and int(h['metabolic_age']) > 0 else None
                sys_num = int(h['bp_sys']) if h.get('bp_sys') and int(h['bp_sys']) > 0 else None
                dia_num = int(h['bp_dia']) if h.get('bp_dia') and int(h['bp_dia']) > 0 else None
                if w_num is not None or bf_num is not None:
                    health_labels.append(d_str)
                    health_weight.append(w_num or 0)
                    health_fat.append(bf_num or 0)
                valid_health_records.append({
                    'date': d_str, 'weight': w_num, 'body_fat': bf_num,
                    'muscle_mass': mm_num, 'visceral_fat': vf_num,
                    'bmr': bmr_num, 'metabolic_age': age_num,
                    'bp_sys': sys_num, 'bp_dia': dia_num,
                })

            latest_health = valid_health_records[-1] if valid_health_records else {}
            def _h_delta(key):
                vals = [r[key] for r in valid_health_records if r.get(key) is not None]
                return round(vals[-1] - vals[0], 1) if len(vals) >= 2 else None

            health_summary = {
                'has_data': bool(latest_health),
                'latest': latest_health,
                'records_count': len(valid_health_records),
                'weight_delta': _h_delta('weight'),
                'fat_delta': _h_delta('body_fat'),
                'muscle_delta': _h_delta('muscle_mass'),
            }

            # 4B. Fetch Personal Health Goals
            health_goal = {}
            try:
                cur.execute("SELECT * FROM tb_health_goals WHERE LOWER(mem_user) = LOWER(%s) LIMIT 1", (username,))
                health_goal = cur.fetchone() or {}
            except Exception:
                health_goal = {}

            # 4C. Fetch Face / Body Studio Summary
            face_summary = {'face_count': 0, 'body_count': 0, 'first_img': None, 'last_img': None, 'first_date': None, 'last_date': None, 'mode': 'face'}
            try:
                cur.execute("""
                    SELECT studio_mode, photo_date, image_path
                    FROM tb_face_daily
                    WHERE LOWER(mem_user) = LOWER(%s)
                    ORDER BY photo_date ASC, id ASC
                """, (username,))
                f_rows = cur.fetchall() or []
                face_only = [r for r in f_rows if (r.get('studio_mode') or 'face') == 'face']
                body_only = [r for r in f_rows if (r.get('studio_mode') or 'face') == 'body']
                face_summary['face_count'] = len(face_only)
                face_summary['body_count'] = len(body_only)
                chosen = face_only if face_only else body_only
                if chosen:
                    face_summary['mode'] = 'face' if face_only else 'body'
                    face_summary['first_img'] = '/' + str(chosen[0]['image_path']).lstrip('/')
                    face_summary['last_img'] = '/' + str(chosen[-1]['image_path']).lstrip('/')
                    fd = chosen[0]['photo_date']
                    ld = chosen[-1]['photo_date']
                    face_summary['first_date'] = fd.isoformat() if hasattr(fd, 'isoformat') else str(fd)[:10]
                    face_summary['last_date'] = ld.isoformat() if hasattr(ld, 'isoformat') else str(ld)[:10]
            except Exception:
                pass

            # 4D. Fetch Fitness Coach Summary
            fitness_summary = {'routines_count': 0, 'logs_count': 0, 'total_volume_kg': 0}
            try:
                cur.execute("SELECT COUNT(*) AS cnt FROM tb_fitness_routines WHERE LOWER(mem_user) = LOWER(%s)", (username,))
                fitness_summary['routines_count'] = int((cur.fetchone() or {}).get('cnt') or 0)
                cur.execute("""
                    SELECT COUNT(*) AS cnt, COALESCE(SUM(sets_done * reps_done * weight_kg), 0) AS vol
                    FROM tb_fitness_logs WHERE LOWER(mem_user) = LOWER(%s)
                """, (username,))
                fl_row = cur.fetchone() or {}
                fitness_summary['logs_count'] = int(fl_row.get('cnt') or 0)
                fitness_summary['total_volume_kg'] = int(round(float(fl_row.get('vol') or 0)))
            except Exception:
                pass

            # ---------------------------------------------------------
            # 5. Achievements Logic (Yearly Based)
            # ---------------------------------------------------------
            
            # A. Fetch Stats for Selected Year (Approved Only)
            cur.execute("""
                SELECT 
                    SUM(wo_distance) as total_dist, 
                    COUNT(DISTINCT DATE(wo_date)) as total_count,
                    MAX(wo_date) as last_active_date
                FROM tb_workout_inputdata 
                WHERE mem_user = %s AND wo_checking = 1 AND year(wo_date) = %s
            """, (username, selected_year))
            year_stats = cur.fetchone()
            
            year_dist = float(year_stats['total_dist'] or 0)
            year_count = int(year_stats['total_count'] or 0)
            
            # Fetch latest activity value IN THIS YEAR for "New Award" detection
            cur.execute("""
                SELECT wo_distance 
                FROM tb_workout_inputdata 
                WHERE mem_user = %s AND wo_checking = 1 AND year(wo_date) = %s
                ORDER BY wo_date DESC, id DESC LIMIT 1
            """, (username, selected_year))
            last_act = cur.fetchone()
            last_dist_val = float(last_act['wo_distance'] or 0) if last_act else 0
            
            # B. Fetch Dates for Streak (Yearly)
            cur.execute("""
                SELECT DISTINCT wo_date 
                FROM tb_workout_inputdata 
                WHERE mem_user = %s AND wo_checking = 1 AND year(wo_date) = %s
                ORDER BY wo_date ASC
            """, (username, selected_year))
            all_dates_rows = cur.fetchall()
            all_dates = []
            for r in all_dates_rows:
                if isinstance(r['wo_date'], str):
                     all_dates.append(datetime.strptime(r['wo_date'], '%Y-%m-%d').date())
                else:
                     all_dates.append(r['wo_date'])
            
            # Calculate Year Longest Streak
            year_longest_streak = 0
            if all_dates:
                temp_streak = 1
                max_streak = 1
                for i in range(1, len(all_dates)):
                    if (all_dates[i] - all_dates[i-1]).days == 1:
                         temp_streak += 1
                    else:
                         max_streak = max(max_streak, temp_streak)
                         temp_streak = 1
                year_longest_streak = max(max_streak, temp_streak)

            # C. Define Achievements Definitions (Adjusted for Yearly Scale?)
            # Keeping same milestones for now, but they apply to the YEAR.
            achievements_def = [
                {'id': 'dist_10', 'type': 'distance', 'threshold': 10, 'title': 'First 10K', 'desc': 'Completed 10 km in ' + str(selected_year), 'icon': 'bi-trophy-fill', 'color': 'bronze'},
                {'id': 'dist_50', 'type': 'distance', 'threshold': 50, 'title': 'Half Century', 'desc': 'Reached 50 km in ' + str(selected_year), 'icon': 'bi-award-fill', 'color': 'silver'},
                {'id': 'dist_100', 'type': 'distance', 'threshold': 100, 'title': 'Century Run', 'desc': 'Accumulated 100 km in ' + str(selected_year), 'icon': 'bi-patch-check-fill', 'color': 'gold'},
                {'id': 'dist_500', 'type': 'distance', 'threshold': 500, 'title': 'Road Warrior', 'desc': 'Hit 500 km in ' + str(selected_year), 'icon': 'bi-stars', 'color': 'platinum'},
                {'id': 'dist_1000', 'type': 'distance', 'threshold': 1000, 'title': 'Kilometer King', 'desc': '1,000 km in a single year!', 'icon': 'bi-gem', 'color': 'diamond'},
                
                {'id': 'cnt_1', 'type': 'count', 'threshold': 1, 'title': 'First Step', 'desc': 'First activity of ' + str(selected_year), 'icon': 'bi-flag-fill', 'color': 'bronze'},
                {'id': 'cnt_10', 'type': 'count', 'threshold': 10, 'title': 'Getting Started', 'desc': 'Logged 10 activities in ' + str(selected_year), 'icon': 'bi-collection-fill', 'color': 'silver'},
                {'id': 'cnt_50', 'type': 'count', 'threshold': 50, 'title': 'Habit Builder', 'desc': 'Logged 50 activities in ' + str(selected_year), 'icon': 'bi-heart-pulse-fill', 'color': 'gold'},
                {'id': 'cnt_100', 'type': 'count', 'threshold': 100, 'title': 'Fitness Fanatic', 'desc': 'Reached 100 activities in ' + str(selected_year), 'icon': 'bi-lightning-charge-fill', 'color': 'platinum'},

                {'id': 'str_3', 'type': 'streak', 'threshold': 3, 'title': 'Hat Trick', 'desc': '3-day streak in ' + str(selected_year), 'icon': 'bi-fire', 'color': 'bronze'},
                {'id': 'str_7', 'type': 'streak', 'threshold': 7, 'title': 'Unstoppable', 'desc': '7-day streak in ' + str(selected_year), 'icon': 'bi-fire', 'color': 'silver'},
                {'id': 'str_30', 'type': 'streak', 'threshold': 30, 'title': 'Monthly Master', 'desc': '30-day streak in ' + str(selected_year), 'icon': 'bi-calendar-check-fill', 'color': 'gold'},
            ]

            user_achievements = []
            new_unlocked = []

            for ach in achievements_def:
                is_unlocked = False
                is_new = False
                
                curr_val = 0
                prev_val = 0 
                
                if ach['type'] == 'distance':
                    curr_val = year_dist
                    prev_val = year_dist - last_dist_val
                elif ach['type'] == 'count':
                    curr_val = year_count
                    prev_val = year_count - 1 
                elif ach['type'] == 'streak':
                    curr_val = year_longest_streak
                    prev_val = 999999 
                
                if curr_val >= ach['threshold']:
                    is_unlocked = True
                    # Only show popup if it happened THIS submission (and data exists for this year)
                    if prev_val < ach['threshold'] and year_count > 0:
                        is_new = True
                
                ach_data = ach.copy()
                ach_data['unlocked'] = is_unlocked
                ach_data['progress'] = min(100, int((curr_val / ach['threshold']) * 100))
                ach_data['current_val'] = curr_val
                ach_data['threshold'] = ach['threshold'] # Ensure threshold is passed
                
                user_achievements.append(ach_data)
                
                if is_new:
                    new_unlocked.append(ach_data)

            # ---------------------------------------------------------
            # 6. Personal Dashboard Insights (Extracted from /dashboard)
            # ---------------------------------------------------------
            my_approved_count = sum(1 for r in mydata_datas if r.get('wo_checking') == 1)
            my_pending_count = sum(1 for r in mydata_datas if r.get('wo_checking') == 0)
            my_rejected_count = sum(1 for r in mydata_datas if r.get('wo_checking') == 2)
            my_total_submitted = my_approved_count + my_pending_count + my_rejected_count
            my_reviewed = my_approved_count + my_rejected_count
            my_pass_rate = round((my_approved_count / my_reviewed) * 100, 1) if my_reviewed > 0 else 100.0

            operation_day = 350
            try:
                cur.execute("SELECT set_dayoperation FROM tb_setting LIMIT 1")
                s_row = cur.fetchone()
                if s_row and s_row.get('set_dayoperation'):
                    operation_day = int(s_row['set_dayoperation'])
            except Exception:
                pass

            today_dt = datetime.now()
            first_day_yr = datetime(year_int, 1, 1)
            if year_int < today_dt.year:
                days_passed = (datetime(year_int, 12, 31) - first_day_yr).days + 1
            elif year_int > today_dt.year:
                days_passed = 0
            else:
                days_passed = (today_dt - first_day_yr).days + 1
            if days_passed > operation_day:
                days_passed = operation_day

            consistency_pct = round((total_active_days / days_passed) * 100, 1) if days_passed > 0 else 0.0
            goal_pct = min(100.0, round((total_active_days / operation_day) * 100, 1)) if operation_day > 0 else 0.0
            target_80_days = int(round(days_passed * 0.8)) if days_passed > 0 else 0
            days_to_80 = max(0, target_80_days - total_active_days)
            avg_mins_per_day = round(approved_minutes_sum / total_active_days, 1) if total_active_days > 0 else 0.0

            # Team ranking for current user (single indexed aggregate query)
            rank_consistency = 0
            rank_time = 0
            rank_distance = 0
            team_total = 0
            team_avg_days = 0.0
            try:
                cur.execute("""
                    SELECT mem_user,
                           COUNT(DISTINCT wo_date) AS active_days,
                           COALESCE(SUM(wo_time), 0) AS sum_time,
                           COALESCE(SUM(wo_distance), 0) AS sum_dist
                    FROM tb_workout_inputdata
                    WHERE wo_date >= %s AND wo_date <= %s AND wo_checking = 1
                    GROUP BY mem_user
                """, (year_start, year_end))
                lb_rows = cur.fetchall() or []
                team_total = len(lb_rows)
                if team_total > 0:
                    team_avg_days = round(sum(int(r.get('active_days') or 0) for r in lb_rows) / team_total, 1)
                    by_days = sorted(lb_rows, key=lambda r: (int(r.get('active_days') or 0), float(r.get('sum_time') or 0)), reverse=True)
                    by_time = sorted(lb_rows, key=lambda r: float(r.get('sum_time') or 0), reverse=True)
                    by_dist = sorted(lb_rows, key=lambda r: float(r.get('sum_dist') or 0), reverse=True)
                    u_low = str(username).lower()
                    for idx, r in enumerate(by_days, 1):
                        if str(r.get('mem_user') or '').lower() == u_low:
                            rank_consistency = idx
                            break
                    for idx, r in enumerate(by_time, 1):
                        if str(r.get('mem_user') or '').lower() == u_low:
                            rank_time = idx
                            break
                    for idx, r in enumerate(by_dist, 1):
                        if str(r.get('mem_user') or '').lower() == u_low:
                            rank_distance = idx
                            break
            except Exception:
                pass

            # Total cheers (High Five) received in selected year
            total_cheers = 0
            try:
                cur.execute("""
                    SELECT COUNT(*) AS cnt
                    FROM tb_workout_cheers c
                    INNER JOIN tb_workout_inputdata w ON c.workout_id = w.id
                    WHERE LOWER(w.mem_user) = LOWER(%s) AND w.wo_date >= %s AND w.wo_date <= %s
                """, (username, year_start, year_end))
                c_row = cur.fetchone()
                total_cheers = int((c_row or {}).get('cnt') or 0)
            except Exception:
                pass

            # 6B. Deep Personal Analytics (Weekly Goal, MoM Growth, Best Day, Calories, Smart Insights)
            today_d = datetime.now().date()
            week_start = today_d - timedelta(days=today_d.weekday())
            this_week_mins = 0.0
            this_month_mins = 0.0
            prev_month_mins = 0.0
            cur_m_num = today_d.month
            prev_m_num = cur_m_num - 1 if cur_m_num > 1 else 12
            prev_m_yr = today_d.year if cur_m_num > 1 else today_d.year - 1

            for row in mydata_datas:
                if row.get('wo_checking') != 1:
                    continue
                wd = datetime.strptime(row['wo_date'], '%Y-%m-%d').date() if isinstance(row['wo_date'], str) else row['wo_date']
                mins_v = float(row.get('wo_time') or 0)
                if wd >= week_start and wd <= today_d:
                    this_week_mins += mins_v
                if wd.year == today_d.year and wd.month == cur_m_num:
                    this_month_mins += mins_v
                elif wd.year == prev_m_yr and wd.month == prev_m_num:
                    prev_month_mins += mins_v

            weekly_target_mins = int(health_goal.get('target_weekly_mins') or 150)
            if weekly_target_mins < 30:
                weekly_target_mins = 150
            weekly_goal_pct = min(100, int(round((this_week_mins / weekly_target_mins) * 100)))
            mom_pct = None
            if prev_month_mins > 0:
                mom_pct = round(((this_month_mins - prev_month_mins) / prev_month_mins) * 100, 1)

            thai_weekdays = ['จันทร์', 'อังคาร', 'พุธ', 'พฤหัสฯ', 'ศุกร์', 'เสาร์', 'อาทิตย์']
            best_wd_idx = max(range(7), key=lambda i: weekday_stats[i]) if any(weekday_stats.values()) else None
            best_weekday_name = thai_weekdays[best_wd_idx] if best_wd_idx is not None else '-'
            best_weekday_cnt = weekday_stats[best_wd_idx] if best_wd_idx is not None else 0

            # Estimated calories burned using member weight (MET ~ 7.0 moderate-vigorous avg)
            ref_weight = float(latest_health.get('weight') or 70.0)
            est_kcal_total = int(round((7.0 * 3.5 * ref_weight / 200.0) * approved_minutes_sum))
            avg_pace = round(approved_minutes_sum / total_distance, 1) if total_distance >= 1.0 else None

            smart_insights = []
            if this_week_mins >= weekly_target_mins:
                smart_insights.append({
                    'icon': 'bi-check-circle-fill text-success',
                    'text': f'สัปดาห์นี้คุณออกกำลังกายครบเป้าหมายแล้ว ({int(round(this_week_mins))}/{weekly_target_mins} นาที) ยอดเยี่ยมมาก!'
                })
            else:
                rem_w = max(0, int(round(weekly_target_mins - this_week_mins)))
                smart_insights.append({
                    'icon': 'bi-lightning-charge-fill text-primary',
                    'text': f'สัปดาห์นี้สะสมแล้ว {int(round(this_week_mins))} นาที — เหลืออีก {rem_w} นาทีจะครบเป้ารายสัปดาห์ ({weekly_target_mins} น.)'
                })

            if best_wd_idx is not None:
                smart_insights.append({
                    'icon': 'bi-calendar-heart-fill text-info',
                    'text': f'วันที่คุณฟิตที่สุดคือวัน{best_weekday_name} ({best_weekday_cnt} ครั้ง) เฉลี่ย {avg_mins_per_day} นาที/วันที่ออกกำลังกาย'
                })

            if latest_health.get('weight') is not None and health_goal.get('target_weight'):
                tw_g = float(health_goal['target_weight'])
                w_gap = round(float(latest_health['weight']) - tw_g, 1)
                if abs(w_gap) <= 0.5:
                    smart_insights.append({'icon': 'bi-trophy-fill text-warning', 'text': f'น้ำหนักปัจจุบัน ({latest_health["weight"]} kg) ถึงเป้าหมาย {tw_g} kg แล้ว!'})
                elif w_gap > 0:
                    smart_insights.append({'icon': 'bi-bullseye text-warning', 'text': f'น้ำหนักปัจจุบัน {latest_health["weight"]} kg ห่างจากเป้า ({tw_g} kg) อีก {w_gap} kg'})
                else:
                    smart_insights.append({'icon': 'bi-bullseye text-success', 'text': f'น้ำหนักปัจจุบัน {latest_health["weight"]} kg ต่ำกว่าเป้าหมาย {tw_g} kg อยู่ {abs(w_gap)} kg'})
            elif health_summary['weight_delta'] is not None:
                wd_v = health_summary['weight_delta']
                smart_insights.append({
                    'icon': 'bi-heart-pulse-fill text-danger',
                    'text': f'แนวโน้มน้ำหนักจากการบันทึกสุขภาพเปลี่ยน {"+" if wd_v > 0 else ""}{wd_v} kg (เผาผลาญสะสมประมาณ {est_kcal_total:,} kcal)'
                })

            # 6C. AI Nutrition, Energy Balance & Hydration Analytics (Last 14 Days)
            nutrition_analytics = {
                'has_profile': False,
                'has_meals': False,
                'logged_days': 0,
                'total_meals_14d': 0,
                'tdee': 0,
                'bmr': 0,
                'daily_target': 0,
                'protein_goal': 0,
                'carbs_goal': 0,
                'fat_goal': 0,
                'water_goal': 2200,
                'avg_consumed': 0,
                'avg_protein': 0.0,
                'avg_carbs': 0.0,
                'avg_fat': 0.0,
                'avg_sugar': 0.0,
                'avg_water': 0,
                'avg_health_score': 0.0,
                'protein_pct': 0,
                'water_pct': 0,
                'on_target_days': 0,
                'on_target_pct': 0,
                'total_burned_14d': 0,
                'est_fat_change_14d': 0.0,
                'labels': [],
                'consumed_series': [],
                'target_series': [],
                'tdee_series': [],
                'burned_series': [],
                'macro_kcal': [0, 0, 0],
                'meal_type_pct': {'breakfast': 0, 'lunch': 0, 'dinner': 0, 'snack': 0},
            }
            try:
                from app.services.nutrition_service import ensure_nutrition_tables, calculate_tdee_plan
                ensure_nutrition_tables(con)
                cur.execute("SELECT * FROM tb_nutrition_profile WHERE LOWER(mem_user) = LOWER(%s) LIMIT 1", (username,))
                n_prof = cur.fetchone()
                if n_prof:
                    n_plan = calculate_tdee_plan(
                        n_prof['gender'], n_prof['age'], n_prof['height_cm'],
                        latest_health.get('weight') or n_prof['current_weight'],
                        n_prof['target_weight'], n_prof['activity_level'], n_prof['weekly_loss_kg']
                    )
                    nutrition_analytics['has_profile'] = True
                else:
                    n_plan = calculate_tdee_plan('male', 30, 170.0, ref_weight, max(45.0, ref_weight - 5.0), 'moderate', 0.5)

                nutrition_analytics.update({
                    'tdee': n_plan['tdee'],
                    'bmr': n_plan['bmr'],
                    'daily_target': n_plan['daily_calorie_target'],
                    'protein_goal': n_plan['protein_g'],
                    'carbs_goal': n_plan['carbs_g'],
                    'fat_goal': n_plan['fat_g'],
                    'water_goal': n_plan['water_goal_ml'],
                })

                start_14 = today_d - timedelta(days=13)
                thai_m_short = ['', 'ม.ค.', 'ก.พ.', 'มี.ค.', 'เม.ย.', 'พ.ค.', 'มิ.ย.', 'ก.ค.', 'ส.ค.', 'ก.ย.', 'ต.ค.', 'พ.ย.', 'ธ.ค.']

                cur.execute("""
                    SELECT meal_date, meal_type, calories, protein_g, carbs_g, fat_g, sugar_g, health_score
                    FROM tb_nutrition_meals
                    WHERE LOWER(mem_user) = LOWER(%s) AND meal_date >= %s AND meal_date <= %s
                """, (username, start_14, today_d))
                m_rows_14 = cur.fetchall() or []

                cur.execute("""
                    SELECT log_date, water_ml
                    FROM tb_nutrition_water
                    WHERE LOWER(mem_user) = LOWER(%s) AND log_date >= %s AND log_date <= %s
                """, (username, start_14, today_d))
                w_rows_14 = cur.fetchall() or []

                cur.execute("""
                    SELECT DATE(wo_date) AS d, COALESCE(SUM(wo_time), 0) AS mins
                    FROM tb_workout_inputdata
                    WHERE LOWER(mem_user) = LOWER(%s) AND wo_checking IN (0, 1)
                      AND wo_date >= %s AND wo_date <= %s
                    GROUP BY DATE(wo_date)
                """, (username, start_14, today_d))
                wo_14_map = {}
                for r in (cur.fetchall() or []):
                    if r.get('d'):
                        ds = r['d'].isoformat() if hasattr(r['d'], 'isoformat') else str(r['d'])[:10]
                        wo_14_map[ds] = int(round((7.0 * 3.5 * ref_weight / 200.0) * float(r.get('mins') or 0)))

                day_meal_agg = {}
                meal_type_totals = {'breakfast': 0, 'lunch': 0, 'dinner': 0, 'snack': 0}
                score_sum = 0
                for mr in m_rows_14:
                    ds = mr['meal_date'].isoformat() if hasattr(mr['meal_date'], 'isoformat') else str(mr['meal_date'])[:10]
                    agg = day_meal_agg.setdefault(ds, {'cal': 0, 'p': 0.0, 'c': 0.0, 'f': 0.0, 's': 0.0})
                    cal_v = int(mr.get('calories') or 0)
                    agg['cal'] += cal_v
                    agg['p'] += float(mr.get('protein_g') or 0)
                    agg['c'] += float(mr.get('carbs_g') or 0)
                    agg['f'] += float(mr.get('fat_g') or 0)
                    agg['s'] += float(mr.get('sugar_g') or 0)
                    mt = str(mr.get('meal_type') or 'lunch').lower()
                    if mt in meal_type_totals:
                        meal_type_totals[mt] += cal_v
                    score_sum += int(mr.get('health_score') or 7)

                water_14_map = {}
                for wr in w_rows_14:
                    ds = wr['log_date'].isoformat() if hasattr(wr['log_date'], 'isoformat') else str(wr['log_date'])[:10]
                    water_14_map[ds] = int(wr.get('water_ml') or 0)

                labels_14, cons_14, tgt_14, tdee_14, burn_14 = [], [], [], [], []
                on_target_cnt = 0
                total_deficit_14d = 0
                for off in range(14):
                    cd = start_14 + timedelta(days=off)
                    ds = cd.isoformat()
                    labels_14.append(f"{cd.day} {thai_m_short[cd.month]}")
                    c_val = day_meal_agg.get(ds, {}).get('cal', 0)
                    b_val = wo_14_map.get(ds, 0)
                    dyn_tgt = n_plan['daily_calorie_target'] + b_val
                    cons_14.append(c_val)
                    burn_14.append(b_val)
                    tgt_14.append(dyn_tgt)
                    tdee_14.append(n_plan['tdee'])
                    if c_val > 0:
                        if c_val <= dyn_tgt:
                            on_target_cnt += 1
                        total_deficit_14d += (n_plan['tdee'] + b_val - c_val)

                logged_days = len(day_meal_agg)
                nutrition_analytics['labels'] = labels_14
                nutrition_analytics['consumed_series'] = cons_14
                nutrition_analytics['target_series'] = tgt_14
                nutrition_analytics['tdee_series'] = tdee_14
                nutrition_analytics['burned_series'] = burn_14
                nutrition_analytics['total_burned_14d'] = sum(burn_14)
                nutrition_analytics['total_meals_14d'] = len(m_rows_14)
                nutrition_analytics['logged_days'] = logged_days

                if logged_days > 0:
                    nutrition_analytics['has_meals'] = True
                    tot_c = sum(v['cal'] for v in day_meal_agg.values())
                    tot_p = sum(v['p'] for v in day_meal_agg.values())
                    tot_cb = sum(v['c'] for v in day_meal_agg.values())
                    tot_f = sum(v['f'] for v in day_meal_agg.values())
                    tot_s = sum(v['s'] for v in day_meal_agg.values())
                    avg_cons = int(round(tot_c / logged_days))
                    avg_p = round(tot_p / logged_days, 1)
                    avg_cb = round(tot_cb / logged_days, 1)
                    avg_f = round(tot_f / logged_days, 1)
                    nutrition_analytics.update({
                        'avg_consumed': avg_cons,
                        'avg_protein': avg_p,
                        'avg_carbs': avg_cb,
                        'avg_fat': avg_f,
                        'avg_sugar': round(tot_s / logged_days, 1),
                        'avg_health_score': round(score_sum / max(1, len(m_rows_14)), 1),
                        'protein_pct': min(150, int(round((avg_p / max(1, n_plan['protein_g'])) * 100))),
                        'on_target_days': on_target_cnt,
                        'on_target_pct': int(round((on_target_cnt / logged_days) * 100)),
                        'est_fat_change_14d': round(-total_deficit_14d / 7700.0, 2),
                        'macro_kcal': [int(round(avg_p * 4)), int(round(avg_cb * 4)), int(round(avg_f * 9))],
                    })
                    tot_mt = max(1, sum(meal_type_totals.values()))
                    nutrition_analytics['meal_type_pct'] = {
                        k: int(round((v / tot_mt) * 100)) for k, v in meal_type_totals.items()
                    }
                    # Add smart nutrition insight
                    if nutrition_analytics['protein_pct'] >= 85:
                        smart_insights.append({
                            'icon': 'bi-stars text-warning',
                            'text': f'โภชนาการ 14 วันล่าสุด: กินเฉลี่ย {avg_cons:,} kcal/วัน (โปรตีน {avg_p}g — {nutrition_analytics["protein_pct"]}% ของเป้า) อยู่ในงบ {on_target_cnt}/{logged_days} วัน'
                        })
                    else:
                        smart_insights.append({
                            'icon': 'bi-egg-fried text-warning',
                            'text': f'โภชนาการ 14 วันล่าสุด: กินเฉลี่ย {avg_cons:,} kcal/วัน โปรตีนเฉลี่ย {avg_p}g/{n_plan["protein_g"]}g — แนะนำเพิ่มโปรตีนอีก ~{int(round(max(0, n_plan["protein_g"] - avg_p)))}g/วัน'
                        })

                water_vals = [v for v in water_14_map.values() if v > 0]
                if water_vals:
                    avg_w = int(round(sum(water_vals) / len(water_vals)))
                    nutrition_analytics['avg_water'] = avg_w
                    nutrition_analytics['water_pct'] = min(100, int(round((avg_w / max(1, n_plan['water_goal_ml'])) * 100)))
            except Exception as ne:
                print(f"Nutrition analytics error in mydata_view: {ne}")

            analytics_hub = {
                'this_week_mins': int(round(this_week_mins)),
                'weekly_target_mins': weekly_target_mins,
                'weekly_goal_pct': weekly_goal_pct,
                'this_month_mins': int(round(this_month_mins)),
                'prev_month_mins': int(round(prev_month_mins)),
                'mom_pct': mom_pct,
                'best_weekday_name': best_weekday_name,
                'best_weekday_cnt': best_weekday_cnt,
                'est_kcal_total': est_kcal_total,
                'avg_pace': avg_pace,
                'insights': smart_insights,
            }

            personal_dash = {
                'approved_count': my_approved_count,
                'pending_count': my_pending_count,
                'rejected_count': my_rejected_count,
                'total_submitted': my_total_submitted,
                'pass_rate': my_pass_rate,
                'operation_day': operation_day,
                'days_passed': days_passed,
                'consistency_pct': consistency_pct,
                'goal_pct': goal_pct,
                'days_to_80': days_to_80,
                'avg_mins_per_day': avg_mins_per_day,
                'rank_consistency': rank_consistency,
                'rank_time': rank_time,
                'rank_distance': rank_distance,
                'team_total': team_total,
                'team_avg_days': team_avg_days,
                'total_cheers': total_cheers,
            }

            # ---------------------------------------------------------
            # 6D. External Health Sync Steps & Vitals (for My Data page)
            # ---------------------------------------------------------
            steps_by_date = {}
            year_steps_stats = {
                'total_steps': 0,
                'avg_steps': 0,
                'days_with_steps': 0,
                'goal_passed_days': 0,
                'admin_step_goal': 10000,
                'best_day_steps': 0,
            }
            synced_health_vitals = {}
            try:
                from app.routes.health_sync import (
                    ensure_health_sync_tables,
                    get_admin_activity_rules,
                    get_latest_synced_health_metrics,
                )
                ensure_health_sync_tables(con)
                _, admin_step_goal, _ = get_admin_activity_rules(con)
                year_steps_stats['admin_step_goal'] = int(admin_step_goal or 10000)
                cur.execute("""
                    SELECT step_date, steps, distance_km, calories_kcal, source_app
                    FROM tb_daily_steps
                    WHERE LOWER(mem_user) = LOWER(%s) AND step_date >= %s AND step_date <= %s
                    ORDER BY step_date DESC
                """, (username, year_start, year_end))
                s_rows = cur.fetchall() or []
                tot_st = 0
                passed_st = 0
                best_st = 0
                for sr in s_rows:
                    sd = sr['step_date'].isoformat() if hasattr(sr['step_date'], 'isoformat') else str(sr['step_date'])[:10]
                    st_v = int(sr.get('steps') or 0)
                    if st_v <= 0:
                        continue
                    is_p = st_v >= year_steps_stats['admin_step_goal']
                    steps_by_date[sd] = {
                        'steps': st_v,
                        'distance_km': round(float(sr.get('distance_km') or 0), 2),
                        'calories_kcal': int(sr.get('calories_kcal') or 0),
                        'source_app': sr.get('source_app') or 'Health Connect',
                        'passed': is_p,
                    }
                    tot_st += st_v
                    if is_p:
                        passed_st += 1
                    if st_v > best_st:
                        best_st = st_v
                days_cnt = len(steps_by_date)
                year_steps_stats['total_steps'] = tot_st
                year_steps_stats['days_with_steps'] = days_cnt
                year_steps_stats['goal_passed_days'] = passed_st
                year_steps_stats['best_day_steps'] = best_st
                year_steps_stats['avg_steps'] = int(round(tot_st / days_cnt)) if days_cnt > 0 else 0
                synced_health_vitals = get_latest_synced_health_metrics(con, username)
            except Exception as hse:
                print(f"Health sync steps load error in mydata_view: {hse}")

            # ---------------------------------------------------------
            # 7. Filter Out Seen Achievements
            # ---------------------------------------------------------
            if new_unlocked:
                # Get list of seen achievements from DB
                cur.execute("SELECT achievement_id FROM tb_achievement_seen WHERE mem_user = %s", (username,))
                seen_rows = cur.fetchall()
                seen_ids = [r['achievement_id'] for r in seen_rows]
                
                # Filter new_unlocked to exclude those already seen
                new_unlocked = [ach for ach in new_unlocked if ach['id'] not in seen_ids]

            return render_template('mydata.html', 
                                   headername='My Activity Dashboard', 
                                   datas=mydata_datas, 
                                   datas_announce=datas_announce, 
                                   mydata_datas_num=mydata_datas_num,
                                   SUM_wo_time=total_time,
                                   year_list=year_list,
                                   selected_year=selected_year,
                                   monthly_data=monthly_data,
                                   weekday_data=weekday_data,
                                   current_streak=current_streak,
                                   longest_streak=longest_streak,
                                   total_active_days=total_active_days,
                                   health_labels=health_labels,
                                   health_weight=health_weight,
                                   health_fat=health_fat,
                                   health_summary=health_summary,
                                   health_goal=health_goal,
                                   face_summary=face_summary,
                                   fitness_summary=fitness_summary,
                                   analytics_hub=analytics_hub,
                                   nutrition_analytics=nutrition_analytics,
                                   user_achievements=user_achievements,
                                   new_unlocked=new_unlocked,
                                   total_distance=total_distance,
                                   personal_dash=personal_dash,
                                   steps_by_date=steps_by_date,
                                   year_steps_stats=year_steps_stats,
                                   synced_health_vitals=synced_health_vitals)
        except Exception as e:
            print(f"Error in mydata_view: {str(e)}")
            flash("เกิดข้อผิดพลาดในการโหลดข้อมูล")
            return redirect(url_for('user.Login'))
        finally:
            if con:
                close_db_connection(con)
    
@mydata.route("/editmydata",methods = ["POST"])
def Editmydata():
    if 'username' not in session:
        return redirect(url_for('user.Login'))
    if request.method == "POST":
        username = session['username']
        id = request.form.get("id", "").strip()
        wo_time_raw = request.form.get("wo_time", "").strip()
        wo_date = request.form.get("wo_date", "").strip()
        wo_distance_raw = request.form.get("wo_distance", "0").strip()
        file = request.files.get('files')

        try:
            wo_time = float(wo_time_raw)
            if wo_time <= 0 or wo_time > 1440:
                raise ValueError("invalid time")
        except (TypeError, ValueError):
            flash("กรุณากรอกระยะเวลาออกกำลังกายให้ถูกต้อง (1 - 1440 นาที)")
            return redirect(url_for('mydata.mydata_view'))

        try:
            wo_distance = float(wo_distance_raw) if wo_distance_raw != "" else 0.0
            if wo_distance < 0 or wo_distance > 500:
                raise ValueError("invalid distance")
        except (TypeError, ValueError):
            flash("กรุณากรอกระยะทางให้ถูกต้อง")
            return redirect(url_for('mydata.mydata_view'))

        try:
            parsed_date = datetime.strptime(wo_date, '%Y-%m-%d').date()
            if parsed_date > datetime.now().date():
                flash("ไม่สามารถเลือกวันที่ในอนาคตได้")
                return redirect(url_for('mydata.mydata_view'))
        except ValueError:
            flash("รูปแบบวันที่ไม่ถูกต้อง")
            return redirect(url_for('mydata.mydata_view'))
        
        con = None
        try:
            con = get_db_connection()
            if not con:
                raise Exception("Cannot connect to database")
                
            cur = con.cursor()
            
            if not file or file.filename == "":
                sql = "UPDATE tb_workout_inputdata set wo_time = %s, wo_date = %s, wo_distance = %s, wo_checking = 0 WHERE id = %s AND mem_user = %s"
                cur.execute(sql, (wo_time, wo_date, wo_distance, id, username))
                con.commit()

            else:
                from werkzeug.utils import secure_filename
                import uuid
                allowed_exts = {'.png', '.jpg', '.jpeg', '.gif', '.webp'}
                raw_filename = file.filename or ''
                ext = os.path.splitext(raw_filename)[1].lower()
                safe_name = secure_filename(raw_filename)
                if not safe_name or not os.path.splitext(safe_name)[1]:
                    safe_name = f"workout{ext}"
                if ext not in allowed_exts:
                    flash("ไฟล์ต้องเป็น png, jpg, jpeg, gif, webp เท่านั้น")
                    return redirect(url_for('mydata.mydata_view'))

                upload_folder = 'static/images'
                current_dir = os.path.dirname(os.path.abspath(__file__))
                project_root = os.path.dirname(os.path.dirname(current_dir))
                img_folder = os.path.join(project_root, 'static', 'images')
                os.makedirs(img_folder, exist_ok=True)
                
                unique_name = f"{uuid.uuid4().hex[:8]}_{secure_filename(username) or 'user'}_{safe_name}"
                file.save(os.path.join(img_folder, unique_name))
                path = upload_folder + "/" + unique_name

                sql = "UPDATE tb_workout_inputdata set wo_pic = %s, wo_time = %s, wo_date = %s, wo_distance = %s, wo_checking = 0 WHERE id = %s AND mem_user = %s"
                cur.execute(sql, (path, wo_time, wo_date, wo_distance, id, username))
                con.commit()

            flash("บันทึกข้อมูล สำเร็จ")
            return redirect(url_for('mydata.mydata_view'))
        except Exception as e:
            print(f"Error in Editmydata: {str(e)}")
            flash("เกิดข้อผิดพลาดในการบันทึกข้อมูล")
            return redirect(url_for('mydata.mydata_view'))
        finally:
            if con:
                close_db_connection(con)
    
    return redirect(url_for('mydata.mydata_view'))
    
@mydata.route("/mydata_del", methods=["POST"])
def mydata_del():
    if 'username' not in session:
        return redirect(url_for('user.Login'))
    if request.method == "POST":
        username = session['username']
        id = request.form["id"]

        con = None
        try:
            con = get_db_connection()
            if not con:
                raise Exception("Cannot connect to database")
                
            cur = con.cursor()
            sql_delete = "DELETE FROM tb_workout_inputdata WHERE id = %s AND mem_user = %s"
            cur.execute(sql_delete, (id, username))
            con.commit()
    
            flash("บันทึกข้อมูล สำเร็จ")
            return redirect(url_for('mydata.mydata_view'))
        except Exception as e:
            print(f"Error in mydata_del: {str(e)}")
            flash("เกิดข้อผิดพลาดในการลบข้อมูล")
            return redirect(url_for('mydata.mydata_view'))
        finally:
            if con:
                close_db_connection(con)
                    
    return redirect(url_for('mydata.mydata_view'))

@mydata.route("/ack_achievement", methods=["POST"])
def ack_achievement():
    if 'username' not in session:
        return jsonify({'status': 'error', 'message': 'Unauthorized'}), 401
    
    try:
        data = request.get_json(silent=True) or {}
        ids = data.get('ids', [])
        
        if not ids:
             return jsonify({'status': 'ok'})

        username = session['username']
        
        con = get_db_connection()
        if not con:
             return jsonify({'status': 'error', 'message': 'Database error'}), 500
             
        try:
            with con.cursor() as cur:
                # Insert each ID
                # Use IGNORE to prevent errors if already exists (though we check in frontend, good safety)
                # Or just simple insert and catch error - but let's try loop for simplicity with basic checks
                for aid in ids:
                    # Check if exists first to avoid duplicate errors if table doesn't have unique constraint or to be safe
                    cur.execute("SELECT id FROM tb_achievement_seen WHERE mem_user = %s AND achievement_id = %s", (username, aid))
                    if not cur.fetchone():
                        cur.execute("INSERT INTO tb_achievement_seen (mem_user, achievement_id) VALUES (%s, %s)", (username, aid))
                
                con.commit()
                return jsonify({'status': 'success'})
        finally:
            close_db_connection(con)
            
    except Exception as e:
        print(f"Error in ack_achievement: {str(e)}")
        return jsonify({'status': 'error', 'message': str(e)}), 500