from datetime import datetime, date, timedelta
import io
import os
import secrets
import time
from flask import Blueprint, render_template, request, redirect, url_for, session, flash, jsonify, send_file
from werkzeug.utils import secure_filename
from server import get_db_connection, close_db_connection
from app.routes.member import calculate_age_from_birthdate
from app.services.engagement_service import (
    ensure_engagement_tables,
    create_notification,
    compute_member_badges,
    get_streak_freeze_status,
)

profile_edit = Blueprint('profile_edit', __name__)

PROFILE_REACTIONS = {'like', 'love', 'fire', 'clap', 'wow'}


def ensure_profile_social_tables(con):
    """Ensure profile likes & wall comments tables exist."""
    with con.cursor() as cur:
        cur.execute("""
            CREATE TABLE IF NOT EXISTS tb_profile_likes (
                id INT AUTO_INCREMENT PRIMARY KEY,
                profile_user VARCHAR(100) NOT NULL,
                sender_user VARCHAR(100) NOT NULL,
                reaction_type VARCHAR(20) NOT NULL DEFAULT 'like',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                UNIQUE KEY uq_prof_sender (profile_user, sender_user),
                INDEX idx_prof_user (profile_user)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
        """)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS tb_profile_comments (
                id INT AUTO_INCREMENT PRIMARY KEY,
                profile_user VARCHAR(100) NOT NULL,
                sender_user VARCHAR(100) NOT NULL,
                comment_text TEXT NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                INDEX idx_prof_cmt_user (profile_user)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
        """)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS tb_profile_share (
                mem_user VARCHAR(100) PRIMARY KEY,
                share_token VARCHAR(64) NOT NULL UNIQUE,
                is_enabled TINYINT(1) NOT NULL DEFAULT 1,
                show_workouts TINYINT(1) NOT NULL DEFAULT 1,
                show_badges TINYINT(1) NOT NULL DEFAULT 1,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
        """)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS tb_profile_meta (
                mem_user VARCHAR(100) PRIMARY KEY,
                bio VARCHAR(300) DEFAULT '',
                fav_sport VARCHAR(200) DEFAULT '',
                cover_theme VARCHAR(30) DEFAULT 'ocean',
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
        """)
        con.commit()


def _resolve_member(cur, identifier: str):
    """Resolve a member by mem_user (exact/case-insensitive) or fallback by mem_fname."""
    ident = (identifier or '').strip()
    if not ident:
        return None
    cur.execute("SELECT * FROM tb_member WHERE LOWER(mem_user) = LOWER(%s) LIMIT 1", (ident,))
    row = cur.fetchone()
    if row:
        return row
    cur.execute("SELECT * FROM tb_member WHERE LOWER(mem_fname) = LOWER(%s) LIMIT 1", (ident,))
    return cur.fetchone()


def _compute_streaks(date_strings):
    """Compute current streak and best streak from sorted/unique YYYY-MM-DD strings."""
    dates = sorted({datetime.strptime(d, '%Y-%m-%d').date() for d in date_strings if d})
    if not dates:
        return 0, 0
    best = 1
    run = 1
    for i in range(1, len(dates)):
        if (dates[i] - dates[i - 1]).days == 1:
            run += 1
            if run > best:
                best = run
        else:
            run = 1

    today = date.today()
    cur_streak = 0
    if dates[-1] >= today - timedelta(days=1):
        cur_streak = 1
        for i in range(len(dates) - 1, 0, -1):
            if (dates[i] - dates[i - 1]).days == 1:
                cur_streak += 1
            else:
                break
    return cur_streak, best


def _build_profile_like_summary(cur, profile_user: str, current_user: str):
    cur.execute("""
        SELECT l.sender_user, COALESCE(NULLIF(l.reaction_type, ''), 'like') AS reaction_type,
               COALESCE(NULLIF(m.mem_fname, ''), l.sender_user) AS display_name
        FROM tb_profile_likes l
        LEFT JOIN tb_member m ON LOWER(l.sender_user) = LOWER(m.mem_user)
        WHERE LOWER(l.profile_user) = LOWER(%s)
        ORDER BY (LOWER(l.sender_user) = LOWER(%s)) DESC, l.id DESC
    """, (profile_user, current_user))
    rows = cur.fetchall() or []
    total = len(rows)
    my_reaction = None
    counts = {}
    for r in rows:
        rt = r.get('reaction_type') or 'like'
        if rt not in PROFILE_REACTIONS:
            rt = 'like'
        counts[rt] = counts.get(rt, 0) + 1
        if (r.get('sender_user') or '').lower() == (current_user or '').lower():
            my_reaction = rt
    top_reactions = [k for k, _ in sorted(counts.items(), key=lambda kv: kv[1], reverse=True)[:3]]
    return total, my_reaction, top_reactions


@profile_edit.route("/profile_editview")
@profile_edit.route("/profile/<target_identifier>")
def Profile_editview(target_identifier=None):
    if 'username' not in session:
        return redirect(url_for('user.Login'))

    viewer = session['username']
    req_user = target_identifier or request.args.get('user') or viewer
    cur_year = datetime.now().year
    try:
        selected_year = int(request.args.get('year') or cur_year)
    except (ValueError, TypeError):
        selected_year = cur_year

    con = None
    try:
        con = get_db_connection()
        if not con:
            raise Exception("Cannot connect to database")

        ensure_profile_social_tables(con)
        ensure_engagement_tables(con)
        with con.cursor() as cur:
            target_mem = _resolve_member(cur, req_user)
            if not target_mem:
                flash("ไม่พบข้อมูลสมาชิกที่ต้องการ")
                return redirect(url_for('dashboard.Dashboarddata'))

            target_user = target_mem['mem_user']
            is_owner = (target_user.lower() == viewer.lower())

            # Auto-sync age from birthdate if out of date
            computed_age = calculate_age_from_birthdate(target_mem.get('mem_birdthdate'))
            if computed_age is not None and str(target_mem.get('mem_age') or '') != str(computed_age):
                target_mem['mem_age'] = computed_age
                cur.execute("UPDATE tb_member SET mem_age = %s WHERE mem_id = %s", (computed_age, target_mem['mem_id']))
                con.commit()

            # Viewer profile pic for comment box
            cur.execute("SELECT mem_pic, mem_fname FROM tb_member WHERE LOWER(mem_user) = LOWER(%s) LIMIT 1", (viewer,))
            viewer_row = cur.fetchone() or {}
            viewer_pic = viewer_row.get('mem_pic') or ''

            # Available years for this member (workout + health)
            cur.execute(
                "SELECT DISTINCT YEAR(wo_date) AS y FROM tb_workout_inputdata WHERE LOWER(mem_user) = LOWER(%s) AND wo_date IS NOT NULL ORDER BY y DESC",
                (target_user,)
            )
            year_list = [int(r['y']) for r in (cur.fetchall() or []) if r.get('y')]
            cur.execute(
                "SELECT DISTINCT YEAR(recorded_at) AS y FROM tb_health_data WHERE LOWER(mem_fname) IN (LOWER(%s), LOWER(%s)) AND recorded_at IS NOT NULL ORDER BY y DESC",
                (target_user, target_mem.get('mem_fname') or target_user)
            )
            for r in (cur.fetchall() or []):
                if r.get('y'):
                    year_list.append(int(r['y']))
            if cur_year not in year_list:
                year_list.insert(0, cur_year)
            if selected_year not in year_list:
                year_list.append(selected_year)
            year_list = sorted(set(year_list), reverse=True)

            # Settings (operation days)
            cur.execute("SELECT set_dayoperation FROM tb_setting LIMIT 1")
            s_row = cur.fetchone() or {}
            operation_days = int(s_row.get('set_dayoperation') or 350)

            # Approved workouts for selected year
            cur.execute("""
                SELECT w.*,
                       (SELECT COUNT(*) FROM tb_workout_cheers c WHERE c.workout_id = w.id) AS cheer_count,
                       (SELECT COUNT(*) FROM tb_workout_cheers c WHERE c.workout_id = w.id AND LOWER(c.sender_user) = LOWER(%s)) AS is_cheered
                FROM tb_workout_inputdata w
                WHERE LOWER(w.mem_user) = LOWER(%s) AND w.wo_checking = 1 AND YEAR(w.wo_date) = %s
                ORDER BY w.wo_date DESC, w.id DESC
            """, (viewer, target_user, selected_year))
            workouts = cur.fetchall() or []

            total_days = len({str(w['wo_date'])[:10] for w in workouts if w.get('wo_date')})
            total_mins = round(sum(float(w.get('wo_time') or 0) for w in workouts), 1)
            total_hours = round(total_mins / 60.0, 1)
            total_distance = round(sum(float(w.get('wo_distance') or 0) for w in workouts), 1)
            avg_mins = round(total_mins / len(workouts), 1) if workouts else 0
            total_cheers_received = sum(int(w.get('cheer_count') or 0) for w in workouts)
            goal_pct = min(round((total_days / operation_days) * 100, 1), 100.0) if operation_days > 0 else 0

            # Heatmap + Monthly + Day-of-Week Analytics
            heatmap_data = {}
            monthly_days = [0] * 12
            monthly_mins = [0.0] * 12
            monthly_dist = [0.0] * 12
            dow_counts = [0] * 7  # 0=Mon .. 6=Sun

            date_strs = []
            for w in workouts:
                d_val = w.get('wo_date')
                if not d_val:
                    continue
                d_str = d_val.strftime('%Y-%m-%d') if hasattr(d_val, 'strftime') else str(d_val)[:10]
                date_strs.append(d_str)
                mins_v = float(w.get('wo_time') or 0)
                dist_v = float(w.get('wo_distance') or 0)

                prev = heatmap_data.get(d_str, {'mins': 0.0, 'dist': 0.0, 'count': 0})
                prev['mins'] = round(prev['mins'] + mins_v, 1)
                prev['dist'] = round(prev['dist'] + dist_v, 2)
                prev['count'] += 1
                heatmap_data[d_str] = prev

                try:
                    dt_obj = datetime.strptime(d_str, '%Y-%m-%d').date()
                    m_idx = dt_obj.month - 1
                    monthly_days[m_idx] += 1
                    monthly_mins[m_idx] = round(monthly_mins[m_idx] + mins_v, 1)
                    monthly_dist[m_idx] = round(monthly_dist[m_idx] + dist_v, 1)
                    dow_counts[dt_obj.weekday()] += 1
                except ValueError:
                    pass

            freeze_info = get_streak_freeze_status(cur, target_user)
            cur_streak, best_streak = _compute_streaks(date_strs + freeze_info['all_dates'])

            badges = compute_member_badges(cur, target_user, {
                'best_streak': best_streak,
                'total_days': total_days,
                'total_distance': total_distance,
                'total_hours': total_hours,
            })

            # Profile Likes & Wall Comments
            like_count, my_reaction, top_reactions = _build_profile_like_summary(cur, target_user, viewer)
            cur.execute("""
                SELECT c.id, c.sender_user, c.comment_text, c.created_at,
                       COALESCE(NULLIF(CONCAT(m.mem_fname, ' ', COALESCE(m.mem_lname, '')), ' '), c.sender_user) AS display_name,
                       m.mem_fname, m.mem_pic
                FROM tb_profile_comments c
                LEFT JOIN tb_member m ON LOWER(c.sender_user) = LOWER(m.mem_user)
                WHERE LOWER(c.profile_user) = LOWER(%s)
                ORDER BY c.created_at DESC, c.id DESC
            """, (target_user,))
            wall_comments = cur.fetchall() or []
            for cm in wall_comments:
                cm['display_name'] = (cm.get('display_name') or cm.get('sender_user') or '').strip()
                cm['initials'] = (cm.get('mem_fname') or cm.get('sender_user') or 'U')[:1].upper()
                dt = cm.get('created_at')
                cm['time_label'] = dt.strftime('%d/%m/%Y %H:%M') if hasattr(dt, 'strftime') else str(dt or '')
                cm['can_delete'] = (
                    (cm.get('sender_user') or '').lower() == viewer.lower()
                    or is_owner
                    or session.get('class') == 'admin'
                )

            cur.execute("SELECT * FROM tb_master_company")
            company_list = cur.fetchall() or []

            # Recent workouts for feed
            recent_workouts = workouts[:12]

            analytics = {
                'total_days': total_days,
                'operation_days': operation_days,
                'goal_pct': goal_pct,
                'total_mins': int(round(total_mins)),
                'total_hours': total_hours,
                'total_distance': total_distance,
                'avg_mins': avg_mins,
                'cur_streak': cur_streak,
                'best_streak': best_streak,
                'total_cheers': total_cheers_received,
                'heatmap_data': heatmap_data,
                'monthly_days': monthly_days,
                'monthly_mins': monthly_mins,
                'monthly_dist': monthly_dist,
                'dow_counts': dow_counts,
            }

            # Profile customization meta (bio, fav_sport, cover_theme)
            cur.execute(
                "SELECT bio, fav_sport, cover_theme FROM tb_profile_meta WHERE LOWER(mem_user) = LOWER(%s) LIMIT 1",
                (target_user,)
            )
            meta_row = cur.fetchone() or {}
            cover_theme = (meta_row.get('cover_theme') or 'ocean').strip()
            if cover_theme not in ('ocean', 'sunset', 'emerald', 'midnight', 'crimson'):
                cover_theme = 'ocean'
            fav_raw = (meta_row.get('fav_sport') or '').strip()
            profile_meta = {
                'bio': (meta_row.get('bio') or '').strip(),
                'fav_sport': fav_raw,
                'fav_tags': [t.strip() for t in fav_raw.split(',') if t.strip()][:6],
                'cover_theme': cover_theme,
            }

            # Personal Records (PRs) & Team Rank for selected_year
            thai_months = ['ม.ค.', 'ก.พ.', 'มี.ค.', 'เม.ย.', 'พ.ค.', 'มิ.ย.', 'ก.ค.', 'ส.ค.', 'ก.ย.', 'ต.ค.', 'พ.ย.', 'ธ.ค.']
            longest_time = 0.0
            longest_time_date = '-'
            farthest_dist = 0.0
            farthest_dist_date = '-'
            for d_str, info in heatmap_data.items():
                if info['mins'] > longest_time:
                    longest_time = info['mins']
                    longest_time_date = d_str
                if info['dist'] > farthest_dist:
                    farthest_dist = info['dist']
                    farthest_dist_date = d_str

            best_m_idx = max(range(12), key=lambda i: (monthly_days[i], monthly_mins[i])) if any(monthly_days) else None
            best_month_name = thai_months[best_m_idx] if best_m_idx is not None else '-'
            best_month_days = monthly_days[best_m_idx] if best_m_idx is not None else 0
            best_month_mins = int(round(monthly_mins[best_m_idx])) if best_m_idx is not None else 0

            cur.execute("""
                SELECT LOWER(mem_user) AS u, COUNT(DISTINCT DATE(wo_date)) AS d_cnt, COALESCE(SUM(wo_time), 0) AS t_sum
                FROM tb_workout_inputdata
                WHERE wo_checking = 1 AND YEAR(wo_date) = %s
                GROUP BY LOWER(mem_user)
                ORDER BY d_cnt DESC, t_sum DESC
            """, (selected_year,))
            rank_rows = cur.fetchall() or []
            team_total = len(rank_rows)
            team_rank = None
            for idx_r, rr in enumerate(rank_rows, start=1):
                if rr.get('u') == target_user.lower():
                    team_rank = idx_r
                    break

            personal_records = {
                'longest_time': int(round(longest_time)),
                'longest_time_date': longest_time_date,
                'farthest_dist': round(farthest_dist, 2),
                'farthest_dist_date': farthest_dist_date,
                'best_month_name': best_month_name,
                'best_month_days': best_month_days,
                'best_month_mins': best_month_mins,
                'est_calories': int(round(total_mins * 7)),
                'team_rank': team_rank,
                'team_total': team_total,
            }

            # Health Snapshot (private: owner or admin only)
            latest_health = None
            health_goal = None
            if is_owner or session.get('class') == 'admin':
                cur.execute("""
                    SELECT weight, body_fat, muscle_mass, bp_sys, bp_dia, bmr, recorded_at
                    FROM tb_health_data
                    WHERE LOWER(mem_fname) IN (LOWER(%s), LOWER(%s)) AND health_status != 3
                    ORDER BY recorded_at DESC, id DESC LIMIT 1
                """, (target_user, target_mem.get('mem_fname') or target_user))
                latest_health = cur.fetchone()
                cur.execute(
                    "SELECT target_weight, target_body_fat, target_weekly_mins FROM tb_health_goals WHERE LOWER(mem_user) = LOWER(%s) LIMIT 1",
                    (target_user,)
                )
                health_goal = cur.fetchone()

            share_info = {'is_enabled': False, 'share_token': '', 'share_url': '', 'show_workouts': True, 'show_badges': True}
            if is_owner:
                cur.execute(
                    "SELECT share_token, is_enabled, show_workouts, show_badges FROM tb_profile_share WHERE LOWER(mem_user) = LOWER(%s) LIMIT 1",
                    (target_user,)
                )
                s_cfg = cur.fetchone()
                if s_cfg and s_cfg.get('share_token'):
                    tok = s_cfg['share_token']
                    share_info = {
                        'is_enabled': bool(s_cfg.get('is_enabled')),
                        'share_token': tok,
                        'share_url': url_for('profile_edit.public_profile_view', share_token=tok, _external=True),
                        'show_workouts': bool(s_cfg.get('show_workouts', 1)),
                        'show_badges': bool(s_cfg.get('show_badges', 1)),
                    }

            transformation_showcase = {'enabled': False}
            try:
                from app.routes.face_studio import get_profile_transformation_showcase
                transformation_showcase = get_profile_transformation_showcase(con, target_user)
            except Exception as _ts_err:
                print(f"Profile transformation_showcase error: {_ts_err}")

        return render_template(
            'profile_edit.html',
            headername=f"{target_mem.get('mem_fname') or target_user} Profile",
            datas_mem=[target_mem],
            member=target_mem,
            is_owner=is_owner,
            viewer_pic=viewer_pic,
            company_list=company_list,
            selected_year=selected_year,
            year_list=year_list,
            analytics=analytics,
            recent_workouts=recent_workouts,
            like_count=like_count,
            my_reaction=my_reaction,
            top_reactions=top_reactions,
            wall_comments=wall_comments,
            badges=badges,
            freeze_info=freeze_info,
            share_info=share_info,
            profile_meta=profile_meta,
            personal_records=personal_records,
            latest_health=latest_health,
            health_goal=health_goal,
            transformation_showcase=transformation_showcase,
        )
    except Exception as e:
        print(f"Error in Profile_editview: {str(e)}")
        flash("เกิดข้อผิดพลาดในการโหลดข้อมูล")
        return redirect(url_for('dashboard.Dashboarddata'))
    finally:
        if con:
            close_db_connection(con)


@profile_edit.route("/profile/meta_update", methods=["POST"])
def update_profile_meta():
    if 'username' not in session:
        return jsonify({'status': 'error', 'message': 'Unauthorized'}), 401

    username = session['username']
    payload = request.get_json(silent=True) or {}
    con = None
    try:
        con = get_db_connection()
        if not con:
            return jsonify({'status': 'error', 'message': 'DB error'}), 500
        ensure_profile_social_tables(con)

        with con.cursor() as cur:
            cur.execute("SELECT bio, fav_sport, cover_theme FROM tb_profile_meta WHERE LOWER(mem_user) = LOWER(%s) LIMIT 1", (username,))
            existing = cur.fetchone() or {}

            bio = (payload['bio'].strip()[:240]) if 'bio' in payload and isinstance(payload['bio'], str) else (existing.get('bio') or '')
            fav_sport = (payload['fav_sport'].strip()[:160]) if 'fav_sport' in payload and isinstance(payload['fav_sport'], str) else (existing.get('fav_sport') or '')
            cover_theme = (payload.get('cover_theme') or existing.get('cover_theme') or 'ocean').strip().lower()
            if cover_theme not in ('ocean', 'sunset', 'emerald', 'midnight', 'crimson'):
                cover_theme = 'ocean'

            cur.execute("""
                INSERT INTO tb_profile_meta (mem_user, bio, fav_sport, cover_theme)
                VALUES (%s, %s, %s, %s)
                ON DUPLICATE KEY UPDATE bio = VALUES(bio), fav_sport = VALUES(fav_sport), cover_theme = VALUES(cover_theme)
            """, (username, bio, fav_sport, cover_theme))
            con.commit()

        return jsonify({
            'status': 'success',
            'bio': bio,
            'fav_sport': fav_sport,
            'fav_tags': [t.strip() for t in fav_sport.split(',') if t.strip()][:6],
            'cover_theme': cover_theme,
        })
    except Exception as e:
        print(f"Error in update_profile_meta: {e}")
        return jsonify({'status': 'error', 'message': 'ไม่สามารถบันทึกข้อมูลได้'}), 500
    finally:
        if con:
            close_db_connection(con)


@profile_edit.route("/profile/like/<target_user>", methods=["POST"])
def toggle_profile_like(target_user):
    if 'username' not in session:
        return jsonify({'status': 'error', 'message': 'Unauthorized'}), 401

    data = request.get_json(silent=True) or {}
    req_reaction = (data.get('reaction_type') or '').strip().lower()
    explicit_set = req_reaction in PROFILE_REACTIONS
    sender = session['username']

    con = None
    try:
        con = get_db_connection()
        if not con:
            return jsonify({'status': 'error', 'message': 'DB error'}), 500
        ensure_profile_social_tables(con)
        ensure_engagement_tables(con)

        with con.cursor() as cur:
            cur.execute(
                "SELECT id, reaction_type FROM tb_profile_likes WHERE LOWER(profile_user) = LOWER(%s) AND LOWER(sender_user) = LOWER(%s) LIMIT 1",
                (target_user, sender)
            )
            existing = cur.fetchone()
            if existing:
                if explicit_set and existing.get('reaction_type') != req_reaction:
                    cur.execute("UPDATE tb_profile_likes SET reaction_type = %s WHERE id = %s", (req_reaction, existing['id']))
                else:
                    cur.execute("DELETE FROM tb_profile_likes WHERE id = %s", (existing['id'],))
            else:
                rtype = req_reaction if explicit_set else 'like'
                cur.execute(
                    "INSERT INTO tb_profile_likes (profile_user, sender_user, reaction_type) VALUES (%s, %s, %s)",
                    (target_user, sender, rtype)
                )
            con.commit()

            total, my_reaction, top_reactions = _build_profile_like_summary(cur, target_user, sender)
        if my_reaction:
            actor_name = session.get('fname') or sender
            create_notification(
                con, target_user, sender, 'profile_like',
                f"{actor_name} ส่งความรู้สึกให้โปรไฟล์ของคุณ",
                "", f"/profile/{target_user}"
            )

        return jsonify({
            'status': 'success',
            'liked': bool(my_reaction),
            'my_reaction': my_reaction,
            'top_reactions': top_reactions,
            'like_count': total
        })
    except Exception as e:
        print(f"Error toggling profile like: {e}")
        return jsonify({'status': 'error', 'message': 'ไม่สามารถบันทึกความรู้สึกได้'}), 500
    finally:
        if con:
            close_db_connection(con)


@profile_edit.route("/profile/comment/<target_user>", methods=["POST"])
def add_profile_comment(target_user):
    if 'username' not in session:
        return jsonify({'status': 'error', 'message': 'Unauthorized'}), 401

    data = request.get_json(silent=True) or {}
    text = (data.get('comment_text') or request.form.get('comment_text') or '').strip()
    if not text:
        return jsonify({'status': 'error', 'message': 'กรุณาพิมพ์ข้อความ'}), 400
    text = text[:1000]
    sender = session['username']

    con = None
    try:
        con = get_db_connection()
        if not con:
            return jsonify({'status': 'error', 'message': 'DB error'}), 500
        ensure_profile_social_tables(con)
        ensure_engagement_tables(con)

        with con.cursor() as cur:
            cur.execute(
                "INSERT INTO tb_profile_comments (profile_user, sender_user, comment_text) VALUES (%s, %s, %s)",
                (target_user, sender, text)
            )
            new_id = cur.lastrowid
            con.commit()

            cur.execute("""
                SELECT c.id, c.sender_user, c.comment_text, c.created_at,
                       COALESCE(NULLIF(CONCAT(m.mem_fname, ' ', COALESCE(m.mem_lname, '')), ' '), c.sender_user) AS display_name,
                       m.mem_fname, m.mem_pic
                FROM tb_profile_comments c
                LEFT JOIN tb_member m ON LOWER(c.sender_user) = LOWER(m.mem_user)
                WHERE c.id = %s LIMIT 1
            """, (new_id,))
            cm = cur.fetchone() or {}
            cur.execute("SELECT COUNT(*) AS cnt FROM tb_profile_comments WHERE LOWER(profile_user) = LOWER(%s)", (target_user,))
            comment_count = (cur.fetchone() or {}).get('cnt', 0)

        actor_name = session.get('fname') or sender
        create_notification(
            con, target_user, sender, 'profile_comment',
            f"{actor_name} คอมเมนต์บนโปรไฟล์ของคุณ",
            text[:120], f"/profile/{target_user}"
        )

        dt = cm.get('created_at')
        return jsonify({
            'status': 'success',
            'comment_count': comment_count,
            'comment': {
                'id': cm.get('id', new_id),
                'display_name': (cm.get('display_name') or sender).strip(),
                'initials': (cm.get('mem_fname') or sender or 'U')[:1].upper(),
                'mem_pic': cm.get('mem_pic') or '',
                'comment_text': cm.get('comment_text', text),
                'time_label': dt.strftime('%d/%m/%Y %H:%M') if hasattr(dt, 'strftime') else 'เมื่อสักครู่',
                'can_delete': True
            }
        })
    except Exception as e:
        print(f"Error adding profile comment: {e}")
        return jsonify({'status': 'error', 'message': 'ไม่สามารถส่งความคิดเห็นได้'}), 500
    finally:
        if con:
            close_db_connection(con)


@profile_edit.route("/profile/comment/delete/<int:comment_id>", methods=["POST"])
def delete_profile_comment(comment_id):
    if 'username' not in session:
        return jsonify({'status': 'error', 'message': 'Unauthorized'}), 401

    viewer = session['username']
    is_admin = session.get('class') == 'admin'
    con = None
    try:
        con = get_db_connection()
        if not con:
            return jsonify({'status': 'error', 'message': 'DB error'}), 500
        ensure_profile_social_tables(con)
        ensure_engagement_tables(con)

        with con.cursor() as cur:
            cur.execute("SELECT id, profile_user, sender_user FROM tb_profile_comments WHERE id = %s LIMIT 1", (comment_id,))
            row = cur.fetchone()
            if not row:
                return jsonify({'status': 'error', 'message': 'ไม่พบข้อความ'}), 404
            allowed = (
                is_admin
                or (row.get('sender_user') or '').lower() == viewer.lower()
                or (row.get('profile_user') or '').lower() == viewer.lower()
            )
            if not allowed:
                return jsonify({'status': 'error', 'message': 'ไม่มีสิทธิ์ลบ'}), 403

            p_user = row['profile_user']
            cur.execute("DELETE FROM tb_profile_comments WHERE id = %s", (comment_id,))
            con.commit()
            cur.execute("SELECT COUNT(*) AS cnt FROM tb_profile_comments WHERE LOWER(profile_user) = LOWER(%s)", (p_user,))
            cnt = (cur.fetchone() or {}).get('cnt', 0)

        return jsonify({'status': 'success', 'comment_count': cnt})
    except Exception as e:
        print(f"Error deleting profile comment: {e}")
        return jsonify({'status': 'error', 'message': 'ไม่สามารถลบได้'}), 500
    finally:
        if con:
            close_db_connection(con)


def _save_profile_pic_file(file, username):
    """Validate and save an uploaded profile image; returns (relative_path, error_msg)."""
    allowed_exts = {'.png', '.jpg', '.jpeg', '.gif', '.webp'}
    filename = secure_filename(file.filename or '')
    file_ext = os.path.splitext(filename)[1].lower()
    if file_ext not in allowed_exts:
        return None, "อนุญาตเฉพาะไฟล์รูปภาพ (.png, .jpg, .jpeg, .gif, .webp) เท่านั้น"

    file.seek(0, os.SEEK_END)
    if file.tell() > 5 * 1024 * 1024:
        return None, "ขนาดไฟล์รูปภาพต้องไม่เกิน 5MB"
    file.seek(0)

    safe_user = secure_filename(str(username)) or 'user'
    new_filename = f"profile_{safe_user}_{int(time.time())}{file_ext}"
    upload_folder = "static/images/profile"
    os.makedirs(upload_folder, exist_ok=True)
    file.save(os.path.join(upload_folder, new_filename))
    return f"static/images/profile/{new_filename}", None


@profile_edit.route("/profile/avatar", methods=["POST"])
def Profile_avatar_update():
    if 'username' not in session:
        return jsonify({'status': 'error', 'message': 'Unauthorized'}), 401
    username = session['username']
    file = request.files.get('profile_pic')
    if not file or not file.filename:
        return jsonify({'status': 'error', 'message': 'กรุณาเลือกไฟล์รูปภาพ'}), 400

    profile_pic_path, err_msg = _save_profile_pic_file(file, username)
    if err_msg:
        return jsonify({'status': 'error', 'message': err_msg}), 400

    con = None
    try:
        con = get_db_connection()
        if not con:
            raise Exception("Cannot connect to database")
        with con.cursor() as cur:
            cur.execute("UPDATE tb_member SET mem_pic = %s WHERE mem_user = %s", (profile_pic_path, username))
        con.commit()
        try:
            import sys
            for _mname in ('view', '__main__'):
                _v = sys.modules.get(_mname)
                if _v and hasattr(_v, '_USER_PIC_CACHE'):
                    _v._USER_PIC_CACHE.pop(username.strip().lower(), None)
        except Exception:
            pass
        return jsonify({'status': 'success', 'mem_pic': f"/{profile_pic_path}"})
    except Exception as e:
        print(f"Error in Profile_avatar_update: {str(e)}")
        return jsonify({'status': 'error', 'message': 'เกิดข้อผิดพลาดในการบันทึกรูปภาพ'}), 500
    finally:
        if con:
            close_db_connection(con)


@profile_edit.route("/profile_edited", methods=["POST"])
def Profile_edited():
    if 'username' not in session:
        return redirect(url_for('user.Login'))
    if request.method == "POST":
        username = session['username']
        fname = request.form["fname"]
        lname = request.form["lname"]
        sex = request.form["sex"]
        age = request.form["age"]
        company = request.form["company"]
        bdate = request.form["bdate"]
        email = request.form["email"]

        computed_age = calculate_age_from_birthdate(bdate)
        if computed_age is not None:
            age = computed_age

        profile_pic_path = None
        if 'profile_pic' in request.files:
            file = request.files['profile_pic']
            if file and file.filename != '':
                try:
                    profile_pic_path, err_msg = _save_profile_pic_file(file, username)
                    if err_msg:
                        flash(err_msg)
                        return redirect(url_for('profile_edit.Profile_editview'))
                except Exception as e:
                    print(f"Error saving file: {e}")
                    flash("เกิดข้อผิดพลาดในการอัพโหลดรูปภาพ")

        con = None
        try:
            con = get_db_connection()
            if not con:
                raise Exception("Cannot connect to database")

            cur = con.cursor()
            sql_params = [fname, lname, sex, age, company, bdate, email]
            sql_set_pic = ""

            if profile_pic_path:
                sql_set_pic = ", mem_pic = %s"
                sql_params.append(profile_pic_path)

            # Enforce ownership via session username (prevents IDOR)
            sql_params.append(username)
            sql = f"UPDATE tb_member set mem_fname = %s, mem_lname = %s, mem_sex = %s, mem_age = %s, mem_company = %s, mem_birdthdate = %s, mem_email = %s{sql_set_pic} WHERE mem_user = %s"
            cur.execute(sql, tuple(sql_params))

            sql_wo = "UPDATE tb_workout_inputdata set wo_fname = %s WHERE mem_user = %s"
            cur.execute(sql_wo, (fname, username))
            con.commit()

            session['fname'] = fname
            session['lname'] = lname

            flash("บันทึกข้อมูล สำเร็จ")
            return redirect(url_for('profile_edit.Profile_editview'))
        except Exception as e:
            print(f"Error in Profile_edited: {str(e)}")
            flash("เกิดข้อผิดพลาดในการบันทึกข้อมูล")
            return redirect(url_for('profile_edit.Profile_editview'))
        finally:
            if con:
                close_db_connection(con)

    return redirect(url_for('profile_edit.Profile_editview'))


def _auto_fit_columns(ws, min_width=10, max_width=42):
    """Auto-fit worksheet column widths based on cell content length."""
    from openpyxl.utils import get_column_letter
    for col_idx, col_cells in enumerate(ws.columns, start=1):
        max_len = 0
        for cell in col_cells:
            val = "" if cell.value is None else str(cell.value)
            if len(val) > max_len:
                max_len = len(val)
        ws.column_dimensions[get_column_letter(col_idx)].width = max(min_width, min(max_len + 4, max_width))


def _format_wo_status(val):
    if val == 1:
        return "อนุมัติแล้ว"
    if val == 2:
        return "ไม่อนุมัติ"
    return "รอตรวจสอบ"


def _build_profile_export_workbook(
    target_mem, workouts, health_rows, health_goal,
    period_label, include_summary=True, include_workout=True, include_health=True
):
    """Build a styled multi-sheet Excel workbook for a member's workout and health data."""
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment, Border, Side

    wb = Workbook()
    # Remove default sheet after creating at least one selected sheet
    default_ws = wb.active

    thin_side = Side(style='thin', color='CBD5E1')
    cell_border = Border(left=thin_side, right=thin_side, top=thin_side, bottom=thin_side)
    zebra_fill = PatternFill(start_color='F8FAFC', end_color='F8FAFC', fill_type='solid')
    total_fill = PatternFill(start_color='EFF6FF', end_color='EFF6FF', fill_type='solid')
    total_font = Font(name='Tahoma', size=10, bold=True, color='1E3A8A')
    body_font = Font(name='Tahoma', size=10, color='0F172A')

    def style_header_row(ws, row_idx, bg_hex):
        fill = PatternFill(start_color=bg_hex, end_color=bg_hex, fill_type='solid')
        font = Font(name='Tahoma', size=10, bold=True, color='FFFFFF')
        for cell in ws[row_idx]:
            cell.fill = fill
            cell.font = font
            cell.alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)
            cell.border = cell_border
        ws.row_dimensions[row_idx].height = 24

    # 1. Summary Sheet
    if include_summary:
        ws = wb.create_sheet(title="Summary")
        ws.views.sheetView[0].showGridLines = True
        title_font = Font(name='Tahoma', size=14, bold=True, color='1E3A8A')
        sec_font = Font(name='Tahoma', size=11, bold=True, color='1E293B')
        lbl_font = Font(name='Tahoma', size=10, bold=True, color='475569')

        full_name = f"{target_mem.get('mem_fname') or ''} {target_mem.get('mem_lname') or ''}".strip() or target_mem.get('mem_user')
        ws['A1'] = f"รายงานสรุปข้อมูลการออกกำลังกายและสุขภาพ — {full_name}"
        ws['A1'].font = title_font
        ws.merge_cells('A1:E1')

        meta_rows = [
            ("Username", f"@{target_mem.get('mem_user') or ''}", "ช่วงข้อมูลที่เลือก", period_label),
            ("บริษัท/สังกัด", target_mem.get('mem_company') or '-', "วันที่ส่งออก", datetime.now().strftime('%Y-%m-%d %H:%M')),
        ]
        for r_idx, (k1, v1, k2, v2) in enumerate(meta_rows, start=3):
            ws.cell(r_idx, 1, k1).font = lbl_font
            ws.cell(r_idx, 2, v1).font = body_font
            ws.cell(r_idx, 4, k2).font = lbl_font
            ws.cell(r_idx, 5, v2).font = body_font

        approved_wo = [w for w in workouts if w.get('wo_checking') == 1]
        active_days = len({str(w['wo_date'])[:10] for w in approved_wo if w.get('wo_date')})
        total_mins = round(sum(float(w.get('wo_time') or 0) for w in approved_wo), 1)
        total_hours = round(total_mins / 60.0, 2)
        total_dist = round(sum(float(w.get('wo_distance') or 0) for w in approved_wo), 2)
        avg_mins = round(total_mins / len(approved_wo), 1) if approved_wo else 0.0

        ws['A6'] = "สรุปสถิติการออกกำลังกาย (เฉพาะรายการที่อนุมัติแล้ว)"
        ws['A6'].font = sec_font
        ws.append([])  # row 7 spacer
        ws.cell(7, 1, "ตัวชี้วัด")
        ws.cell(7, 2, "ค่าที่ได้")
        ws.cell(7, 3, "หน่วย")
        style_header_row(ws, 7, '1E3A8A')

        kpi_rows = [
            ("จำนวนครั้งทั้งหมด (รวมทุกสถานะ)", len(workouts), "ครั้ง"),
            ("จำนวนครั้งที่อนุมัติแล้ว", len(approved_wo), "ครั้ง"),
            ("จำนวนวันออกกำลังกาย (Active Days)", active_days, "วัน"),
            ("เวลารวมทั้งหมด", total_mins, "นาที"),
            ("เวลารวมทั้งหมด (ชั่วโมง)", total_hours, "ชั่วโมง"),
            ("ระยะทางรวมทั้งหมด", total_dist, "กม."),
            ("เวลาเฉลี่ยต่อครั้ง", avg_mins, "นาที/ครั้ง"),
        ]
        for idx_k, (label, val, unit) in enumerate(kpi_rows, start=8):
            c1 = ws.cell(idx_k, 1, label)
            c2 = ws.cell(idx_k, 2, val)
            c3 = ws.cell(idx_k, 3, unit)
            for c in (c1, c2, c3):
                c.font = body_font
                c.border = cell_border
                if idx_k % 2 == 1:
                    c.fill = zebra_fill
            c2.alignment = Alignment(horizontal='right')

        # Monthly breakdown
        start_m_row = 16
        ws.cell(start_m_row, 1, "สรุปรายเดือน (ปี/เดือน)").font = sec_font
        m_hdr_row = start_m_row + 1
        for col_i, h_text in enumerate(["เดือน (YYYY-MM)", "จำนวนวัน (Active Days)", "จำนวนครั้ง", "เวลารวม (นาที)", "ระยะทางรวม (กม.)"], start=1):
            ws.cell(m_hdr_row, col_i, h_text)
        style_header_row(ws, m_hdr_row, '2563EB')

        monthly_agg = {}
        for w in approved_wo:
            d_val = w.get('wo_date')
            if not d_val:
                continue
            d_str = d_val.strftime('%Y-%m-%d') if hasattr(d_val, 'strftime') else str(d_val)[:10]
            ym = d_str[:7]
            bucket = monthly_agg.setdefault(ym, {'days': set(), 'count': 0, 'mins': 0.0, 'dist': 0.0})
            bucket['days'].add(d_str)
            bucket['count'] += 1
            bucket['mins'] += float(w.get('wo_time') or 0)
            bucket['dist'] += float(w.get('wo_distance') or 0)

        cur_r = m_hdr_row + 1
        for ym in sorted(monthly_agg.keys(), reverse=True):
            b = monthly_agg[ym]
            vals = [ym, len(b['days']), b['count'], round(b['mins'], 1), round(b['dist'], 2)]
            for col_i, v in enumerate(vals, start=1):
                c = ws.cell(cur_r, col_i, v)
                c.font = body_font
                c.border = cell_border
                if cur_r % 2 == 0:
                    c.fill = zebra_fill
                if col_i >= 2:
                    c.alignment = Alignment(horizontal='right')
            cur_r += 1

        # Latest Health snapshot
        cur_r += 1
        ws.cell(cur_r, 1, "สรุปข้อมูลสุขภาพล่าสุด").font = sec_font
        cur_r += 1
        for col_i, h_text in enumerate(["หัวข้อสุขภาพ", "ค่าล่าสุด", "เป้าหมาย"], start=1):
            ws.cell(cur_r, col_i, h_text)
        style_header_row(ws, cur_r, '065F46')
        cur_r += 1

        latest_h = health_rows[0] if health_rows else {}
        goal_w = health_goal.get('target_weight') if health_goal else None
        goal_bf = health_goal.get('target_body_fat') if health_goal else None
        goal_wm = health_goal.get('target_weekly_mins') if health_goal else None
        bp_str = f"{latest_h.get('bp_sys')}/{latest_h.get('bp_dia')} mmHg" if latest_h.get('bp_sys') and latest_h.get('bp_dia') else "-"
        h_summary_rows = [
            ("จำนวนบันทึกสุขภาพในช่วงที่เลือก", f"{len(health_rows)} ครั้ง", "-"),
            ("น้ำหนักล่าสุด (กก.)", latest_h.get('weight') if latest_h.get('weight') is not None else "-", goal_w if goal_w is not None else "-"),
            ("ไขมันในร่างกาย (%)", latest_h.get('body_fat') if latest_h.get('body_fat') is not None else "-", goal_bf if goal_bf is not None else "-"),
            ("ความดันโลหิตล่าสุด", bp_str, "-"),
            ("มวลกล้ามเนื้อ (กก.)", latest_h.get('muscle_mass') if latest_h.get('muscle_mass') is not None else "-", "-"),
            ("BMR (kcal)", latest_h.get('bmr') if latest_h.get('bmr') is not None else "-", f"เป้าเวลาออกกำลังกาย {goal_wm} นาที/สัปดาห์" if goal_wm else "-"),
        ]
        for label, val, gval in h_summary_rows:
            for col_i, v in enumerate((label, val, gval), start=1):
                c = ws.cell(cur_r, col_i, v)
                c.font = body_font
                c.border = cell_border
                if col_i == 2:
                    c.alignment = Alignment(horizontal='right')
            cur_r += 1

        _auto_fit_columns(ws)

    def _safe_excel_val(val):
        if isinstance(val, str) and val and val != '-' and val[0] in ('=', '+', '-', '@', '\t', '\r'):
            return "'" + val
        return val

    # 2. Workout History Sheet
    if include_workout:
        ws_w = wb.create_sheet(title="Workout_History")
        ws_w.freeze_panes = 'A2'
        headers_w = [
            "ลำดับ", "วันที่ออกกำลังกาย", "เวลา (นาที)", "ระยะทาง (กม.)",
            "สถานะการตรวจสอบ", "ผู้ตรวจสอบ", "หมายเหตุ", "วันที่บันทึกข้อมูล"
        ]
        ws_w.append(headers_w)
        style_header_row(ws_w, 1, '1E3A8A')
        ws_w.auto_filter.ref = f"A1:H{max(len(workouts) + 1, 1)}"

        for idx, w in enumerate(workouts, start=1):
            d_val = w.get('wo_date')
            d_str = d_val.strftime('%Y-%m-%d') if hasattr(d_val, 'strftime') else (str(d_val)[:10] if d_val else '')
            ts_val = w.get('wo_datetimestamp')
            ts_str = ts_val.strftime('%Y-%m-%d %H:%M') if hasattr(ts_val, 'strftime') else str(ts_val or '')
            row_vals = [
                idx,
                d_str,
                float(w.get('wo_time') or 0),
                float(w.get('wo_distance') or 0),
                _format_wo_status(w.get('wo_checking')),
                _safe_excel_val(w.get('wo_approvedby') or '-'),
                _safe_excel_val(w.get('wo_comment') or ''),
                ts_str,
            ]
            ws_w.append(row_vals)
            r_num = idx + 1
            for col_i in range(1, 9):
                cell = ws_w.cell(r_num, col_i)
                cell.font = body_font
                cell.border = cell_border
                if idx % 2 == 0:
                    cell.fill = zebra_fill
            ws_w.cell(r_num, 1).alignment = Alignment(horizontal='center')
            ws_w.cell(r_num, 2).alignment = Alignment(horizontal='center')
            ws_w.cell(r_num, 3).number_format = '#,##0.0'
            ws_w.cell(r_num, 4).number_format = '#,##0.00'
            ws_w.cell(r_num, 5).alignment = Alignment(horizontal='center')

        if workouts:
            tot_r = len(workouts) + 2
            ws_w.cell(tot_r, 1, "รวมทั้งหมด").font = total_font
            ws_w.cell(tot_r, 2, f"{len(workouts)} รายการ").font = total_font
            ws_w.cell(tot_r, 3, f"=SUM(C2:C{tot_r - 1})").number_format = '#,##0.0'
            ws_w.cell(tot_r, 4, f"=SUM(D2:D{tot_r - 1})").number_format = '#,##0.00'
            for col_i in range(1, 9):
                c = ws_w.cell(tot_r, col_i)
                c.fill = total_fill
                c.font = total_font
                c.border = cell_border

        _auto_fit_columns(ws_w)

    # 3. Health History Sheet
    if include_health:
        ws_h = wb.create_sheet(title="Health_History")
        ws_h.freeze_panes = 'A2'
        headers_h = [
            "ลำดับ", "วันที่บันทึก", "น้ำหนัก (กก.)", "ความดันตัวบน (SYS)",
            "ความดันตัวล่าง (DIA)", "ไขมันในร่างกาย (%)", "มวลกล้ามเนื้อ (กก.)",
            "ไขมันในช่องท้อง", "BMR (kcal)", "อายุร่างกาย (ปี)",
            "สถานะ", "ผู้อนุมัติ", "หมายเหตุ"
        ]
        ws_h.append(headers_h)
        style_header_row(ws_h, 1, '065F46')
        ws_h.auto_filter.ref = f"A1:M{max(len(health_rows) + 1, 1)}"

        for idx, h in enumerate(health_rows, start=1):
            r_val = h.get('recorded_at')
            r_str = r_val.strftime('%Y-%m-%d %H:%M') if hasattr(r_val, 'strftime') else str(r_val or '')
            row_vals = [
                idx,
                r_str,
                float(h['weight']) if h.get('weight') is not None else None,
                int(h['bp_sys']) if h.get('bp_sys') is not None else None,
                int(h['bp_dia']) if h.get('bp_dia') is not None else None,
                float(h['body_fat']) if h.get('body_fat') is not None else None,
                float(h['muscle_mass']) if h.get('muscle_mass') is not None else None,
                float(h['visceral_fat']) if h.get('visceral_fat') is not None else None,
                int(h['bmr']) if h.get('bmr') is not None else None,
                int(h['metabolic_age']) if h.get('metabolic_age') is not None else None,
                h.get('health_status') or '-',
                _safe_excel_val(h.get('health_approvedby') or '-'),
                _safe_excel_val(h.get('health_comment') or ''),
            ]
            ws_h.append(row_vals)
            r_num = idx + 1
            for col_i in range(1, 14):
                cell = ws_h.cell(r_num, col_i)
                cell.font = body_font
                cell.border = cell_border
                if idx % 2 == 0:
                    cell.fill = zebra_fill
            ws_h.cell(r_num, 1).alignment = Alignment(horizontal='center')
            ws_h.cell(r_num, 2).alignment = Alignment(horizontal='center')
            for col_num in (3, 6, 7, 8):
                ws_h.cell(r_num, col_num).number_format = '#,##0.0'

        _auto_fit_columns(ws_h)

    wb.remove(default_ws)
    output = io.BytesIO()
    wb.save(output)
    output.seek(0)
    return output


