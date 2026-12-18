from flask import Blueprint, render_template ,request, redirect, url_for, session, jsonify, flash, make_response,send_file, current_app
import os
import shutil
import base64
import tempfile
import zipfile
import pymysql
from config import *
import pdfkit
from datetime import datetime, timedelta
from server import get_db_connection, close_db_connection, HOST, USER, PASS, DATABASE
from pdf2image import convert_from_bytes

report = Blueprint('report',__name__)

def date_now_convert():
        global date_now_convert1, date_now1
        date_now = datetime.now() - timedelta(days=1)
        date_now_convert1 = datetime.strftime(date_now, '%Y')
        #date_now1 = datetime.strftime(datetime.now(), '%Y-%m-%d')
        date_now1 = datetime.strftime(datetime.now(), '%Y-%m-%d %H:%M:%S')

# Local get_db_connection removed, using server.get_db_connection




def _get_pdfkit_config():
    """Resolve wkhtmltopdf cross-platform (Linux /usr/bin/wkhtmltopdf or Windows Program Files)."""
    candidates = [
        shutil.which('wkhtmltopdf'),
        '/usr/local/bin/wkhtmltopdf',
        '/usr/bin/wkhtmltopdf',
        r"C:\Program Files\wkhtmltopdf\bin\wkhtmltopdf.exe",
        r"C:\Program Files (x86)\wkhtmltopdf\bin\wkhtmltopdf.exe",
    ]
    for p in candidates:
        if p and os.path.exists(p):
            return pdfkit.configuration(wkhtmltopdf=p)
    raise FileNotFoundError("wkhtmltopdf binary not found on system")


def _get_poppler_path():
    """Return poppler bin directory on Windows if present; None on Linux (uses system pdftoppm)."""
    win_poppler = r"C:\poppler\Library\bin"
    return win_poppler if os.path.isdir(win_poppler) else None


#การทำ Report แปลงจาก html to pdf โดยใช้โปรแกรม wkhtmltopdf ไป download และ install ด้วย
@report.route("/report_showdatamember", methods=['POST'])
def Report_showdatamember():
    if 'username' not in session or session.get('class') != 'admin':
        flash("ไม่มีสิทธิ์เข้าถึง")
        return redirect(url_for('user.Login'))
    config = _get_pdfkit_config()
    if request.method == "POST":

        con = None
        try:
            con = get_db_connection()
            if not con:
                raise Exception("Cannot connect to database")
                
            cur = con.cursor()
            sql = "SELECT * FROM tb_member"
            cur.execute(sql)
            datas = cur.fetchall()

            #return render_template('report/report_showdatamember.html', headername = 'แสดงข้อมูลสมาชิก', datas=datas)

            render = render_template('report/report_showdatamember.html',datas=datas , headername = 'รายงานรายชื่อ')
                
            options = {
                'page-size': 'A4',
                'margin-top': '2mm',
                'margin-right': '2mm',
                'margin-bottom': '2mm',
                'margin-left': '2mm',
                'encoding': "UTF-8",
                 "enable-local-file-access": ""
            }
            pdf = pdfkit.from_string(render,False,configuration=config, options=options)

            response = make_response(pdf)
            response.headers['Content-Type'] = 'application/pdf'
            response.headers['Content-Disposition'] = 'inline; filename=myreport.pdf'

            return response
        except Exception as e:
            print(f"Error in Report_showdatamember: {str(e)}")
            flash("เกิดข้อผิดพลาดในการสร้างรายงาน")
            return redirect(url_for('member.Showdatamenber'))
        finally:
            close_db_connection(con)
    

