"""
Dream Team LINE Chatbot Power Features:
- #2 Hydration Tracker (#ดื่มน้ำ / #น้ำ 500)
- #3 Today's Meals Summary (#มื้อวันนี้)
- #4 Streak Rescue Alert (19:00 daily proactive DM)
- #6 Achievements & Badges Card (#เหรียญฉัน)
- #7 Real-Time Milestone Hype Alerts (Group Celebration Flex)
- #8 Weekly Personal Morning Briefing (Monday 08:00 proactive DM)
- #9 7-Day Personalized AI Training Plan Carousel (#ตารางซ้อม)
- #10 Voice Message Transcription via Groq Whisper (audio -> Thai text)
- #11 Admin Pending Approval Carousel & 1-Tap Postback (#รอตรวจ)
- #12 Admin Official Announcement Flex Card (#ประกาศ <ข้อความ>)
"""
import json
import logging
import os
import re
import threading
import time
from datetime import date, datetime, timedelta
from urllib.parse import quote as _url_quote

import requests

from server import get_db_connection, close_db_connection
from app.services.line_media_studio import _pill, _stat_tile, _progress_bar, _public_url, _safe_float, PUBLIC_BASE_URL

logger = logging.getLogger(__name__)

LINE_DATA_BASE = 'https://api-data.line.me/v2/bot'

_PROACTIVE_TABLE_READY = False
_PROACTIVE_WORKER_STARTED = False
_PROACTIVE_LOCK = threading.Lock()


def ensure_proactive_table(con):
    global _PROACTIVE_TABLE_READY
    if _PROACTIVE_TABLE_READY or not con:
        return
    with con.cursor() as cur:
        cur.execute("""
            CREATE TABLE IF NOT EXISTS tb_line_proactive_logs (
                id INT AUTO_INCREMENT PRIMARY KEY,
                alert_key VARCHAR(120) NOT NULL,
                line_user_id VARCHAR(100) NOT NULL,
                alert_type VARCHAR(40) NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                UNIQUE KEY uq_proactive_key (alert_key)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
        """)
    con.commit()
    _PROACTIVE_TABLE_READY = True


def _is_admin_member(con, mem_user):
    if not mem_user:
        return False
    with con.cursor() as cur:
        cur.execute("SELECT mem_class FROM tb_member WHERE LOWER(mem_user) = LOWER(%s) LIMIT 1", (mem_user,))
        r = cur.fetchone() or {}
    return str(r.get('mem_class') or '').strip().lower() == 'admin'


# ==============================================================================
# FEATURE #2: Hydration Tracker (#ดื่มน้ำ / #น้ำ 500)
# ==============================================================================
def log_water_and_build_flex(con, mem_user, add_ml=0):
    """Optionally add water_ml to tb_nutrition_water for today and return a Modern Hydration Flex Card."""
    from app.services.nutrition_service import ensure_nutrition_tables

    ensure_nutrition_tables(con)
    today_str = date.today().isoformat()
    add_val = max(0, min(5000, int(add_ml or 0)))

    with con.cursor() as cur:
        if add_val > 0:
            cur.execute("""
                INSERT INTO tb_nutrition_water (mem_user, log_date, water_ml)
                VALUES (%s, %s, %s)
                ON DUPLICATE KEY UPDATE water_ml = LEAST(12000, water_ml + VALUES(water_ml))
            """, (mem_user, today_str, add_val))
            con.commit()

        cur.execute(
            "SELECT water_ml FROM tb_nutrition_water WHERE LOWER(mem_user) = LOWER(%s) AND log_date = %s LIMIT 1",
            (mem_user, today_str)
        )
        wrow = cur.fetchone() or {}
        cur_ml = int(wrow.get('water_ml') or 0)

        cur.execute(
            "SELECT water_goal_ml FROM tb_nutrition_profile WHERE LOWER(mem_user) = LOWER(%s) LIMIT 1",
            (mem_user,)
        )
        prof = cur.fetchone() or {}
        goal_ml = max(500, int(prof.get('water_goal_ml') or 2500))

        cur.execute("SELECT mem_fname FROM tb_member WHERE LOWER(mem_user) = LOWER(%s) LIMIT 1", (mem_user,))
        fname = ((cur.fetchone() or {}).get('mem_fname') or mem_user).strip()

    pct = min(100, int(round((cur_ml / max(1, goal_ml)) * 100)))
    remain = max(0, goal_ml - cur_ml)
    glasses = round(cur_ml / 250.0, 1)
    status_line = (
        f"🎉 เยี่ยมมาก! ดื่มน้ำครบเป้า {goal_ml:,} ml แล้ววันนี้!"
        if cur_ml >= goal_ml else
        f"💧 อีก {remain:,} ml ({round(remain/250, 1)} แก้ว) จะครบเป้าวันนี้!"
    )
    added_note = f"บันทึกเพิ่ม +{add_val} ml แล้ว • " if add_val > 0 else ""

    return {
        "type": "flex",
        "altText": f"💧 ดื่มน้ำวันนี้ของ {fname}: {cur_ml:,} / {goal_ml:,} ml ({pct}%)",
        "contents": {
            "type": "bubble", "size": "kilo",
            "header": {
                "type": "box", "layout": "vertical", "backgroundColor": "#0c4a6e", "paddingAll": "18px",
                "contents": [
                    _pill("HYDRATION TRACKER", "#075985", "#7dd3fc"),
                    {
                        "type": "box", "layout": "baseline", "margin": "md", "spacing": "sm",
                        "contents": [
                            {"type": "text", "text": f"{cur_ml:,}", "color": "#ffffff", "size": "xxl", "weight": "bold", "flex": 0, "adjustMode": "shrink-to-fit"},
                            {"type": "text", "text": f"/ {goal_ml:,} ml ({pct}%)", "color": "#bae6fd", "size": "sm", "flex": 0, "adjustMode": "shrink-to-fit"},
                        ],
                    },
                    _progress_bar(pct, "#38bdf8" if cur_ml < goal_ml else "#34d399", "#075985", "8px"),
                    {"type": "text", "text": f"{added_note}{status_line}", "color": "#e0f2fe", "size": "xs", "margin": "sm", "wrap": True},
                ],
            },
            "body": {
                "type": "box", "layout": "horizontal", "spacing": "sm", "paddingAll": "16px", "backgroundColor": "#ffffff",
                "contents": [
                    _stat_tile("🥤 ดื่มไปแล้ว", f"{glasses} แก้ว", f"{round(cur_ml/1000, 2)} ลิตร", "#f0f9ff", "#bae6fd", "#0369a1", "#0284c7"),
                    _stat_tile("🎯 คงเหลือ", f"{remain:,} ml", f"เป้า {goal_ml:,} ml", "#f8fafc", "#e2e8f0", "#0f172a"),
                ],
            },
            "footer": {
                "type": "box", "layout": "horizontal", "spacing": "sm", "paddingAll": "14px", "backgroundColor": "#f8fafc",
                "contents": [
                    {"type": "button", "style": "primary", "color": "#0284c7", "height": "sm", "adjustMode": "shrink-to-fit",
                     "action": {"type": "message", "label": "💧 +250 ml", "text": "#น้ำ 250"}},
                    {"type": "button", "style": "primary", "color": "#0369a1", "height": "sm", "adjustMode": "shrink-to-fit",
                     "action": {"type": "message", "label": "🥤 +500 ml", "text": "#น้ำ 500"}},
                ],
            },
        },
    }


