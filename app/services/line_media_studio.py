"""
LINE Chatbot Media Studio:
1. Food Photo Upload -> Vision LLM Nutrition Analysis -> Save to tb_nutrition_meals -> Modern Flex Card
2. Face & Body Transformation Photo Upload -> Auto-Align/Crop -> Save to tb_face_daily -> Modern Flex Card
3. Per-user Upload Mode State (tb_line_upload_modes) with 10-minute auto-expiry
"""
import io
import json
import logging
import os
import re
import shutil
import uuid
from datetime import date, datetime, timedelta
from urllib.parse import quote as _url_quote

from PIL import Image, ImageOps


def _safe_float(val, default=0.0):
    """Safely parse numeric values from LLM JSON responses (handles strings like '450 kcal')."""
    if val is None:
        return default
    if isinstance(val, (int, float)):
        return float(val)
    s = str(val).strip()
    if not s or s.lower() in ('null', 'none', 'n/a', '-'):
        return default
    try:
        return float(s.replace(',', ''))
    except ValueError:
        m = re.search(r'-?\d+(?:\.\d+)?', s.replace(',', ''))
        return float(m.group(0)) if m else default

logger = logging.getLogger(__name__)

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
NUTRITION_UPLOAD_ROOT = os.path.join(PROJECT_ROOT, 'static', 'uploads', 'nutrition')
HEALTH_UPLOAD_ROOT = os.path.join(PROJECT_ROOT, 'static', 'uploads', 'health')
LINE_CHAT_ROOT = os.path.join(PROJECT_ROOT, 'static', 'uploads', 'line_chat')
PUBLIC_BASE_URL = 'https://dreamteam.nutthawut.dev'

_mode_table_ready = False


def ensure_line_upload_mode_table(con):
    global _mode_table_ready
    if _mode_table_ready:
        return
    with con.cursor() as cur:
        cur.execute("""
            CREATE TABLE IF NOT EXISTS tb_line_upload_modes (
                line_user_id VARCHAR(100) PRIMARY KEY,
                mode VARCHAR(24) NOT NULL,
                meta_json TEXT DEFAULT NULL,
                expires_at DATETIME NOT NULL,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
        """)
    con.commit()
    _mode_table_ready = True


def set_user_upload_mode(con, line_user_id, mode, meta=None, ttl_minutes=10):
    """Set an active image upload mode ('food', 'face', 'body') for a LINE user."""
    if not line_user_id or not mode:
        return
    ensure_line_upload_mode_table(con)
    exp = (datetime.now() + timedelta(minutes=ttl_minutes)).strftime('%Y-%m-%d %H:%M:%S')
    meta_str = json.dumps(meta or {}, ensure_ascii=False)
    with con.cursor() as cur:
        cur.execute("""
            INSERT INTO tb_line_upload_modes (line_user_id, mode, meta_json, expires_at)
            VALUES (%s, %s, %s, %s)
            ON DUPLICATE KEY UPDATE mode = VALUES(mode), meta_json = VALUES(meta_json), expires_at = VALUES(expires_at)
        """, (line_user_id[:100], mode[:24], meta_str, exp))
    con.commit()


def get_user_upload_mode(con, line_user_id):
    """Return (mode, meta_dict) if user has a non-expired upload mode, else (None, {})."""
    if not line_user_id:
        return None, {}
    ensure_line_upload_mode_table(con)
    with con.cursor() as cur:
        cur.execute(
            "SELECT mode, meta_json FROM tb_line_upload_modes WHERE line_user_id = %s AND expires_at >= NOW() LIMIT 1",
            (line_user_id[:100],)
        )
        row = cur.fetchone()
    if not row:
        return None, {}
    meta = {}
    if row.get('meta_json'):
        try:
            meta = json.loads(row['meta_json'])
        except Exception:
            meta = {}
    return row.get('mode'), meta


def clear_user_upload_mode(con, line_user_id):
    if not line_user_id:
        return
    ensure_line_upload_mode_table(con)
    with con.cursor() as cur:
        cur.execute("DELETE FROM tb_line_upload_modes WHERE line_user_id = %s", (line_user_id[:100],))
    con.commit()


def _public_url(rel_path):
    if not rel_path:
        return ''
    s = str(rel_path).strip()
    if s.startswith(('http://', 'https://')):
        return s
    return f"{PUBLIC_BASE_URL}/{_url_quote(s.lstrip('/'), safe='/')}"


def _pill(text, bg="#1e293b", color="#38bdf8"):
    return {
        "type": "box", "layout": "horizontal",
        "contents": [{
            "type": "box", "layout": "vertical", "backgroundColor": bg, "cornerRadius": "99px",
            "paddingStart": "10px", "paddingEnd": "10px", "paddingTop": "3px", "paddingBottom": "3px", "flex": 0,
            "contents": [{"type": "text", "text": str(text or "-"), "size": "xxs", "weight": "bold", "color": color, "adjustMode": "shrink-to-fit"}],
        }],
    }


def _stat_tile(label, value, sub=None, bg="#f8fafc", border="#e2e8f0", val_color="#0f172a", lbl_color="#64748b", sub_color="#64748b"):
    items = [
        {"type": "text", "text": str(label or "-"), "size": "xxs", "weight": "bold", "color": lbl_color, "adjustMode": "shrink-to-fit"},
        {"type": "text", "text": str(value if value not in (None, "") else "-"), "size": "lg", "weight": "bold", "color": val_color, "margin": "xs", "adjustMode": "shrink-to-fit"},
    ]
    if sub:
        items.append({"type": "text", "text": str(sub), "size": "xxs", "color": sub_color, "margin": "xs", "wrap": True})
    return {
        "type": "box", "layout": "vertical", "backgroundColor": bg, "borderWidth": "1px", "borderColor": border,
        "cornerRadius": "16px", "paddingAll": "11px", "flex": 1, "contents": items,
    }


def _progress_bar(pct, fill_color="#10b981", track_color="#e2e8f0", height="7px"):
    clamped = max(3, min(100, int(round(float(pct or 0)))))
    return {
        "type": "box", "layout": "vertical", "backgroundColor": track_color, "height": height, "cornerRadius": "99px", "margin": "sm",
        "contents": [{
            "type": "box", "layout": "vertical", "backgroundColor": fill_color, "height": height, "width": f"{clamped}%", "cornerRadius": "99px",
            "contents": [{"type": "filler"}],
        }],
    }


def _default_meal_type_now():
    h = datetime.now().hour
    if 5 <= h < 11:
        return 'breakfast'
    if 11 <= h < 15:
        return 'lunch'
    if 15 <= h < 17:
        return 'snack'
    if 17 <= h < 22:
        return 'dinner'
    return 'snack'


