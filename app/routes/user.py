from flask import Blueprint, render_template ,request, redirect, url_for, session, flash
from server import get_db_connection, close_db_connection, HOST, USER, PASS, DATABASE
from extensions import oauth, limiter
import pymysql

# Removed local get_db_connection
import os
import random
import uuid
from datetime import datetime, timedelta
import smtplib
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart


    

user = Blueprint('user',__name__)


def _get_public_team_showcase(cur=None):
    """Fetch live public summary metrics and top consistency leaders for login/register pages."""
    year_str = datetime.now().strftime('%Y')
    stats = {
        'year': year_str,
        'total_members': 0,
        'total_activities': 0,
        'total_hours': 0.0,
        'total_distance': 0.0,
        'target_days': 351,
        'min_minutes': 30,
        'top_members': [],
        'register_status': 'on',
        'latest_video': None,
        'video_pool': [],
        'gallery_images': [],
        'recent_comments': [],
    }
    own_con = None
    try:
        if cur is None:
            own_con = get_db_connection()
            if not own_con:
                return stats
            cur = own_con.cursor()

        cur.execute("SELECT set_dayoperation, set_actmin, set_register_status FROM tb_setting LIMIT 1")
        setting = cur.fetchone()
        if setting:
            if setting.get('set_dayoperation'):
                stats['target_days'] = max(1, int(setting['set_dayoperation']))
            if setting.get('set_actmin') is not None:
                stats['min_minutes'] = float(setting['set_actmin'])
            if setting.get('set_register_status'):
                stats['register_status'] = setting['set_register_status']

        cur.execute("SELECT COUNT(*) AS cnt FROM tb_member WHERE mem_status = 1")
        m_row = cur.fetchone()
        active_cnt = int(m_row['cnt']) if m_row and m_row.get('cnt') else 0
        if active_cnt == 0:
            cur.execute("SELECT COUNT(*) AS cnt FROM tb_member")
            all_row = cur.fetchone()
            active_cnt = int(all_row['cnt']) if all_row and all_row.get('cnt') else 0
        stats['total_members'] = active_cnt

        cur.execute(
            """
            SELECT COUNT(*) AS total_activities,
                   COALESCE(SUM(wo_time), 0) AS total_minutes,
                   COALESCE(SUM(wo_distance), 0) AS total_distance
            FROM tb_workout_inputdata
            WHERE wo_checking = 1 AND YEAR(wo_date) = %s
            """,
            (year_str,)
        )
        act_row = cur.fetchone()
        if act_row:
            stats['total_activities'] = int(act_row.get('total_activities') or 0)
            stats['total_hours'] = round(float(act_row.get('total_minutes') or 0) / 60.0, 1)
            stats['total_distance'] = round(float(act_row.get('total_distance') or 0), 1)

        cur.execute(
            """
            SELECT m.mem_fname, m.mem_lname, m.mem_pic, m.mem_company,
                   COUNT(DISTINCT DATE(w.wo_date)) AS days,
                   ROUND(COALESCE(SUM(w.wo_time), 0) / 60, 1) AS hours,
                   ROUND(COALESCE(SUM(w.wo_distance), 0), 1) AS distance
            FROM tb_workout_inputdata w
            JOIN tb_member m ON w.mem_user = m.mem_user
            WHERE w.wo_checking = 1 AND YEAR(w.wo_date) = %s
            GROUP BY w.mem_user, m.mem_fname, m.mem_lname, m.mem_pic, m.mem_company
            ORDER BY days DESC, SUM(w.wo_time) DESC
            LIMIT 5
            """,
            (year_str,)
        )
        top_rows = cur.fetchall() or []
        target_days = stats['target_days']
        top_members = []
        for row in top_rows:
            days = int(row.get('days') or 0)
            fname = (row.get('mem_fname') or '').strip()
            lname = (row.get('mem_lname') or '').strip()
            initials = (fname[:2] if fname else 'DT').upper()
            top_members.append({
                'fname': fname,
                'lname': lname,
                'full_name': f"{fname} {lname}".strip() or 'Member',
                'initials': initials,
                'mem_pic': row.get('mem_pic') or '',
                'company': row.get('mem_company') or '',
                'days': days,
                'hours': float(row.get('hours') or 0),
                'distance': float(row.get('distance') or 0),
                'pct': min(100.0, round((days / target_days) * 100.0, 1)),
            })
        stats['top_members'] = top_members

        # Collect all videos from tb_content_videos + legacy tb_content.video_path and pick randomly
        video_map = {}
        def _add_video_entry(vpath, topic_val, date_val, created_val=None):
            if not vpath:
                return
            norm = '/' + str(vpath).strip().lstrip('/')
            if norm in video_map:
                return
            yr = None
            if hasattr(date_val, 'year'):
                yr = str(date_val.year)
            elif date_val and len(str(date_val)) >= 4 and str(date_val)[:4].isdigit():
                yr = str(date_val)[:4]
            elif hasattr(created_val, 'year'):
                yr = str(created_val.year)
            else:
                yr = year_str
            video_map[norm] = {
                'url': norm,
                'topic': (topic_val or 'Dream Team Highlights').strip(),
                'year': yr,
                'date': date_val.strftime('%d/%m/%Y') if hasattr(date_val, 'strftime') else str(date_val or ''),
            }

        try:
            cur.execute("""
                SELECT cv.video_path, c.topic, c.date, c.created_at
                FROM tb_content_videos cv
                JOIN tb_content c ON cv.content_id = c.id
                WHERE cv.video_path IS NOT NULL AND TRIM(cv.video_path) != ''
                ORDER BY c.date DESC, cv.id DESC
            """)
            for vr in (cur.fetchall() or []):
                _add_video_entry(vr.get('video_path'), vr.get('topic'), vr.get('date'), vr.get('created_at'))
        except Exception:
            pass

        cur.execute("""
            SELECT video_path, topic, date, created_at
            FROM tb_content
            WHERE video_path IS NOT NULL AND TRIM(video_path) != ''
            ORDER BY date DESC, id DESC
        """)
        for vr in (cur.fetchall() or []):
            _add_video_entry(vr.get('video_path'), vr.get('topic'), vr.get('date'), vr.get('created_at'))

        video_pool = list(video_map.values())
        stats['video_pool'] = video_pool
        if video_pool:
            stats['latest_video'] = random.choice(video_pool)

        # Latest photos from Home (tb_content_images) for landing page gallery
        cur.execute("""
            SELECT ci.image_path, c.topic, c.date
            FROM tb_content_images ci
            JOIN tb_content c ON ci.content_id = c.id
            WHERE ci.image_path IS NOT NULL AND TRIM(ci.image_path) != ''
            ORDER BY c.date DESC, ci.id DESC
            LIMIT 8
        """)
        img_rows = cur.fetchall() or []
        stats['gallery_images'] = [
            {
                'url': '/' + str(ir['image_path']).lstrip('/'),
                'topic': ir.get('topic') or 'Dream Team Moments',
                'date': ir['date'].strftime('%d/%m/%Y') if hasattr(ir.get('date'), 'strftime') else str(ir.get('date') or ''),
            }
            for ir in img_rows
        ]

        # Recent community comments from Home (tb_content_comments)
        try:
            cur.execute("""
                SELECT cc.comment_text, cc.created_at, c.topic,
                       COALESCE(NULLIF(CONCAT(m.mem_fname, ' ', COALESCE(m.mem_lname, '')), ' '), cc.mem_user) AS author_name,
                       m.mem_fname, m.mem_pic, m.mem_company
                FROM tb_content_comments cc
                JOIN tb_content c ON cc.content_id = c.id
                LEFT JOIN tb_member m ON LOWER(cc.mem_user) = LOWER(m.mem_user)
                WHERE cc.comment_text IS NOT NULL AND TRIM(cc.comment_text) != ''
                ORDER BY cc.created_at DESC, cc.id DESC
                LIMIT 6
            """)
            cmt_rows = cur.fetchall() or []
            stats['recent_comments'] = [
                {
                    'text': (cr.get('comment_text') or '').strip(),
                    'topic': (cr.get('topic') or 'Dream Team').strip(),
                    'author_name': (cr.get('author_name') or 'Member').strip(),
                    'initials': ((cr.get('mem_fname') or cr.get('author_name') or 'D')[:1]).upper(),
                    'mem_pic': ('/' + str(cr['mem_pic']).lstrip('/')) if cr.get('mem_pic') else '',
                    'company': (cr.get('mem_company') or '').strip(),
                    'time_label': cr['created_at'].strftime('%d/%m/%Y %H:%M') if hasattr(cr.get('created_at'), 'strftime') else str(cr.get('created_at') or ''),
                }
                for cr in cmt_rows
            ]
        except Exception:
            pass
    except Exception as e:
        print(f"Error in _get_public_team_showcase: {str(e)}")
    finally:
        if own_con:
            close_db_connection(own_con)
    return stats