# ==============================================================================
# FEATURE #3: Today's Meals Summary (#มื้อวันนี้)
# ==============================================================================
def build_today_meals_flex(con, mem_user):
    """Build a 2026 Editorial Daily Calorie & Logged Meals Summary Flex Card (#มื้อวันนี้)."""
    from app.services.nutrition_service import ensure_nutrition_tables

    ensure_nutrition_tables(con)
    today_str = date.today().isoformat()
    with con.cursor() as cur:
        cur.execute("SELECT mem_fname FROM tb_member WHERE LOWER(mem_user) = LOWER(%s) LIMIT 1", (mem_user,))
        fname = ((cur.fetchone() or {}).get('mem_fname') or mem_user).strip()

        cur.execute("""
            SELECT meal_type, food_name, calories, protein_g, carbs_g, fat_g, health_score
            FROM tb_nutrition_meals
            WHERE LOWER(mem_user) = LOWER(%s) AND meal_date = %s
            ORDER BY id ASC
        """, (mem_user, today_str))
        meals = cur.fetchall() or []

        cur.execute(
            "SELECT daily_calorie_target, protein_g FROM tb_nutrition_profile WHERE LOWER(mem_user) = LOWER(%s) LIMIT 1",
            (mem_user,)
        )
        prof = cur.fetchone() or {}
        if prof.get('daily_calorie_target'):
            cal_target = max(1000, int(prof['daily_calorie_target']))
            pro_target = max(40, int(prof.get('protein_g') or 120))
        else:
            cur.execute("""
                SELECT weight, bmr FROM tb_health_data
                WHERE LOWER(mem_fname) IN (LOWER(%s), LOWER(%s))
                ORDER BY (health_status = 1) DESC, recorded_at DESC LIMIT 1
            """, (mem_user, fname))
            h_row = cur.fetchone() or {}
            w_val = float(h_row.get('weight') or 70)
            bmr_est = int(h_row.get('bmr') or round(10 * w_val + 625))
            cal_target = max(1300, int(round(bmr_est * 1.42)) - 450)
            pro_target = int(round(w_val * 1.6))

    tot_cal = sum(int(m.get('calories') or 0) for m in meals)
    tot_pro = round(sum(float(m.get('protein_g') or 0) for m in meals), 1)
    tot_carb = round(sum(float(m.get('carbs_g') or 0) for m in meals), 1)
    tot_fat = round(sum(float(m.get('fat_g') or 0) for m in meals), 1)
    remain_cal = cal_target - tot_cal
    pct = min(100, int(round((tot_cal / max(1, cal_target)) * 100)))
    bar_col = "#ef4444" if tot_cal > cal_target else "#10b981"

    m_icon = {'breakfast': '🌅', 'lunch': '☀️', 'dinner': '🌙', 'snack': '🍎'}
    meal_rows = []
    for m in meals[:6]:
        ico = m_icon.get(m.get('meal_type'), '🍽️')
        meal_rows.append({
            "type": "box", "layout": "horizontal", "margin": "xs", "alignItems": "center",
            "contents": [
                {"type": "text", "text": f"{ico} {str(m.get('food_name') or 'อาหาร')[:24]}", "size": "xs", "color": "#0f172a", "flex": 5, "adjustMode": "shrink-to-fit"},
                {"type": "text", "text": f"{int(m.get('calories') or 0):,} kcal", "size": "xs", "weight": "bold", "color": "#ea580c", "align": "end", "flex": 3, "adjustMode": "shrink-to-fit"},
            ],
        })

    quota_txt = (
        f"🍽️ เหลือโควต้าอีก {remain_cal:,} kcal (โปรตีนขาดอีก {max(0, round(pro_target - tot_pro, 0)):.0f}g)"
        if remain_cal >= 0 else
        f"⚠️ เกินเป้าไปแล้ว {abs(remain_cal):,} kcal แนะนำเดินเพิ่มหรือคุมมื้อถัดไปครับ"
    )

    return {
        "type": "flex",
        "altText": f"📊 มื้ออาหารวันนี้ของ {fname}: {tot_cal:,} / {cal_target:,} kcal ({len(meals)} มื้อ)",
        "contents": {
            "type": "bubble", "size": "mega",
            "header": {
                "type": "box", "layout": "vertical", "backgroundColor": "#14532d", "paddingAll": "18px",
                "contents": [
                    _pill(f"DAILY FOOD LOG • {today_str}", "#166534", "#86efac"),
                    {
                        "type": "box", "layout": "baseline", "margin": "md", "spacing": "sm",
                        "contents": [
                            {"type": "text", "text": f"{tot_cal:,}", "color": "#ffffff", "size": "xxl", "weight": "bold", "flex": 0, "adjustMode": "shrink-to-fit"},
                            {"type": "text", "text": f"/ {cal_target:,} kcal ({pct}%)", "color": "#bbf7d0", "size": "sm", "flex": 0, "adjustMode": "shrink-to-fit"},
                        ],
                    },
                    _progress_bar(pct, bar_col, "#166534", "8px"),
                    {"type": "text", "text": quota_txt, "color": "#dcfce7", "size": "xs", "margin": "sm", "wrap": True},
                ],
            },
            "body": {
                "type": "box", "layout": "vertical", "spacing": "sm", "paddingAll": "16px", "backgroundColor": "#ffffff",
                "contents": [
                    {
                        "type": "box", "layout": "horizontal", "spacing": "sm",
                        "contents": [
                            _stat_tile("🥩 โปรตีน", f"{tot_pro}g", f"เป้า {pro_target}g", "#eff6ff", "#dbeafe", "#1d4ed8", "#3b82f6"),
                            _stat_tile("🍚 คาร์บ", f"{tot_carb}g", "รวมวันนี้", "#fffbeb", "#fde68a", "#b45309", "#d97706"),
                            _stat_tile("🥑 ไขมัน", f"{tot_fat}g", "รวมวันนี้", "#fdf2f8", "#fbcfe8", "#be185d", "#db2777"),
                        ],
                    },
                    {"type": "separator", "margin": "sm", "color": "#e2e8f0"},
                    {"type": "text", "text": f"รายการอาหารวันนี้ ({len(meals)} มื้อ)", "size": "xs", "weight": "bold", "color": "#475569", "margin": "xs", "wrap": True},
                    *(meal_rows or [{"type": "text", "text": "ยังไม่ได้บันทึกอาหารวันนี้ กดส่งรูปอาหารได้เลยครับ!", "size": "xs", "color": "#94a3b8", "wrap": True}]),
                ],
            },
            "footer": {
                "type": "box", "layout": "horizontal", "spacing": "sm", "paddingAll": "14px", "backgroundColor": "#f8fafc",
                "contents": [
                    {"type": "button", "style": "primary", "color": "#15803d", "height": "sm", "adjustMode": "shrink-to-fit",
                     "action": {"type": "message", "label": "🍽️ ส่งรูปอาหาร", "text": "#ส่งอาหาร"}},
                    {"type": "button", "style": "secondary", "height": "sm", "adjustMode": "shrink-to-fit",
                     "action": {"type": "message", "label": "💧 บันทึกดื่มน้ำ", "text": "#ดื่มน้ำ"}},
                ],
            },
        },
    }


