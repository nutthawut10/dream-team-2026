import base64
import logging
import os
import subprocess
import tempfile
import requests
from PIL import Image, ImageDraw, ImageFont

logger = logging.getLogger(__name__)

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
LOGO_PATH = os.path.join(PROJECT_ROOT, 'static', 'login_logo.png')
RICH_MENU_IMG_PATH = os.path.join(PROJECT_ROOT, 'static', 'uploads', 'line_chat', 'dreamteam_rich_menu.png')

LINE_API_BASE = 'https://api.line.me/v2/bot'
LINE_DATA_BASE = 'https://api-data.line.me/v2/bot'

# Exact 3x2 symmetrical clickable regions (2500 x 1686) for Big-Visual Bento Menu
RICH_MENU_AREAS = [
    {"bounds": {"x": 0, "y": 0, "width": 833, "height": 843},
     "action": {"type": "message", "label": "ลงข้อมูล", "text": "#วิธีลงข้อมูล"}},
    {"bounds": {"x": 833, "y": 0, "width": 833, "height": 843},
     "action": {"type": "message", "label": "สถิติฉัน", "text": "#สถิติฉัน"}},
    {"bounds": {"x": 1666, "y": 0, "width": 834, "height": 843},
     "action": {"type": "message", "label": "สรุปทีม", "text": "#สรุป"}},
    {"bounds": {"x": 0, "y": 843, "width": 833, "height": 843},
     "action": {"type": "message", "label": "โค้ช AI", "text": "#คุยกับAI"}},
    {"bounds": {"x": 833, "y": 843, "width": 833, "height": 843},
     "action": {"type": "message", "label": "ยืนยันตัวตน", "text": "#ยืนยันตัวตน"}},
    {"bounds": {"x": 1666, "y": 843, "width": 834, "height": 843},
     "action": {"type": "message", "label": "วิธีใช้", "text": "#ช่วย"}},
]


def _logo_data_uri():
    if os.path.exists(LOGO_PATH):
        try:
            with open(LOGO_PATH, 'rb') as f:
                return "data:image/png;base64," + base64.b64encode(f.read()).decode('ascii')
        except Exception:
            pass
    return ""