@profile_edit.route("/profile/export_excel")
def export_profile_excel():
    if 'username' not in session:
        return redirect(url_for('user.Login'))

    viewer = session['username']
    req_user = (request.args.get('user') or viewer).strip()
    is_admin = session.get('class') == 'admin'

    scope = (request.args.get('scope') or 'year').strip().lower()
    if scope not in ('all', 'year', 'custom'):
        scope = 'year'

    cur_year = datetime.now().year
    try:
        year = int(request.args.get('year') or cur_year)
    except (ValueError, TypeError):
        year = cur_year

    start_date = (request.args.get('start_date') or '').strip()
    end_date = (request.args.get('end_date') or '').strip()
    workout_status = (request.args.get('workout_status') or 'approved').strip().lower()
    has_sheet_flags = any(k in request.args for k in ('include_summary', 'include_workout', 'include_health'))
    if has_sheet_flags:
        include_summary = request.args.get('include_summary') == '1'
        include_workout = request.args.get('include_workout') == '1'
        include_health = request.args.get('include_health') == '1'
    else:
        include_summary = include_workout = include_health = True
    if not (include_summary or include_workout or include_health):
        include_summary = True

    con = None
    try:
        con = get_db_connection()
        if not con:
            raise Exception("Cannot connect to database")

        with con.cursor() as cur:
            target_mem = _resolve_member(cur, req_user)
            if not target_mem:
                flash("ไม่พบข้อมูลสมาชิกที่ต้องการ")
                return redirect(url_for('profile_edit.Profile_editview'))

            target_user = target_mem['mem_user']
            if target_user.lower() != viewer.lower() and not is_admin:
                flash("คุณไม่มีสิทธิ์ส่งออกข้อมูลของสมาชิกรายอื่น")
                return redirect(url_for('profile_edit.Profile_editview'))

            # Build period filter
            wo_where = ["LOWER(mem_user) = LOWER(%s)"]
            wo_params = [target_user]
            h_where = ["LOWER(mem_fname) IN (LOWER(%s), LOWER(%s))"]
            h_params = [target_user, target_mem.get('mem_fname') or target_user]

            if workout_status == 'approved':
                wo_where.append("wo_checking = 1")

            period_label = "ทั้งหมด (All Time)"
            if scope == 'year':
                wo_where.append("YEAR(wo_date) = %s")
                wo_params.append(year)
                h_where.append("YEAR(recorded_at) = %s")
                h_params.append(year)
                period_label = f"ปี {year}"
            elif scope == 'custom':
                if start_date:
                    wo_where.append("DATE(wo_date) >= %s")
                    wo_params.append(start_date)
                    h_where.append("DATE(recorded_at) >= %s")
                    h_params.append(start_date)
                if end_date:
                    wo_where.append("DATE(wo_date) <= %s")
                    wo_params.append(end_date)
                    h_where.append("DATE(recorded_at) <= %s")
                    h_params.append(end_date)
                period_label = f"{start_date or 'เริ่มต้น'} ถึง {end_date or 'ปัจจุบัน'}"

            workouts = []
            if include_workout or include_summary:
                cur.execute(
                    f"SELECT * FROM tb_workout_inputdata WHERE {' AND '.join(wo_where)} ORDER BY wo_date DESC, id DESC",
                    tuple(wo_params)
                )
                workouts = cur.fetchall() or []

            health_rows = []
            health_goal = None
            if include_health or include_summary:
                cur.execute(
                    f"SELECT * FROM tb_health_data WHERE {' AND '.join(h_where)} ORDER BY recorded_at DESC, id DESC",
                    tuple(h_params)
                )
                health_rows = cur.fetchall() or []
                cur.execute(
                    "SELECT * FROM tb_health_goals WHERE LOWER(mem_user) = LOWER(%s) LIMIT 1",
                    (target_user,)
                )
                health_goal = cur.fetchone()

        excel_io = _build_profile_export_workbook(
            target_mem=target_mem,
            workouts=workouts,
            health_rows=health_rows,
            health_goal=health_goal,
            period_label=period_label,
            include_summary=include_summary,
            include_workout=include_workout,
            include_health=include_health,
        )
        safe_user = secure_filename(target_user) or "member"
        stamp = datetime.now().strftime('%Y%m%d_%H%M')
        filename = f"DreamTeam_{safe_user}_{scope}_{stamp}.xlsx"
        return send_file(
            excel_io,
            as_attachment=True,
            download_name=filename,
            mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
        )
    except Exception as e:
        print(f"Error in export_profile_excel: {str(e)}")
        flash("เกิดข้อผิดพลาดในการส่งออกไฟล์ Excel")
        return redirect(url_for('profile_edit.Profile_editview'))
    finally:
        if con:
            close_db_connection(con)


