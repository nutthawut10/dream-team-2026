/**
 * Mobile Native App Zoom Lock (iOS Safari / Android Chrome / PWA)
 * Disables pinch-to-zoom, double-tap zoom, and ctrl+wheel zoom on small viewports (<= 991.98px)
 * while preserving normal single-finger scrolling, fast button taps, and desktop zoom.
 */
(function () {
    'use strict';

    var MOBILE_MQ = '(max-width: 991.98px)';
    var INTERACTIVE_SELECTOR = 'a, button, input, select, textarea, label, summary, img, [role="button"], [data-bs-toggle], [data-bs-target], [data-bs-dismiss], [onclick], .kpi-bento-card, .health-history-trigger, .range-tab, .chart-btn, .page-link, .nav-link, .dropdown-item, [data-allow-double-tap]';

    function isSmallScreen() {
        if (window.matchMedia) {
            return window.matchMedia(MOBILE_MQ).matches;
        }
        return window.innerWidth <= 991.98;
    }

    function blockEvent(e) {
        if (!isSmallScreen()) return;
        if (e.cancelable !== false) {
            e.preventDefault();
        }
    }

    // 1. iOS Safari pinch gestures (iOS ignores user-scalable=no since iOS 10)
    document.addEventListener('gesturestart', blockEvent, { passive: false });
    document.addEventListener('gesturechange', blockEvent, { passive: false });
    document.addEventListener('gestureend', blockEvent, { passive: false });

    // 2. Multi-finger pinch-to-zoom across iOS & Android
    function onTouchMulti(e) {
        if (!isSmallScreen()) return;
        if (e.touches && e.touches.length > 1 && e.cancelable !== false) {
            e.preventDefault();
        }
    }
    document.addEventListener('touchstart', onTouchMulti, { passive: false });
    document.addEventListener('touchmove', onTouchMulti, { passive: false });

    // 3. Double-tap-to-zoom guard on non-interactive surfaces (keeps rapid button clicks working)
    var lastTouchEnd = 0;
    var lastTouchX = 0;
    var lastTouchY = 0;

    document.addEventListener('touchend', function (e) {
        if (!isSmallScreen()) return;
        if (!e.changedTouches || e.changedTouches.length !== 1) return;

        var now = Date.now();
        var touch = e.changedTouches[0];
        var dx = Math.abs(touch.clientX - lastTouchX);
        var dy = Math.abs(touch.clientY - lastTouchY);
        var isDoubleTap = (now - lastTouchEnd) <= 320 && dx < 32 && dy < 32;

        lastTouchEnd = now;
        lastTouchX = touch.clientX;
        lastTouchY = touch.clientY;

        if (!isDoubleTap) return;

        var target = e.target;
        if (target && target.closest && target.closest(INTERACTIVE_SELECTOR)) {
            // Interactive elements already use CSS `touch-action: manipulation` to prevent zoom
            return;
        }

        if (e.cancelable !== false) {
            e.preventDefault();
        }
    }, { passive: false });

    // 4. Trackpad / Ctrl+wheel pinch-zoom on small viewports
    document.addEventListener('wheel', function (e) {
        if (!isSmallScreen()) return;
        if (e.ctrlKey && e.cancelable !== false) {
            e.preventDefault();
        }
    }, { passive: false });

    // 5. Keyboard zoom shortcuts on small viewports
    document.addEventListener('keydown', function (e) {
        if (!isSmallScreen()) return;
        if ((e.ctrlKey || e.metaKey) && (e.key === '+' || e.key === '-' || e.key === '=' || e.key === '0')) {
            e.preventDefault();
        }
    });
})();