def build_mode_prompt_flex(mode, meta=None):
    """Build a 2026 Editorial Prompt Card when user enters Food / Health / Face / Body upload mode."""
    meta = meta or {}
    if mode == 'health':
        return {
            "type": "flex",
            "altText": "🩺 พร้อมรับรูปผลตรวจสุขภาพแล้ว! ส่งรูปหน้าจอเครื่องชั่งหรือเครื่องวัดความดันได้เลย",
            "contents": {
                "type": "bubble", "size": "kilo",
                "header": {
                    "type": "box", "layout": "vertical", "backgroundColor": "#064e3b", "paddingAll": "18px",
                    "contents": [
                        _pill("AI HEALTH SCANNER • ACTIVE 10 MIN", "#065f46", "#6ee7b7"),
                        {"type": "text", "text": "🩺 โหมดสแกนผลสุขภาพเปิดแล้ว", "color": "#ffffff", "weight": "bold", "size": "lg", "margin": "md", "wrap": True},
                        {"type": "text", "text": "ส่งรูปหน้าจอเครื่องชั่ง (Tanita/Xiaomi) หรือเครื่องวัดความดันได้เลย", "color": "#a7f3d0", "size": "xs", "margin": "xs", "wrap": True},
                    ],
                },
                "body": {
                    "type": "box", "layout": "vertical", "spacing": "sm", "paddingAll": "16px", "backgroundColor": "#ffffff",
                    "contents": [
                        {"type": "text", "text": "• AI อ่านค่าน้ำหนัก, ไขมัน %, กล้ามเนื้อ, ไขมันช่องท้อง, BMR และความดัน (BP)", "size": "sm", "color": "#1e293b", "wrap": True},
                        {"type": "text", "text": "• บันทึกเข้าเว็บหน้า Health อัตโนมัติ พร้อมแจ้งเตือนหากความดันสูงผิดปกติ", "size": "sm", "color": "#1e293b", "wrap": True},
                    ],
                },
                "footer": {
                    "type": "box", "layout": "horizontal", "spacing": "sm", "paddingAll": "14px", "backgroundColor": "#f8fafc",
                    "contents": [
                        {"type": "button", "style": "secondary", "height": "sm", "adjustMode": "shrink-to-fit",
                         "action": {"type": "message", "label": "🩺 ดูผลล่าสุด", "text": "#สุขภาพ"}},
                        {"type": "button", "style": "secondary", "height": "sm", "adjustMode": "shrink-to-fit",
                         "action": {"type": "message", "label": "❌ ยกเลิกโหมด", "text": "#ยกเลิกโหมด"}},
                    ],
                },
            },
        }
    if mode == 'food':
        return {
            "type": "flex",
            "altText": "🍽️ พร้อมรับรูปอาหารแล้ว! ส่งรูปจานอาหารหรือฉลากโภชนาการเข้ามาได้เลย",
            "contents": {
                "type": "bubble", "size": "kilo",
                "header": {
                    "type": "box", "layout": "vertical", "backgroundColor": "#14532d", "paddingAll": "18px",
                    "contents": [
                        _pill("AI FOOD SCANNER • ACTIVE 10 MIN", "#166534", "#86efac"),
                        {"type": "text", "text": "🍽️ โหมดวิเคราะห์อาหารเปิดแล้ว", "color": "#ffffff", "weight": "bold", "size": "lg", "margin": "md", "wrap": True},
                        {"type": "text", "text": "ส่งรูปอาหารหรือฉลากโภชนาการเข้ามาในแชทนี้ได้เลยครับ", "color": "#bbf7d0", "size": "xs", "margin": "xs", "wrap": True},
                    ],
                },
                "body": {
                    "type": "box", "layout": "vertical", "spacing": "sm", "paddingAll": "16px", "backgroundColor": "#ffffff",
                    "contents": [
                        {"type": "text", "text": "• AI จะวิเคราะห์แคลอรี, โปรตีน, คาร์บ, ไขมัน, น้ำตาล และโซเดียม", "size": "sm", "color": "#1e293b", "wrap": True},
                        {"type": "text", "text": "• บันทึกลงหน้า Nutrition บนเว็บให้อัตโนมัติพร้อมสรุปแคลอรีวันนี้", "size": "sm", "color": "#1e293b", "wrap": True},
                        {"type": "text", "text": "• รองรับทั้งอาหารจานเดียว, กับข้าว, เครื่องดื่ม และฉลากโภชนาการ", "size": "xs", "color": "#64748b", "wrap": True},
                    ],
                },
                "footer": {
                    "type": "box", "layout": "horizontal", "spacing": "sm", "paddingAll": "14px", "backgroundColor": "#f8fafc",
                    "contents": [
                        {"type": "button", "style": "secondary", "height": "sm", "adjustMode": "shrink-to-fit",
                         "action": {"type": "message", "label": "🥗 เป้าแคลอรี", "text": "#โภชนาการ"}},
                        {"type": "button", "style": "secondary", "height": "sm", "adjustMode": "shrink-to-fit",
                         "action": {"type": "message", "label": "❌ ยกเลิกโหมด", "text": "#ยกเลิกโหมด"}},
                    ],
                },
            },
        }

    is_body = (mode == 'body')
    title = "🧍 โหมด Body Transformation เปิดแล้ว" if is_body else "✨ โหมด Face Transformation เปิดแล้ว"
    pill_txt = "BODY STUDIO • ACTIVE 10 MIN" if is_body else "FACE STUDIO • ACTIVE 10 MIN"
    hdr_bg = "#312e81" if is_body else "#1e3a8a"
    pill_bg = "#3730a3" if is_body else "#1d4ed8"
    pill_col = "#c7d2fe" if is_body else "#bfdbfe"
    tip1 = (
        "• ส่งรูปเต็มตัวหรือครึ่งตัวหน้าตรงเข้ามาได้เลย ระบบจัดแนวและครอป 4:5 อัตโนมัติ"
        if is_body else
        "• ส่งรูปเซลฟี่ใบหน้าตรงเข้ามาได้เลย ระบบจัดแนวระดับสายตาและครอป 4:5 อัตโนมัติ"
    )
    target_date = meta.get('photo_date') or date.today().isoformat()
    return {
        "type": "flex",
        "altText": f"{title} — ส่งรูปเข้ามาได้เลยครับ!",
        "contents": {
            "type": "bubble", "size": "kilo",
            "header": {
                "type": "box", "layout": "vertical", "backgroundColor": hdr_bg, "paddingAll": "18px",
                "contents": [
                    _pill(pill_txt, pill_bg, pill_col),
                    {"type": "text", "text": title, "color": "#ffffff", "weight": "bold", "size": "lg", "margin": "md", "wrap": True},
                    {"type": "text", "text": f"สำหรับวันที่ {target_date} • ซิงก์เข้าเว็บ Studio อัตโนมัติ", "color": pill_col, "size": "xs", "margin": "xs", "wrap": True},
                ],
            },
            "body": {
                "type": "box", "layout": "vertical", "spacing": "sm", "paddingAll": "16px", "backgroundColor": "#ffffff",
                "contents": [
                    {"type": "text", "text": tip1, "size": "sm", "color": "#1e293b", "wrap": True},
                    {"type": "text", "text": "• ดึงน้ำหนักล่าสุดจาก Health มาผูกกับรูปวันนี้อัตโนมัติ", "size": "sm", "color": "#1e293b", "wrap": True},
                    {"type": "text", "text": "• พร้อมนำไปสร้างคลิป Timelapse / Before-After บนเว็บทันที", "size": "xs", "color": "#64748b", "wrap": True},
                ],
            },
            "footer": {
                "type": "box", "layout": "horizontal", "spacing": "sm", "paddingAll": "14px", "backgroundColor": "#f8fafc",
                "contents": [
                    {"type": "button", "style": "secondary", "height": "sm", "adjustMode": "shrink-to-fit",
                     "action": {"type": "message", "label": "✨ สลับส่งหน้า" if is_body else "🧍 สลับส่งหุ่น", "text": "#ส่งหน้า" if is_body else "#ส่งหุ่น"}},
                    {"type": "button", "style": "secondary", "height": "sm", "adjustMode": "shrink-to-fit",
                     "action": {"type": "message", "label": "❌ ยกเลิกโหมด", "text": "#ยกเลิกโหมด"}},
                ],
            },
        },
    }


