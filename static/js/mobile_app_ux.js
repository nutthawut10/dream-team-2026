/**
 * Dream Team 2026 — Native Mobile App UX, Compact Bento Tables & Sleek Charts Engine
 * 1. Top thin route transition bar on mobile navigation
 * 2. Native Account Bottom Sheet with touch swipe-down to dismiss
 * 3. Compact 2-Column Bento Card-View for Bootstrap Tables + Card/Table View Switcher
 * 4. Auto 2-Column Bento Cards for multi-column HTML tables + sticky matrix scroll hints
 * 5. Chart.js Modern Application Styling & Mobile Optimizer
 */
(function () {
    'use strict';

    var sheetEl = null;
    var backdropEl = null;
    var navBarEl = null;
    var navFillEl = null;
    var navTimer = null;
    var lastViewportWidth = window.innerWidth;

    var HEADER_LABELS = /^(สมาชิก|member|date|วันที่|ชื่อ)/i;
    var WIDE_LABELS = /^(หมายเหตุ|comment|action|จัดการ|actions|รายละเอียด)/i;

    function isMobileView() {
        return window.innerWidth <= 991.98;
    }

    function isPhoneView() {
        return window.innerWidth <= 767.98;
    }

    /* ---------- 1. Top Native Route Progress Bar ---------- */
    function startNavBar() {
        if (!navBarEl || !navFillEl) return;
        clearTimeout(navTimer);
        navBarEl.classList.add('active');
        navFillEl.style.width = '22%';
        navTimer = setTimeout(function () {
            navFillEl.style.width = '76%';
        }, 120);
    }

    function resetNavBar() {
        if (!navBarEl || !navFillEl) return;
        clearTimeout(navTimer);
        navBarEl.classList.remove('active');
        navFillEl.style.width = '0%';
    }

    function initRouteProgress() {
        navBarEl = document.getElementById('dtMobileNavBar');
        navFillEl = navBarEl ? navBarEl.querySelector('.dt-nav-bar-fill') : null;
        if (!navBarEl) return;

        document.addEventListener('click', function (e) {
            var link = e.target && e.target.closest ? e.target.closest('a[href]') : null;
            if (!link) return;
            var href = link.getAttribute('href') || '';
            if (
                !href ||
                href.charAt(0) === '#' ||
                href.indexOf('javascript:') === 0 ||
                link.target === '_blank' ||
                link.hasAttribute('download') ||
                link.getAttribute('data-bs-toggle') ||
                e.metaKey || e.ctrlKey || e.shiftKey || e.altKey
            ) {
                return;
            }
            if (link.origin && link.origin !== window.location.origin) return;
            startNavBar();
        }, true);

        window.addEventListener('pageshow', resetNavBar);
        window.addEventListener('load', resetNavBar);
    }

    /* ---------- 2. Native Mobile Account Bottom Sheet ---------- */
    function syncAccountSheetState() {
        var isDark = Boolean(document.body && document.body.classList.contains('dark-mode'));
        var themeIcon = document.getElementById('sheetThemeIcon');
        var themeSub = document.getElementById('sheetThemeSub');
        if (themeIcon) {
            themeIcon.className = isDark ? 'bi bi-sun-fill' : 'bi bi-moon-stars-fill';
        }
        if (themeSub) {
            themeSub.textContent = isDark ? 'กำลังใช้โหมดมืด' : 'กำลังใช้โหมดสว่าง';
        }

        var pushSub = document.getElementById('sheetPushSub');
        if (pushSub && 'Notification' in window) {
            if (Notification.permission === 'granted') {
                pushSub.textContent = 'เปิดใช้งานแล้ว';
            } else if (Notification.permission === 'denied') {
                pushSub.textContent = 'ถูกปิดกั้นในเบราว์เซอร์';
            } else {
                pushSub.textContent = 'แตะเพื่อเปิดรับแจ้งเตือน';
            }
        }
    }

    window.openMobileAccountSheet = function () {
        if (window.closeMobileHealthSheet) window.closeMobileHealthSheet();
        if (!sheetEl || !backdropEl) return;
        syncAccountSheetState();
        sheetEl.style.transform = '';
        backdropEl.classList.add('open');
        sheetEl.classList.add('open');
        sheetEl.setAttribute('aria-hidden', 'false');
        document.body.style.overflow = 'hidden';
    };

    window.closeMobileAccountSheet = function () {
        if (!sheetEl || !backdropEl) return;
        sheetEl.classList.remove('dragging');
        sheetEl.style.transform = '';
        backdropEl.classList.remove('open');
        sheetEl.classList.remove('open');
        sheetEl.setAttribute('aria-hidden', 'true');
        if (!document.querySelector('.modal.show') && !document.querySelector('#dtMobileHealthSheet.open')) {
            document.body.style.overflow = '';
        }
    };

    window.toggleThemeFromSheet = function () {
        var btn = document.getElementById('floatingDarkModeBtn');
        if (btn) {
            btn.click();
        }
        setTimeout(syncAccountSheetState, 40);
    };

    function initAccountSheetSwipe() {
        sheetEl = document.getElementById('dtMobileAccountSheet');
        backdropEl = document.getElementById('dtMobileAccountBackdrop');
        if (!sheetEl || !backdropEl) return;

        backdropEl.addEventListener('click', window.closeMobileAccountSheet);

        var startY = 0;
        var currentY = 0;
        var dragging = false;

        sheetEl.addEventListener('touchstart', function (e) {
            if (!e.touches || e.touches.length !== 1) return;
            if (sheetEl.scrollTop > 0) return;
            startY = e.touches[0].clientY;
            currentY = startY;
            dragging = true;
            sheetEl.classList.add('dragging');
        }, { passive: true });

        sheetEl.addEventListener('touchmove', function (e) {
            if (!dragging || !e.touches || e.touches.length !== 1) return;
            currentY = e.touches[0].clientY;
            var delta = currentY - startY;
            if (delta > 0) {
                sheetEl.style.transform = 'translateY(' + delta + 'px)';
            }
        }, { passive: true });

        sheetEl.addEventListener('touchend', function () {
            if (!dragging) return;
            dragging = false;
            sheetEl.classList.remove('dragging');
            var delta = currentY - startY;
            if (delta > 85) {
                window.closeMobileAccountSheet();
            } else {
                sheetEl.style.transform = '';
            }
        }, { passive: true });

        document.addEventListener('keydown', function (e) {
            if (e.key === 'Escape' && sheetEl.classList.contains('open')) {
                window.closeMobileAccountSheet();
            }
        });

        window.addEventListener('dt:theme-change', syncAccountSheetState);
    }

    /* ---------- 3. Bootstrap Table Compact 2-Column Bento CardView & Switcher ---------- */
    function decorateCardViewRows(btWrapper) {
        if (!btWrapper || !btWrapper.querySelectorAll) return;
        var cardBlocks = btWrapper.querySelectorAll('.card-views');
        cardBlocks.forEach(function (block) {
            var hasHeader = false;
            var views = block.querySelectorAll('.card-view');
            views.forEach(function (cv) {
                cv.classList.remove('dt-cv-empty', 'dt-cv-header', 'dt-cv-wide');
                var titleEl = cv.querySelector('.card-view-title');
                var valEl = cv.querySelector('.card-view-value');
                var label = titleEl ? (titleEl.textContent || '').trim() : '';
                var valText = valEl ? (valEl.textContent || '').trim() : '';
                var hasMediaOrBtn = valEl && valEl.querySelector && valEl.querySelector('img, button, a.btn, input, select');

                if (!hasMediaOrBtn && (valText === '' || valText === '-' || valText === '--')) {
                    cv.classList.add('dt-cv-empty');
                    return;
                }

                if (!hasHeader && HEADER_LABELS.test(label)) {
                    cv.classList.add('dt-cv-header');
                    hasHeader = true;
                    return;
                }

                if (WIDE_LABELS.test(label) || valText.length > 26) {
                    cv.classList.add('dt-cv-wide');
                }
            });
        });
    }

    function ensureBtViewToggle($tbl, btWrapper, isCardNow) {
        if (!btWrapper || !btWrapper.querySelector) return;
        var toolbar = btWrapper.querySelector('.fixed-table-toolbar');
        if (!toolbar) return;

        var pill = toolbar.querySelector('.dt-bt-view-pill');
        if (!isPhoneView()) {
            if (pill) pill.remove();
            return;
        }

        if (!pill) {
            pill = document.createElement('div');
            pill.className = 'dt-bt-view-pill';
            pill.innerHTML =
                '<button type="button" data-mode="card" title="มุมมองการ์ดกระชับ"><i class="bi bi-grid-1x2-fill"></i><span>การ์ด</span></button>' +
                '<button type="button" data-mode="table" title="มุมมองตารางย่อ"><i class="bi bi-table"></i><span>ตาราง</span></button>';
            toolbar.appendChild(pill);

            pill.addEventListener('click', function (e) {
                var btn = e.target && e.target.closest ? e.target.closest('button[data-mode]') : null;
                if (!btn) return;
                var mode = btn.getAttribute('data-mode');
                $tbl.attr('data-user-view-mode', mode);
                syncBootstrapTableCardView();
            });
        }

        pill.querySelectorAll('button[data-mode]').forEach(function (b) {
            var active = (b.getAttribute('data-mode') === (isCardNow ? 'card' : 'table'));
            b.classList.toggle('active', active);
        });
    }

    function syncBootstrapTableCardView() {
        if (typeof window.jQuery === 'undefined' || !window.jQuery.fn || !window.jQuery.fn.bootstrapTable) {
            return;
        }
        var phone = isPhoneView();
        window.jQuery('table[data-toggle="table"]').each(function () {
            var $tbl = window.jQuery(this);
            try {
                var opts = $tbl.bootstrapTable('getOptions');
                if (!opts || typeof opts !== 'object') return;

                var userPref = $tbl.attr('data-user-view-mode');
                var wantCard = phone ? (userPref ? userPref === 'card' : true) : false;

                if (Boolean(opts.cardView) !== wantCard) {
                    $tbl.bootstrapTable('toggleView');
                }

                var btWrapper = ($tbl[0] && $tbl[0].closest) ? $tbl[0].closest('.bootstrap-table') : null;
                if (btWrapper) {
                    btWrapper.classList.toggle('dt-bt-cardview', wantCard);
                    if (wantCard) {
                        decorateCardViewRows(btWrapper);
                    }
                    ensureBtViewToggle($tbl, btWrapper, wantCard);
                }

                if ($tbl.attr('data-dt-bound') !== '1') {
                    $tbl.attr('data-dt-bound', '1');
                    $tbl.on('post-body.bs.table page-change.bs.table search.bs.table sort.bs.table', function () {
                        var wrap = ($tbl[0] && $tbl[0].closest) ? $tbl[0].closest('.bootstrap-table') : null;
                        var curOpts = $tbl.bootstrapTable('getOptions');
                        var cardActive = Boolean(curOpts && curOpts.cardView);
                        if (wrap) {
                            wrap.classList.toggle('dt-bt-cardview', cardActive);
                            if (cardActive) decorateCardViewRows(wrap);
                        }
                    });
                }
            } catch (e) {
                // Table may still be initializing
            }
        });
    }

    /* ---------- 4. Standard Multi-Column HTML Tables -> Compact Bento Cards ---------- */
    function enhanceStandardTables() {
        if (!document.querySelectorAll) return;
        var tables = document.querySelectorAll('.table-responsive > table:not([data-toggle="table"])');
        tables.forEach(function (tbl) {
            if (
                tbl.closest('.bootstrap-table') ||
                tbl.closest('.d-none.d-lg-block') ||
                tbl.classList.contains('dt-matrix-table') ||
                tbl.classList.contains('quick-table') ||
                tbl.classList.contains('report-table')
            ) {
                return;
            }

            var ths = tbl.querySelectorAll('thead th');
            if (ths.length < 4 || ths.length > 10) return;

            var labels = Array.prototype.map.call(ths, function (th) {
                return (th.textContent || '').trim();
            });

            tbl.classList.add('dt-mobile-bento-table');

            var rows = tbl.querySelectorAll('tbody tr');
            rows.forEach(function (tr) {
                var cells = tr.querySelectorAll('td, th');
                if (cells.length !== labels.length) return;
                cells.forEach(function (td, idx) {
                    var lbl = labels[idx] || '';
                    td.setAttribute('data-label', lbl);
                    var txt = (td.textContent || '').trim();
                    var hasInteractive = td.querySelector && td.querySelector('button, a, img, input, select, form');
                    if (idx === 0) {
                        td.classList.add('dt-td-primary');
                    } else if (WIDE_LABELS.test(lbl) || idx === cells.length - 1 && hasInteractive) {
                        td.classList.add('dt-td-actions');
                    } else if (!hasInteractive && (txt === '' || txt === '-' || txt === '--')) {
                        td.classList.add('dt-td-empty');
                    }
                });
            });
        });

        // Scroll hint for remaining wide matrix tables
        var wrappers = document.querySelectorAll('.table-responsive, .dt-matrix-wrap');
        wrappers.forEach(function (wrap) {
            if (wrap.querySelector('.bootstrap-table') || wrap.closest('.bootstrap-table') || wrap.querySelector('.dt-mobile-bento-table')) return;
            var existingHint = wrap.previousElementSibling;
            var hasHint = existingHint && existingHint.classList.contains('dt-table-scroll-hint');

            if (!isMobileView()) {
                if (hasHint) existingHint.remove();
                return;
            }

            var isOverflowing = wrap.scrollWidth > wrap.clientWidth + 14;
            if (isOverflowing && !hasHint && wrap.dataset.scrollHintDismissed !== '1') {
                var hint = document.createElement('div');
                hint.className = 'dt-table-scroll-hint';
                hint.innerHTML = '<i class="bi bi-arrow-left-right"></i><span>เลื่อนซ้าย-ขวาเพื่อดูรายเดือนครบทุกช่อง</span>';
                wrap.parentNode.insertBefore(hint, wrap);

                wrap.addEventListener('scroll', function onFirstScroll() {
                    if (wrap.scrollLeft > 16) {
                        wrap.dataset.scrollHintDismissed = '1';
                        if (hint && hint.parentNode) hint.remove();
                        wrap.removeEventListener('scroll', onFirstScroll);
                    }
                }, { passive: true });
            } else if (!isOverflowing && hasHint) {
                existingHint.remove();
            }
        });
    }

    /* ---------- 5. Chart.js Modern Application Styling & Mobile Optimizer ---------- */
    function optimizeChartsForMobile() {
        if (typeof window.Chart === 'undefined' || !window.Chart.instances) return;
        var phone = isPhoneView();
        var narrow = window.innerWidth <= 380;

        var instances = Array.isArray(window.Chart.instances)
            ? window.Chart.instances
            : Object.keys(window.Chart.instances).map(function (k) { return window.Chart.instances[k]; });

        instances.forEach(function (inst) {
            if (!inst || !inst.options) return;
            try {
                var chartType = (inst.config && inst.config.type) ? String(inst.config.type).toLowerCase() : '';
                var isRadial = (chartType === 'pie' || chartType === 'doughnut' || chartType === 'polararea' || chartType === 'radar');

                // Sleek dataset aesthetics (rounded bars, smooth lines)
                if (inst.data && Array.isArray(inst.data.datasets)) {
                    inst.data.datasets.forEach(function (ds) {
                        var dsType = String(ds.type || chartType).toLowerCase();
                        if (dsType === 'bar') {
                            if (ds.borderRadius === undefined || ds.borderRadius > 6) {
                                ds.borderRadius = phone ? 6 : 8;
                            }
                            ds.maxBarThickness = phone ? 28 : 44;
                        } else if (dsType === 'line') {
                            if (ds.tension === undefined) ds.tension = 0.36;
                            ds.borderWidth = phone ? 2.2 : 2.6;
                            if (ds.pointRadius === undefined || ds.pointRadius > 3) {
                                ds.pointRadius = phone ? 2.5 : 3.5;
                            }
                            ds.pointHoverRadius = 5;
                        }
                    });
                }

                // Touch-friendly tooltip & interaction
                if (!inst.options.interaction) inst.options.interaction = {};
                if (!isRadial) {
                    inst.options.interaction.mode = 'index';
                    inst.options.interaction.intersect = false;
                }

                if (!inst.options.plugins) inst.options.plugins = {};
                if (!inst.options.plugins.tooltip) inst.options.plugins.tooltip = {};
                inst.options.plugins.tooltip.cornerRadius = 12;
                inst.options.plugins.tooltip.padding = phone ? 8 : 11;
                inst.options.plugins.tooltip.backgroundColor = 'rgba(15, 23, 42, 0.92)';
                inst.options.plugins.tooltip.titleColor = '#f8fafc';
                inst.options.plugins.tooltip.bodyColor = '#e2e8f0';

                // Compact datalabels badges on mobile so bar numbers never overlap
                if (inst.options.plugins.datalabels && inst.options.plugins.datalabels.display !== false) {
                    inst.options.plugins.datalabels.font = Object.assign(
                        {},
                        inst.options.plugins.datalabels.font || {},
                        { size: narrow ? 8.5 : (phone ? 9.5 : 11), weight: '600' }
                    );
                    inst.options.plugins.datalabels.padding = phone
                        ? { top: 1, bottom: 1, left: 4, right: 4 }
                        : { top: 2, bottom: 2, left: 6, right: 6 };
                }

                // Compact bottom legend with dot style on phones
                if (inst.options.plugins.legend && inst.options.plugins.legend.display !== false) {
                    if (phone) {
                        inst.options.plugins.legend.position = 'bottom';
                    }
                    if (!inst.options.plugins.legend.labels) inst.options.plugins.legend.labels = {};
                    inst.options.plugins.legend.labels.usePointStyle = true;
                    inst.options.plugins.legend.labels.boxWidth = phone ? 7 : 9;
                    inst.options.plugins.legend.labels.padding = phone ? 8 : 14;
                    inst.options.plugins.legend.labels.font = Object.assign(
                        {},
                        inst.options.plugins.legend.labels.font || {},
                        { size: phone ? 10.5 : 12 }
                    );
                }

                // Clean borderless axes, subtle dashed horizontal grid, reclaim Y-title width on phone
                var scales = inst.options.scales;
                if (scales) {
                    Object.keys(scales).forEach(function (sKey) {
                        var sc = scales[sKey];
                        if (!sc || sKey === 'r') return;
                        sc.border = { display: false };
                        if (sKey === 'x') {
                            if (!sc.ticks) sc.ticks = {};
                            sc.ticks.autoSkip = true;
                            sc.ticks.maxTicksLimit = narrow ? 5 : (phone ? 6 : 12);
                            sc.ticks.maxRotation = phone ? 0 : 45;
                            sc.ticks.font = Object.assign({}, sc.ticks.font || {}, { size: narrow ? 9 : (phone ? 10 : 11.5) });
                            if (chartType === 'bar' && sc.grid) {
                                sc.grid.display = false;
                            }
                        } else {
                            if (!sc.ticks) sc.ticks = {};
                            sc.ticks.maxTicksLimit = phone ? 4 : 7;
                            sc.ticks.font = Object.assign({}, sc.ticks.font || {}, { size: narrow ? 9 : (phone ? 9.5 : 11) });
                            if (sc.title) {
                                if (sc._origTitleDisplay === undefined) {
                                    sc._origTitleDisplay = sc.title.display !== false;
                                }
                                sc.title.display = phone ? false : sc._origTitleDisplay;
                            }
                            if (sc.grid && sc.grid.display !== false) {
                                sc.grid.borderDash = [4, 4];
                            }
                        }
                    });

                    if (scales.r && scales.r.pointLabels) {
                        scales.r.pointLabels.font = Object.assign(
                            {},
                            scales.r.pointLabels.font || {},
                            { size: narrow ? 9 : (phone ? 10 : 11) }
                        );
                    }
                }

                inst.update('none');
                inst.resize();
            } catch (e) {
                // Keep individual chart failures isolated
            }
        });
    }

    function runResponsiveSync() {
        syncBootstrapTableCardView();
        enhanceStandardTables();
        optimizeChartsForMobile();
    }

    var resizeTimer = null;
    window.addEventListener('resize', function () {
        if (window.innerWidth === lastViewportWidth) return;
        lastViewportWidth = window.innerWidth;
        clearTimeout(resizeTimer);
        resizeTimer = setTimeout(runResponsiveSync, 200);
    }, { passive: true });

    /* ---------- 6. Native Haptic Feedback & Pull-to-Refresh + Health Sheet Swipe ---------- */
    function triggerHaptic(ms) {
        try {
            if (navigator.vibrate) navigator.vibrate(ms || 8);
        } catch (_) {}
    }

    function initNativeHaptics() {
        document.addEventListener('click', function (e) {
            if (!isMobileView()) return;
            var target = e.target && e.target.closest
                ? e.target.closest('.ios-tab-item, .ios-tab-center-btn, .dt-mobile-account-btn, .dt-mobile-back-btn, .wi-mode-tab, .nut-pill-btn, .dt-sheet-profile-card, .dt-sheet-tile')
                : null;
            if (target) triggerHaptic(8);
        }, { passive: true });
    }

    function initHealthSheetSwipe() {
        var hSheet = document.getElementById('dtMobileHealthSheet');
        if (!hSheet) return;
        var sY = 0, cY = 0, drag = false;
        hSheet.addEventListener('touchstart', function (e) {
            if (!e.touches || e.touches.length !== 1 || hSheet.scrollTop > 0) return;
            sY = e.touches[0].clientY; cY = sY; drag = true;
            hSheet.classList.add('dragging');
        }, { passive: true });
        hSheet.addEventListener('touchmove', function (e) {
            if (!drag || !e.touches || e.touches.length !== 1) return;
            cY = e.touches[0].clientY;
            var d = cY - sY;
            if (d > 0) hSheet.style.transform = 'translateY(' + d + 'px)';
        }, { passive: true });
        hSheet.addEventListener('touchend', function () {
            if (!drag) return;
            drag = false;
            hSheet.classList.remove('dragging');
            if (cY - sY > 80 && window.closeMobileHealthSheet) {
                window.closeMobileHealthSheet();
            } else {
                hSheet.style.transform = '';
            }
        }, { passive: true });
    }

    function initPullToRefresh() {
        var ptr = document.getElementById('dtPtrIndicator');
        if (!ptr) return;
        var txtEl = ptr.querySelector('.dt-ptr-txt');
        var icoEl = ptr.querySelector('.dt-ptr-ico');
        var startY = 0, pullDist = 0, active = false, fired = false;

        document.addEventListener('touchstart', function (e) {
            if (!isMobileView() || fired || !e.touches || e.touches.length !== 1) return;
            if ((window.scrollY || document.documentElement.scrollTop || 0) > 2) return;
            if (document.querySelector('.modal.show, .dt-app-sheet.open')) return;
            startY = e.touches[0].clientY;
            pullDist = 0;
            active = true;
        }, { passive: true });

        document.addEventListener('touchmove', function (e) {
            if (!active || !e.touches || e.touches.length !== 1) return;
            var dy = e.touches[0].clientY - startY;
            if (dy <= 10) {
                ptr.classList.remove('visible', 'ready');
                return;
            }
            pullDist = Math.min(110, dy * 0.52);
            ptr.classList.add('visible');
            ptr.style.transform = 'translateY(' + Math.round(pullDist - 24) + 'px)';
            if (pullDist >= 62) {
                if (!ptr.classList.contains('ready')) triggerHaptic(10);
                ptr.classList.add('ready');
                if (txtEl) txtEl.textContent = 'ปล่อยเพื่อรีเฟรช';
            } else {
                ptr.classList.remove('ready');
                if (txtEl) txtEl.textContent = 'ดึงลงเพื่อรีเฟรช';
            }
        }, { passive: true });

        document.addEventListener('touchend', function () {
            if (!active) return;
            active = false;
            if (pullDist >= 62) {
                fired = true;
                ptr.classList.add('refreshing');
                if (icoEl) icoEl.className = 'bi bi-arrow-clockwise dt-ptr-ico';
                if (txtEl) txtEl.textContent = 'กำลังอัปเดตข้อมูล...';
                ptr.style.transform = 'translateY(10px)';
                setTimeout(function () { window.location.reload(); }, 180);
            } else {
                ptr.classList.remove('visible', 'ready');
                ptr.style.transform = '';
            }
        }, { passive: true });
    }

    /* ---------- 7. Global UX Polish: Quick Jump (Ctrl+K), Form Guard, Offline Pill, Flash Auto-Dismiss ---------- */
    function initFormSubmitGuard() {
        document.addEventListener('submit', function (e) {
            var form = e.target;
            if (!form || form.tagName !== 'FORM') return;
            if (e.defaultPrevented) return;
            var method = (form.getAttribute('method') || 'GET').toUpperCase();
            if (method !== 'POST' || form.hasAttribute('data-no-loading') || form.target === '_blank') return;

            var btn = e.submitter || form.querySelector('button[type="submit"], input[type="submit"]');
            if (!btn || btn.disabled) return;
            btn.dataset.dtOrigHtml = btn.innerHTML;
            btn.disabled = true;
            btn.classList.add('dt-btn-submitting');
            if (btn.tagName === 'BUTTON') {
                btn.innerHTML = '<span class="spinner-border spinner-border-sm me-1" role="status" aria-hidden="true"></span>กำลังบันทึก...';
            }
            startNavBar();
        }, false);

        window.addEventListener('pageshow', function () {
            document.querySelectorAll('.dt-btn-submitting').forEach(function (btn) {
                btn.disabled = false;
                btn.classList.remove('dt-btn-submitting');
                if (btn.dataset.dtOrigHtml) {
                    btn.innerHTML = btn.dataset.dtOrigHtml;
                }
            });
        });
    }

    function initNetworkStatusBanner() {
        var pill = null;
        var hideTimer = null;

        function ensurePill() {
            if (pill) return pill;
            pill = document.createElement('div');
            pill.id = 'dtNetworkPill';
            pill.className = 'dt-net-pill';
            pill.setAttribute('role', 'status');
            pill.setAttribute('aria-live', 'polite');
            document.body.appendChild(pill);
            return pill;
        }

        function showState(online) {
            clearTimeout(hideTimer);
            var el = ensurePill();
            if (!online) {
                el.className = 'dt-net-pill dt-net-offline show';
                el.innerHTML = '<i class="bi bi-wifi-off"></i><span>ขาดการเชื่อมต่ออินเทอร์เน็ต — กำลังรอการเชื่อมต่อ...</span>';
            } else {
                el.className = 'dt-net-pill dt-net-online show';
                el.innerHTML = '<i class="bi bi-wifi"></i><span>กลับมาเชื่อมต่ออินเทอร์เน็ตแล้ว</span>';
                hideTimer = setTimeout(function () {
                    el.classList.remove('show');
                }, 2600);
            }
        }

        window.addEventListener('offline', function () { showState(false); });
        window.addEventListener('online', function () { showState(true); });
        if (navigator.onLine === false) showState(false);
    }

    function initFlashAutoDismiss() {
        document.querySelectorAll('.alert.alert-dismissible').forEach(function (el) {
            if (el.dataset.dtAutoDismissBound === '1') return;
            el.dataset.dtAutoDismissBound = '1';
            var paused = false;
            el.addEventListener('mouseenter', function () { paused = true; });
            el.addEventListener('mouseleave', function () { paused = false; });
            setTimeout(function () {
                if (paused || !document.body.contains(el)) return;
                try {
                    if (window.bootstrap && bootstrap.Alert) {
                        bootstrap.Alert.getOrCreateInstance(el).close();
                    } else {
                        el.remove();
                    }
                } catch (_) {}
            }, 6500);
        });
    }

    function initQuickJumpPalette() {
        var isAdmin = !!document.querySelector('a[href="/admin/audit_log"], a[href="/setting"], a[href="/approval_view"]');
        var items = [
            { title: 'Dashboard ภาพรวมทีม', sub: 'สถิติทีม อันดับ และสตอรี่', url: '/dashboard', ico: 'bi-grid-1x2-fill', keys: 'dashboard home หน้าหลัก ภาพรวม' },
            { title: 'ลงข้อมูลออกกำลังกาย', sub: 'อัปโหลดรูป AI/LLM หรือกรอกข้อมูล', url: '/workout_input', ico: 'bi-plus-circle-fill', keys: 'workout input ลงข้อมูล ออกกำลังกาย บันทึก' },
            { title: 'ข้อมูลของฉัน (My Activity)', sub: 'สถิติส่วนตัว ปฏิทิน และก้าวเดิน', url: '/mydata_view', ico: 'bi-bar-chart-line-fill', keys: 'mydata activity ข้อมูลของฉัน สถิติ' },
            { title: 'โปรไฟล์ของฉัน', sub: 'โปรไฟล์ วอลล์ แบดจ์ และ Transformation', url: '/profile_editview', ico: 'bi-person-circle', keys: 'profile edit โปรไฟล์ ส่วนตัว' },
            { title: 'ก้าวเดิน & เชื่อมต่อแอปสุขภาพ', sub: 'Health Connect, Fitbit, ก้าวเดินรายวัน', url: '/health_sync', ico: 'bi-smartwatch', keys: 'health sync steps ก้าวเดิน นาฬิกา fitbit' },
            { title: 'My Health สุขภาพของฉัน', sub: 'น้ำหนัก ไขมัน กล้ามเนื้อ ความดัน', url: '/health/my_health', ico: 'bi-heart-pulse-fill', keys: 'my health สุขภาพ น้ำหนัก ไขมัน' },
            { title: 'Face & Body Studio', sub: 'Timelapse พัฒนาการใบหน้าและรูปร่าง', url: '/face_studio', ico: 'bi-person-bounding-box', keys: 'face body studio timelapse รูปหน้า หุ่น' },
            { title: 'Fitness Coach & ตารางฝึก', sub: 'บันทึกเวทและโปรแกรมออกกำลังกาย', url: '/fitness', ico: 'bi-lightning-charge-fill', keys: 'fitness coach ฟิตเนส เวท ตารางฝึก' },
            { title: 'Nutrition AI โภชนาการ', sub: 'วิเคราะห์แคลอรี่และสารอาหารจากรูป', url: '/nutrition', ico: 'bi-egg-fried', keys: 'nutrition food อาหาร โภชนาการ แคลอรี่' },
            { title: 'Recap Card & AI Coach', sub: 'สรุปผลงานสวยงามพร้อมโค้ช AI', url: '/recap', ico: 'bi-stars', keys: 'recap card summary ai coach สรุป' },
            { title: 'ตารางอันดับ (Leaderboard)', sub: 'จัดอันดับและ Challenge ทีม', url: '/leaderboard', ico: 'bi-trophy-fill', keys: 'leaderboard rank challenge อันดับ แข่งขัน' },
            { title: 'ข่าวสารและกิจกรรมทีม', sub: 'News Feed อัลบั้มภาพและวิดีโอ', url: '/content_view', ico: 'bi-newspaper', keys: 'news feed content ข่าวสาร กิจกรรม' },
            { title: 'สลับโหมดมืด / สว่าง', sub: 'เปลี่ยนธีมสีหน้าจอทันที', action: 'toggleTheme', ico: 'bi-moon-stars-fill', keys: 'dark light mode theme มืด สว่าง ธีม' }
        ];
        if (isAdmin) {
            items.push(
                { title: 'Admin: อนุมัติรายการ (Approval)', sub: 'ตรวจสอบกิจกรรมและผลสุขภาพ', url: '/approval_view', ico: 'bi-check2-circle', keys: 'admin approval อนุมัติ ตรวจ' },
                { title: 'Admin: จัดการ Transaction ทั้งหมด', sub: 'ค้นหา แก้ไข ลบหลายรายการ ตรวจวันซ้ำ', url: '/admin/transactions', ico: 'bi-table', keys: 'admin transaction duplicate ลบ แก้ไข วันซ้ำ' },
                { title: 'Admin: LINE Chatbot', sub: 'บอทกลุ่ม LINE แจ้งเตือน & รายงาน PDF', url: '/admin/line_bot', ico: 'bi-line', keys: 'admin line bot chatbot pdf' },
                { title: 'Admin: จัดการสมาชิก (Member)', sub: 'เพิ่ม แก้ไข หรือจัดการสิทธิ์สมาชิก', url: '/showmember', ico: 'bi-people-fill', keys: 'admin member สมาชิก' },
                { title: 'Admin: ประวัติการทำงาน (Audit Log)', sub: 'ตรวจสอบ Log ระบบและส่งออก CSV', url: '/admin/audit_log', ico: 'bi-shield-check', keys: 'admin audit log ประวัติ ตรวจสอบ' },
                { title: 'Admin: ตั้งค่าระบบ (Setting)', sub: 'ก้าวเดินรายวัน LLM Auto-Approve', url: '/setting', ico: 'bi-sliders', keys: 'admin setting ตั้งค่า' },
                { title: 'Admin: ส่งแจ้งเตือน (Notify)', sub: 'Browser Push Notification', url: '/admin/notify', ico: 'bi-bell-fill', keys: 'admin notify push แจ้งเตือน' }
            );
        }

        var overlay = null;
        var inputEl = null;
        var listEl = null;
        var filtered = items.slice();
        var activeIdx = 0;

        function ensureModal() {
            if (overlay) return;
            overlay = document.createElement('div');
            overlay.id = 'dtQuickJumpOverlay';
            overlay.className = 'dt-qj-overlay';
            overlay.setAttribute('aria-hidden', 'true');
            overlay.innerHTML =
                '<div class="dt-qj-dialog" role="dialog" aria-modal="true" aria-label="Quick Jump Menu">' +
                  '<div class="dt-qj-head">' +
                    '<i class="bi bi-search dt-qj-search-ico"></i>' +
                    '<input type="text" id="dtQuickJumpInput" class="dt-qj-input" placeholder="ค้นหาหน้าหรือคำสั่ง เช่น ลงข้อมูล, ก้าวเดิน, โปรไฟล์, โหมดมืด..." autocomplete="off">' +
                    '<kbd class="dt-qj-kbd d-none d-sm-inline">ESC</kbd>' +
                  '</div>' +
                  '<div class="dt-qj-list" id="dtQuickJumpList"></div>' +
                  '<div class="dt-qj-foot">' +
                    '<span><kbd>↑</kbd><kbd>↓</kbd> เลือก &bull; <kbd>Enter</kbd> เปิด</span>' +
                    '<span>ทางลัด <kbd>Ctrl</kbd>+<kbd>K</kbd></span>' +
                  '</div>' +
                '</div>';
            document.body.appendChild(overlay);
            inputEl = document.getElementById('dtQuickJumpInput');
            listEl = document.getElementById('dtQuickJumpList');

            overlay.addEventListener('click', function (e) {
                if (e.target === overlay) close();
            });
            inputEl.addEventListener('input', function () {
                var q = (inputEl.value || '').trim().toLowerCase();
                filtered = !q ? items.slice() : items.filter(function (it) {
                    return (it.title + ' ' + it.sub + ' ' + it.keys).toLowerCase().indexOf(q) !== -1;
                });
                activeIdx = 0;
                render();
            });
            inputEl.addEventListener('keydown', function (e) {
                if (e.key === 'ArrowDown') {
                    e.preventDefault();
                    if (filtered.length) { activeIdx = (activeIdx + 1) % filtered.length; render(); }
                } else if (e.key === 'ArrowUp') {
                    e.preventDefault();
                    if (filtered.length) { activeIdx = (activeIdx - 1 + filtered.length) % filtered.length; render(); }
                } else if (e.key === 'Enter') {
                    e.preventDefault();
                    if (filtered[activeIdx]) runItem(filtered[activeIdx]);
                } else if (e.key === 'Escape') {
                    e.preventDefault();
                    close();
                }
            });
        }

        function runItem(it) {
            close();
            if (it.action === 'toggleTheme') {
                var btn = document.getElementById('floatingDarkModeBtn');
                if (btn) btn.click();
                return;
            }
            if (it.url) {
                startNavBar();
                window.location.href = it.url;
            }
        }

        function render() {
            if (!listEl) return;
            if (!filtered.length) {
                listEl.innerHTML = '<div class="dt-qj-empty">ไม่พบเมนูที่ค้นหา</div>';
                return;
            }
            listEl.innerHTML = filtered.map(function (it, i) {
                return '<button type="button" class="dt-qj-item' + (i === activeIdx ? ' active' : '') + '" data-idx="' + i + '">' +
                    '<span class="dt-qj-ico"><i class="bi ' + it.ico + '"></i></span>' +
                    '<span class="dt-qj-txt"><span class="dt-qj-title">' + it.title + '</span><span class="dt-qj-sub">' + it.sub + '</span></span>' +
                    '<i class="bi bi-arrow-return-left dt-qj-enter"></i>' +
                '</button>';
            }).join('');
            listEl.querySelectorAll('.dt-qj-item').forEach(function (el) {
                el.addEventListener('click', function () {
                    var i = Number(el.dataset.idx);
                    if (filtered[i]) runItem(filtered[i]);
                });
            });
            var activeEl = listEl.querySelector('.dt-qj-item.active');
            if (activeEl && activeEl.scrollIntoView) activeEl.scrollIntoView({ block: 'nearest' });
        }

        function open() {
            ensureModal();
            filtered = items.slice();
            activeIdx = 0;
            inputEl.value = '';
            render();
            overlay.classList.add('open');
            overlay.setAttribute('aria-hidden', 'false');
            setTimeout(function () { inputEl.focus(); }, 30);
        }

        function close() {
            if (!overlay) return;
            overlay.classList.remove('open');
            overlay.setAttribute('aria-hidden', 'true');
        }

        document.addEventListener('keydown', function (e) {
            if ((e.ctrlKey || e.metaKey) && (e.key === 'k' || e.key === 'K')) {
                e.preventDefault();
                if (overlay && overlay.classList.contains('open')) close();
                else open();
            } else if (e.key === 'Escape' && overlay && overlay.classList.contains('open')) {
                close();
            }
        });

        window.DTQuickJump = { open: open, close: close };
    }

    document.addEventListener('DOMContentLoaded', function () {
        initRouteProgress();
        initAccountSheetSwipe();
        initHealthSheetSwipe();
        initNativeHaptics();
        initPullToRefresh();
        initFormSubmitGuard();
        initNetworkStatusBanner();
        initFlashAutoDismiss();
        initQuickJumpPalette();
        setTimeout(runResponsiveSync, 120);
        setTimeout(runResponsiveSync, 600);
    });

    window.addEventListener('load', function () {
        setTimeout(runResponsiveSync, 180);
    });

    document.addEventListener('chartsLoaded', function () {
        setTimeout(optimizeChartsForMobile, 50);
    });

    document.addEventListener('shown.bs.tab', function () {
        setTimeout(runResponsiveSync, 70);
    });
    document.addEventListener('show.bs.modal', function (e) {
        var modalEl = e.target;
        if (modalEl && modalEl.classList && modalEl.classList.contains('modal')) {
            if (modalEl.parentNode !== document.body && !(modalEl.parentElement && modalEl.parentElement.closest('form'))) {
                document.body.appendChild(modalEl);
            }
        }
    });
    document.addEventListener('shown.bs.modal', function () {
        setTimeout(optimizeChartsForMobile, 110);
    });
})();