def _build_rich_menu_html():
    logo_uri = _logo_data_uri()
    logo_img = f'<img src="{logo_uri}" class="dt-mini-logo" alt="DT">' if logo_uri else ''
    return f"""<!DOCTYPE html>
<html lang="th">
<head>
<meta charset="UTF-8">
<link href="https://fonts.googleapis.com/css2?family=Prompt:wght@600;700&display=swap" rel="stylesheet">
<style>
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  html, body {{
    width: 2500px;
    height: 1686px;
    overflow: hidden;
    background: #EEF2F7;
    font-family: 'Prompt', 'Leelawadee UI', 'Tahoma', sans-serif;
    -webkit-font-smoothing: antialiased;
  }}
  .canvas {{
    width: 2500px;
    height: 1686px;
    padding: 34px;
    display: grid;
    grid-template-columns: repeat(3, 1fr);
    grid-template-rows: repeat(2, 1fr);
    gap: 28px;
    background: linear-gradient(180deg, #F4F6FA 0%, #E8EEF6 100%);
  }}
  .card {{
    position: relative;
    border-radius: 48px;
    background: #FFFFFF;
    border: 2px solid #E2E8F0;
    box-shadow: 0 16px 38px rgba(15, 23, 42, 0.06), 0 2px 6px rgba(15, 23, 42, 0.03);
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    gap: 28px;
    padding: 40px 32px;
    overflow: hidden;
  }}
  .card-hero {{
    background: linear-gradient(145deg, #1E3A8A 0%, #2563EB 55%, #0EA5E9 100%);
    border: none;
    box-shadow: 0 22px 52px rgba(37, 99, 235, 0.28);
  }}
  .dt-badge {{
    position: absolute;
    top: 32px;
    left: 34px;
    display: inline-flex;
    align-items: center;
    gap: 12px;
    background: rgba(255, 255, 255, 0.16);
    border: 1.5px solid rgba(255, 255, 255, 0.28);
    padding: 8px 20px 8px 10px;
    border-radius: 999px;
    color: #FFFFFF;
    font-size: 26px;
    font-weight: 600;
    letter-spacing: 0.03em;
  }}
  .dt-mini-logo {{
    width: 44px;
    height: 44px;
    border-radius: 50%;
    object-fit: cover;
  }}
  .illus {{
    width: 340px;
    height: 340px;
    display: flex;
    align-items: center;
    justify-content: center;
    flex-shrink: 0;
  }}
  .label {{
    font-size: 72px;
    font-weight: 700;
    color: #0F172A;
    letter-spacing: -0.02em;
    line-height: 1.1;
    text-align: center;
  }}
  .card-hero .label {{
    color: #FFFFFF;
  }}
</style>
</head>
<body>
<div class="canvas">
  <!-- 1. ลงข้อมูล (Big Camera + Plus Visual) -->
  <div class="card card-hero">
    <div class="dt-badge">{logo_img}<span>DREAM TEAM</span></div>
    <div class="illus">
      <svg width="320" height="320" viewBox="0 0 200 200" fill="none">
        <circle cx="100" cy="100" r="90" fill="rgba(255,255,255,0.14)"/>
        <rect x="34" y="62" width="132" height="92" rx="24" fill="#FFFFFF"/>
        <path d="M72 62L82 44H118L128 62H72Z" fill="#DBEAFE"/>
        <circle cx="100" cy="108" r="28" fill="#2563EB"/>
        <circle cx="100" cy="108" r="15" fill="#93C5FD"/>
        <circle cx="144" cy="82" r="7" fill="#38BDF8"/>
        <circle cx="154" cy="144" r="28" fill="#10B981" stroke="#1D4ED8" stroke-width="6"/>
        <path d="M154 132V156M142 144H166" stroke="#FFFFFF" stroke-width="8" stroke-linecap="round"/>
      </svg>
    </div>
    <div class="label">ลงข้อมูล</div>
  </div>

  <!-- 2. สถิติฉัน (Big Rising Chart + Heart Visual) -->
  <div class="card">
    <div class="illus">
      <svg width="320" height="320" viewBox="0 0 200 200" fill="none">
        <circle cx="100" cy="100" r="88" fill="#ECFDF5"/>
        <rect x="42" y="106" width="28" height="52" rx="12" fill="#6EE7B7"/>
        <rect x="86" y="74" width="28" height="84" rx="12" fill="#10B981"/>
        <rect x="130" y="46" width="28" height="112" rx="12" fill="#047857"/>
        <path d="M46 84L88 58L138 34" stroke="#059669" stroke-width="7" stroke-linecap="round" stroke-dasharray="1 0"/>
        <circle cx="144" cy="34" r="12" fill="#F59E0B" stroke="#FFFFFF" stroke-width="5"/>
      </svg>
    </div>
    <div class="label">สถิติฉัน</div>
  </div>

  <!-- 3. สรุปทีม (Big Golden Trophy + Podium Visual) -->
  <div class="card">
    <div class="illus">
      <svg width="320" height="320" viewBox="0 0 200 200" fill="none">
        <circle cx="100" cy="100" r="88" fill="#FFFBEB"/>
        <path d="M58 58H40C40 84 52 96 68 96" stroke="#F59E0B" stroke-width="11" stroke-linecap="round"/>
        <path d="M142 58H160C160 84 148 96 132 96" stroke="#F59E0B" stroke-width="11" stroke-linecap="round"/>
        <path d="M58 46H142V86C142 110 123 128 100 128C77 128 58 110 58 86V46Z" fill="#F59E0B"/>
        <path d="M72 56H128V84C128 100 115 112 100 112C85 112 72 100 72 84V56Z" fill="#FBBF24"/>
        <rect x="90" y="124" width="20" height="24" fill="#D97706"/>
        <rect x="64" y="144" width="72" height="18" rx="9" fill="#B45309"/>
        <path d="M100 66L105 78L118 79L108 87L111 100L100 93L89 100L92 87L82 79L95 78L100 66Z" fill="#FFFFFF"/>
      </svg>
    </div>
    <div class="label">สรุปทีม</div>
  </div>

  <!-- 4. โค้ช AI (Big Modern Chat Bubble + Sparkle Visual) -->
  <div class="card">
    <div class="illus">
      <svg width="320" height="320" viewBox="0 0 200 200" fill="none">
        <circle cx="100" cy="100" r="88" fill="#F5F3FF"/>
        <rect x="36" y="48" width="128" height="96" rx="30" fill="#7C3AED"/>
        <path d="M68 142L52 164L92 144H68Z" fill="#7C3AED"/>
        <circle cx="76" cy="96" r="10" fill="#FFFFFF"/>
        <circle cx="100" cy="96" r="10" fill="#DDD6FE"/>
        <circle cx="124" cy="96" r="10" fill="#FFFFFF"/>
        <path d="M156 34L162 48L176 54L162 60L156 74L150 60L136 54L150 48L156 34Z" fill="#F59E0B"/>
      </svg>
    </div>
    <div class="label">โค้ช AI</div>
  </div>

  <!-- 5. ยืนยันตัวตน (Big Verified Shield Visual) -->
  <div class="card">
    <div class="illus">
      <svg width="320" height="320" viewBox="0 0 200 200" fill="none">
        <circle cx="100" cy="100" r="88" fill="#F0F9FF"/>
        <path d="M100 32L154 54V98C154 134 131 160 100 172C69 160 46 134 46 98V54L100 32Z" fill="#0284C7"/>
        <path d="M100 46L142 63V98C142 126 124 147 100 158C76 147 58 126 58 98V63L100 46Z" fill="#38BDF8"/>
        <path d="M76 102L93 119L126 84" stroke="#FFFFFF" stroke-width="13" stroke-linecap="round" stroke-linejoin="round"/>
      </svg>
    </div>
    <div class="label">ยืนยันตัวตน</div>
  </div>

  <!-- 6. วิธีใช้ (Big Open Guide Book Visual) -->
  <div class="card">
    <div class="illus">
      <svg width="320" height="320" viewBox="0 0 200 200" fill="none">
        <circle cx="100" cy="100" r="88" fill="#F1F5F9"/>
        <rect x="44" y="42" width="112" height="120" rx="22" fill="#334155"/>
        <rect x="56" y="54" width="88" height="96" rx="14" fill="#FFFFFF"/>
        <rect x="70" y="74" width="60" height="12" rx="6" fill="#2563EB"/>
        <rect x="70" y="98" width="48" height="10" rx="5" fill="#94A3B8"/>
        <rect x="70" y="118" width="38" height="10" rx="5" fill="#CBD5E1"/>
        <circle cx="144" cy="144" r="24" fill="#0EA5E9" stroke="#FFFFFF" stroke-width="6"/>
        <path d="M144 136V146M144 153H144.1" stroke="#FFFFFF" stroke-width="6" stroke-linecap="round"/>
      </svg>
    </div>
    <div class="label">วิธีใช้</div>
  </div>
</div>
</body>
</html>"""