@user.route("/loginpage")
def Login():
    if 'username' not in session:
        stats = _get_public_team_showcase()
        return render_template("login.html", headername="เข้าสู่ระบบ | Dream Team", stats=stats)

    else:
        return redirect(url_for('dashboard.Dashboarddata'))


@user.route("/checklogin", methods = ["POST"])
@limiter.limit("5 per minute")
def Checklogin():
    if request.method == "POST":
        username = (request.form.get('username') or '').strip()
        password = request.form.get('password') or ''
        if not username or not password:
            flash("กรุณากรอกชื่อผู้ใช้งานและรหัสผ่าน")
            return redirect(url_for('user.Login'))

        con = None
        try:
            con = get_db_connection()
            if not con:
                raise Exception("Cannot connect to database")
                
            cur = con.cursor()
            sql = "SELECT * FROM tb_member WHERE mem_user = %s AND mem_pass = %s"
            cur.execute(sql,(username,password))
            member_datas = cur.fetchall()

            if len(member_datas) > 0:
                session['username'] = member_datas[0]['mem_user']
                session['fname'] = member_datas[0]['mem_fname']
                session['lname'] = member_datas[0]['mem_lname']
                session['class'] = member_datas[0]['mem_class']
                session.permanent = True

                if int(member_datas[0]['mem_status']) == 0:
                    session.clear()
                    flash("กรุณารอ Admin ตรวจสอบข้อมูลก่อน")
                    return redirect(url_for('user.Login'))
            
                else:
                    if str(member_datas[0].get('mem_class') or '').lower() == 'admin':
                        try:
                            from app.services.engagement_service import log_admin_action
                            log_admin_action(
                                con,
                                member_datas[0]['mem_user'],
                                'ADMIN_LOGIN',
                                'tb_member',
                                member_datas[0].get('mem_id') or member_datas[0]['mem_user'],
                                f"ผู้ดูแลระบบ {member_datas[0].get('mem_fname') or member_datas[0]['mem_user']} เข้าสู่ระบบ",
                                severity='success',
                                meta={'mem_class': 'admin'}
                            )
                        except Exception:
                            pass
                    return redirect(url_for('workout.Workout_input'))

            else:
                try:
                    from app.services.engagement_service import log_admin_action
                    log_admin_action(
                        con,
                        (username or 'anonymous')[:100],
                        'LOGIN_FAILED',
                        'tb_member',
                        (username or '')[:80],
                        f"เข้าสู่ระบบไม่สำเร็จสำหรับบัญชี '{(username or '')[:60]}'",
                        severity='danger',
                        meta={'attempted_user': (username or '')[:60]}
                    )
                except Exception:
                    pass
                flash("ไม่พบข้อมูล โปรดตรวจสอบ User หรือ Password")
                return redirect(url_for('user.Login'))
        except Exception as e:
            print(f"Error in Checklogin: {str(e)}")
            flash("เกิดข้อผิดพลาดในการเข้าสู่ระบบ")
            return redirect(url_for('user.Login'))
        finally:
            if con:
                close_db_connection(con)