@profile_edit.route("/profile/share_toggle", methods=["POST"])
def share_profile_toggle():
    if 'username' not in session:
        return jsonify({'status': 'error', 'message': 'Unauthorized'}), 401

    username = session['username']
    payload = request.get_json(silent=True) or {}
    action = (payload.get('action') or 'update').strip().lower()

    con = None
    try:
        con = get_db_connection()
        if not con:
            return jsonify({'status': 'error', 'message': 'DB error'}), 500
        ensure_profile_social_tables(con)

        with con.cursor() as cur:
            cur.execute(
                "SELECT mem_user, share_token, is_enabled, show_workouts, show_badges FROM tb_profile_share WHERE LOWER(mem_user) = LOWER(%s) LIMIT 1",
                (username,)
            )
            existing = cur.fetchone()

            if not existing:
                tok = secrets.token_urlsafe(18)
                is_enabled = 1 if payload.get('is_enabled', True) else 0
                show_workouts = 1 if payload.get('show_workouts', True) else 0
                show_badges = 1 if payload.get('show_badges', True) else 0
                cur.execute(
                    "INSERT INTO tb_profile_share (mem_user, share_token, is_enabled, show_workouts, show_badges) VALUES (%s, %s, %s, %s, %s)",
                    (username, tok, is_enabled, show_workouts, show_badges)
                )
            else:
                tok = secrets.token_urlsafe(18) if action == 'regenerate' else existing['share_token']
                is_enabled = int(bool(payload['is_enabled'])) if 'is_enabled' in payload else int(bool(existing.get('is_enabled')))
                show_workouts = int(bool(payload['show_workouts'])) if 'show_workouts' in payload else int(bool(existing.get('show_workouts', 1)))
                show_badges = int(bool(payload['show_badges'])) if 'show_badges' in payload else int(bool(existing.get('show_badges', 1)))
                cur.execute(
                    """UPDATE tb_profile_share
                       SET share_token = %s, is_enabled = %s, show_workouts = %s, show_badges = %s
                       WHERE LOWER(mem_user) = LOWER(%s)""",
                    (tok, is_enabled, show_workouts, show_badges, username)
                )
            con.commit()

        share_url = url_for('profile_edit.public_profile_view', share_token=tok, _external=True)
        return jsonify({
            'status': 'success',
            'is_enabled': bool(is_enabled),
            'share_token': tok,
            'share_url': share_url,
            'show_workouts': bool(show_workouts),
            'show_badges': bool(show_badges),
        })
    except Exception as e:
        print(f"Error in share_profile_toggle: {str(e)}")
        return jsonify({'status': 'error', 'message': 'ไม่สามารถอัปเดตการตั้งค่าแชร์ได้'}), 500
    finally:
        if con:
            close_db_connection(con)