def _render_html_to_png_chrome(html_str, out_path):
    """Render exact 2500x1686 PNG via headless Chrome for crisp Figma-grade typography & SVG icons."""
    chrome_candidates = [
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    ]
    chrome_bin = next((p for p in chrome_candidates if os.path.exists(p)), None)
    if not chrome_bin:
        return False

    tmp_html = os.path.join(tempfile.gettempdir(), "dt_rich_menu_render.html")
    with open(tmp_html, 'w', encoding='utf-8') as f:
        f.write(html_str)

    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    file_url = "file:///" + tmp_html.replace("\\", "/")
    proc = subprocess.run(
        [
            chrome_bin,
            "--headless=new",
            "--disable-gpu",
            "--hide-scrollbars",
            "--force-device-scale-factor=1",
            "--window-size=2500,1686",
            "--virtual-time-budget=3500",
            f"--screenshot={out_path}",
            file_url,
        ],
        capture_output=True,
        timeout=30,
    )
    if proc.returncode == 0 and os.path.exists(out_path) and os.path.getsize(out_path) > 10000:
        # Ensure exact 2500x1686 dimensions (LINE rejects even 1px mismatch)
        with Image.open(out_path) as im:
            if im.size != (2500, 1686):
                im = im.convert('RGB').resize((2500, 1686), Image.Resampling.LANCZOS)
                im.save(out_path, format='PNG', optimize=True)
        return True
    return False