@user.route("/logoff")
def Logoff():
    session.clear()
    flash("ออกจากระบบ เรียบร้อย")
    return redirect(url_for('user.Login'))

@user.route("/register")
def Register():
    con = None
    try:
        con = get_db_connection()
        if not con:
            raise Exception("Cannot connect to database")
            
        cur = con.cursor()
        
        # Get Settings
        cur.execute("SELECT set_register_status FROM tb_setting LIMIT 1")
        setting = cur.fetchone()
        register_status = setting['set_register_status'] if setting and 'set_register_status' in setting else 'on'
        
        sql = "SELECT * FROM tb_master_company"
        cur.execute(sql)
        company_list = cur.fetchall()

        stats = _get_public_team_showcase(cur)
        register_status = stats.get('register_status', register_status)

        return render_template('register.html', headername="สมัครสมาชิก | Dream Team", company_list=company_list, register_status=register_status, stats=stats)
    except Exception as e:
        print(f"Error in Register: {str(e)}")
        flash("เกิดข้อผิดพลาดในการโหลดข้อมูล")
        return redirect(url_for('user.Login'))
    finally:
        if con:
            close_db_connection(con)

@user.route("/register_member", methods = ["POST"])
@limiter.limit("5 per minute")
def Register_member():
    if request.method == "POST":
        username = (request.form.get('mem_user') or '').strip()
        password = request.form.get('mem_pass') or ''
        repassword = request.form.get('mem_repass') or ''
        fname = (request.form.get('fname') or '').strip()
        lname = (request.form.get('lname') or '').strip()
        sex = (request.form.get('sex') or '').strip()
        age = (request.form.get('age') or '').strip()
        company = (request.form.get('company') or '').strip()
        bdate = (request.form.get('bdate') or '').strip()
        email = (request.form.get('email') or '').strip()

        if not username or not password or not fname:
            flash("กรุณากรอกข้อมูลให้ครบถ้วน")
            return redirect(url_for('user.Register'))

        if password != repassword:
            flash("Password ไม่ตรงกับ Re-password")
            return redirect(url_for('user.Register'))

        con = None
        try:
            con = get_db_connection()
            if not con:
                raise Exception("Cannot connect to database")

            cur = con.cursor()
            cur.execute("SELECT set_register_status FROM tb_setting LIMIT 1")
            setting = cur.fetchone()
            if setting and setting.get('set_register_status') == 'off':
                flash("ขออภัย ขณะนี้ปิดรับสมัครสมาชิกชั่วคราว")
                return redirect(url_for('user.Login'))

            cur.execute("SELECT mem_id FROM tb_member WHERE LOWER(mem_user) = LOWER(%s) LIMIT 1", (username,))
            if cur.fetchone():
                flash("มีการใช้ User : " + username + ' ซ้ำแล้วในระบบ กรุณาเปลี่ยน Username ใหม่')
                return redirect(url_for('user.Register'))

            sql_insert = "INSERT INTO tb_member (mem_fname, mem_lname, mem_sex, mem_age, mem_company, mem_birdthdate, mem_email, mem_user, mem_pass) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)"
            cur.execute(sql_insert, (fname, lname, sex, age, company, bdate, email, username, password))
            con.commit()

            flash("ลงทะเบียนสำเร็จ รอ Admin ตรวจสอบ")
            return redirect(url_for('user.Login'))
        except Exception as e:
            print(f"Error in Register_member: {str(e)}")
            flash("เกิดข้อผิดพลาดในการลงทะเบียน")
            return redirect(url_for('user.Register'))
        finally:
            if con:
                close_db_connection(con)

