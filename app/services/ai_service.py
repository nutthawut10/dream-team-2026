
import os
import json
import numpy as np
from PIL import Image, ImageOps
from server import get_db_connection, close_db_connection
import logging

# Configure logging
logger = logging.getLogger(__name__)

# Constants

import re
import shutil

try:
    import pytesseract
    
    # 1. Try to find in PATH
    tesseract_cmd = shutil.which('tesseract')
    
    # 2. If not in PATH, check common Windows locations
    if not tesseract_cmd:
        possible_paths = [
            r'C:\Program Files\Tesseract-OCR\tesseract.exe',
            r'C:\Program Files (x86)\Tesseract-OCR\tesseract.exe',
            os.path.join(os.getenv('LOCALAPPDATA', ''), r'Tesseract-OCR\tesseract.exe')
        ]
        
        for p in possible_paths:
            if os.path.exists(p):
                tesseract_cmd = p
                break
    
    # 3. Final Verification
    if tesseract_cmd and os.path.exists(tesseract_cmd):
        pytesseract.pytesseract.tesseract_cmd = tesseract_cmd
        OCR_AVAILABLE = True
        logger.info(f"OCR Manager: Tesseract found at {tesseract_cmd}")
    else:
        OCR_AVAILABLE = False
        logger.warning("OCR Manager: Tesseract binary NOT found. OCR features disabled.")

except ImportError:
    OCR_AVAILABLE = False
    logger.warning("pytesseract not installed. OCR features disabled.")

# Constants
MODEL_DIR = os.path.join("app", "ai_models")
IMAGE_SIZE = (128, 128)  # Resize for speed
BINS = 64  # Histogram bins per channel

def ensure_model_dir():
    if not os.path.exists(MODEL_DIR):
        os.makedirs(MODEL_DIR)

def calculate_histogram(image_path):
    """
    Calculates the normalized color histogram of an image.
    Returns None if image cannot be processed.
    """
    try:
        # Load image safely with context manager to prevent file descriptor leaks
        with Image.open(image_path) as raw_img:
            img = raw_img.convert('RGB').resize(IMAGE_SIZE)

        # Convert to numpy array
        img_array = np.array(img)

        # Calculate histogram for each channel
        hist_r, _ = np.histogram(img_array[:, :, 0], bins=BINS, range=(0, 256), density=True)
        hist_g, _ = np.histogram(img_array[:, :, 1], bins=BINS, range=(0, 256), density=True)
        hist_b, _ = np.histogram(img_array[:, :, 2], bins=BINS, range=(0, 256), density=True)

        # Concatenate
        hist = np.concatenate([hist_r, hist_g, hist_b])

        # Normalize sum to 1 (guard against zero sum)
        total = float(np.sum(hist))
        if total <= 0.0:
            return None
        hist = hist / total

        return hist.tolist()
    except Exception as e:
        logger.error(f"Error processing image {image_path}: {e}")
        return None

def _prepare_ocr_image(image_path):
    """Open any image (including GIF/MPO/RGBA/WebP), fix EXIF orientation, convert to RGB, and cap size."""
    with Image.open(image_path) as raw_img:
        if getattr(raw_img, 'n_frames', 1) > 1:
            raw_img.seek(0)
        img = ImageOps.exif_transpose(raw_img).convert('RGB')

    max_dim = max(img.size)
    if max_dim > 1600:
        scale = 1600.0 / max_dim
        new_size = (max(1, int(img.width * scale)), max(1, int(img.height * scale)))
        resampling = Image.Resampling.LANCZOS if hasattr(Image, 'Resampling') else Image.LANCZOS
        img = img.resize(new_size, resampling)
    return img