def generate_rich_menu_image(out_path=RICH_MENU_IMG_PATH):
    """Generate Figma-grade 2500x1686px Dream Team Bento Rich Menu PNG."""
    html_str = _build_rich_menu_html()
    try:
        if _render_html_to_png_chrome(html_str, out_path):
            return out_path
    except Exception as e:
        logger.warning(f"Chrome Rich Menu render fallback: {e}")

    # Clean light fallback if Chrome is unavailable
    img = Image.new('RGB', (2500, 1686), '#EEF2F7')
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    img.save(out_path, format='PNG', optimize=True)
    return out_path


def deploy_default_rich_menu(token):
    """Create, upload image, and set the Figma-grade Dream Team Bento Rich Menu as default for all users."""
    if not token:
        return False, None, "Missing Channel Access Token"

    img_path = generate_rich_menu_image()
    rich_menu_body = {
        "size": {"width": 2500, "height": 1686},
        "selected": True,
        "name": "Dream Team 2027 Editorial Bento Menu",
        "chatBarText": "เมนู Dream Team",
        "areas": RICH_MENU_AREAS,
    }

    headers = {'Authorization': f'Bearer {token}', 'Content-Type': 'application/json'}
    r1 = requests.post(f"{LINE_API_BASE}/richmenu", headers=headers, json=rich_menu_body, timeout=20)
    if r1.status_code != 200:
        return False, None, f"Create richmenu failed ({r1.status_code}): {r1.text}"
    rm_id = r1.json().get('richMenuId')

    with open(img_path, 'rb') as f:
        r2 = requests.post(
            f"{LINE_DATA_BASE}/richmenu/{rm_id}/content",
            headers={'Authorization': f'Bearer {token}', 'Content-Type': 'image/png'},
            data=f.read(),
            timeout=30,
        )
    if r2.status_code != 200:
        return False, rm_id, f"Upload richmenu image failed ({r2.status_code}): {r2.text}"

    r3 = requests.post(
        f"{LINE_API_BASE}/user/all/richmenu/{rm_id}",
        headers={'Authorization': f'Bearer {token}'},
        timeout=20,
    )
    if r3.status_code != 200:
        return False, rm_id, f"Set default richmenu failed ({r3.status_code}): {r3.text}"

    return True, rm_id, "ติดตั้ง Rich Menu ดีไซน์ใหม่เรียบร้อยแล้ว"


def build_quick_reply(is_verified=False):
    """Build sleek Quick Reply shortcut chips attached to bot replies (max 13 items)."""
    items = [
        {"type": "action", "action": {"type": "message", "label": "🍽️ ส่งอาหาร", "text": "#ส่งอาหาร"}},
        {"type": "action", "action": {"type": "message", "label": "✨ ส่งหน้า", "text": "#ส่งหน้า"}},
        {"type": "action", "action": {"type": "message", "label": "🧍 ส่งหุ่น", "text": "#ส่งหุ่น"}},
        {"type": "action", "action": {"type": "message", "label": "📊 สถิติฉัน", "text": "#สถิติฉัน"}},
        {"type": "action", "action": {"type": "message", "label": "🩺 สุขภาพ", "text": "#สุขภาพ"}},
        {"type": "action", "action": {"type": "message", "label": "🥗 โภชนาการ", "text": "#โภชนาการ"}},
        {"type": "action", "action": {"type": "message", "label": "👟 ก้าวเดิน", "text": "#ก้าวเดิน"}},
        {"type": "action", "action": {"type": "message", "label": "⚔️ ดวลคู่แข่ง", "text": "#ดวล"}},
        {"type": "action", "action": {"type": "message", "label": "🏆 สรุปทีม", "text": "#สรุป"}},
        {"type": "action", "action": {"type": "message", "label": "📅 ประวัติ", "text": "#ประวัติ"}},
        {"type": "action", "action": {"type": "message", "label": "🎲 ภารกิจ", "text": "#ภารกิจ"}},
        {"type": "action", "action": {"type": "message", "label": "📄 รายงาน PDF", "text": "#รายงานpdf"}},
    ]
    if not is_verified:
        items.insert(0, {"type": "action", "action": {"type": "message", "label": "🔐 ยืนยันตัวตน", "text": "#ยืนยันตัวตน"}})
    else:
        items.append({"type": "action", "action": {"type": "message", "label": "🤖 โค้ช AI", "text": "#คุยกับAI"}})
    return {"items": items[:13]}