def process_line_food_image(con, mem_user, abs_img_path, text_hint='', meal_type=None):
    """Analyze a LINE food photo with Vision LLM, save to tb_nutrition_meals, and return (meal_dict, flex_card)."""
    from app.services.nutrition_service import ensure_nutrition_tables, analyze_food_with_llm

    ensure_nutrition_tables(con)
    if not abs_img_path or not os.path.exists(abs_img_path):
        return None, None, "ไม่พบไฟล์รูปภาพอาหาร"

    with open(abs_img_path, 'rb') as f:
        img_bytes = f.read()

    mtype = meal_type or _default_meal_type_now()
    result, err = analyze_food_with_llm(con, image_bytes=img_bytes, text_hint=text_hint, meal_type=mtype)
    if err or not result:
        return None, None, err or "ไม่สามารถวิเคราะห์ภาพอาหารได้"

    # Copy image into static/uploads/nutrition/ so web Nutrition page displays it cleanly
    safe_user = ''.join(c for c in str(mem_user) if c.isalnum() or c in ('_', '-')) or 'member'
    os.makedirs(NUTRITION_UPLOAD_ROOT, exist_ok=True)
    nutr_fname = f"line_{safe_user}_{date.today().strftime('%Y%m%d')}_{uuid.uuid4().hex[:8]}.jpg"
    nutr_abs = os.path.join(NUTRITION_UPLOAD_ROOT, nutr_fname)
    try:
        with Image.open(io.BytesIO(img_bytes)) as im:
            im = ImageOps.exif_transpose(im).convert('RGB')
            if max(im.size) > 1280:
                im.thumbnail((1280, 1280), Image.Resampling.LANCZOS)
            im.save(nutr_abs, format='JPEG', quality=86, optimize=True)
        rel_img = f"static/uploads/nutrition/{nutr_fname}"
    except Exception:
        shutil.copy2(abs_img_path, nutr_abs)
        rel_img = f"static/uploads/nutrition/{nutr_fname}"

    today_str = date.today().isoformat()
    food_name = str(result.get('meal_name') or 'เมนูอาหาร (LINE AI)').strip()[:250] or 'เมนูอาหาร (LINE AI)'
    src_type = str(result.get('detected_type') or 'food_photo').strip()[:30]
    cal = max(0, int(round(_safe_float(result.get('calories'), 0))))
    pro = max(0.0, round(_safe_float(result.get('protein_g'), 0), 1))
    carb = max(0.0, round(_safe_float(result.get('carbs_g'), 0), 1))
    fat = max(0.0, round(_safe_float(result.get('fat_g'), 0), 1))
    sugar = max(0.0, round(_safe_float(result.get('sugar_g'), 0), 1))
    sodium = max(0.0, round(_safe_float(result.get('sodium_mg'), 0), 0))
    fiber = max(0.0, round(_safe_float(result.get('fiber_g'), 0), 1))
    serving = str(result.get('serving_desc') or '').strip()[:155]
    score = max(1, min(10, int(round(_safe_float(result.get('health_score'), 7)))))
    advice = str(result.get('ai_advice') or '').strip()[:480]
    items_json = json.dumps(result.get('items') or [], ensure_ascii=False)

    with con.cursor() as cur:
        cur.execute("SELECT mem_fname FROM tb_member WHERE LOWER(mem_user) = LOWER(%s) LIMIT 1", (mem_user,))
        m_row = cur.fetchone() or {}
        fname_lookup = (m_row.get('mem_fname') or mem_user).strip()

        cur.execute("""
            INSERT INTO tb_nutrition_meals
                (mem_user, meal_date, meal_type, food_name, source_type,
                 calories, protein_g, carbs_g, fat_g, sugar_g, sodium_mg, fiber_g,
                 serving_desc, items_json, health_score, ai_advice, image_path)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        """, (
            mem_user, today_str, mtype, food_name, src_type,
            cal, pro, carb, fat, sugar, sodium, fiber,
            serving, items_json, score, advice, rel_img,
        ))
        meal_id = cur.lastrowid

        # Compute today's total calories & target
        cur.execute("""
            SELECT COALESCE(SUM(calories), 0) AS tot_cal, COALESCE(SUM(protein_g), 0) AS tot_pro, COUNT(*) AS cnt
            FROM tb_nutrition_meals
            WHERE LOWER(mem_user) = LOWER(%s) AND meal_date = %s
        """, (mem_user, today_str))
        day_sum = cur.fetchone() or {}

        cur.execute(
            "SELECT daily_calorie_target FROM tb_nutrition_profile WHERE LOWER(mem_user) = LOWER(%s) LIMIT 1",
            (mem_user,)
        )
        prof = cur.fetchone() or {}
        if prof.get('daily_calorie_target'):
            cal_target = max(1000, int(prof['daily_calorie_target']))
        else:
            cur.execute("""
                SELECT weight, bmr FROM tb_health_data
                WHERE LOWER(mem_fname) IN (LOWER(%s), LOWER(%s))
                ORDER BY (health_status = 1) DESC, recorded_at DESC LIMIT 1
            """, (mem_user, fname_lookup))
            h_row = cur.fetchone() or {}
            bmr_est = int(h_row.get('bmr') or round(10 * float(h_row.get('weight') or 70) + 625))
            cal_target = max(1300, int(round(bmr_est * 1.42)) - 450)
    con.commit()

    meal_record = {
        'id': meal_id,
        'food_name': food_name,
        'meal_type': mtype,
        'serving_desc': serving,
        'calories': cal,
        'protein_g': pro,
        'carbs_g': carb,
        'fat_g': fat,
        'sugar_g': sugar,
        'sodium_mg': sodium,
        'fiber_g': fiber,
        'health_score': score,
        'ai_advice': advice,
        'image_url': _public_url(rel_img),
        'today_total_cal': int(day_sum.get('tot_cal') or cal),
        'today_total_pro': round(float(day_sum.get('tot_pro') or pro), 1),
        'today_meals_count': int(day_sum.get('cnt') or 1),
        'cal_target': cal_target,
    }
    flex = build_food_analysis_flex(meal_record)
    return meal_record, flex, None