def _parse_workout_ocr_text(text):
    """Extract highest-scoring workout time (minutes) and distance (km) from OCR text."""
    lines = [line.strip() for line in (text or '').split('\n') if line.strip()]

    time_keywords = ['time', 'duration', 'workout', 'active', 'exercise', 'total', 'เวลา', 'เคลื่อนไหว']
    dist_keywords = ['distance', 'dist', 'ระยะทาง', 'total distance']

    time_candidates = []
    dist_candidates = []

    for i, line in enumerate(lines):
        line_lower = line.lower()
        prev_lower = lines[i - 1].lower() if i > 0 else ''
        has_time_kw = any(k in line_lower for k in time_keywords) or any(k in prev_lower for k in time_keywords)
        has_dist_kw = any(k in line_lower for k in dist_keywords) or any(k in prev_lower for k in dist_keywords)
        is_pace_line = any(p in line_lower for p in ('pace', '/km', 'min/km', 'spm', 'bpm'))

        # Skip phone status-bar clock lines on top 2 lines
        has_carrier = bool(re.search(r'\b(4g|5g|lte|wifi|volte|all)\b', line_lower))
        is_top_bare_clock = (
            i == 0
            and not has_time_kw
            and bool(re.match(r'^[^\w]*\d{1,2}:\d{2}\b', line))
            and not re.search(r'\d{1,2}:\d{2}:\d{2}', line)
            and not re.search(r'\d{1,2}:\d{2}\s*[-–~]\s*\d{1,2}:\d{2}', line)
        )
        # Skip chart time-axis lines with 2+ clock ticks (e.g. 00:00 06:00 12:00 18:00)
        clock_ticks = re.findall(r'\b\d{1,2}:\d{2}\b', line)
        is_chart_axis = len(clock_ticks) >= 2 and not re.search(r'\d{1,2}:\d{2}\s*[-–~]\s*\d{1,2}:\d{2}', line)
        skip_time_line = (i < 2 and has_carrier) or is_top_bare_clock or is_chart_axis

        if not skip_time_line:
            # 1. H:MM:SS
            for m in re.finditer(r'(?<!\d)(\d{1,2}):(\d{2}):(\d{2})(?!\d)', line):
                h, mins, sec = map(int, m.groups())
                if 0 <= h <= 5 and 0 <= mins < 60 and 0 <= sec < 60:
                    total_min = h * 60 + mins + sec / 60.0
                    if 5 <= total_min <= 360:
                        score = 85 + (15 if has_time_kw else 0) - (50 if is_pace_line else 0)
                        if score > 0:
                            time_candidates.append({'val': total_min, 'score': score})

            # 2. XH YM / X hr Y min (e.g. Apple Fitness TOTAL 1H 57M)
            for m in re.finditer(r'(?<!\d)(\d{1,2})\s*(?:h|hr|hrs|ชั่วโมง)\s*(\d{1,2})\s*(?:m|min|mins|นาที)', line, re.I):
                h, mins = map(int, m.groups())
                if 0 <= h <= 10 and 0 <= mins < 60:
                    total_min = h * 60 + mins
                    if 5 <= total_min <= 360:
                        score = 85 + (10 if has_time_kw else 0)
                        time_candidates.append({'val': float(total_min), 'score': score})

            # 3. Apple Fitness Exercise Ring (e.g. 87/60MIN or OCR'd 87/GOMIN)
            for m in re.finditer(r'(?<!\d)(\d{1,3})\s*/\s*(?:\d{2,3}|[go06]{2})\s*min\b', line, re.I):
                val = float(m.group(1))
                if 5 <= val <= 360:
                    time_candidates.append({'val': val, 'score': 80})

            # 4. Samsung Health 3-column goal denominator row -> middle value on previous line
            if i > 0 and re.search(r'/\d{1,2},\d{3}\s+/\d{2,3}', line):
                m_prev = re.search(r'[\d,]+\s+(\d{1,3})\s+\S+', lines[i - 1])
                if m_prev:
                    val = float(m_prev.group(1))
                    if 5 <= val <= 360:
                        time_candidates.append({'val': val, 'score': 80})

            # 5. Explicit minutes with unit (not /km)
            for m in re.finditer(r'(?<!\d)(\d{1,3}(?:\.\d{1,2})?)\s*(?:mins?|minutes?|นาที)(?!\s*/\s*km)', line, re.I):
                # Avoid double-counting Apple Ring denominator /60MIN
                prefix = line[:m.start()]
                if prefix.rstrip().endswith('/'):
                    continue
                val = float(m.group(1))
                if 5 <= val <= 360:
                    score = 75 + (10 if has_time_kw else 0) - (50 if is_pace_line else 0)
                    if score > 0:
                        time_candidates.append({'val': val, 'score': score})

            # 6. Clock time range (e.g. 06:14-07:44)
            for m in re.finditer(r'(?<!\d)(\d{1,2}):(\d{2})\s*[-–~]\s*(\d{1,2}):(\d{2})(?!\d)', line):
                h1, m1, h2, m2 = map(int, m.groups())
                if 0 <= h1 < 24 and 0 <= h2 < 24 and 0 <= m1 < 60 and 0 <= m2 < 60:
                    start_m = h1 * 60 + m1
                    end_m = h2 * 60 + m2
                    diff = (end_m + 1440 - start_m) if end_m < start_m else (end_m - start_m)
                    if 10 <= diff <= 300:
                        time_candidates.append({'val': float(diff), 'score': 60})

            # 7. Standalone MM:SS (skip H:MM:SS substrings and time ranges)
            line_no_ranges = re.sub(r'\d{1,2}:\d{2}\s*[-–~]\s*\d{1,2}:\d{2}', ' ', line)
            for m in re.finditer(r'(?<!\d)(?<!\d:)(\d{1,3}):(\d{2})(?:\.\d+)?(?!\d|:\d)', line_no_ranges):
                mins, sec = map(int, m.groups())
                if 10 <= mins <= 240 and 0 <= sec < 60:
                    val = mins + sec / 60.0
                    score = (75 if has_time_kw else 55) - (50 if is_pace_line else 0)
                    if score > 0:
                        time_candidates.append({'val': val, 'score': score})

        # --- DISTANCE EXTRACTION ---
        for m in re.finditer(r'(?<!\d)(\d{1,3}\.\d{1,2}|\d{1,3})\s*(?:km|กม\.?|kilometers?)(?!\s*/|\w)', line, re.I):
            val = float(m.group(1))
            if 0.1 <= val <= 250:
                score = (80 if has_dist_kw else 65) - (40 if is_pace_line else 0)
                if score > 0:
                    dist_candidates.append({'val': val, 'score': score})

    best_time_val, best_time_score = None, 0
    if time_candidates:
        time_candidates.sort(key=lambda x: x['score'], reverse=True)
        best_time_val = time_candidates[0]['val']
        best_time_score = time_candidates[0]['score']

    best_dist_val, best_dist_score = None, 0
    if dist_candidates:
        dist_candidates.sort(key=lambda x: x['score'], reverse=True)
        best_dist_val = dist_candidates[0]['val']
        best_dist_score = dist_candidates[0]['score']

    return best_time_val, best_time_score, best_dist_val, best_dist_score