# ==============================================================================
# FEATURE #6: Achievements & Badges Card (#เหรียญฉัน)
# ==============================================================================
def build_achievements_flex(con, mem_user):
    """Compute real unlocked achievements + next closest milestone progress bar (#เหรียญฉัน)."""
    from app.services.line_bot_service import _gather_personal_context

    c = _gather_personal_context(con, mem_user)
    with con.cursor() as cur:
        cur.execute(
            "SELECT COUNT(*) AS cnt FROM tb_daily_steps WHERE LOWER(mem_user) IN (LOWER(%s), LOWER(%s)) AND steps >= 10000",
            (mem_user, c['fname'])
        )
        step10k_days = int((cur.fetchone() or {}).get('cnt') or 0)
        try:
            cur.execute("SELECT COUNT(*) AS cnt FROM tb_face_daily WHERE LOWER(mem_user) = LOWER(%s)", (mem_user,))
            studio_cnt = int((cur.fetchone() or {}).get('cnt') or 0)
        except Exception:
            studio_cnt = 0

    badges = [
        ("🔥", "สตรีค 7 วันติด", int(c.get('streak_days') or 0), 7, "วัน"),
        ("🏃", "นักวิ่ง 500 กม.", round(float(c.get('dist') or 0), 1), 500, "กม."),
        ("🚀", "ตำนาน 1,000 กม.", round(float(c.get('dist') or 0), 1), 1000, "กม."),
        ("🏆", "ผ่านเกณฑ์ 80%", int(c.get('days') or 0), max(1, int(c.get('target_80_days') or 280)), "วัน"),
        ("👑", "ครบเป้า 100%", int(c.get('days') or 0), max(1, int(c.get('target_days') or 350)), "วัน"),
        ("👟", "จอมเดิน 10K (10 วัน)", step10k_days, 10, "วัน"),
        ("⏱️", "ชั่วโมงบิน 150 ชม.", round(float(c.get('hrs') or 0), 1), 150, "ชม."),
        ("✨", "Transformation 10 รูป", studio_cnt, 10, "รูป"),
    ]
    unlocked = [b for b in badges if b[2] >= b[3]]
    locked = sorted([b for b in badges if b[2] < b[3]], key=lambda x: x[2] / max(1, x[3]), reverse=True)

    rows = []
    for ico, title, cur_v, tgt_v, unit in unlocked[:5]:
        rows.append({
            "type": "box", "layout": "horizontal", "alignItems": "center",
            "backgroundColor": "#ecfdf5", "borderWidth": "1px", "borderColor": "#a7f3d0",
            "cornerRadius": "12px", "paddingAll": "9px", "margin": "xs",
            "contents": [
                {"type": "text", "text": f"{ico} {title}", "size": "xs", "weight": "bold", "color": "#065f46", "flex": 5, "adjustMode": "shrink-to-fit"},
                {"type": "text", "text": "✅ ปลดล็อก", "size": "xxs", "weight": "bold", "color": "#059669", "align": "end", "flex": 3, "adjustMode": "shrink-to-fit"},
            ],
        })

    if locked:
        ico, title, cur_v, tgt_v, unit = locked[0]
        npct = min(99, int(round((cur_v / max(1, tgt_v)) * 100)))
        rows.append({"type": "separator", "margin": "md", "color": "#e2e8f0"})
        rows.append({"type": "text", "text": f"🎯 เหรียญถัดไปที่ใกล้ได้: {ico} {title} ({npct}%)", "size": "xs", "weight": "bold", "color": "#1d4ed8", "margin": "sm", "wrap": True})
        rows.append(_progress_bar(npct, "#2563eb", "#e2e8f0", "7px"))
        rows.append({"type": "text", "text": f"ตอนนี้ {cur_v} / {tgt_v} {unit}", "size": "xxs", "color": "#64748b", "margin": "xs", "wrap": True})

    return {
        "type": "flex",
        "altText": f"🏅 เหรียญรางวัลของคุณ {c['fname']}: ปลดล็อกแล้ว {len(unlocked)}/{len(badges)} เหรียญ",
        "contents": {
            "type": "bubble", "size": "mega",
            "header": {
                "type": "box", "layout": "vertical", "backgroundColor": "#78350f", "paddingAll": "18px",
                "contents": [
                    _pill("ACHIEVEMENTS • TROPHY CASE", "#92400e", "#fde68a"),
                    {"type": "text", "text": f"🏅 เหรียญรางวัลของ {c['fname']}", "color": "#ffffff", "weight": "bold", "size": "lg", "margin": "md", "wrap": True},
                    {"type": "text", "text": f"ปลดล็อกแล้ว {len(unlocked)} จาก {len(badges)} เหรียญ • อันดับ #{c.get('rank') or '-'}", "color": "#fef3c7", "size": "xs", "margin": "xs", "wrap": True},
                ],
            },
            "body": {
                "type": "box", "layout": "vertical", "paddingAll": "16px", "backgroundColor": "#ffffff",
                "contents": rows or [{"type": "text", "text": "เริ่มออกกำลังกายวันนี้เพื่อปลดล็อกเหรียญแรก!", "size": "sm", "color": "#64748b", "wrap": True}],
            },
            "footer": {
                "type": "box", "layout": "horizontal", "spacing": "sm", "paddingAll": "14px", "backgroundColor": "#f8fafc",
                "contents": [
                    {"type": "button", "style": "primary", "color": "#b45309", "height": "sm", "adjustMode": "shrink-to-fit",
                     "action": {"type": "message", "label": "📊 สถิติฉัน", "text": "#สถิติฉัน"}},
                    {"type": "button", "style": "secondary", "height": "sm", "adjustMode": "shrink-to-fit",
                     "action": {"type": "uri", "label": "🌐 ดูครบในเว็บ", "uri": f"{PUBLIC_BASE_URL}/mydata_view"}},
                ],
            },
        },
    }


