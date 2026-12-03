import os
import io
import re
import json
import math
import base64
import urllib.request
from datetime import date, datetime, timedelta
from PIL import Image, ImageOps

try:
    import pillow_heif
    pillow_heif.register_heif_opener()
except Exception:
    pass

_nutrition_tables_ready = False

ACTIVITY_MULTIPLIERS = {
    'sedentary':   (1.20, 'นั่งทำงานเป็นหลัก / แทบไม่ออกกำลังกาย'),
    'light':       (1.375, 'ออกกำลังกายเบาๆ 1–3 วัน/สัปดาห์'),
    'moderate':    (1.55, 'ออกกำลังกายปานกลาง 3–5 วัน/สัปดาห์'),
    'active':      (1.725, 'ออกกำลังกายหนัก 6–7 วัน/สัปดาห์'),
    'very_active': (1.90, 'ฝึกหนักมาก / นักกีฬา วันละ 2 ครั้ง'),
}


def ensure_nutrition_tables(con):
    global _nutrition_tables_ready
    if _nutrition_tables_ready:
        return
    with con.cursor() as cur:
        cur.execute("""
            CREATE TABLE IF NOT EXISTS tb_nutrition_profile (
                id INT AUTO_INCREMENT PRIMARY KEY,
                mem_user VARCHAR(100) NOT NULL,
                gender VARCHAR(10) NOT NULL DEFAULT 'male',
                age INT NOT NULL DEFAULT 30,
                height_cm FLOAT NOT NULL DEFAULT 170.0,
                current_weight FLOAT NOT NULL DEFAULT 70.0,
                target_weight FLOAT NOT NULL DEFAULT 65.0,
                activity_level VARCHAR(20) NOT NULL DEFAULT 'moderate',
                weekly_loss_kg FLOAT NOT NULL DEFAULT 0.5,
                bmr INT NOT NULL DEFAULT 1650,
                tdee INT NOT NULL DEFAULT 2550,
                daily_calorie_target INT NOT NULL DEFAULT 2000,
                protein_g INT NOT NULL DEFAULT 130,
                carbs_g INT NOT NULL DEFAULT 220,
                fat_g INT NOT NULL DEFAULT 58,
                water_goal_ml INT NOT NULL DEFAULT 2500,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
                UNIQUE KEY uq_nutr_prof_user (mem_user)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
        """)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS tb_nutrition_meals (
                id INT AUTO_INCREMENT PRIMARY KEY,
                mem_user VARCHAR(100) NOT NULL,
                meal_date DATE NOT NULL,
                meal_type VARCHAR(20) NOT NULL DEFAULT 'lunch',
                food_name VARCHAR(255) NOT NULL,
                source_type VARCHAR(30) NOT NULL DEFAULT 'food_photo',
                calories INT NOT NULL DEFAULT 0,
                protein_g FLOAT NOT NULL DEFAULT 0,
                carbs_g FLOAT NOT NULL DEFAULT 0,
                fat_g FLOAT NOT NULL DEFAULT 0,
                sugar_g FLOAT NOT NULL DEFAULT 0,
                sodium_mg FLOAT NOT NULL DEFAULT 0,
                fiber_g FLOAT NOT NULL DEFAULT 0,
                serving_desc VARCHAR(160) DEFAULT '',
                items_json TEXT DEFAULT NULL,
                health_score INT NOT NULL DEFAULT 7,
                ai_advice VARCHAR(500) DEFAULT '',
                image_path VARCHAR(255) DEFAULT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                INDEX idx_nutr_user_date (mem_user, meal_date)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
        """)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS tb_nutrition_water (
                id INT AUTO_INCREMENT PRIMARY KEY,
                mem_user VARCHAR(100) NOT NULL,
                log_date DATE NOT NULL,
                water_ml INT NOT NULL DEFAULT 0,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
                UNIQUE KEY uq_nutr_water_user_date (mem_user, log_date)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
        """)
    con.commit()
    _nutrition_tables_ready = True