# Social Login Routes

@user.route('/login/<name>')
def login_oauth(name):
    client = oauth.create_client(name)
    if not client:
        flash("Social login provider not found")
        return redirect(url_for('user.Login'))
    if name == 'google':
        cid = str(getattr(client, 'client_id', '') or '').strip()
        if not cid or cid == 'YOUR_GOOGLE_CLIENT_ID':
            flash("ระบบ Google SSO กำลังรอตั้งค่า Google Client ID / Secret ครับ")
            return redirect(url_for('user.Login'))
    host = (request.host or '').lower()
    if 'dreamteam.nutthawut.dev' in host:
        redirect_uri = f"https://dreamteam.nutthawut.dev/auth/{name}/callback"
    else:
        redirect_uri = url_for('user.auth_callback', name=name, _external=True)
    extra = {'prompt': 'select_account'} if name == 'google' else {}
    return client.authorize_redirect(redirect_uri, **extra)

@user.route('/auth/<name>/callback')
def auth_callback(name):
    client = oauth.create_client(name)
    if not client:
        flash("Social login provider not found")
        return redirect(url_for('user.Login'))
        
    try:
        token = client.authorize_access_token()
        
        user_info = None
        if name == 'google':
            user_info = token.get('userinfo')
            if not user_info:
                try:
                    user_info = client.userinfo(token=token)
                except Exception:
                    user_info = client.parse_id_token(token, nonce=None)
        elif name == 'microsoft':
            if 'id_token' in token:
                 user_info = client.parse_id_token(token, nonce=None)
            else:
                 user_info = client.get('https://graph.microsoft.com/v1.0/me').json()
        elif name == 'facebook':
            user_info = client.get('me?fields=id,name,email,picture').json()
            if 'id' in user_info:
                user_info['sub'] = user_info['id']
        elif name == 'line':
             if 'id_token' in token:
                 user_info = client.parse_id_token(token, nonce=None)
             else:
                 user_info = client.get('v2/profile').json()
        
        if not user_info:
            flash("ไม่สามารถดึงข้อมูลผู้ใช้จาก Google ได้ กรุณาลองใหม่")
            return redirect(url_for('user.Login'))
            
        uid = user_info.get('sub') or user_info.get('id') or user_info.get('userId')
        email = (user_info.get('email') or '').strip()
        name_display = (user_info.get('name') or '').strip()
        picture = (user_info.get('picture') or '').strip()
        
        if not uid:
             flash("ไม่พบรหัสผู้ใช้จากผู้ให้บริการ")
             return redirect(url_for('user.Login'))

        return handle_oauth_user(name, uid, email, name_display, picture=picture)

    except Exception as e:
        print(f"OAuth Error: {e}")
        flash("เข้าสู่ระบบผ่าน Google ไม่สำเร็จ กรุณาลองใหม่อีกครั้ง")
        return redirect(url_for('user.Login'))

