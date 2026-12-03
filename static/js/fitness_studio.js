/* ==========================================================================
   Dream Team 2027 — Smart Fitness Studio
   Dual-Mode Realistic Female Coach (Photorealistic Studio + 60-FPS 2.5D Shaded)
   ========================================================================== */
(function () {
    'use strict';

    var EXERCISES = [
        // GLUTES (สะโพก & ก้น) — featured first for instant visual impact
        { id: 'barbell_hip_thrust', name: 'Barbell Hip Thrust', th: 'ดันสะโพกปั้นก้นกลมสวย (Hip Thrust)', muscle: 'glutes', muscleLabel: 'ก้น (Gluteus Maximus) เน้นๆ', equip: 'free_weight', anim: 'hip_thrust', defaultSets: 4, defaultReps: 10, tempo: '2-2-1', breathing: 'ดันสะโพกขึ้นหายใจออก บีบก้นค้าง 2 วิ', cues: ['พิงสะบักล่างกับขอบม้านั่ง วางบาร์บนแผ่นรองสะโพก', 'เมื่อดันขึ้นสูงสุด หน้าแข้งต้องตั้งฉากกับพื้น 90°', 'เก็บคางมองตรง บีบก้นแน่นโดยไม่แอ่นหลังล่าง'], mistake: 'วางเท้าไกลหรือใกล้เกินไปจนโดนต้นขาแทนก้น' },
        { id: 'romanian_deadlift', name: 'Romanian Deadlift (RDL)', th: 'พับสะโพก RDL ปั้นก้นและขาหลังเรียวสวย', muscle: 'glutes', muscleLabel: 'ก้น / ต้นขาด้านหลัง', equip: 'free_weight', anim: 'rdl', defaultSets: 4, defaultReps: 10, tempo: '3-1-1', breathing: 'พับสะโพกลงหายใจเข้า • ดันสะโพกกลับหายใจออก', cues: ['ปลดล็อกเข่างอเล็กน้อยคงที่ตลอดท่า', 'ดันก้นไปข้างหลังยาวๆ โดยให้บาร์/ดัมเบลเฉียดหน้าขา', 'ลงจนรู้สึกตึงขาหลัง (ประมาณกลางหน้าแข้ง) แล้วขมิบก้นดันตัวกลับ'], mistake: 'ก้มหลังโค้งงอซึ่งเสี่ยงบาดเจ็บหลังล่าง' },
        { id: 'cable_glute_kickback', name: 'Cable Glute Kickback', th: 'เตะสายเคเบิลไปด้านหลังปั้นก้นส่วนบน', muscle: 'glutes', muscleLabel: 'ก้นส่วนบนและด้านข้าง', equip: 'cable', anim: 'lunge', defaultSets: 3, defaultReps: 15, tempo: '2-1-2', breathing: 'เตะขาไปด้านหลังหายใจออก', cues: ['ใส่สายรัดข้อเท้า โน้มลำตัวไปข้างหน้า ~30° เกร็งท้อง', 'เตะขาส่งส้นเท้าไปด้านหลังและเฉียงออกเล็กน้อย', 'บีบก้นค้าง 1 วินาทีโดยไม่แอ่นเอว'], mistake: 'เตะสูงเกินไปจนหลังล่างแอ่นรับน้ำหนักแทนก้น' },
        { id: 'hip_abductor_machine', name: 'Seated Hip Abductor Machine', th: 'กางขาบริหารสะโพกด้านข้างด้วยเครื่อง', muscle: 'glutes', muscleLabel: 'สะโพกด้านข้าง (Glute Medius)', equip: 'machine', anim: 'leg_press', defaultSets: 3, defaultReps: 15, tempo: '2-1-2', breathing: 'กางขาออกหายใจออก', cues: ['นั่งพิงเบาะหรือโน้มตัวไปข้างหน้าเล็กน้อย', 'ออกแรงจากสะโพกด้านข้างดันแผ่นรองออก', 'ค้างไว้ 1 วินาทีแล้วค่อยๆ ผ่อนกลับ'], mistake: 'ปล่อยให้แผ่นน้ำหนักกระแทกกันตอนหุบขา' },
        { id: 'glute_bridge', name: 'Bodyweight Glute Bridge', th: 'นอนยกสะโพกปั้นก้นบนเสื่อโยคะ', muscle: 'glutes', muscleLabel: 'ก้น / แกนกลางลำตัว', equip: 'bodyweight', anim: 'hip_thrust', defaultSets: 3, defaultReps: 18, tempo: '2-2-1', breathing: 'ยกสะโพกขึ้นหายใจออกค้าง 2 วิ', cues: ['นอนหงายชันเข่า ส้นเท้าห่างก้นประมาณ 1 คืบ', 'ออกแรงกดส้นเท้าแล้วยกสะโพกขึ้นพร้อมขมิบก้น', 'ลดสะโพกลงเกือบแตะพื้นแล้วทำซ้ำ'], mistake: 'ดันจนหลังแอ่นโค้งเกินแนวหัวเข่า-หัวไหล่' },

        // LEGS (ขา)
        { id: 'barbell_squat', name: 'Barbell Back Squat', th: 'บาร์เบลสควอท (ราชาท่าสร้างขาและก้น)', muscle: 'legs', muscleLabel: 'ต้นขาหน้า / ก้น / แกนกลาง', equip: 'free_weight', anim: 'squat', defaultSets: 4, defaultReps: 8, tempo: '3-1-1', breathing: 'สูดลมเกร็งท้องก่อนย่อ • ดันขึ้นหายใจออก', cues: ['วางบาร์บนบ่าอย่างมั่นคง เท้ากว้างเท่าไหล่ปลายเท้าเปิดเล็กน้อย', 'ดันสะโพกไปด้านหลังพร้อมย่อเข่าทิศเดียวกับปลายเท้า', 'ย่อจนต้นขาขนานพื้นแล้วดันตัวขึ้นด้วยส้นเท้า'], mistake: 'เข่าหุบเข้าหากัน (Knee Valgus) หรือหลังโค้งงอ' },
        { id: 'leg_press_machine', name: '45° Leg Press Machine', th: 'ถีบขาด้วยเครื่อง Leg Press', muscle: 'legs', muscleLabel: 'ต้นขาหน้า / สะโพก', equip: 'machine', anim: 'leg_press', defaultSets: 4, defaultReps: 12, tempo: '3-0-1', breathing: 'งอเข่าลงหายใจเข้า • ถีบขึ้นหายใจออก', cues: ['วางเท้ากว้างระดับหัวไหล่ หลังและสะโพกแนบเบาะสนิท', 'ลดแท่นลงช้าๆ จนเข่าทำมุมราว 90°', 'ออกแรงถีบผ่านส้นเท้าโดยห้ามล็อกเข่าตึงสุด'], mistake: 'ล็อกเข่าตึงสะบัดตอนถีบสุด หรือก้นม้วนลอยจากเบาะ' },
        { id: 'leg_extension', name: 'Leg Extension Machine', th: 'เตะขาหน้าบนเครื่อง Leg Extension', muscle: 'legs', muscleLabel: 'ต้นขาด้านหน้า (Quads)', equip: 'machine', anim: 'leg_press', defaultSets: 3, defaultReps: 12, tempo: '2-1-2', breathing: 'เตะขาขึ้นหายใจออก • ผ่อนลงหายใจเข้า', cues: ['ปรับพนักพิงให้ข้อพับเข่าตรงกับจุดหมุนเครื่องพอดี', 'เตะขาขึ้นจนเกือบตึง เกร็งหน้าขาค้าง 1 วินาที', 'ค่อยๆ ต้านน้ำหนักลงช้าๆ'], mistake: 'เหวี่ยงขาขึ้นแรงๆ โดยไม่ควบคุมจังหวะลง' },
        { id: 'seated_leg_curl', name: 'Seated Leg Curl Machine', th: 'พับขาหลังด้วยเครื่อง Leg Curl', muscle: 'legs', muscleLabel: 'ต้นขาด้านหลัง (Hamstrings)', equip: 'machine', anim: 'leg_press', defaultSets: 3, defaultReps: 12, tempo: '2-1-2', breathing: 'พับขาลงหายใจออก', cues: ['ล็อกเบาะหน้าตักให้กระชับ ข้อเข่าตรงแกนหมุน', 'พับส้นเท้าลงใต้เบาะสุดระยะ บีบขาหลัง', 'ผ่อนกลับช้าๆ 2-3 วินาที'], mistake: 'แอ่นหลังหรือยกสะโพกช่วยดึง' },
        { id: 'walking_lunge', name: 'Dumbbell / Bodyweight Lunge', th: 'ก้าวย่อขา Lunge กระชับต้นขาและก้น', muscle: 'legs', muscleLabel: 'ต้นขา / สะโพก', equip: 'bodyweight', anim: 'lunge', defaultSets: 3, defaultReps: 12, tempo: '2-0-1', breathing: 'ก้าวย่อหายใจเข้า • ดันตัวขึ้นหายใจออก', cues: ['ก้าวเท้าไปด้านหน้า ลำตัวตั้งตรง', 'ย่อตัวลงจนเข่าหน้าและหลังทำมุม ~90°', 'ออกแรงกดส้นเท้าหน้าดันตัวขึ้น'], mistake: 'ก้าวแคบเกินไปจนเข่าหน้าเลยปลายเท้ามากและเสียสมดุล' },
        { id: 'bodyweight_squat', name: 'Bodyweight Air Squat', th: 'สควอทตัวเปล่า (ทำได้ทุกที่)', muscle: 'legs', muscleLabel: 'ต้นขา / ก้น', equip: 'bodyweight', anim: 'squat', defaultSets: 3, defaultReps: 15, tempo: '2-1-1', breathing: 'ย่อลงหายใจเข้า • ยืนขึ้นหายใจออก', cues: ['ยื่นแขนไปด้านหน้าช่วยทรงตัว', 'ทิ้งสะโพกไปข้างหลังเหมือนนั่งเก้าอี้', 'บีบก้นเมื่อยืนขึ้นสุด'], mistake: 'ส้นเท้าลอยจากพื้น' },

        // CHEST (อก)
        { id: 'machine_chest_press', name: 'Machine Chest Press', th: 'ดันอกด้วยเครื่อง Machine', muscle: 'chest', muscleLabel: 'อกกลาง / หลังแขน', equip: 'machine', anim: 'chest_press', defaultSets: 3, defaultReps: 12, tempo: '2-1-2', breathing: 'ดันออกหายใจออก • ผ่อนกลับหายใจเข้า', cues: ['ปรับเบาะให้ด้ามจับอยู่ระดับกลางอก', 'บีบสะบักติดเบาะตลอดการดัน', 'ดันไปด้านหน้าโดยไม่ล็อกข้อศอกตึงสุด'], mistake: 'ยกไหล่ห่อขึ้นหาใบหู หรือก้นลอยจากเบาะ' },
        { id: 'barbell_bench_press', name: 'Barbell Bench Press', th: 'ดันอกบาร์เบลบนม้านอน', muscle: 'chest', muscleLabel: 'อกมวลรวม / ไหล่หน้า', equip: 'free_weight', anim: 'bench_press', defaultSets: 4, defaultReps: 8, tempo: '2-1-1', breathing: 'ลดบาร์ลงหายใจเข้า • ดันขึ้นหายใจออก', cues: ['วางเท้ามั่นคงบนพื้น บีบสะบัก', 'ลดบาร์ลงแตะระดับอกล่างอย่างควบคุม', 'ดันบาร์ขึ้นเป็นแนวเฉียงเล็กน้อยเหนือหัวไหล่'], mistake: 'กางศอกทำมุม 90° ตึงเกินไป (ควรทำมุม ~45°-65°)' },
        { id: 'incline_db_press', name: 'Incline Dumbbell Press', th: 'ดันอกบนด้วยดัมเบล (ม้าเอียง)', muscle: 'chest', muscleLabel: 'อกส่วนบน / ไหล่หน้า', equip: 'free_weight', anim: 'shoulder_press', defaultSets: 3, defaultReps: 10, tempo: '2-1-2', breathing: 'ดันดัมเบลขึ้นหายใจออก', cues: ['ตั้งม้าเอียง 30°-45° เน้นอกบนสวยกระชับ', 'ลดดัมเบลลงข้างอกอย่างช้าๆ', 'ดันขึ้นเข้าหากันโดยไม่ให้ดัมเบลกระแทกกัน'], mistake: 'ตั้งเบาะชันเกินไปจนกลายเป็นท่าเล่นไหล่แทน' },
        { id: 'pec_deck_fly', name: 'Pec Deck Machine Fly', th: 'หนีบออกด้วยเครื่อง Pec Deck', muscle: 'chest', muscleLabel: 'ร่องอกด้านใน', equip: 'machine', anim: 'chest_press', defaultSets: 3, defaultReps: 12, tempo: '2-2-2', breathing: 'หนีบแขนเข้าหายใจออกค้าง 1 วินาที', cues: ['งอศอกเล็กน้อยคงที่ตลอดท่า', 'ใช้กล้ามเนื้ออกดึงแขนมาประกบกันด้านหน้า', 'ค้างบีบอก 1 วินาทีก่อนผ่อนกลับช้าๆ'], mistake: 'เหยียดแขนตึงเกินไปหรือผ่อนไปด้านหลังมากเกินจนเจ็บไหล่' },
        { id: 'push_up', name: 'Standard / Knee Push-Up', th: 'วิดพื้นกระชับอกและแกนกลาง', muscle: 'chest', muscleLabel: 'อก / หลังแขน / แกนกลาง', equip: 'bodyweight', anim: 'pushup', defaultSets: 3, defaultReps: 12, tempo: '2-0-1', breathing: 'ลดตัวลงหายใจเข้า • ดันตัวขึ้นหายใจออก', cues: ['เกร็งหน้าท้องและก้นให้ลำตัวตรงเป็นไม้กระดาน', 'ผู้เริ่มต้นสามารถวางเข่าบนเบาะได้', 'ลดอกลงเกือบแตะพื้นแล้วดันขึ้นเต็มแรง'], mistake: 'แอ่นหลังล่างตกหรือก้นโด่งสูงเกินไป' },

        // BACK (หลัง)
        { id: 'lat_pulldown', name: 'Wide-Grip Lat Pulldown', th: 'ดึงเคเบิลลงสร้างหลังทรงวี (Lat Pulldown)', muscle: 'back', muscleLabel: 'ปีกหลัง (Lats) / หน้าแขน', equip: 'machine', anim: 'lat_pulldown', defaultSets: 4, defaultReps: 12, tempo: '2-1-2', breathing: 'ดึงบาร์ลงหายใจออก • ผ่อนขึ้นหายใจเข้า', cues: ['แอ่นอกเล็กน้อย กดหัวไหล่ลงห่างใบหู', 'ดึงบาร์ลงมาแถวไหปลาร้าโดยใช้ศอกนำ', 'บีบปีกหลังค้างครู่หนึ่งแล้วค่อยๆ ผ่อนขึ้น'], mistake: 'เอนตัวเหวี่ยงไปข้างหลังมากเกินไป หรือดึงบาร์ลงหลังคอ' },
        { id: 'seated_cable_row', name: 'Seated Cable Row', th: 'นั่งดึงเคเบิลเข้าหาตัว (หลังกลาง)', muscle: 'back', muscleLabel: 'หลังกลาง / ร่องสะบัก', equip: 'cable', anim: 'seated_row', defaultSets: 3, defaultReps: 12, tempo: '2-1-2', breathing: 'ดึงเข้าหาท้องหายใจออก', cues: ['นั่งหลังตรง อกผาย เข่างอเล็กน้อย', 'ดึงมือจับเข้าหาสะดือพร้อมบีบสะบักเข้าหากัน', 'ผ่อนแขนออกช้าๆ โดยหลังไม่งอ'], mistake: 'ใช้แรงโยกตัวหน้า-หลังแทนการใช้กล้ามเนื้อหลัง' },
        { id: 'one_arm_db_row', name: 'One-Arm Dumbbell Row', th: 'ดึงดัมเบลสร้างแผ่นหลังทีละข้าง', muscle: 'back', muscleLabel: 'ปีกหลัง / หลังกลาง', equip: 'free_weight', anim: 'rdl', defaultSets: 3, defaultReps: 10, tempo: '2-1-2', breathing: 'ดึงดัมเบลขึ้นข้างสะโพกหายใจออก', cues: ['ยันมือและเข่าบนม้านั่ง หลังขนานพื้น', 'ดึงดัมเบลเฉียงเข้าหาสะโพก (ไม่ใช่ดึงขึ้นหาไหล่)', 'บีบปีกหลังสุดระยะแล้วลดลงช้าๆ'], mistake: 'บิดลำตัวเปิดไหล่ช่วยเหวี่ยงน้ำหนัก' },
        { id: 'cable_face_pull', name: 'Cable Rope Face Pull', th: 'ดึงเชือกเข้าหาหน้า (แก้ไหล่ห่อ/หลังบน)', muscle: 'back', muscleLabel: 'ไหล่หลัง / สะบักบน', equip: 'cable', anim: 'seated_row', defaultSets: 3, defaultReps: 15, tempo: '2-1-2', breathing: 'ดึงเชือกแยกออกข้างใบหูหายใจออก', cues: ['ตั้งรอกระดับหน้าผาก จับเชือกแบบคว่ำหรือหงายมือ', 'ดึงเชือกเข้าหาหน้าผากพร้อมกางศอกและหมุนไหล่เปิด', 'ช่วยปรับบุคลิกภาพให้สง่า ไม่หลังค่อม'], mistake: 'ใช้น้ำหนักมากเกินไปจนต้องเอนตัวดึง' },

        // SHOULDERS (ไหล่)
        { id: 'db_shoulder_press', name: 'Seated Dumbbell Shoulder Press', th: 'นั่งดันดัมเบลสร้างหัวไหล่กลมสวย', muscle: 'shoulders', muscleLabel: 'ไหล่หน้า / ไหล่ข้าง', equip: 'free_weight', anim: 'shoulder_press', defaultSets: 3, defaultReps: 10, tempo: '2-0-2', breathing: 'ดันขึ้นเหนือศีรษะหายใจออก', cues: ['ตั้งพนักพิงเกือบตั้งฉาก ดันหลังแนบเบาะ', 'ถือดัมเบลระดับหู ศอกเฉียงมาด้านหน้าเล็กน้อย (~30°)', 'ดันดัมเบลขึ้นเหนือศีรษะอย่างนุ่มนวล'], mistake: 'แอ่นหลังช่วยดันน้ำหนักที่หนักเกินไป' },
        { id: 'machine_shoulder_press', name: 'Machine Shoulder Press', th: 'ดันไหล่ด้วยเครื่อง Machine (ปลอดภัยคุมง่าย)', muscle: 'shoulders', muscleLabel: 'หัวไหล่โดยรวม', equip: 'machine', anim: 'shoulder_press', defaultSets: 3, defaultReps: 12, tempo: '2-1-2', breathing: 'ดันขึ้นหายใจออก • ลดลงหายใจเข้า', cues: ['ปรับที่นั่งให้ด้ามจับอยู่ระดับหัวไหล่', 'ดันขึ้นเกือบสุดแขนโดยไม่ยักไหล่', 'ค่อยๆ ผ่อนลงจนศอกทำมุม 90°'], mistake: 'นั่งต่ำเกินไปจนเจ็บข้อต่อไหล่' },
        { id: 'db_lateral_raise', name: 'Dumbbell Lateral Raise', th: 'กางแขนยกดัมเบลข้างลำตัว (ปั้นไหล่กว้างเอวดูคอด)', muscle: 'shoulders', muscleLabel: 'ไหล่ด้านข้าง (Side Delts)', equip: 'free_weight', anim: 'lateral_raise', defaultSets: 4, defaultReps: 15, tempo: '2-1-2', breathing: 'วาดแขนขึ้นข้างตัวหายใจออก', cues: ['โน้มตัวไปข้างหน้าเล็กน้อย งอศอกนิดๆ', 'วาดข้อศอกออกด้านข้างทำมุมเฉียงไปข้างหน้าเล็กน้อย (Scapular plane)', 'ยกขึ้นแค่ระดับหัวไหล่แล้วต้านลงช้าๆ'], mistake: 'ใช้น้ำหนักหนักเกินจนต้องขย่มตัวและยักบ่าช่วย' },

        // ARMS (แขน)
        { id: 'db_bicep_curl', name: 'Dumbbell Bicep Curl', th: 'พับแขนยกดัมเบลกระชับหน้าแขน', muscle: 'arms', muscleLabel: 'หน้าแขน (Biceps)', equip: 'free_weight', anim: 'curl', defaultSets: 3, defaultReps: 12, tempo: '2-1-2', breathing: 'พับแขนขึ้นหายใจออก • ผ่อนลงหายใจเข้า', cues: ['หนีบข้อศอกชิดข้างลำตัวนิ่งๆ', 'พับแขนยกดัมเบลขึ้นพร้อมหงายข้อมือเต็มที่', 'เกร็งหน้าแขนค้างครู่หนึ่งแล้วค่อยๆ ต้านลง'], mistake: 'เหวี่ยงไหล่และเอนหลังช่วยยก' },
        { id: 'hammer_curl', name: 'Dumbbell Hammer Curl', th: 'ยกดัมเบลแบบจับตั้ง (กระชับแขนเรียวแน่น)', muscle: 'arms', muscleLabel: 'หน้าแขนด้านนอก / ท่อนแขนล่าง', equip: 'free_weight', anim: 'curl', defaultSets: 3, defaultReps: 12, tempo: '2-1-2', breathing: 'พับขึ้นหายใจออก', cues: ['หันฝ่ามือเข้าหากันตลอดการเคลื่อนไหว', 'ล็อกข้อศอกนิ่งข้างลำตัว', 'ควบคุมจังหวะลง 2 วินาที'], mistake: 'ปล่อยดัมเบลตกเร็วตามแรงโน้มถ่วง' },
        { id: 'cable_tricep_pushdown', name: 'Cable Rope Tricep Pushdown', th: 'กดสายเคเบิลกระชับท้องแขน (ลดท้องแขนย้วย)', muscle: 'arms', muscleLabel: 'หลังแขน / ท้องแขน (Triceps)', equip: 'cable', anim: 'tricep_pushdown', defaultSets: 4, defaultReps: 12, tempo: '2-1-2', breathing: 'กดเชือกลงหายใจออก', cues: ['ยืนโน้มตัวนิดๆ ล็อกข้อศอกแนบข้างลำตัวห้ามขยับ', 'ออกแรงกดเชือกลงจนแขนเหยียดตรงพร้อมฉีกปลายเชือกออกด้านข้าง', 'ผ่อนกลับขึ้นมาแค่ระดับอกล่าง'], mistake: 'กางศอกหรือใช้หัวไหล่กดทับลงมาแทนหลังแขน' },

        // CORE & CARDIO (หน้าท้อง & คาร์ดิโอ)
        { id: 'forearm_plank', name: 'Forearm Core Plank', th: 'แพลงก์กระชับแกนกลางและหน้าท้องแบนราบ', muscle: 'core', muscleLabel: 'แกนกลางลำตัวลึก (TVA)', equip: 'bodyweight', anim: 'pushup', defaultSets: 3, defaultReps: 45, tempo: 'Hold (วินาที)', breathing: 'หายใจเข้า-ออกสม่ำเสมอ ห้ามกลั้นหายใจ', cues: ['วางข้อศอกตรงใต้หัวไหล่พอดี', 'ม้วนก้นกบเข้าเล็กน้อย ขมิบก้นและดึงสะดือเข้าหาสันหลัง', 'มองลงพื้นให้คอเป็นแนวเดียวกับกระดูกสันหลัง (ใส่จำนวนวินาทีในช่อง Reps)'], mistake: 'กลั้นหายใจ หรือปล่อยให้เอวแอ่นตกจนปวดหลัง' },
        { id: 'bicycle_crunch', name: 'Bicycle Crunch', th: 'ปั่นจักรยานอากาศปั้นร่อง 11 และเอวเอส', muscle: 'core', muscleLabel: 'หน้าท้องบน-ล่าง & ข้างเอว (Obliques)', equip: 'bodyweight', anim: 'crunch', defaultSets: 3, defaultReps: 20, tempo: '1-1-1', breathing: 'บิดตัวเข้าหาเข่าหายใจออก', cues: ['ประคองมือเบาๆ หลังใบหูโดยไม่ดึงคอ', 'บิดหัวไหล่ (ไม่ใช่แค่ศอก) เข้าหาเข่าฝั่งตรงข้าม', 'เหยียดขาอีกข้างออกไปช้าๆ ควบคุมจังหวะ'], mistake: 'ดึงต้นคอแรงๆ และปั่นเร็วเกินจนไม่ได้ใช้หน้าท้อง' },
        { id: 'lying_leg_raise', name: 'Lying Leg Raise', th: 'นอนยกขาบริหารหน้าท้องส่วนล่าง', muscle: 'core', muscleLabel: 'หน้าท้องส่วนล่าง (Lower Abs)', equip: 'bodyweight', anim: 'crunch', defaultSets: 3, defaultReps: 15, tempo: '2-0-2', breathing: 'ยกขาขึ้นหายใจออก • ลดขาลงหายใจเข้า', cues: ['กดแผ่นหลังส่วนล่างให้แนบติดเสื่อตลอดเวลา', 'ยกขาคู่ขึ้นตั้งฉากแล้วค่อยๆ ลดลงโดยไม่ให้ส้นเท้าแตะพื้น', 'หากปวดหลังให้งอเข่าเล็กน้อย'], mistake: 'ปล่อยให้หลังล่างแอ่นลอยจากเสื่อตอนลดขาลง' },
        { id: 'mountain_climber', name: 'Mountain Climber HIIT', th: 'ปีนเขาเบิร์นไขมันเร่งอัตราเต้นหัวใจ', muscle: 'core', muscleLabel: 'หน้าท้อง / คาร์ดิโอเผาผลาญ', equip: 'bodyweight', anim: 'pushup', defaultSets: 3, defaultReps: 30, tempo: 'จังหวะต่อเนื่อง', breathing: 'หายใจเป็นจังหวะสม่ำเสมอ', cues: ['ตั้งท่าแพลงก์แขนตรง มืออยู่ใต้หัวไหล่', 'ดึงเข่าสลับซ้าย-ขวาเข้าหาอกอย่างกระฉับกระเฉง', 'รักษาสะโพกให้นิ่ง ไม่เด้งขึ้นสูง'], mistake: 'ยกก้นโด่งสูงและวางมือล้ำหน้าหัวไหล่' }
    ];

    var MUSCLE_NAMES = {
        chest: 'อก (Chest)',
        back: 'หลัง (Back)',
        legs: 'ต้นขา (Legs)',
        glutes: 'ก้น & สะโพก (Glutes)',
        shoulders: 'หัวไหล่ (Shoulders)',
        arms: 'แขน (Arms)',
        core: 'หน้าท้อง & แกนกลาง (Core)'
    };

    var EQUIP_NAMES = {
        machine: 'Machine',
        free_weight: 'Free Weight',
        cable: 'Cable',
        bodyweight: 'Bodyweight'
    };

    // Photorealistic Coach Studio Visuals + Target Muscle Hotspot Coordinates (%)
    var COACH_PHOTO_MAP = {
        glutes:    { src: '/static/images/fitness_coach/coach_glutes.jpg?v=2', hotX: 48, hotY: 57, motion: 'hinge' },
        legs:      { src: '/static/images/fitness_coach/coach_legs.jpg?v=2',   hotX: 52, hotY: 64, motion: 'squat' },
        chest:     { src: '/static/images/fitness_coach/coach_chest.jpg?v=2',  hotX: 50, hotY: 42, motion: 'press' },
        back:      { src: '/static/images/fitness_coach/coach_back.jpg?v=2',   hotX: 52, hotY: 44, motion: 'pull' },
        shoulders: { src: '/static/images/fitness_coach/coach_upper.jpg?v=2',  hotX: 50, hotY: 34, motion: 'press' },
        arms:      { src: '/static/images/fitness_coach/coach_upper.jpg?v=2',  hotX: 38, hotY: 38, motion: 'press' },
        core:      { src: '/static/images/fitness_coach/coach_core.jpg?v=2',   hotX: 50, hotY: 56, motion: 'core' }
    };

    // Glamorous Athletic Outfit Palettes for 60-FPS 2.5D Female Canvas Engine
    var OUTFITS = {
        rose:     { braLight: '#fb7185', braMid: '#ec4899', braDark: '#9d174d', legLight: '#4f46e5', legMid: '#312e81', legDark: '#1e1b4b', accent: '#f472b6', tie: '#f43f5e' },
        obsidian: { braLight: '#475569', braMid: '#1e293b', braDark: '#020617', legLight: '#334155', legMid: '#0f172a', legDark: '#020617', accent: '#818cf8', tie: '#a855f7' },
        emerald:  { braLight: '#34d399', braMid: '#059669', braDark: '#064e3b', legLight: '#1e293b', legMid: '#0f172a', legDark: '#020617', accent: '#2dd4bf', tie: '#10b981' }
    };

    var selectedExercise = EXERCISES[0];
    var animSpeed = 1.0;
    var isPaused = false;
    var stageMode = 'photo'; // 'photo' (real model) | 'motion' (60fps 2.5D shaded)
    var activeOutfit = 'rose';
    var activeFilterEquip = 'all';
    var activeFilterMuscle = 'all';
    var quickMuscleFilter = 'all';

    var restTimerInterval = null;
    var restRemainingSec = 0;
    var restTotalSec = 90;

    var animTime = 0;
    var lastFrameTs = null;
    var repCount = 1;
    var lastPhaseSign = 1;

    // ==================== 60-FPS Realistic 2.5D Shaded Female Coach Engine ====================
    function lerp(a, b, t) { return a + (b - a) * t; }

    function drawShadedLimb(ctx, x1, y1, x2, y2, r1, r2, cLight, cMid, cDark, curveBias) {
        var dx = x2 - x1, dy = y2 - y1;
        var len = Math.hypot(dx, dy) || 1;
        var nx = -dy / len, ny = dx / len;
        var mx = (x1 + x2) * 0.5, my = (y1 + y2) * 0.5;
        var maxR = Math.max(r1, r2);
        var grad = ctx.createLinearGradient(mx + nx * maxR, my + ny * maxR, mx - nx * maxR, my - ny * maxR);
        grad.addColorStop(0, cLight);
        grad.addColorStop(0.45, cMid);
        grad.addColorStop(1, cDark);

        var b1 = curveBias || 0.56;
        var b2 = curveBias ? (1.06 - curveBias) : 0.52;

        ctx.fillStyle = grad;
        ctx.beginPath();
        ctx.moveTo(x1 + nx * r1, y1 + ny * r1);
        ctx.quadraticCurveTo(mx + nx * ((r1 + r2) * b1), my + ny * ((r1 + r2) * b1), x2 + nx * r2, y2 + ny * r2);
        ctx.arc(x2, y2, r2, Math.atan2(ny, nx), Math.atan2(-ny, -nx), false);
        ctx.quadraticCurveTo(mx - nx * ((r1 + r2) * b2), my - ny * ((r1 + r2) * b2), x1 - nx * r1, y1 - ny * r1);
        ctx.arc(x1, y1, r1, Math.atan2(-ny, -nx), Math.atan2(ny, nx), false);
        ctx.closePath();
        ctx.fill();
    }

    function drawPonytail(ctx, hx, hy, sway, dir, outfit) {
        ctx.save();
        ctx.translate(hx - dir * 11, hy - 7);
        ctx.rotate(sway);

        // Back flowing glossy hair wave
        var hairGrad = ctx.createLinearGradient(0, -4, -dir * 42, 56);
        hairGrad.addColorStop(0, '#18111c');
        hairGrad.addColorStop(0.42, '#3d2438');
        hairGrad.addColorStop(0.7, '#221624');
        hairGrad.addColorStop(1, '#120c14');
        ctx.fillStyle = hairGrad;
        ctx.beginPath();
        ctx.moveTo(0, 0);
        ctx.bezierCurveTo(-dir * 26, -12, -dir * 48, 16, -dir * 32, 54);
        ctx.bezierCurveTo(-dir * 22, 42, -dir * 18, 28, -dir * 10, 14);
        ctx.bezierCurveTo(-dir * 6, 8, -dir * 2, 6, 0, 5);
        ctx.closePath();
        ctx.fill();

        // Secondary flowing hair strand
        ctx.fillStyle = 'rgba(244, 114, 182, 0.14)';
        ctx.beginPath();
        ctx.moveTo(-dir * 8, 2);
        ctx.bezierCurveTo(-dir * 22, 6, -dir * 34, 24, -dir * 26, 44);
        ctx.bezierCurveTo(-dir * 22, 26, -dir * 16, 12, -dir * 8, 2);
        ctx.fill();

        // Scrunchie / Hair tie
        ctx.fillStyle = outfit.tie;
        ctx.beginPath();
        ctx.ellipse(0, 2, 4.5, 3.2, -0.35, 0, Math.PI * 2);
        ctx.fill();
        ctx.restore();
    }

    function drawFemaleHead(ctx, hx, hy, tilt, sway, outfit) {
        drawPonytail(ctx, hx, hy, sway, 1, outfit);
        ctx.save();
        ctx.translate(hx, hy);
        ctx.rotate(tilt);

        // Sculpted neck shadow
        var neckGrad = ctx.createLinearGradient(-4, 10, 6, 22);
        neckGrad.addColorStop(0, '#e3a588');
        neckGrad.addColorStop(1, '#f8cfb6');
        ctx.fillStyle = neckGrad;
        ctx.beginPath();
        ctx.roundRect(-6, 11, 11, 14, 5);
        ctx.fill();

        // Soft 3D shaded face profile
        var faceGrad = ctx.createRadialGradient(5, -3, 2, 0, 1, 20);
        faceGrad.addColorStop(0, '#ffe3d1');
        faceGrad.addColorStop(0.65, '#f6c3a6');
        faceGrad.addColorStop(1, '#d99a7e');
        ctx.fillStyle = faceGrad;
        ctx.beginPath();
        ctx.moveTo(-12, -12);
        ctx.bezierCurveTo(-15, 2, -10, 15, 1, 17);
        ctx.bezierCurveTo(9, 17, 13, 12, 14, 7);
        ctx.lineTo(15.5, 4.5); // delicate nose tip
        ctx.lineTo(13.5, 0);
        ctx.bezierCurveTo(14, -10, 8, -17, -1, -17);
        ctx.bezierCurveTo(-8, -17, -12, -15, -12, -12);
        ctx.closePath();
        ctx.fill();

        // Glossy dark hair crown + soft side-swept bangs
        var crownGrad = ctx.createLinearGradient(-15, -18, 12, 0);
        crownGrad.addColorStop(0, '#140f18');
        crownGrad.addColorStop(0.5, '#2f1e2e');
        crownGrad.addColorStop(1, '#18111c');
        ctx.fillStyle = crownGrad;
        ctx.beginPath();
        ctx.arc(-1.5, -4, 15.5, Math.PI * 0.78, Math.PI * 2.04);
        ctx.quadraticCurveTo(10, -7, 3, -5);
        ctx.quadraticCurveTo(-5, -2, -13, 6);
        ctx.closePath();
        ctx.fill();

        // Hair studio specular highlight
        ctx.strokeStyle = 'rgba(255, 255, 255, 0.28)';
        ctx.lineWidth = 2.2;
        ctx.lineCap = 'round';
        ctx.beginPath();
        ctx.arc(-2, -4, 12.2, Math.PI * 1.15, Math.PI * 1.65);
        ctx.stroke();

        // Defined brow
        ctx.strokeStyle = '#291c25';
        ctx.lineWidth = 1.4;
        ctx.beginPath();
        ctx.moveTo(4.5, -5.5);
        ctx.quadraticCurveTo(8.5, -7, 11.5, -5.2);
        ctx.stroke();

        // Expressive eye + iris + eyelash + white catchlight
        ctx.fillStyle = '#ffffff';
        ctx.beginPath();
        ctx.ellipse(8.2, -1.6, 3.2, 1.9, -0.08, 0, Math.PI * 2);
        ctx.fill();
        ctx.fillStyle = '#1f1621';
        ctx.beginPath();
        ctx.arc(9.0, -1.6, 1.6, 0, Math.PI * 2);
        ctx.fill();
        ctx.fillStyle = '#ffffff';
        ctx.beginPath();
        ctx.arc(9.6, -2.2, 0.65, 0, Math.PI * 2);
        ctx.fill();
        ctx.strokeStyle = '#140f18';
        ctx.lineWidth = 1.3;
        ctx.beginPath();
        ctx.moveTo(5.2, -2.4);
        ctx.quadraticCurveTo(8.5, -4.1, 11.8, -2.5);
        ctx.stroke();

        // Soft rosy cheek glow
        var blush = ctx.createRadialGradient(7, 4.5, 0.5, 7, 4.5, 5.2);
        blush.addColorStop(0, 'rgba(244, 114, 182, 0.42)');
        blush.addColorStop(1, 'rgba(244, 114, 182, 0)');
        ctx.fillStyle = blush;
        ctx.beginPath();
        ctx.arc(7, 4.5, 5.2, 0, Math.PI * 2);
        ctx.fill();

        // Full glossy rose lips
        ctx.fillStyle = '#e11d48';
        ctx.beginPath();
        ctx.moveTo(8.5, 9.5);
        ctx.quadraticCurveTo(11.8, 8.2, 13.6, 9.4);
        ctx.quadraticCurveTo(11.6, 12.2, 8.5, 10.6);
        ctx.closePath();
        ctx.fill();
        ctx.fillStyle = 'rgba(255, 255, 255, 0.45)';
        ctx.beginPath();
        ctx.ellipse(11.2, 10.1, 1.4, 0.45, 0, 0, Math.PI * 2);
        ctx.fill();

        ctx.restore();
    }

    function drawMuscleGlow(ctx, x, y, radius) {
        var g = ctx.createRadialGradient(x, y, 2, x, y, radius);
        g.addColorStop(0, 'rgba(244, 63, 94, 0.52)');
        g.addColorStop(0.5, 'rgba(236, 72, 153, 0.2)');
        g.addColorStop(1, 'rgba(236, 72, 153, 0)');
        ctx.fillStyle = g;
        ctx.beginPath();
        ctx.arc(x, y, radius, 0, Math.PI * 2);
        ctx.fill();
    }

    function updateRealPhotoMotion(p, raw) {
        var img = document.getElementById('fitRealPhotoImg');
        var pulse = document.getElementById('fitRealMusclePulse');
        var tempoBar = document.getElementById('fitRealTempoFill');
        if (!img) return;

        var muscle = selectedExercise ? selectedExercise.muscle : 'glutes';
        var cfg = COACH_PHOTO_MAP[muscle] || COACH_PHOTO_MAP.glutes;
        if (img.getAttribute('data-loaded-src') !== cfg.src) {
            img.src = cfg.src;
            img.setAttribute('data-loaded-src', cfg.src);
        }

        // Subtle, lifelike rhythmic camera breathing & rep motion
        var scale = 1.03 + p * 0.038;
        var ty = 0;
        var tx = 0;
        if (cfg.motion === 'squat' || cfg.motion === 'hinge') {
            ty = p * 9 - 3;
        } else if (cfg.motion === 'press') {
            ty = -p * 7 + 3;
        } else if (cfg.motion === 'pull') {
            ty = p * 6 - 2;
        } else {
            scale = 1.03 + p * 0.025;
            tx = Math.sin(raw) * 3;
        }
        img.style.transform = 'translate3d(' + tx.toFixed(2) + 'px,' + ty.toFixed(2) + 'px,0) scale(' + scale.toFixed(4) + ')';

        if (pulse) {
            pulse.style.left = cfg.hotX + '%';
            pulse.style.top = cfg.hotY + '%';
            pulse.style.opacity = (0.28 + p * 0.62).toFixed(2);
            pulse.style.transform = 'translate(-50%, -50%) scale(' + (0.78 + p * 0.45).toFixed(3) + ')';
        }
        if (tempoBar) {
            tempoBar.style.width = Math.round(p * 100) + '%';
        }
    }

    function renderFemaleScene(now) {
        if (lastFrameTs === null) lastFrameTs = now;
        var dt = Math.min(60, now - lastFrameTs);
        lastFrameTs = now;
        if (!isPaused) {
            animTime += dt * animSpeed;
        }

        var period = 2800;
        var raw = ((animTime % period) / period) * Math.PI * 2;
        var p = 0.5 - 0.5 * Math.cos(raw);
        p = Math.pow(p, 0.92);

        // Track live rep counter
        var curSign = Math.sin(raw) >= 0 ? 1 : -1;
        if (lastPhaseSign < 0 && curSign > 0) {
            repCount = (repCount % 99) + 1;
        }
        lastPhaseSign = curSign;

        var phaseLabel = p > 0.84
            ? 'เกร็งบีบค้าง (Peak) • Rep ' + repCount
            : (curSign >= 0 ? 'ออกแรง (หายใจออก) • Rep ' + repCount : 'ต้านผ่อนแรง (หายใจเข้า) • Rep ' + repCount);
        var phaseEl = document.getElementById('fitPhaseText');
        if (phaseEl && phaseEl.textContent !== phaseLabel) phaseEl.textContent = phaseLabel;

        // If Real Photo Mode is active, animate photo layer smoothly and skip heavy canvas redraw
        if (stageMode === 'photo') {
            updateRealPhotoMotion(p, raw);
            requestAnimationFrame(renderFemaleScene);
            return;
        }

        var canvas = document.getElementById('fitnessFemaleCanvas');
        if (!canvas) return;
        var ctx = canvas.getContext('2d');
        var W = canvas.width, H = canvas.height;
        ctx.clearRect(0, 0, W, H);

        ctx.save();
        ctx.scale(W / 500, H / 500);

        var outfit = OUTFITS[activeOutfit] || OUTFITS.rose;
        var skinL = '#ffe3d1', skinM = '#f4bfa1', skinD = '#c9886c';
        var skinBackL = '#ecc0a6', skinBackM = '#d89f82', skinBackD = '#a97056';

        // Luxury Studio Spotlight & Floor Reflection
        var floorY = 432;
        var spot = ctx.createRadialGradient(250, 145, 25, 250, 230, 260);
        spot.addColorStop(0, 'rgba(236, 72, 153, 0.14)');
        spot.addColorStop(0.6, 'rgba(56, 189, 248, 0.06)');
        spot.addColorStop(1, 'rgba(11, 13, 23, 0)');
        ctx.fillStyle = spot;
        ctx.fillRect(0, 0, 500, 500);

        ctx.strokeStyle = 'rgba(148, 163, 184, 0.14)';
        ctx.lineWidth = 1;
        ctx.beginPath();
        ctx.moveTo(35, floorY);
        ctx.lineTo(465, floorY);
        ctx.stroke();

        var floorGlow = ctx.createRadialGradient(250, floorY, 8, 250, floorY, 175);
        floorGlow.addColorStop(0, 'rgba(236, 72, 153, 0.22)');
        floorGlow.addColorStop(0.55, 'rgba(59, 130, 246, 0.12)');
        floorGlow.addColorStop(1, 'rgba(15, 23, 42, 0)');
        ctx.fillStyle = floorGlow;
        ctx.beginPath();
        ctx.ellipse(250, floorY + 6, 170, 20, 0, 0, Math.PI * 2);
        ctx.fill();

        var anim = selectedExercise ? selectedExercise.anim : 'squat';
        var muscle = selectedExercise ? selectedExercise.muscle : 'glutes';

        // Default standing profile joints (facing right)
        var ankle = { x: 262, y: floorY - 12 };
        var knee = { x: 268, y: 342 };
        var hip = { x: 252, y: 256 };
        var shoulder = { x: 258, y: 162 };
        var head = { x: 264, y: 120 };
        var elbow = { x: 258, y: 208 };
        var wrist = { x: 288, y: 205 };
        var ankle2 = null, knee2 = null;
        var headTilt = 0.04;
        var sway = Math.sin(raw) * 0.16;

        // ==================== Equipment Background Layer & Pose Kinematics ====================
        if (anim === 'squat') {
            var depth = p;
            hip = { x: lerp(252, 208, depth), y: lerp(252, 326, depth) };
            knee = { x: lerp(266, 294, depth), y: lerp(342, 348, depth) };
            shoulder = { x: lerp(258, 248, depth), y: lerp(160, 232, depth) };
            head = { x: shoulder.x + 8, y: shoulder.y - 38 };
            if (selectedExercise.equip === 'bodyweight') {
                elbow = { x: shoulder.x + lerp(10, 38, depth), y: shoulder.y + lerp(36, 8, depth) };
                wrist = { x: elbow.x + lerp(14, 42, depth), y: elbow.y - lerp(0, 6, depth) };
            } else {
                elbow = { x: shoulder.x - 10, y: shoulder.y + 32 };
                wrist = { x: shoulder.x + 2, y: shoulder.y + 4 };
                ctx.strokeStyle = '#475569'; ctx.lineWidth = 8;
                ctx.beginPath(); ctx.moveTo(325, 110); ctx.lineTo(325, floorY); ctx.stroke();
            }
        } else if (anim === 'rdl') {
            var hinge = p;
            hip = { x: lerp(252, 204, hinge), y: lerp(254, 268, hinge) };
            knee = { x: lerp(264, 256, hinge), y: 344 };
            shoulder = { x: lerp(258, 314, hinge), y: lerp(160, 238, hinge) };
            head = { x: shoulder.x + lerp(8, 28, hinge), y: shoulder.y - lerp(38, 18, hinge) };
            headTilt = lerp(0.05, 0.55, hinge);
            elbow = { x: shoulder.x - 2, y: shoulder.y + 44 };
            wrist = { x: shoulder.x + 2, y: shoulder.y + 86 };
        } else if (anim === 'lunge') {
            var lg = p;
            ankle = { x: 306, y: floorY - 12 };
            knee = { x: lerp(296, 312, lg), y: lerp(340, 348, lg) };
            hip = { x: 254, y: lerp(252, 312, lg) };
            ankle2 = { x: 186, y: floorY - 12 };
            knee2 = { x: lerp(218, 212, lg), y: lerp(342, 396, lg) };
            shoulder = { x: 256, y: hip.y - 92 };
            head = { x: 262, y: shoulder.y - 38 };
            elbow = { x: 254, y: shoulder.y + 42 };
            wrist = { x: 262, y: shoulder.y + 82 };
        } else if (anim === 'leg_press') {
            ctx.strokeStyle = '#334155'; ctx.lineWidth = 10; ctx.lineCap = 'round';
            ctx.beginPath(); ctx.moveTo(150, 385); ctx.lineTo(225, 410); ctx.lineTo(395, 220); ctx.stroke();
            ctx.strokeStyle = '#64748b'; ctx.lineWidth = 8;
            ctx.beginPath(); ctx.moveTo(135, 285); ctx.lineTo(205, 395); ctx.stroke();

            hip = { x: 205, y: 378 };
            shoulder = { x: 162, y: 302 };
            head = { x: 152, y: 264 };
            elbow = { x: 188, y: 342 };
            wrist = { x: 215, y: 372 };
            var ext = p;
            knee = { x: lerp(226, 282, ext), y: lerp(304, 326, ext) };
            ankle = { x: lerp(292, 352, ext), y: lerp(295, 255, ext) };

            ctx.save();
            ctx.translate(ankle.x + 12, ankle.y - 6);
            ctx.rotate(-0.78);
            ctx.fillStyle = '#3b82f6';
            ctx.fillRect(-6, -42, 14, 84);
            ctx.fillStyle = '#1e293b';
            ctx.fillRect(8, -28, 22, 56);
            ctx.restore();
        } else if (anim === 'lat_pulldown') {
            ctx.strokeStyle = '#475569'; ctx.lineWidth = 8;
            ctx.beginPath(); ctx.moveTo(345, 72); ctx.lineTo(345, floorY); ctx.stroke();
            ctx.beginPath(); ctx.moveTo(252, 72); ctx.lineTo(345, 72); ctx.stroke();
            var stackY = lerp(340, 255, p);
            ctx.fillStyle = '#3b82f6';
            ctx.fillRect(329, stackY, 32, 42);
            ctx.fillStyle = '#334155';
            ctx.beginPath(); ctx.roundRect(216, 336, 74, 14, 6); ctx.fill();
            ctx.fillRect(246, 350, 12, floorY - 350);

            hip = { x: 242, y: 326 };
            knee = { x: 302, y: 332 };
            ankle = { x: 304, y: floorY - 12 };
            shoulder = { x: lerp(240, 232, p), y: 232 };
            head = { x: shoulder.x + 6, y: 192 };
            var barY = lerp(126, 222, p);
            wrist = { x: 254, y: barY };
            elbow = { x: lerp(248, 232, p), y: lerp(176, 268, p) };
            ctx.strokeStyle = '#94a3b8'; ctx.lineWidth = 2.5;
            ctx.beginPath(); ctx.moveTo(254, 72); ctx.lineTo(wrist.x, wrist.y); ctx.stroke();
        } else if (anim === 'seated_row') {
            ctx.strokeStyle = '#475569'; ctx.lineWidth = 8;
            ctx.beginPath(); ctx.moveTo(385, 160); ctx.lineTo(385, floorY); ctx.stroke();
            ctx.fillStyle = '#334155';
            ctx.beginPath(); ctx.roundRect(175, 344, 145, 14, 6); ctx.fill();
            ctx.fillRect(215, 358, 12, floorY - 358);

            hip = { x: 212, y: 332 };
            knee = { x: 292, y: 324 };
            ankle = { x: 358, y: 338 };
            shoulder = { x: lerp(226, 206, p), y: 238 };
            head = { x: shoulder.x + 8, y: 198 };
            wrist = { x: lerp(308, 236, p), y: 282 };
            elbow = { x: lerp(268, 188, p), y: lerp(262, 286, p) };
            ctx.strokeStyle = '#94a3b8'; ctx.lineWidth = 2.5;
            ctx.beginPath(); ctx.moveTo(385, 282); ctx.lineTo(wrist.x, wrist.y); ctx.stroke();
        } else if (anim === 'chest_press' || anim === 'shoulder_press') {
            ctx.fillStyle = '#334155';
            ctx.beginPath(); ctx.roundRect(198, 200, 14, 155, 7); ctx.fill();
            ctx.beginPath(); ctx.roundRect(204, 342, 74, 14, 6); ctx.fill();
            ctx.fillRect(236, 356, 12, floorY - 356);

            hip = { x: 234, y: 330 };
            knee = { x: 296, y: 334 };
            ankle = { x: 300, y: floorY - 12 };
            shoulder = { x: 228, y: 238 };
            head = { x: 232, y: 196 };
            if (anim === 'chest_press') {
                elbow = { x: lerp(206, 266, p), y: lerp(258, 248, p) };
                wrist = { x: lerp(246, 318, p), y: 242 };
            } else {
                elbow = { x: lerp(224, 236, p), y: lerp(266, 188, p) };
                wrist = { x: lerp(234, 242, p), y: lerp(218, 134, p) };
            }
        } else if (anim === 'bench_press') {
            ctx.fillStyle = '#334155';
            ctx.beginPath(); ctx.roundRect(145, 326, 210, 16, 8); ctx.fill();
            ctx.fillRect(175, 342, 12, floorY - 342);
            ctx.fillRect(315, 342, 12, floorY - 342);

            hip = { x: 285, y: 314 };
            knee = { x: 348, y: 320 };
            ankle = { x: 356, y: floorY - 12 };
            shoulder = { x: 196, y: 312 };
            head = { x: 158, y: 308 };
            headTilt = -1.45;
            elbow = { x: 198, y: lerp(346, 262, p) };
            wrist = { x: 198, y: lerp(288, 212, p) };
        } else if (anim === 'hip_thrust') {
            ctx.fillStyle = '#334155';
            ctx.beginPath(); ctx.roundRect(128, 320, 72, floorY - 320, 12); ctx.fill();

            shoulder = { x: 192, y: 316 };
            head = { x: 162, y: 294 };
            headTilt = -0.8;
            hip = { x: 266, y: lerp(388, 314, p) };
            knee = { x: 342, y: 318 };
            ankle = { x: 344, y: floorY - 12 };
            elbow = { x: 226, y: lerp(352, 318, p) };
            wrist = { x: 266, y: hip.y - 10 };
        } else if (anim === 'pushup') {
            ctx.fillStyle = outfit.braMid;
            ctx.beginPath(); ctx.roundRect(120, floorY - 6, 280, 6, 3); ctx.fill();

            var drop = (selectedExercise.id === 'forearm_plank') ? 0.08 * p : (selectedExercise.id === 'mountain_climber' ? 0.05 : p * 0.85);
            ankle = { x: 162, y: floorY - 16 };
            knee = { x: 222, y: lerp(382, 404, drop) };
            if (selectedExercise.id === 'mountain_climber') {
                ankle2 = { x: 162, y: floorY - 16 };
                knee2 = { x: lerp(222, 298, p), y: lerp(382, 366, p) };
            }
            hip = { x: 278, y: lerp(348, 386, drop) };
            shoulder = { x: 356, y: lerp(308, 368, drop) };
            head = { x: 392, y: shoulder.y - 12 };
            headTilt = 0.95;
            if (selectedExercise.id === 'forearm_plank') {
                elbow = { x: 356, y: floorY - 12 };
                wrist = { x: 388, y: floorY - 12 };
            } else {
                elbow = { x: lerp(354, 334, drop), y: lerp(364, 348, drop) };
                wrist = { x: 358, y: floorY - 10 };
            }
        } else if (anim === 'crunch') {
            ctx.fillStyle = outfit.braMid;
            ctx.beginPath(); ctx.roundRect(120, floorY - 6, 280, 6, 3); ctx.fill();

            hip = { x: 262, y: floorY - 20 };
            if (selectedExercise.id === 'lying_leg_raise') {
                shoulder = { x: 178, y: floorY - 22 };
                head = { x: 146, y: floorY - 28 };
                headTilt = -1.2;
                var ang = lerp(0.18, 1.38, p);
                knee = { x: hip.x + Math.cos(ang) * 78, y: hip.y - Math.sin(ang) * 78 };
                ankle = { x: hip.x + Math.cos(ang) * 152, y: hip.y - Math.sin(ang) * 152 };
                elbow = { x: 205, y: floorY - 16 };
                wrist = { x: 248, y: floorY - 14 };
            } else {
                shoulder = { x: lerp(180, 212, p), y: lerp(floorY - 22, floorY - 58, p) };
                head = { x: shoulder.x - 22, y: shoulder.y - 22 };
                headTilt = -0.8;
                knee = { x: lerp(322, 286, p), y: lerp(346, 332, p) };
                ankle = { x: lerp(368, 332, p), y: lerp(395, 344, p) };
                elbow = { x: shoulder.x + 18, y: shoulder.y - 12 };
                wrist = { x: head.x + 4, y: head.y + 4 };
            }
        } else if (anim === 'curl' || anim === 'tricep_pushdown' || anim === 'lateral_raise') {
            if (anim === 'tricep_pushdown') {
                ctx.strokeStyle = '#475569'; ctx.lineWidth = 8;
                ctx.beginPath(); ctx.moveTo(345, 95); ctx.lineTo(345, floorY); ctx.stroke();
            }
            elbow = { x: 260, y: 212 };
            if (anim === 'curl') {
                var cAng = lerp(1.38, -0.85, p);
                wrist = { x: elbow.x + Math.cos(cAng) * 48, y: elbow.y + Math.sin(cAng) * 48 };
            } else if (anim === 'tricep_pushdown') {
                var tAng = lerp(-0.35, 1.35, p);
                wrist = { x: elbow.x + Math.cos(tAng) * 48, y: elbow.y + Math.sin(tAng) * 48 };
                ctx.strokeStyle = '#94a3b8'; ctx.lineWidth = 2.5;
                ctx.beginPath(); ctx.moveTo(345, 102); ctx.lineTo(wrist.x, wrist.y); ctx.stroke();
            } else {
                var lAng = lerp(1.35, 0.05, p);
                elbow = { x: shoulder.x + Math.cos(lAng) * 42, y: shoulder.y + Math.sin(lAng) * 42 };
                wrist = { x: elbow.x + Math.cos(lAng - 0.15) * 42, y: elbow.y + Math.sin(lAng - 0.15) * 42 };
            }
        }

        // ==================== Draw 2.5D Sculpted Athletic Female Body ====================
        // Back Arm subtle depth
        drawShadedLimb(ctx, shoulder.x - 4, shoulder.y + 2, elbow.x - 6, elbow.y + 2, 9.2, 7.2, skinBackL, skinBackM, skinBackD);
        drawShadedLimb(ctx, elbow.x - 6, elbow.y + 2, wrist.x - 6, wrist.y + 2, 7.0, 5.2, skinBackL, skinBackM, skinBackD);

        // Back Leg (darker shaded for 3D depth)
        var bAnkle = ankle2 || { x: ankle.x - 10, y: ankle.y - 2 };
        var bKnee = knee2 || { x: knee.x - 8, y: knee.y - 2 };
        drawShadedLimb(ctx, hip.x - 4, hip.y, bKnee.x, bKnee.y, 17.5, 11.2, outfit.legMid, outfit.legDark, '#090b14', 0.62);
        drawShadedLimb(ctx, bKnee.x, bKnee.y, bAnkle.x, bAnkle.y, 10.8, 6.6, outfit.legMid, outfit.legDark, '#090b14', 0.58);

        // Slender Toned Waist & Midriff (Hourglass contour)
        var waistPt = { x: lerp(hip.x, shoulder.x, 0.44), y: lerp(hip.y, shoulder.y, 0.44) };
        var chestPt = { x: lerp(hip.x, shoulder.x, 0.72), y: lerp(hip.y, shoulder.y, 0.72) };
        drawShadedLimb(ctx, hip.x, hip.y, waistPt.x, waistPt.y, 14.5, 11.2, skinL, skinM, skinD);
        drawShadedLimb(ctx, waistPt.x, waistPt.y, shoulder.x, shoulder.y, 11.2, 14.2, skinL, skinM, skinD);

        // Curvy Sculpted Glutes & High-Waist Scrunch Legging Waistband
        var gluteGrad = ctx.createRadialGradient(hip.x - 9, hip.y - 2, 3, hip.x - 5, hip.y + 2, 22);
        gluteGrad.addColorStop(0, outfit.legLight);
        gluteGrad.addColorStop(0.58, outfit.legMid);
        gluteGrad.addColorStop(1, outfit.legDark);
        ctx.fillStyle = gluteGrad;
        ctx.beginPath();
        ctx.ellipse(hip.x - 6, hip.y + 3, 20.5, 18.5, -0.18, 0, Math.PI * 2);
        ctx.fill();
        drawShadedLimb(ctx, hip.x, hip.y, lerp(hip.x, shoulder.x, 0.30), lerp(hip.y, shoulder.y, 0.30), 16.5, 12.2, outfit.legLight, outfit.legMid, outfit.legDark);

        // Strappy Athletic Sports Bra & Sculpted Bust Contour
        drawShadedLimb(ctx, lerp(hip.x, shoulder.x, 0.57), lerp(hip.y, shoulder.y, 0.57), shoulder.x, shoulder.y, 13.0, 14.8, outfit.braLight, outfit.braMid, outfit.braDark);
        var bustGrad = ctx.createRadialGradient(chestPt.x + 12, chestPt.y - 2, 2, chestPt.x + 8, chestPt.y + 2, 15);
        bustGrad.addColorStop(0, outfit.braLight);
        bustGrad.addColorStop(0.55, outfit.braMid);
        bustGrad.addColorStop(1, outfit.braDark);
        ctx.fillStyle = bustGrad;
        ctx.beginPath();
        ctx.ellipse(chestPt.x + 9.5, chestPt.y + 1.5, 13.8, 12.2, 0.12, 0, Math.PI * 2);
        ctx.fill();
        // Sports bra glossy rim accent
        ctx.strokeStyle = 'rgba(255, 255, 255, 0.34)';
        ctx.lineWidth = 1.6;
        ctx.beginPath();
        ctx.arc(chestPt.x + 10, chestPt.y + 1, 10.5, -Math.PI * 0.45, Math.PI * 0.25);
        ctx.stroke();

        // Front Sculpted Leg (Shapely Thigh & Toned Calf)
        drawShadedLimb(ctx, hip.x, hip.y, knee.x, knee.y, 19.2, 11.8, outfit.legLight, outfit.legMid, outfit.legDark, 0.64);
        drawShadedLimb(ctx, knee.x, knee.y, ankle.x, ankle.y, 11.4, 6.8, outfit.legLight, outfit.legMid, outfit.legDark, 0.62);

        // Modern Athletic Sneakers
        [bAnkle, ankle].forEach(function (ak, idx) {
            ctx.fillStyle = idx === 0 ? '#cbd5e1' : '#f8fafc';
            ctx.beginPath();
            ctx.roundRect(ak.x - 8, ak.y - 4, 27, 12, 6);
            ctx.fill();
            ctx.fillStyle = outfit.accent;
            ctx.fillRect(ak.x - 4, ak.y + 4, 21, 3);
        });

        // Target Muscle Activation Aura
        if (muscle === 'glutes') drawMuscleGlow(ctx, hip.x - 8, hip.y + 4, 36 * (0.62 + 0.5 * p));
        else if (muscle === 'legs') drawMuscleGlow(ctx, (hip.x + knee.x) * 0.5, (hip.y + knee.y) * 0.5, 36 * (0.62 + 0.5 * p));
        else if (muscle === 'chest') drawMuscleGlow(ctx, chestPt.x + 10, chestPt.y, 30 * (0.62 + 0.5 * p));
        else if (muscle === 'back') drawMuscleGlow(ctx, chestPt.x - 8, chestPt.y + 4, 32 * (0.62 + 0.5 * p));
        else if (muscle === 'shoulders') drawMuscleGlow(ctx, shoulder.x, shoulder.y, 28 * (0.62 + 0.5 * p));
        else if (muscle === 'arms') drawMuscleGlow(ctx, (shoulder.x + elbow.x) * 0.5, (shoulder.y + elbow.y) * 0.5, 26 * (0.62 + 0.5 * p));
        else if (muscle === 'core') drawMuscleGlow(ctx, waistPt.x + 6, waistPt.y + 2, 30 * (0.62 + 0.5 * p));

        // Realistic Female Head & Flowing Ponytail
        drawFemaleHead(ctx, head.x, head.y, headTilt, sway, outfit);

        // Front Toned Arm (Deltoid -> Bicep/Tricep -> Slender Wrist)
        drawShadedLimb(ctx, shoulder.x, shoulder.y, elbow.x, elbow.y, 10.2, 7.8, skinL, skinM, skinD);
        drawShadedLimb(ctx, elbow.x, elbow.y, wrist.x, wrist.y, 7.6, 5.6, skinL, skinM, skinD);

        // Handheld Props (Dumbbell / Barbell / Cable Handle)
        if (selectedExercise.equip === 'free_weight') {
            ctx.fillStyle = '#cbd5e1';
            ctx.fillRect(wrist.x - 14, wrist.y - 3, 28, 6);
            ctx.fillStyle = '#0f172a';
            ctx.strokeStyle = outfit.accent;
            ctx.lineWidth = 2;
            ctx.beginPath();
            ctx.roundRect(wrist.x - 18, wrist.y - 12, 8, 24, 3);
            ctx.roundRect(wrist.x + 10, wrist.y - 12, 8, 24, 3);
            ctx.fill();
            ctx.stroke();
        } else if (anim === 'lat_pulldown' || anim === 'seated_row' || anim === 'tricep_pushdown') {
            ctx.fillStyle = '#f8fafc';
            ctx.beginPath();
            ctx.arc(wrist.x, wrist.y, 6, 0, Math.PI * 2);
            ctx.fill();
        }

        ctx.restore();
        requestAnimationFrame(renderFemaleScene);
    }

    // ==================== HTML Escape & Mini Weight Progression Sparkline ====================
    function escHtml(str) {
        return String(str == null ? '' : str)
            .replace(/&/g, '&amp;')
            .replace(/</g, '&lt;')
            .replace(/>/g, '&gt;')
            .replace(/"/g, '&quot;')
            .replace(/'/g, '&#39;');
    }

    function showFitAlert(msg, cls) {
        var alertEl = document.getElementById('fitLogAlert');
        if (!alertEl) return;
        alertEl.className = 'alert mt-2 mb-0 py-2 px-3 small rounded-3 ' + (cls || 'alert-success');
        alertEl.textContent = msg;
        alertEl.classList.remove('d-none');
        clearTimeout(alertEl.__hideT);
        alertEl.__hideT = setTimeout(function () { alertEl.classList.add('d-none'); }, 4000);
    }

    function buildSparklineSvg(history) {
        if (!history || history.length < 2) return '';
        var pts = history.slice(0, 8).reverse();
        var vals = pts.map(function (h) { return Number(h.weight_kg || h.reps || 0); });
        var minV = Math.min.apply(null, vals);
        var maxV = Math.max.apply(null, vals);
        var span = Math.max(1, maxV - minV);
        var W = 120, H = 26, pad = 3;
        var coords = vals.map(function (v, i) {
            var x = pad + (i / (vals.length - 1)) * (W - pad * 2);
            var y = H - pad - ((v - minV) / span) * (H - pad * 2);
            return x.toFixed(1) + ',' + y.toFixed(1);
        }).join(' ');
        return '<svg width="' + W + '" height="' + H + '" viewBox="0 0 ' + W + ' ' + H + '" class="flex-shrink-0" aria-label="Weight trend">' +
            '<polyline fill="none" stroke="#ec4899" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" points="' + coords + '"/>' +
            '</svg>';
    }

    // ==================== UI & Exercise Selection + Weight Memory ====================
    function getQuickPool() {
        if (quickMuscleFilter === 'all') return EXERCISES;
        var list = EXERCISES.filter(function (e) { return e.muscle === quickMuscleFilter; });
        return list.length ? list : EXERCISES;
    }

    function renderExerciseList() {
        var listEl = document.getElementById('fitExerciseList');
        if (!listEl) return;
        var q = (document.getElementById('fitSearchInput')?.value || '').trim().toLowerCase();
        var memMap = window.FIT_MEMORY || {};

        var filtered = EXERCISES.filter(function (ex) {
            if (activeFilterEquip !== 'all' && ex.equip !== activeFilterEquip) return false;
            if (activeFilterMuscle !== 'all' && ex.muscle !== activeFilterMuscle) return false;
            if (q && (ex.name.toLowerCase().indexOf(q) === -1 && ex.th.toLowerCase().indexOf(q) === -1 && ex.muscleLabel.toLowerCase().indexOf(q) === -1)) return false;
            return true;
        });

        var countBadge = document.getElementById('fitExCountBadge');
        if (countBadge) countBadge.textContent = filtered.length + ' ท่า';

        if (!filtered.length) {
            listEl.innerHTML = '<div class="text-center text-muted py-4 small">ไม่พบท่าออกกำลังกายที่ค้นหา</div>';
            return;
        }

        listEl.innerHTML = filtered.map(function (ex) {
            var mem = memMap[ex.id];
            var memBadge = mem
                ? '<span class="fit-mem-chip">' + (mem.last_weight > 0 ? (mem.last_weight + ' kg') : (mem.last_reps + ' reps')) + '</span>'
                : '<span class="badge rounded-pill bg-secondary bg-opacity-10 text-secondary" style="font-size:0.68rem;">' + EQUIP_NAMES[ex.equip] + '</span>';
            var activeCls = (selectedExercise && selectedExercise.id === ex.id) ? ' active' : '';
            return '' +
                '<button type="button" class="fit-ex-item' + activeCls + '" onclick="FitnessStudio.jumpToExercise(\'' + ex.id + '\')">' +
                '  <div class="min-w-0">' +
                '    <div class="fw-bold text-truncate" style="font-size: 0.86rem;">' + ex.name + '</div>' +
                '    <div class="text-muted text-truncate" style="font-size: 0.74rem;">' + ex.th + ' &bull; ' + ex.muscleLabel + '</div>' +
                '  </div>' +
                '  ' + memBadge +
                '</button>';
        }).join('');
    }

    function selectExercise(exId) {
        var found = EXERCISES.find(function (x) { return x.id === exId; });
        if (!found) return;
        selectedExercise = found;
        repCount = 1;

        document.getElementById('fitSelectedTitle').textContent = found.name;
        document.getElementById('fitSelectedSub').textContent = found.th;
        document.getElementById('fitMuscleBadge').textContent = MUSCLE_NAMES[found.muscle] || found.muscle;
        document.getElementById('fitEquipBadge').textContent = EQUIP_NAMES[found.equip] || found.equip;
        document.getElementById('fitTempoBadge').textContent = 'Tempo ' + found.tempo;
        document.getElementById('fitBreathingText').textContent = found.breathing;
        document.getElementById('fitMistakeText').textContent = found.mistake;

        var cuesEl = document.getElementById('fitCuesList');
        if (cuesEl) {
            cuesEl.innerHTML = found.cues.map(function (c, idx) {
                return '<div class="d-flex align-items-start gap-2 mb-1"><span class="badge rounded-pill bg-primary bg-opacity-10 text-primary">' + (idx + 1) + '</span><span class="small">' + c + '</span></div>';
            }).join('');
        }

        // Load Weight Memory + Sparkline + 1-Tap Progressive Overload Apply
        var mem = (window.FIT_MEMORY || {})[found.id];
        var memBox = document.getElementById('fitMemoryBox');
        var wInput = document.getElementById('logWeightKg');
        var rInput = document.getElementById('logReps');
        var sInput = document.getElementById('logSets');
        var rpeInput = document.getElementById('logRpe');
        var noteInput = document.getElementById('logNoteInput');
        if (noteInput) noteInput.value = '';
        if (rpeInput) rpeInput.value = (mem && mem.last_rpe != null) ? mem.last_rpe : '';

        if (mem) {
            wInput.value = mem.last_weight;
            rInput.value = mem.last_reps;
            sInput.value = mem.last_sets || found.defaultSets;
            var spark = buildSparklineSvg(mem.history);
            var applyBtn = '';
            if (mem.suggested_weight && mem.suggested_weight !== mem.last_weight) {
                applyBtn = '<button type="button" class="btn btn-xs btn-primary rounded-pill px-2 py-0 ms-1 fw-semibold" onclick="FitnessStudio.applySuggestedWeight(' + Number(mem.suggested_weight) + ', 10)">ใช้ ' + escHtml(mem.suggested_weight) + ' kg</button>';
            } else if (found.equip === 'bodyweight' || mem.last_weight <= 0) {
                var targetReps = Math.min(300, (parseInt(mem.last_reps, 10) || found.defaultReps) + 2);
                applyBtn = '<button type="button" class="btn btn-xs btn-primary rounded-pill px-2 py-0 ms-1 fw-semibold" onclick="FitnessStudio.applySuggestedWeight(0, ' + targetReps + ')">ใช้ ' + targetReps + ' ครั้ง</button>';
            }
            memBox.innerHTML = '' +
                '<div class="d-flex align-items-center justify-content-between gap-2 mb-1">' +
                '  <div class="min-w-0 d-flex align-items-center flex-wrap gap-1">' +
                '    <span class="fw-bold text-primary small"><i class="bi bi-cpu-fill me-1"></i>จำน้ำหนัก (' + escHtml(mem.sessions_count) + ' ครั้ง)</span>' +
                '    <span class="fit-pr-badge">🏆 PR ' + escHtml(mem.max_weight_pr) + ' kg</span>' +
                '  </div>' +
                '  ' + spark +
                '</div>' +
                '<div class="small text-body mb-1">ล่าสุด (' + escHtml(mem.last_date) + '): <strong>' + escHtml(mem.last_weight) + ' kg × ' + escHtml(mem.last_reps) + ' ครั้ง (' + escHtml(mem.last_sets) + ' เซต)</strong></div>' +
                '<div class="small text-success fw-semibold d-flex flex-wrap align-items-center gap-1"><i class="bi bi-graph-up-arrow"></i><span>' + escHtml(mem.suggested_tip) + '</span>' + applyBtn + '</div>';
        } else {
            wInput.value = found.equip === 'bodyweight' ? 0 : 15;
            rInput.value = found.defaultReps;
            sInput.value = found.defaultSets;
            memBox.innerHTML = '' +
                '<div class="small text-muted"><i class="bi bi-bookmark-star text-primary me-1"></i>ยังไม่เคยบันทึกท่านี้ — ปรับน้ำหนัก/จำนวนครั้งด้านล่างแล้วกดบันทึก ระบบจะจำและคำนวณน้ำหนักแนะนำให้อัตโนมัติ!</div>';
        }
        updateLive1RmPreview();
        renderExerciseList();
    }

    function updateLive1RmPreview() {
        var w = parseFloat(document.getElementById('logWeightKg')?.value || '0') || 0;
        var r = parseInt(document.getElementById('logReps')?.value || '10', 10) || 10;
        var s = parseInt(document.getElementById('logSets')?.value || '3', 10) || 3;
        var rm = w > 0 ? (r === 1 ? w : w * (1 + Math.min(r, 30) / 30)) : 0;
        var vol = w > 0 ? (w * r * s) : 0;
        var el = document.getElementById('fitLiveCalcText');
        if (el) {
            el.textContent = w > 0
                ? ('1RM ~' + rm.toFixed(1) + ' kg • Vol ' + vol.toFixed(0) + ' kg')
                : ('BW • ' + (r * s) + ' ครั้ง');
        }
    }

    async function submitSetLog(e) {
        e.preventDefault();
        if (!selectedExercise) return;
        var btn = document.getElementById('btnSaveSetLog');
        var alertEl = document.getElementById('fitLogAlert');
        var orig = btn.innerHTML;
        btn.disabled = true;
        btn.innerHTML = '<span class="spinner-border spinner-border-sm me-1"></span>กำลังบันทึก...';

        try {
            var payload = {
                exercise_id: selectedExercise.id,
                exercise_name: selectedExercise.name,
                muscle_group: selectedExercise.muscle,
                equipment_type: selectedExercise.equip,
                weight_kg: document.getElementById('logWeightKg').value,
                reps: document.getElementById('logReps').value,
                sets_count: document.getElementById('logSets').value,
                rpe: document.getElementById('logRpe').value,
                logged_date: document.getElementById('logDateInput').value,
                notes: document.getElementById('logNoteInput').value
            };
            var resp = await fetch('/api_fitness/log_set', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json', 'X-CSRFToken': window.FIT_CSRF },
                body: JSON.stringify(payload)
            });
            var data = await resp.json().catch(function () { return {}; });
            if (resp.ok && data.status === 'success') {
                window.FIT_MEMORY[selectedExercise.id] = data.exercise_memory;
                selectExercise(selectedExercise.id);
                updateAnalyticsUi(data.analytics, data.recent_logs);
                showFitAlert(data.message || 'บันทึกน้ำหนักเรียบร้อยแล้ว!', data.is_new_pr ? 'alert-warning fw-bold' : 'alert-success');
                startRestTimer(90);
            } else {
                showFitAlert(data.message || 'ไม่สามารถบันทึกได้ กรุณาลองใหม่อีกครั้ง', 'alert-danger');
            }
        } catch (err) {
            showFitAlert('การเชื่อมต่อขัดข้อง กรุณาลองใหม่อีกครั้ง', 'alert-danger');
        } finally {
            btn.disabled = false;
            btn.innerHTML = orig;
        }
    }

    function updateAnalyticsUi(analytics, recentLogs) {
        if (analytics) {
            document.getElementById('kpiVol30d').textContent = analytics.volume_30d.toLocaleString();
            document.getElementById('kpiSets30d').textContent = analytics.sets_30d;
            document.getElementById('kpiDays30d').textContent = analytics.workout_days_30d;
            document.getElementById('kpiTrackedEx').textContent = analytics.tracked_exercises;
            renderMuscleBalance(analytics.muscle_sets);
        }
        if (recentLogs) {
            renderRecentLogs(recentLogs);
        }
    }

    function renderMuscleBalance(muscleSets) {
        var wrap = document.getElementById('fitMuscleBalanceWrap');
        if (!wrap || !muscleSets) return;
        var vals = Object.values(muscleSets);
        var maxVal = Math.max.apply(null, vals.concat([1]));
        var minMuscle = null, minVal = Infinity;

        var html = Object.keys(MUSCLE_NAMES).map(function (m) {
            var count = muscleSets[m] || 0;
            if (count < minVal) { minVal = count; minMuscle = m; }
            var pct = Math.round((count / maxVal) * 100);
            return '' +
                '<div class="mb-2">' +
                '  <div class="d-flex justify-content-between small mb-1">' +
                '    <span class="fw-medium">' + MUSCLE_NAMES[m] + '</span>' +
                '    <span class="text-muted">' + count + ' เซต</span>' +
                '  </div>' +
                '  <div class="fit-muscle-bar-track"><div class="fit-muscle-bar-fill" style="width:' + pct + '%;"></div></div>' +
                '</div>';
        }).join('');

        var insight = document.getElementById('fitAiBalanceTip');
        if (insight && minMuscle) {
            insight.innerHTML = '<i class="bi bi-stars text-primary me-1"></i><strong>AI วิเคราะห์สมดุลกล้ามเนื้อ:</strong> ใน 30 วันที่ผ่านมา หมวด <strong>' + MUSCLE_NAMES[minMuscle] + '</strong> มีจำนวนเซตน้อยที่สุด แนะนำเสริมอีก 3-6 เซต/สัปดาห์เพื่อรูปร่างที่สมส่วน!';
        }
        wrap.innerHTML = html;
    }

    function renderRecentLogs(logs) {
        var tbody = document.getElementById('fitRecentLogsBody');
        if (!tbody) return;
        if (!logs || !logs.length) {
            tbody.innerHTML = '<tr><td colspan="5" class="text-center text-muted py-3 small">ยังไม่มีประวัติการบันทึกน้ำหนัก</td></tr>';
            return;
        }
        tbody.innerHTML = logs.map(function (l) {
            var noteHtml = l.notes ? ('<div class="text-muted" style="font-size:0.68rem;">' + escHtml(l.notes) + '</div>') : '';
            return '' +
                '<tr>' +
                '  <td class="small fw-semibold text-nowrap">' + escHtml(l.logged_date) + '</td>' +
                '  <td><a href="#" class="text-decoration-none fw-semibold" onclick="event.preventDefault(); FitnessStudio.jumpToExercise(\'' + escHtml(l.exercise_id) + '\')">' + escHtml(l.exercise_name) + '</a>' + noteHtml + '</td>' +
                '  <td class="text-center text-nowrap"><span class="badge rounded-pill bg-primary bg-opacity-10 text-primary">' + (l.weight_kg > 0 ? (escHtml(l.weight_kg) + ' kg') : 'BW') + ' × ' + escHtml(l.reps) + ' (' + escHtml(l.sets_count) + 's)</span></td>' +
                '  <td class="text-center small text-muted text-nowrap">' + (l.est_1rm > 0 ? (escHtml(l.est_1rm) + ' kg') : '-') + '</td>' +
                '  <td class="text-end"><button type="button" class="btn btn-xs btn-outline-danger rounded-pill" onclick="FitnessStudio.deleteLog(' + Number(l.id) + ')"><i class="bi bi-trash"></i></button></td>' +
                '</tr>';
        }).join('');
    }

    async function deleteLog(id) {
        if (!confirm('ลบรายการบันทึกนี้ใช่หรือไม่?')) return;
        try {
            var resp = await fetch('/api_fitness/delete_log/' + Number(id), {
                method: 'POST',
                headers: { 'X-CSRFToken': window.FIT_CSRF }
            });
            var data = await resp.json().catch(function () { return {}; });
            if (resp.ok && data.status === 'success') {
                window.FIT_MEMORY = data.memory_map || {};
                selectExercise(selectedExercise.id);
                updateAnalyticsUi(data.analytics, data.recent_logs);
            } else {
                alert(data.message || 'ลบรายการไม่สำเร็จ กรุณาลองใหม่');
            }
        } catch (err) {
            alert('การเชื่อมต่อขัดข้อง กรุณาลองใหม่');
        }
    }

    // ==================== Rest Timer with Progress Bar & Web Audio Chime ====================
    function playBeep() {
        try {
            if (navigator.vibrate) navigator.vibrate([120, 60, 120]);
            var ctx = new (window.AudioContext || window.webkitAudioContext)();
            var osc = ctx.createOscillator();
            var gain = ctx.createGain();
            osc.type = 'sine';
            osc.frequency.value = 880;
            gain.gain.setValueAtTime(0.18, ctx.currentTime);
            gain.gain.exponentialRampToValueAtTime(0.001, ctx.currentTime + 0.45);
            osc.connect(gain);
            gain.connect(ctx.destination);
            osc.start();
            osc.stop(ctx.currentTime + 0.45);
        } catch (_) {}
    }

    function updateRestProgress() {
        var bar = document.getElementById('fitRestProgressBar');
        if (!bar) return;
        var pct = restTotalSec > 0 ? Math.max(0, Math.min(100, (restRemainingSec / restTotalSec) * 100)) : 0;
        bar.style.width = pct + '%';
    }

    function startRestTimer(sec) {
        clearInterval(restTimerInterval);
        restTotalSec = Math.max(1, sec);
        restRemainingSec = sec;
        var disp = document.getElementById('fitRestTimerDisplay');
        function tick() {
            var m = Math.floor(Math.max(0, restRemainingSec) / 60);
            var s = Math.max(0, restRemainingSec) % 60;
            if (disp) disp.textContent = m + ':' + (s < 10 ? '0' : '') + s;
            updateRestProgress();
            if (restRemainingSec <= 0) {
                clearInterval(restTimerInterval);
                playBeep();
                if (disp) disp.textContent = 'พร้อมลุยเซตต่อไป!';
                return;
            }
            restRemainingSec--;
        }
        tick();
        restTimerInterval = setInterval(tick, 1000);
    }

    // ==================== Smart Workout Program Builder ====================
    var currentGeneratedPlan = [];

    function generateWorkoutPlan() {
        var goal = document.getElementById('planGoal').value;
        var equip = document.getElementById('planEquip').value;
        var days = parseInt(document.getElementById('planDays').value, 10) || 4;

        var pool = EXERCISES.filter(function (ex) {
            if (equip === 'bodyweight') return ex.equip === 'bodyweight';
            if (equip === 'dumbbell') return ex.equip === 'free_weight' || ex.equip === 'bodyweight';
            return true;
        });

        function pick(muscles, limit) {
            var matched = pool.filter(function (e) { return muscles.indexOf(e.muscle) !== -1; });
            var chosen = matched.slice(0, limit);
            // Smart fallback when limited equipment (e.g. bodyweight) has fewer matching exercises
            if (chosen.length < Math.min(3, limit)) {
                var usedIds = {};
                chosen.forEach(function (x) { usedIds[x.id] = true; });
                for (var i = 0; i < pool.length && chosen.length < Math.min(4, limit); i++) {
                    if (!usedIds[pool[i].id]) {
                        chosen.push(pool[i]);
                        usedIds[pool[i].id] = true;
                    }
                }
            }
            return chosen;
        }

        var repScheme = goal === 'strength' ? '4 เซต × 6-8 ครั้ง' : (goal === 'fat_loss' ? '3 เซต × 12-15 ครั้ง (พัก 45 วิ)' : '3-4 เซต × 10-12 ครั้ง');
        var templates = [];

        if (days === 3) {
            templates = [
                { dayTitle: 'Day 1 • Push & Quads (อก / ไหล่ / ต้นขาหน้า)', items: pick(['chest', 'shoulders', 'legs'], 5) },
                { dayTitle: 'Day 2 • Pull & Glutes (หลัง / แขน / ก้น & สะโพก)', items: pick(['back', 'glutes', 'arms'], 5) },
                { dayTitle: 'Day 3 • Full Body Sculpt & Core (กระชับทั้งตัว & หน้าท้อง)', items: pick(['glutes', 'legs', 'core'], 5) }
            ];
        } else if (days === 4) {
            templates = [
                { dayTitle: 'Day 1 • Upper Body Sculpt (อก / หลัง / ไหล่)', items: pick(['chest', 'back', 'shoulders'], 5) },
                { dayTitle: 'Day 2 • Lower Body & Glute Focus (ปั้นก้น & ต้นขาเรียวกระชับ)', items: pick(['glutes', 'legs'], 5) },
                { dayTitle: 'Day 3 • Back, Arms & Posture (หลังทรงวี / กระชับท้องแขน)', items: pick(['back', 'arms', 'shoulders'], 5) },
                { dayTitle: 'Day 4 • Glutes, Hamstrings & Core 11 (ก้น / ขาหลัง / ร่อง 11)', items: pick(['glutes', 'core'], 5) }
            ];
        } else {
            templates = [
                { dayTitle: 'Day 1 • Glutes & Quads', items: pick(['glutes', 'legs'], 5) },
                { dayTitle: 'Day 2 • Chest & Shoulders', items: pick(['chest', 'shoulders'], 5) },
                { dayTitle: 'Day 3 • Back & Biceps', items: pick(['back', 'arms'], 5) },
                { dayTitle: 'Day 4 • Glutes & Hamstrings', items: pick(['glutes', 'legs'], 4) },
                { dayTitle: 'Day 5 • Core 11 & HIIT Burn', items: pick(['core', 'arms'], 5) }
            ];
        }

        currentGeneratedPlan = templates.map(function (d) {
            return {
                dayTitle: d.dayTitle,
                exercises: d.items.map(function (ex) {
                    return { id: ex.id, name: ex.name, th: ex.th, scheme: repScheme };
                })
            };
        });

        var out = document.getElementById('generatedPlanPreview');
        out.innerHTML = currentGeneratedPlan.map(function (d) {
            var rows = d.exercises.map(function (e) {
                return '<div class="d-flex justify-content-between align-items-center gap-2 py-1 border-bottom small">' +
                    '<a href="#" class="text-decoration-none fw-semibold text-truncate" onclick="event.preventDefault(); FitnessStudio.jumpToExercise(\'' + escHtml(e.id) + '\');"><i class="bi bi-play-circle me-1"></i>' + escHtml(e.name) + ' <span class="text-muted fw-normal">(' + escHtml(e.th) + ')</span></a>' +
                    '<span class="fit-scheme-badge flex-shrink-0">' + escHtml(e.scheme) + '</span>' +
                    '</div>';
            }).join('');
            return '<div class="fit-plan-day-card"><div class="fw-bold text-primary mb-2">' + escHtml(d.dayTitle) + '</div>' + rows + '</div>';
        }).join('');
        document.getElementById('savePlanBar')?.classList.remove('d-none');
    }

    async function saveGeneratedPlan() {
        if (!currentGeneratedPlan.length) return;
        var name = (document.getElementById('planNameInput')?.value || '').trim() || 'โปรแกรมฟิตเนสของฉัน';
        try {
            var resp = await fetch('/api_fitness/save_routine', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json', 'X-CSRFToken': window.FIT_CSRF },
                body: JSON.stringify({
                    routine_name: name,
                    goal_type: document.getElementById('planGoal').value,
                    level_type: 'custom',
                    days_per_week: document.getElementById('planDays').value,
                    equipment_pref: document.getElementById('planEquip').value,
                    plan: currentGeneratedPlan
                })
            });
            var data = await resp.json().catch(function () { return {}; });
            if (resp.ok && data.status === 'success') {
                window.location.hash = 'plan';
                window.location.reload();
            } else {
                alert(data.message || 'บันทึกตารางฝึกไม่สำเร็จ กรุณาลองใหม่');
            }
        } catch (err) {
            alert('การเชื่อมต่อขัดข้อง กรุณาลองใหม่');
        }
    }

    async function deleteSavedRoutine(id) {
        if (!confirm('ลบตารางฝึกนี้ใช่หรือไม่?')) return;
        try {
            var resp = await fetch('/api_fitness/delete_routine/' + Number(id), {
                method: 'POST',
                headers: { 'X-CSRFToken': window.FIT_CSRF }
            });
            var data = await resp.json().catch(function () { return {}; });
            if (resp.ok && data.status === 'success') {
                window.location.hash = 'plan';
                window.location.reload();
            } else {
                alert(data.message || 'ลบตารางฝึกไม่สำเร็จ กรุณาลองใหม่');
            }
        } catch (err) {
            alert('การเชื่อมต่อขัดข้อง กรุณาลองใหม่');
        }
    }

    function switchTab(tabName, btn) {
        document.querySelectorAll('.fit-seg-tab').forEach(function (b) {
            b.classList.toggle('active', b.getAttribute('data-fit-tab') === tabName);
        });
        document.getElementById('fitTabTrain')?.classList.toggle('d-none', tabName !== 'train');
        document.getElementById('fitTabPlan')?.classList.toggle('d-none', tabName !== 'plan');
        document.getElementById('fitTabStats')?.classList.toggle('d-none', tabName !== 'stats');
        if (btn) btn.classList.add('active');
    }

    function jumpToExercise(exId) {
        var target = EXERCISES.find(function (x) { return x.id === exId; });
        if (target && quickMuscleFilter !== 'all' && target.muscle !== quickMuscleFilter) {
            quickMuscleFilter = 'all';
            document.querySelectorAll('#fitQuickMuscleStrip .fit-quick-chip').forEach(function (c, i) {
                c.classList.toggle('active', i === 0);
            });
        }
        selectExercise(exId);
        switchTab('train');
        var modalEl = document.getElementById('exercisePickerModal');
        if (modalEl && typeof bootstrap !== 'undefined') {
            var inst = bootstrap.Modal.getInstance(modalEl);
            if (inst) inst.hide();
        }
        window.scrollTo({ top: 0, behavior: 'smooth' });
    }

    window.FitnessStudio = {
        selectExercise: selectExercise,
        jumpToExercise: jumpToExercise,
        switchTab: switchTab,
        stepExercise: function (delta) {
            var pool = getQuickPool();
            var idx = pool.findIndex(function (e) { return selectedExercise && e.id === selectedExercise.id; });
            var nextIdx = (idx < 0) ? 0 : (idx + delta + pool.length) % pool.length;
            selectExercise(pool[nextIdx].id);
        },
        quickMuscle: function (m, btn) {
            quickMuscleFilter = m;
            if (btn && btn.parentElement) {
                btn.parentElement.querySelectorAll('.fit-quick-chip').forEach(function (b) { b.classList.remove('active'); });
                btn.classList.add('active');
            }
            var pool = getQuickPool();
            if (pool.length && (!selectedExercise || (m !== 'all' && selectedExercise.muscle !== m))) {
                selectExercise(pool[0].id);
            }
        },
        setStageMode: function (mode, btn) {
            stageMode = mode;
            var stage = document.getElementById('fitAvatarStage');
            if (stage) stage.classList.toggle('mode-photo', mode === 'photo');
            document.querySelectorAll('.fit-mode-btn').forEach(function (b) {
                b.classList.toggle('active', b.getAttribute('data-stage-mode') === mode);
            });
            if (btn) btn.classList.add('active');
        },
        setOutfit: function (theme, btn) {
            activeOutfit = OUTFITS[theme] ? theme : 'rose';
            if (btn && btn.parentElement) {
                btn.parentElement.querySelectorAll('.fit-swatch-btn').forEach(function (b) { b.classList.remove('active'); });
                btn.classList.add('active');
            }
        },
        togglePause: function () {
            isPaused = !isPaused;
            var btn = document.getElementById('fitPauseBtn');
            if (btn) btn.innerHTML = isPaused ? '<i class="bi bi-play-fill"></i>' : '<i class="bi bi-pause-fill"></i>';
        },
        nudgeInput: function (id, delta, min, max) {
            var el = document.getElementById(id);
            if (!el) return;
            var cur = parseFloat(el.value || '0') || 0;
            var next = Math.max(min, Math.min(max, Math.round((cur + delta) * 100) / 100));
            el.value = next;
            updateLive1RmPreview();
        },
        applySuggestedWeight: function (w, reps) {
            var wEl = document.getElementById('logWeightKg');
            var rEl = document.getElementById('logReps');
            if (wEl) wEl.value = w;
            if (rEl && reps) rEl.value = reps;
            updateLive1RmPreview();
        },
        setEquipFilter: function (eq, btn) {
            activeFilterEquip = eq;
            btn.parentElement.querySelectorAll('.dt-filter-pill').forEach(function (b) { b.classList.remove('active'); });
            btn.classList.add('active');
            renderExerciseList();
        },
        setMuscleFilter: function (m, btn) {
            activeFilterMuscle = m;
            btn.parentElement.querySelectorAll('.dt-filter-pill').forEach(function (b) { b.classList.remove('active'); });
            btn.classList.add('active');
            renderExerciseList();
        },
        filterSearch: renderExerciseList,
        setSpeed: function (spd, btn) {
            animSpeed = spd;
            document.querySelectorAll('.fit-speed-btn').forEach(function (b) {
                if (b.id !== 'fitPauseBtn') b.classList.remove('active');
            });
            if (btn) btn.classList.add('active');
        },
        submitSetLog: submitSetLog,
        deleteLog: deleteLog,
        startRestTimer: startRestTimer,
        addRestTime: function (sec) {
            if (restRemainingSec <= 0) {
                startRestTimer(sec);
            } else {
                restRemainingSec += sec;
                restTotalSec = Math.max(restTotalSec, restRemainingSec);
                var disp = document.getElementById('fitRestTimerDisplay');
                if (disp) {
                    var m = Math.floor(restRemainingSec / 60);
                    var s = restRemainingSec % 60;
                    disp.textContent = m + ':' + (s < 10 ? '0' : '') + s;
                }
                updateRestProgress();
            }
        },
        stopRestTimer: function () {
            clearInterval(restTimerInterval);
            restRemainingSec = 0;
            var disp = document.getElementById('fitRestTimerDisplay');
            if (disp) disp.textContent = '0:00';
            updateRestProgress();
        },
        generateWorkoutPlan: generateWorkoutPlan,
        saveGeneratedPlan: saveGeneratedPlan,
        deleteSavedRoutine: deleteSavedRoutine,
        updateLive1RmPreview: updateLive1RmPreview
    };

    document.addEventListener('DOMContentLoaded', function () {
        selectExercise(EXERCISES[0].id);
        renderMuscleBalance((window.FIT_ANALYTICS || {}).muscle_sets);
        renderRecentLogs(window.FIT_RECENT_LOGS || []);
        var h = (window.location.hash || '').replace('#', '');
        if (h === 'plan' || h === 'stats') {
            switchTab(h);
        }
        requestAnimationFrame(renderFemaleScene);
    });
})();