# ==============================================================================
# FEATURE #9: 7-Day Personalized AI Training Plan Carousel (#ตารางซ้อม)
# ==============================================================================
def build_weekly_training_plan_flex(con, mem_user):
    """Generate a personalized 7-Day AI Training Plan Carousel tailored to the user's real health & fitness."""
    from app.services.line_bot_service import _gather_personal_context

    c = _gather_personal_context(con, mem_user)
    fallback_days = [
        {"day": "วันจันทร์", "focus": "Zone 2 Cardio", "detail": "เดินเร็วหรือวิ่งเหยาะ 35 นาที คุมชีพจรสบายๆ", "mins": 35, "kcal": 260, "color": "#1e3a8a"},
        {"day": "วันอังคาร", "focus": "Upper Body + Core", "detail": "วิดพื้น 3x12, Dumbbell Row 3x12, Plank 3x45 วิ", "mins": 30, "kcal": 220, "color": "#064e3b"},
        {"day": "วันพุธ", "focus": "Active Recovery Walk", "detail": "เดินเก็บก้าว 8,000-10,000 ก้าว + ยืดเหยียด 10 นาที", "mins": 30, "kcal": 190, "color": "#0c4a6e"},
        {"day": "วันพฤหัสบดี", "focus": "Tempo / Interval Run", "detail": "วอร์ม 5 น. + วิ่งเร็วสลับช้า 20 น. + คูลดาวน์ 5 น.", "mins": 30, "kcal": 310, "color": "#7c2d12"},
        {"day": "วันศุกร์", "focus": "Lower Body Strength", "detail": "Squat 3x15, Lunges 3x12, Glute Bridge 3x15", "mins": 30, "kcal": 240, "color": "#312e81"},
        {"day": "วันเสาร์", "focus": "Long Endurance", "detail": "วิ่ง/ปั่น/เดินชันต่อเนื่อง 45-60 นาที เน้นเผาผลาญไขมัน", "mins": 50, "kcal": 400, "color": "#0f766e"},
        {"day": "วันอาทิตย์", "focus": "Mobility & Rest", "detail": "ยืดเหยียดคลายกล้ามเนื้อ 15 นาที + พักฟื้นร่างกาย", "mins": 20, "kcal": 90, "color": "#334155"},
    ]

    plan_days = fallback_days
    try:
        with con.cursor() as cur:
            cur.execute("SELECT set_llm_api_key, set_llm_base_url, set_llm_text_model FROM tb_setting LIMIT 1")
            s = cur.fetchone() or {}
        api_key = (s.get('set_llm_api_key') or os.environ.get('GROQ_API_KEY') or '').strip()
        base_url = (s.get('set_llm_base_url') or 'https://api.groq.com/openai/v1').strip().rstrip('/')
        model = (s.get('set_llm_text_model') or 'openai/gpt-oss-120b').strip()
        if api_key:
            prompt = (
                f"ออกแบบตารางซ้อมออกกำลังกาย 7 วัน (จันทร์-อาทิตย์) เฉพาะบุคคลสำหรับคุณ {c['fname']} "
                f"(อายุ {c.get('age') or 35} ปี, น้ำหนัก {c.get('weight') or 70} kg, ไขมัน {c.get('body_fat') or 25}%, "
                f"ก้าวเฉลี่ย {c.get('steps_7d_avg') or 8000} ก้าว/วัน, ความดัน {c.get('bp') or 'ปกติ'}) "
                "ตอบเป็น JSON object รูปแบบนี้เท่านั้น:\n"
                '{"days":[{"day":"วันจันทร์","focus":"หัวข้อสั้นๆ","detail":"รายละเอียดท่า/เวลาสั้นกระชับไม่เกิน 90 ตัวอักษร","mins":35,"kcal":260}]} (ครบ 7 วัน)'
            )
            r = requests.post(
                f"{base_url}/chat/completions",
                headers={'Authorization': f'Bearer {api_key}', 'Content-Type': 'application/json'},
                json={'model': model, 'messages': [{'role': 'user', 'content': prompt}], 'response_format': {'type': 'json_object'}, 'max_tokens': 900, 'temperature': 0.5},
                timeout=18,
            )
            if r.status_code == 200:
                raw = (r.json().get('choices', [{}])[0].get('message', {}).get('content') or '').strip()
                m_js = re.search(r'\{.*\}', raw, re.DOTALL)
                parsed = json.loads(m_js.group(0) if m_js else raw)
                arr = parsed.get('days') or []
                if len(arr) >= 5:
                    colors = ["#1e3a8a", "#064e3b", "#0c4a6e", "#7c2d12", "#312e81", "#0f766e", "#334155"]
                    plan_days = []
                    for i, d in enumerate(arr[:7]):
                        plan_days.append({
                            "day": str(d.get('day') or f"วันที่ {i+1}").strip()[:24] or f"วันที่ {i+1}",
                            "focus": str(d.get('focus') or 'ออกกำลังกาย').strip()[:36] or 'ออกกำลังกาย',
                            "detail": str(d.get('detail') or 'ออกกำลังกายตามแผน 30 นาที').strip()[:140] or 'ออกกำลังกายตามแผน 30 นาที',
                            "mins": max(5, min(240, int(round(_safe_float(d.get('mins'), 30))))),
                            "kcal": max(30, min(2000, int(round(_safe_float(d.get('kcal'), 220))))),
                            "color": colors[i % len(colors)],
                        })
    except Exception as e:
        logger.warning(f"AI weekly plan fallback used: {e}")

    bubbles = []
    for idx, d in enumerate(plan_days[:7], 1):
        bubbles.append({
            "type": "bubble", "size": "kilo",
            "header": {
                "type": "box", "layout": "vertical", "backgroundColor": d['color'], "paddingAll": "16px",
                "contents": [
                    _pill(f"DAY {idx} / 7 • AI COACH PLAN", "#0f172a", "#f8fafc"),
                    {"type": "text", "text": f"🗓️ {d['day']}", "color": "#ffffff", "weight": "bold", "size": "lg", "margin": "md", "wrap": True},
                    {"type": "text", "text": d['focus'], "color": "#e2e8f0", "size": "xs", "margin": "xs", "wrap": True},
                ],
            },
            "body": {
                "type": "box", "layout": "vertical", "spacing": "sm", "paddingAll": "16px", "backgroundColor": "#ffffff",
                "contents": [
                    {"type": "text", "text": d['detail'], "size": "sm", "color": "#1e293b", "wrap": True},
                    {
                        "type": "box", "layout": "horizontal", "spacing": "sm", "margin": "md",
                        "contents": [
                            _stat_tile("⏱️ เวลา", f"{d['mins']} น.", None, "#eff6ff", "#dbeafe", "#1d4ed8", "#3b82f6"),
                            _stat_tile("🔥 เผาผลาญ", f"~{d['kcal']}", "kcal", "#fff7ed", "#fed7aa", "#ea580c", "#f97316"),
                        ],
                    },
                ],
            },
            "footer": {
                "type": "box", "layout": "vertical", "paddingAll": "12px", "backgroundColor": "#f8fafc",
                "contents": [
                    {"type": "button", "style": "primary", "color": d['color'], "height": "sm", "adjustMode": "shrink-to-fit",
                     "action": {"type": "message", "label": "✅ บันทึกซ้อมวันนี้", "text": f"#ลงข้อมูล {d['mins']} 0 {d['focus']}"}}
                ],
            },
        })

    return {
        "type": "flex",
        "altText": f"🗓️ ตารางซ้อม 7 วันเฉพาะบุคคลของคุณ {c['fname']}",
        "contents": {"type": "carousel", "contents": bubbles},
    }


