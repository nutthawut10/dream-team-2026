from flask import Blueprint, render_template, request, redirect, url_for, session, flash, jsonify
from server import get_db_connection, close_db_connection, HOST, USER, PASS, DATABASE
import pymysql
from datetime import datetime, date

# Local get_db_connection removed, using server.get_db_connection


def calculate_age_from_birthdate(bdate_val):
    """Calculate exact age in years from a date/datetime/YYYY-MM-DD value."""
    if not bdate_val:
        return None
    bdate_obj = None
    if isinstance(bdate_val, datetime):
        bdate_obj = bdate_val.date()
    elif isinstance(bdate_val, date):
        bdate_obj = bdate_val
    else:
        raw = str(bdate_val).strip()[:10]
        for fmt in ('%Y-%m-%d', '%d/%m/%Y'):
            try:
                bdate_obj = datetime.strptime(raw, fmt).date()
                break
            except ValueError:
                continue
    if not bdate_obj:
        return None

    year = bdate_obj.year
    if year > 2400:
        bdate_obj = bdate_obj.replace(year=year - 543)

    today = date.today()
    age = today.year - bdate_obj.year - ((today.month, today.day) < (bdate_obj.month, bdate_obj.day))
    return max(0, age)


member = Blueprint('member',__name__)

@member.route("/showmember")
def Showdatamenber():
    if 'username' not in session or session.get('class') != 'admin':
        return redirect(url_for('user.Login'))
    
    else:
        con = None
        try:
            # Determine year to show
            selected_year = request.args.get('year')
            if not selected_year:
                selected_year = str(datetime.now().year)

            current_db_year = int(datetime.now().year)
            year_list = [str(y) for y in range(2024, current_db_year + 2)]

            con = get_db_connection()
            if not con:
                raise Exception("Cannot connect to database")
                
            cur = con.cursor()
            # Left join with yearly table to get class for specific year
            sql = """
            SELECT m.*, COALESCE(y.mem_class1, m.mem_class1) as mem_class1_yearly, y.mem_class1 as is_yearly_set
            FROM tb_member m
            LEFT JOIN tb_member_class_yearly y ON m.mem_fname = y.mem_fname AND y.mem_year = %s
            """
            cur.execute(sql, (selected_year,))
            member_datas = cur.fetchall()
            
            # Map mem_class1_yearly to mem_class1 for display compatibility if needed, 
            # or just use mem_class1 in template but we need to pass the effective one.
            # actually better to just pass the raw data and handle in template, 
            # but simply overwriting mem_class1 in the dictionary/row might be easiest for the template.
            # However, fetchall returns dictionaries (RealDictCursor usually? No, PyMySQL default is tuple unless DictCursor used).
            # Looking at previous code: result['count'] was accessed, so it's likely DictCursor.
            # Let's verify commonly used cursor. server.py uses DictCursor? 
            # In dashboard.py: result[0]['count'], so YES it is likely a DictCursor.
            
            # Let's manually double check if we can modify the result rows.
            # If they are dicts, we can.
            age_updates = []
            for row in member_datas:
                row['mem_class1'] = row['mem_class1_yearly']
                computed_age = calculate_age_from_birthdate(row.get('mem_birdthdate'))
                if computed_age is not None:
                    try:
                        current_age = int(row.get('mem_age') or -1)
                    except (ValueError, TypeError):
                        current_age = -1
                    if current_age != computed_age:
                        row['mem_age'] = computed_age
                        age_updates.append((computed_age, row['mem_id']))

            if age_updates:
                cur.executemany("UPDATE tb_member SET mem_age = %s WHERE mem_id = %s", age_updates)
                con.commit()

            # Enrich members with live season workouts, steps, health, Face/Body Studio & LINE/Google SSO status
            wo_map = {}
            try:
                cur.execute("""
                    SELECT LOWER(mem_user) AS u,
                           COUNT(DISTINCT DATE(wo_date)) AS days,
                           ROUND(COALESCE(SUM(wo_time), 0) / 60, 1) AS hrs,
                           ROUND(COALESCE(SUM(wo_distance), 0), 1) AS dist
                    FROM tb_workout_inputdata
                    WHERE YEAR(wo_date) = %s AND wo_checking = 1
                    GROUP BY LOWER(mem_user)
                """, (selected_year,))
                for r in (cur.fetchall() or []):
                    wo_map[r['u']] = r
            except Exception:
                pass

            steps_map = {}
            try:
                cur.execute("""
                    SELECT LOWER(mem_user) AS u,
                           MAX(CASE WHEN step_date = CURDATE() THEN steps ELSE 0 END) AS steps_today,
                           ROUND(AVG(steps), 0) AS steps_7d_avg
                    FROM tb_daily_steps
                    WHERE step_date >= DATE_SUB(CURDATE(), INTERVAL 6 DAY) AND steps > 0
                    GROUP BY LOWER(mem_user)
                """)
                for r in (cur.fetchall() or []):
                    steps_map[r['u']] = r
            except Exception:
                pass

            health_map = {}
            try:
                cur.execute("""
                    SELECT LOWER(t1.mem_fname) AS u, t1.weight
                    FROM tb_health_data t1
                    INNER JOIN (
                        SELECT LOWER(mem_fname) AS u, MAX(id) AS max_id
                        FROM tb_health_data
                        WHERE weight IS NOT NULL
                        GROUP BY LOWER(mem_fname)
                    ) t2 ON t1.id = t2.max_id
                """)
                for r in (cur.fetchall() or []):
                    health_map[r['u']] = r.get('weight')
            except Exception:
                pass

            studio_map = {}
            try:
                cur.execute("""
                    SELECT LOWER(mem_user) AS u, COUNT(*) AS cnt
                    FROM tb_face_daily
                    GROUP BY LOWER(mem_user)
                """)
                for r in (cur.fetchall() or []):
                    studio_map[r['u']] = int(r.get('cnt') or 0)
            except Exception:
                pass

            line_map = {}
            try:
                cur.execute("""
                    SELECT LOWER(mem_user) AS u, display_name, is_verified
                    FROM tb_line_member_links
                    WHERE mem_user IS NOT NULL AND mem_user != ''
                    ORDER BY is_verified DESC, updated_at DESC
                """)
                for r in (cur.fetchall() or []):
                    if r['u'] not in line_map:
                        line_map[r['u']] = r
            except Exception:
                pass

            kpi = {'total': len(member_datas), 'active': 0, 'inactive': 0, 'admins': 0, 'google': 0, 'line': 0, 'premiere': 0}
            for row in member_datas:
                u_low = str(row.get('mem_user') or '').strip().lower()
                fn_low = str(row.get('mem_fname') or '').strip().lower()
                w = wo_map.get(u_low) or {}
                st = steps_map.get(u_low) or steps_map.get(fn_low) or {}
                ln = line_map.get(u_low) or {}
                row['wo_days'] = int(w.get('days') or 0)
                row['wo_hrs'] = float(w.get('hrs') or 0)
                row['wo_dist'] = float(w.get('dist') or 0)
                row['steps_today'] = int(st.get('steps_today') or 0)
                row['steps_7d_avg'] = int(st.get('steps_7d_avg') or 0)
                row['latest_weight'] = health_map.get(u_low) or health_map.get(fn_low)
                row['studio_photos'] = studio_map.get(u_low, 0)
                row['google_linked'] = bool(str(row.get('oauth_provider') or '').lower() == 'google' and (row.get('oauth_uid') or '').strip())
                row['line_linked'] = bool(ln and int(ln.get('is_verified') or 0) == 1)
                row['line_display_name'] = (ln.get('display_name') or '').strip() if ln else ''

                if int(row.get('mem_status') or 0) == 1:
                    kpi['active'] += 1
                else:
                    kpi['inactive'] += 1
                if str(row.get('mem_class') or '').lower() == 'admin':
                    kpi['admins'] += 1
                if row['google_linked']:
                    kpi['google'] += 1
                if row['line_linked']:
                    kpi['line'] += 1
                if str(row.get('mem_class1') or '').lower() == 'premiere':
                    kpi['premiere'] += 1

            cur = con.cursor()
            sql = "SELECT * FROM tb_master_company"
            cur.execute(sql)
            company_list = cur.fetchall()

            return render_template('showdatamember.html',
                                   headername='จัดการสมาชิก (Member Hub)',
                                   datas=member_datas,
                                   company_list=company_list,
                                   year_list=year_list,
                                   selected_year=selected_year,
                                   kpi=kpi)
        except Exception as e:
            print(f"Error in Showdatamenber: {str(e)}")
            flash("เกิดข้อผิดพลาดในการโหลดข้อมูล")
            return redirect(url_for('user.Login'))
        finally:
            if con:
                close_db_connection(con)