def _safe_next_url(next_url):
    """Allow only relative in-app paths to prevent open redirects."""
    if not next_url or not isinstance(next_url, str):
        return None
    u = next_url.strip()
    if u.startswith('/') and not u.startswith('//'):
        return u
    return None


def handle_oauth_user(provider, uid, email, full_name, picture=''):
    con = None
    try:
        con = get_db_connection()
        if not con:
            raise Exception("Db connect failed")
            
        cur = con.cursor()
        
        # 1. Check if existing member is already linked to this Google UID
        cur.execute("SELECT * FROM tb_member WHERE oauth_provider = %s AND oauth_uid = %s LIMIT 1", (provider, uid))
        member = cur.fetchone()
        
        if member:
            if int(member.get('mem_status') or 0) == 0:
                flash("บัญชีนี้ยังไม่ได้รับการอนุมัติหรือถูกระงับการใช้งาน กรุณาติดต่อ Admin")
                return redirect(url_for('user.Login'))
            login_user(member)
            _log_sso_admin_login(con, member, provider)
            next_url = _safe_next_url(session.pop('next_after_login', None))
            return redirect(next_url or url_for('workout.Workout_input'))
            
        # 2. Match against existing member by verified email (case-insensitive)
        if email:
            cur.execute("SELECT * FROM tb_member WHERE LOWER(TRIM(mem_email)) = LOWER(%s) LIMIT 1", (email,))
            member = cur.fetchone()
            
            if member:
                if int(member.get('mem_status') or 0) == 0:
                    flash("บัญชีนี้ยังไม่ได้รับการอนุมัติหรือถูกระงับการใช้งาน กรุณาติดต่อ Admin")
                    return redirect(url_for('user.Login'))
                cur.execute(
                    "UPDATE tb_member SET oauth_provider = %s, oauth_uid = %s WHERE mem_id = %s",
                    (provider, uid, member['mem_id'])
                )
                con.commit()
                login_user(member)
                _log_sso_admin_login(con, member, provider)
                flash(f"เชื่อมต่อและเข้าสู่ระบบด้วย Google สำเร็จ! ยินดีต้อนรับคุณ {member.get('mem_fname') or member['mem_user']}")
                next_url = session.pop('next_after_login', None)
                return redirect(next_url or url_for('workout.Workout_input'))
        
        # 3. Not matched by email yet -> verify existing Dream Team member account (1-time link)
        if provider == 'google':
            session['pending_google_sso'] = {
                'provider': provider,
                'uid': str(uid),
                'email': email,
                'name': full_name,
                'picture': picture,
            }
            return redirect(url_for('user.google_link_account'))

        flash("ไม่พบบัญชีสมาชิกที่ตรงกับอีเมลนี้ กรุณาเข้าสู่ระบบด้วย Username/Password เดิม")
        return redirect(url_for('user.Login'))
        
    except Exception as e:
        print(f"Error handling oauth user: {e}")
        flash("เกิดข้อผิดพลาดระหว่างตรวจสอบตัวตนผ่าน Google")
        return redirect(url_for('user.Login'))
    finally:
        if con:
            close_db_connection(con)


def _log_sso_admin_login(con, member, provider):
    if str(member.get('mem_class') or '').lower() == 'admin':
        try:
            from app.services.engagement_service import log_admin_action
            log_admin_action(
                con,
                member['mem_user'],
                'ADMIN_LOGIN',
                'tb_member',
                member.get('mem_id') or member['mem_user'],
                f"ผู้ดูแลระบบ {member.get('mem_fname') or member['mem_user']} เข้าสู่ระบบผ่าน {provider.upper()} SSO",
                severity='success',
                meta={'mem_class': 'admin', 'sso_provider': provider}
            )
        except Exception:
            pass