def build_food_analysis_flex(m):
    """Build a 2026 Editorial Food Analysis Flex Card with food hero image, macros, health score & daily progress."""
    meal_th = {'breakfast': 'มื้อเช้า', 'lunch': 'มื้อกลางวัน', 'dinner': 'มื้อเย็น', 'snack': 'ของว่าง'}.get(m.get('meal_type'), 'มื้ออาหาร')
    score = int(m.get('health_score') or 7)
    score_col = "#10b981" if score >= 8 else ("#f59e0b" if score >= 5 else "#ef4444")
    tot_cal = int(m.get('today_total_cal') or m.get('calories') or 0)
    target = max(1, int(m.get('cal_target') or 2000))
    pct = min(100, int(round((tot_cal / target) * 100)))
    bar_col = "#ef4444" if tot_cal > target else "#10b981"

    bubble = {
        "type": "bubble",
        "size": "mega",
        "header": {
            "type": "box", "layout": "vertical", "backgroundColor": "#14532d", "paddingAll": "16px",
            "contents": [
                _pill(f"AI NUTRITION • {meal_th} • SCORE {score}/10", "#166534", "#86efac"),
                {"type": "text", "text": f"🍽️ {m['food_name']}", "color": "#ffffff", "weight": "bold", "size": "lg", "margin": "md", "wrap": True},
                {"type": "text", "text": m.get('serving_desc') or f"บันทึกเข้าเว็บแล้ว (#{m['id']})", "color": "#bbf7d0", "size": "xs", "margin": "xs", "wrap": True},
            ],
        },
        "body": {
            "type": "box", "layout": "vertical", "spacing": "sm", "paddingAll": "16px", "backgroundColor": "#ffffff",
            "contents": [
                {
                    "type": "box", "layout": "horizontal", "spacing": "sm",
                    "contents": [
                        _stat_tile("🔥 พลังงาน", f"{m['calories']:,}", "kcal", "#fff7ed", "#fed7aa", "#ea580c", "#f97316"),
                        _stat_tile("⭐ สุขภาพ", f"{score}/10", "Health Score", "#ecfdf5", "#a7f3d0", score_col, "#059669"),
                    ],
                },
                {
                    "type": "box", "layout": "horizontal", "spacing": "sm",
                    "contents": [
                        _stat_tile("🥩 โปรตีน", f"{m['protein_g']}g", None, "#eff6ff", "#dbeafe", "#1d4ed8", "#3b82f6"),
                        _stat_tile("🍚 คาร์บ", f"{m['carbs_g']}g", None, "#fffbeb", "#fde68a", "#b45309", "#d97706"),
                        _stat_tile("🥑 ไขมัน", f"{m['fat_g']}g", None, "#fdf2f8", "#fbcfe8", "#be185d", "#db2777"),
                    ],
                },
                {
                    "type": "text",
                    "text": f"น้ำตาล {m['sugar_g']}g • โซเดียม {int(m['sodium_mg'])}mg • ใยอาหาร {m['fiber_g']}g",
                    "size": "xxs", "color": "#64748b", "align": "center", "margin": "xs", "wrap": True,
                },
                *(
                    [{
                        "type": "box", "layout": "vertical", "backgroundColor": "#f8fafc", "borderWidth": "1px", "borderColor": "#e2e8f0",
                        "cornerRadius": "14px", "paddingAll": "10px", "margin": "sm",
                        "contents": [
                            {"type": "text", "text": f"💡 โค้ชโภชนาการ: {m['ai_advice']}", "size": "xs", "color": "#334155", "wrap": True},
                        ],
                    }] if m.get('ai_advice') else []
                ),
                {"type": "separator", "margin": "md", "color": "#e2e8f0"},
                {
                    "type": "box", "layout": "horizontal", "margin": "sm",
                    "contents": [
                        {"type": "text", "text": f"รวมวันนี้ ({m['today_meals_count']} มื้อ)", "size": "xs", "weight": "bold", "color": "#475569", "flex": 3, "adjustMode": "shrink-to-fit"},
                        {"type": "text", "text": f"{tot_cal:,} / {target:,} kcal ({pct}%)", "size": "xs", "weight": "bold", "color": bar_col, "align": "end", "flex": 4, "adjustMode": "shrink-to-fit"},
                    ],
                },
                _progress_bar(pct, bar_col, "#e2e8f0", "7px"),
            ],
        },
        "footer": {
            "type": "box", "layout": "horizontal", "spacing": "sm", "paddingAll": "14px", "backgroundColor": "#f8fafc",
            "contents": [
                {"type": "button", "style": "primary", "color": "#15803d", "height": "sm", "adjustMode": "shrink-to-fit",
                 "action": {"type": "message", "label": "🍽️ ส่งอาหารเพิ่ม", "text": "#ส่งอาหาร"}},
                {"type": "button", "style": "secondary", "height": "sm", "adjustMode": "shrink-to-fit",
                 "action": {"type": "uri", "label": "🌐 ดูบนเว็บ", "uri": f"{PUBLIC_BASE_URL}/nutrition"}},
            ],
        },
    }
    if m.get('image_url', '').startswith('https://'):
        bubble["hero"] = {
            "type": "image",
            "url": m['image_url'],
            "size": "full",
            "aspectRatio": "16:9",
            "aspectMode": "cover",
        }
    return {
        "type": "flex",
        "altText": f"🍽️ วิเคราะห์อาหาร: {m['food_name']} ({m['calories']} kcal • โปรตีน {m['protein_g']}g)",
        "contents": bubble,
    }