@member.route("/editmember",methods = ["POST"])
def Editmember():
    if 'username' not in session or session.get('class') != 'admin':
        flash("ไม่มีสิทธิ์เข้าถึง")
        return redirect(url_for('user.Login'))
    if request.method == "POST":
        con = None
        try:
            id = request.form["id"]
            fname = request.form["fname"]
            lname = request.form["lname"]
            sex = request.form["sex"]
            bdate = request.form["bdate"]
            computed_age = calculate_age_from_birthdate(bdate)
            age = computed_age if computed_age is not None else request.form["age"]
            company = request.form["company"]
            email = request.form["email"]

            password = (request.form.get("mem_pass") or "").strip()

            mem_class = request.form["mem_class"]
            mem_class1 = request.form["mem_class1"]
            mem_status = request.form["mem_status"]
            
            selected_year = request.form.get("selected_year")
            if not selected_year or selected_year == 'None':
                 selected_year = str(datetime.now().year)

            con = get_db_connection()
            if not con:
                raise Exception("Cannot connect to database")
                
            cur = con.cursor()
            
            # Update main member details (only overwrite password when explicitly provided)
            if password:
                sql = "UPDATE tb_member set mem_fname = %s, mem_lname = %s, mem_sex = %s, mem_age = %s, mem_company = %s, mem_birdthdate = %s, mem_email = %s, mem_pass = %s, mem_class = %s, mem_status = %s WHERE mem_id = %s"
                cur.execute(sql,(fname,lname,sex,age,company,bdate,email,password,mem_class, mem_status, id))
            else:
                sql = "UPDATE tb_member set mem_fname = %s, mem_lname = %s, mem_sex = %s, mem_age = %s, mem_company = %s, mem_birdthdate = %s, mem_email = %s, mem_class = %s, mem_status = %s WHERE mem_id = %s"
                cur.execute(sql,(fname,lname,sex,age,company,bdate,email,mem_class, mem_status, id))
            
            # Update yearly class
            sql_yearly = """
            INSERT INTO tb_member_class_yearly (mem_fname, mem_year, mem_class1)
            VALUES (%s, %s, %s)
            ON DUPLICATE KEY UPDATE mem_class1 = VALUES(mem_class1)
            """
            cur.execute(sql_yearly, (fname, selected_year, mem_class1))
            
            # Also update the base table for current state consistency
            sql_base_class = "UPDATE tb_member SET mem_class1 = %s WHERE mem_id = %s"
            cur.execute(sql_base_class, (mem_class1, id))

            con.commit()

            try:
                from app.services.engagement_service import log_admin_action
                log_admin_action(
                    con,
                    session.get('username'),
                    'EDIT_MEMBER',
                    'tb_member',
                    id,
                    f"แก้ไขข้อมูลสมาชิก {fname} {lname} (สิทธิ์: {mem_class}, กลุ่มปี {selected_year}: {mem_class1}, สถานะ: {mem_status})",
                    meta={
                        'mem_id': id,
                        'name': f"{fname} {lname}".strip(),
                        'company': company,
                        'mem_class': mem_class,
                        'mem_class1': mem_class1,
                        'mem_status': mem_status,
                        'year': selected_year,
                        'password_changed': bool(password),
                    }
                )
            except Exception:
                pass

            flash(f"บันทึกข้อมูลสำเร็จ (ปี {selected_year})")
            return redirect(url_for('member.Showdatamenber', year=selected_year))
        except Exception as e:
            print(f"Error in Editmember: {str(e)}")
            flash("เกิดข้อผิดพลาดในการบันทึกข้อมูล")
            return redirect(url_for('member.Showdatamenber'))
        finally:
            if con:
                close_db_connection(con)
    
    return redirect(url_for('member.Showdatamenber'))