def _build_activity_report_context(cur, year_report):
    """Build shared context data and SVG charts for activity PDF/PNG reports."""
    try:
        year_int = int(year_report)
    except (ValueError, TypeError):
        year_int = datetime.now().year
    year_str = str(year_int)
    next_year_start = f"{year_int + 1}-01-01"

    # 1. Fetch operating days from settings first
    cur.execute("SELECT set_dayoperation FROM tb_setting LIMIT 1")
    setting_row = cur.fetchone()
    data_dayoperation = int(setting_row['set_dayoperation']) if setting_row and setting_row.get('set_dayoperation') else 350
    if data_dayoperation <= 0:
        data_dayoperation = 350

    # 2. Individual Performance Summary (strictly max 1 point per calendar day)
    sql_perf = """
        SELECT
            ROW_NUMBER() OVER (ORDER BY COUNT(DISTINCT DATE(wo_date)) DESC) AS row_num,
            wo_fname,
            SUM(COALESCE(wo_distance, 0)) AS raw_distance,
            SUM(COALESCE(wo_time, 0)) AS raw_time,
            FORMAT(SUM(COALESCE(wo_distance, 0)), 2) AS total_distance,
            FORMAT(SUM(COALESCE(wo_time, 0)), 2) AS total_time,
            COUNT(DISTINCT DATE(wo_date)) AS date_count,
            FORMAT((COUNT(DISTINCT DATE(wo_date)) / %s) * 100, 2) AS percent,
            ROUND((COUNT(DISTINCT DATE(wo_date)) / GREATEST(DATEDIFF(LEAST(DATE_ADD(NOW(), INTERVAL 1 DAY), DATE(%s)), MIN(wo_date)), 1)) * 100, 2) AS percent_realtime
        FROM tb_workout_inputdata
        WHERE wo_checking = 1 AND YEAR(wo_date) = %s
        GROUP BY wo_fname
        ORDER BY date_count DESC
    """
    cur.execute(sql_perf, (data_dayoperation, next_year_start, year_str))
    datas = cur.fetchall()

    # 3. Monthly Activity Breakdown (strictly max 1 point per calendar day)
    sql_monthly = """
        SELECT
            wo_fname AS member,
            COUNT(DISTINCT CASE WHEN MONTH(wo_date)=1 THEN DATE(wo_date) END) AS `Jan`,
            COUNT(DISTINCT CASE WHEN MONTH(wo_date)=2 THEN DATE(wo_date) END) AS `Feb`,
            COUNT(DISTINCT CASE WHEN MONTH(wo_date)=3 THEN DATE(wo_date) END) AS `Mar`,
            COUNT(DISTINCT CASE WHEN MONTH(wo_date)=4 THEN DATE(wo_date) END) AS `Apr`,
            COUNT(DISTINCT CASE WHEN MONTH(wo_date)=5 THEN DATE(wo_date) END) AS `May`,
            COUNT(DISTINCT CASE WHEN MONTH(wo_date)=6 THEN DATE(wo_date) END) AS `Jun`,
            COUNT(DISTINCT CASE WHEN MONTH(wo_date)=7 THEN DATE(wo_date) END) AS `Jul`,
            COUNT(DISTINCT CASE WHEN MONTH(wo_date)=8 THEN DATE(wo_date) END) AS `Aug`,
            COUNT(DISTINCT CASE WHEN MONTH(wo_date)=9 THEN DATE(wo_date) END) AS `Sep`,
            COUNT(DISTINCT CASE WHEN MONTH(wo_date)=10 THEN DATE(wo_date) END) AS `Oct`,
            COUNT(DISTINCT CASE WHEN MONTH(wo_date)=11 THEN DATE(wo_date) END) AS `Nov`,
            COUNT(DISTINCT CASE WHEN MONTH(wo_date)=12 THEN DATE(wo_date) END) AS `Dec`,
            COUNT(DISTINCT DATE(wo_date)) AS `Total`,
            ROUND((COUNT(DISTINCT DATE(wo_date)) / GREATEST(DATEDIFF(LEAST(DATE_ADD(NOW(), INTERVAL 1 DAY), DATE(%s)), MIN(wo_date)), 1)) * 100, 2) AS percent_realtime
        FROM tb_workout_inputdata
        WHERE YEAR(wo_date) = %s AND wo_checking = 1
        GROUP BY wo_fname
        ORDER BY Total DESC
    """
    cur.execute(sql_monthly, (next_year_start, year_str))
    datas_monthly_count = cur.fetchall()

    # 4. Executive Summary KPI Stats & Deep Analytics
    total_members = len(datas)
    pass_count = sum(1 for r in datas if float(r.get('percent_realtime') or 0) >= 80)
    below_count = total_members - pass_count
    total_days = sum(int(r.get('date_count') or 0) for r in datas)
    total_dist = sum(float(r.get('raw_distance') or 0) for r in datas)
    total_time_min = sum(float(r.get('raw_time') or 0) for r in datas)
    avg_realtime = round(sum(float(r.get('percent_realtime') or 0) for r in datas) / total_members, 1) if total_members > 0 else 0.0
    pass_rate_pct = round((pass_count / total_members) * 100, 1) if total_members > 0 else 0.0
    avg_mins_per_session = round(total_time_min / total_days, 1) if total_days > 0 else 0.0
    total_est_kcal = int(round(total_time_min * 8.5))

    # Enrich each member row with avg mins/day, est kcal, and tier
    tier_counts = {'elite': 0, 'ontrack': 0, 'watchlist': 0, 'atrisk': 0}
    for r in datas:
        dc = max(1, int(r.get('date_count') or 0))
        rt_v = float(r.get('percent_realtime') or 0)
        tm_v = float(r.get('raw_time') or 0)
        r['avg_mins'] = round(tm_v / dc, 1) if int(r.get('date_count') or 0) > 0 else 0.0
        r['est_kcal'] = f"{int(round(tm_v * 8.5)):,}"
        if rt_v >= 90:
            r['tier'] = 'Elite'
            tier_counts['elite'] += 1
        elif rt_v >= 80:
            r['tier'] = 'On Track'
            tier_counts['ontrack'] += 1
        elif rt_v >= 60:
            r['tier'] = 'Watchlist'
            tier_counts['watchlist'] += 1
        else:
            r['tier'] = 'At Risk'
            tier_counts['atrisk'] += 1

    tier_breakdown = [
        {'key': 'elite', 'label': 'Elite (≥ 90%)', 'count': tier_counts['elite'], 'pct': round((tier_counts['elite'] / max(1, total_members)) * 100, 1), 'color': '#0f2942'},
        {'key': 'ontrack', 'label': 'On Track (80–89%)', 'count': tier_counts['ontrack'], 'pct': round((tier_counts['ontrack'] / max(1, total_members)) * 100, 1), 'color': '#166534'},
        {'key': 'watchlist', 'label': 'Watchlist (60–79%)', 'count': tier_counts['watchlist'], 'pct': round((tier_counts['watchlist'] / max(1, total_members)) * 100, 1), 'color': '#92400e'},
        {'key': 'atrisk', 'label': 'Needs Attention (< 60%)', 'count': tier_counts['atrisk'], 'pct': round((tier_counts['atrisk'] / max(1, total_members)) * 100, 1), 'color': '#991b1b'},
    ]

    # Monthly team totals & peak month
    month_keys = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']
    month_th = ['ม.ค.', 'ก.พ.', 'มี.ค.', 'เม.ย.', 'พ.ค.', 'มิ.ย.', 'ก.ค.', 'ส.ค.', 'ก.ย.', 'ต.ค.', 'พ.ย.', 'ธ.ค.']
    monthly_totals = [sum(int(r.get(mk) or 0) for r in datas_monthly_count) for mk in month_keys]
    peak_m_idx = max(range(12), key=lambda i: monthly_totals[i]) if any(monthly_totals) else 0
    peak_month_label = f"{month_th[peak_m_idx]} {year_str}" if any(monthly_totals) else "-"
    peak_month_val = monthly_totals[peak_m_idx] if any(monthly_totals) else 0

    # Editorial Vector SVG: Monthly Team Momentum Column Chart
    def _build_monthly_momentum_svg(vals, width=420, height=138):
        max_v = max(vals) if any(vals) else 1
        pad_l, pad_r, pad_t, pad_b = 26, 10, 18, 24
        plot_w = width - pad_l - pad_r
        plot_h = height - pad_t - pad_b
        step = plot_w / 12.0
        bar_w = step * 0.56
        grid = ""
        for g in range(4):
            gy = pad_t + plot_h - (g / 3.0) * plot_h
            gv = int(round((g / 3.0) * max_v))
            grid += f'<line x1="{pad_l}" y1="{gy:.1f}" x2="{width - pad_r}" y2="{gy:.1f}" stroke="#e2e8f0" stroke-width="0.8" stroke-dasharray="3,3"/>'
            grid += f'<text x="{pad_l - 4}" y="{gy + 3:.1f}" font-family="Sarabun, Prompt, sans-serif" font-size="8" fill="#64748b" text-anchor="end">{gv}</text>'
        bars = ""
        for idx, v in enumerate(vals):
            bx = pad_l + idx * step + (step - bar_w) / 2.0
            bh = (v / float(max_v)) * plot_h if max_v > 0 else 0
            by = pad_t + plot_h - bh
            fill = "#0f2942" if (v == max_v and v > 0) else ("#335c81" if v > 0 else "#e2e8f0")
            bars += f'<rect x="{bx:.1f}" y="{by:.1f}" width="{bar_w:.1f}" height="{max(1.5, bh):.1f}" rx="2" fill="{fill}"/>'
            if v > 0:
                bars += f'<text x="{bx + bar_w/2:.1f}" y="{by - 4:.1f}" font-family="Sarabun, Prompt, sans-serif" font-size="8" font-weight="700" fill="#0f172a" text-anchor="middle">{v}</text>'
            bars += f'<text x="{bx + bar_w/2:.1f}" y="{height - 6}" font-family="Sarabun, Prompt, sans-serif" font-size="8" fill="#475569" text-anchor="middle">{month_th[idx]}</text>'
        return f'<svg width="100%" height="{height}" viewBox="0 0 {width} {height}">{grid}{bars}</svg>'

    svg_monthly_momentum = _build_monthly_momentum_svg(monthly_totals)

    # Weekday Training Distribution (Mon=0 .. Sun=6)
    weekday_counts = [0] * 7
    try:
        cur.execute("""
            SELECT WEEKDAY(wo_date) AS wd, COUNT(*) AS cnt
            FROM tb_workout_inputdata
            WHERE wo_checking = 1 AND YEAR(wo_date) = %s
            GROUP BY WEEKDAY(wo_date)
        """, (year_str,))
        for wr in (cur.fetchall() or []):
            if wr.get('wd') is not None and 0 <= int(wr['wd']) <= 6:
                weekday_counts[int(wr['wd'])] = int(wr.get('cnt') or 0)
    except Exception:
        pass
    wd_names = ['จันทร์', 'อังคาร', 'พุธ', 'พฤหัสฯ', 'ศุกร์', 'เสาร์', 'อาทิตย์']
    top_wd_idx = max(range(7), key=lambda i: weekday_counts[i]) if any(weekday_counts) else 0
    top_weekday_label = wd_names[top_wd_idx] if any(weekday_counts) else "-"

    def _build_weekday_svg(vals, width=290, height=138):
        max_v = max(vals) if any(vals) else 1
        row_h = height / 7.0
        out = ""
        for idx, v in enumerate(vals):
            y = idx * row_h + 4
            bw = (v / float(max_v)) * (width - 96) if max_v > 0 else 0
            fill = "#0f2942" if (v == max_v and v > 0) else "#64748b"
            out += f'<text x="48" y="{y + 10:.1f}" font-family="Sarabun, Prompt, sans-serif" font-size="9" fill="#334155" text-anchor="end">{wd_names[idx]}</text>'
            out += f'<rect x="56" y="{y + 2:.1f}" width="{width - 96}" height="9" rx="2" fill="#f1f5f9"/>'
            if bw > 0:
                out += f'<rect x="56" y="{y + 2:.1f}" width="{max(3.0, bw):.1f}" height="9" rx="2" fill="{fill}"/>'
            out += f'<text x="{width - 34}" y="{y + 10:.1f}" font-family="Sarabun, Prompt, sans-serif" font-size="8.5" font-weight="700" fill="#0f172a" text-anchor="start">{v}</text>'
        return f'<svg width="100%" height="{height}" viewBox="0 0 {width} {height}">{out}</svg>'

    svg_weekday_bars = _build_weekday_svg(weekday_counts)

    # Team Nutrition Summary (Cross-module intelligence)
    team_nutrition = {'loggers': 0, 'meals': 0, 'avg_kcal': 0, 'avg_protein': 0.0, 'avg_score': 0.0}
    try:
        cur.execute("""
            SELECT COUNT(DISTINCT mem_user) AS loggers,
                   COUNT(*) AS meals,
                   ROUND(AVG(health_score), 1) AS avg_score
            FROM tb_nutrition_meals
            WHERE YEAR(meal_date) = %s
        """, (year_str,))
        nr = cur.fetchone() or {}
        if int(nr.get('meals') or 0) > 0:
            cur.execute("""
                SELECT ROUND(AVG(day_cal), 0) AS avg_kcal, ROUND(AVG(day_prot), 1) AS avg_prot
                FROM (
                    SELECT mem_user, meal_date, SUM(calories) AS day_cal, SUM(protein_g) AS day_prot
                    FROM tb_nutrition_meals
                    WHERE YEAR(meal_date) = %s
                    GROUP BY mem_user, meal_date
                ) t
            """, (year_str,))
            nr2 = cur.fetchone() or {}
            team_nutrition = {
                'loggers': int(nr.get('loggers') or 0),
                'meals': int(nr.get('meals') or 0),
                'avg_kcal': int(nr2.get('avg_kcal') or 0),
                'avg_protein': float(nr2.get('avg_prot') or 0.0),
                'avg_score': float(nr.get('avg_score') or 0.0),
            }
    except Exception:
        pass

    summary_stats = {
        'total_members': total_members,
        'pass_count': pass_count,
        'below_count': below_count,
        'pass_rate_pct': pass_rate_pct,
        'total_days': total_days,
        'total_distance': f"{total_dist:,.2f}",
        'total_hours': round(total_time_min / 60.0, 1),
        'avg_realtime': avg_realtime,
        'avg_mins_per_session': avg_mins_per_session,
        'total_est_kcal': f"{total_est_kcal:,}",
    }

    # 5. Health Data
    cur.execute("""
        SELECT COALESCE(NULLIF(t2.mem_fname, ''), t1.mem_fname) AS mem_fname,
               MONTH(t1.recorded_at) AS month, t1.weight, t1.body_fat
        FROM tb_health_data t1
        LEFT JOIN tb_member t2 ON t1.mem_fname = t2.mem_user
        WHERE YEAR(t1.recorded_at) = %s AND t1.health_status = 1
        ORDER BY t1.recorded_at ASC
    """, (year_str,))
    health_rows = cur.fetchall()

    health_data = {}
    for row in health_rows:
        name = row['mem_fname'] or 'Unknown'
        if name not in health_data:
            health_data[name] = {}
        health_data[name][row['month']] = {
            'weight': row['weight'],
            'fat': row['body_fat']
        }
    health_members = sorted(health_data.keys())

    # 6. Generate Clean SVG Sparklines & Detailed Charts
    def make_svg(values, color, width=160, height=34):
        valid = [(i, v) for i, v in enumerate(values) if v is not None]
        if len(valid) < 2:
            return ""
        vals = [float(v) for _, v in valid]
        min_v, max_v = min(vals), max(vals)
        range_v = max_v - min_v if max_v != min_v else 1.0
        points = []
        for i, val in valid:
            x = 4 + (i / 11) * (width - 8)
            y = (height - 4) - ((float(val) - min_v) / range_v) * (height - 8)
            points.append(f"{x:.1f},{y:.1f}")
        last_x, last_y = points[-1].split(',')
        return (
            f'<svg width="{width}" height="{height}" viewBox="0 0 {width} {height}" style="overflow:visible">'
            f'<polyline points="{" ".join(points)}" fill="none" stroke="{color}" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>'
            f'<circle cx="{last_x}" cy="{last_y}" r="3" fill="{color}"/>'
            f'</svg>'
        )

    def generate_svg_line(data_values, width=760, height=200, color="#2563eb", gradient_id="grad1"):
        valid_points = [(i, v) for i, v in enumerate(data_values) if v is not None]
        if not valid_points:
            return ""
        vals = [float(v) for _, v in valid_points]
        min_y = min(vals) * 0.98
        max_y = max(vals) * 1.02
        range_y = max_y - min_y if max_y > min_y else 1.0

        # 4 horizontal dashed grid lines
        grid_svg = ""
        for j in range(4):
            gy = (j / 3) * height
            grid_svg += f'<line x1="0" y1="{gy:.1f}" x2="{width}" y2="{gy:.1f}" stroke="#e2e8f0" stroke-width="1" stroke-dasharray="4,4"/>'

        # X-axis month labels
        month_abbrs = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']
        x_labels = ""
        for m_idx, abbr in enumerate(month_abbrs):
            mx = (m_idx / 11) * width
            x_labels += f'<text x="{mx:.1f}" y="{height + 24}" font-family="Prompt, sans-serif" font-size="13" fill="#64748b" text-anchor="middle">{abbr}</text>'

        points_svg = []
        area_points = []
        first_x = 0
        last_x = 0
        for idx, (i, val) in enumerate(valid_points):
            x = (i / 11) * width
            y = height - ((float(val) - min_y) / range_y) * height
            points_svg.append(f"{x:.1f},{y:.1f}")
            area_points.append(f"{x:.1f},{y:.1f}")
            if idx == 0:
                first_x = x
            last_x = x

        area_svg_points = list(area_points) + [f"{last_x:.1f},{height}", f"{first_x:.1f},{height}"]
        polyline = f'<polyline points="{" ".join(points_svg)}" fill="none" stroke="{color}" stroke-width="3.5" stroke-linecap="round" stroke-linejoin="round"/>'
        polygon = f'<polygon points="{" ".join(area_svg_points)}" fill="url(#{gradient_id})" opacity="0.16"/>'
        dots = ""
        for point in points_svg:
            px, py = point.split(',')
            dots += f'<circle cx="{px}" cy="{py}" r="5.5" fill="#ffffff" stroke="{color}" stroke-width="2.5"/>'

        labels = ""
        for i, val in valid_points:
            x = (i / 11) * width
            y = height - ((float(val) - min_y) / range_y) * height
            labels += f'<text x="{x:.1f}" y="{y - 12:.1f}" font-family="Prompt, sans-serif" font-size="13" fill="#0f172a" text-anchor="middle" font-weight="600">{val}</text>'

        return (
            f'<svg width="100%" height="100%" viewBox="-26 -30 {width + 52} {height + 64}" preserveAspectRatio="xMidYMid meet">'
            f'<defs><linearGradient id="{gradient_id}" x1="0%" y1="0%" x2="0%" y2="100%">'
            f'<stop offset="0%" style="stop-color:{color};stop-opacity:1" />'
            f'<stop offset="100%" style="stop-color:{color};stop-opacity:0" />'
            f'</linearGradient></defs>'
            f'{grid_svg}{polygon}{polyline}{dots}{labels}{x_labels}'
            f'</svg>'
        )

    health_graphs = {}
    detailed_health_graphs = {}
    for idx_m, name in enumerate(health_members):
        w_vals = [health_data[name][m]['weight'] if m in health_data[name] else None for m in range(1, 13)]
        f_vals = [health_data[name][m]['fat'] if m in health_data[name] else None for m in range(1, 13)]
        health_graphs[name] = {
            'weight': make_svg(w_vals, '#2563eb'),
            'fat': make_svg(f_vals, '#dc2626')
        }
        safe_id = f"m{idx_m}_" + "".join(c for c in name if c.isalnum())
        detailed_health_graphs[name] = {
            'weight': generate_svg_line(w_vals, color="#2563eb", gradient_id=f"gradW_{safe_id}"),
            'fat': generate_svg_line(f_vals, color="#dc2626", gradient_id=f"gradF_{safe_id}")
        }

    logo_base64 = ""
    try:
        base_dir = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        logo_path = os.path.join(base_dir, 'static', 'login_logo.png')
        if os.path.exists(logo_path):
            with open(logo_path, 'rb') as f:
                logo_base64 = "data:image/png;base64," + base64.b64encode(f.read()).decode('utf-8')
    except Exception:
        logo_base64 = ""

    # Compute Team Health Summary & Executive Findings
    w_deltas, latest_fats, latest_weights = [], [], []
    for name in health_members:
        ms = sorted(health_data[name].keys())
        w_list = [float(health_data[name][m]['weight']) for m in ms if health_data[name][m].get('weight') is not None]
        f_list = [float(health_data[name][m]['fat']) for m in ms if health_data[name][m].get('fat') is not None]
        if w_list:
            latest_weights.append(w_list[-1])
            if len(w_list) >= 2:
                w_deltas.append(w_list[-1] - w_list[0])
        if f_list:
            latest_fats.append(f_list[-1])

    team_health = {
        'tracked_members': len(health_members),
        'avg_weight': round(sum(latest_weights) / len(latest_weights), 1) if latest_weights else None,
        'avg_fat': round(sum(latest_fats) / len(latest_fats), 1) if latest_fats else None,
        'net_weight_change': round(sum(w_deltas), 1) if w_deltas else None,
    }

    exec_findings = [
        f"อัตราผ่านเกณฑ์ความสม่ำเสมอ (≥ 80%) อยู่ที่ {pass_rate_pct}% ({pass_count} จาก {total_members} คน) โดยมีกลุ่ม Elite (≥ 90%) จำนวน {tier_counts['elite']} คน และกลุ่มที่ต้องติดตาม (< 60%) จำนวน {tier_counts['atrisk']} คน",
        f"ปริมาณกิจกรรมรวมตลอดปี {total_days:,} ครั้ง ({summary_stats['total_hours']:,.1f} ชม. / {summary_stats['total_distance']} กม.) เฉลี่ย {avg_mins_per_session} นาทีต่อครั้ง คิดเป็นพลังงานเผาผลาญสะสมประมาณ {summary_stats['total_est_kcal']} kcal",
        f"ช่วงเวลาที่มีความเคลื่อนไหวสูงสุดคือเดือน {peak_month_label} ({peak_month_val} ครั้ง) และวันที่มีการออกกำลังกายสม่ำเสมอที่สุดคือวัน{top_weekday_label}",
    ]
    if team_health['tracked_members'] > 0:
        w_chg_str = f" น้ำหนักรวมทีมเปลี่ยนแปลง {'+' if (team_health['net_weight_change'] or 0) > 0 else ''}{team_health['net_weight_change']} กก." if team_health['net_weight_change'] is not None else ""
        exec_findings.append(
            f"ด้านสุขภาพมีการติดตาม {team_health['tracked_members']} คน (ไขมันเฉลี่ย {team_health['avg_fat'] or '-'}%){w_chg_str}"
            + (f" และบันทึกโภชนาการ AI รวม {team_nutrition['meals']} มื้อ (เฉลี่ย {team_nutrition['avg_kcal']:,} kcal/วัน)" if team_nutrition['meals'] > 0 else "")
        )

    exec_analytics = {
        'tier_breakdown': tier_breakdown,
        'svg_monthly_momentum': svg_monthly_momentum,
        'svg_weekday_bars': svg_weekday_bars,
        'peak_month_label': peak_month_label,
        'peak_month_val': peak_month_val,
        'top_weekday_label': top_weekday_label,
        'team_health': team_health,
        'team_nutrition': team_nutrition,
        'exec_findings': exec_findings,
    }

    return {
        'datas': datas,
        'datas_monthly_count': datas_monthly_count,
        'data_dayoperation': data_dayoperation,
        'summary_stats': summary_stats,
        'exec_analytics': exec_analytics,
        'health_data': health_data,
        'health_members': health_members,
        'health_graphs': health_graphs,
        'detailed_health_graphs': detailed_health_graphs,
        'year': year_str,
        'logo_base64': logo_base64,
    }