def _rm_pill(text, bg="#1e293b", color="#38bdf8"):
    return {
        "type": "box", "layout": "horizontal",
        "contents": [{
            "type": "box", "layout": "vertical", "backgroundColor": bg, "cornerRadius": "99px",
            "paddingStart": "10px", "paddingEnd": "10px", "paddingTop": "3px", "paddingBottom": "3px", "flex": 0,
            "contents": [{"type": "text", "text": text, "size": "xxs", "weight": "bold", "color": color, "adjustMode": "shrink-to-fit"}],
        }],
    }


def build_verify_flex(verify_url, code):
    """2026 Editorial Flex Card for 1-click Web Identity Verification."""
    return {
        "type": "flex",
        "altText": f"🔐 ยืนยันตัวตน Dream Team (รหัส {code})",
        "contents": {
            "type": "bubble",
            "size": "kilo",
            "header": {
                "type": "box", "layout": "vertical", "backgroundColor": "#0f172a", "paddingAll": "18px",
                "contents": [
                    _rm_pill("SECURITY • 1-CLICK VERIFY", "#1e293b", "#38bdf8"),
                    {"type": "text", "text": "🔐 ยืนยันตัวตน Dream Team", "color": "#ffffff", "weight": "bold", "size": "lg", "margin": "md", "wrap": True},
                    {"type": "text", "text": "เชื่อมบัญชี LINE กับเว็บอย่างปลอดภัย", "color": "#94a3b8", "size": "xs", "margin": "xs", "wrap": True},
                ],
            },
            "body": {
                "type": "box", "layout": "vertical", "spacing": "md", "paddingAll": "18px", "backgroundColor": "#ffffff",
                "contents": [
                    {"type": "text", "text": "กดปุ่มด้านล่างเพื่อล็อกอินเว็บและยืนยันตัวตน 1 คลิก เพื่อปลดล็อกข้อมูลสุขภาพ ก้าวเดิน โภชนาการ และบันทึกออกกำลังกายอัตโนมัติครับ", "wrap": True, "size": "sm", "color": "#334155"},
                    {
                        "type": "box", "layout": "vertical", "backgroundColor": "#eff6ff", "borderWidth": "1px", "borderColor": "#bfdbfe",
                        "cornerRadius": "14px", "paddingAll": "14px", "alignItems": "center",
                        "contents": [
                            {"type": "text", "text": "รหัสยืนยัน (หมดอายุใน 10 นาที)", "size": "xxs", "color": "#64748b", "wrap": True, "align": "center"},
                            {"type": "text", "text": str(code), "size": "xxl", "weight": "bold", "color": "#1d4ed8", "margin": "xs"},
                        ],
                    },
                ],
            },
            "footer": {
                "type": "box", "layout": "vertical", "spacing": "sm", "paddingAll": "14px", "backgroundColor": "#f8fafc",
                "contents": [
                    {
                        "type": "button", "style": "primary", "color": "#2563eb", "height": "sm",
                        "action": {"type": "uri", "label": "ยืนยันตัวตนบนเว็บ (1 คลิก)", "uri": verify_url},
                    }
                ],
            },
        },
    }