def process_line_transformation_image(con, mem_user, abs_img_path, studio_mode='face', photo_date_str=None, note_text=''):
    """Align & save a LINE Face or Body photo directly into tb_face_daily + static/uploads/face_daily/."""
    from app.routes.face_studio import (
        FACE_UPLOAD_ROOT,
        ensure_face_tables,
        _normalize_mode,
        _get_or_create_share_row,
        _get_eye_target_ratios,
        _align_and_crop_face,
        _get_health_metrics_by_date,
        _get_known_weights_by_date,
        _remove_face_image_pair,
    )

    if not abs_img_path or not os.path.exists(abs_img_path):
        return None, None, "ไม่พบไฟล์รูปภาพ"

    mode = _normalize_mode(studio_mode)
    try:
        photo_date = datetime.strptime((photo_date_str or date.today().isoformat()).strip()[:10], '%Y-%m-%d').date()
    except ValueError:
        photo_date = date.today()
    if photo_date > date.today():
        photo_date = date.today()

    ensure_face_tables(con)

    # Fetch user's fname & preferred eye alignment ratios
    with con.cursor() as cur:
        cur.execute("SELECT mem_fname FROM tb_member WHERE LOWER(mem_user) = LOWER(%s) LIMIT 1", (mem_user,))
        mb = cur.fetchone() or {}
    fname = (mb.get('mem_fname') or mem_user).strip()

    eye_x_ratio, eye_y_ratio = 0.50, (0.17 if mode == 'body' else 0.39)
    try:
        s_row = _get_or_create_share_row(con, mem_user, mode)
        eye_x_ratio, eye_y_ratio = _get_eye_target_ratios(s_row, mode)
    except Exception:
        pass

    try:
        with open(abs_img_path, 'rb') as f:
            raw_bytes = f.read()
        with Image.open(io.BytesIO(raw_bytes)) as _raw_pil:
            pil_img = ImageOps.exif_transpose(_raw_pil).convert('RGB')
        processed_img, aligned_flag = _align_and_crop_face(
            pil_img, 1080, 1350, do_face_detect=True, studio_mode=mode,
            eye_x_ratio=eye_x_ratio, eye_y_ratio=eye_y_ratio,
        )
    except Exception as e:
        return None, None, f"ไม่สามารถประมวลผลรูปภาพได้ ({e})"

    safe_user = ''.join(c for c in str(mem_user) if c.isalnum() or c in ('_', '-')) or 'member'
    user_dir = os.path.join(FACE_UPLOAD_ROOT, safe_user)
    os.makedirs(user_dir, exist_ok=True)

    img_fname = f"{mode}_{photo_date.strftime('%Y%m%d')}_{uuid.uuid4().hex[:8]}.jpg"
    abs_out = os.path.join(user_dir, img_fname)
    orig_abs = abs_out.replace('.jpg', '_orig.jpg')

    orig_copy = pil_img.copy()
    if max(orig_copy.size) > 4096:
        orig_copy.thumbnail((4096, 4096), Image.Resampling.LANCZOS)
    orig_copy.save(orig_abs, format='JPEG', quality=96, subsampling=0, optimize=True)
    processed_img.save(abs_out, format='JPEG', quality=94, subsampling=0, optimize=True)
    rel_path = f"static/uploads/face_daily/{safe_user}/{img_fname}"

    # Auto-link today's weight from Health data
    weight_val = None
    try:
        health_map, _ = _get_health_metrics_by_date(con, mem_user, fname)
        h_w = (health_map.get(photo_date.isoformat()) or {}).get('weight')
        if h_w is not None:
            weight_val = float(h_w)
        else:
            known_w, _ = _get_known_weights_by_date(con, mem_user, fname, health_map=health_map)
            if known_w.get(photo_date.isoformat()) is not None:
                weight_val = float(known_w[photo_date.isoformat()])
    except Exception:
        pass

    note_clean = (note_text or 'อัปโหลดผ่าน LINE Bot').strip()[:240]
    old_rel_to_remove = None
    with con.cursor() as cur:
        cur.execute(
            "SELECT id, image_path FROM tb_face_daily WHERE LOWER(mem_user) = LOWER(%s) AND studio_mode = %s AND photo_date = %s",
            (mem_user, mode, photo_date)
        )
        existing = cur.fetchone()
        if existing:
            old_rel = existing.get('image_path') or ''
            cur.execute("""
                UPDATE tb_face_daily
                SET image_path = %s, weight_kg = COALESCE(%s, weight_kg), note_text = %s, auto_aligned = %s, created_at = NOW()
                WHERE id = %s
            """, (rel_path, weight_val, note_clean, int(bool(aligned_flag)), existing['id']))
            entry_id = existing['id']
            if old_rel and old_rel != rel_path:
                old_rel_to_remove = old_rel
        else:
            cur.execute("""
                INSERT INTO tb_face_daily (mem_user, studio_mode, photo_date, image_path, weight_kg, note_text, auto_aligned)
                VALUES (%s, %s, %s, %s, %s, %s, %s)
            """, (mem_user, mode, photo_date, rel_path, weight_val, note_clean, int(bool(aligned_flag))))
            entry_id = cur.lastrowid

        if weight_val is not None:
            cur.execute("""
                UPDATE tb_face_daily
                SET weight_kg = %s
                WHERE LOWER(mem_user) = LOWER(%s) AND photo_date = %s AND weight_kg IS NULL
            """, (weight_val, mem_user, photo_date))

        # Gather transformation journey stats
        cur.execute("""
            SELECT COUNT(*) AS total_photos, MIN(photo_date) AS first_date
            FROM tb_face_daily
            WHERE LOWER(mem_user) = LOWER(%s) AND studio_mode = %s
        """, (mem_user, mode))
        stats = cur.fetchone() or {}
    con.commit()

    if old_rel_to_remove:
        try:
            _remove_face_image_pair(old_rel_to_remove)
        except Exception:
            pass

    total_photos = int(stats.get('total_photos') or 1)
    first_date = stats.get('first_date')
    journey_days = 1
    if first_date:
        try:
            fd = first_date if isinstance(first_date, date) else date.fromisoformat(str(first_date)[:10])
            journey_days = max(1, (photo_date - fd).days + 1)
        except Exception:
            journey_days = 1

    entry = {
        'id': entry_id,
        'fname': fname,
        'studio_mode': mode,
        'photo_date': photo_date.isoformat(),
        'image_url': _public_url(rel_path),
        'weight_kg': weight_val,
        'auto_aligned': bool(aligned_flag),
        'total_photos': total_photos,
        'journey_days': journey_days,
    }
    flex = build_transformation_flex(entry)
    return entry, flex, None


def build_transformation_flex(entry):
    """Build a 2026 Editorial Face or Body Transformation Flex Card with the aligned 4:5 photo hero."""
    is_body = (entry.get('studio_mode') == 'body')
    mode_label = "Body Transformation" if is_body else "Face Transformation"
    mode_th = "รูปหุ่น (Body)" if is_body else "รูปใบหน้า (Face)"
    hdr_bg = "#312e81" if is_body else "#1e3a8a"
    pill_bg = "#3730a3" if is_body else "#1d4ed8"
    pill_col = "#c7d2fe" if is_body else "#bfdbfe"
    btn_col = "#4f46e5" if is_body else "#2563eb"
    align_txt = "✨ จัดแนว+ครอปอัตโนมัติ" if entry.get('auto_aligned') else "📸 บันทึกขนาด 4:5 แล้ว"
    w_txt = f"{entry['weight_kg']:.1f} kg" if entry.get('weight_kg') is not None else "-"

    bubble = {
        "type": "bubble",
        "size": "mega",
        "header": {
            "type": "box", "layout": "vertical", "backgroundColor": hdr_bg, "paddingAll": "16px",
            "contents": [
                _pill(f"{mode_label.upper()} • SAVED", pill_bg, pill_col),
                {"type": "text", "text": f"{'🧍' if is_body else '✨'} บันทึก{mode_th}เรียบร้อย!", "color": "#ffffff", "weight": "bold", "size": "lg", "margin": "md", "wrap": True},
                {"type": "text", "text": f"คุณ {entry['fname']} • วันที่ {entry['photo_date']} • {align_txt}", "color": pill_col, "size": "xs", "margin": "xs", "wrap": True},
            ],
        },
        "body": {
            "type": "box", "layout": "vertical", "spacing": "sm", "paddingAll": "16px", "backgroundColor": "#ffffff",
            "contents": [
                {
                    "type": "box", "layout": "horizontal", "spacing": "sm",
                    "contents": [
                        _stat_tile("📸 สะสมทั้งหมด", f"{entry['total_photos']} รูป", mode_th, "#eff6ff", "#dbeafe", "#1d4ed8", "#3b82f6"),
                        _stat_tile("🗓️ ระยะเวลา", f"{entry['journey_days']} วัน", "ตั้งแต่รูปแรก", "#f5f3ff", "#ddd6fe", "#6d28d9", "#7c3aed"),
                        _stat_tile("⚖️ น้ำหนัก", w_txt, "ซิงก์อัตโนมัติ", "#fffbeb", "#fde68a", "#b45309", "#d97706"),
                    ],
                },
                {
                    "type": "text",
                    "text": "🎬 กดปุ่มด้านล่างเพื่อเล่นวิดีโอ Timelapse หรือเปรียบเทียบ Before-After บนเว็บได้เลยครับ",
                    "size": "xs", "color": "#64748b", "wrap": True, "margin": "sm",
                },
            ],
        },
        "footer": {
            "type": "box", "layout": "horizontal", "spacing": "sm", "paddingAll": "14px", "backgroundColor": "#f8fafc",
            "contents": [
                {"type": "button", "style": "primary", "color": btn_col, "height": "sm", "adjustMode": "shrink-to-fit",
                 "action": {"type": "uri", "label": f"🎬 เปิด {'Body' if is_body else 'Face'} Studio", "uri": f"{PUBLIC_BASE_URL}/face_studio?mode={entry['studio_mode']}"}},
                {"type": "button", "style": "secondary", "height": "sm", "adjustMode": "shrink-to-fit",
                 "action": {"type": "message", "label": "✨ ส่งหน้าต่อ" if is_body else "🧍 ส่งหุ่นต่อ", "text": "#ส่งหน้า" if is_body else "#ส่งหุ่น"}},
            ],
        },
    }
    if entry.get('image_url', '').startswith('https://'):
        bubble["hero"] = {
            "type": "image",
            "url": entry['image_url'],
            "size": "full",
            "aspectRatio": "4:5",
            "aspectMode": "cover",
        }
    return {
        "type": "flex",
        "altText": f"{'🧍' if is_body else '✨'} บันทึก {mode_label} วันที่ {entry['photo_date']} เรียบร้อย ({entry['total_photos']} รูป)",
        "contents": bubble,
    }