@member.route("/delmember", methods=["POST"])
def Delmember():
    if 'username' not in session or session.get('class') != 'admin':
        flash("ไม่มีสิทธิ์เข้าถึง")
        return redirect(url_for('user.Login'))
    if request.method == "POST":
        id = request.form["id"]

        con = None
        try:
            con = get_db_connection()
            if not con:
                raise Exception("Cannot connect to database")
                
            cur = con.cursor()
            cur.execute("SELECT mem_user, mem_fname, mem_lname FROM tb_member WHERE mem_id = %s", (id,))
            del_target = cur.fetchone() or {}
            sql_delete = "DELETE FROM tb_member WHERE mem_id = %s"
            cur.execute(sql_delete, (id,))
            con.commit()

            try:
                from app.services.engagement_service import log_admin_action
                target_label = f"{del_target.get('mem_fname', '')} {del_target.get('mem_lname', '')}".strip() or del_target.get('mem_user') or f"ID #{id}"
                log_admin_action(
                    con,
                    session.get('username'),
                    'DELETE_MEMBER',
                    'tb_member',
                    id,
                    f"ลบสมาชิก {target_label} (user: {del_target.get('mem_user') or '-'})",
                    severity='danger',
                    meta={'mem_id': id, 'mem_user': del_target.get('mem_user'), 'name': target_label}
                )
            except Exception:
                pass
    
            flash("บันทึกข้อมูล สำเร็จ")
            return redirect(url_for('member.Showdatamenber'))
        except Exception as e:
            print(f"Error in Delmember: {str(e)}")
            flash("เกิดข้อผิดพลาดในการลบข้อมูล")
            return redirect(url_for('member.Showdatamenber'))
        finally:
            if con:
                close_db_connection(con)
    
    return redirect(url_for('member.Showdatamenber'))