def _generate_activity_pdf_bytes(cur, year_report, config):
    """Build report context, render cover + activity report HTML + UTF-8 footer, and compile to PDF bytes."""
    ctx = _build_activity_report_context(cur, year_report)
    footer_temp_path = None
    try:
        footer_html = render_template('report/pdf_footer.html', year=ctx['year'])
        with tempfile.NamedTemporaryFile(mode='w', suffix='.html', encoding='utf-8', delete=False) as tf:
            tf.write(footer_html)
            footer_temp_path = tf.name

        options = {
            'page-size': 'A4',
            'margin-top': '8mm',
            'margin-right': '9mm',
            'margin-bottom': '11mm',
            'margin-left': '9mm',
            'encoding': "UTF-8",
            'dpi': '96',
            'disable-smart-shrinking': '',
            'print-media-type': '',
            'enable-local-file-access': "",
            'footer-html': footer_temp_path,
            'footer-spacing': '2',
        }

        render = render_template(
            'report/report_activity.html',
            headername=f"รายงานผลการออกกำลังกายประจำปี {ctx['year']}",
            date_now1=date_now1,
            include_covers=True,
            **ctx
        )

        pdf = pdfkit.from_string(render, False, configuration=config, options=options)
        return ctx, pdf
    finally:
        if footer_temp_path and os.path.exists(footer_temp_path):
            try:
                os.remove(footer_temp_path)
            except Exception:
                pass