def build_workout_prompt_flex():
    """2026 Editorial Flex Card explaining how to log workouts via LINE or Web."""
    return {
        "type": "flex",
        "altText": "📸 วิธีส่งข้อมูลออกกำลังกาย Dream Team",
        "contents": {
            "type": "bubble",
            "size": "kilo",
            "header": {
                "type": "box", "layout": "vertical", "backgroundColor": "#064e3b", "paddingAll": "18px",
                "contents": [
                    _rm_pill("SMART WORKOUT LOGGING", "#065f46", "#6ee7b7"),
                    {"type": "text", "text": "📸 ส่งข้อมูลออกกำลังกาย", "color": "#ffffff", "weight": "bold", "size": "lg", "margin": "md"},
                    {"type": "text", "text": "เลือกส่งได้ 3 วิธีง่ายๆ รองรับหลายรูปพร้อมกัน", "color": "#a7f3d0", "size": "xs", "margin": "xs", "wrap": True},
                ],
            },
            "body": {
                "type": "box", "layout": "vertical", "spacing": "sm", "paddingAll": "16px", "backgroundColor": "#ffffff",
                "contents": [
                    {"type": "text", "text": "• ส่งรูปหน้าจอออกกำลังกาย (ส่งหลายรูปพร้อมกันได้) — AI อ่านวันที่/เวลา/ระยะทางลงเว็บให้อัตโนมัติ", "wrap": True, "size": "sm", "color": "#1e293b"},
                    {"type": "text", "text": "• พิมพ์คำสั่ง: #ลงข้อมูล 45 5.2 วิ่งเช้า", "wrap": True, "size": "sm", "color": "#1e293b"},
                    {"type": "text", "text": "• อัปเดตก้าวเดินเร็ว: #บันทึกก้าว 8500", "wrap": True, "size": "sm", "color": "#1e293b"},
                ],
            },
            "footer": {
                "type": "box", "layout": "vertical", "spacing": "sm", "paddingAll": "14px", "backgroundColor": "#f8fafc",
                "contents": [
                    {
                        "type": "button", "style": "primary", "color": "#059669", "height": "sm",
                        "action": {"type": "uri", "label": "เปิดหน้าลงข้อมูลบนเว็บ", "uri": "https://dreamteam.nutthawut.dev/workout_input"},
                    }
                ],
            },
        },
    }


