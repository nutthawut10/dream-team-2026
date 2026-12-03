<div align="center">

![Dream Team 2026 Banner](docs/images/hero-banner.png)

# Dream Team 2026

**Team Fitness Challenge Platform · AI Health Analytics · LINE Official Account Bot · Google SSO**

แพลตฟอร์มบันทึกและแข่งขันออกกำลังกายสำหรับทีม พร้อมระบบวิเคราะห์สุขภาพด้วย AI, LINE Chatbot ครบวงจร และแอป Android (TWA)

[![Python](https://img.shields.io/badge/Python-3.11+-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![Flask](https://img.shields.io/badge/Flask-Web_App-000000?logo=flask&logoColor=white)](https://flask.palletsprojects.com/)
[![FastAPI](https://img.shields.io/badge/FastAPI-REST_API-009688?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![MySQL](https://img.shields.io/badge/MySQL-Database-4479A1?logo=mysql&logoColor=white)](https://www.mysql.com/)
[![LINE Messaging API](https://img.shields.io/badge/LINE-Messaging_API-06C755?logo=line&logoColor=white)](https://developers.line.biz/)
[![Google OAuth 2.0](https://img.shields.io/badge/Google-SSO_OAuth_2.0-4285F4?logo=google&logoColor=white)](https://developers.google.com/identity)

[ภาษาไทย](#-ภาษาไทย) • [English](#-english) • [Screenshots](#-screenshots) • [Quick Start](#-quick-start)

</div>

---

## 🇹🇭 ภาษาไทย

### ที่มาของโปรเจกต์
**Dream Team 2026** เริ่มจากการที่อยากทำระบบเก็บสถิติออกกำลังกายให้เพื่อนๆ ในทีมได้ช่วยกันกระตุ้นความสม่ำเสมอตลอดทั้งปี (ตั้งเป้าร่วมกันผ่านเกณฑ์ ≥ 80% ของจำนวนวันในซีซั่น) จากเว็บลงผลออกกำลังกายธรรมดา ก็ค่อยๆ ต่อยอดมาเรื่อยๆ จนตอนนี้มีครบทั้ง Dashboard วิเคราะห์ผล, ระบบตรวจหลักฐานอัตโนมัติ, AI ช่วยพยากรณ์น้ำหนัก, LINE Chatbot ที่ส่งรูปอาหาร/รูปหน้าปัดเครื่องชั่งน้ำหนักเข้าไปคำนวณได้เลย ไปจนถึงการเชื่อมต่อ Google SSO และแพ็กเป็นแอป Android (TWA)

### ฟีเจอร์หลักที่มีในเวอร์ชันนี้

- **📊 Team Dashboard & Leaderboard (`/dashboard`)**
  - สรุปความคืบหน้ารายบุคคลแบบ strict **1 วันนับไม่เกิน 1 แต้ม** (`COUNT(DISTINCT DATE(wo_date))`) พร้อมเส้นมาร์กเกณฑ์เป้าหมาย 80%
  - ตัวกรองสถานะ (`ทั้งหมด` / `ผ่านเกณฑ์` / `ต่ำกว่า 80%`) และค้นหาชื่อแบบ Real-time
  - **Team Synergy & Top 5 Leaders** แสดงเป้ารวมระยะทาง/วันออกกำลังกาย และอันดับผู้นำทั้งระยะทางและเวลา
  - **Recent Activity Feed** ดูรูปหลักฐานและกดส่งกำลังใจ (Cheer) ให้เพื่อนร่วมทีมได้ทันที
  - รองรับทั้ง **Light Mode & Dark Mode** และจัด Layout ให้ใช้งานสะดวกทุกขนาดหน้าจอ (Desktop / Tablet / Mobile)

- **🧠 My Health Dashboard & AI Weight Prediction (`/health/my_health`)**
  - บันทึกและติดตามค่าน้ำหนัก, Body Fat %, Muscle Mass %, Visceral Fat, ความดันโลหิต, BMR และ Metabolic Age
  - **AI Ensemble Weight Predictor** พยากรณ์แนวโน้มน้ำหนักล่วงหน้า (ค่าเริ่มต้น 3 เดือน ปรับได้ 1–24 เดือน) โดยรวม 3 โมเดลเข้าด้วยกัน:
    1. **NIH Kevin Hall Physiological ODE** (จำลองการปรับตัวของระบบเผาผลาญตามหลักสรีรวิทยา)
    2. **Damped Holt Exponential Smoothing** (จับเทรนด์ระยะสั้นแบบลดความชันไม่ให้พุ่งหลุดความจริง)
    3. **HuberRegressor (`scikit-learn`)** (Robust ML regression ทนต่อค่าแกว่งของน้ำหนักน้ำในร่างกาย)
  - รองรับการซิงก์ก้าวเดินรายวัน (`/health_sync`) และ **Face / Body Transformation Studio** จัดแนวภาพอัตโนมัติพร้อมสร้างภาพ Before–After

- **🤖 LINE Official Account Chatbot (ครบจบในแชตเดียว)**
  - **AI Vision**: ส่งรูปอาหารเพื่อประเมินแคลอรี่/สารอาหาร หรือส่งรูปหน้าจอเครื่องชั่งน้ำหนัก/เครื่องวัดความดันให้ AI อ่านค่าลงฐานข้อมูลอัตโนมัติ
  - **คำสั่งด่วน**: `#สรุป` (Carousel 4 การ์ด: ภาพรวมทีม → Top 10 → ก้าวเดินวันนี้ → สถิติส่วนตัวเทียบทีม), `#ดื่มน้ำ`, `#มื้อวันนี้`, `#เหรียญฉัน`, `#ตารางซ้อม` (AI วางแผน 7 วัน)
  - **Voice Message**: พูดส่งข้อความเสียงใน LINE แล้วถอดความด้วย **Groq Whisper**
  - **Admin Tools & Automation**: `#รอตรวจ` (กดอนุมัติ/ปฏิเสธหลักฐานจากแชตได้ใน 1 แตะ), `#ประกาศ`, แจ้งเตือนช่วยรักษา Streak ตอน 19:00 น. และสรุปรายสัปดาห์เช้าวันจันทร์

- **🔐 Authentication & Member Hub (`/loginpage`, `/showmember`)**
  - รองรับ **Google SSO (OAuth 2.0)** พร้อมระบบยืนยันตัวตนเพื่อผูกกับบัญชีสมาชิกเดิมอัตโนมัติ (`/auth/google/link`)
  - หน้า **Member Hub (`/showmember`)** สำหรับ Admin ดูสถานะการเชื่อม Google SSO / LINE Bot, สถิติออกกำลังกาย, ก้าวเดิน, น้ำหนักล่าสุด, สลับ Active/Inactive หรือ Unlink บัญชีได้ในคลิกเดียว พร้อม **Audit Log**

---

## 🇬🇧 English

### About the Project
**Dream Team 2026** started as an internal fitness challenge tracker to help a group of friends stay consistent throughout the year (targeting ≥ 80% active days per season). Over time, it evolved into a full-stack wellness platform combining a responsive web dashboard, automated workout proof verification, a multi-model AI weight forecasting engine, an interactive LINE Official Account chatbot, Google SSO, and an Android TWA wrapper.

### Key Features

- **📊 Team Dashboard & Leaderboard (`/dashboard`)**
  - Strict daily scoring (`COUNT(DISTINCT DATE(wo_date))` — max 1 point/day) with a visual 80% target benchmark on every member's progress bar.
  - Real-time search and status filter pills (`All`, `On Track ≥80%`, `Below 80%`).
  - **Team Synergy & Top 5 Leaders** tracking cumulative team days, distance, and top performers by distance and duration.
  - **Recent Activity Feed** with proof lightbox preview and 1-tap cheer reactions.
  - Full **Light & Dark Mode** support across Desktop, Tablet, and Mobile viewports.

- **🧠 My Health Dashboard & AI Weight Prediction (`/health/my_health`)**
  - Track Weight, Body Fat %, Muscle Mass %, Visceral Fat, Blood Pressure, BMR, and Metabolic Age.
  - **3-Model AI Ensemble Weight Predictor** (default 3-month horizon, customizable 1–24 months) blending:
    1. **NIH Kevin Hall Physiological ODE** (metabolic adaptation curve)
    2. **Damped Holt Exponential Smoothing** (damped local trend)
    3. **scikit-learn `HuberRegressor`** (outlier-robust regression)
  - Daily step sync (`/health_sync`) and **Face & Body Transformation Studio** with auto-alignment and Before–After collage generation.

- **🤖 LINE Official Account Chatbot**
  - **AI Vision**: Send meal photos for calorie & macro estimates, or scale/BP monitor photos for automatic health logging.
  - **Rich Flex Commands**: `#สรุป` (4-card Carousel: Team Overview → Top 10 → Today's Steps → Personal vs Team), hydration tracker (`#ดื่มน้ำ`), daily meals (`#มื้อวันนี้`), badges (`#เหรียญฉัน`), and AI 7-day training plans (`#ตารางซ้อม`).
  - **Voice Support**: Voice message transcription powered by **Groq Whisper**.
  - **Proactive Workers & Admin Controls**: 1-tap approval queue (`#รอตรวจ`), team broadcasts (`#ประกาศ`), 19:00 streak rescue nudges, and Monday morning briefings.

- **🔐 Google SSO & Member Hub (`/loginpage`, `/showmember`)**
  - **Google OAuth 2.0 SSO** with 1-time account linking (`/auth/google/link`) against existing member accounts.
  - **Admin Member Hub** showing per-member telemetry (workouts, steps, latest weight, studio photos), Google SSO & LINE Bot link status, 1-click Active/Inactive toggle, 1-click SSO unlink, and full Audit Logs.

---

## 📸 Screenshots

| AI Health Dashboard & Weight Forecast | LINE Official Account Chatbot |
| :---: | :---: |
| ![My Health Dashboard & AI Forecast](docs/images/health-ai-preview.png) | ![LINE Chatbot Showcase](docs/images/line-bot-preview.png) |

---

## 🛠 Tech Stack

| Layer | Technologies |
| :--- | :--- |
| **Backend** | Python 3.11+, Flask, FastAPI (REST API), Uvicorn, PyMySQL (Connection Pool) |
| **Security & Auth** | Authlib (Google OAuth 2.0), Flask-WTF (CSRF), Flask-Talisman, Flask-Limiter, Werkzeug |
| **AI & Data Science** | scikit-learn (`HuberRegressor`), NumPy, Groq API (Llama Vision & Whisper), EasyOCR / Tesseract, OpenCV, Pillow |
| **Messaging** | LINE Messaging API (Flex Messages, Rich Carousel, Quick Replies, Proactive Workers) |
| **Frontend** | Bootstrap 5, Bootstrap Icons, Chart.js + DataLabels, Vanilla JS, Custom Light/Dark Theme |
| **Mobile** | Android Trusted Web Activity (`android-twa/`) |

---

## 📁 Project Structure

```text
.
├── view.py                  # Main Flask + ASGI (Uvicorn) entrypoint
├── server.py                # MySQL connection pool & DB helpers (reads .env)
├── oauth_config.py          # Google / OAuth 2.0 provider config (reads .env)
├── extensions.py            # Shared Flask extensions (CSRF, Limiter, OAuth)
├── API/                     # FastAPI endpoints for external / mobile sync
├── app/
│   ├── routes/              # Modular blueprints (dashboard, health, member, user, approval, line_bot, ...)
│   ├── services/            # AI weight predictor, LINE bot, media studio, nutrition, OCR, proactive workers
│   └── utils/               # Shared helpers & decorators
├── templates/               # Jinja2 HTML templates (Light & Dark responsive UI)
├── static/                  # CSS, JS, icons (user uploads ignored by git)
├── android-twa/             # Android TWA project wrapper
├── docs/images/             # README showcase assets
├── .env.example             # Environment variables template
└── requirements.txt         # Python dependencies
```

---

## 🚀 Quick Start

### 1. Clone & Install Dependencies
```bash
git clone https://github.com/nutthawut10/dream-team-2026.git
cd dream-team-2026
python -m venv .venv
# Windows
.venv\Scripts\activate
# macOS / Linux
source .venv/bin/activate

pip install -r requirements.txt
```

### 2. Configure Environment Variables
คัดลอกไฟล์ `.env.example` เป็น `.env` แล้วใส่ค่าของตัวเอง (ไฟล์ `.env` ถูกตั้งค่าไว้ใน `.gitignore` เพื่อไม่ให้หลุดขึ้น GitHub):

```bash
cp .env.example .env
```

```env
DB_HOST=localhost
DB_USER=root
DB_PASS=your_database_password
DB_NAME=db_dreamteam

FLASK_ENV=development
FLASK_SECRET_KEY=your-long-random-secret
APP_BASE_URL=http://localhost:1000

GOOGLE_CLIENT_ID=your-google-client-id.apps.googleusercontent.com
GOOGLE_CLIENT_SECRET=your-google-client-secret
GROQ_API_KEY=your-groq-api-key
```

### 3. Run the Server
```bash
python view.py
```
เปิดเบราว์เซอร์ไปที่ `http://localhost:1000` (หรือพอร์ตที่ตั้งค่าไว้)

---

## 🔒 Security Notes
- ข้อมูลลับทั้งหมด (รหัสผ่าน Database, Google OAuth Secret, API Keys, SSL Certificates, `.env` และรูปอัปโหลดของสมาชิก) ถูกแยกออกจาก repository และป้องกันไว้ใน `.gitignore` เรียบร้อยแล้ว
- หากนำไปใช้งานจริงบน Production แนะนำให้ตั้งค่า `FLASK_ENV=production`, เปิด HTTPS และกำหนด Authorized Redirect URI ของ Google OAuth เป็น `https://<your-domain>/auth/google/callback`

---

## 📄 License
This project is shared for learning, reference, and community inspiration. Feel free to fork and adapt it for your own team!