def process_line_health_image(con, mem_user, abs_img_path):
    """Read Tanita/Smart Scale or BP monitor photo via Vision LLM, save into tb_health_data, return Flex Card."""
    import base64
    import re
    import requests

    if not abs_img_path or not os.path.exists(abs_img_path):
        return None, None, "ไม่พบไฟล์รูปภาพ"

    with con.cursor() as cur:
        cur.execute("SELECT set_llm_api_key, set_llm_base_url, set_llm_vision_model, set_health_autoapprove FROM tb_setting LIMIT 1")
        st = cur.fetchone() or {}
        cur.execute("SELECT mem_fname FROM tb_member WHERE LOWER(mem_user) = LOWER(%s) LIMIT 1", (mem_user,))
        mb = cur.fetchone() or {}
    fname = (mb.get('mem_fname') or mem_user).strip()
    api_key = (st.get('set_llm_api_key') or os.environ.get('GROQ_API_KEY') or '').strip()
    base_url = (st.get('set_llm_base_url') or 'https://api.groq.com/openai/v1').strip().rstrip('/')
    vision_model = (st.get('set_llm_vision_model') or 'qwen/qwen3.8-27b').strip()
    auto_app = 1 if str(st.get('set_health_autoapprove') or 'off').lower() == 'on' else 0
    if not api_key:
        return None, None, "ยังไม่ได้ตั้งค่า LLM API Key ในหน้า Setting"

    try:
        with Image.open(abs_img_path) as im:
            im = ImageOps.exif_transpose(im).convert('RGB')
            im.thumbnail((1200, 1200), Image.Resampling.LANCZOS)
            buf = io.BytesIO()
            im.save(buf, format='JPEG', quality=86)
            b64 = base64.b64encode(buf.getvalue()).decode('ascii')
    except Exception as e:
        return None, None, f"อ่านไฟล์รูปภาพไม่ได้ ({e})"

    prompt = (
        "อ่านค่าสุขภาพจากรูปภาพนี้ (หน้าจอแอปเครื่องชั่งน้ำหนัก Tanita/Xiaomi/Fitdays หรือเครื่องวัดความดันโลหิต) ตอบเป็น JSON เท่านั้น:\n"
        "{\n"
        '  "weight": ตัวเลข kg (null ถ้าไม่เห็น),\n'
        '  "body_fat": ตัวเลข % ไขมันร่างกาย (null ถ้าไม่เห็น),\n'
        '  "muscle_mass": ตัวเลข kg มวลกล้ามเนื้อ (null ถ้าไม่เห็น),\n'
        '  "visceral_fat": ตัวเลขจำนวนเต็มไขมันช่องท้อง (null ถ้าไม่เห็น),\n'
        '  "bmr": ตัวเลขจำนวนเต็ม kcal (null ถ้าไม่เห็น),\n'
        '  "metabolic_age": ตัวเลขจำนวนเต็มอายุร่างกาย (null ถ้าไม่เห็น),\n'
        '  "bp_sys": ตัวเลขความดันตัวบน mmHg (null ถ้าไม่เห็น),\n'
        '  "bp_dia": ตัวเลขความดันตัวล่าง mmHg (null ถ้าไม่เห็น),\n'
        '  "note": "สรุปสั้นๆ ภาษาไทย 1 ประโยค"\n'
        "}"
    )

    try:
        resp = requests.post(
            f"{base_url}/chat/completions",
            headers={'Authorization': f'Bearer {api_key}', 'Content-Type': 'application/json'},
            json={
                'model': vision_model,
                'messages': [{
                    'role': 'user',
                    'content': [
                        {'type': 'text', 'text': prompt},
                        {'type': 'image_url', 'image_url': {'url': f'data:image/jpeg;base64,{b64}'}},
                    ],
                }],
                'response_format': {'type': 'json_object'},
                'max_tokens': 500,
                'temperature': 0.1,
            },
            timeout=35,
        )
        if resp.status_code != 200:
            return None, None, f"Vision LLM ตอบกลับ HTTP {resp.status_code}"
        raw = (resp.json().get('choices', [{}])[0].get('message', {}).get('content') or '').strip()
        m_js = re.search(r'\{.*\}', raw, re.DOTALL)
        parsed = json.loads(m_js.group(0) if m_js else raw)
    except Exception as e:
        return None, None, f"AI วิเคราะห์ภาพสุขภาพไม่สำเร็จ ({e})"

    def _f(k, lo, hi):
        v = parsed.get(k)
        if v in (None, '', 'null'):
            return None
        try:
            fv = round(float(v), 2)
            return fv if lo <= fv <= hi else None
        except Exception:
            return None

    def _i(k, lo, hi):
        fv = _f(k, lo, hi)
        return int(round(fv)) if fv is not None else None

    weight = _f('weight', 20, 300)
    body_fat = _f('body_fat', 2, 75)
    muscle_mass = _f('muscle_mass', 10, 150)
    visceral_fat = _i('visceral_fat', 1, 59)
    bmr = _i('bmr', 600, 5000)
    metabolic_age = _i('metabolic_age', 10, 100)
    bp_sys = _i('bp_sys', 60, 260)
    bp_dia = _i('bp_dia', 35, 160)
    note = str(parsed.get('note') or 'สแกนผ่าน LINE AI')[:220]

    if all(x is None for x in (weight, body_fat, muscle_mass, bp_sys, bp_dia, bmr)):
        return None, None, "ไม่พบตัวเลขสุขภาพชัดเจนในรูปนี้ กรุณาถ่ายหน้าจอเครื่องชั่งหรือเครื่องวัดความดันให้ชัดเจนขึ้นครับ"

    # Save health proof image (EXIF-transposed RGB JPEG so PNG/WebP/rotated photos display cleanly)
    safe_user = ''.join(c for c in str(mem_user) if c.isalnum() or c in ('_', '-')) or 'member'
    os.makedirs(HEALTH_UPLOAD_ROOT, exist_ok=True)
    h_fname = f"health_{safe_user}_{date.today().strftime('%Y%m%d')}_{uuid.uuid4().hex[:8]}.jpg"
    h_abs = os.path.join(HEALTH_UPLOAD_ROOT, h_fname)
    try:
        with Image.open(abs_img_path) as im_save:
            im_save = ImageOps.exif_transpose(im_save).convert('RGB')
            if max(im_save.size) > 1600:
                im_save.thumbnail((1600, 1600), Image.Resampling.LANCZOS)
            im_save.save(h_abs, format='JPEG', quality=88, optimize=True)
    except Exception:
        shutil.copy2(abs_img_path, h_abs)
    rel_pic = f"static/uploads/health/{h_fname}"

    with con.cursor() as cur:
        cur.execute("""
            INSERT INTO tb_health_data
                (mem_fname, weight, bp_sys, bp_dia, body_fat, muscle_mass, visceral_fat, bmr, metabolic_age,
                 recorded_at, health_pic, health_status, health_comment)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, NOW(), %s, %s, %s)
        """, (
            mem_user, weight, bp_sys, bp_dia, body_fat, muscle_mass, visceral_fat, bmr, metabolic_age,
            rel_pic, auto_app, note,
        ))
        hid = cur.lastrowid
    con.commit()

    bp_txt = f"{bp_sys}/{bp_dia}" if (bp_sys and bp_dia) else "-"
    bp_alert = bool((bp_sys and bp_sys >= 140) or (bp_dia and bp_dia >= 90))
    status_txt = "อนุมัติอัตโนมัติ ✅" if auto_app == 1 else "บันทึกเข้าคิวรอตรวจ ⏳"

    rec = {
        'id': hid, 'fname': fname, 'weight': weight, 'body_fat': body_fat,
        'muscle_mass': muscle_mass, 'visceral_fat': visceral_fat, 'bmr': bmr,
        'metabolic_age': metabolic_age, 'bp': bp_txt, 'bp_alert': bp_alert,
        'status_txt': status_txt, 'note': note, 'image_url': _public_url(rel_pic),
    }

    body_items = [
        {
            "type": "box", "layout": "horizontal", "spacing": "sm",
            "contents": [
                _stat_tile("⚖️ น้ำหนัก", f"{weight:.1f} kg" if weight is not None else "-", None, "#fffbeb", "#fde68a", "#b45309", "#d97706"),
                _stat_tile("🔥 ไขมัน", f"{body_fat:.1f}%" if body_fat is not None else "-", None, "#fdf2f8", "#fbcfe8", "#be185d", "#db2777"),
            ],
        },
        {
            "type": "box", "layout": "horizontal", "spacing": "sm",
            "contents": [
                _stat_tile("💪 กล้ามเนื้อ", f"{muscle_mass:.1f} kg" if muscle_mass is not None else "-", None, "#ecfdf5", "#d1fae5", "#047857", "#10b981"),
                _stat_tile("🫀 ความดัน", bp_txt, "⚠️ สูง ควรพักผ่อน" if bp_alert else "mmHg", "#fef2f2", "#fecaca", "#dc2626" if bp_alert else "#0f172a", "#dc2626"),
            ],
        },
    ]
    if bmr or visceral_fat or metabolic_age:
        body_items.append({
            "type": "text",
            "text": f"BMR {bmr or '-'} kcal • ไขมันช่องท้อง Lv.{visceral_fat or '-'} • อายุร่างกาย {metabolic_age or '-'} ปี",
            "size": "xxs", "color": "#64748b", "align": "center", "margin": "xs", "wrap": True,
        })
    if bp_alert:
        body_items.append({
            "type": "box", "layout": "vertical", "backgroundColor": "#fef2f2", "borderWidth": "1px", "borderColor": "#fca5a5",
            "cornerRadius": "14px", "paddingAll": "10px", "margin": "sm",
            "contents": [
                {"type": "text", "text": "⚠️ ความดันค่อนข้างสูง แนะนำนั่งพัก 5-10 นาที ลดเค็ม และวัดซ้ำอีกครั้งครับ", "size": "xs", "color": "#b91c1c", "wrap": True}
            ],
        })

    flex = {
        "type": "flex",
        "altText": f"🩺 สแกนผลสุขภาพสำเร็จ (#{hid}): น้ำหนัก {weight or '-'} kg • ความดัน {bp_txt}",
        "contents": {
            "type": "bubble", "size": "mega",
            "header": {
                "type": "box", "layout": "vertical", "backgroundColor": "#064e3b", "paddingAll": "18px",
                "contents": [
                    _pill(f"HEALTH SCAN SAVED • #{hid}", "#065f46", "#6ee7b7"),
                    {"type": "text", "text": f"🩺 บันทึกผลสุขภาพคุณ {fname} แล้ว", "color": "#ffffff", "weight": "bold", "size": "lg", "margin": "md", "wrap": True},
                    {"type": "text", "text": f"{status_txt} • {date.today().isoformat()}", "color": "#a7f3d0", "size": "xs", "margin": "xs", "wrap": True},
                ],
            },
            "body": {"type": "box", "layout": "vertical", "spacing": "sm", "paddingAll": "16px", "backgroundColor": "#ffffff", "contents": body_items},
            "footer": {
                "type": "box", "layout": "horizontal", "spacing": "sm", "paddingAll": "14px", "backgroundColor": "#f8fafc",
                "contents": [
                    {"type": "button", "style": "primary", "color": "#059669", "height": "sm", "adjustMode": "shrink-to-fit",
                     "action": {"type": "message", "label": "🩺 ดูสุขภาพรวม", "text": "#สุขภาพ"}},
                    {"type": "button", "style": "secondary", "height": "sm", "adjustMode": "shrink-to-fit",
                     "action": {"type": "uri", "label": "🌐 ดูบนเว็บ", "uri": f"{PUBLIC_BASE_URL}/mydata_view"}},
                ],
            },
        },
    }
    return rec, flex, None