def _parse_workout_date(text, image_path=None):
    """Extract workout date (YYYY-MM-DD) from OCR text (EN/TH/CE/BE) or image EXIF."""
    from datetime import date, datetime, timedelta

    today = date.today()
    min_valid = today - timedelta(days=400)

    def _norm_year(y):
        y = int(y)
        if y > 2400:
            y -= 543
        elif y < 100:
            y += 2000
        return y

    def _valid_date(y, m, d):
        try:
            dt = date(_norm_year(y), int(m), int(d))
            if min_valid <= dt <= today:
                return dt
        except ValueError:
            pass
        return None

    en_months = {
        'jan': 1, 'january': 1, 'feb': 2, 'february': 2, 'mar': 3, 'march': 3,
        'apr': 4, 'april': 4, 'may': 5, 'jun': 6, 'june': 6, 'jul': 7, 'july': 7,
        'aug': 8, 'august': 8, 'sep': 9, 'sept': 9, 'september': 9,
        'oct': 10, 'october': 10, 'nov': 11, 'november': 11, 'dec': 12, 'december': 12,
    }
    th_months = {
        'ม.ค.': 1, 'มค': 1, 'มกราคม': 1, 'ก.พ.': 2, 'กพ': 2, 'กุมภาพันธ์': 2,
        'มี.ค.': 3, 'มีค': 3, 'มีนาคม': 3, 'เม.ย.': 4, 'เมย': 4, 'เมษายน': 4,
        'พ.ค.': 5, 'พค': 5, 'พฤษภาคม': 5, 'มิ.ย.': 6, 'มิย': 6, 'มิถุนายน': 6,
        'ก.ค.': 7, 'กค': 7, 'กรกฎาคม': 7, 'ส.ค.': 8, 'สค': 8, 'สิงหาคม': 8,
        'ก.ย.': 9, 'กย': 9, 'กันยายน': 9, 'ต.ค.': 10, 'ตค': 10, 'ตุลาคม': 10,
        'พ.ย.': 11, 'พย': 11, 'พฤศจิกายน': 11, 'ธ.ค.': 12, 'ธค': 12, 'ธันวาคม': 12,
    }

    txt = text or ''
    candidates = []

    # 1. ISO YYYY-MM-DD or YYYY/MM/DD
    for m in re.finditer(r'\b(20\d{2}|25\d{2})[/\-](0?[1-9]|1[0-2])[/\-](0?[1-9]|[12]\d|3[01])\b', txt):
        dt = _valid_date(m.group(1), m.group(2), m.group(3))
        if dt:
            candidates.append((dt, 95))

    # 2. DD/MM/YYYY or DD-MM-YYYY or DD.MM.YYYY
    for m in re.finditer(r'\b(0?[1-9]|[12]\d|3[01])[/\-.](0?[1-9]|1[0-2])[/\-.](20\d{2}|25\d{2}|\d{2})\b', txt):
        dt = _valid_date(m.group(3), m.group(2), m.group(1))
        if dt:
            candidates.append((dt, 90))

    # 3. English Month Name: "17 Nov 2026", "Nov 17, 2026", "17 Nov", "Nov 17"
    mon_pat = '|'.join(en_months.keys())
    for m in re.finditer(rf'\b(\d{{1,2}})\s+({mon_pat})\b(?:[,\s]+(\d{{4}}))?', txt, re.I):
        mon_num = en_months[m.group(2).lower()]
        yr = int(m.group(3)) if m.group(3) else today.year
        dt = _valid_date(yr, mon_num, m.group(1))
        if not dt and not m.group(3):
            dt = _valid_date(today.year - 1, mon_num, m.group(1))
        if dt:
            candidates.append((dt, 90 if m.group(3) else 80))

    for m in re.finditer(rf'\b({mon_pat})\s+(\d{{1,2}})\b(?:[,\s]+(\d{{4}}))?', txt, re.I):
        mon_num = en_months[m.group(1).lower()]
        yr = int(m.group(3)) if m.group(3) else today.year
        dt = _valid_date(yr, mon_num, m.group(2))
        if not dt and not m.group(3):
            dt = _valid_date(today.year - 1, mon_num, m.group(2))
        if dt:
            candidates.append((dt, 90 if m.group(3) else 80))

    # 4. Thai Month Name: "17 พ.ย. 2569" or "17 พ.ย."
    th_pat = '|'.join(re.escape(k) for k in th_months.keys())
    for m in re.finditer(rf'(\d{{1,2}})\s*({th_pat})(?:\s*(\d{{2,4}}))?', txt):
        mon_num = th_months.get(m.group(2))
        if mon_num:
            yr = _norm_year(m.group(3)) if m.group(3) else today.year
            if m.group(3) and len(m.group(3)) == 2 and int(m.group(3)) >= 60:
                yr = (2500 + int(m.group(3))) - 543
            dt = _valid_date(yr, mon_num, m.group(1))
            if dt:
                candidates.append((dt, 92 if m.group(3) else 82))

    # 5. Relative keywords: Today / Yesterday
    if not candidates:
        low = txt.lower()
        if re.search(r'\byesterday\b|เมื่อวาน', low):
            candidates.append((today - timedelta(days=1), 70))
        elif re.search(r'\btoday\b|วันนี้', low):
            candidates.append((today, 70))

    if candidates:
        candidates.sort(key=lambda x: x[1], reverse=True)
        return candidates[0][0].strftime('%Y-%m-%d')

    # 6. EXIF DateTime fallback
    if image_path:
        try:
            with Image.open(image_path) as im:
                exif = im.getexif() if hasattr(im, 'getexif') else None
                if exif:
                    raw_dt = exif.get(36867) or exif.get(306)
                    if raw_dt:
                        parsed = datetime.strptime(str(raw_dt)[:10], '%Y:%m:%d').date()
                        if min_valid <= parsed <= today:
                            return parsed.strftime('%Y-%m-%d')
        except Exception:
            pass
    return None