@member.route("/addmember", methods=["POST"])
def Addmember():
    if 'username' not in session or session.get('class') != 'admin':
        flash("ไม่มีสิทธิ์เข้าถึง")
        return redirect(url_for('user.Login'))
    if request.method == "POST":
        fname = request.form["fname"]
        lname = request.form["lname"]
        sex = request.form["sex"]
        bdate = request.form["bdate"]
        computed_age = calculate_age_from_birthdate(bdate)
        age = computed_age if computed_age is not None else request.form["age"]
        company = request.form["company"]
        email = request.form["email"]

        username = request.form["mem_user"]
        password = request.form["mem_pass"]

        mem_class = request.form["mem_class"]

        con = None
        try:
            con = get_db_connection()
            if not con:
                raise Exception("Cannot connect to database")
                
            cur = con.cursor()
            cur.execute("SELECT mem_id FROM tb_member WHERE mem_user = %s", (username,))
            if cur.fetchone():
                flash(f"Username '{username}' มีอยู่ในระบบแล้ว")
                return redirect(url_for('member.Showdatamenber'))

            sql_insert = "INSERT INTO tb_member (mem_fname, mem_lname, mem_sex, mem_age, mem_company, mem_birdthdate, mem_email, mem_user, mem_pass, mem_class, mem_status) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,'1')"
            cur.execute(sql_insert,(fname,lname,sex,age,company,bdate,email,username,password,mem_class))
            new_mem_id = cur.lastrowid
            con.commit()

            try:
                from app.services.engagement_service import log_admin_action
                log_admin_action(
                    con,
                    session.get('username'),
                    'CREATE_MEMBER',
                    'tb_member',
                    new_mem_id or username,
                    f"เพิ่มสมาชิกใหม่ {fname} {lname} (user: {username}, สิทธิ์: {mem_class}, บริษัท: {company})",
                    severity='success',
                    meta={'mem_id': new_mem_id, 'mem_user': username, 'name': f"{fname} {lname}".strip(), 'mem_class': mem_class, 'company': company}
                )
            except Exception:
                pass

            flash("บันทึกข้อมูล สำเร็จ")
            return redirect(url_for('member.Showdatamenber'))
        except Exception as e:
            print(f"Error in Addmember: {str(e)}")
            flash("เกิดข้อผิดพลาดในการเพิ่มข้อมูล")
            return redirect(url_for('member.Showdatamenber'))
        finally:
            if con:
                close_db_connection(con)

    return redirect(url_for('member.Showdatamenber'))