def build_help_carousel_flex():
    """2026 Editorial 3-card Swipeable Flex Carousel Guide for Dream Team Bot."""
    return {
        "type": "flex",
        "altText": "📖 คู่มือการใช้งาน Dream Team Bot",
        "contents": {
            "type": "carousel",
            "contents": [
                {
                    "type": "bubble", "size": "kilo",
                    "header": {
                        "type": "box", "layout": "vertical", "backgroundColor": "#0f172a", "paddingAll": "16px",
                        "contents": [
                            _rm_pill("GUIDE 1 / 3", "#1e293b", "#38bdf8"),
                            {"type": "text", "text": "📊 สถิติ ก้าวเดิน & ส่งผล", "color": "#ffffff", "weight": "bold", "size": "md", "margin": "sm"},
                            {"type": "text", "text": "ส่งหลายรูปพร้อมกันได้ มีระบบจัดคิว", "color": "#94a3b8", "size": "xs", "wrap": True},
                        ],
                    },
                    "body": {
                        "type": "box", "layout": "vertical", "spacing": "sm", "paddingAll": "16px", "backgroundColor": "#ffffff",
                        "contents": [
                            {"type": "text", "text": "• ส่งรูปหน้าจอออกกำลังกาย — AI ลงเว็บให้อัตโนมัติ", "wrap": True, "size": "sm", "color": "#1e293b"},
                            {"type": "text", "text": "• #ก้าวเดิน ดูกราฟ 7 วัน / #บันทึกก้าว 8500", "wrap": True, "size": "sm", "color": "#1e293b"},
                            {"type": "text", "text": "• #สถิติฉัน #ประวัติ #ดวล #ภารกิจ #รายงานpdf", "wrap": True, "size": "sm", "color": "#1e293b"},
                        ],
                    },
                    "footer": {
                        "type": "box", "layout": "vertical", "paddingAll": "12px", "backgroundColor": "#f8fafc",
                        "contents": [
                            {"type": "button", "style": "primary", "color": "#2563eb", "height": "sm",
                             "action": {"type": "message", "label": "📊 ดูสถิติของฉัน", "text": "#สถิติฉัน"}}
                        ],
                    },
                },
                {
                    "type": "bubble", "size": "kilo",
                    "header": {
                        "type": "box", "layout": "vertical", "backgroundColor": "#064e3b", "paddingAll": "16px",
                        "contents": [
                            _rm_pill("GUIDE 2 / 3", "#065f46", "#6ee7b7"),
                            {"type": "text", "text": "🩺 สุขภาพ & โภชนาการ", "color": "#ffffff", "weight": "bold", "size": "md", "margin": "sm"},
                            {"type": "text", "text": "วิเคราะห์ร่างกาย + เป้าแคลอรีส่วนตัว", "color": "#a7f3d0", "size": "xs", "wrap": True},
                        ],
                    },
                    "body": {
                        "type": "box", "layout": "vertical", "spacing": "sm", "paddingAll": "16px", "backgroundColor": "#ffffff",
                        "contents": [
                            {"type": "text", "text": "• #ส่งอาหาร #มื้อวันนี้ #ดื่มน้ำ — วิเคราะห์แคลอรี & น้ำดื่ม", "wrap": True, "size": "sm", "color": "#1e293b"},
                            {"type": "text", "text": "• #ส่งสุขภาพ สแกนเครื่องชั่ง/ความดัน • #ส่งหน้า #ส่งหุ่น #เทียบหน้า", "wrap": True, "size": "sm", "color": "#1e293b"},
                            {"type": "text", "text": "• #ตารางซ้อม #เหรียญฉัน • ส่งข้อความเสียง 🎤 คุยกับโค้ชได้!", "wrap": True, "size": "sm", "color": "#1e293b"},
                        ],
                    },
                    "footer": {
                        "type": "box", "layout": "vertical", "paddingAll": "12px", "backgroundColor": "#f8fafc",
                        "contents": [
                            {"type": "button", "style": "primary", "color": "#059669", "height": "sm",
                             "action": {"type": "message", "label": "🩺 ดูสุขภาพของฉัน", "text": "#สุขภาพ"}}
                        ],
                    },
                },
                {
                    "type": "bubble", "size": "kilo",
                    "header": {
                        "type": "box", "layout": "vertical", "backgroundColor": "#312e81", "paddingAll": "16px",
                        "contents": [
                            _rm_pill("GUIDE 3 / 3", "#3730a3", "#c7d2fe"),
                            {"type": "text", "text": "🤖 โค้ช AI & ยืนยันตัวตน", "color": "#ffffff", "weight": "bold", "size": "md", "margin": "sm"},
                            {"type": "text", "text": "คุยธรรมชาติได้ทุกเรื่อง 24 ชม.", "color": "#c7d2fe", "size": "xs", "wrap": True},
                        ],
                    },
                    "body": {
                        "type": "box", "layout": "vertical", "spacing": "sm", "paddingAll": "16px", "backgroundColor": "#ffffff",
                        "contents": [
                            {"type": "text", "text": "• แชท 1-on-1: พิมพ์คุยหรือถามอะไรก็ได้เลย", "wrap": True, "size": "sm", "color": "#1e293b"},
                            {"type": "text", "text": "• ในกลุ่ม: พิมพ์ #ถาม <คำถาม> หรือขึ้นต้น 'บอท ...'", "wrap": True, "size": "sm", "color": "#1e293b"},
                            {"type": "text", "text": "• พิมพ์ #ยืนยันตัวตน เพื่อเชื่อมบัญชีเว็บ 1 คลิก", "wrap": True, "size": "sm", "color": "#1e293b"},
                        ],
                    },
                    "footer": {
                        "type": "box", "layout": "vertical", "spacing": "xs", "paddingAll": "12px", "backgroundColor": "#f8fafc",
                        "contents": [
                            {"type": "button", "style": "primary", "color": "#4f46e5", "height": "sm",
                             "action": {"type": "message", "label": "🤖 คุยกับโค้ช AI", "text": "#คุยกับAI"}},
                            {"type": "button", "style": "secondary", "height": "sm",
                             "action": {"type": "uri", "label": "🌐 เปิดเว็บ Dream Team", "uri": "https://dreamteam.nutthawut.dev/dashboard"}},
                        ],
                    },
                },
            ],
        },
    }