def _prepare_llm_workout_image_b64(image_path):
    """Prepare a crisp, EXIF-corrected <=1280px JPEG base64 string for Vision LLM workout extraction."""
    import io
    import base64
    img = _prepare_ocr_image(image_path)
    resampling = Image.Resampling.LANCZOS if hasattr(Image, 'Resampling') else Image.LANCZOS
    img.thumbnail((1280, 1280), resampling)
    buf = io.BytesIO()
    img.save(buf, format='JPEG', quality=88, optimize=True)
    return base64.b64encode(buf.getvalue()).decode('ascii')


def _normalize_llm_workout_date(raw_date):
    """Validate and normalize an LLM-returned date string into YYYY-MM-DD (within last 400 days..today)."""
    from datetime import date, timedelta

    if not raw_date:
        return None
    s = str(raw_date).strip()
    if not s or s.lower() in ('null', 'none', 'n/a', 'unknown'):
        return None

    today = date.today()
    min_valid = today - timedelta(days=400)

    def _check(y, m, d):
        try:
            y = int(y)
            if y > 2400:
                y -= 543
            elif y < 100:
                y += 2000
            dt = date(y, int(m), int(d))
            if min_valid <= dt <= today:
                return dt.strftime('%Y-%m-%d')
        except ValueError:
            pass
        return None

    m_iso = re.search(r'(20\d{2}|25\d{2})[/\-](0?[1-9]|1[0-2])[/\-](0?[1-9]|[12]\d|3[01])', s)
    if m_iso:
        return _check(m_iso.group(1), m_iso.group(2), m_iso.group(3))

    m_dmy = re.search(r'(0?[1-9]|[12]\d|3[01])[/\-.](0?[1-9]|1[0-2])[/\-.](20\d{2}|25\d{2}|\d{2})', s)
    if m_dmy:
        return _check(m_dmy.group(3), m_dmy.group(2), m_dmy.group(1))

    return _parse_workout_date(s, image_path=None)


def extract_workout_data_with_llm(image_path, con=None):
    """
    Extract workout time (minutes), distance (km), date (YYYY-MM-DD), activity type, and calories
    using the configured Vision LLM (from tb_setting).
    Returns: (result_dict | None, fallback_reason | None, meta_dict)
    """
    import urllib.request
    from datetime import date
    from app.services.nutrition_service import get_llm_config, _extract_json_from_llm_text

    meta = {}
    own_con = False
    try:
        if con is None:
            con = get_db_connection()
            own_con = con is not None
        cfg = get_llm_config(con)
    except Exception as e:
        logger.warning(f"Workout LLM config error: {e}")
        return None, 'config_error', meta
    finally:
        if own_con and con:
            close_db_connection(con)

    if not cfg.get('api_key'):
        return None, 'no_api_key', meta
    base_url = (cfg.get('base_url') or '').strip().rstrip('/')
    if not base_url.startswith('https://'):
        return None, 'invalid_base_url', meta

    model_name = (cfg.get('vision_model') or '').strip()
    if not model_name:
        return None, 'no_vision_model', meta

    try:
        img_b64 = _prepare_llm_workout_image_b64(image_path)
    except Exception as e:
        logger.warning(f"Workout LLM image prep error: {e}")
        return None, 'image_error', meta

    today = date.today()
    today_iso = today.isoformat()
    today_be = today.year + 543

    system_prompt = (
        "You are an expert fitness & workout screenshot data extractor. "
        "Analyze the uploaded workout image (from Apple Watch/Fitness, Samsung Health, Strava, Garmin, Coros, "
        "Huawei Health, Mi Fitness/Zepp, Nike Run Club, Fitbit, treadmill/bike console, or gym app) "
        "and extract accurate workout metrics.\n"
        f"Reference today's date: {today_iso} (Thai Buddhist Era year: {today_be}).\n"
        "Extraction rules:\n"
        "1. time_minutes: Total active/workout duration in MINUTES as a decimal number (e.g., 1:05:30 -> 65.5, 45:00 -> 45, 1h 20m -> 80). "
        "IGNORE phone status-bar clock times (top-left/top-right), pace (min/km), chart axis ticks, and ring goal denominators like '/60MIN'.\n"
        "2. distance_km: Total workout distance in KILOMETERS as a decimal number (convert meters -> m/1000, miles -> mi*1.60934). "
        "If the workout has no distance (e.g., weight training, yoga, HIIT), return null.\n"
        "3. date: Workout date in Gregorian YYYY-MM-DD format. Convert Thai Buddhist Era years (e.g., 2569 or 69 -> 2026) and relative dates ('Today'/'วันนี้' -> today, 'Yesterday'/'เมื่อวาน' -> yesterday). If no date is shown, return null.\n"
        "4. activity_type: Short Thai name of the workout (e.g., 'วิ่ง', 'เดิน', 'ปั่นจักรยาน', 'เวทเทรนนิ่ง', 'ว่ายน้ำ', 'แบดมินตัน', 'ออกกำลังกาย').\n"
        "5. calories: Active/total kcal as integer if shown, else null.\n"
        "6. is_workout_image: true if this image shows a workout summary, fitness tracker, gym machine, or exercise proof; false if unrelated.\n"
        "7. confidence_score: Integer 0-100 reflecting how clearly the numbers were readable.\n"
        "Respond ONLY with a single valid JSON object (no markdown, no extra text):\n"
        '{"is_workout_image": true, "date": "YYYY-MM-DD", "time_minutes": 45.0, "distance_km": 5.2, "activity_type": "วิ่ง", "calories": 320, "confidence_score": 92, "note": "สรุปสั้นๆ ภาษาไทย"}'
    )

    req_body = json.dumps({
        'model': model_name,
        'messages': [
            {'role': 'system', 'content': system_prompt},
            {
                'role': 'user',
                'content': [
                    {'type': 'text', 'text': 'กรุณาอ่านข้อมูลการออกกำลังกายจากรูปนี้และตอบเป็น JSON เท่านั้น'},
                    {'type': 'image_url', 'image_url': {'url': f'data:image/jpeg;base64,{img_b64}'}},
                ],
            },
        ],
        'temperature': 0.1,
        'max_tokens': 450,
    }).encode('utf-8')

    req = urllib.request.Request(
        f"{base_url}/chat/completions",
        data=req_body,
        headers={
            'Authorization': f"Bearer {cfg['api_key']}",
            'Content-Type': 'application/json',
            'User-Agent': 'DreamTeam/2027',
        },
    )

    try:
        with urllib.request.urlopen(req, timeout=22) as resp:
            raw_resp = json.loads(resp.read().decode('utf-8', errors='ignore'))
    except TimeoutError:
        return None, 'timeout', meta
    except Exception as exc:
        err_name = type(exc).__name__
        logger.warning(f"Workout LLM request failed ({err_name}): {exc}")
        return None, f'api_error:{err_name}', meta

    try:
        content = raw_resp['choices'][0]['message']['content']
        parsed = _extract_json_from_llm_text(content)
        if not isinstance(parsed, dict):
            return None, 'invalid_json', meta
    except Exception as exc:
        logger.warning(f"Workout LLM JSON parse failed: {exc}")
        return None, 'invalid_json', meta

    is_workout = parsed.get('is_workout_image')
    if isinstance(is_workout, str):
        is_workout = is_workout.strip().lower() not in ('false', '0', 'no')
    elif is_workout is None:
        is_workout = True
    meta['is_workout_image'] = bool(is_workout)
    meta['note'] = str(parsed.get('note') or '').strip()[:180]

    # Parse time_minutes
    time_val = None
    raw_t = parsed.get('time_minutes')
    if raw_t is not None and str(raw_t).strip() != '':
        try:
            tv = float(raw_t)
            if 1.0 <= tv <= 600.0:
                time_val = round(tv, 2)
                if time_val.is_integer():
                    time_val = int(time_val)
        except (TypeError, ValueError):
            pass

    # Parse distance_km
    dist_val = None
    raw_d = parsed.get('distance_km')
    if raw_d is not None and str(raw_d).strip() != '':
        try:
            dv = float(raw_d)
            if 0.05 <= dv <= 300.0:
                dist_val = round(dv, 2)
        except (TypeError, ValueError):
            pass

    # Parse date (with EXIF fallback if LLM didn't see a date on screen)
    date_val = _normalize_llm_workout_date(parsed.get('date'))
    if not date_val:
        date_val = _parse_workout_date('', image_path=image_path)

    # Parse optional calories & activity_type
    cal_val = None
    raw_c = parsed.get('calories')
    if raw_c is not None and str(raw_c).strip() != '':
        try:
            cv = int(round(float(raw_c)))
            if 10 <= cv <= 10000:
                cal_val = cv
        except (TypeError, ValueError):
            pass

    act_type = str(parsed.get('activity_type') or '').strip()[:60] or None

    # If LLM couldn't extract time or distance, trigger OCR fallback
    if time_val is None and dist_val is None:
        return None, 'no_data', meta

    try:
        conf_score = int(round(float(parsed.get('confidence_score') or 85)))
    except (TypeError, ValueError):
        conf_score = 85
    conf_score = max(10, min(100, conf_score))
    conf_level = 'high' if conf_score >= 75 else ('medium' if conf_score >= 50 else 'low')

    result = {
        'time': time_val,
        'distance': dist_val,
        'date': date_val,
        'confidence': conf_level,
        'confidence_score': conf_score,
        'raw_text': meta['note'],
        'activity_type': act_type,
        'calories': cal_val,
        'is_workout_image': bool(is_workout),
        'note': meta['note'],
        'engine': 'llm',
        'engine_label': 'Vision LLM',
        'model_used': model_name,
        'fallback_used': False,
        'fallback_reason': None,
    }
    return result, None, meta