def calculate_tdee_plan(gender, age, height_cm, current_weight, target_weight, activity_level, weekly_loss_kg):
    """Calculate BMR (Mifflin-St Jeor), TDEE, safe Daily Calorie Target, Macros, and projected goal date."""
    g = 'female' if str(gender or '').strip().lower() in ('female', 'f', 'หญิง', 'woman') else 'male'
    age_i = max(14, min(95, int(round(float(age or 30)))))
    h_cm = max(120.0, min(230.0, float(height_cm or 170.0)))
    cur_w = max(30.0, min(300.0, float(current_weight or 70.0)))
    tgt_w = max(30.0, min(300.0, float(target_weight or cur_w)))
    act_key = activity_level if activity_level in ACTIVITY_MULTIPLIERS else 'moderate'
    mult = ACTIVITY_MULTIPLIERS[act_key][0]
    try:
        w_loss = max(0.0, min(1.25, float(weekly_loss_kg) if weekly_loss_kg not in (None, '') else 0.5))
    except (TypeError, ValueError):
        w_loss = 0.5

    # Mifflin-St Jeor Equation
    if g == 'female':
        bmr = 10.0 * cur_w + 6.25 * h_cm - 5.0 * age_i - 161.0
        min_safe_cal = 1200
    else:
        bmr = 10.0 * cur_w + 6.25 * h_cm - 5.0 * age_i + 5.0
        min_safe_cal = 1500

    bmr_i = int(round(bmr))
    tdee_i = int(round(bmr * mult))

    diff_kg = round(cur_w - tgt_w, 2)  # positive => want to lose weight
    if diff_kg > 0.2 and w_loss > 0:
        daily_deficit = int(round((w_loss * 7700.0) / 7.0))
        daily_target = max(min_safe_cal, tdee_i - daily_deficit)
        actual_deficit = max(100, tdee_i - daily_target)
        est_days = int(math.ceil((diff_kg * 7700.0) / float(actual_deficit)))
        goal_mode = 'lose'
    elif diff_kg < -0.2:
        daily_surplus = int(round((max(0.25, w_loss) * 7700.0) / 7.0))
        daily_target = tdee_i + min(500, daily_surplus)
        est_days = int(math.ceil((abs(diff_kg) * 7700.0) / float(max(200, daily_target - tdee_i))))
        goal_mode = 'gain'
    else:
        daily_target = tdee_i
        est_days = 0
        goal_mode = 'maintain'

    # Balanced high-protein macro split (preserves lean muscle during fat loss)
    protein_g = int(round(max(60.0, min(240.0, tgt_w * 1.7))))
    fat_g = int(round((daily_target * 0.26) / 9.0))
    rem_kcal = max(120, daily_target - (protein_g * 4) - (fat_g * 9))
    carbs_g = int(round(rem_kcal / 4.0))
    water_goal_ml = int(round(max(1800, min(4200, cur_w * 33.0)) / 50.0) * 50)
    est_goal_date = (date.today() + timedelta(days=est_days)).isoformat() if est_days > 0 else date.today().isoformat()

    return {
        'gender': g,
        'age': age_i,
        'height_cm': round(h_cm, 1),
        'current_weight': round(cur_w, 1),
        'target_weight': round(tgt_w, 1),
        'activity_level': act_key,
        'weekly_loss_kg': round(w_loss, 2),
        'bmr': bmr_i,
        'tdee': tdee_i,
        'daily_calorie_target': int(daily_target),
        'daily_deficit': int(tdee_i - daily_target),
        'protein_g': protein_g,
        'carbs_g': carbs_g,
        'fat_g': fat_g,
        'water_goal_ml': water_goal_ml,
        'goal_mode': goal_mode,
        'weight_to_change': round(abs(diff_kg), 1),
        'est_days': est_days,
        'est_weeks': round(est_days / 7.0, 1) if est_days > 0 else 0,
        'est_goal_date': est_goal_date,
    }


def get_llm_config(con):
    """Load LLM API settings from tb_setting (with safe defaults and env fallback)."""
    cfg = {
        'provider': 'groq',
        'api_key': os.environ.get('GROQ_API_KEY', '').strip(),
        'base_url': 'https://api.groq.com/openai/v1',
        'vision_model': 'qwen/qwen3.8-27b',
        'text_model': 'openai/gpt-oss-120b',
        'nutrition_enabled': True,
    }
    if not con:
        return cfg
    try:
        from app.routes.setting import ensure_pwa_setting_columns
        ensure_pwa_setting_columns(con)
        with con.cursor() as cur:
            cur.execute("""
                SELECT set_llm_provider, set_llm_api_key, set_llm_base_url,
                       set_llm_vision_model, set_llm_text_model, set_nutrition_enabled
                FROM tb_setting LIMIT 1
            """)
            row = cur.fetchone() or {}
            if row.get('set_llm_provider'):
                cfg['provider'] = str(row['set_llm_provider']).strip()
            if (row.get('set_llm_api_key') or '').strip():
                cfg['api_key'] = str(row['set_llm_api_key']).strip()
            if (row.get('set_llm_base_url') or '').strip():
                cfg['base_url'] = str(row['set_llm_base_url']).strip().rstrip('/')
            if (row.get('set_llm_vision_model') or '').strip():
                cfg['vision_model'] = str(row['set_llm_vision_model']).strip()
            if (row.get('set_llm_text_model') or '').strip():
                cfg['text_model'] = str(row['set_llm_text_model']).strip()
            if row.get('set_nutrition_enabled') == 'off':
                cfg['nutrition_enabled'] = False
    except Exception:
        pass
    return cfg


