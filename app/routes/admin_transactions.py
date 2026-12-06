import csv
import io
import logging
from datetime import datetime
from flask import Blueprint, render_template, request, jsonify, session, redirect, url_for, Response
from server import get_db_connection, close_db_connection

logger = logging.getLogger(__name__)

admin_tx_bp = Blueprint('admin_tx', __name__)


def _build_tx_where(q="", member="ALL", status="ALL", date_from="", date_to="", year="ALL", dup_only=False):
    clauses = ["1=1"]
    params = []

    q_clean = (q or "").strip()
    if q_clean:
        like = f"%{q_clean}%"
        clauses.append(
            "(CAST(w.id AS CHAR) LIKE %s OR w.mem_user LIKE %s OR COALESCE(w.wo_fname, '') LIKE %s "
            "OR COALESCE(m.mem_fname, '') LIKE %s OR COALESCE(w.wo_comment, '') LIKE %s)"
        )
        params.extend([like] * 5)

    mem_clean = (member or "ALL").strip()
    if mem_clean and mem_clean.upper() != "ALL":
        clauses.append("LOWER(w.mem_user) = LOWER(%s)")
        params.append(mem_clean)

    st_clean = str(status or "ALL").strip()
    if st_clean in ("0", "1", "2"):
        clauses.append("w.wo_checking = %s")
        params.append(int(st_clean))

    yr_clean = str(year or "ALL").strip()
    if yr_clean.isdigit() and len(yr_clean) == 4:
        clauses.append("YEAR(w.wo_date) = %s")
        params.append(int(yr_clean))

    df = (date_from or "").strip()[:10]
    if df and len(df) == 10:
        clauses.append("DATE(w.wo_date) >= %s")
        params.append(df)

    dt = (date_to or "").strip()[:10]
    if dt and len(dt) == 10:
        clauses.append("DATE(w.wo_date) <= %s")
        params.append(dt)

    if dup_only:
        clauses.append("COALESCE(dup.day_cnt, 1) > 1")

    return " AND ".join(clauses), params