def extract_workout_data_ocr(image_path):
    """
    Legacy AI (Tesseract OCR + Regex + EXIF) extraction of Time (minutes), Distance (km), and Date (YYYY-MM-DD).
    Returns: { 'time': float|None, 'distance': float|None, 'date': str|None, 'confidence': high|medium|low, 'confidence_score': int, 'raw_text': str, ... }
    """
    result = {
        'time': None,
        'distance': None,
        'date': None,
        'confidence': 'low',
        'confidence_score': 0,
        'raw_text': '',
        'activity_type': None,
        'calories': None,
        'is_workout_image': True,
        'note': '',
        'engine': 'ocr',
        'engine_label': 'AI OCR',
        'model_used': 'tesseract-ocr',
        'fallback_used': False,
        'fallback_reason': None,
    }

    if not OCR_AVAILABLE:
        return result

    try:
        img = _prepare_ocr_image(image_path)

        try:
            text1 = pytesseract.image_to_string(img)
        except Exception as e:
            logger.error(f"OCR Engine Error: {e}")
            result['raw_text'] = f"OCR Error: {e}"
            return result

        best_time_val, best_time_score, best_dist_val, best_dist_score = _parse_workout_ocr_text(text1)
        combined_raw = text1

        # Pass 2: autocontrast grayscale with --psm 6 if nothing found in Pass 1
        if best_time_val is None and best_dist_val is None:
            try:
                gray = ImageOps.autocontrast(img.convert('L'))
                text2 = pytesseract.image_to_string(gray, config='--psm 6')
                t2, ts2, d2, ds2 = _parse_workout_ocr_text(text2)
                if t2 is not None or d2 is not None:
                    best_time_val, best_time_score, best_dist_val, best_dist_score = t2, ts2, d2, ds2
                if text2.strip():
                    combined_raw = (text1 + '\n' + text2).strip()
            except Exception as e2:
                logger.warning(f"OCR Pass 2 Error: {e2}")

        result['raw_text'] = combined_raw
        result['date'] = _parse_workout_date(combined_raw, image_path)

        if best_time_val is not None:
            tv = round(best_time_val, 2)
            result['time'] = int(tv) if tv.is_integer() else tv
        if best_dist_val is not None:
            result['distance'] = round(float(best_dist_val), 2)

        confidence_percent = 0
        if best_time_val is not None:
            confidence_percent = best_time_score
        if best_dist_val is not None:
            if confidence_percent > 0:
                confidence_percent += 10
            else:
                confidence_percent = best_dist_score

        confidence_percent = min(100, max(0, confidence_percent))
        result['confidence_score'] = confidence_percent

        if confidence_percent >= 75:
            result['confidence'] = 'high'
        elif confidence_percent >= 50:
            result['confidence'] = 'medium'
        else:
            result['confidence'] = 'low'

        return result

    except Exception as e:
        logger.error(f"OCR Error: {e}")
        return result