@report.route("/report_activity", methods=['GET', 'POST'])
def Report_activity():
    if 'username' not in session:
        return redirect(url_for('user.Login'))
    try:
        date_now_convert()
        config = _get_pdfkit_config()

        con = None
        try:
            con = get_db_connection()
            if not con:
                raise Exception("Cannot connect to database")

            year_report = (
                request.form.get('year_report')
                or request.args.get('year_report')
                or request.args.get('year')
                or datetime.now().strftime('%Y')
            )

            with con.cursor() as cur:
                ctx, pdf = _generate_activity_pdf_bytes(cur, year_report, config)

            response = make_response(pdf)
            response.headers['Content-Type'] = 'application/pdf'
            response.headers['Content-Disposition'] = f"inline; filename=DTReport_{ctx['year']}.pdf"
            return response

        except Exception as e:
            print(f"Error logic in Report_activity: {str(e)}")
            import traceback
            traceback.print_exc()
            flash("เกิดข้อผิดพลาดในการสร้างรายงาน PDF")
            return redirect(url_for('dashboard.Dashboarddata'))
        finally:
            if con:
                close_db_connection(con)

    except Exception as e:
        print(f"Critical error in Report_activity: {str(e)}")
        import traceback
        traceback.print_exc()
        return "Internal Error generating report", 500