@member.route("/api_member/toggle_status", methods=["POST"])
def api_toggle_member_status():
    """1-click Active/Inactive toggle for Admin on /showmember."""
    if 'username' not in session or session.get('class') != 'admin':
        return jsonify({'status': 'error', 'message': 'Unauthorized'}), 403
    data = request.get_json(silent=True) or {}
    mem_id = data.get('mem_id')
    if not mem_id:
        return jsonify({'status': 'error', 'message': 'Missing mem_id'}), 400
    con = None
    try:
        con = get_db_connection()
        if not con:
            return jsonify({'status': 'error', 'message': 'Database unavailable'}), 503
        cur = con.cursor()
        cur.execute("SELECT mem_id, mem_user, mem_fname, mem_status FROM tb_member WHERE mem_id = %s LIMIT 1", (mem_id,))
        row = cur.fetchone()
        if not row:
            return jsonify({'status': 'error', 'message': 'ไม่พบสมาชิก'}), 404
        new_st = 0 if int(row.get('mem_status') or 0) == 1 else 1
        if new_st == 0 and str(row.get('mem_user') or '').strip().lower() == str(session.get('username') or '').strip().lower():
            return jsonify({'status': 'error', 'message': 'ไม่สามารถระงับบัญชีผู้ดูแลระบบของตนเองได้'}), 400
        cur.execute("UPDATE tb_member SET mem_status = %s WHERE mem_id = %s", (new_st, mem_id))
        con.commit()
        try:
            from app.services.engagement_service import log_admin_action
            log_admin_action(
                con, session.get('username'), 'EDIT_MEMBER', 'tb_member', str(mem_id),
                f"เปลี่ยนสถานะสมาชิก {row.get('mem_fname') or row.get('mem_user')} เป็น {'Active' if new_st == 1 else 'Inactive'}",
                severity='warning',
            )
        except Exception:
            pass
        return jsonify({'status': 'success', 'new_status': new_st})
    except Exception as e:
        print(f"Error in api_toggle_member_status: {e}")
        return jsonify({'status': 'error', 'message': 'ไม่สามารถเปลี่ยนสถานะสมาชิกได้'}), 500
    finally:
        if con:
            close_db_connection(con)


@member.route("/api_member/unlink_sso", methods=["POST"])
def api_unlink_member_sso():
    """1-click Admin unlink of Google SSO or LINE Bot verification for a member."""
    if 'username' not in session or session.get('class') != 'admin':
        return jsonify({'status': 'error', 'message': 'Unauthorized'}), 403
    data = request.get_json(silent=True) or {}
    mem_id = data.get('mem_id')
    provider = str(data.get('provider') or '').strip().lower()
    if not mem_id or provider not in ('google', 'line'):
        return jsonify({'status': 'error', 'message': 'Invalid parameters'}), 400
    con = None
    try:
        con = get_db_connection()
        if not con:
            return jsonify({'status': 'error', 'message': 'Database unavailable'}), 503
        cur = con.cursor()
        cur.execute("SELECT mem_id, mem_user, mem_fname FROM tb_member WHERE mem_id = %s LIMIT 1", (mem_id,))
        row = cur.fetchone()
        if not row:
            return jsonify({'status': 'error', 'message': 'ไม่พบสมาชิก'}), 404
        if provider == 'google':
            cur.execute("UPDATE tb_member SET oauth_provider = NULL, oauth_uid = NULL WHERE mem_id = %s", (mem_id,))
        else:
            cur.execute(
                "UPDATE tb_line_member_links SET mem_user = NULL, is_verified = 0, verified_at = NULL, linked_by = 'unlinked' WHERE LOWER(mem_user) = LOWER(%s)",
                (row['mem_user'],)
            )
        con.commit()
        try:
            from app.services.engagement_service import log_admin_action
            log_admin_action(
                con, session.get('username'), 'EDIT_MEMBER', 'tb_member', str(mem_id),
                f"ยกเลิกการเชื่อมต่อ {provider.upper()} ของสมาชิก {row.get('mem_fname') or row.get('mem_user')}",
                severity='warning',
            )
        except Exception:
            pass
        return jsonify({'status': 'success', 'message': f'ยกเลิกการเชื่อมต่อ {provider.upper()} เรียบร้อยแล้ว'})
    except Exception as e:
        print(f"Error in api_unlink_member_sso: {e}")
        return jsonify({'status': 'error', 'message': 'ไม่สามารถยกเลิกการเชื่อมต่อได้'}), 500
    finally:
        if con:
            close_db_connection(con)