def extract_workout_data(image_path, prefer_llm=True, con=None):
    """
    LLM-first workout data extraction with automatic fallback to Legacy AI (Tesseract OCR).
    1. Attempts Vision LLM (configured in tb_setting) first when prefer_llm=True.
    2. If LLM fails (missing key, timeout, API/network error, invalid JSON, or empty metrics),
       automatically falls back to extract_workout_data_ocr(image_path).
    """
    llm_meta = {}
    fallback_reason = None

    if prefer_llm:
        llm_res, reason, llm_meta = extract_workout_data_with_llm(image_path, con=con)
        if llm_res is not None:
            return llm_res
        fallback_reason = reason or 'llm_unavailable'
        logger.warning(f"Workout Vision LLM unavailable ({fallback_reason}) -> falling back to Legacy AI OCR")

    ocr_res = extract_workout_data_ocr(image_path)
    if prefer_llm:
        ocr_res['fallback_used'] = True
        ocr_res['fallback_reason'] = fallback_reason
        ocr_res['engine_label'] = 'AI สำรอง (OCR)'
        # If both LLM and OCR found no workout metrics and LLM flagged non-workout image, preserve that hint
        if ocr_res.get('time') is None and ocr_res.get('distance') is None:
            if llm_meta.get('is_workout_image') is False:
                ocr_res['is_workout_image'] = False
            if llm_meta.get('note') and not ocr_res.get('note'):
                ocr_res['note'] = llm_meta['note']
    return ocr_res

def train_approval_model(username):
    """
    TRAIN APPROVAL BOT:
    Fetches all approved images for a user, calculates mean histogram, saves to JSON.
    This model is used for AUTO-APPROVE.
    """
    ensure_model_dir()
    con = get_db_connection()
    if not con:
        logger.error("DB Connection failed during training")
        return False
        
    try:
        with con.cursor() as cur:
            # Sample most recent 120 approved images for fast, representative training
            sql = "SELECT wo_pic FROM tb_workout_inputdata WHERE mem_user = %s AND wo_checking = 1 ORDER BY wo_date DESC LIMIT 120"
            cur.execute(sql, (username,))
            rows = cur.fetchall()
            
        if not rows:
            logger.info(f"No approved data for {username}")
            if 'logs' in TRAINING_STATE:
                TRAINING_STATE['logs'].append(f"[{username}] No approved data found.")
            return False

        valid_paths = [r['wo_pic'] for r in rows if r.get('wo_pic') and os.path.exists(r['wo_pic'])]
        if not valid_paths:
            if 'logs' in TRAINING_STATE:
                TRAINING_STATE['logs'].append(f"[{username}] No valid image files on disk.")
            return False

        if 'logs' in TRAINING_STATE:
            TRAINING_STATE['logs'].append(f"[{username}] Processing {len(valid_paths)} images in parallel...")

        from concurrent.futures import ThreadPoolExecutor, as_completed
        hists = []
        with ThreadPoolExecutor(max_workers=6) as pool:
            futs = {pool.submit(calculate_histogram, p): p for p in valid_paths}
            for idx, fut in enumerate(as_completed(futs), 1):
                if STOP_TRAINING:
                    return False
                if idx % 15 == 0 or idx == len(valid_paths):
                    TRAINING_STATE['current'] = f"[{username}] Analyzing Hist {idx}/{len(valid_paths)}"
                h = fut.result()
                if h is not None:
                    hists.append(h)

        if not hists:
            if 'logs' in TRAINING_STATE:
                TRAINING_STATE['logs'].append(f"[{username}] No valid images to learn from.")
            return False
            
        # Calculate Mean Histogram
        TRAINING_STATE['current'] = f"[{username}] Saving Mean Histogram..."
        mean_hist = np.mean(hists, axis=0).tolist()
        
        # Save to file & invalidate prediction cache (sanitize username against path traversal)
        safe_u = re.sub(r'[^A-Za-z0-9_.-]', '_', str(username or 'unknown'))
        model_path = os.path.join(MODEL_DIR, f"{safe_u}_approval.json")
        with open(model_path, 'w') as f:
            json.dump({
                "username": username,
                "type": "approval",
                "histogram": mean_hist,
                "sample_count": len(hists),
                "updated_at": str(np.datetime64('now'))
            }, f)
        _MODEL_HIST_CACHE.pop(username, None)
            
        logger.info(f"Trained Approval model for {username}.")
        if 'logs' in TRAINING_STATE:
            TRAINING_STATE['logs'].append(f"[{username}] Approval Model Saved ({len(hists)} samples)")
        return True
        
    except Exception as e:
        logger.error(f"Error training user {username}: {e}")
        if 'logs' in TRAINING_STATE:
            TRAINING_STATE['logs'].append(f"[{username}] Error: {str(e)}")
        return False
    finally:
        close_db_connection(con)