# ==============================================================================
# FEATURE #10: Voice Message Transcription (LINE Audio -> Groq Whisper)
# ==============================================================================
def transcribe_line_audio(con, token, msg_id):
    """Download LINE audio (.m4a) and transcribe to Thai text using Groq Whisper."""
    if not token or not msg_id:
        return None, "Missing LINE token or message id"
    try:
        r_aud = requests.get(
            f"{LINE_DATA_BASE}/message/{msg_id}/content",
            headers={'Authorization': f'Bearer {token}'},
            timeout=25,
        )
        if r_aud.status_code != 200 or not r_aud.content:
            return None, f"ดาวน์โหลดไฟล์เสียงไม่สำเร็จ (HTTP {r_aud.status_code})"

        with con.cursor() as cur:
            cur.execute("SELECT set_llm_api_key, set_llm_base_url FROM tb_setting LIMIT 1")
            s = cur.fetchone() or {}
        api_key = (s.get('set_llm_api_key') or os.environ.get('GROQ_API_KEY') or '').strip()
        base_url = (s.get('set_llm_base_url') or 'https://api.groq.com/openai/v1').strip().rstrip('/')
        if not api_key:
            return None, "ยังไม่ได้ตั้งค่า LLM API Key สำหรับแปลงเสียง"

        r_tr = requests.post(
            f"{base_url}/audio/transcriptions",
            headers={'Authorization': f'Bearer {api_key}'},
            files={'file': ('voice.m4a', r_aud.content, 'audio/m4a')},
            data={'model': 'whisper-large-v3-turbo', 'language': 'th'},
            timeout=30,
        )
        if r_tr.status_code == 200:
            txt = (r_tr.json().get('text') or '').strip()
            if txt:
                return txt, None
        return None, f"แปลงเสียงไม่สำเร็จ (HTTP {r_tr.status_code})"
    except Exception as e:
        logger.warning(f"transcribe_line_audio error: {e}")
        return None, str(e)


# ==============================================================================
# FEATURE #11: Admin Pending Approval Carousel (#รอตรวจ) + 1-Tap Postback
# ==============================================================================
def build_admin_pending_carousel_flex(con, admin_mem_user):
    """Admin-only Swipeable Carousel of pending workouts with 1-tap Approve / Reject buttons."""
    if not _is_admin_member(con, admin_mem_user):
        return {'type': 'text', 'text': '⛔ คำสั่ง #รอตรวจ สำหรับผู้ดูแลระบบ (Admin) เท่านั้นครับ'}

    with con.cursor() as cur:
        cur.execute("""
            SELECT w.id, w.mem_user, COALESCE(m.mem_fname, w.wo_fname, w.mem_user) AS fname,
                   w.wo_date, w.wo_time, w.wo_distance, w.wo_comment, w.wo_pic
            FROM tb_workout_inputdata w
            LEFT JOIN tb_member m ON LOWER(w.mem_user) = LOWER(m.mem_user)
            WHERE w.wo_checking = 0
            ORDER BY w.wo_date DESC, w.id DESC
            LIMIT 6
        """)
        rows = cur.fetchall() or []

    if not rows:
        return {
            "type": "flex",
            "altText": "✅ ไม่มีรายการออกกำลังกายรอตรวจสอบแล้วครับ!",
            "contents": {
                "type": "bubble", "size": "kilo",
                "header": {
                    "type": "box", "layout": "vertical", "backgroundColor": "#064e3b", "paddingAll": "18px",
                    "contents": [
                        _pill("ADMIN APPROVAL", "#065f46", "#6ee7b7"),
                        {"type": "text", "text": "✅ เคลียร์คิวครบหมดแล้ว!", "color": "#ffffff", "weight": "bold", "size": "lg", "margin": "md", "wrap": True},
                    ],
                },
                "body": {
                    "type": "box", "layout": "vertical", "paddingAll": "16px", "backgroundColor": "#ffffff",
                    "contents": [{"type": "text", "text": "ตอนนี้ไม่มีรายการออกกำลังกายรอตรวจสอบในระบบครับ เยี่ยมมาก!", "size": "sm", "color": "#334155", "wrap": True}],
                },
            },
        }

    bubbles = []
    for r in rows:
        wid = int(r['id'])
        pic_url = _public_url(r.get('wo_pic')) if r.get('wo_pic') else ''
        b = {
            "type": "bubble", "size": "kilo",
            "header": {
                "type": "box", "layout": "vertical", "backgroundColor": "#0f172a", "paddingAll": "14px",
                "contents": [
                    _pill(f"PENDING #{wid}", "#1e293b", "#fbbf24"),
                    {"type": "text", "text": f"👤 {r['fname']} (@{r['mem_user']})", "color": "#ffffff", "weight": "bold", "size": "md", "margin": "sm", "wrap": True},
                    {"type": "text", "text": f"📅 {str(r.get('wo_date') or '-')[:10]}", "color": "#94a3b8", "size": "xs", "wrap": True},
                ],
            },
            "body": {
                "type": "box", "layout": "vertical", "spacing": "sm", "paddingAll": "14px", "backgroundColor": "#ffffff",
                "contents": [
                    {
                        "type": "box", "layout": "horizontal", "spacing": "sm",
                        "contents": [
                            _stat_tile("⏱️ เวลา", f"{r.get('wo_time') or 0} น.", None, "#eff6ff", "#dbeafe", "#1d4ed8", "#3b82f6"),
                            _stat_tile("🏃 ระยะทาง", f"{r.get('wo_distance') or 0} กม.", None, "#ecfdf5", "#d1fae5", "#047857", "#10b981"),
                        ],
                    },
                    {"type": "text", "text": str(r.get('wo_comment') or 'ไม่มีหมายเหตุ')[:100], "size": "xs", "color": "#64748b", "wrap": True},
                ],
            },
            "footer": {
                "type": "box", "layout": "horizontal", "spacing": "sm", "paddingAll": "12px", "backgroundColor": "#f8fafc",
                "contents": [
                    {"type": "button", "style": "primary", "color": "#059669", "height": "sm", "adjustMode": "shrink-to-fit",
                     "action": {"type": "postback", "label": "✅ อนุมัติ", "data": f"action=admin_approve_wo&wo_id={wid}", "displayText": f"อนุมัติ #{wid}"}},
                    {"type": "button", "style": "secondary", "height": "sm", "adjustMode": "shrink-to-fit",
                     "action": {"type": "postback", "label": "❌ ไม่อนุมัติ", "data": f"action=admin_reject_wo&wo_id={wid}", "displayText": f"ไม่อนุมัติ #{wid}"}},
                ],
            },
        }
        if pic_url.startswith('https://'):
            b["hero"] = {"type": "image", "url": pic_url, "size": "full", "aspectRatio": "16:9", "aspectMode": "cover"}
        bubbles.append(b)

    return {
        "type": "flex",
        "altText": f"📋 มีรายการรอตรวจ {len(rows)} รายการ (เลื่อนเพื่ออนุมัติ)",
        "contents": {"type": "carousel", "contents": bubbles},
    }