@profile_edit.route("/public/profile/<share_token>")
def public_profile_view(share_token):
    cur_year = datetime.now().year
    try:
        selected_year = int(request.args.get('year') or cur_year)
    except (ValueError, TypeError):
        selected_year = cur_year

    con = None
    try:
        con = get_db_connection()
        if not con:
            return render_template('public_profile.html', not_found=True, share_token=share_token), 500

        ensure_profile_social_tables(con)
        ensure_engagement_tables(con)
        with con.cursor() as cur:
            cur.execute(
                "SELECT mem_user, is_enabled, show_workouts, show_badges FROM tb_profile_share WHERE share_token = %s LIMIT 1",
                (share_token,)
            )
            share_cfg = cur.fetchone()
            if not share_cfg or not share_cfg.get('is_enabled'):
                return render_template('public_profile.html', not_found=True, share_token=share_token), 404

            target_mem = _resolve_member(cur, share_cfg['mem_user'])
            if not target_mem:
                return render_template('public_profile.html', not_found=True, share_token=share_token), 404

            target_user = target_mem['mem_user']
            # Expose only safe public profile fields (no email/birthdate/private details)
            public_member = {
                'mem_user': target_user,
                'mem_fname': target_mem.get('mem_fname') or '',
                'mem_lname': target_mem.get('mem_lname') or '',
                'mem_company': target_mem.get('mem_company') or '',
                'mem_pic': target_mem.get('mem_pic') or '',
                'mem_class1': target_mem.get('mem_class1') or '',
            }

            cur.execute(
                "SELECT DISTINCT YEAR(wo_date) AS y FROM tb_workout_inputdata WHERE LOWER(mem_user) = LOWER(%s) AND wo_date IS NOT NULL ORDER BY y DESC",
                (target_user,)
            )
            year_list = [int(r['y']) for r in (cur.fetchall() or []) if r.get('y')]
            if cur_year not in year_list:
                year_list.insert(0, cur_year)
            if selected_year not in year_list:
                year_list.append(selected_year)
            year_list = sorted(set(year_list), reverse=True)

            cur.execute("SELECT set_dayoperation FROM tb_setting LIMIT 1")
            s_row = cur.fetchone() or {}
            operation_days = int(s_row.get('set_dayoperation') or 350)

            cur.execute("""
                SELECT w.id, w.wo_date, w.wo_time, w.wo_distance, w.wo_pic,
                       (SELECT COUNT(*) FROM tb_workout_cheers c WHERE c.workout_id = w.id) AS cheer_count
                FROM tb_workout_inputdata w
                WHERE LOWER(w.mem_user) = LOWER(%s) AND w.wo_checking = 1 AND YEAR(w.wo_date) = %s
                ORDER BY w.wo_date DESC, w.id DESC
            """, (target_user, selected_year))
            workouts = cur.fetchall() or []

            total_days = len({str(w['wo_date'])[:10] for w in workouts if w.get('wo_date')})
            total_mins = round(sum(float(w.get('wo_time') or 0) for w in workouts), 1)
            total_hours = round(total_mins / 60.0, 1)
            total_distance = round(sum(float(w.get('wo_distance') or 0) for w in workouts), 1)
            avg_mins = round(total_mins / len(workouts), 1) if workouts else 0
            total_cheers_received = sum(int(w.get('cheer_count') or 0) for w in workouts)
            goal_pct = min(round((total_days / operation_days) * 100, 1), 100.0) if operation_days > 0 else 0

            heatmap_data = {}
            monthly_days = [0] * 12
            monthly_mins = [0.0] * 12
            monthly_dist = [0.0] * 12
            dow_counts = [0] * 7
            date_strs = []
            for w in workouts:
                d_val = w.get('wo_date')
                if not d_val:
                    continue
                d_str = d_val.strftime('%Y-%m-%d') if hasattr(d_val, 'strftime') else str(d_val)[:10]
                date_strs.append(d_str)
                mins_v = float(w.get('wo_time') or 0)
                dist_v = float(w.get('wo_distance') or 0)

                prev = heatmap_data.get(d_str, {'mins': 0.0, 'dist': 0.0, 'count': 0})
                prev['mins'] = round(prev['mins'] + mins_v, 1)
                prev['dist'] = round(prev['dist'] + dist_v, 2)
                prev['count'] += 1
                heatmap_data[d_str] = prev

                try:
                    dt_obj = datetime.strptime(d_str, '%Y-%m-%d').date()
                    m_idx = dt_obj.month - 1
                    monthly_days[m_idx] += 1
                    monthly_mins[m_idx] = round(monthly_mins[m_idx] + mins_v, 1)
                    monthly_dist[m_idx] = round(monthly_dist[m_idx] + dist_v, 1)
                    dow_counts[dt_obj.weekday()] += 1
                except ValueError:
                    pass

            freeze_info = get_streak_freeze_status(cur, target_user)
            cur_streak, best_streak = _compute_streaks(date_strs + freeze_info['all_dates'])

            like_count, _, _ = _build_profile_like_summary(cur, target_user, '')
            cur.execute(
                "SELECT COUNT(*) AS cnt FROM tb_profile_comments WHERE LOWER(profile_user) = LOWER(%s)",
                (target_user,)
            )
            wall_comment_count = int((cur.fetchone() or {}).get('cnt') or 0)

            show_badges = bool(share_cfg.get('show_badges', 1))
            show_workouts = bool(share_cfg.get('show_workouts', 1))
            badges = compute_member_badges(cur, target_user, {
                'best_streak': best_streak,
                'total_days': total_days,
                'total_distance': total_distance,
                'total_hours': total_hours,
            }) if show_badges else []

            analytics = {
                'total_days': total_days,
                'operation_days': operation_days,
                'goal_pct': goal_pct,
                'total_mins': int(round(total_mins)),
                'total_hours': total_hours,
                'total_distance': total_distance,
                'avg_mins': avg_mins,
                'cur_streak': cur_streak,
                'best_streak': best_streak,
                'total_cheers': total_cheers_received,
                'heatmap_data': heatmap_data,
                'monthly_days': monthly_days,
                'monthly_mins': monthly_mins,
                'monthly_dist': monthly_dist,
                'dow_counts': dow_counts,
            }

            recent_workouts = workouts[:12] if show_workouts else []

            # Profile Meta (Bio, Favorite Sports, Cover Theme)
            cur.execute(
                "SELECT bio, fav_sport, cover_theme FROM tb_profile_meta WHERE LOWER(mem_user) = LOWER(%s) LIMIT 1",
                (target_user,)
            )
            meta_row = cur.fetchone() or {}
            cover_theme = (meta_row.get('cover_theme') or 'ocean').strip().lower()
            if cover_theme not in ('ocean', 'sunset', 'emerald', 'midnight', 'crimson'):
                cover_theme = 'ocean'
            fav_raw = (meta_row.get('fav_sport') or '').strip()
            profile_meta = {
                'bio': (meta_row.get('bio') or '').strip(),
                'fav_sport': fav_raw,
                'fav_tags': [t.strip() for t in fav_raw.split(',') if t.strip()][:6],
                'cover_theme': cover_theme,
            }

            # Personal Records (PRs) & Team Rank for selected_year
            thai_months = ['ม.ค.', 'ก.พ.', 'มี.ค.', 'เม.ย.', 'พ.ค.', 'มิ.ย.', 'ก.ค.', 'ส.ค.', 'ก.ย.', 'ต.ค.', 'พ.ย.', 'ธ.ค.']
            longest_time = 0.0
            longest_time_date = '-'
            farthest_dist = 0.0
            farthest_dist_date = '-'
            for d_str, info in heatmap_data.items():
                if info['mins'] > longest_time:
                    longest_time = info['mins']
                    longest_time_date = d_str
                if info['dist'] > farthest_dist:
                    farthest_dist = info['dist']
                    farthest_dist_date = d_str

            best_m_idx = max(range(12), key=lambda i: (monthly_days[i], monthly_mins[i])) if any(monthly_days) else None
            best_month_name = thai_months[best_m_idx] if best_m_idx is not None else '-'
            best_month_days = monthly_days[best_m_idx] if best_m_idx is not None else 0
            best_month_mins = int(round(monthly_mins[best_m_idx])) if best_m_idx is not None else 0

            cur.execute("""
                SELECT LOWER(mem_user) AS u, COUNT(DISTINCT DATE(wo_date)) AS d_cnt, COALESCE(SUM(wo_time), 0) AS t_sum
                FROM tb_workout_inputdata
                WHERE wo_checking = 1 AND YEAR(wo_date) = %s
                GROUP BY LOWER(mem_user)
                ORDER BY d_cnt DESC, t_sum DESC
            """, (selected_year,))
            rank_rows = cur.fetchall() or []
            team_total = len(rank_rows)
            team_rank = None
            for idx_r, rr in enumerate(rank_rows, start=1):
                if rr.get('u') == target_user.lower():
                    team_rank = idx_r
                    break

            personal_records = {
                'longest_time': int(round(longest_time)),
                'longest_time_date': longest_time_date,
                'farthest_dist': round(farthest_dist, 2),
                'farthest_dist_date': farthest_dist_date,
                'best_month_name': best_month_name,
                'best_month_days': best_month_days,
                'best_month_mins': best_month_mins,
                'est_calories': int(round(total_mins * 7)),
                'team_rank': team_rank,
                'team_total': team_total,
            }

        return render_template(
            'public_profile.html',
            not_found=False,
            share_token=share_token,
            member=public_member,
            selected_year=selected_year,
            year_list=year_list,
            analytics=analytics,
            badges=badges,
            recent_workouts=recent_workouts,
            show_workouts=show_workouts,
            show_badges=show_badges,
            like_count=like_count,
            wall_comment_count=wall_comment_count,
            profile_meta=profile_meta,
            personal_records=personal_records,
        )
    except Exception as e:
        print(f"Error in public_profile_view: {str(e)}")
        return render_template('public_profile.html', not_found=True, share_token=share_token), 500
    finally:
        if con:
            close_db_connection(con)