def _query_transactions(con, page=1, per_page=25, q="", member="ALL", status="ALL", date_from="", date_to="", year="ALL", dup_only=False, max_per_page=100):
    page = max(1, int(page or 1))
    per_page = min(max_per_page, max(10, int(per_page or 25)))
    where_sql, params = _build_tx_where(q, member, status, date_from, date_to, year, dup_only)

    dup_join = """
        LEFT JOIN (
            SELECT LOWER(mem_user) AS u_key, DATE(wo_date) AS d_key, COUNT(*) AS day_cnt, MIN(id) AS first_id
            FROM tb_workout_inputdata
            WHERE wo_date IS NOT NULL
            GROUP BY LOWER(mem_user), DATE(wo_date)
        ) dup ON LOWER(w.mem_user) = dup.u_key AND DATE(w.wo_date) = dup.d_key
    """

    with con.cursor() as cur:
        # Global KPI summary
        cur.execute("""
            SELECT
                COUNT(*) AS total_all,
                SUM(CASE WHEN wo_checking = 1 THEN 1 ELSE 0 END) AS approved_cnt,
                SUM(CASE WHEN wo_checking = 0 THEN 1 ELSE 0 END) AS pending_cnt,
                SUM(CASE WHEN wo_checking = 2 THEN 1 ELSE 0 END) AS rejected_cnt
            FROM tb_workout_inputdata
        """)
        kpi_row = cur.fetchone() or {}

        cur.execute("""
            SELECT COUNT(*) AS dup_groups, COALESCE(SUM(cnt - 1), 0) AS extra_dups, COALESCE(SUM(cnt), 0) AS dup_rows
            FROM (
                SELECT LOWER(mem_user) AS u_key, DATE(wo_date) AS d_key, COUNT(*) AS cnt
                FROM tb_workout_inputdata
                WHERE wo_date IS NOT NULL
                GROUP BY LOWER(mem_user), DATE(wo_date)
                HAVING COUNT(*) > 1
            ) t
        """)
        dup_kpi = cur.fetchone() or {}

        stats = {
            'total_all': int(kpi_row.get('total_all') or 0),
            'approved_cnt': int(kpi_row.get('approved_cnt') or 0),
            'pending_cnt': int(kpi_row.get('pending_cnt') or 0),
            'rejected_cnt': int(kpi_row.get('rejected_cnt') or 0),
            'dup_groups': int(dup_kpi.get('dup_groups') or 0),
            'extra_dups': int(dup_kpi.get('extra_dups') or 0),
            'dup_rows': int(dup_kpi.get('dup_rows') or 0),
        }

        # Filtered total
        cur.execute(
            f"""
            SELECT COUNT(*) AS cnt
            FROM tb_workout_inputdata w
            LEFT JOIN tb_member m ON LOWER(w.mem_user) = LOWER(m.mem_user)
            {dup_join}
            WHERE {where_sql}
            """,
            params,
        )
        total = int((cur.fetchone() or {}).get('cnt') or 0)
        total_pages = max(1, (total + per_page - 1) // per_page)
        if page > total_pages:
            page = total_pages
        offset = (page - 1) * per_page

        order_sql = "DATE(w.wo_date) DESC, LOWER(w.mem_user) ASC, w.id ASC" if dup_only else "w.wo_date DESC, w.id DESC"
        cur.execute(
            f"""
            SELECT w.id, w.mem_user, COALESCE(NULLIF(m.mem_fname, ''), w.wo_fname, w.mem_user) AS display_name,
                   COALESCE(m.mem_pic, '') AS mem_pic,
                   w.wo_date, w.wo_time, w.wo_distance, w.wo_checking, w.wo_comment, w.wo_pic,
                   w.wo_approvedby, w.wo_datetimestamp,
                   COALESCE(dup.day_cnt, 1) AS day_cnt,
                   COALESCE(dup.first_id, w.id) AS first_day_id
            FROM tb_workout_inputdata w
            LEFT JOIN tb_member m ON LOWER(w.mem_user) = LOWER(m.mem_user)
            {dup_join}
            WHERE {where_sql}
            ORDER BY {order_sql}
            LIMIT %s OFFSET %s
            """,
            params + [per_page, offset],
        )
        rows = cur.fetchall() or []

        items = []
        for r in rows:
            d_val = r.get('wo_date')
            d_str = d_val.strftime('%Y-%m-%d') if hasattr(d_val, 'strftime') else str(d_val or '')[:10]
            ts_val = r.get('wo_datetimestamp')
            ts_str = ts_val.strftime('%d/%m/%Y %H:%M') if hasattr(ts_val, 'strftime') else str(ts_val or '')
            pic_raw = (r.get('wo_pic') or '').strip()
            if pic_raw and not pic_raw.startswith('http') and not pic_raw.startswith('/'):
                pic_url = '/' + pic_raw.lstrip('/')
            else:
                pic_url = pic_raw
            mpic_raw = (r.get('mem_pic') or '').strip()
            mem_pic_url = (mpic_raw if mpic_raw.startswith(('http://', 'https://', '/')) else '/' + mpic_raw.lstrip('/')) if mpic_raw else ''
            day_cnt = int(r.get('day_cnt') or 1)
            is_extra_dup = (day_cnt > 1 and int(r['id']) != int(r.get('first_day_id') or r['id']))
            items.append({
                'id': int(r['id']),
                'mem_user': r.get('mem_user') or '',
                'display_name': r.get('display_name') or r.get('mem_user') or '',
                'mem_pic': mem_pic_url,
                'wo_date': d_str,
                'wo_time': round(float(r.get('wo_time') or 0), 1),
                'wo_distance': round(float(r.get('wo_distance') or 0), 2),
                'wo_checking': int(r.get('wo_checking') or 0),
                'wo_comment': r.get('wo_comment') or '',
                'wo_pic': pic_url,
                'wo_approvedby': r.get('wo_approvedby') or '',
                'created_str': ts_str,
                'day_cnt': day_cnt,
                'is_dup': day_cnt > 1,
                'is_extra_dup': is_extra_dup,
            })

    return {
        'items': items,
        'total': total,
        'page': page,
        'per_page': per_page,
        'total_pages': total_pages,
        'stats': stats,
    }


@admin_tx_bp.route('/admin/transactions', methods=['GET'])
def admin_transactions_view():
    if 'username' not in session or session.get('class') != 'admin':
        return redirect(url_for('user.Login'))

    con = None
    try:
        con = get_db_connection()
        if not con:
            raise Exception("Database unavailable")
        data = _query_transactions(con, page=1, per_page=25)
        with con.cursor() as cur:
            cur.execute("SELECT mem_user, mem_fname, mem_lname FROM tb_member ORDER BY mem_fname ASC")
            members = cur.fetchall() or []
            cur.execute("SELECT DISTINCT YEAR(wo_date) AS y FROM tb_workout_inputdata WHERE wo_date IS NOT NULL ORDER BY y DESC")
            years = [int(r['y']) for r in (cur.fetchall() or []) if r.get('y')]
        return render_template(
            'admin/transactions.html',
            headername='จัดการ Transaction ทั้งหมด',
            initial_data=data,
            stats=data['stats'],
            members=members,
            years=years,
        )
    except Exception as e:
        logger.error(f"admin_transactions_view error: {e}")
        return redirect(url_for('dashboard.Dashboarddata'))
    finally:
        if con:
            close_db_connection(con)


@admin_tx_bp.route('/api_flask/admin/transactions', methods=['GET'])
def api_admin_transactions_list():
    if 'username' not in session or session.get('class') != 'admin':
        return jsonify({'status': 'error', 'message': 'Unauthorized'}), 403
    con = None
    try:
        con = get_db_connection()
        if not con:
            return jsonify({'status': 'error', 'message': 'DB unavailable'}), 500
        dup_only = request.args.get('dup_only', '0') in ('1', 'true', 'yes')
        data = _query_transactions(
            con,
            page=request.args.get('page', 1, type=int),
            per_page=request.args.get('per_page', 25, type=int),
            q=request.args.get('q', ''),
            member=request.args.get('member', 'ALL'),
            status=request.args.get('status', 'ALL'),
            date_from=request.args.get('date_from', ''),
            date_to=request.args.get('date_to', ''),
            year=request.args.get('year', 'ALL'),
            dup_only=dup_only,
        )
        return jsonify({'status': 'success', **data})
    except Exception as e:
        logger.error(f"api_admin_transactions_list error: {e}")
        return jsonify({'status': 'error', 'message': 'โหลดข้อมูลไม่สำเร็จ'}), 500
    finally:
        if con:
            close_db_connection(con)


@admin_tx_bp.route('/api_flask/admin/transactions/<int:tx_id>', methods=['POST'])
def api_admin_transaction_update(tx_id):
    if 'username' not in session or session.get('class') != 'admin':
        return jsonify({'status': 'error', 'message': 'Unauthorized'}), 403
    data = request.get_json(silent=True) or {}
    wo_date = str(data.get('wo_date') or '').strip()[:10]
    try:
        wo_time = round(max(0.0, float(data.get('wo_time') or 0)), 1)
    except (ValueError, TypeError):
        return jsonify({'status': 'error', 'message': 'เวลาไม่ถูกต้อง'}), 400
    try:
        wo_distance = round(max(0.0, float(data.get('wo_distance') or 0)), 2)
    except (ValueError, TypeError):
        return jsonify({'status': 'error', 'message': 'ระยะทางไม่ถูกต้อง'}), 400
    try:
        wo_checking = int(data.get('wo_checking'))
        if wo_checking not in (0, 1, 2):
            raise ValueError()
    except (ValueError, TypeError):
        return jsonify({'status': 'error', 'message': 'สถานะไม่ถูกต้อง'}), 400
    wo_comment = str(data.get('wo_comment') or '').strip()[:500]
    if not wo_date or len(wo_date) != 10:
        return jsonify({'status': 'error', 'message': 'กรุณาระบุวันที่ (YYYY-MM-DD)'}), 400

    con = None
    try:
        con = get_db_connection()
        if not con:
            return jsonify({'status': 'error', 'message': 'Database unavailable'}), 503
        with con.cursor() as cur:
            cur.execute("SELECT mem_user, wo_date, wo_time, wo_distance, wo_checking FROM tb_workout_inputdata WHERE id = %s LIMIT 1", (tx_id,))
            old = cur.fetchone()
            if not old:
                return jsonify({'status': 'error', 'message': 'ไม่พบ Transaction นี้'}), 404
            cur.execute("""
                UPDATE tb_workout_inputdata
                SET wo_date = %s, wo_time = %s, wo_distance = %s, wo_checking = %s,
                    wo_comment = %s, wo_approvedby = %s
                WHERE id = %s
            """, (wo_date, wo_time, wo_distance, wo_checking, wo_comment, session.get('username'), tx_id))
        con.commit()
        try:
            from app.routes.dashboard import invalidate_dashboard_cache
            invalidate_dashboard_cache()
        except Exception:
            pass

        try:
            from app.services.engagement_service import log_admin_action
            log_admin_action(
                con,
                session.get('username'),
                'EDIT_TRANSACTION',
                'tb_workout_inputdata',
                tx_id,
                f"แก้ไข Transaction #{tx_id} ของ {old.get('mem_user')} ({wo_date} • {wo_time} น. • {wo_distance} กม. • สถานะ {wo_checking})",
                severity='warning',
                meta={'tx_id': tx_id, 'mem_user': old.get('mem_user'), 'wo_date': wo_date, 'wo_time': wo_time, 'wo_distance': wo_distance, 'wo_checking': wo_checking},
            )
        except Exception:
            pass
        return jsonify({'status': 'success', 'message': f'บันทึกการแก้ไข #{tx_id} เรียบร้อยแล้ว'})
    except Exception as e:
        logger.error(f"api_admin_transaction_update error: {e}")
        return jsonify({'status': 'error', 'message': 'แก้ไขข้อมูลไม่สำเร็จ'}), 500
    finally:
        if con:
            close_db_connection(con)


@admin_tx_bp.route('/api_flask/admin/transactions/bulk', methods=['POST'])
def api_admin_transactions_bulk():
    """Bulk delete, approve, or reject multiple transactions at once."""
    if 'username' not in session or session.get('class') != 'admin':
        return jsonify({'status': 'error', 'message': 'Unauthorized'}), 403
    data = request.get_json(silent=True) or {}
    action = str(data.get('action') or '').strip().lower()
    raw_ids = data.get('ids') or []
    ids = sorted({int(x) for x in raw_ids if str(x).isdigit()})
    if not ids:
        return jsonify({'status': 'error', 'message': 'กรุณาเลือกอย่างน้อย 1 รายการ'}), 400
    if action not in ('delete', 'approve', 'reject', 'pending'):
        return jsonify({'status': 'error', 'message': 'Invalid bulk action'}), 400
    if len(ids) > 200:
        return jsonify({'status': 'error', 'message': 'เลือกได้สูงสุดครั้งละ 200 รายการ'}), 400

    con = None
    try:
        con = get_db_connection()
        if not con:
            return jsonify({'status': 'error', 'message': 'Database unavailable'}), 503
        placeholders = ','.join(['%s'] * len(ids))
        with con.cursor() as cur:
            if action == 'delete':
                cur.execute(f"DELETE FROM tb_workout_inputdata WHERE id IN ({placeholders})", ids)
                affected = cur.rowcount
                act_type = 'BULK_DELETE_TRANSACTION'
                sev = 'danger'
                msg = f"ลบ {affected} รายการเรียบร้อยแล้ว"
            else:
                st_map = {'approve': 1, 'reject': 2, 'pending': 0}
                st_val = st_map[action]
                cur.execute(
                    f"UPDATE tb_workout_inputdata SET wo_checking = %s, wo_approvedby = %s WHERE id IN ({placeholders})",
                    [st_val, session.get('username')] + ids,
                )
                affected = cur.rowcount
                act_type = f'BULK_{action.upper()}_TRANSACTION'
                sev = 'success' if action == 'approve' else 'warning'
                msg = f"อัปเดตสถานะ {affected} รายการเรียบร้อยแล้ว"
        con.commit()
        try:
            from app.routes.dashboard import invalidate_dashboard_cache
            invalidate_dashboard_cache()
        except Exception:
            pass

        try:
            from app.services.engagement_service import log_admin_action
            log_admin_action(
                con,
                session.get('username'),
                act_type,
                'tb_workout_inputdata',
                f"{len(ids)} items",
                f"{msg} (IDs: {', '.join(str(i) for i in ids[:15])}{'...' if len(ids) > 15 else ''})",
                severity=sev,
                meta={'action': action, 'count': affected, 'ids': ids[:50]},
            )
        except Exception:
            pass

        return jsonify({'status': 'success', 'affected': affected, 'message': msg})
    except Exception as e:
        logger.error(f"api_admin_transactions_bulk error: {e}")
        return jsonify({'status': 'error', 'message': 'ดำเนินการแบบกลุ่มไม่สำเร็จ'}), 500
    finally:
        if con:
            close_db_connection(con)


@admin_tx_bp.route('/admin/transactions/export_csv', methods=['GET'])
def admin_transactions_export_csv():
    if 'username' not in session or session.get('class') != 'admin':
        return redirect(url_for('user.Login'))
    con = None
    try:
        con = get_db_connection()
        if not con:
            return Response("Database unavailable", status=503)
        dup_only = request.args.get('dup_only', '0') in ('1', 'true', 'yes')
        data = _query_transactions(
            con,
            page=1,
            per_page=5000,
            max_per_page=5000,
            q=request.args.get('q', ''),
            member=request.args.get('member', 'ALL'),
            status=request.args.get('status', 'ALL'),
            date_from=request.args.get('date_from', ''),
            date_to=request.args.get('date_to', ''),
            year=request.args.get('year', 'ALL'),
            dup_only=dup_only,
        )
        buf = io.StringIO()
        buf.write('\ufeff')
        writer = csv.writer(buf)
        writer.writerow(['ID', 'Username', 'ชื่อสมาชิก', 'วันที่ออกกำลังกาย', 'เวลา (นาที)', 'ระยะทาง (กม.)', 'สถานะ', 'จำนวนรายการในวันนั้น', 'รายละเอียด', 'ผู้อนุมัติ', 'เวลาที่บันทึก'])
        st_lbl = {1: 'อนุมัติ', 0: 'รอตรวจ', 2: 'ไม่อนุมัติ'}
        for it in data['items']:
            writer.writerow([
                it['id'], it['mem_user'], it['display_name'], it['wo_date'],
                it['wo_time'], it['wo_distance'], st_lbl.get(it['wo_checking'], it['wo_checking']),
                it['day_cnt'], it['wo_comment'], it['wo_approvedby'], it['created_str'],
            ])
        fname = f"dreamteam_transactions_{datetime.now().strftime('%Y%m%d_%H%M')}.csv"
        return Response(
            buf.getvalue(),
            mimetype='text/csv; charset=utf-8',
            headers={'Content-Disposition': f'attachment; filename="{fname}"'},
        )
    finally:
        if con:
            close_db_connection(con)