def handle_admin_approval_postback(con, admin_mem_user, wo_id, approve=True):
    """Execute 1-tap admin workout approval/rejection from LINE postback + write audit log."""
    if not _is_admin_member(con, admin_mem_user):
        return "⛔ เฉพาะผู้ดูแลระบบ (Admin) เท่านั้นที่อนุมัติรายการได้ครับ"

    new_st = 1 if approve else 2
    with con.cursor() as cur:
        cur.execute("SELECT id, mem_user, wo_date, wo_checking FROM tb_workout_inputdata WHERE id = %s LIMIT 1", (int(wo_id),))
        row = cur.fetchone()
        if not row:
            return f"ไม่พบรายการ #{wo_id} ในระบบครับ"
        if int(row.get('wo_checking') or 0) == new_st:
            return f"รายการ #{wo_id} ถูก{'อนุมัติ' if approve else 'ไม่อนุมัติ'}ไปแล้วครับ"
        cur.execute(
            "UPDATE tb_workout_inputdata SET wo_checking = %s, wo_approvedby = %s WHERE id = %s",
            (new_st, admin_mem_user, int(wo_id))
        )
    con.commit()

    try:
        from app.services.engagement_service import log_admin_action
        log_admin_action(
            con, admin_mem_user,
            'APPROVE_WORKOUT' if approve else 'REJECT_WORKOUT',
            'tb_workout_inputdata', str(wo_id),
            f"{'อนุมัติ' if approve else 'ปฏิเสธ'}รายการ #{wo_id} ของ {row['mem_user']} ผ่าน LINE Bot",
            severity='success' if approve else 'danger',
        )
    except Exception:
        pass

    return f"{'✅ อนุมัติ' if approve else '❌ ไม่อนุมัติ'}รายการ #{wo_id} ของ @{row['mem_user']} ({str(row['wo_date'])[:10]}) เรียบร้อยแล้วครับ!"


# ==============================================================================
# FEATURE #12: Admin Official Announcement Flex Card (#ประกาศ <ข้อความ>)
# ==============================================================================
def build_announcement_flex(message_text, author_name='Admin'):
    """Build a sleek 2026 Editorial Official Announcement Flex Card for the Dream Team group."""
    now_lbl = datetime.now().strftime('%d/%m/%Y %H:%M')
    clean_msg = str(message_text or '').strip()[:1200] or 'ประกาศจากผู้ดูแลระบบ'
    clean_author = str(author_name or 'Admin').strip()[:60] or 'Admin'
    return {
        "type": "flex",
        "altText": f"📢 ประกาศ Dream Team: {clean_msg[:80]}",
        "contents": {
            "type": "bubble", "size": "mega",
            "header": {
                "type": "box", "layout": "vertical", "backgroundColor": "#991b1b", "paddingAll": "18px",
                "contents": [
                    _pill("OFFICIAL ANNOUNCEMENT", "#7f1d1d", "#fecaca"),
                    {"type": "text", "text": "📢 ประกาศจาก Dream Team", "color": "#ffffff", "weight": "bold", "size": "lg", "margin": "md", "wrap": True},
                    {"type": "text", "text": f"โดย {clean_author} • {now_lbl}", "color": "#fecaca", "size": "xs", "margin": "xs", "wrap": True},
                ],
            },
            "body": {
                "type": "box", "layout": "vertical", "paddingAll": "18px", "backgroundColor": "#ffffff",
                "contents": [
                    {"type": "text", "text": clean_msg, "size": "md", "color": "#0f172a", "wrap": True},
                ],
            },
            "footer": {
                "type": "box", "layout": "vertical", "paddingAll": "14px", "backgroundColor": "#f8fafc",
                "contents": [
                    {"type": "button", "style": "primary", "color": "#dc2626", "height": "sm", "adjustMode": "shrink-to-fit",
                     "action": {"type": "uri", "label": "🌐 เปิดเว็บ Dream Team", "uri": f"{PUBLIC_BASE_URL}/dashboard"}}
                ],
            },
        },
    }


# ==============================================================================
# FEATURE #7: Real-Time Group Milestone Hype Alert
# ==============================================================================
def check_and_send_milestone_hype(con, mem_user):
    """Push a celebratory Group Hype Flex Card when a member hits a major day milestone (50, 100, 150, 200, 250, 300, 350)."""
    try:
        from app.services.line_bot_service import get_line_bot_config, push_messages, get_notify_route, dispatch_event_notification

        ms_route = get_notify_route('milestone', con=con)
        if ms_route == 'off':
            return
        cfg = get_line_bot_config(con) or {}
        if ms_route == 'line_group' and (not int(cfg.get('bot_enabled') or 0) or not (cfg.get('target_group_id') or '').strip()):
            return
        year = datetime.now().year
        with con.cursor() as cur:
            cur.execute("""
                SELECT COUNT(DISTINCT DATE(wo_date)) AS days
                FROM tb_workout_inputdata
                WHERE LOWER(mem_user) = LOWER(%s) AND YEAR(wo_date) = %s AND wo_checking = 1
            """, (mem_user, year))
            days = int((cur.fetchone() or {}).get('days') or 0)
            if days not in (50, 100, 150, 200, 250, 300, 350):
                return

            ensure_proactive_table(con)
            akey = f"milestone:{year}:{mem_user.lower()}:{days}"
            cur.execute("SELECT id FROM tb_line_proactive_logs WHERE alert_key = %s LIMIT 1", (akey,))
            if cur.fetchone():
                return

            cur.execute("SELECT mem_fname FROM tb_member WHERE LOWER(mem_user) = LOWER(%s) LIMIT 1", (mem_user,))
            fname = ((cur.fetchone() or {}).get('mem_fname') or mem_user).strip()
            cur.execute(
                "INSERT INTO tb_line_proactive_logs (alert_key, line_user_id, alert_type) VALUES (%s, %s, 'milestone')",
                (akey, mem_user[:100])
            )
        con.commit()

        flex = {
            "type": "flex",
            "altText": f"🎉 ยินดีด้วย! คุณ {fname} สะสมครบ {days} วันในปี {year} แล้ว!",
            "contents": {
                "type": "bubble", "size": "kilo",
                "header": {
                    "type": "box", "layout": "vertical", "backgroundColor": "#78350f", "paddingAll": "18px",
                    "contents": [
                        _pill(f"MILESTONE UNLOCKED • {year}", "#92400e", "#fde68a"),
                        {"type": "text", "text": f"🎉 ครบ {days} วันแล้ว!", "color": "#ffffff", "weight": "bold", "size": "xl", "margin": "md", "wrap": True},
                        {"type": "text", "text": f"ขอปรบมือดังๆ ให้คุณ {fname} สุดยอดวินัย!", "color": "#fef3c7", "size": "xs", "margin": "xs", "wrap": True},
                    ],
                },
                "body": {
                    "type": "box", "layout": "vertical", "paddingAll": "16px", "backgroundColor": "#ffffff",
                    "contents": [
                        {"type": "text", "text": f"คุณ {fname} เดินทางมาถึงหลักไมล์ {days} วันในปี {year} เรียบร้อยแล้ว เพื่อนๆ ทีม Dream Team สู้ต่อไปด้วยกันครับ! 🔥🏆", "size": "sm", "color": "#1e293b", "wrap": True}
                    ],
                },
            },
        }
        if ms_route in ('line_group', 'both') and int(cfg.get('bot_enabled') or 0) and (cfg.get('target_group_id') or '').strip():
            push_messages(cfg['target_group_id'], [flex], event_type='milestone_hype', con=con)
        if ms_route in ('inapp', 'both'):
            dispatch_event_notification(
                'milestone',
                title=f"🎉 ครบ {days} วันแล้ว! ({fname})",
                message_text=f"คุณ {fname} สะสมวันออกกำลังกายครบ {days} วันในปี {year} แล้ว!",
                target_url='/dashboard',
                created_by='Milestone_Bot',
                con=con,
                channel_override='inapp',
            )
    except Exception as e:
        logger.warning(f"check_and_send_milestone_hype error: {e}")