@user.route('/auth/google/link', methods=['GET', 'POST'])
@limiter.limit("10 per minute")
def google_link_account():
    """1-time verification for existing Dream Team members whose Google email differs from mem_email."""
    pending = session.get('pending_google_sso')
    if not pending or not pending.get('uid'):
        flash("กรุณากดเข้าสู่ระบบด้วย Google ใหม่อีกครั้ง")
        return redirect(url_for('user.Login'))

    if request.method == 'POST':
        username = (request.form.get('username') or '').strip()
        password = (request.form.get('password') or '').strip()
        if not username or not password:
            flash("กรุณากรอกชื่อผู้ใช้งานและรหัสผ่านเดิม")
            return render_template('google_link.html', pending=pending)

        con = None
        try:
            con = get_db_connection()
            if not con:
                raise Exception("Database unavailable")
            cur = con.cursor()
            cur.execute("SELECT * FROM tb_member WHERE mem_user = %s AND mem_pass = %s LIMIT 1", (username, password))
            member = cur.fetchone()
            if not member:
                flash("ชื่อผู้ใช้งานหรือรหัสผ่านเดิมไม่ถูกต้อง กรุณาตรวจสอบอีกครั้ง")
                return render_template('google_link.html', pending=pending)

            if int(member.get('mem_status') or 0) == 0:
                flash("บัญชีนี้ยังไม่ได้รับการอนุมัติหรือถูกระงับการใช้งาน กรุณาติดต่อ Admin")
                return render_template('google_link.html', pending=pending)

            # Bind Google SSO to verified existing member (fill email if blank)
            g_email = (pending.get('email') or '').strip()
            if g_email and not (member.get('mem_email') or '').strip():
                cur.execute(
                    "UPDATE tb_member SET oauth_provider = 'google', oauth_uid = %s, mem_email = %s WHERE mem_id = %s",
                    (pending['uid'], g_email, member['mem_id'])
                )
            else:
                cur.execute(
                    "UPDATE tb_member SET oauth_provider = 'google', oauth_uid = %s WHERE mem_id = %s",
                    (pending['uid'], member['mem_id'])
                )
            con.commit()

            session.pop('pending_google_sso', None)
            login_user(member)
            _log_sso_admin_login(con, member, 'google')
            flash(f"ยืนยันตัวตนและเชื่อมต่อ Google SSO กับคุณ {member.get('mem_fname') or member['mem_user']} เรียบร้อยแล้ว!")
            next_url = _safe_next_url(session.pop('next_after_login', None))
            return redirect(next_url or url_for('workout.Workout_input'))
        except Exception as e:
            print(f"google_link_account error: {e}")
            flash("เกิดข้อผิดพลาดในการเชื่อมต่อบัญชี กรุณาลองใหม่")
            return render_template('google_link.html', pending=pending)
        finally:
            if con:
                close_db_connection(con)

    return render_template('google_link.html', pending=pending)

def login_user(member_data):
    session['username'] = member_data['mem_user']
    session['fname'] = member_data['mem_fname']
    session['lname'] = member_data['mem_lname']
    session['class'] = member_data['mem_class']
    session.permanent = True

# -------------------------------------------------------------------------
# Password Reset Logic
# -------------------------------------------------------------------------

@user.route("/forgot_password")
def forgot_password():
    return render_template("forgot_password.html", headername="ลืมรหัสผ่าน | Dream Team")