@report.route("/report_activity_png", methods=['GET', 'POST'])
def Report_activity_png():
    if 'username' not in session:
        return redirect(url_for('user.Login'))
    date_now_convert()
    config = _get_pdfkit_config()

    con = None
    try:
        con = get_db_connection()
        if not con:
            raise Exception("Cannot connect to database")

        year_report = (
            request.form.get('year_report')
            or request.args.get('year_report')
            or request.args.get('year')
            or datetime.now().strftime('%Y')
        )
        export_mode = (request.form.get('mode') or request.args.get('mode') or 'viewer').strip().lower()

        with con.cursor() as cur:
            ctx, pdf = _generate_activity_pdf_bytes(cur, year_report, config)

        poppler_path = _get_poppler_path()
        images = convert_from_bytes(pdf, poppler_path=poppler_path, dpi=150) if poppler_path else convert_from_bytes(pdf, dpi=150)

        # Preserve DT_Report1.png (Performance Summary) & DT_Report2.png (Monthly Breakdown) for auto_report.py
        image_path1 = os.path.join(current_app.root_path, 'DT_Report1.png')
        image_path2 = os.path.join(current_app.root_path, 'DT_Report2.png')
        if len(images) >= 3:
            images[1].save(image_path1, 'PNG')
            images[2].save(image_path2, 'PNG')
        else:
            if len(images) >= 1:
                images[0].save(image_path1, 'PNG')
            if len(images) >= 2:
                images[1].save(image_path2, 'PNG')

        # Export all pages + ZIP bundle to static/temp_report_png/<year>/
        base_dir = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        out_dir = os.path.join(base_dir, 'static', 'temp_report_png', str(ctx['year']))
        os.makedirs(out_dir, exist_ok=True)
        for existing_name in os.listdir(out_dir):
            if existing_name.startswith('DTReport_') and (existing_name.endswith('.png') or existing_name.endswith('.zip')):
                try:
                    os.remove(os.path.join(out_dir, existing_name))
                except OSError:
                    pass

        health_members = ctx.get('health_members') or []
        total_pages = len(images)
        ts = int(datetime.now().timestamp())
        zip_filename = f"DTReport_{ctx['year']}_All_{total_pages}_Pages.zip"
        zip_path = os.path.join(out_dir, zip_filename)

        page_items = []
        with zipfile.ZipFile(zip_path, 'w', zipfile.ZIP_DEFLATED) as zf:
            for idx, img in enumerate(images, start=1):
                if idx == 1:
                    label = "ปกหน้า (Front Cover)"
                elif idx == 2:
                    label = "สรุปผลการออกกำลังกายรายบุคคล (Performance Summary)"
                elif idx == 3:
                    label = "สถิติจำนวนวันออกกำลังกายรายเดือน (Monthly Breakdown)"
                elif idx == 4:
                    label = "บทวิเคราะห์เชิงลึกสำหรับผู้บริหาร (Executive Analytics)"
                elif idx == 5:
                    label = "สรุปข้อมูลสุขภาพรายเดือน (Health Matrix)"
                elif 6 <= idx <= 5 + len(health_members):
                    label = f"รายงานสุขภาพรายบุคคล — {health_members[idx - 6]}"
                elif idx == total_pages and total_pages > 5 + len(health_members):
                    label = "ปกหลัง (Back Cover)"
                else:
                    label = f"หน้าที่ {idx}"

                fname = f"DTReport_{ctx['year']}_Page_{idx:02d}.png"
                fpath = os.path.join(out_dir, fname)
                img.save(fpath, 'PNG')
                zf.write(fpath, arcname=fname)
                page_items.append({
                    'num': idx,
                    'total': total_pages,
                    'label': label,
                    'filename': fname,
                    'url': f"/static/temp_report_png/{ctx['year']}/{fname}?t={ts}",
                })

        if export_mode == 'zip':
            return send_file(zip_path, mimetype='application/zip', as_attachment=True, download_name=zip_filename)

        return render_template(
            'report/report_png_viewer.html',
            headername=f"รายงานประจำปี {ctx['year']} (PNG Image Export)",
            year=ctx['year'],
            pages=page_items,
            zip_filename=zip_filename,
            zip_url=f"/static/temp_report_png/{ctx['year']}/{zip_filename}?t={ts}",
            total_pages=total_pages,
            date_now1=date_now1,
        )
    except Exception as e:
        print(f"Error in Report_activity_png: {str(e)}")
        import traceback
        traceback.print_exc()
        flash("เกิดข้อผิดพลาดในการสร้างรายงาน PNG")
        return redirect(url_for('dashboard.Dashboarddata'))
    finally:
        if con:
            close_db_connection(con)