def _extract_json_from_llm_text(raw_text):
    """Robustly parse JSON object from LLM output even if wrapped in <think> tags or markdown code fences."""
    txt = str(raw_text or '').strip()
    txt = re.sub(r'<think>.*?</think>', '', txt, flags=re.DOTALL).strip()
    fence = re.search(r'```(?:json)?\s*(\{.*?\})\s*```', txt, flags=re.DOTALL)
    if fence:
        txt = fence.group(1).strip()
    start = txt.find('{')
    end = txt.rfind('}')
    if start != -1 and end != -1 and end > start:
        txt = txt[start:end + 1]
    return json.loads(txt)


def _prepare_image_b64(image_bytes):
    """Verify & compress image to clean <=1024px JPEG base64 for fast Vision LLM inference."""
    with Image.open(io.BytesIO(image_bytes)) as im:
        im = ImageOps.exif_transpose(im).convert('RGB')
        im.thumbnail((1024, 1024), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        im.save(buf, format='JPEG', quality=85, optimize=True)
        return base64.b64encode(buf.getvalue()).decode('ascii')


def analyze_food_with_llm(con, image_bytes=None, text_hint='', meal_type='lunch'):
    """Analyze a food photo, nutrition label photo, or text description using configured Vision LLM."""
    cfg = get_llm_config(con)
    if not cfg['nutrition_enabled']:
        return None, 'ระบบ AI วิเคราะห์อาหารถูกปิดใช้งานชั่วคราวโดยผู้ดูแลระบบ'
    if not cfg['api_key']:
        return None, 'ยังไม่ได้ตั้งค่า LLM API Key กรุณาให้แอดมินตั้งค่าในหน้า Setting'
    if not cfg['base_url'].startswith('https://'):
        return None, 'LLM Base URL ไม่ถูกต้อง'
    if not image_bytes and not (text_hint or '').strip():
        return None, 'กรุณาอัปโหลดรูปอาหาร/ฉลากโภชนาการ หรือพิมพ์ชื่ออาหารที่ทาน'

    system_prompt = (
        "You are an expert Thai certified nutritionist and food vision analyst. "
        "Analyze the user's food photo, nutrition facts label photo, or Thai/English meal description. "
        "If the image is a Nutrition Facts label, read the exact calories, protein, carbs, fat, sugar, sodium, and serving size from the label. "
        "If the image is plated/packaged food, identify every visible food item, estimate realistic Thai/Asian portion sizes, and calculate total calories & macros accurately. "
        "If the user's text specifies a quantity or count (e.g., '2 scoops', '1.5 scoop', 'กล้วย 2 ลูก', 'ไข่ต้ม 3 ฟอง', '2 ขวด'), ALWAYS multiply calories and every macro by that exact quantity and state the total count in serving_desc. "
        "Respond ONLY with a single valid JSON object (no markdown, no explanation outside JSON) with these exact keys:\n"
        "{\n"
        '  "detected_type": "food_photo" | "nutrition_label" | "text",\n'
        '  "meal_name": "ชื่อเมนูภาษาไทยที่กระชับชัดเจน",\n'
        '  "serving_desc": "ปริมาณที่ประเมิน เช่น 1 จาน (~350 กรัม) หรือ 1 ซอง (60 กรัม)",\n'
        '  "calories": 450,\n'
        '  "protein_g": 28.5,\n'
        '  "carbs_g": 48.0,\n'
        '  "fat_g": 14.0,\n'
        '  "sugar_g": 6.0,\n'
        '  "sodium_mg": 680,\n'
        '  "fiber_g": 4.5,\n'
        '  "health_score": 8,\n'
        '  "items": [{"name": "ข้าวสวย 1 ทัพพี", "calories": 160}, {"name": "อกไก่ย่าง", "calories": 190}],\n'
        '  "ai_advice": "คำแนะนำภาษาไทยสั้นๆ 1-2 ประโยค เช่น โปรตีนดีมาก แนะนำเพิ่มผักใบเขียวหรือลดน้ำจิ้ม"\n'
        "}"
    )

    meal_th = {'breakfast': 'มื้อเช้า', 'lunch': 'มื้อกลางวัน', 'dinner': 'มื้อเย็น', 'snack': 'ของว่าง'}.get(meal_type, 'มื้ออาหาร')
    user_text = f"ประเภทมื้อ: {meal_th}."
    if (text_hint or '').strip():
        user_text += f" ข้อมูลเพิ่มเติมจากผู้ใช้: {text_hint.strip()}"
    user_text += " กรุณาวิเคราะห์แคลอรี่และสารอาหารทั้งหมดและตอบเป็น JSON เท่านั้น"

    if image_bytes:
        try:
            img_b64 = _prepare_image_b64(image_bytes)
        except Exception:
            return None, 'ไม่สามารถอ่านไฟล์รูปภาพได้ กรุณาใช้ไฟล์ JPG, PNG, WEBP หรือ HEIC'
        model_name = cfg['vision_model']
        user_content = [
            {'type': 'text', 'text': user_text},
            {'type': 'image_url', 'image_url': {'url': f'data:image/jpeg;base64,{img_b64}'}},
        ]
    else:
        model_name = cfg['text_model'] or cfg['vision_model']
        user_content = user_text

    req_body = json.dumps({
        'model': model_name,
        'messages': [
            {'role': 'system', 'content': system_prompt},
            {'role': 'user', 'content': user_content},
        ],
        'temperature': 0.2,
        'max_tokens': 900,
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
        with urllib.request.urlopen(req, timeout=45) as resp:
            raw_resp = json.loads(resp.read().decode('utf-8', errors='ignore'))
    except Exception as exc:
        return None, f'ไม่สามารถเชื่อมต่อ AI วิเคราะห์อาหารได้ ({type(exc).__name__})'

    try:
        content = raw_resp['choices'][0]['message']['content']
        parsed = _extract_json_from_llm_text(content)
    except Exception:
        return None, 'AI ส่งรูปแบบข้อมูลไม่สมบูรณ์ กรุณาลองใหม่อีกครั้ง'

    def _nf(key, lo=0.0, hi=99999.0, dec=1):
        try:
            v = float(parsed.get(key) or 0)
            v = max(lo, min(hi, v))
            return round(v, dec) if dec > 0 else int(round(v))
        except (TypeError, ValueError):
            return 0 if dec == 0 else 0.0

    raw_items = parsed.get('items') if isinstance(parsed.get('items'), list) else []
    clean_items = []
    for it in raw_items[:12]:
        if isinstance(it, dict) and it.get('name'):
            try:
                ic = max(0, min(5000, int(round(float(it.get('calories') or 0)))))
            except (TypeError, ValueError):
                ic = 0
            clean_items.append({'name': str(it['name']).strip()[:80], 'calories': ic})

    det_type = str(parsed.get('detected_type') or ('food_photo' if image_bytes else 'text')).strip()
    if det_type not in ('food_photo', 'nutrition_label', 'text'):
        det_type = 'food_photo' if image_bytes else 'text'

    result = {
        'detected_type': det_type,
        'meal_name': str(parsed.get('meal_name') or 'เมนูอาหาร').strip()[:180],
        'serving_desc': str(parsed.get('serving_desc') or '1 ที่').strip()[:140],
        'calories': _nf('calories', 0, 8000, 0),
        'protein_g': _nf('protein_g', 0, 500, 1),
        'carbs_g': _nf('carbs_g', 0, 1000, 1),
        'fat_g': _nf('fat_g', 0, 500, 1),
        'sugar_g': _nf('sugar_g', 0, 500, 1),
        'sodium_mg': _nf('sodium_mg', 0, 15000, 0),
        'fiber_g': _nf('fiber_g', 0, 200, 1),
        'health_score': max(1, min(10, _nf('health_score', 1, 10, 0) or 7)),
        'items': clean_items,
        'ai_advice': str(parsed.get('ai_advice') or '').strip()[:450],
        'model_used': model_name,
    }
    return result, None