@user.route("/send_reset_link", methods=["POST"])
@limiter.limit("5 per minute")
def send_reset_link():
    identifier = (request.form.get('email') or '').strip()
    if not identifier:
        flash("กรุณากรอกอีเมลหรือชื่อผู้ใช้ของคุณ", "warning")
        return redirect(url_for('user.forgot_password'))

    con = None
    try:
        con = get_db_connection()
        if not con:
            raise Exception("Cannot connect to database")
        cur = con.cursor()

        # 1. Check if email or username exists (case-insensitive, trimmed)
        sql = """
            SELECT mem_id, mem_fname, mem_user, mem_email
            FROM tb_member
            WHERE (mem_email IS NOT NULL AND mem_email != '' AND LOWER(TRIM(mem_email)) = LOWER(%s))
               OR LOWER(TRIM(mem_user)) = LOWER(%s)
            LIMIT 1
        """
        cur.execute(sql, (identifier, identifier))
        member = cur.fetchone()

        if not member:
            flash("หากข้อมูลนี้มีอยู่ในระบบ ลิงก์รีเซ็ตรหัสผ่านจะถูกส่งไปยังอีเมลที่ลงทะเบียนไว้", "info")
            return redirect(url_for('user.forgot_password'))

        recipient_email = (member.get('mem_email') or '').strip()
        if not recipient_email or '@' not in recipient_email:
            flash("บัญชีนี้ยังไม่ได้ผูกอีเมลไว้ในระบบ กรุณาติดต่อผู้ดูแลระบบ (Admin)", "warning")
            return redirect(url_for('user.forgot_password'))

        # 2. Get SMTP Settings
        sql_setting = "SELECT set_smtp_email, set_smtp_password FROM tb_setting LIMIT 1"
        cur.execute(sql_setting)
        setting = cur.fetchone()

        if not setting or not (setting.get('set_smtp_email') or '').strip() or not (setting.get('set_smtp_password') or '').strip():
            flash("ระบบอีเมลยังไม่ได้ตั้งค่า กรุณาติดต่อผู้ดูแลระบบ (Admin)", "danger")
            return redirect(url_for('user.forgot_password'))

        smtp_email = setting['set_smtp_email'].strip()
        smtp_password = setting['set_smtp_password'].strip()

        # 3. Generate Token
        token = str(uuid.uuid4())

        # 4. Save Token using MySQL NOW() + 1 HOUR for timezone consistency
        sql_update = "UPDATE tb_member SET reset_token = %s, reset_token_expire = DATE_ADD(NOW(), INTERVAL 1 HOUR) WHERE mem_id = %s"
        cur.execute(sql_update, (token, member['mem_id']))
        con.commit()

        # 5. Build Reset Link using trusted canonical base URL (prevents Host-Header Poisoning)
        canonical_base = (os.environ.get('APP_BASE_URL') or '').strip().rstrip('/')
        if not canonical_base:
            host_only = (request.host or '').split(':')[0].lower()
            if host_only in ('localhost', '127.0.0.1'):
                canonical_base = request.host_url.rstrip('/')
            else:
                canonical_base = 'https://dreamteam.nutthawut.dev'
        reset_link = canonical_base + url_for('user.reset_password', token=token)

        subject = "รีเซ็ตรหัสผ่าน (Password Reset) - Dream Team 2027"
        body = f"""
        <html>
            <body style="font-family: 'Prompt', Arial, sans-serif; line-height: 1.6; color: #0f172a; background-color: #f8fafc; padding: 20px;">
                <div style="max-width: 560px; margin: 0 auto; background: #ffffff; padding: 28px; border: 1px solid #e2e8f0; border-radius: 16px;">
                    <h2 style="color: #2563eb; text-align: center; margin-top: 0;">รีเซ็ตรหัสผ่าน Dream Team 2027</h2>
                    <p>สวัสดีคุณ <strong>{member.get('mem_fname') or member.get('mem_user')}</strong>,</p>
                    <p>ชื่อผู้ใช้ (Username) ของคุณคือ: <strong>{member['mem_user']}</strong></p>
                    <p>เราได้รับคำขอตั้งรหัสผ่านใหม่สำหรับบัญชี Dream Team ของคุณ กรุณาคลิกปุ่มด้านล่างเพื่อตั้งรหัสผ่านใหม่:</p>
                    <p style="text-align: center; margin: 28px 0;">
                        <a href="{reset_link}" style="background-color: #2563eb; color: #ffffff; padding: 12px 28px; text-decoration: none; border-radius: 999px; font-weight: bold; display: inline-block;">ตั้งรหัสผ่านใหม่</a>
                    </p>
                    <p style="font-size: 13px; color: #475569; word-break: break-all;">หรือคัดลอกลิงก์นี้ไปเปิดในเบราว์เซอร์:<br><a href="{reset_link}" style="color: #2563eb;">{reset_link}</a></p>
                    <p style="font-size: 13px; color: #64748b;">* ลิงก์นี้จะหมดอายุภายใน 1 ชั่วโมง หากคุณไม่ได้เป็นผู้ขอรีเซ็ตรหัสผ่าน สามารถเพิกเฉยต่ออีเมลฉบับนี้ได้ทันที</p>
                    <hr style="border: 0; border-top: 1px solid #e2e8f0; margin: 20px 0;">
                    <p style="font-size: 12px; color: #94a3b8; text-align: center; margin-bottom: 0;">Dream Team 2027 &bull; Workout &amp; Wellness Platform</p>
                </div>
            </body>
        </html>
        """

        send_email(smtp_email, smtp_password, recipient_email, subject, body)

        flash("ส่งลิงก์สำหรับตั้งรหัสผ่านใหม่ไปยังอีเมลของคุณเรียบร้อยแล้ว กรุณาตรวจสอบกล่องข้อความ (และโฟลเดอร์ขยะ/Spam)", "success")
        return redirect(url_for('user.forgot_password'))

    except Exception as e:
        print(f"Error sending reset link: {e}")
        flash("เกิดข้อผิดพลาดในการส่งอีเมลรีเซ็ตรหัสผ่าน กรุณาลองใหม่อีกครั้งภายหลัง", "danger")
        return redirect(url_for('user.forgot_password'))
    finally:
        if con:
            close_db_connection(con)

