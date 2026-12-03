/* Dream Team 2027 — Interactive Animated Onboarding Tour */
(function () {
    'use strict';

    var STORAGE_KEY = 'dt_onboarding_v1';
    var currentStep = 0;
    var modalInstance = null;

    var STEPS = [
        {
            pill: 'Step 1 / 6 • Welcome',
            title: 'ยินดีต้อนรับสู่ Dream Team 2027',
            desc: 'แพลตฟอร์มติดตามความสม่ำเสมอการออกกำลังกายและสุขภาพของทีม สะสมวันออกกำลังกายให้ถึงเป้าหมาย 80% ตลอดปี!',
            tip: 'ดูอันดับคะแนนความสม่ำเสมอ ภาพรวมทีม และสตอรี่ของเพื่อนๆ ได้ที่หน้า Dashboard',
            scene: function () {
                return '' +
                    '<div class="dt-scene-welcome">' +
                    '  <span class="dt-pulse-ring"></span>' +
                    '  <span class="dt-pulse-ring r2"></span>' +
                    '  <div class="dt-trophy-core"><i class="bi bi-trophy-fill"></i></div>' +
                    '  <div class="dt-goal-chip"><i class="bi bi-check-circle-fill me-1"></i>Goal 80%</div>' +
                    '</div>';
            },
            ctaLabel: null,
            ctaHref: null
        },
        {
            pill: 'Step 2 / 6 • Smart AI OCR',
            title: 'ส่งผลออกกำลังกายง่ายๆ ในไม่กี่วินาที',
            desc: 'แค่อัปโหลดภาพจากนาฬิกาหรือแอปออกกำลังกาย ระบบ AI จะสแกนอ่านค่าเวลาและระยะทางให้อัตโนมัติ (เลือกได้หลายรูปพร้อมกัน)',
            tip: 'ออกกำลังกายอย่างน้อย 30 นาที/วัน และสามารถส่งย้อนหลังได้ตามกติกาของทีม',
            scene: function () {
                return '' +
                    '<div class="dt-scan-card">' +
                    '  <div class="dt-scan-beam"></div>' +
                    '  <div class="d-flex align-items-center gap-2 mb-2">' +
                    '    <span class="badge rounded-pill bg-primary bg-opacity-10 text-primary"><i class="bi bi-cpu me-1"></i>AI Scan</span>' +
                    '    <span class="small text-muted fw-semibold">กำลังอ่านค่า...</span>' +
                    '  </div>' +
                    '  <div class="d-flex flex-wrap gap-2 mt-2">' +
                    '    <span class="dt-scan-pill bg-success bg-opacity-10 text-success"><i class="bi bi-stopwatch-fill"></i> 42.5 นาที</span>' +
                    '    <span class="dt-scan-pill bg-info bg-opacity-10 text-info"><i class="bi bi-signpost-2-fill"></i> 5.2 km</span>' +
                    '  </div>' +
                    '</div>';
            },
            ctaLabel: 'ลองส่งผลออกกำลังกาย',
            ctaHref: '/workout_input'
        },
        {
            pill: 'Step 3 / 6 • Personal Analytics',
            title: 'ติดตามสถิติส่วนตัวและกราฟสุขภาพ',
            desc: 'ดู Heatmap ความสม่ำเสมอ 365 วัน สถิติรายเดือน และเปรียบเทียบแนวโน้มน้ำหนัก/ไขมัน กับเวลาออกกำลังกายได้ในหน้าเดียว',
            tip: 'เช็กข้อมูลส่วนตัวได้ที่เมนู "ข้อมูลของฉัน" และบันทึกผลสุขภาพที่เมนู "Health"',
            scene: function () {
                return '' +
                    '<div class="dt-chart-box">' +
                    '  <div class="dt-chart-bar" style="height: 46%; animation-delay: 0s;"></div>' +
                    '  <div class="dt-chart-bar" style="height: 68%; animation-delay: 0.15s;"></div>' +
                    '  <div class="dt-chart-bar" style="height: 58%; animation-delay: 0.3s;"></div>' +
                    '  <div class="dt-chart-bar" style="height: 85%; animation-delay: 0.45s;"></div>' +
                    '  <div class="dt-chart-bar" style="height: 98%; animation-delay: 0.6s;"></div>' +
                    '  <div class="dt-heart-badge"><i class="bi bi-heart-pulse-fill"></i></div>' +
                    '</div>';
            },
            ctaLabel: 'ดูข้อมูลของฉัน',
            ctaHref: '/mydata_view'
        },
        {
            pill: 'Step 4 / 6 • Community & Podium',
            title: 'แข่งขันสร้างวินัย และส่งกำลังใจให้เพื่อน',
            desc: 'ดูอันดับความสม่ำเสมอแบบ Real-time กด High Five! ให้เพื่อนในตาราง หรือแชร์ Story ประจำวันร่วมกับทีม',
            tip: 'แตะที่โปรไฟล์หรือรูปการ์ดอันดับเพื่อดูรายละเอียดและกดส่งกำลังใจได้ทันที',
            scene: function () {
                return '' +
                    '<div class="dt-podium-wrap">' +
                    '  <span class="dt-float-heart" style="left: -16px; bottom: 52px;"><i class="bi bi-heart-fill"></i></span>' +
                    '  <span class="dt-float-heart" style="right: -14px; bottom: 64px; animation-delay: 0.9s;"><i class="bi bi-heart-fill"></i></span>' +
                    '  <div class="dt-podium-col p2"><span>2nd</span></div>' +
                    '  <div class="dt-podium-col p1"><i class="bi bi-award-fill fs-5 mb-1"></i><span>1st</span></div>' +
                    '  <div class="dt-podium-col p3"><span>3rd</span></div>' +
                    '</div>';
            },
            ctaLabel: 'ไปหน้า Dashboard',
            ctaHref: '/dashboard'
        },
        {
            pill: 'Step 5 / 6 • Fitness & Face Studio',
            title: 'ใหม่! โค้ชฟิตเนส & วิดีโอ Face Transformation',
            desc: 'ดูหุ่นอนิเมชันสอนท่าออกกำลังกายพร้อมจำน้ำหนักที่เคยเล่น และถ่ายภาพใบหน้าทุกวันเพื่อสร้างวิดีโอเปรียบเทียบพร้อมโลโก้ Dream Team!',
            tip: 'เข้าใช้งานได้จากเมนู Health ▾ ด้านบน หรือเมนูบัญชีบนมือถือ (ฟิตเนสโค้ช / Face Studio)',
            scene: function () {
                return '' +
                    '<div class="dt-scan-card">' +
                    '  <div class="dt-scan-beam"></div>' +
                    '  <div class="d-flex align-items-center justify-content-between mb-2">' +
                    '    <span class="badge rounded-pill bg-danger bg-opacity-10 text-danger"><i class="bi bi-lightning-charge-fill me-1"></i>Fitness Coach</span>' +
                    '    <span class="badge rounded-pill bg-primary bg-opacity-10 text-primary"><i class="bi bi-camera-reels-fill me-1"></i>Face AI</span>' +
                    '  </div>' +
                    '  <div class="d-flex flex-wrap gap-2 mt-2">' +
                    '    <span class="dt-scan-pill bg-success bg-opacity-10 text-success">PR 45 kg × 12</span>' +
                    '    <span class="dt-scan-pill bg-info bg-opacity-10 text-info">Day 30 Video</span>' +
                    '  </div>' +
                    '</div>';
            },
            ctaLabel: 'เปิด Fitness Studio',
            ctaHref: '/fitness'
        },
        {
            pill: 'Step 6 / 6 • Ready to Go',
            title: 'เปิดแจ้งเตือน & ใช้งานแบบแอปมือถือ',
            desc: 'เปิดแจ้งเตือน Push เพื่อไม่พลาดสถานะอนุมัติและภารกิจทีม พร้อมติดตั้งเป็นแอปบนหน้าจอหลักได้ทั้ง iOS และ Android',
            tip: 'คุณสามารถเปิดดูคู่มือแนะนำนี้ซ้ำได้ทุกเมื่อจากเมนูด้านล่างของหน้าเว็บ หรือเมนูบัญชีบนมือถือ',
            scene: function () {
                return '' +
                    '<div class="dt-scene-welcome">' +
                    '  <span class="dt-pulse-ring" style="border-color: rgba(16, 185, 129, 0.35);"></span>' +
                    '  <div class="dt-bell-core"><i class="bi bi-bell-fill"></i></div>' +
                    '</div>';
            },
            ctaLabel: null,
            ctaHref: null
        }
    ];

    function renderStep(index) {
        currentStep = Math.max(0, Math.min(STEPS.length - 1, index));
        var step = STEPS[currentStep];
        var modal = document.getElementById('dtOnboardingModal');
        if (!modal) return;

        var progress = modal.querySelector('.dt-ob-progress-fill');
        if (progress) {
            progress.style.width = (((currentStep + 1) / STEPS.length) * 100) + '%';
        }

        var stage = modal.querySelector('#dtObStage');
        if (stage) {
            stage.innerHTML = '<div class="dt-ob-scene">' + step.scene() + '</div>';
        }

        var body = modal.querySelector('#dtObBody');
        if (body) {
            var ctaHtml = step.ctaHref
                ? '<a href="' + step.ctaHref + '" class="btn btn-sm btn-outline-primary rounded-pill px-3 fw-semibold mt-2 d-inline-flex align-items-center gap-1" onclick="DTOnboarding.close(true)"><i class="bi bi-arrow-right-circle"></i><span>' + step.ctaLabel + '</span></a>'
                : '';

            body.innerHTML = '' +
                '<div class="dt-ob-content">' +
                '  <div class="dt-ob-step-pill">' + step.pill + '</div>' +
                '  <h5 class="dt-ob-title">' + step.title + '</h5>' +
                '  <p class="dt-ob-desc">' + step.desc + '</p>' +
                '  <div class="dt-ob-tip">' +
                '    <i class="bi bi-lightbulb-fill text-warning flex-shrink-0 mt-1"></i>' +
                '    <span>' + step.tip + '</span>' +
                '  </div>' +
                ctaHtml +
                '</div>';
        }

        var dotsEl = modal.querySelector('#dtObDots');
        if (dotsEl) {
            dotsEl.innerHTML = STEPS.map(function (_, i) {
                return '<button type="button" class="dt-ob-dot' + (i === currentStep ? ' active' : '') + '" aria-label="Step ' + (i + 1) + '" onclick="DTOnboarding.goTo(' + i + ')"></button>';
            }).join('');
        }

        var prevBtn = modal.querySelector('#dtObPrevBtn');
        var nextBtn = modal.querySelector('#dtObNextBtn');
        if (prevBtn) prevBtn.disabled = currentStep === 0;
        if (nextBtn) {
            var isLast = currentStep === STEPS.length - 1;
            nextBtn.innerHTML = isLast
                ? '<i class="bi bi-check-lg me-1"></i>เริ่มใช้งานเลย'
                : 'ถัดไป <i class="bi bi-arrow-right ms-1"></i>';
        }
    }

    function open(startIndex) {
        var modal = document.getElementById('dtOnboardingModal');
        if (!modal || !window.bootstrap) return;
        renderStep(typeof startIndex === 'number' ? startIndex : 0);
        modalInstance = window.bootstrap.Modal.getOrCreateInstance(modal);
        modalInstance.show();
    }

    function close(markDone) {
        if (markDone !== false) {
            try { localStorage.setItem(STORAGE_KEY, 'done'); } catch (_) {}
        }
        var modal = document.getElementById('dtOnboardingModal');
        if (modal && window.bootstrap) {
            var inst = window.bootstrap.Modal.getInstance(modal);
            if (inst) inst.hide();
        }
    }

    function next() {
        if (currentStep >= STEPS.length - 1) {
            close(true);
        } else {
            renderStep(currentStep + 1);
        }
    }

    function prev() {
        if (currentStep > 0) {
            renderStep(currentStep - 1);
        }
    }

    window.DTOnboarding = {
        open: open,
        close: close,
        next: next,
        prev: prev,
        goTo: renderStep
    };

    document.addEventListener('DOMContentLoaded', function () {
        var modal = document.getElementById('dtOnboardingModal');
        if (!modal) return;

        modal.addEventListener('hidden.bs.modal', function () {
            try { localStorage.setItem(STORAGE_KEY, 'done'); } catch (_) {}
        });

        // Keyboard navigation when modal is open
        document.addEventListener('keydown', function (e) {
            if (!modal.classList.contains('show')) return;
            if (e.key === 'ArrowRight') next();
            else if (e.key === 'ArrowLeft') prev();
        });

        // Touch swipe support on stage/body
        var touchStartX = 0;
        modal.addEventListener('touchstart', function (e) {
            touchStartX = e.changedTouches[0].screenX;
        }, { passive: true });
        modal.addEventListener('touchend', function (e) {
            var diff = e.changedTouches[0].screenX - touchStartX;
            if (Math.abs(diff) > 48) {
                if (diff < 0) next();
                else prev();
            }
        }, { passive: true });

        // Auto-show once on first visit
        try {
            if (localStorage.getItem(STORAGE_KEY) !== 'done') {
                setTimeout(function () {
                    if (!document.querySelector('.modal.show')) {
                        open(0);
                    }
                }, 900);
            }
        } catch (_) {}
    });
})();
