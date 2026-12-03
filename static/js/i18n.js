/* =====================================================================
   Dream Team High-Performance Bilingual Engine (TH <-> EN)
   - Whitespace-normalized EXACT_MAP + REGEX_RULES (zero partial-word corruption)
   - O(1) translation Map cache + Targeted MutationObserver (rAF batched)
   - Lossless Thai restoration via WeakMap
   ===================================================================== */
(function () {
  if (window.DTI18n) return;

  const STORAGE_KEY = 'dt_lang';
  const COOKIE_NAME = 'dt_lang';
  const MAX_CACHE_SIZE = 5000;

  const EXACT_MAP = {
    // --- Navbar, Header, Footer, Common Actions ---
    'ข้อมูลของฉัน': 'My Data',
    'ข้อมูลฉัน': 'My Data',
    'ลงข้อมูล': 'Log Workout',
    'การแจ้งเตือน': 'Notifications',
    'การแจ้งเตือนส่วนตัว': 'Personal Notifications',
    'การแจ้งเตือน & SMTP': 'Notifications & SMTP',
    'อ่านทั้งหมด': 'Mark all read',
    'กำลังโหลด...': 'Loading...',
    'กำลังตรวจสอบ...': 'Checking...',
    'กำลังโหลดข้อมูลสุขภาพ...': 'Loading health data...',
    'กำลังวิเคราะห์ภาพด้วย AI...': 'Analyzing image with AI...',
    'กำลังส่งไฟล์ไปยังเซิร์ฟเวอร์...': 'Uploading files to server...',
    'กำลังเตรียมอัปโหลดข้อมูล...': 'Preparing upload...',
    'กำลังทยอยดาวน์โหลดไฟล์ PNG...': 'Downloading PNG files...',
    'ไม่มีการแจ้งเตือนใหม่': 'No new notifications',
    'เปิดรับการแจ้งเตือนผ่านเบราว์เซอร์': 'Enable browser notifications',
    'การแจ้งเตือนถูกปิดกั้น': 'Notifications blocked',
    'สลับโหมดสี': 'Toggle theme',
    'โปรไฟล์': 'Profile',
    'ออกจากระบบ': 'Log off',
    'เข้าสู่ระบบ': 'Sign In',
    'จดจำการเข้าสู่ระบบ': 'Remember me',
    'สมัครสมาชิก': 'Register',
    'การสมัครสมาชิก': 'Registration',
    'ติดตั้งแอป': 'Install App',
    'เพิ่มข่าวสาร': 'Add News',
    'จัดการข่าวสาร': 'Manage News',
    'จัดการ / แก้ไขข่าวสาร (Admin)': 'Manage / Edit News (Admin)',
    'จัดการประกาศ': 'Announcements',
    'ข่าวสารและกิจกรรม (News Feed)': 'News & Activities Feed',
    'ข่าวทั้งหมด': 'All News',
    'ข่าวล่าสุด': 'Latest News',
    'บันทึก': 'Save',
    '+ บันทึก': '+ Save',
    'บันทึกข้อมูล': 'Save Data',
    'บันทึกการเปลี่ยนแปลง': 'Save Changes',
    'บันทึกการตั้งค่า': 'Save Settings',
    'บันทึกรูปภาพ': 'Save Photo',
    'บันทึกรูป PNG': 'Save PNG',
    'ยกเลิก': 'Cancel',
    'ปิด': 'Close',
    'กลับ': 'Back',
    'ยืนยัน': 'Confirm',
    'ยืนยันใช้สิทธิ์': 'Confirm Use',
    'รับทราบ (Acknowledge)': 'Acknowledge',
    'ยอมรับ': 'Accept',
    'แก้ไข': 'Edit',
    'แก้ไขข้อมูล': 'Edit Data',
    'ลบ': 'Delete',
    'ลบข้อมูล': 'Delete Data',
    'ค้นหา': 'Search',
    'ล้าง': 'Clear',
    'ล้างทั้งหมด': 'Clear All',
    'รีเซ็ต': 'Reset',
    'ทั้งหมด': 'All',
    'ดูทั้งหมด': 'View All',
    'ดูเพิ่มเติม': 'View More',
    'ย้อนกลับ': 'Back',
    'ถัดไป': 'Next',
    'ก่อนหน้า': 'Previous',
    'คัดลอก': 'Copy',
    'คัดลอกแล้ว': 'Copied',
    'ดาวน์โหลด': 'Download',
    'ส่ง': 'Send',
    'ส่งข้อมูล': 'Submit',
    'กด': 'Press',
    'อัปเดต': 'Update',
    'Update ล่าสุด': 'Last Updated',
    'กำลังบันทึก...': 'Saving...',
    'กำลังแชร์...': 'Sharing...',
    'กำลังค้นหาเพลง...': 'Searching tracks...',
    'สำเร็จ': 'Success',
    'ข้อผิดพลาด': 'Error',
    'กรุณาลองใหม่อีกครั้งภายหลัง': 'Please try again later',
    'สถานะ': 'Status',
    'ทุกสถานะ': 'All Statuses',
    'วันที่': 'Date',
    'วันที่ :': 'Date:',
    'วันที่และเวลา': 'Date & Time',
    'เวลา': 'Time',
    'ระยะเวลา :': 'Duration:',
    'ระยะ': 'Distance',
    'ระยะทาง': 'Distance',
    'ระยะทาง (Optional):': 'Distance (Optional):',
    'รูปภาพ': 'Photo',
    'รูปภาพ :': 'Photo:',
    'จัดการ': 'Actions',
    'การกระทำ': 'Action',
    'รายละเอียด': 'Details',
    'หมายเหตุ': 'Note',
    'การ์ด': 'Card',
    'ตาราง': 'Table',
    'จำนวน': 'Count',
    'จำนวนครั้ง': 'Sessions',
    'ปี': 'Year',
    'เดือน': 'Month',
    'วัน': 'Days',
    'ชม.': 'hrs',
    'ชั่วโมง': 'hours',
    'นาที': 'min',
    'น.': 'm',
    'กม.': 'km',
    'ครั้ง': 'times',
    'คน': 'people',
    'น้อย': 'Less',
    'มาก': 'More',
    'เมื่อสักครู่': 'Just now',
    '0 รายการ': '0 items',
    '0 รูป': '0 photos',
    '0 ไฟล์': '0 files',
    '0 / 0 รายการ': '0 / 0 items',
    'พร้อมส่ง 0/0': 'Ready 0/0',
    'สำเร็จ 0': 'Uploaded 0',
    'รายการพร้อมส่ง': 'Items ready to submit',
    '-- เลือกรายชื่อ --': '-- Select Member --',

    // --- Login & Register ---
    'ภาพรวม': 'Overview',
    'ภาพกิจกรรม': 'Gallery',
    'เสียงจากทีม': 'Team Voices',
    'อันดับทีม': 'Leaderboard',
    'ความสามารถระบบ': 'Features',
    'ออกกำลังกายทุกวัน': 'Workout Every Day,',
    'สร้างวินัยไปด้วยกัน': 'Build Discipline Together',
    'พื้นที่ติดตามความสม่ำเสมอและสุขภาพของสมาชิกในทีม บันทึกผลการออกกำลังกายผ่านภาพถ่ายพร้อมระบบอ่านค่าอัตโนมัติ เป้าหมาย': 'Track team workout consistency and health metrics. Log workouts via photos with AI OCR auto-read. Annual goal:',
    'สมาชิกในทีม': 'Team Members',
    'ชั่วโมงสะสมรวม': 'Total Hours Logged',
    'ดูอันดับความสม่ำเสมอ': 'View Consistency Ranking',
    'ชมภาพกิจกรรมล่าสุด': 'View Latest Gallery',
    'เข้าสู่ระบบสมาชิก': 'Member Sign In',
    'ลงชื่อเข้าใช้ด้วยบัญชีสมาชิกของคุณ': 'Sign in with your member account',
    'ชื่อผู้ใช้งาน (Username)': 'Username',
    'รหัสพนักงาน / ชื่อผู้ใช้': 'Employee ID / Username',
    'ชื่อผู้ใช้': 'Username',
    'รหัสผ่าน': 'Password',
    'รหัสผ่าน (Password)': 'Password',
    'ยืนยันรหัสผ่าน': 'Confirm Password',
    'ยืนยันรหัสผ่าน (Confirm)': 'Confirm Password',
    'ลืมรหัสผ่าน?': 'Forgot password?',
    'จดจำฉันไว้ในระบบ': 'Remember me',
    'เข้าสู่ระบบด้วย Google': 'Sign in with Google',
    'หรือ': 'OR',
    'ยังไม่มีบัญชี?': "Don't have an account?",
    'สมัครสมาชิกใหม่': 'Create Account',
    'มีบัญชีอยู่แล้ว?': 'Already have an account?',
    'มีบัญชีสมาชิกอยู่แล้ว?': 'Already have a member account?',
    'สมัครสมาชิกเลย': 'Register Now',
    'ลงทะเบียนสมาชิก': 'Member Registration',
    'กรอกข้อมูลให้ครบถ้วน หลังสมัครรอ Admin อนุมัติเพื่อเข้าใช้งาน': 'Complete your details below. Admin approval is required before signing in.',
    'สมัครสมาชิกเพื่อบันทึกผลการออกกำลังกายรายวัน ติดตามกราฟสุขภาพ และร่วมภารกิจกับเพื่อนในทีม': 'Sign up to log daily workouts, track health charts, and join team missions.',
    'ดูอันดับ & กติกาทีม': 'View Leaderboard & Rules',
    'ปิดรับสมัครสมาชิก': 'Registration Closed',
    'ปิดรับสมัครสมาชิกชั่วคราว': 'Registration Temporarily Closed',
    'ขออภัย ขณะนี้ระบบปิดรับสมัครสมาชิกชั่วคราว': 'Sorry, new registrations are temporarily closed',
    '01 / ข้อมูลบัญชีผู้ใช้': '01 / Account Credentials',
    '02 / ข้อมูลส่วนตัวและสังกัด': '02 / Personal & Company Info',
    'ชื่อจริง': 'First Name',
    'ชื่อจริง (First Name)': 'First Name',
    'นามสกุล': 'Last Name',
    'นามสกุล (Last Name)': 'Last Name',
    'ชื่อ': 'First Name',
    'อีเมล': 'Email',
    'อีเมล (Email)': 'Email',
    'บริษัท': 'Company',
    'บริษัท / สังกัด (Company / Department)': 'Company / Department',
    'เพศ': 'Gender',
    'ชาย': 'Male',
    'ชาย (Male)': 'Male',
    'หญิง': 'Female',
    'หญิง (Female)': 'Female',
    'วันเกิด': 'Birthdate',
    'วันเกิด (Birth Date)': 'Birth Date',
    'อายุ': 'Age',
    'อายุ (ปี)': 'Age (yrs)',
    'อายุ (คำนวณอัตโนมัติจากวันเกิด)': 'Age (auto-calculated from birthdate)',
    'คอมเมนต์ล่าสุดจากสมาชิก': 'Latest Team Comments',
    'รีเซ็ตรหัสผ่าน': 'Reset Password',
    'ส่งลิงก์รีเซ็ตรหัสผ่าน': 'Send Reset Link',
    'ภาพความประทับใจจากกิจกรรมทีม': 'Highlights from Team Activities',
    'อัปเดตสดจากรายการที่ผ่านการอนุมัติ': 'Live updates from approved workouts',
    'มาตรฐานการนับผลประจำปี': 'Annual Qualification Standards',
    'ออกแบบมาเพื่อใช้งานจริงทุกวัน': 'Built for Everyday Consistency',
    'ลดขั้นตอนซ้ำซ้อน ให้คุณโฟกัสกับการออกกำลังกายได้เต็มที่': 'Less friction so you can stay focused on your workouts.',
    'อัปโหลดภาพจาก Apple Watch, Garmin หรือ Strava ระบบช่วยดึงเวลาและระยะทางให้ทันที ลดเวลาการกรอกข้อมูล': 'Upload screenshots from Apple Watch, Garmin, or Strava—AI extracts duration and distance automatically.',
    'บันทึกจากนาฬิกาหรือแอปออกกำลังกาย พร้อมภาพหลักฐาน': 'Log directly from your fitness watch or app with photo proof.',
    'บันทึกน้ำหนัก ไขมัน มวลกล้ามเนื้อ และความดันเทียบกับเป้าหมาย': 'Track weight, body fat, muscle mass, and blood pressure against your goals.',
    'รักษาความต่อเนื่องและใช้สิทธิ์ Streak Freeze ได้เมื่อจำเป็น': 'Keep your streak alive with Streak Freeze protection when needed.',
    'ส่งกำลังใจให้เพื่อนร่วมทีม ปลดล็อกเหรียญรางวัล และสร้างการ์ดสรุปผลงานสวยๆ แชร์ลงกลุ่มได้ทันที': 'Cheer on teammates, unlock achievement badges, and share recap cards.',
    'ติดตามผลสุขภาพและรายงาน PDF รายบุคคลได้ทันที': 'Track personal health metrics and export PDF reports anytime.',
    'รองรับ AI อ่านค่าเวลาและระยะทางจากภาพอัตโนมัติ': 'AI-powered OCR reads workout time and distance from photos.',
    'พร้อมเริ่มต้นหรือยัง?': 'Ready to Get Started?',

    // --- Dashboard ---
    'กติกา': 'Rules',
    'กติกาหลัก': 'Core Rules',
    'กติกาสำคัญ': 'Important Rules',
    'กติกาและข้อมูลสำคัญ': 'Rules & Key Information',
    'กติกาและเงื่อนไข': 'Rules & Guidelines',
    'ภารกิจทีม': 'Team Missions',
    'ภารกิจสะสมยอดรวมทั้งทีม': 'Team-wide Collective Missions',
    'สร้างภารกิจใหม่': 'Create Mission',
    'ชื่อภารกิจ': 'Mission Title',
    'ประเภทเป้าหมาย': 'Goal Metric',
    'ปิดภารกิจ': 'Close Mission',
    'ความก้าวหน้าของทีม': 'Team Progress',
    'ความคืบหน้า': 'Progress',
    'ตารางอันดับสมาชิก': 'Member Leaderboard',
    'อันดับความสม่ำเสมอ': 'Consistency Ranking',
    'ความสม่ำเสมอปัจจุบัน': 'Current Consistency',
    'ความสม่ำเสมอเฉลี่ย': 'Average Consistency',
    'ผู้ที่ยังอยู่ในการแข่งขัน': 'Active Competitors',
    'ยังอยู่ในแข่งขัน': 'Still In',
    'ผู้ที่ออกจากการแข่งขัน': 'Eliminated / Inactive',
    'ต่อเนื่อง': 'Streak',
    'สถิติรายเดือน': 'Monthly Statistics',
    'ความเคลื่อนไหวล่าสุด': 'Recent Activity',
    'ยังไม่มีกิจกรรมล่าสุด': 'No recent activities yet',
    'โพสต์กิจกรรมล่าสุด': 'Recent Workout Posts',
    'Executive Highlights • ภาพรวมสถิติสำคัญ': 'Executive Highlights • Key Metrics Overview',
    'ตารางเปรียบเทียบข้อมูลสุขภาพ • เรียงตาม % ไขมันที่ลดลงมากที่สุด (First - Latest)': 'Health Comparison • Ranked by Greatest Body Fat % Reduction (First - Latest)',
    'กิโลเมตรรวม': 'Total Distance (km)',
    'กิจกรรมที่อนุมัติ': 'Approved Activities',
    'การออกกำลังกายต่อเนื่อง': 'Workout Streak',
    'นับจำนวนวันออกกำลังกายต่อเนื่อง': 'Consecutive workout days count',
    '*นับจำนวนวันออกกำลังกายต่อเนื่อง': '*Consecutive workout days count',
    '- นับจำนวนวันต่อเนื่อง -': '- Consecutive Days -',
    'ผ่าน': 'Passed',
    'ผ่าน (Approved)': 'Approved',
    'ผ่านเกณฑ์ (≥80%)': 'On Track (≥80%)',
    'ต่ำกว่าเกณฑ์ (<80%)': 'Below Target (<80%)',
    'ผู้ตรวจ': 'Reviewer',
    'อนุมัติแล้ว': 'Approved',
    'รออนุมัติ': 'Pending',
    'รอตรวจสอบ': 'Pending Review',
    'ไม่อนุมัติ': 'Rejected',
    'ไม่ผ่าน': 'Rejected',
    'แบบร่าง': 'Draft',
    'ข้อมูลซ้ำ': 'Duplicate',
    'ข้อมูลไม่ครบถ้วน': 'Incomplete Data',
    'ส่งกำลังใจ': 'Send Cheer',
    'ให้กำลังใจ': 'Cheer',
    'ความคิดเห็น': 'Comments',
    'คอมเมนต์': 'Comments',
    'แสดงความคิดเห็น': 'Comment',
    'เพิ่มความคิดเห็น': 'Add a comment',
    'เขียนความคิดเห็น...': 'Write a comment...',
    'กำลังใจและความคิดเห็นจากสมาชิก': 'Team Cheers & Comments',
    'กระดานข้อความและกำลังใจ (Wall)': 'Wall & Cheers',
    'PNG Image (ครบทุกหน้า)': 'PNG Image (All Pages)',
    'ไม่มีข้อมูล': 'No data available',
    'ยังไม่มีข้อมูล': 'No data yet',

    // --- IG Stories System ---
    'เพิ่มสตอรี่': 'Add Story',
    'เพิ่มสตอรี่ใหม่': 'Add New Story',
    'ลงสตอรี่': 'Post Story',
    'สตอรี่ของคุณ': 'Your Story',
    'ใหม่': 'New',
    'สร้างสตอรี่': 'Create Story',
    'สร้างสตอรี่ใหม่ (IG Story)': 'Create New Story (IG Story)',
    'แตะเพื่อเลือกรูปหรือวิดีโอ': 'Tap to choose photo or video',
    'หรือกดปุ่ม Aa / 🎨 ด้านบนเพื่อสร้างสตอรี่ข้อความ': 'Or tap Aa / 🎨 above to create a text story',
    'แตะเพื่อพิมพ์ข้อความ • ลากเพื่อย้ายตำแหน่ง': 'Tap to type • Drag to move',
    'พิมพ์ข้อความ...': 'Type text...',
    'ไว้ด้านบน': 'Top',
    'ไว้ตรงกลาง': 'Center',
    'ไว้ด้านล่าง': 'Bottom',
    'เสร็จ': 'Done',
    'เลือกสติกเกอร์': 'Choose Sticker',
    '🕒 เวลาตอนนี้': '🕒 Current Time',
    'นำสติกเกอร์ออก': 'Remove Sticker',
    'พิมพ์ข้อความสติกเกอร์เอง...': 'Type custom sticker...',
    'ตกลง': 'OK',
    'เลือกเพลง & เลื่อนท่อนเพลง': 'Music & Clip Scrubber',
    'สลับสไตล์การ์ดเพลง': 'Switch Card Style',
    'ค้นหาเพลง EDM / ไทย / สากล...': 'Search EDM / Thai / Global songs...',
    '🎆 EDM & บีตมันส์ๆ (24)': '🎆 EDM & Workout Beats (24)',
    '🔊 EDM Festival': '🔊 EDM Festival',
    '⚡ Dance Club': '⚡ Dance Club',
    '💥 Gym Phonk': '💥 Gym Phonk',
    '🔥 ฮิตไทย': '🔥 Thai Hits',
    '✨ สากล': '✨ Global Hits',
    '🎹 บีตในตัว (16)': '🎹 Built-in Beats (16)',
    'แชร์สตอรี่': 'Share Story',
    'ใช้เพลงนี้': 'Select',
    'ปักหมุดเป็น Highlight บนโปรไฟล์': 'Pin as Profile Highlight',
    'ส่งข้อความ...': 'Send message...',
    'ส่งข้อความตอบกลับแล้ว ✓': 'Reply sent ✓',
    'ผู้เข้าชมและการตอบกลับ': 'Viewers & Replies',
    'ผู้เข้าชมทั้งหมด': 'All Viewers',
    'ยังไม่มีผู้เข้าชม': 'No viewers yet',
    'ไม่พบเพลง': 'No tracks found',
    'ไม่พบเพลงที่ค้นหา': 'No tracks found',
    'โหลดรายการเพลงไม่สำเร็จ': 'Failed to load tracks',

    // --- Profile & Public Profile & Export ---
    'แก้ไขโปรไฟล์': 'Edit Profile',
    'แชร์โปรไฟล์': 'Share Profile',
    'แก้ไขข้อมูลส่วนตัว': 'Personal Info',
    '+ เพิ่ม Bio & กีฬาที่ชอบ': '+ Add Bio & Sports',
    'แก้ไข Bio / กีฬาที่ชอบ': 'Edit Bio / Sports',
    'แก้ไข Bio & กีฬาที่ชอบ': 'Edit Bio & Favorite Sports',
    'แสดงใต้ชื่อโปรไฟล์ของคุณให้เพื่อนในทีมเห็น': 'Shown under your profile name for teammates to see',
    'คำคม / เป้าหมายสุขภาพ (Bio)': 'Motto / Fitness Bio',
    'เช่น วิ่งวันละนิด จิตแจ่มใส เป้าหมายปีนี้ Sub-2 Half Marathon!': 'e.g. Run a little every day. Goal: Sub-2 Half Marathon!',
    'สูงสุด 240 ตัวอักษร': 'Max 240 characters',
    'กีฬา / กิจกรรมที่ชอบ': 'Favorite Sports / Activities',
    'เช่น วิ่ง, ปั่นจักรยาน, เวทเทรนนิ่ง, แบดมินตัน': 'e.g. Running, Cycling, Weight Training, Badminton',
    'คั่นด้วยเครื่องหมายจุลภาค (,) ได้สูงสุด 6 แท็ก': 'Comma-separated (,), up to 6 tags',
    'ถูกใจโปรไฟล์': 'Like Profile',
    '👍 ถูกใจโปรไฟล์': '👍 Like Profile',
    '👍 ถูกใจ': '👍 Like',
    '❤️ รักเลย': '❤️ Love',
    '🔥 ไฟลุก': '🔥 Fire',
    '👏 สุดยอด': '👏 Clap',
    '😮 ว้าว': '😮 Wow',
    'ถูกใจ': 'Like',
    'รักเลย': 'Love',
    'ไฟลุก': 'Fire',
    'สุดยอด': 'Clap',
    'ว้าว': 'Wow',
    'วันออกกำลังกาย': 'Workout Days',
    'เวลาสะสมทั้งหมด': 'Total Duration',
    'ระยะทางรวม & Streak': 'Total Distance & Streak',
    'ระยะทางรวม': 'Total Distance',
    'กำลังใจที่ได้รับ': 'Cheers Received',
    'รายชื่อผู้ส่งกำลังใจ': 'People Who Reacted',
    'สถิติสูงสุดส่วนตัว': 'Personal Best',
    'นานสุดใน 1 วัน': 'Longest in 1 Day',
    'ไกลสุดใน 1 วัน': 'Farthest in 1 Day',
    'เดือนที่ฟิตที่สุด': 'Most Active Month',
    'เผาผลาญสะสม': 'Est. Calories Burned',
    'kcal (โดยประมาณ)': 'kcal (estimated)',
    'สุขภาพล่าสุด': 'Latest Health',
    'ส่วนตัว': 'Private',
    'น้ำหนัก': 'Weight',
    'ไขมัน': 'Body Fat',
    'กล้ามเนื้อ': 'Muscle',
    'ความดัน': 'Blood Pressure',
    'ดูประวัติสุขภาพ': 'Health History',
    'ดูกราฟสุขภาพเต็มๆ': 'View Full Health Charts',
    'บันทึกผล': 'Log Health',
    'ยังไม่มีข้อมูลสุขภาพ': 'No health records yet',
    'ยังไม่มีบันทึกผลสุขภาพ': 'No health records yet',
    'บันทึกข้อมูลสุขภาพครั้งแรก': 'Log first health record',
    'ยังไม่มีข้อความบนกระดาน เป็นคนแรกที่ทักทายเลย!': 'No wall messages yet. Be the first to say hi!',
    'ปลดล็อกแล้ว': 'Unlocked',
    'ความสม่ำเสมอรายวันตลอดทั้งปี (ชี้ที่ช่องเพื่อดูรายละเอียด)': 'Daily consistency throughout the year (hover a cell for details)',
    'แนวโน้มรายเดือน': 'Monthly Trends',
    'ความสม่ำเสมอรายวันในสัปดาห์': 'Weekly Day-of-Week Consistency',
    'นาทีรวม': 'Total Mins',
    'ระยะทาง (km)': 'Distance (km)',
    'จำนวนวัน': 'Active Days',
    'ต่อเนื่องสูงสุด': 'Best Streak',
    'เปลี่ยนรูปโปรไฟล์': 'Change Profile Photo',
    'อัปโหลดรูปโปรไฟล์ใหม่': 'Upload New Photo',
    'แชร์โปรไฟล์สาธารณะ': 'Share Public Profile',
    'เปิดใช้งานลิงก์แชร์สาธารณะ': 'Enable Public Share Link',
    'คนนอกไม่ต้องล็อกอินก็สามารถเปิดดูโปรไฟล์นี้ได้': 'Anyone with this link can view your profile without logging in',
    'ลิงก์สำหรับแชร์': 'Shareable Link',
    'เปิดดูตัวอย่าง': 'Preview',
    'สร้างลิงก์ใหม่ (ยกเลิกลิงก์เดิม)': 'Regenerate Link (Revoke Old)',
    'ข้อมูลที่อนุญาตให้แสดง': 'Visible Sections',
    'แสดงเหรียญความสำเร็จ (Badges)': 'Show Achievement Badges',
    'แสดงกิจกรรมออกกำลังกายล่าสุด': 'Show Recent Workouts',
    'ข้อมูลส่วนตัว เช่น อีเมล วันเกิด ประวัติสุขภาพ และเมนูภายในระบบ จะไม่ถูกแสดงในลิงก์สาธารณะ': 'Private info such as email, birthdate, health records, and internal menus are never shown publicly',
    'ไม่พบโปรไฟล์สาธารณะนี้': 'Public Profile Not Found',
    'ลิงก์แชร์โปรไฟล์อาจถูกปิดใช้งานหรือรีเซ็ตลิงก์ใหม่โดยเจ้าของบัญชีแล้ว': 'This share link may have been disabled or reset by the owner',
    'ไปหน้าเข้าสู่ระบบ': 'Go to Sign In',
    'ส่งออกข้อมูล Excel': 'Export Excel Data',
    'Export ข้อมูลส่วนตัว (Excel)': 'Export Personal Data (Excel)',
    '1. เลือกช่วงเวลาที่ต้องการ': '1. Select Date Range',
    '2. เลือก Sheet ที่ต้องการในไฟล์': '2. Select Worksheets to Include',
    'ช่วงวันที่': 'Custom Range',
    'ตั้งแต่ต้นปีนี้': 'Year to Date',
    'ตั้งแต่วันที่': 'From Date',
    'ถึงวันที่': 'To Date',
    'รายปี': 'Full Year',
    '30 วันล่าสุด': 'Last 30 Days',
    '90 วันล่าสุด': 'Last 90 Days',
    'Summary (สรุปภาพรวม)': 'Summary (Overview)',
    'KPI สถิติรวม สรุปรายเดือน และค่าสุขภาพล่าสุด': 'KPI summary, monthly breakdown & latest health metrics',
    'Workout_History (การออกกำลังกาย)': 'Workout_History (Workouts)',
    'วันที่, เวลา (นาที), ระยะทาง (กม.), สถานะ & รวมยอด': 'Date, Duration (min), Distance (km), Status & Totals',
    'Health_History (ข้อมูลสุขภาพ)': 'Health_History (Health Logs)',
    'น้ำหนัก, ความดัน, % ไขมัน, มวลกล้ามเนื้อ, BMR': 'Weight, BP, Body Fat %, Muscle Mass, BMR',
    'ทั้งหมด (รวมรอตรวจสอบและไม่อนุมัติ)': 'All (including pending & rejected)',
    'เลือกช่วงข้อมูลที่ต้องการส่งออก': 'Select export date range',
    'ดาวน์โหลดไฟล์ Excel': 'Download Excel File',
    'ดาวน์โหลด Excel (.xlsx)': 'Download Excel (.xlsx)',

    // --- Workout Input & My Data ---
    'บันทึกการออกกำลังกาย': 'Log Workout',
    'บันทึกผลการออกกำลังกาย': 'Log Workout Results',
    'ส่งหลักฐานการออกกำลังกายประจำวัน': 'Submit your daily workout proof',
    'อัปโหลดหลักฐานได้หลายรูปพร้อมกัน พร้อมระบบ AI อ่านเวลาและระยะทางอัตโนมัติ': 'Upload multiple proof photos at once with AI auto-read for duration and distance.',
    'การส่งผลออกกำลังกาย': 'Workout Submission',
    'ขณะนี้ระบบปิดการรับข้อมูลชั่วคราว': 'Workout submission is temporarily paused',
    'ระบบปิดรับข้อมูล (Upload Closed)': 'Upload Closed',
    'กรุณากดรับทราบกติกาประกาศใหม่ก่อนทำการบันทึกข้อมูล': 'Please acknowledge the latest rules before logging your workout',
    'วันที่ออกกำลังกาย': 'Workout Date',
    'เวลาที่ใช้ (นาที)': 'Duration (minutes)',
    'ระยะทาง (กม.)': 'Distance (km)',
    'อัปโหลดรูปหลักฐาน': 'Upload Workout Proof',
    'ลากรูปภาพมาวาง หรือแตะเพื่อเลือกรูป': 'Drag photos here or tap to browse',
    'รองรับ JPG, PNG, GIF, WEBP เลือกซ้อนได้หลายครั้ง': 'Supports JPG, PNG, GIF, WEBP, HEIC (multi-select)',
    'ตั้งค่าด่วน:': 'Quick presets:',
    'ตารางกรอกเร็ว': 'Quick Grid',
    'อัพโหลดทั้งหมด': 'Upload All',
    'อ่านค่าอัตโนมัติด้วย AI OCR': 'Auto-read with AI OCR',
    'AI อ่านค่าทั้งหมด': 'AI Read All',
    'AI อ่านทั้งหมด': 'AI Read All',
    'AI อ่านค่าอัตโนมัติเมื่อเพิ่มรูป': 'Auto-read with AI on photo upload',
    'เพื่อนที่ออกกำลังกายด้วย': 'Workout Buddies',
    '+ เลือกเพื่อน (ไม่บังคับ)': '+ Tag Buddies (Optional)',
    '*หมายเหตุ: กรุณารอ อย่ากดปุ่ม ส่งข้อมูล ซ้ำ!!': '*Note: Please wait and do not tap Submit repeatedly!',
    'ข้อมูลการออกกำลังกายของฉัน': 'My Workout Data',
    'จัดการและติดตามสถิติการออกกำลังกายของคุณ': 'Manage and track your personal workout stats',
    'ระยะทาง (กม.) และเวลาสะสม (นาที) รายเดือน': 'Monthly Distance (km) & Duration (min)',
    'ประวัติการออกกำลังกาย': 'Workout History',
    'เพิ่มกิจกรรม': 'Add Activity',
    'กิจกรรมทั้งหมด': 'All Activities',
    '3. สถานะรายการออกกำลังกาย': '3. Workout Submission Status',
    'Streak Freeze (วันพักรักษาความต่อเนื่อง)': 'Streak Freeze (Rest Day Protection)',
    'คุณต้องการส่งข้อมูลเข้า Line Dream Team หรือไม่ ?': 'Send notification to Line Dream Team?',

    // --- Health Tracker ---
    'ข้อมูลสุขภาพของฉัน': 'My Health Dashboard',
    'ภาพรวมสุขภาพและพัฒนาการของคุณ': 'Your health overview and progress',
    'บันทึกข้อมูลสุขภาพ': 'Log Health Metrics',
    'กรุณากรอกข้อมูลสุขภาพ': 'Please enter your health metrics',
    'ปรับปรุงข้อมูลสุขภาพและบันทึกการเปลี่ยนแปลง กรอกข้อมูลสุขภาพประจำวันของคุณ': 'Update or log your daily health measurements.',
    'แก้ไขข้อมูลสุขภาพ บันทึกข้อมูลสุขภาพ': 'Edit / Log Health Data',
    'บันทึกการแก้ไข บันทึกข้อมูล': 'Save Changes / Submit',
    'AI อ่านค่าจากรูป': 'AI Read from Photo',
    'น้ำหนัก (Weight)': 'Weight',
    'รูปภาพหลักฐาน (ไม่บังคับ)': 'Proof Photo (Optional)',
    'รองรับไฟล์รูปภาพเครื่องชั่ง / ผลตรวจสุขภาพ': 'Supports smart scale / lab report photos',
    'องค์ประกอบร่างกาย (Body Composition)': 'Body Composition',
    'ข้อมูลพื้นฐาน & ความดันโลหิต': 'Basic Metrics & Blood Pressure',
    'ข้อมูลสุขภาพรายเดือน (Monthly Breakdown)': 'Monthly Health Breakdown',
    '3. ติดตามผลสุขภาพรายเดือน': '3. Monthly Health Tracking',
    'Heatmap 365 วัน & กราฟสุขภาพ': '365-Day Heatmap & Health Charts',
    'เปรียบเทียบเวลาออกกำลังกายรายเดือนกับน้ำหนักเฉลี่ย': 'Compare monthly workout time vs average weight',
    'แนวโน้มการเปลี่ยนแปลงตามช่วงเวลา': 'Trends Over Time',
    'กราฟน้ำหนัก': 'Weight Chart',
    'กราฟไขมัน': 'Body Fat Chart',
    'สัดส่วนร่างกายล่าสุด': 'Latest Body Composition',
    'ยังไม่มีข้อมูลสัดส่วนร่างกาย': 'No body composition data yet',
    'ทุกปี (All)': 'All Years',
    'ตั้งเป้าหมาย': 'Set Goals',
    'แก้ไขเป้า': 'Edit Goals',
    'ตั้งเป้าหมายสุขภาพส่วนตัว': 'Set Personal Health Goals',
    'เป้าหมายส่วนตัว': 'Personal Goals',
    'น้ำหนักเป้า:': 'Target Weight:',
    '• ออกกำลังกาย:': '• Workout:',
    '• ไขมันเป้า:': '• Target Fat:',
    'เป้าหมายน้ำหนัก (kg)': 'Target Weight (kg)',
    'เป้าหมายไขมันในร่างกาย (%)': 'Target Body Fat (%)',
    'เป้าหมายเวลาออกกำลังกาย (นาที/สัปดาห์)': 'Target Workout Time (min/week)',
    'เป้าหมายสุขภาพ': 'Health Goals',
    'กลุ่มเป้าหมาย (Target)': 'Target Goals',
    'ค่าเป้าหมาย': 'Target Value',
    'ค่าสุขภาพ (Stats)': 'Health Stats',
    'น้ำหนักตัว': 'Body Weight',
    'เปอร์เซ็นต์ไขมัน': 'Body Fat %',
    'มวลกล้ามเนื้อ': 'Muscle Mass',
    'ความดันโลหิต': 'Blood Pressure',
    'ความดันตัวบน (Systolic)': 'Systolic BP',
    'ความดันตัวล่าง (Diastolic)': 'Diastolic BP',
    'อัตราการเผาผลาญ': 'BMR',
    'ดัชนีมวลกาย': 'BMI',
    'Metabolic Age (ปี)': 'Metabolic Age (yrs)',
    'บันทึกเป้าหมาย': 'Save Goals',
    'แนวโน้มสุขภาพ': 'Health Trends',

    // --- Admin Pages ---
    'อนุมัติกิจกรรม': 'Workout Approvals',
    'อนุมัติ': 'Approve',
    'ปฏิเสธ': 'Reject',
    'อนุมัติทั้งหมด': 'Approve All',
    'จัดการสมาชิก': 'Member Management',
    'สิทธิ์การใช้งาน': 'Role / Permission',
    'ตั้งค่าระบบ': 'System Settings',
    'ควบคุมระบบ & สุขภาพ': 'System & Health Controls',
    'จัดการกติกา ระบบอัตโนมัติ AI และการแจ้งเตือนของแพลตฟอร์ม': 'Manage platform rules, AI automation & notifications',
    'กำหนดเวลาขั้นต่ำ จำนวนวันส่งย้อนหลัง และเป้าหมายทั้งปี': 'Configure minimum duration, backfill days & annual goals',
    'Auto Approve ออกกำลังกาย': 'Auto Approve Workouts',
    'Auto Approve ตรวจสุขภาพ': 'Auto Approve Health',
    'Confidence ขั้นต่ำ': 'Minimum Confidence',
    'จำนวนวันเป้าหมาย': 'Target Operation Days',
    'หัวข้อ': 'Title',
    'เนื้อหา': 'Content',
    'บันทึกประกาศ': 'Save Announcement',
    'ส่งการแจ้งเตือน': 'Send Notification',
    'ข้อความแจ้งเตือน (Message)': 'Notification Message',
    'Force Allow Push การ์ดมุมจอ': 'Force Allow Push Card',
    'กดปุ่ม "เปิดรับแจ้งเตือนบนเครื่องนี้" ด้านบนเพื่อเริ่มต้น': 'Click "Enable Notifications on This Device" above to begin',
    'ประวัติการใช้งานระบบ': 'System Audit Log',
    'สร้างข้อมูลอัตโนมัติ': 'Auto Generate Data',
    'ข้ามวันที่เคยส่งแล้วให้อัตโนมัติ': 'Auto-skip dates already submitted',
    'Grid 2 คอลัมน์': '2-Column Grid',

    // --- Recap ---
    'สรุปผลงานประจำปี': 'Year in Review',
    'สรุปผลงานของคุณพร้อมบันทึกเป็นรูปแชร์ลงกลุ่ม': 'Your year-end summary card ready to save & share',
    'จำนวนวันที่ออกกำลังกาย': 'Total Workout Days',
    'อันดับในทีม': 'Team Rank',
    'เหรียญรางวัลที่ปลดล็อก': 'Badges Unlocked',
    'ทั้งปี': 'Full Year',
    'เดือนนี้': 'This Month',
    'สัปดาห์นี้': 'This Week',
    'ดาวน์โหลดรูปภาพ': 'Download Image',
    'แชร์ผลงาน': 'Share Recap',

    // --- Stories Extra Tooltips & Labels ---
    'ถูกใจสตอรี่': 'Like Story',
    'นำเพลงออก': 'Remove Music',
    'พื้นหลังสี Gradient': 'Gradient Background',
    'ลบสตอรี่': 'Delete Story',
    'สติกเกอร์': 'Sticker',
    'ส่งข้อความ': 'Send Message',
    'หยุด/เล่น': 'Pause / Play',
    'เปิด/ปิดเสียง': 'Mute / Unmute',
    'เพลงประกอบ': 'Story Music',
    'เพิ่มข้อความ': 'Add Text',
    'เลือกรูป/วิดีโอ': 'Pick Photo / Video',
    'ปกติ': 'Original',
    '⚡ สถิติวันนี้': "⚡ Today's Stats",
    'กิจกรรม (': 'Activity (',
    'เลื่อนเลือกท่อนเพลง (': 'Scrub clip (',
    'อัพโหลดทั้งหมด (': 'Upload All (',
    'รายการ)': 'items)',
    'อันดับความสม่ำเสมอในการออกกำลังกาย': 'Workout Consistency Ranking',
    'ไม่ผ่าน (Rejected)': 'Rejected',
    'ออกจากการแข่งขัน': 'Eliminated',
    'เบราว์เซอร์ของคุณไม่รองรับการเล่นวิดีโอนี้': 'Your browser does not support this video',
    'เมื่อมีประกาศหรือกิจกรรมใหม่ รายการจะแสดงที่นี่': 'New announcements and events will appear here',
    'ไม่พบข่าวสารที่ตรงกับเงื่อนไข': 'No matching news found',
    'แสดงข่าวสารทั้งหมด': 'Show All News',

    // --- Content / News Feed & Add/Edit Content ---
    'ติดตามประกาศสำคัญ กิจกรรม และภาพบรรยากาศของสมาชิก Dream Team': 'Follow important announcements, events, and team highlights.',
    'ทางลัดใช้งานด่วน': 'Quick Shortcuts',
    'ประชาสัมพันธ์ Dream Team': 'Dream Team Announcements',
    'ประวัติและสถิติของฉัน': 'My History & Stats',
    'ผู้ที่แสดงความรู้สึก': 'Reactions',
    'มีรูปภาพ': 'With Photos',
    'มีวิดีโอ': 'With Videos',
    'ยังไม่มีข่าวสารในขณะนี้': 'No news posts yet',
    'ยังไม่มีรายการหัวข้อ': 'No topics yet',
    'ลงข้อมูลออกกำลังกาย': 'Log Workout',
    'ลองเปลี่ยนคำค้นหาหรือเลือกดูทั้งหมด': 'Try a different search or view all posts',
    'ค้นหาหัวข้อหรือเนื้อหาข่าวสาร...': 'Search news title or content...',
    'ดูรายชื่อผู้กดความรู้สึก': 'View who reacted',
    'ล้างคำค้นหา': 'Clear search',
    'ส่งความคิดเห็น': 'Post comment',
    'ฮ่าๆ': 'Haha',
    'เลือกความรู้สึกอื่น': 'More reactions',
    'เศร้า': 'Sad',
    'แก้ไขหรือลบข่าวสาร': 'Edit or delete news',
    'โกรธ': 'Angry',
    'กลับหน้าข่าวสาร': 'Back to News',
    'วิดีโอ': 'Video',
    'เพิ่มข่าวใหม่': 'Add News',
    'พิมพ์หัวข้อข่าวที่นี่...': 'Type news title here...',
    'คลิกเพื่อเลือกรูปภาพ หรือลากไฟล์มาวางที่นี่ (เลือกซ้ำเพิ่มได้)': 'Click to select photos or drag & drop here (multi-select)',
    'คลิกเพื่อเลือกวิดีโอหลายไฟล์ หรือลากมาวางที่นี่': 'Click to select videos or drag & drop here',
    'รองรับหลายไฟล์: .mp4, .mov (iPhone), .m4v, .webm, .ogg': 'Supports: .mp4, .mov (iPhone), .m4v, .webm, .ogg',
    'รองรับหลายไฟล์: PNG, JPG, GIF, WEBP และรูปจาก iPhone (HEIC/HEIF)': 'Supports: PNG, JPG, GIF, WEBP & iPhone (HEIC/HEIF)',
    'รายละเอียด / Detail': 'Detail',
    'รูปภาพประกอบ / Images': 'Images',
    'วันที่ / Date': 'Date',
    'วีดีโอประกอบ / Videos (Optional)': 'Videos (Optional)',
    'สร้างข่าวสารหรือกิจกรรมใหม่ลงในหน้า News Feed': 'Create a new news post or event in the News Feed',
    'หัวข้อข่าว / Topic': 'Topic',
    'หากไม่ระบุ จะใช้วันที่ปัจจุบัน': 'Defaults to today if left blank',

    // --- Header Pending Banner, PWA Prompt, Health Modal, Password Reset ---
    'ตรวจสอบเลย': 'Review Now',
    'มีรายการออกกำลังกายหรือผลสุขภาพรอการตรวจสอบ': 'Workout or health submissions awaiting review',
    'ข้ามชั่วคราว': 'Skip for now',
    'ตรวจสอบอีกครั้ง': 'Check Again',
    'ติดตั้ง (Install)': 'Install',
    'ติดตั้งแอป / เพิ่มลงหน้าจอหลัก': 'Install App / Add to Home Screen',
    'ปลดล็อกตาม 2 ขั้นตอนนี้เพื่อรับแจ้งเตือน:': 'Follow these 2 steps to enable notifications:',
    'มุมขวาบน': 'top-right corner',
    'มุมขวาบนของ Chrome / Edge': 'top-right of Chrome / Edge',
    'วิธีทำ': 'How to',
    'สร้างไอคอนแอปบนหน้าจอหลัก iOS / Android เปิดไวเต็มจอ': 'Add app icon to iOS / Android home screen for full-screen launch',
    'อนุญาตเลย': 'Allow Now',
    'เปิดรับการแจ้งเตือน': 'Enable Notifications',
    'เปิดใน': 'Open in',
    'เพิ่ม (Add)': 'Add',
    'เพิ่มไปยังหน้าจอโฮม': 'Add to Home Screen',
    'เพื่อรับแจ้งเตือนผลอนุมัติทันที': 'to get instant approval notifications',
    'เพื่อสร้างไอคอนบนหน้าจอ': 'to create a home screen icon',
    'เลือก': 'Select',
    'แชร์ (Share)': 'Share',
    'แตะ': 'Tap',
    'แตะปุ่ม': 'Tap button',
    'แตะเมนู': 'Tap menu',
    'แล้วเลือก': 'then select',
    'ไว้ทีหลัง': 'Later',
    'น้ำหนักปัจจุบัน (Weight kg)': 'Current Weight (kg)',
    'บันทึกร่าง (Draft)': 'Save Draft',
    'บันทึกและเข้าใช้งาน': 'Save & Continue',
    'ระบบกำหนดให้สมาชิกทุกคนต้องอัพเดทข้อมูลสุขภาพประจำเดือน เพื่อติดตามความก้าวหน้าของคุณและเพื่อนๆ ในทีม': 'Monthly health check-in is required to track your progress alongside your team.',
    'รูปภาพประกอบ (Optional)': 'Photo Proof (Optional)',
    'วันที่บันทึก (Date)': 'Record Date',
    'อัพเดทข้อมูลสุขภาพประจำเดือน': 'Monthly Health Update',
    'อีเมล หรือ ชื่อผู้ใช้': 'Email or Username',
    'กรอกอีเมลหรือชื่อผู้ใช้ (Username) ที่ลงทะเบียนไว้ ระบบจะส่งลิงก์สำหรับตั้งรหัสผ่านใหม่ไปยังอีเมลของคุณ': 'Enter your registered email or username to receive a password reset link.',
    'กลับไปหน้าเข้าสู่ระบบ': 'Back to Sign In',
    'ลืมรหัสผ่านใช่หรือไม่?': 'Forgot your password?',
    'อีเมล หรือ ชื่อผู้ใช้ (Email / Username)': 'Email or Username',
    'ตั้งรหัสผ่านใหม่ (Reset Password)': 'Reset Password',
    'ตั้งรหัสผ่านใหม่ | Dream Team': 'Reset Password | Dream Team',
    'บันทึกรหัสผ่านใหม่': 'Save New Password',
    'ยกเลิกและกลับหน้าเข้าสู่ระบบ': 'Cancel & Back to Sign In',
    'ยืนยันรหัสผ่านใหม่': 'Confirm New Password',
    'รหัสผ่านใหม่': 'New Password',
    'รหัสผ่านใหม่ (New Password)': 'New Password',
    'กำหนดรหัสผ่านใหม่สำหรับบัญชีของคุณ (': 'Set a new password for your account (',
    ') อย่างน้อย 4 ตัวอักษร': ') at least 4 characters',

    // --- Login, Register, Dashboard, Profile, Workout, MyData, Health Extra ---
    'ชื่อผู้ใช้งาน': 'Username',
    'สุ่มวิดีโออื่น': 'Next Video',
    'เล่น/หยุดวิดีโอ': 'Play / Pause Video',
    'อ่านค่าจากรูปภาพอัตโนมัติ': 'Auto-read values from photo',
    'เข้าสู่ระบบเพื่อดูข่าวสารทั้งหมด': 'Sign in to view all news',
    'เข้าสู่ระบบเพื่อร่วมพูดคุย': 'Sign in to join the conversation',
    'เชียร์เพื่อน แท็กทีม และ Recap Card': 'Cheer teammates, tag buddies & Recap Card',
    'เห็นภาพรวมความสม่ำเสมอตลอดทั้งปี เทียบความสัมพันธ์ระหว่างการออกกำลังกายกับน้ำหนักและไขมัน': 'See your annual consistency and compare workouts against weight & body fat trends.',
    'อีเมล (Email Address)': 'Email Address',
    'เข้าร่วมทีม': 'Join the Team',
    'เข้าสู่ระบบที่นี่': 'Sign in here',
    'คำอธิบายสั้นๆ': 'Short description',
    'ค้นหาชื่อ หรือ นามสกุล...': 'Search first or last name...',
    'ค้นหาชื่อสมาชิก...': 'Search member name...',
    'ระบุรายละเอียดความผิดปกติที่พบ...': 'Describe the issue...',
    'เช่น ภารกิจรวมใจ 1,500 กม. ประจำเดือน': 'e.g. Team 1,500 km Monthly Challenge',
    'แจ้งกิจกรรมผิดปกติ': 'Report anomaly',
    'ยังไม่มีข้อมูลระยะทาง': 'No distance data yet',
    'ยังไม่มีข้อมูลเวลา': 'No duration data yet',
    'ยังไม่มีภารกิจทีมที่เปิดอยู่ กด "สร้างภารกิจทีม" เพื่อตั้งเป้าหมายรายเดือนให้สมาชิก': 'No active team missions. Click "Create Team Mission" to set a monthly goal.',
    'ยังไม่ยอมรับ': 'Not Yet Accepted',
    'รวมทั้งหมด': 'Total',
    'รอ': 'Pending',
    'รอตรวจสอบ (Pending)': 'Pending Review',
    'รายการ': 'Items',
    'รายการส่งผลออกกำลังกายของสมาชิกทั้งหมด': 'All Member Workout Submissions',
    'รายชื่อสมาชิก': 'Member List',
    'วันที่สิ้นสุด': 'End Date',
    'วันที่เริ่ม': 'Start Date',
    'สมาชิก': 'Member',
    'สร้างภารกิจ': 'Create Mission',
    'สร้างภารกิจทีม': 'Create Team Mission',
    'สร้างภารกิจทีม (Team Challenge)': 'Create Team Challenge',
    'สัดส่วน': 'Share',
    'วันโปรดของการออกกำลังกาย': 'Favorite Workout Day',
    'ส่งออกประวัติการออกกำลังกายและสุขภาพแยกตาม Sheet': 'Export workout & health history in separate sheets',
    'เฉพาะรายการที่อนุมัติแล้ว (Approved)': 'Approved items only',
    'เลือกปี': 'Select year',
    'เลือกวันที่ต้องการใช้สิทธิ์ (ภายในเดือนนี้)': 'Select date to apply freeze (this month)',
    'เหตุผล (ไม่บังคับ)': 'Reason (Optional)',
    'แชร์โปรไฟล์สาธารณะ (Public Link)': 'Share Public Profile (Public Link)',
    'แนวโน้มรายเดือน (Monthly Performance)': 'Monthly Performance Trends',
    'ใช้สิทธิ์วันพักได้เดือนละสูงสุด 2 วัน เพื่อไม่ให้ Streak ต่อเนื่องขาดหายเมื่อป่วยหรือติดธุระ (เหลือสิทธิ์เดือนนี้:': 'Use up to 2 rest days/month to protect your streak when sick or busy (remaining:',
    'ให้บุคคลภายนอกดูได้เฉพาะหน้าโปรไฟล์และสถิติของคุณ': 'External visitors can only view your public profile & stats',
    'ไขมันร่างกาย': 'Body Fat',
    'เช่น พักฟื้น / เดินทาง': 'e.g. Recovery / Travel',
    'เปลี่ยนธีมสีแบนเนอร์': 'Change banner theme',
    'กิโลเมตร': 'Kilometers',
    'ค้นหากิจกรรม...': 'Search activities...',
    'คุณแน่ใจที่จะลบข้อมูล วันที่': 'Are you sure you want to delete entry on',
    'หรือไม่?': '?',
    'กม. (ไม่บังคับ)': 'km (optional)',
    'เช่น 30': 'e.g. 30',
    'เช่น 120': 'e.g. 120',
    'เช่น 80': 'e.g. 80',
    'เช่น 180': 'e.g. 180',
    'เช่น 20.0': 'e.g. 20.0',
    'เช่น 70.0': 'e.g. 70.0',
    'ขณะนี้ออฟไลน์ — ระบบบันทึกเวลา/ระยะทางล่าสุดไว้ให้อัตโนมัติ เมื่อเน็ตกลับมาสามารถกดส่งได้ทันที': 'Offline mode — latest values saved locally and ready to submit once online.',
    'จัดเรียงวัน': 'Sort Dates',
    'จัดเรียงวันที่อัตโนมัติ': 'Auto-sort dates',
    'จากวันนี้ย้อนหลัง (วันนี้, เมื่อวาน, ...)': 'Newest first (Today, Yesterday, ...)',
    'จากวันเก่าสุดมาวันนี้': 'Oldest first',
    'ฉันได้อ่านและรับทราบกติกาแล้ว': 'I have read and acknowledged the rules',
    'เติมช่องว่าง': 'Fill blanks',
    'เติมเฉพาะช่องว่าง': 'Fill blank fields only',
    'เปิดอ่านประกาศ': 'Read Announcement',
    'เพิ่มรูปภาพเข้าคิว (+ เลือกรูปเพิ่ม / ลากวางที่นี่)': 'Add photos to queue (+ Browse / Drag & drop)',
    'เลือกรูปภาพ': 'Select Photos',
    'เลือกรูปภาพได้หลายใบในครั้งเดียว ระบบช่วยอ่านเวลา ระยะทาง และจัดเรียงวันที่ให้อัตโนมัติ': 'Select multiple photos at once—AI reads duration, distance & sorts dates automatically.',
    'เลือกรูปเพิ่ม': 'Add More Photos',
    'เลือกได้หลายรูปพร้อมกัน (AI อ่านเวลาและระยะทางให้อัตโนมัติ)': 'Multi-select supported (AI auto-reads time & distance)',
    'แท็กเพื่อนร่วมออกกำลังกาย:': 'Tag workout buddies:',
    'ใช้กับทุกรายการ': 'Apply to all',
    'ใช้ทั้งหมด': 'Apply All',
    'ไม่สำเร็จ 0': 'Failed 0',
    'ไม่เกิน 15MB/รูป': 'Max 15MB/photo',

    // --- Admin: Setting, Audit Log, Auto Gen, Notify, Showmember, Report PNG ---
    'ทุกประเภท': 'All Types',
    'ประวัติการอนุมัติ ปฏิเสธ แก้ไข และจัดการระบบย้อนหลัง (200 รายการล่าสุด)': 'Recent approvals, rejections, edits & admin actions (last 200)',
    'ผู้ดำเนินการ': 'Actor',
    'ยังไม่มีประวัติการดำเนินการ': 'No audit logs yet',
    'ค้นหาผู้ดำเนินการ / รายละเอียด...': 'Search actor / summary...',
    'ค้นหาชื่อ หรือรหัสสมาชิก...': 'Search name or member ID...',
    'ชื่อ - นามสกุล': 'Full Name',
    'สิทธิ์': 'Role',
    'หน่วยงาน': 'Department',
    'จำนวนวันเป้าหมายทั้งปี (Active Days)': 'Annual Target Active Days',
    'ซ่อนแจ้งเตือนติดตั้งแอปเมื่อกด "ไว้ทีหลัง"': 'Hide install prompt when "Later" is clicked',
    'ตรวจสอบวันเกิดสมาชิกที่กำลังจะถึง': 'Check upcoming member birthdays',
    'ตั้งค่าการ์ดชวนติดตั้งแอปและการขออนุญาตแจ้งเตือนผ่านเบราว์เซอร์': 'Configure PWA install banner & browser push permission prompt',
    'ทุกๆ': 'Every',
    'บังคับกรอกผลสุขภาพรายเดือน': 'Require Monthly Health Log',
    'บันทึกการตั้งค่าทั้งหมด': 'Save All Settings',
    'ปิดรับชั่วคราว (Suspended)': 'Suspended',
    'ปิดรับสมัคร (Closed)': 'Closed',
    'ระบบและกติกา': 'System & Rules',
    'รีเฟรชสถานะ': 'Refresh Status',
    'วัน/ปี': 'days/year',
    'วันเกิดสมาชิกที่กำลังจะถึง': 'Upcoming Birthdays',
    'สถานะ AI': 'AI Status',
    'ส่งคำอวยพรวันเกิดอัตโนมัติ': 'Auto Birthday Wishes',
    'ส่งย้อนหลังได้ไม่เกิน': 'Max backfill days',
    'เกณฑ์การออกกำลังกาย': 'Workout Rules',
    'เปิด-ปิดการสมัคร ส่งข้อมูล และบังคับกรอกผลสุขภาพ': 'Toggle registration, submissions & monthly health check-in',
    'เปิดรับข้อมูล (Active)': 'Active',
    'เปิดรับสมัคร (Open)': 'Open',
    'ข้ามวันที่สมาชิกมีข้อมูลอยู่แล้วอัตโนมัติ': 'Auto-skip dates with existing entries',
    'คำนวณสมจริงตามเวลาที่สุ่มได้ (~6.5-9.5 น./กม.)': 'Calculated realistically from duration (~6.5-9.5 min/km)',
    'จัดเต็ม 60-95 น.': 'Intense 60-95m',
    'จำนวนรายการต่อคน': 'Entries per member',
    'จำนวนและช่วงวันที่': 'Count & Date Range',
    'ซ่อนข้อมูลจากหน้า Dashboard (Recent Transactions)': 'Hide from Dashboard (Recent Transactions)',
    'ซ่อนจาก Transactions': 'Hide from Transactions',
    'ซ่อนจาก Tx': 'Hide from Tx',
    'ตัวกรองวันในสัปดาห์': 'Day-of-Week Filter',
    'ตัวเลือกรูปภาพ': 'Photo Options',
    'ตั้งค่าเวลา Auto รายวัน (Daily)': 'Daily Auto Schedule',
    'ต่อคน': 'per member',
    'ทำงานล่าสุด': 'Last Run',
    'ทุกวัน (จันทร์ – อาทิตย์)': 'Every Day (Mon – Sun)',
    'นับย้อนหลังจากวันที่สิ้นสุด': 'Count back from end date',
    'นับเดินหน้าจากวันที่เริ่มต้น': 'Count forward from start date',
    'บนหน้า Dashboard (ป้องกันฟีดรก) แต่ยังคงนับรวมในสถิติวันออกกำลังกาย กราฟ อันดับ และรายงานประจำปีตามปกติ': 'on Dashboard (keeps feed clean) while still counting in stats, charts, rankings & annual reports',
    'ประวัติรายการที่เสกล่าสุด (ล่าสุด 40 รายการ)': 'Recent Generated Entries (Last 40)',
    'ฟีด Dashboard:': 'Dashboard Feed:',
    'มาตรฐาน 40-65 น.': 'Standard 40-65m',
    'ยังไม่มีการตั้งค่า Auto Daily': 'No Auto Daily schedule configured',
    'ข้อความ': 'Message',
    'ทดสอบระบบ': 'Test System',
    'ทดสอบเด้งบนเครื่องนี้ทันที': 'Test Push on This Device',
    'ประวัติการส่ง Browser Notification ล่าสุด': 'Recent Browser Notification History',
    'ปลายทาง': 'Target',
    'ผลตรวจสุขภาพ (/health/my_health)': 'Health Metrics (/health/my_health)',
    'ผลลัพธ์': 'Result',
    'ผู้ส่ง': 'Sender',
    'ฟีดข่าวสาร (/content_view)': 'News Feed (/content_view)',
    'ยังไม่มีประวัติการส่งแจ้งเตือน': 'No notification history yet',
    'ยังไม่มีอุปกรณ์ที่สมัครรับแจ้งเตือน': 'No subscribed devices yet',
    'ลงข้อมูลออกกำลังกาย (/workout_input)': 'Log Workout (/workout_input)',
    'ศูนย์อนุมัติ (/approval_view)': 'Approval Center (/approval_view)',
    'สถานะเบราว์เซอร์เครื่องนี้': 'This Browser Status',
    'สมาชิกที่เปิดรับแจ้งเตือน': 'Subscribed Members',
    'ส่ง Browser Notification': 'Send Browser Notification',
    'ส่ง Web Push จริง': 'Send Real Web Push',
    '1 คอลัมน์': '1 Column',
    '2 คอลัมน์': '2 Columns',
    '4 คอลัมน์': '4 Columns',
    'คลิกเพื่อดูภาพขนาดเต็ม': 'Click to view full size',
    'ดาวน์โหลด .PNG': 'Download .PNG',
    'เปิดเป็น PDF': 'Open as PDF',

    // --- Thai Month & Day Short Names ---
    'ม.ค.': 'Jan', 'ก.พ.': 'Feb', 'มี.ค.': 'Mar', 'เม.ย.': 'Apr',
    'พ.ค.': 'May', 'มิ.ย.': 'Jun', 'ก.ค.': 'Jul', 'ส.ค.': 'Aug',
    'ก.ย.': 'Sep', 'ต.ค.': 'Oct', 'พ.ย.': 'Nov', 'ธ.ค.': 'Dec',
    'จ.': 'Mon', 'อ.': 'Tue', 'พ.': 'Wed', 'พฤ.': 'Thu',
    'ศ.': 'Fri', 'ส.': 'Sat', 'อา.': 'Sun',
    'จ': 'M', 'อ': 'T', 'พ': 'W', 'ศ': 'F', 'อา': 'S'
  };

  // Safe, full-phrase dynamic regex rules (never chops short words inside Thai sentences)
  const REGEX_RULES = [
    [/ภาพรวมสถิติและความก้าวหน้าของทีมประจำปี\s*(\d{4})/g, 'Team statistics & progress overview for $1'],
    [/อันดับความสม่ำเสมอปี\s*(\d{4})/g, 'Consistency Ranking $1'],
    [/Top\s*3\s*ผู้นำความสม่ำเสมอปี\s*(\d{4})/g, 'Top 3 Consistency Leaders $1'],
    [/Personal Records\s*ปี\s*(\d{4})/g, 'Personal Records $1'],
    [/Activity Heatmap\s*ปี\s*(\d{4})/g, 'Activity Heatmap $1'],
    [/กิจกรรมล่าสุดปี\s*(\d{4})/g, 'Recent Activities $1'],
    [/ยังไม่มีข้อมูลออกกำลังกายในปี\s*(\d{4})/g, 'No workout records in $1 yet'],
    [/ยังไม่มีสถิติในปี\s*(\d{4})/g, 'No statistics for $1 yet'],
    [/วันออกกำลังกาย\s*\((\d{4})\)/g, 'Workout Days ($1)'],
    [/^(\d+)\s*วัน\/ปี$/g, '$1 days/year'],
    [/^\(ขั้นต่ำ\s*(\d+)\s*นาที\/วัน\)$/g, '(Min $1 min/day)'],
    [/^1\.\s*เวลาขั้นต่ำ\s*(\d+)\s*นาทีต่อวัน$/g, '1. Minimum $1 min per day'],
    [/^2\.\s*เป้าหมาย\s*(\d+)\s*วันตลอดปี$/g, '2. Target $1 days per year'],
    [/ออกกำลังกายขั้นต่ำ\s*(\d+)\s*นาที\/วัน/g, 'Minimum $1 min/day'],
    [/^ย้อนหลัง\s*(\d+)\s*วัน$/g, 'Up to $1 days back'],
    [/^ปี\s*(\d{4})$/g, 'Year $1'],
    [/อันดับ\s*#(\d+)\s*\/\s*(\d+)/g, 'Rank #$1 / $2'],
    [/อัตราผ่าน\s*([\d.]+)\s*%/g, 'Pass rate $1%'],
    [/เป้าหมาย\s*([\d.]+)%/g, 'Goal $1%'],
    [/^(\d+)\s*\/\s*(\d+)\s*ปลดล็อก$/g, '$1 / $2 Unlocked'],
    [/^(\d+)\s*\/\s*(\d+)\s*รายการ$/g, '$1 / $2 items'],
    [/^(\d+)\s*รายการ$/g, '$1 items'],
    [/ประวัติการส่งผลออกกำลังกายของคุณ\s*\(\s*(\d+)\s*รายการ\s*\)/g, 'Your Workout History ($1 items)'],
    [/กิจกรรม\s*\((\d+)\)/g, 'Activity ($1)'],
    [/ต่อเนื่องสูงสุด\s*(\d+)\s*วัน/g, 'Best streak $1 days'],
    [/\(ปัจจุบัน\s*([\d.]+)\s*(%?)\)/g, '(current $1$2)'],
    [/เฉลี่ย\s*([\d.]+)\s*นาที\/วัน/g, 'avg $1 min/day'],
    [/^(\d+)\s*-\s*(\d+)\s*นาที$/g, '$1 - $2 min'],
    [/^(\d+)\s*นาที\/สัปดาห์$/g, '$1 min/week'],
    [/^(\d+)\s*นาที$/g, '$1 min'],
    [/^(\d+)\s*นาที\s*•\s*([\d.]+)\s*km$/g, '$1 min • $2 km'],
    [/^(\d+)\s*ครั้ง\s*•\s*([\d.]+)\s*km$/g, '$1 sessions • $2 km'],
    [/^(\d+)\s*วัน\s*\(\s*([\d.]+)\s*%\s*\)$/g, '$1 days ($2%)'],
    [/^(\d+)\s*คนอัปเดตวันนี้$/g, '$1 active today'],
    [/^(\d+)\s*สตอรี่ล่าสุด$/g, '$1 active'],
    [/^ดูแล้ว\s*(\d+)\s*คน$/g, 'Viewed by $1'],
    [/^(\d+)\s*นาทีที่แล้ว$/g, '$1m ago'],
    [/^(\d+)\s*ชม\.\s*ที่แล้ว$/g, '$1h ago'],
    [/^(\d+)\s*วันที่แล้ว$/g, '$1d ago'],
    [/^กิจกรรมล่าสุด\s*\((\d+)\)$/g, 'Recent Activities ($1)'],
    [/^ความรู้สึกและข้อความ\s*\((\d+)\)$/g, 'Reactions & Replies ($1)'],
    [/^ผู้เข้าชมทั้งหมด\s*\((\d+)\)$/g, 'All Viewers ($1)'],
    [/^(\d+)\s*วัน\s*•\s*(\d+)\s*น\.$/g, '$1d • $2m'],
    [/^•?\s*(\d+)\s*ปี$/g, '• $1 yrs'],
    [/โปรไฟล์\s*(\d+)\s*ถูกใจ/g, 'Profile $1 likes'],
    [/^(\d+)\s*ถูกใจ$/g, '$1 likes'],
    [/^(\d+)\s*คอมเมนต์$/g, '$1 comments'],
    [/^(\d+)\s*ครั้ง$/g, '$1 times'],
    [/^(\d+)\s*วัน$/g, '$1 days'],
    [/^([\d.]+)\s*ชม\.$/g, '$1 hrs'],
    [/รออนุมัติ\s*\(\s*(\d+)\s*รายการ\s*\)/g, 'Pending ($1 items)'],
    [/สถานะการรับทราบกติกาประจำปี\s*(\d{4})/g, 'Rules Acknowledgment Status $1'],
    [/รวมทีม:\s*(\d+)\s*นาที/g, 'Team Total: $1 min'],
    [/เป้าหมาย\s*(\d+)\s*วัน\/ปี\s*\(ผ่านเกณฑ์ที่\s*≥\s*80%\)/g, 'Goal $1 days/year (Pass at ≥ 80%)'],
    [/^เป้า\s*([\d.]+)\s*%$/g, 'Target $1%'],
    [/^เป้า\s*([\d.]+)\s*kg$/g, 'Target $1 kg'],
    [/^ทั้งหมด\s*\(\s*(\d+)\s*\)$/g, 'All ($1)'],
    [/^มีรูปภาพ\s*\(\s*(\d+)\s*\)$/g, 'Photos ($1)'],
    [/^มีวิดีโอ\s*\(\s*(\d+)\s*\)$/g, 'Videos ($1)'],
    [/^(\d+)\s*ความคิดเห็น$/g, '$1 comments'],
    [/^(\d+)\s*รูป$/g, '$1 photos'],
    [/^อัพโหลดทั้งหมด\s*\(\s*(\d+)\s*รายการ\s*\)$/g, 'Upload All ($1 items)'],
    [/^ขั้นต่ำ\s*(\d+)\s*นาที\/วัน$/g, 'Min $1 min/day'],
    [/^ไว้ทีหลัง\s*\(\s*(\d+)\s*วัน\s*\)$/g, 'Later ($1 days)'],
    [/^ติดตั้ง Dream Team\s*(\d{4})$/g, 'Install Dream Team $1'],
    [/^ทุกคนที่เปิดรับแจ้งเตือน\s*\(\s*(\d+)\s*อุปกรณ์\s*\)$/g, 'All Subscribed Devices ($1)'],
    [/^สำเร็จ\s*(\d+)$/g, 'Success $1'],
    [/^พลาด\s*(\d+)$/g, 'Failed $1'],
    [/^คลังรูป\s*(\d+)\s*รูป$/g, '$1 photos in library'],
    [/^ตั้งเวลาอัตโนมัติ\s*\(\s*(.+?)\s*\)$/g, 'Auto Schedule ($1)'],
    [/^ครบทุกหน้า\s*\(\s*(\d+)\s*หน้า\s*\)$/g, 'All Pages ($1 pages)'],
    [/^ดาวน์โหลดรวมเป็น\s*\.ZIP\s*\(\s*(\d+)\s*หน้า\s*\)$/g, 'Download .ZIP ($1 pages)'],
    [/^ดาวน์โหลดแยกไฟล์ครบทุกหน้า\s*\(\s*(\d+)\s*ไฟล์\s*\.PNG\s*\)$/g, 'Download All ($1 .PNG files)'],
    [/^รายงานประจำปี\s*(\d{4})\s*\(PNG Image Export\)$/g, 'Annual Report $1 (PNG Image Export)'],
    [/^หน้า\s*(\d+)\s*\/\s*(\d+)$/g, 'Page $1 / $2'],
    [/^วันที่\s*(\d{1,2}.*)$/g, 'Date $1'],
    [/เขียนคอมเมนต์ให้กำลังใจ\s*(.+?)\s*\.\.\./g, 'Write a cheering comment for $1...'],
    [/ใช้สิทธิ์พักรักษา Streak\s*\(\s*(\d+)\s*\/2\s*เดือนนี้\s*\)/g, 'Use Streak Freeze ($1/2 this month)'],
    [/^(\d+)\s*,\s*(\d+)\s*ปี$/g, '$1, $2 yrs'],
    [/^(\d+)\s*คน$/g, '$1 members']
  ];

  const translationCache = new Map();
  const origTextMap = new WeakMap();
  const origAttrMap = new WeakMap();
  const SKIP_TAGS = new Set(['SCRIPT', 'STYLE', 'NOSCRIPT', 'CODE', 'PRE', 'TEXTAREA']);
  const THAI_RE = /[\u0E00-\u0E7F]/;

  function hasThai(str) {
    return THAI_RE.test(str);
  }

  function translateText(raw) {
    if (!raw || !hasThai(raw)) return raw;
    const cached = translationCache.get(raw);
    if (cached !== undefined) return cached;

    const norm = raw.replace(/\s+/g, ' ').trim();
    if (!norm) return raw;

    const leading = raw.match(/^\s*/)[0];
    const trailing = raw.match(/\s*$/)[0];
    let out = raw;

    if (Object.prototype.hasOwnProperty.call(EXACT_MAP, norm)) {
      out = leading + EXACT_MAP[norm] + trailing;
    } else {
      let replaced = norm;
      let changed = false;
      for (let i = 0; i < REGEX_RULES.length; i++) {
        const [re, rep] = REGEX_RULES[i];
        re.lastIndex = 0;
        if (re.test(replaced)) {
          re.lastIndex = 0;
          replaced = replaced.replace(re, rep);
          changed = true;
        }
      }
      if (changed) {
        out = leading + replaced + trailing;
      }
    }

    if (translationCache.size >= MAX_CACHE_SIZE) {
      translationCache.clear();
    }
    translationCache.set(raw, out);
    return out;
  }

  function getCookie(name) {
    const m = document.cookie.match(new RegExp('(?:^|; )' + name + '=([^;]*)'));
    return m ? decodeURIComponent(m[1]) : '';
  }

  function setCookie(name, val) {
    document.cookie = `${name}=${encodeURIComponent(val)}; path=/; max-age=31536000; SameSite=Lax`;
  }

  function getCurrentLang() {
    const saved = localStorage.getItem(STORAGE_KEY) || getCookie(COOKIE_NAME) || document.documentElement.getAttribute('data-lang') || 'th';
    return saved === 'en' ? 'en' : 'th';
  }

  function processElementAttrs(el, lang) {
    if (!el || el.nodeType !== 1 || el.hasAttribute('data-no-i18n')) return;
    const attrs = ['placeholder', 'title', 'aria-label', 'data-bs-original-title'];
    if (el.tagName === 'INPUT' && (el.type === 'button' || el.type === 'submit' || el.type === 'reset')) {
      attrs.push('value');
    }
    let cache = origAttrMap.get(el);
    for (let i = 0; i < attrs.length; i++) {
      const attr = attrs[i];
      const curVal = attr === 'value' ? el.value : el.getAttribute(attr);
      if (curVal == null || curVal === '') continue;
      if (lang === 'en') {
        if (hasThai(curVal)) {
          if (!cache) { cache = {}; origAttrMap.set(el, cache); }
          if (cache[attr] === undefined) cache[attr] = curVal;
        }
        const src = (cache && cache[attr] !== undefined) ? cache[attr] : curVal;
        const translated = translateText(src);
        if (translated !== curVal) {
          if (attr === 'value') el.value = translated;
          else el.setAttribute(attr, translated);
        }
      } else if (cache && cache[attr] !== undefined && curVal !== cache[attr]) {
        if (attr === 'value') el.value = cache[attr];
        else el.setAttribute(attr, cache[attr]);
      }
    }
  }

  function translateSubtree(root, lang) {
    if (!root) return;
    if (root.nodeType === 3) {
      const parent = root.parentElement;
      if (!parent || SKIP_TAGS.has(parent.tagName) || parent.closest('[data-no-i18n]')) return;
      const cur = root.nodeValue;
      if (!cur || !cur.trim()) return;
      if (lang === 'en') {
        if (!origTextMap.has(root) && hasThai(cur)) origTextMap.set(root, cur);
        const src = origTextMap.has(root) ? origTextMap.get(root) : cur;
        const tr = translateText(src);
        if (tr !== cur) root.nodeValue = tr;
      } else if (origTextMap.has(root)) {
        const orig = origTextMap.get(root);
        if (cur !== orig) root.nodeValue = orig;
      }
      return;
    }

    if (root.nodeType !== 1 || SKIP_TAGS.has(root.tagName) || root.hasAttribute('data-no-i18n')) return;
    processElementAttrs(root, lang);

    const walker = document.createTreeWalker(root, NodeFilter.SHOW_ELEMENT | NodeFilter.SHOW_TEXT, {
      acceptNode(node) {
        if (node.nodeType === 1) {
          if (SKIP_TAGS.has(node.tagName) || node.hasAttribute('data-no-i18n')) {
            return NodeFilter.FILTER_REJECT;
          }
          return NodeFilter.FILTER_ACCEPT;
        }
        const parent = node.parentElement;
        if (!parent || SKIP_TAGS.has(parent.tagName) || parent.closest('[data-no-i18n]')) {
          return NodeFilter.FILTER_REJECT;
        }
        return NodeFilter.FILTER_ACCEPT;
      }
    });

    let node;
    while ((node = walker.nextNode())) {
      if (node.nodeType === 1) {
        processElementAttrs(node, lang);
      } else if (node.nodeType === 3) {
        const cur = node.nodeValue;
        if (!cur || !cur.trim()) continue;
        if (lang === 'en') {
          if (!origTextMap.has(node) && hasThai(cur)) origTextMap.set(node, cur);
          const src = origTextMap.has(node) ? origTextMap.get(node) : cur;
          const tr = translateText(src);
          if (tr !== cur) node.nodeValue = tr;
        } else if (origTextMap.has(node)) {
          const orig = origTextMap.get(node);
          if (cur !== orig) node.nodeValue = orig;
        }
      }
    }
  }

  let observer = null;
  let rafScheduled = false;
  const pendingRoots = new Set();

  function flushPendingMutations() {
    rafScheduled = false;
    if (getCurrentLang() !== 'en') {
      pendingRoots.clear();
      return;
    }
    const nodes = Array.from(pendingRoots);
    pendingRoots.clear();
    for (let i = 0; i < nodes.length; i++) {
      const n = nodes[i];
      if (n.isConnected) translateSubtree(n, 'en');
    }
  }

  function startObserver() {
    if (observer || !document.body) return;
    observer = new MutationObserver((mutations) => {
      if (getCurrentLang() !== 'en') return;
      for (let i = 0; i < mutations.length; i++) {
        const added = mutations[i].addedNodes;
        for (let j = 0; j < added.length; j++) {
          const node = added[j];
          if (node.nodeType === 1 || node.nodeType === 3) {
            pendingRoots.add(node);
          }
        }
      }
      if (pendingRoots.size && !rafScheduled) {
        rafScheduled = true;
        requestAnimationFrame(flushPendingMutations);
      }
    });
    observer.observe(document.body, { childList: true, subtree: true });
  }

  function updateToggleButtons(lang) {
    document.querySelectorAll('.dt-lang-toggle').forEach(btn => {
      btn.setAttribute('data-lang', lang);
      btn.setAttribute('aria-label', lang === 'en' ? 'Switch language to Thai' : 'สลับภาษาเป็นอังกฤษ');
    });
  }

  function applyLang(lang, persist) {
    const clean = lang === 'en' ? 'en' : 'th';
    document.documentElement.lang = clean;
    document.documentElement.setAttribute('data-lang', clean);
    localStorage.setItem(STORAGE_KEY, clean);
    setCookie(COOKIE_NAME, clean);
    updateToggleButtons(clean);

    if (document.body) {
      translateSubtree(document.body, clean);
    }
    if (document.title) {
      if (!window.__dtOrigTitle) window.__dtOrigTitle = document.title;
      document.title = clean === 'en' ? translateText(window.__dtOrigTitle) : window.__dtOrigTitle;
    }

    if (persist) {
      fetch('/set_lang', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ lang: clean })
      }).catch(() => {});
    }
    window.dispatchEvent(new CustomEvent('dt:lang-changed', { detail: { lang: clean } }));
  }

  const DTI18n = {
    getLang: getCurrentLang,
    setLang(lang) { applyLang(lang, true); },
    toggle() { applyLang(getCurrentLang() === 'en' ? 'th' : 'en', true); },
    t(th, en) { return getCurrentLang() === 'en' ? (en || translateText(th)) : th; },
    translateText,
    refresh() { applyLang(getCurrentLang(), false); }
  };

  window.DTI18n = DTI18n;

  function boot() {
    const lang = getCurrentLang();
    applyLang(lang, false);
    startObserver();
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', boot);
  } else {
    boot();
  }
})();