def build_before_after_collage_flex(con, mem_user, studio_mode='face'):
    """Compose a real Before vs After side-by-side collage from tb_face_daily and return a Modern Flex Card."""
    from PIL import ImageDraw, ImageFont
    from app.routes.face_studio import ensure_face_tables, _normalize_mode

    mode = _normalize_mode(studio_mode)
    ensure_face_tables(con)

    with con.cursor() as cur:
        cur.execute("SELECT mem_fname FROM tb_member WHERE LOWER(mem_user) = LOWER(%s) LIMIT 1", (mem_user,))
        mb = cur.fetchone() or {}
        fname = (mb.get('mem_fname') or mem_user).strip()

        cur.execute("""
            SELECT photo_date, image_path, weight_kg
            FROM tb_face_daily
            WHERE LOWER(mem_user) = LOWER(%s) AND studio_mode = %s
            ORDER BY photo_date ASC
        """, (mem_user, mode))
        rows = cur.fetchall() or []

    mode_th = "หุ่น (Body)" if mode == 'body' else "ใบหน้า (Face)"
    if len(rows) < 2:
        cnt = len(rows)
        return {
            "type": "flex",
            "altText": f"🎬 ยังมีรูป{mode_th}แค่ {cnt} รูป (ต้องมีอย่างน้อย 2 รูปเพื่อเทียบ Before-After)",
            "contents": {
                "type": "bubble", "size": "kilo",
                "header": {
                    "type": "box", "layout": "vertical", "backgroundColor": "#1e3a8a", "paddingAll": "18px",
                    "contents": [
                        _pill("BEFORE • AFTER STUDIO", "#1d4ed8", "#bfdbfe"),
                        {"type": "text", "text": f"🎬 เทียบพัฒนาการ{mode_th}", "color": "#ffffff", "weight": "bold", "size": "lg", "margin": "md", "wrap": True},
                    ],
                },
                "body": {
                    "type": "box", "layout": "vertical", "paddingAll": "16px", "backgroundColor": "#ffffff",
                    "contents": [
                        {"type": "text", "text": f"ตอนนี้คุณมีรูป{mode_th}อยู่ {cnt} รูปครับ ส่งเพิ่มอีกอย่างน้อย {2 - cnt} รูปเพื่อสร้างการ์ดเทียบ Before-After อัตโนมัติ!", "size": "sm", "color": "#334155", "wrap": True}
                    ],
                },
                "footer": {
                    "type": "box", "layout": "vertical", "paddingAll": "14px", "backgroundColor": "#f8fafc",
                    "contents": [
                        {"type": "button", "style": "primary", "color": "#2563eb", "height": "sm", "adjustMode": "shrink-to-fit",
                         "action": {"type": "message", "label": f"📸 ส่งรูป{mode_th}เลย", "text": "#ส่งหุ่น" if mode == 'body' else "#ส่งหน้า"}}
                    ],
                },
            },
        }

    first_r, last_r = rows[0], rows[-1]
    p1 = os.path.join(PROJECT_ROOT, str(first_r['image_path']).lstrip('/'))
    p2 = os.path.join(PROJECT_ROOT, str(last_r['image_path']).lstrip('/'))
    d1 = str(first_r['photo_date'])[:10]
    d2 = str(last_r['photo_date'])[:10]
    try:
        span_days = max(1, (date.fromisoformat(d2) - date.fromisoformat(d1)).days)
    except Exception:
        span_days = 1

    w1 = float(first_r['weight_kg']) if first_r.get('weight_kg') is not None else None
    w2 = float(last_r['weight_kg']) if last_r.get('weight_kg') is not None else None
    w_diff_txt = f"{(w2 - w1):+.1f} kg" if (w1 is not None and w2 is not None) else "-"

    collage_url = ''
    try:
        if os.path.exists(p1) and os.path.exists(p2):
            W, H = 1080, 720
            half = 524
            canvas = Image.new('RGB', (W, H), (15, 23, 42))
            font_badge = None
            for fp in (r"C:\Windows\Fonts\segoeuib.ttf", r"C:\Windows\Fonts\arialbd.ttf", r"C:\Windows\Fonts\tahomabd.ttf"):
                if os.path.exists(fp):
                    try:
                        font_badge = ImageFont.truetype(fp, 24)
                        break
                    except Exception:
                        pass
            if font_badge is None:
                font_badge = ImageFont.load_default()
            for idx, (pp, tag, dt_lbl, wt) in enumerate([
                (p1, "BEFORE", d1, w1),
                (p2, "AFTER", d2, w2),
            ]):
                with Image.open(pp) as im:
                    im = ImageOps.exif_transpose(im).convert('RGB')
                    im = ImageOps.fit(im, (half, H - 32), Image.Resampling.LANCZOS)
                x0 = 12 if idx == 0 else (half + 20)
                canvas.paste(im, (x0, 16))
                draw = ImageDraw.Draw(canvas)
                badge_col = (51, 65, 85) if idx == 0 else (37, 99, 235)
                lbl_top = f"{tag} • {dt_lbl}"
                draw.rounded_rectangle([x0 + 16, 30, x0 + 312, 76], radius=20, fill=badge_col)
                draw.text((x0 + 30, 39), lbl_top, fill=(255, 255, 255), font=font_badge)
                if wt is not None:
                    draw.rounded_rectangle([x0 + 16, H - 76, x0 + 180, H - 30], radius=18, fill=(15, 23, 42))
                    draw.text((x0 + 32, H - 67), f"{wt:.1f} kg", fill=(125, 211, 252), font=font_badge)

            safe_user = ''.join(c for c in str(mem_user) if c.isalnum() or c in ('_', '-')) or 'member'
            os.makedirs(LINE_CHAT_ROOT, exist_ok=True)
            out_name = f"ba_{safe_user}_{mode}_{datetime.now().strftime('%Y%m%d%H%M%S')}.jpg"
            out_abs = os.path.join(LINE_CHAT_ROOT, out_name)
            canvas.save(out_abs, format='JPEG', quality=90, optimize=True)
            collage_url = _public_url(f"static/uploads/line_chat/{out_name}")
    except Exception as ce:
        logger.warning(f"Before-After collage render error: {ce}")

    bubble = {
        "type": "bubble", "size": "mega",
        "header": {
            "type": "box", "layout": "vertical", "backgroundColor": "#312e81" if mode == 'body' else "#0f172a", "paddingAll": "18px",
            "contents": [
                _pill(f"{'BODY' if mode == 'body' else 'FACE'} BEFORE • AFTER", "#3730a3" if mode == 'body' else "#1e293b", "#c7d2fe" if mode == 'body' else "#38bdf8"),
                {"type": "text", "text": f"🎬 พัฒนาการ{mode_th}คุณ {fname}", "color": "#ffffff", "weight": "bold", "size": "lg", "margin": "md", "wrap": True},
                {"type": "text", "text": f"{d1} → {d2} ({span_days} วัน • {len(rows)} รูป)", "color": "#cbd5e1", "size": "xs", "margin": "xs", "wrap": True},
            ],
        },
        "body": {
            "type": "box", "layout": "vertical", "spacing": "sm", "paddingAll": "16px", "backgroundColor": "#ffffff",
            "contents": [
                {
                    "type": "box", "layout": "horizontal", "spacing": "sm",
                    "contents": [
                        _stat_tile("🗓️ ระยะเวลา", f"{span_days} วัน", f"{len(rows)} รูปสะสม", "#eff6ff", "#dbeafe", "#1d4ed8", "#3b82f6"),
                        _stat_tile("⚖️ น้ำหนักเปลี่ยน", w_diff_txt, f"{w1:.1f} → {w2:.1f} kg" if (w1 is not None and w2 is not None) else "เทียบวันแรก-ล่าสุด", "#ecfdf5", "#d1fae5", "#047857", "#10b981"),
                    ],
                },
            ],
        },
        "footer": {
            "type": "box", "layout": "horizontal", "spacing": "sm", "paddingAll": "14px", "backgroundColor": "#f8fafc",
            "contents": [
                {"type": "button", "style": "primary", "color": "#4f46e5" if mode == 'body' else "#2563eb", "height": "sm", "adjustMode": "shrink-to-fit",
                 "action": {"type": "uri", "label": "🎬 เล่น Timelapse", "uri": f"{PUBLIC_BASE_URL}/face_studio?mode={mode}"}},
                {"type": "button", "style": "secondary", "height": "sm", "adjustMode": "shrink-to-fit",
                 "action": {"type": "message", "label": "✨ เทียบหน้า" if mode == 'body' else "🧍 เทียบหุ่น", "text": "#เทียบหน้า" if mode == 'body' else "#เทียบหุ่น"}},
            ],
        },
    }
    if collage_url.startswith('https://'):
        bubble["hero"] = {
            "type": "image",
            "url": collage_url,
            "size": "full",
            "aspectRatio": "3:2",
            "aspectMode": "cover",
        }
    return {
        "type": "flex",
        "altText": f"🎬 เปรียบเทียบ Before-After {mode_th} คุณ {fname} ({span_days} วัน • {w_diff_txt})",
        "contents": bubble,
    }