def train_autofill_model(username):
    """
    TRAIN AUTOFILL BOT:
    Fetches approved images and verifies if OCR can read them correctly.
    Calculates an 'ocr_accuracy' score for the user.
    """
    ensure_model_dir()
    if not OCR_AVAILABLE:
        if 'logs' in TRAINING_STATE:
            TRAINING_STATE['logs'].append(f"[{username}] OCR Library not available. Skipping.")
        return False

    con = get_db_connection()
    if not con:
        return False

    try:
        with con.cursor() as cur:
            # Sample most recent 25 approved images per user for fast parallel OCR calibration
            sql = "SELECT wo_pic, wo_time, wo_distance FROM tb_workout_inputdata WHERE mem_user = %s AND wo_checking = 1 ORDER BY wo_date DESC LIMIT 25"
            cur.execute(sql, (username,))
            rows = cur.fetchall()
            
        if not rows:
            if 'logs' in TRAINING_STATE:
                TRAINING_STATE['logs'].append(f"[{username}] No approved data found.")
            return False

        valid_rows = [r for r in rows if r.get('wo_pic') and os.path.exists(r['wo_pic'])]
        if not valid_rows:
            return False

        ocr_success = 0
        if 'logs' in TRAINING_STATE:
            TRAINING_STATE['logs'].append(f"[{username}] Testing OCR on {len(valid_rows)} recent samples...")

        from concurrent.futures import ThreadPoolExecutor, as_completed
        def _eval_row(row):
            if STOP_TRAINING:
                return False
            ocr_res = extract_workout_data_ocr(row['wo_pic'])
            if ocr_res.get('time') and row.get('wo_time'):
                if abs(ocr_res['time'] - float(row['wo_time'])) < 5:
                    return True
            return False

        with ThreadPoolExecutor(max_workers=4) as pool:
            futs = [pool.submit(_eval_row, r) for r in valid_rows]
            for idx, fut in enumerate(as_completed(futs), 1):
                if STOP_TRAINING:
                    return False
                TRAINING_STATE['current'] = f"[{username}] OCR Scan {idx}/{len(valid_rows)}"
                if fut.result():
                    ocr_success += 1
            
        # Save to file (sanitize username against path traversal)
        safe_u = re.sub(r'[^A-Za-z0-9_.-]', '_', str(username or 'unknown'))
        model_path = os.path.join(MODEL_DIR, f"{safe_u}_autofill.json")
        with open(model_path, 'w') as f:
            json.dump({
                "username": username,
                "type": "autofill",
                "ocr_accuracy": f"{ocr_success}/{len(rows)}",
                "sample_count": len(rows),
                "updated_at": str(np.datetime64('now'))
            }, f)
            
        if 'logs' in TRAINING_STATE:
             TRAINING_STATE['logs'].append(f"[{username}] Autofill Calibration Saved. Accuracy: {ocr_success}/{len(rows)}")
        return True
        
    except Exception as e:
        if 'logs' in TRAINING_STATE:
            TRAINING_STATE['logs'].append(f"[{username}] Error: {str(e)}")
        return False
    finally:
        close_db_connection(con)

import threading
import time

# Global Training State
TRAINING_STATE = {
    'status': 'idle', # idle, running, completed, stopped, error
    'training_type': 'approval',
    'progress': 0,
    'current': '',
    'users_done': 0,
    'total': 0,
    'elapsed_sec': 0,
    'logs': []
}
_TRAINING_START_TS = 0.0
STOP_TRAINING = False

def get_training_status():
    if TRAINING_STATE.get('status') == 'running' and _TRAINING_START_TS > 0:
        TRAINING_STATE['elapsed_sec'] = int(time.time() - _TRAINING_START_TS)
    return TRAINING_STATE

def stop_training():
    global STOP_TRAINING
    STOP_TRAINING = True