@report.route("/report_individual_health", methods=['POST'])
def Report_individual_health():
    if 'username' not in session:
        return redirect(url_for('user.Login'))
    date_now_convert()
    config = _get_pdfkit_config()
    
    if request.method == "POST":
        con = None
        try:
            con = get_db_connection()
            if not con:
                raise Exception("Cannot connect to database")
            
            # 1. Get Parameters
            # If admin, can specify member. If user, force self.
            target_user = session.get('username')
            if 'member_name' in request.form and session.get('class') == 'admin':
                target_user = request.form.get('member_name')

            year_report = request.form.get('year_report')
            if not year_report:
                year_report = datetime.strftime(datetime.now(), '%Y')

            # 2. Fetch User Profile
            with con.cursor() as cur:
                cur.execute("SELECT * FROM tb_member WHERE mem_user = %s", (target_user,))
                user_profile = cur.fetchone()

            if not user_profile:
                flash("User not found", "danger")
                return redirect(url_for('health.my_health'))

            # 3. Fetch Monthly Health Data (include BMR as well)
            with con.cursor() as cur:
                cur.execute("""
                    SELECT 
                        MONTH(recorded_at) as month, 
                        weight, body_fat, muscle_mass, visceral_fat, 
                        bp_sys, bp_dia, metabolic_age, bmr
                    FROM tb_health_data 
                    WHERE LOWER(mem_fname) IN (LOWER(%s), LOWER(%s))
                    AND YEAR(recorded_at) = %s
                    AND health_status = 1 
                    ORDER BY recorded_at ASC
                """, (target_user, user_profile.get('mem_fname') or target_user, year_report))
                rows = cur.fetchall()

                # Individual Workout Summary for the year
                cur.execute("""
                    SELECT COUNT(DISTINCT DATE(wo_date)) AS active_days,
                           COALESCE(SUM(wo_time), 0) AS total_mins,
                           COALESCE(SUM(wo_distance), 0) AS total_dist
                    FROM tb_workout_inputdata
                    WHERE LOWER(mem_user) = LOWER(%s) AND wo_checking = 1 AND YEAR(wo_date) = %s
                """, (target_user, year_report))
                wo_row = cur.fetchone() or {}

                # Individual AI Nutrition & TDEE Summary
                nut_summary = {'has_data': False, 'tdee': None, 'daily_target': None, 'avg_kcal': 0, 'avg_protein': 0.0, 'meals': 0, 'avg_score': 0.0}
                try:
                    cur.execute("SELECT tdee, daily_calorie_target, protein_g FROM tb_nutrition_profile WHERE LOWER(mem_user) = LOWER(%s) LIMIT 1", (target_user,))
                    np_r = cur.fetchone()
                    if np_r:
                        nut_summary['tdee'] = int(np_r.get('tdee') or 0)
                        nut_summary['daily_target'] = int(np_r.get('daily_calorie_target') or 0)
                    cur.execute("""
                        SELECT COUNT(*) AS meals, ROUND(AVG(health_score), 1) AS avg_score
                        FROM tb_nutrition_meals
                        WHERE LOWER(mem_user) = LOWER(%s) AND YEAR(meal_date) = %s
                    """, (target_user, year_report))
                    nm_r = cur.fetchone() or {}
                    if int(nm_r.get('meals') or 0) > 0:
                        cur.execute("""
                            SELECT ROUND(AVG(dc), 0) AS avg_kcal, ROUND(AVG(dp), 1) AS avg_prot
                            FROM (
                                SELECT meal_date, SUM(calories) AS dc, SUM(protein_g) AS dp
                                FROM tb_nutrition_meals
                                WHERE LOWER(mem_user) = LOWER(%s) AND YEAR(meal_date) = %s
                                GROUP BY meal_date
                            ) x
                        """, (target_user, year_report))
                        nm2 = cur.fetchone() or {}
                        nut_summary.update({
                            'has_data': True,
                            'meals': int(nm_r.get('meals') or 0),
                            'avg_score': float(nm_r.get('avg_score') or 0.0),
                            'avg_kcal': int(nm2.get('avg_kcal') or 0),
                            'avg_protein': float(nm2.get('avg_prot') or 0.0),
                        })
                except Exception:
                    pass

            # Process data into a dictionary keyed by month [1..12]
            health_map = {}
            for r in rows:
                health_map[r['month']] = r

            # Clinical & Delta Telemetry Summary
            ordered_months = sorted(health_map.keys())
            first_rec = health_map[ordered_months[0]] if ordered_months else {}
            latest_rec = health_map[ordered_months[-1]] if ordered_months else {}

            def _delta(k):
                a, b = first_rec.get(k), latest_rec.get(k)
                if a is not None and b is not None and len(ordered_months) >= 2:
                    return round(float(b) - float(a), 1)
                return None

            bp_s = int(latest_rec['bp_sys']) if latest_rec.get('bp_sys') else None
            bp_d = int(latest_rec['bp_dia']) if latest_rec.get('bp_dia') else None
            if bp_s is None or bp_d is None:
                bp_cat, bp_tone = 'ไม่มีข้อมูล', 'neutral'
            elif bp_s >= 140 or bp_d >= 90:
                bp_cat, bp_tone = 'ความดันสูงระดับ 2', 'risk'
            elif bp_s >= 130 or bp_d >= 80:
                bp_cat, bp_tone = 'ความดันสูงระดับ 1', 'warn'
            elif bp_s >= 120:
                bp_cat, bp_tone = 'เริ่มสูง (Elevated)', 'warn'
            else:
                bp_cat, bp_tone = 'ปกติ (Normal)', 'good'

            vf_v = int(latest_rec['visceral_fat']) if latest_rec.get('visceral_fat') is not None else None
            if vf_v is None:
                vf_cat, vf_tone = 'ไม่มีข้อมูล', 'neutral'
            elif vf_v <= 9:
                vf_cat, vf_tone = 'ปกติ (Healthy)', 'good'
            elif vf_v <= 14:
                vf_cat, vf_tone = 'ค่อนข้างสูง (Elevated)', 'warn'
            else:
                vf_cat, vf_tone = 'สูง (High Risk)', 'risk'

            wo_days = int(wo_row.get('active_days') or 0)
            wo_mins = float(wo_row.get('total_mins') or 0)
            wo_dist = float(wo_row.get('total_dist') or 0)
            ref_w = float(latest_rec.get('weight') or 70.0)
            wo_summary = {
                'active_days': wo_days,
                'total_hours': round(wo_mins / 60.0, 1),
                'total_dist': round(wo_dist, 1),
                'avg_mins': round(wo_mins / wo_days, 1) if wo_days > 0 else 0.0,
                'est_kcal': f"{int(round((7.0 * 3.5 * ref_w / 200.0) * wo_mins)):,}",
            }

            clinical_summary = {
                'record_count': len(ordered_months),
                'weight_latest': latest_rec.get('weight'),
                'weight_delta': _delta('weight'),
                'fat_latest': latest_rec.get('body_fat'),
                'fat_delta': _delta('body_fat'),
                'muscle_latest': latest_rec.get('muscle_mass'),
                'muscle_delta': _delta('muscle_mass'),
                'visceral_latest': vf_v,
                'visceral_cat': vf_cat,
                'visceral_tone': vf_tone,
                'bp_sys': bp_s,
                'bp_dia': bp_d,
                'bp_cat': bp_cat,
                'bp_tone': bp_tone,
                'meta_age': latest_rec.get('metabolic_age'),
                'bmr': latest_rec.get('bmr'),
            }
            
            # 4. Generate SVG Charts
            data_weight = []
            data_fat = []
            
            # Prepare data points, fill missing with None
            for m in range(1, 13):
                if m in health_map:
                    data_weight.append(health_map[m]['weight'])
                    data_fat.append(health_map[m]['body_fat'])
                else:
                    data_weight.append(None)
                    data_fat.append(None)

            # Clean Editorial Vector SVG Line Chart (with crisp Y-ticks & Month Axis)
            def generate_svg_line(data_values, width=360, height=130, color="#0f2942", unit=""):
                valid_points = [(i, float(v)) for i, v in enumerate(data_values) if v is not None]
                if not valid_points:
                    return '<div style="text-align:center;color:#94a3b8;padding:42px 0;font-size:10px;">ยังไม่มีข้อมูลเพียงพอสำหรับสร้างกราฟ</div>'
                vals = [v for _, v in valid_points]
                min_y = min(vals) * 0.97
                max_y = max(vals) * 1.03
                if max_y - min_y < 0.8:
                    min_y -= 0.5
                    max_y += 0.5
                range_y = max_y - min_y
                pad_l, pad_r, pad_t, pad_b = 32, 14, 18, 22
                pw = width - pad_l - pad_r
                ph = height - pad_t - pad_b
                m_abbr = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']

                grid = ""
                for j in range(4):
                    gy = pad_t + ph - (j / 3.0) * ph
                    gv = min_y + (j / 3.0) * range_y
                    grid += f'<line x1="{pad_l}" y1="{gy:.1f}" x2="{width - pad_r}" y2="{gy:.1f}" stroke="#e2e8f0" stroke-width="0.8" stroke-dasharray="3,3"/>'
                    grid += f'<text x="{pad_l - 5}" y="{gy + 3:.1f}" font-family="Sarabun, sans-serif" font-size="8" fill="#64748b" text-anchor="end">{gv:.1f}</text>'

                x_lbls = ""
                for mi in range(0, 12, 2):
                    mx = pad_l + (mi / 11.0) * pw
                    x_lbls += f'<text x="{mx:.1f}" y="{height - 5}" font-family="Sarabun, sans-serif" font-size="8" fill="#64748b" text-anchor="middle">{m_abbr[mi]}</text>'

                pts, dots, lbls = [], "", ""
                for i, v in valid_points:
                    px = pad_l + (i / 11.0) * pw
                    py = pad_t + ph - ((v - min_y) / range_y) * ph
                    pts.append(f"{px:.1f},{py:.1f}")
                    dots += f'<circle cx="{px:.1f}" cy="{py:.1f}" r="3.2" fill="#ffffff" stroke="{color}" stroke-width="2"/>'
                    lbls += f'<text x="{px:.1f}" y="{py - 7:.1f}" font-family="Sarabun, sans-serif" font-size="8" font-weight="700" fill="#0f172a" text-anchor="middle">{v:.1f}{unit}</text>'

                poly = f'<polyline points="{" ".join(pts)}" fill="none" stroke="{color}" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/>' if len(pts) >= 2 else ""
                area = ""
                if len(pts) >= 2:
                    fx = pts[0].split(',')[0]
                    lx = pts[-1].split(',')[0]
                    area = f'<polygon points="{" ".join(pts)} {lx},{pad_t + ph:.1f} {fx},{pad_t + ph:.1f}" fill="{color}" opacity="0.08"/>'

                return f'<svg width="100%" height="{height}" viewBox="0 0 {width} {height}">{grid}{area}{poly}{dots}{lbls}{x_lbls}</svg>'

            svg_weight = generate_svg_line(data_weight, color="#0f2942", unit="")
            svg_fat = generate_svg_line(data_fat, color="#991b1b", unit="%")

            # 5. Render
            options = {
                'page-size': 'A4',
                'margin-top': '10mm',
                'margin-right': '10mm',
                'margin-bottom': '10mm',
                'margin-left': '10mm',
                'encoding': "UTF-8",
                "enable-local-file-access": ""
            }

            render = render_template('report/report_individual_health.html',
                                     user=user_profile,
                                     year=year_report,
                                     health_map=health_map,
                                     clinical_summary=clinical_summary,
                                     wo_summary=wo_summary,
                                     nut_summary=nut_summary,
                                     svg_weight=svg_weight,
                                     svg_fat=svg_fat,
                                     date_now=date_now1)

            pdf = pdfkit.from_string(render, False, configuration=config, options=options)
            
            response = make_response(pdf)
            response.headers['Content-Type'] = 'application/pdf'
            response.headers['Content-Disposition'] = f'inline; filename=Health_{target_user}_{year_report}.pdf'
            
            return response

        except Exception as e:
            print(f"Error in Report_individual_health: {str(e)}")
            import traceback
            traceback.print_exc()
            flash(f"Error generating report: {str(e)}")
            return redirect(url_for('health.my_health'))
        finally:
            close_db_connection(con)