@user.route("/reset_password/<token>", methods=["GET", "POST"])
def reset_password(token):
    clean_token = (token or '').strip()
    if not clean_token:
        flash("ลิงก์รีเซ็ตรหัสผ่านไม่ถูกต้องหรือหมดอายุแล้ว", "danger")
        return redirect(url_for('user.forgot_password'))

    con = None
    try:
        con = get_db_connection()
        if not con:
            raise Exception("Cannot connect to database")
        cur = con.cursor()

        # Verify Token
        sql = """
            SELECT * FROM tb_member
            WHERE reset_token IS NOT NULL
              AND reset_token != ''
              AND reset_token = %s
              AND reset_token_expire > NOW()
            LIMIT 1
        """
        cur.execute(sql, (clean_token,))
        member = cur.fetchone()

        if not member:
            flash("ลิงก์รีเซ็ตรหัสผ่านไม่ถูกต้องหรือหมดอายุแล้ว กรุณาขอลิงก์ใหม่อีกครั้ง", "danger")
            return redirect(url_for('user.forgot_password'))

        if request.method == "POST":
            password = request.form.get('password') or ''
            confirm_password = request.form.get('confirm_password') or ''

            if len(password.strip()) < 4:
                flash("รหัสผ่านใหม่ต้องมีความยาวอย่างน้อย 4 ตัวอักษร", "warning")
                return redirect(url_for('user.reset_password', token=clean_token))

            if password != confirm_password:
                flash("รหัสผ่านและการยืนยันรหัสผ่านไม่ตรงกัน", "warning")
                return redirect(url_for('user.reset_password', token=clean_token))

            sql_update = "UPDATE tb_member SET mem_pass = %s, reset_token = NULL, reset_token_expire = NULL WHERE mem_id = %s"
            cur.execute(sql_update, (password, member['mem_id']))
            con.commit()

            flash("ตั้งรหัสผ่านใหม่เรียบร้อยแล้ว กรุณาเข้าสู่ระบบด้วยรหัสผ่านใหม่", "success")
            return redirect(url_for('user.Login'))

        return render_template("reset_password.html", token=clean_token, username=member.get('mem_user'))

    except Exception as e:
        print(f"Error handling reset password: {e}")
        flash("เกิดข้อผิดพลาดในการตั้งรหัสผ่านใหม่ กรุณาลองใหม่อีกครั้ง", "danger")
        return redirect(url_for('user.forgot_password'))
    finally:
        if con:
            close_db_connection(con)

def send_email(sender_email, sender_password, recipient_email, subject, html_body):
    from email.header import Header
    msg = MIMEMultipart()
    msg['From'] = sender_email
    msg['To'] = recipient_email
    msg['Subject'] = Header(subject, 'utf-8')

    msg.attach(MIMEText(html_body, 'html', 'utf-8'))

    try:
        with smtplib.SMTP('smtp.gmail.com', 587, timeout=12) as server:
            server.ehlo()
            server.starttls()
            server.ehlo()
            server.login(sender_email, sender_password)
            server.sendmail(sender_email, [recipient_email], msg.as_string())
        print(f"Email sent successfully to {recipient_email}")
    except Exception as e:
        print(f"Failed to send email: {e}")
        raise e