def run_training_process(training_type):
    global TRAINING_STATE, STOP_TRAINING, _TRAINING_START_TS
    
    # Reset State
    _TRAINING_START_TS = time.time()
    TRAINING_STATE['status'] = 'running'
    TRAINING_STATE['training_type'] = training_type
    TRAINING_STATE['progress'] = 0
    TRAINING_STATE['users_done'] = 0
    TRAINING_STATE['elapsed_sec'] = 0
    TRAINING_STATE['logs'] = [f"Starting {training_type.upper()} Training..."]
    TRAINING_STATE['current'] = "Initializing..."
    
    STOP_TRAINING = False
    
    logger.info(f"Thread started for {training_type}")
    
    # Pre-flight check for dependencies
    if training_type == 'autofill' and not OCR_AVAILABLE:
        TRAINING_STATE['status'] = 'error'
        TRAINING_STATE['logs'].append("CRITICAL: Tesseract OCR is not available.")
        TRAINING_STATE['logs'].append("Please install Tesseract on the server to use Autofill.")
        TRAINING_STATE['logs'].append("Training Aborted.")
        return
    
    # Get all users
    try:
        TRAINING_STATE['logs'].append("Connecting to Database...")
        con = get_db_connection()
        if not con:
            TRAINING_STATE['status'] = 'error'
            TRAINING_STATE['logs'].append("Database Connection Failed (returned None)")
            return
        TRAINING_STATE['logs'].append("Database Connected. Fetching active users...")
    except Exception as e:
        TRAINING_STATE['status'] = 'error'
        TRAINING_STATE['logs'].append(f"DB Connection Error: {str(e)}")
        return

    users = []
    try:
        with con.cursor() as cur:
            cur.execute("SELECT DISTINCT mem_user FROM tb_workout_inputdata WHERE wo_checking = 1")
            users = [r['mem_user'] for r in cur.fetchall() if r.get('mem_user')]
        TRAINING_STATE['logs'].append(f"Found {len(users)} active users with approved workouts.")
    except Exception as e:
        TRAINING_STATE['status'] = 'error'
        TRAINING_STATE['logs'].append(f"Query Error: {str(e)}")
        return
    finally:
        close_db_connection(con)
        
    total_users = len(users)
    TRAINING_STATE['total'] = total_users
    
    if total_users == 0:
        TRAINING_STATE['status'] = 'completed'
        TRAINING_STATE['logs'].append("No users found to train.")
        TRAINING_STATE['progress'] = 100
        return
    
    for i, user in enumerate(users):
        if STOP_TRAINING:
            TRAINING_STATE['status'] = 'stopped'
            TRAINING_STATE['elapsed_sec'] = int(time.time() - _TRAINING_START_TS)
            TRAINING_STATE['logs'].append("Training Stopped by User.")
            return

        TRAINING_STATE['current'] = f"Processing {user} ({i+1}/{total_users})"
        TRAINING_STATE['progress'] = int((i / total_users) * 100)
        
        if training_type == 'approval':
            train_approval_model(user)
        elif training_type == 'autofill':
            train_autofill_model(user)

        TRAINING_STATE['users_done'] = i + 1
        TRAINING_STATE['elapsed_sec'] = int(time.time() - _TRAINING_START_TS)

    if STOP_TRAINING:
        TRAINING_STATE['status'] = 'stopped'
        TRAINING_STATE['logs'].append("Training Stopped by User.")
        return

    TRAINING_STATE['progress'] = 100
    TRAINING_STATE['status'] = 'completed'
    TRAINING_STATE['current'] = 'Completed'
    TRAINING_STATE['elapsed_sec'] = int(time.time() - _TRAINING_START_TS)
    TRAINING_STATE['logs'].append(f"Training Completed Successfully in {TRAINING_STATE['elapsed_sec']}s.")

def start_training_async(training_type='approval'):
    if TRAINING_STATE.get('status') == 'running':
        return False
    thread = threading.Thread(target=run_training_process, args=(training_type,), daemon=True)
    thread.start()
    return True

def train_all_users():
    """
    Trains models for all users who have approved data.
    """
    global TRAINING_STATE, STOP_TRAINING
    
    con = get_db_connection()
    if not con: 
        TRAINING_STATE['status'] = 'error'
        TRAINING_STATE['logs'].append("Database connection failed.")
        return 0
        
    count = 0
    try:
        TRAINING_STATE['logs'].append("Fetching users...")
        with con.cursor() as cur:
            cur.execute("SELECT DISTINCT mem_user FROM tb_workout_inputdata WHERE wo_checking = 1")
            users = cur.fetchall()
            
        total_users = len(users)
        TRAINING_STATE['total'] = total_users
        TRAINING_STATE['logs'].append(f"Found {total_users} users to process.")
        
        for i, user_row in enumerate(users):
            if STOP_TRAINING:
                TRAINING_STATE['status'] = 'stopped'
                TRAINING_STATE['logs'].append("Training stopped by user.")
                break
                
            user = user_row['mem_user']
            TRAINING_STATE['current'] = f"Processing {user} ({i+1}/{total_users})"
            
            # Update progress (0-90% reserved for processing, 100% for completion)
            progress = int(((i) / total_users) * 90)
            TRAINING_STATE['progress'] = progress
            
            if train_approval_model(user):
                count += 1
                TRAINING_STATE['logs'].append(f"Successfully trained model for {user}")
            else:
                TRAINING_STATE['logs'].append(f"Skipped/Failed for {user}")
                
        if not STOP_TRAINING:
            TRAINING_STATE['status'] = 'completed'
            TRAINING_STATE['progress'] = 100
            TRAINING_STATE['current'] = 'Process Complete'
            TRAINING_STATE['logs'].append(f"Training finished. Updated {count} models.")
                
    except Exception as e:
        logger.error(f"Error in train_all_users: {e}")
        TRAINING_STATE['status'] = 'error'
        TRAINING_STATE['logs'].append(f"Error: {e}")
    finally:
        close_db_connection(con)
        
    return count

_MODEL_HIST_CACHE = {}


def predict(username, image_path):
    """
    Compares image to user model.
    Returns: score (0-100), message
    """
    safe_u = re.sub(r'[^A-Za-z0-9_.-]', '_', str(username or 'unknown'))
    model_path = os.path.join(MODEL_DIR, f"{safe_u}_approval.json")
    
    if not os.path.exists(model_path):
        return 0, "No model found"
        
    try:
        mtime = os.path.getmtime(model_path)
        cached = _MODEL_HIST_CACHE.get(username)
        if cached and cached[0] == mtime:
            target_hist = cached[1]
        else:
            with open(model_path, 'r') as f:
                model = json.load(f)
            target_hist = np.array(model["histogram"], dtype=np.float64)
            if len(_MODEL_HIST_CACHE) > 500:
                _MODEL_HIST_CACHE.clear()
            _MODEL_HIST_CACHE[username] = (mtime, target_hist)
        
        # Calc Image Hist
        current_hist = calculate_histogram(image_path)
        if current_hist is None:
            return 0, "Image error"
            
        current_hist = np.asarray(current_hist, dtype=np.float64)
        
        # Histogram Intersection (Sum of min of each bin)
        intersection = np.sum(np.minimum(target_hist, current_hist))
        score = float(intersection * 100)
        
        return score, "Success"
        
    except Exception as e:
        logger.error(f"Prediction error: {e}")
        return 0, str(e)