# ==============================================================================
# FEATURES #4 & #8: Proactive Scheduler (19:00 Streak Rescue + Monday 08:00 Briefing)
# ==============================================================================
def _run_streak_rescue_once(con):
    """At 19:00 daily: DM verified users who have a >=3-day streak ending yesterday and haven't logged today."""
    from app.services.line_bot_service import (
        get_line_bot_config, push_messages, _gather_personal_context,
        build_contextual_quick_reply, get_notify_route,
    )

    route = get_notify_route('streak_rescue', con=con)
    if route == 'off':
        return
    cfg = get_line_bot_config(con) or {}
    if route == 'line_group' and not int(cfg.get('bot_enabled') or 0):
        return
    ensure_proactive_table(con)
    today_str = date.today().isoformat()

    with con.cursor() as cur:
        cur.execute("""
            SELECT line_user_id, mem_user
            FROM tb_line_member_links
            WHERE is_verified = 1 AND mem_user IS NOT NULL AND mem_user != ''
        """)
        links = cur.fetchall() or []

    for lk in links:
        luid = lk['line_user_id']
        muser = lk['mem_user']
        akey = f"streak_rescue:{today_str}:{luid}"
        with con.cursor() as cur:
            cur.execute("SELECT id FROM tb_line_proactive_logs WHERE alert_key = %s LIMIT 1", (akey,))
            if cur.fetchone():
                continue
            cur.execute(
                "SELECT COUNT(*) AS cnt FROM tb_workout_inputdata WHERE LOWER(mem_user) = LOWER(%s) AND DATE(wo_date) = %s AND wo_checking IN (0, 1)",
                (muser, today_str)
            )
            if int((cur.fetchone() or {}).get('cnt') or 0) > 0:
                continue

        pc = _gather_personal_context(con, muser)
        streak = int(pc.get('streak_days') or 0)
        if streak < 3:
            continue

        flex = {
            "type": "flex",
            "altText": f"🔥 ระวัง! สตรีค {streak} วันติดของคุณ {pc['fname']} กำลังจะขาดคืนนี้!",
            "contents": {
                "type": "bubble", "size": "kilo",
                "header": {
                    "type": "box", "layout": "vertical", "backgroundColor": "#9a3412", "paddingAll": "18px",
                    "contents": [
                        _pill("STREAK RESCUE ALERT", "#7c2d12", "#fed7aa"),
                        {"type": "text", "text": f"🔥 สตรีค {streak} วันกำลังจะขาด!", "color": "#ffffff", "weight": "bold", "size": "lg", "margin": "md", "wrap": True},
                        {"type": "text", "text": f"คุณ {pc['fname']} ยังไม่ได้ส่งผลออกกำลังกายวันนี้ครับ", "color": "#ffedd5", "size": "xs", "margin": "xs", "wrap": True},
                    ],
                },
                "body": {
                    "type": "box", "layout": "vertical", "paddingAll": "16px", "backgroundColor": "#ffffff",
                    "contents": [
                        {"type": "text", "text": "เหลือเวลาอีกไม่กี่ชั่วโมงก่อนเที่ยงคืน! ลองเดินเร็วหรือออกกำลังกาย 30 นาทีแล้วส่งรูปมาในแชทนี้เพื่อรักษาสตรีคกันครับ 💪", "size": "sm", "color": "#1e293b", "wrap": True}
                    ],
                },
                "footer": {
                    "type": "box", "layout": "horizontal", "spacing": "sm", "paddingAll": "14px", "backgroundColor": "#f8fafc",
                    "contents": [
                        {"type": "button", "style": "primary", "color": "#ea580c", "height": "sm", "adjustMode": "shrink-to-fit",
                         "action": {"type": "message", "label": "🎲 สุ่มภารกิจ 20 น.", "text": "#ภารกิจ"}},
                        {"type": "button", "style": "secondary", "height": "sm", "adjustMode": "shrink-to-fit",
                         "action": {"type": "uri", "label": "ลงข้อมูล", "uri": f"{PUBLIC_BASE_URL}/workout_input"}},
                    ],
                },
            },
        }
        sent_any = False
        if route in ('line_group', 'both') and int(cfg.get('bot_enabled') or 0):
            code, _ = push_messages(luid, [flex], quick_reply=build_contextual_quick_reply('plan', True), event_type='streak_rescue', con=con)
            if code == 200:
                sent_any = True
        if route in ('inapp', 'both'):
            try:
                from app.services.web_push import send_browser_push_async
                send_browser_push_async(
                    title=f"🔥 สตรีค {streak} วันกำลังจะขาด!",
                    body=f"คุณ {pc['fname']} ยังไม่ได้ส่งผลออกกำลังกายวันนี้ เหลือเวลาอีกไม่กี่ชั่วโมงก่อนเที่ยงคืน!",
                    target_url='/workout_input',
                    target_users=[muser],
                    created_by='Streak_Rescue_Bot',
                )
                sent_any = True
            except Exception as _pe:
                logger.warning(f"streak_rescue inapp push failed: {_pe}")
        if sent_any:
            with con.cursor() as cur:
                cur.execute(
                    "INSERT IGNORE INTO tb_line_proactive_logs (alert_key, line_user_id, alert_type) VALUES (%s, %s, 'streak_rescue')",
                    (akey, luid[:100])
                )
            con.commit()


def _run_weekly_briefing_once(con):
    """On Monday 08:00: Send each verified member a personal Weekly Morning Briefing Flex Card."""
    from app.services.line_bot_service import (
        get_line_bot_config, push_messages, _gather_personal_context,
        build_contextual_quick_reply, get_notify_route,
    )

    route = get_notify_route('streak_rescue', con=con)
    if route == 'off':
        return
    cfg = get_line_bot_config(con) or {}
    if route == 'line_group' and not int(cfg.get('bot_enabled') or 0):
        return
    ensure_proactive_table(con)
    wk_key = date.today().strftime('%Y-W%W')

    with con.cursor() as cur:
        cur.execute("""
            SELECT line_user_id, mem_user
            FROM tb_line_member_links
            WHERE is_verified = 1 AND mem_user IS NOT NULL AND mem_user != ''
        """)
        links = cur.fetchall() or []

    for lk in links:
        luid = lk['line_user_id']
        muser = lk['mem_user']
        akey = f"weekly_brief:{wk_key}:{luid}"
        with con.cursor() as cur:
            cur.execute("SELECT id FROM tb_line_proactive_logs WHERE alert_key = %s LIMIT 1", (akey,))
            if cur.fetchone():
                continue
            cur.execute("""
                SELECT COUNT(DISTINCT DATE(wo_date)) AS wk_days, ROUND(COALESCE(SUM(wo_time), 0), 0) AS wk_mins
                FROM tb_workout_inputdata
                WHERE LOWER(mem_user) = LOWER(%s) AND DATE(wo_date) >= DATE_SUB(CURDATE(), INTERVAL 7 DAY) AND wo_checking IN (0, 1)
            """, (muser,))
            wk = cur.fetchone() or {}

        pc = _gather_personal_context(con, muser)
        flex = {
            "type": "flex",
            "altText": f"🌅 สรุปสัปดาห์ของคุณ {pc['fname']}: ออก {int(wk.get('wk_days') or 0)} วัน • ก้าวเฉลี่ย {pc.get('steps_7d_avg', 0):,}",
            "contents": {
                "type": "bubble", "size": "mega",
                "header": {
                    "type": "box", "layout": "vertical", "backgroundColor": "#0f172a", "paddingAll": "18px",
                    "contents": [
                        _pill(f"WEEKLY BRIEFING • {wk_key}", "#1e293b", "#38bdf8"),
                        {"type": "text", "text": f"🌅 สวัสดีเช้าวันจันทร์ คุณ {pc['fname']}", "color": "#ffffff", "weight": "bold", "size": "lg", "margin": "md", "wrap": True},
                        {"type": "text", "text": f"สรุปผลงาน 7 วันที่ผ่านมา • อันดับทีม #{pc.get('rank') or '-'}", "color": "#94a3b8", "size": "xs", "margin": "xs", "wrap": True},
                    ],
                },
                "body": {
                    "type": "box", "layout": "vertical", "spacing": "sm", "paddingAll": "16px", "backgroundColor": "#ffffff",
                    "contents": [
                        {
                            "type": "box", "layout": "horizontal", "spacing": "sm",
                            "contents": [
                                _stat_tile("ออก 7 วันล่าสุด", f"{int(wk.get('wk_days') or 0)} วัน", f"{int(wk.get('wk_mins') or 0)} นาที", "#eff6ff", "#dbeafe", "#1d4ed8", "#3b82f6"),
                                _stat_tile("👟 ก้าวเฉลี่ย", f"{pc.get('steps_7d_avg', 0):,}", "ก้าว / วัน", "#f0f9ff", "#bae6fd", "#0369a1", "#0284c7"),
                            ],
                        },
                        {"type": "text", "text": "สัปดาห์ใหม่นี้ลุยไปด้วยกันครับ! กดปุ่มด้านล่างเพื่อดูตารางซ้อม 7 วันจากโค้ช AI ได้เลย 💪", "size": "xs", "color": "#475569", "wrap": True, "margin": "sm"},
                    ],
                },
                "footer": {
                    "type": "box", "layout": "horizontal", "spacing": "sm", "paddingAll": "14px", "backgroundColor": "#f8fafc",
                    "contents": [
                        {"type": "button", "style": "primary", "color": "#2563eb", "height": "sm", "adjustMode": "shrink-to-fit",
                         "action": {"type": "message", "label": "🗓️ ตารางซ้อม 7 วัน", "text": "#ตารางซ้อม"}},
                        {"type": "button", "style": "secondary", "height": "sm", "adjustMode": "shrink-to-fit",
                         "action": {"type": "message", "label": "📊 สถิติฉัน", "text": "#สถิติฉัน"}},
                    ],
                },
            },
        }
        sent_any = False
        if route in ('line_group', 'both') and int(cfg.get('bot_enabled') or 0):
            code, _ = push_messages(luid, [flex], quick_reply=build_contextual_quick_reply('plan', True), event_type='weekly_briefing', con=con)
            if code == 200:
                sent_any = True
        if route in ('inapp', 'both'):
            try:
                from app.services.web_push import send_browser_push_async
                send_browser_push_async(
                    title=f"🌅 สรุปสัปดาห์ของคุณ {pc['fname']}",
                    body=f"7 วันที่ผ่านมาออก {int(wk.get('wk_days') or 0)} วัน ({int(wk.get('wk_mins') or 0)} นาที) • ก้าวเฉลี่ย {pc.get('steps_7d_avg', 0):,}/วัน",
                    target_url='/dashboard',
                    target_users=[muser],
                    created_by='Weekly_Briefing_Bot',
                )
                sent_any = True
            except Exception as _pe:
                logger.warning(f"weekly_briefing inapp push failed: {_pe}")
        if sent_any:
            with con.cursor() as cur:
                cur.execute(
                    "INSERT IGNORE INTO tb_line_proactive_logs (alert_key, line_user_id, alert_type) VALUES (%s, %s, 'weekly_briefing')",
                    (akey, luid[:100])
                )
            con.commit()


def start_line_proactive_worker():
    """Background daemon running Streak Rescue (19:00 daily) and Weekly Briefing (Monday 08:00)."""
    global _PROACTIVE_WORKER_STARTED
    with _PROACTIVE_LOCK:
        if _PROACTIVE_WORKER_STARTED:
            return
        _PROACTIVE_WORKER_STARTED = True

    def _loop():
        while True:
            time.sleep(60)
            now = datetime.now()
            con = None
            try:
                if now.hour == 19 and now.minute < 10:
                    con = get_db_connection()
                    if con:
                        _run_streak_rescue_once(con)
                elif now.weekday() == 0 and now.hour == 8 and now.minute < 10:
                    con = get_db_connection()
                    if con:
                        _run_weekly_briefing_once(con)
            except Exception as e:
                logger.error(f"LineProactiveWorker error: {e}")
            finally:
                if con:
                    close_db_connection(con)

    t = threading.Thread(target=_loop, name="LineProactiveWorker", daemon=True)
    t.start()
    logger.info("LINE Proactive Worker (Streak Rescue + Weekly Briefing) started.")
