/**
 * Dream Team 2026 — iOS 18+ v1.4.0 Global UX Engine (window.DTv14)
 * - Haptic feedback (light / medium / success) + auto-bind
 * - Mobile Pull-to-Refresh (scrollY === 0, modal/sheet safe)
 * - Offline-First Workout Queue (localStorage dt_offline_queue_v1 + auto-flush)
 * - Zero-Click Quick Log Bottom Sheet (photo + AI autofill + submit)
 * - Shareable Weekly Wrapped 9:16 1080x1920 Canvas PNG + Web Share / Download
 * - Shared Widget Renderers: renderHeatmap(containerId, username) & renderPersonalBests(containerId)
 */
(function () {
  'use strict';

  var OFFLINE_QUEUE_KEY = 'dt_offline_queue_v1';
  var _wrappedBlob = null;
  var _wrappedDataUrl = '';
  var _hmTooltipEl = null;
  var _flushingQueue = false;

  function getCsrfToken() {
    if (typeof window.HEADER_CSRF === 'string' && window.HEADER_CSRF) {
      return window.HEADER_CSRF;
    }
    var inp = document.querySelector('input[name="csrf_token"]');
    if (inp && inp.value) return inp.value;
    var meta = document.querySelector('meta[name="csrf-token"]');
    return meta ? (meta.getAttribute('content') || '') : '';
  }

  function escHtml(str) {
    return String(str == null ? '' : str)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }

  function todayIso() {
    var d = new Date();
    var y = d.getFullYear();
    var m = String(d.getMonth() + 1).padStart(2, '0');
    var day = String(d.getDate()).padStart(2, '0');
    return y + '-' + m + '-' + day;
  }

  function fmtNum(v, decimals) {
    var n = Number(v);
    if (!isFinite(n)) return '0';
    return n.toLocaleString('en-US', {
      minimumFractionDigits: decimals || 0,
      maximumFractionDigits: decimals || 0
    });
  }

  /* =========================================================================
     1. Haptic Feedback Engine
     ========================================================================= */
  function haptic(type) {
    try {
      if (!navigator || typeof navigator.vibrate !== 'function') return;
      if (type === 'success') {
        navigator.vibrate([12, 30, 18]);
      } else if (type === 'medium') {
        navigator.vibrate(18);
      } else {
        navigator.vibrate(10);
      }
    } catch (_) {}
  }

  function bindAutoHaptics() {
    document.addEventListener('click', function (e) {
      var target = e.target && e.target.closest ? e.target.closest('[data-haptic], .btn-cheer') : null;
      if (!target) return;
      var kind = target.getAttribute('data-haptic') || 'light';
      haptic(kind);
    }, { passive: true });

    document.addEventListener('submit', function () {
      haptic('medium');
    }, { passive: true });
  }

  /* =========================================================================
     2. Mobile Pull-to-Refresh (fallback / modal-safe)
     ========================================================================= */
  function initPullToRefresh() {
    var ptr = document.getElementById('dtPtrIndicator');
    if (!ptr) return;
    // If mobile_app_ux.js already manages #dtPtrIndicator, don't duplicate reload listeners.
    if (typeof window.openMobileAccountSheet === 'function') return;
    if (ptr.dataset.v14PtrBound === '1') return;
    ptr.dataset.v14PtrBound = '1';

    var txtEl = ptr.querySelector('.dt-ptr-txt');
    var icoEl = ptr.querySelector('.dt-ptr-ico');
    var startY = 0;
    var pullDist = 0;
    var active = false;
    var fired = false;

    document.addEventListener('touchstart', function (e) {
      if (window.innerWidth > 991.98 || fired || !e.touches || e.touches.length !== 1) return;
      if ((window.scrollY || document.documentElement.scrollTop || 0) > 0) return;
      if (document.querySelector('.modal.show, .dt-app-sheet.open, .dt-bottom-sheet.open')) return;
      if (e.target && e.target.closest && e.target.closest('.dt-bottom-sheet, .dt-app-sheet, .modal, .dt-heatmap-scroll')) return;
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
        if (!ptr.classList.contains('ready')) haptic('light');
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
        haptic('medium');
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

  /* =========================================================================
     3. Offline-First Workout Queue (localStorage dt_offline_queue_v1)
     ========================================================================= */
  function readOfflineQueue() {
    try {
      var raw = localStorage.getItem(OFFLINE_QUEUE_KEY);
      var parsed = raw ? JSON.parse(raw) : [];
      return Array.isArray(parsed) ? parsed : [];
    } catch (_) {
      return [];
    }
  }

  function writeOfflineQueue(arr) {
    try {
      localStorage.setItem(OFFLINE_QUEUE_KEY, JSON.stringify(arr || []));
    } catch (_) {}
  }

  var _pillHideTimer = null;
  function showQueuePill(text, variant, autoHideMs) {
    var pill = document.getElementById('dtOfflineQueuePill');
    if (!pill) {
      pill = document.createElement('div');
      pill.id = 'dtOfflineQueuePill';
      pill.className = 'dt-offline-queue-pill';
      pill.setAttribute('role', 'status');
      pill.setAttribute('aria-live', 'polite');
      document.body.appendChild(pill);
    }
    clearTimeout(_pillHideTimer);
    pill.className = 'dt-offline-queue-pill show' + (variant ? ' ' + variant : '');
    pill.innerHTML = text;
    if (autoHideMs) {
      _pillHideTimer = setTimeout(function () {
        pill.classList.remove('show');
      }, autoHideMs);
    }
  }

  function updateOfflinePillFromQueue() {
    var q = readOfflineQueue();
    if (q.length > 0 && !navigator.onLine) {
      showQueuePill('<i class="bi bi-cloud-slash"></i><span>ออฟไลน์ • รอซิงค์ ' + q.length + ' รายการ</span>', 'is-warning', 0);
    } else if (q.length > 0 && navigator.onLine) {
      flushOfflineQueue();
    }
  }

  function compressImageToDataUrl(file) {
    return new Promise(function (resolve, reject) {
      var reader = new FileReader();
      reader.onerror = function () { reject(new Error('read_failed')); };
      reader.onload = function (ev) {
        var img = new Image();
        img.onerror = function () { resolve(ev.target.result); };
        img.onload = function () {
          var maxSide = 1080;
          var w = img.width;
          var h = img.height;
          if (Math.max(w, h) > maxSide) {
            var scale = maxSide / Math.max(w, h);
            w = Math.round(w * scale);
            h = Math.round(h * scale);
          }
          var cv = document.createElement('canvas');
          cv.width = w;
          cv.height = h;
          var ctx = cv.getContext('2d');
          ctx.drawImage(img, 0, 0, w, h);
          resolve(cv.toDataURL('image/jpeg', 0.8));
        };
        img.src = ev.target.result;
      };
      reader.readAsDataURL(file);
    });
  }

  function dataUrlToBlob(dataUrl) {
    var parts = dataUrl.split(',');
    var mimeMatch = parts[0].match(/:(.*?);/);
    var mime = mimeMatch ? mimeMatch[1] : 'image/jpeg';
    var bstr = atob(parts[1] || '');
    var n = bstr.length;
    var u8 = new Uint8Array(n);
    while (n--) u8[n] = bstr.charCodeAt(n);
    return new Blob([u8], { type: mime });
  }

  async function flushOfflineQueue() {
    if (_flushingQueue || !navigator.onLine) return;
    var queue = readOfflineQueue();
    if (!queue.length) return;
    _flushingQueue = true;
    showQueuePill('<span class="spinner-border spinner-border-sm"></span><span>กำลังซิงค์ข้อมูลออกกำลังกาย ' + queue.length + ' รายการ...</span>', '', 0);

    var remaining = [];
    var synced = 0;

    for (var i = 0; i < queue.length; i++) {
      var item = queue[i];
      try {
        var fd = new FormData();
        var blob = dataUrlToBlob(item.dataUrl);
        fd.append('files[]', blob, item.filename || 'quicklog.jpg');
        fd.append('wo_date[]', item.wo_date || todayIso());
        fd.append('wo_time[]', String(item.wo_time || 30));
        fd.append('wo_distance[]', String(item.wo_distance || 0));
        fd.append('client_ids[]', item.id || ('offline_' + Date.now()));

        var resp = await fetch('/workout_input_batch', {
          method: 'POST',
          headers: { 'X-CSRFToken': getCsrfToken() },
          body: fd
        });
        var data = await resp.json().catch(function () { return {}; });
        if (resp.ok && (data.saved_count > 0 || data.status === 'success')) {
          synced++;
        } else {
          remaining.push(item);
        }
      } catch (_) {
        remaining.push(item);
      }
    }

    writeOfflineQueue(remaining);
    _flushingQueue = false;

    if (synced > 0 && remaining.length === 0) {
      haptic('success');
      showQueuePill('<i class="bi bi-cloud-check-fill"></i><span>ซิงค์ข้อมูลออฟไลน์สำเร็จ ' + synced + ' รายการ!</span>', 'is-success', 3600);
      window.dispatchEvent(new CustomEvent('dt:workout-synced', { detail: { synced: synced } }));
    } else if (remaining.length > 0) {
      showQueuePill('<i class="bi bi-exclamation-triangle-fill"></i><span>รอซิงค์อีก ' + remaining.length + ' รายการ</span>', 'is-warning', 4000);
    }
  }

  /* =========================================================================
     4. Zero-Click Quick Log Bottom Sheet
     ========================================================================= */
  function openQuickLog() {
    var sheet = document.getElementById('dtQuickLogSheet');
    var backdrop = document.getElementById('dtQuickLogBackdrop');
    if (!sheet || !backdrop) {
      window.location.href = '/workout_input';
      return;
    }
    if (window.closeMobileAccountSheet) window.closeMobileAccountSheet();
    if (window.closeMobileHealthSheet) window.closeMobileHealthSheet();

    var dateEl = document.getElementById('dtQlDate');
    if (dateEl && !dateEl.value) dateEl.value = todayIso();

    haptic('light');
    sheet.style.transform = '';
    backdrop.classList.add('open');
    sheet.classList.add('open');
    sheet.setAttribute('aria-hidden', 'false');
    document.body.style.overflow = 'hidden';
  }

  function closeQuickLog() {
    var sheet = document.getElementById('dtQuickLogSheet');
    var backdrop = document.getElementById('dtQuickLogBackdrop');
    if (!sheet || !backdrop) return;
    sheet.classList.remove('dragging');
    sheet.style.transform = '';
    backdrop.classList.remove('open');
    sheet.classList.remove('open');
    sheet.setAttribute('aria-hidden', 'true');
    if (!document.querySelector('.modal.show, .dt-app-sheet.open')) {
      document.body.style.overflow = '';
    }
  }

  function setQlStatus(msg, cls) {
    var el = document.getElementById('dtQlStatus');
    if (!el) return;
    if (!msg) {
      el.className = 'small mt-2 d-none';
      el.textContent = '';
      return;
    }
    el.className = 'small mt-2 ' + (cls || 'text-muted');
    el.innerHTML = msg;
  }

  async function runQuickLogAutofill() {
    var fileInput = document.getElementById('dtQlFileInput');
    if (!fileInput || !fileInput.files || !fileInput.files[0]) {
      setQlStatus('<i class="bi bi-info-circle me-1"></i>กรุณาเลือกรูปกิจกรรมก่อนใช้งาน AI อ่านรูป', 'text-warning');
      return;
    }
    if (!navigator.onLine) {
      setQlStatus('<i class="bi bi-wifi-off me-1"></i>ออฟไลน์อยู่ กรุณากรอกเวลา/ระยะทางเองได้เลย', 'text-warning');
      return;
    }

    var aiBtn = document.getElementById('dtQlAiBtn');
    if (aiBtn) aiBtn.disabled = true;
    setQlStatus('<span class="spinner-border spinner-border-sm me-1"></span>AI กำลังอ่านเวลาและระยะทางจากรูป...', 'text-primary');

    try {
      var fd = new FormData();
      fd.append('file', fileInput.files[0]);
      var resp = await fetch('/api_flask/workout/autofill', {
        method: 'POST',
        headers: { 'X-CSRFToken': getCsrfToken() },
        body: fd
      });
      var res = await resp.json().catch(function () { return {}; });
      var d = res.data || res;
      if (resp.ok && res.status === 'success' && d) {
        var timeEl = document.getElementById('dtQlMinutes');
        var distEl = document.getElementById('dtQlDistance');
        var dateEl = document.getElementById('dtQlDate');
        var filled = [];
        if (d.wo_time && timeEl) { timeEl.value = d.wo_time; filled.push(d.wo_time + ' นาที'); }
        if (d.wo_distance != null && distEl) { distEl.value = d.wo_distance; filled.push(d.wo_distance + ' กม.'); }
        if (d.wo_date && dateEl) { dateEl.value = String(d.wo_date).slice(0, 10); }
        haptic('success');
        setQlStatus(
          filled.length
            ? '<i class="bi bi-stars me-1"></i>AI อ่านข้อมูลสำเร็จ: ' + escHtml(filled.join(' • '))
            : '<i class="bi bi-info-circle me-1"></i>อ่านรูปแล้ว กรุณาตรวจสอบหรือกรอกตัวเลขเพิ่มเติม',
          'text-success'
        );
      } else {
        setQlStatus('<i class="bi bi-exclamation-circle me-1"></i>AI อ่านรูปไม่สำเร็จ กรุณากรอกตัวเลขด้วยตนเอง', 'text-warning');
      }
    } catch (_) {
      setQlStatus('<i class="bi bi-exclamation-circle me-1"></i>เชื่อมต่อ AI ไม่ได้ กรุณากรอกตัวเลขด้วยตนเอง', 'text-warning');
    } finally {
      if (aiBtn) aiBtn.disabled = false;
    }
  }

  function initQuickLogSheet() {
    var sheet = document.getElementById('dtQuickLogSheet');
    var backdrop = document.getElementById('dtQuickLogBackdrop');
    if (!sheet || !backdrop) return;

    backdrop.addEventListener('click', closeQuickLog);

    // Swipe down to dismiss & stopPropagation so page PTR never interferes
    var sY = 0;
    var cY = 0;
    var dragging = false;
    sheet.addEventListener('touchstart', function (e) {
      e.stopPropagation();
      if (!e.touches || e.touches.length !== 1 || sheet.scrollTop > 0) return;
      sY = e.touches[0].clientY;
      cY = sY;
      dragging = true;
      sheet.classList.add('dragging');
    }, { passive: true });
    sheet.addEventListener('touchmove', function (e) {
      if (!dragging || !e.touches || e.touches.length !== 1) return;
      cY = e.touches[0].clientY;
      var dy = cY - sY;
      if (dy > 0) sheet.style.transform = 'translate(-50%, ' + dy + 'px)';
    }, { passive: true });
    sheet.addEventListener('touchend', function () {
      if (!dragging) return;
      dragging = false;
      sheet.classList.remove('dragging');
      if (cY - sY > 85) closeQuickLog();
      else sheet.style.transform = '';
    }, { passive: true });

    document.addEventListener('keydown', function (e) {
      if (e.key === 'Escape' && sheet.classList.contains('open')) closeQuickLog();
    });

    var fileInput = document.getElementById('dtQlFileInput');
    var previewImg = document.getElementById('dtQlPreview');
    var placeholder = document.getElementById('dtQlPlaceholder');
    if (fileInput) {
      fileInput.addEventListener('change', function () {
        var f = fileInput.files && fileInput.files[0];
        if (!f) return;
        var url = URL.createObjectURL(f);
        if (previewImg) {
          previewImg.src = url;
          previewImg.classList.add('show');
        }
        if (placeholder) placeholder.classList.add('d-none');
        haptic('light');
        if (navigator.onLine) {
          runQuickLogAutofill();
        }
      });
    }

    var aiBtn = document.getElementById('dtQlAiBtn');
    if (aiBtn) aiBtn.addEventListener('click', runQuickLogAutofill);

    var form = document.getElementById('dtQuickLogForm');
    if (form) {
      form.addEventListener('submit', async function (e) {
        e.preventDefault();
        var file = fileInput && fileInput.files && fileInput.files[0];
        var woDate = (document.getElementById('dtQlDate') || {}).value || todayIso();
        var woTime = parseFloat((document.getElementById('dtQlMinutes') || {}).value || '0');
        var woDist = parseFloat((document.getElementById('dtQlDistance') || {}).value || '0') || 0;

        if (!file) {
          setQlStatus('<i class="bi bi-image me-1"></i>กรุณาเลือกรูปหลักฐานการออกกำลังกาย', 'text-danger');
          return;
        }
        if (!woTime || woTime <= 0) {
          setQlStatus('<i class="bi bi-clock me-1"></i>กรุณากรอกเวลาออกกำลังกาย (นาที)', 'text-danger');
          return;
        }

        var submitBtn = document.getElementById('dtQlSubmitBtn');
        if (submitBtn) submitBtn.disabled = true;

        // Offline-first interception
        if (!navigator.onLine) {
          try {
            var dataUrl = await compressImageToDataUrl(file);
            var q = readOfflineQueue();
            q.push({
              id: 'ql_' + Date.now(),
              wo_date: woDate,
              wo_time: woTime,
              wo_distance: woDist,
              filename: file.name || 'quicklog.jpg',
              dataUrl: dataUrl,
              createdAt: new Date().toISOString()
            });
            writeOfflineQueue(q);
            haptic('success');
            form.reset();
            if (previewImg) { previewImg.src = ''; previewImg.classList.remove('show'); }
            if (placeholder) placeholder.classList.remove('d-none');
            setQlStatus('', '');
            closeQuickLog();
            showQueuePill('<i class="bi bi-cloud-slash"></i><span>บันทึกออฟไลน์แล้ว (รอซิงค์ ' + q.length + ' รายการเมื่อมีเน็ต)</span>', 'is-warning', 0);
          } catch (_) {
            setQlStatus('<i class="bi bi-exclamation-triangle me-1"></i>ไม่สามารถบันทึกออฟไลน์ได้ (พื้นที่เต็ม)', 'text-danger');
          } finally {
            if (submitBtn) submitBtn.disabled = false;
          }
          return;
        }

        setQlStatus('<span class="spinner-border spinner-border-sm me-1"></span>กำลังส่งข้อมูล...', 'text-primary');
        try {
          var fd = new FormData();
          fd.append('files[]', file, file.name || 'quicklog.jpg');
          fd.append('wo_date[]', woDate);
          fd.append('wo_time[]', String(woTime));
          fd.append('wo_distance[]', String(woDist));
          fd.append('client_ids[]', 'ql_' + Date.now());

          var resp = await fetch('/workout_input_batch', {
            method: 'POST',
            headers: { 'X-CSRFToken': getCsrfToken() },
            body: fd
          });
          var res = await resp.json().catch(function () { return {}; });
          if (resp.ok && (res.saved_count > 0 || res.status === 'success')) {
            haptic('success');
            setQlStatus('<i class="bi bi-check-circle-fill me-1"></i>บันทึกสำเร็จ! กำลังอัปเดตหน้า...', 'text-success');
            setTimeout(function () {
              closeQuickLog();
              window.location.reload();
            }, 650);
          } else {
            var errMsg = (res.results && res.results[0] && res.results[0].message) || res.message || 'ส่งข้อมูลไม่สำเร็จ กรุณาลองใหม่';
            setQlStatus('<i class="bi bi-exclamation-circle me-1"></i>' + escHtml(errMsg), 'text-danger');
          }
        } catch (_) {
          setQlStatus('<i class="bi bi-wifi-off me-1"></i>เครือข่ายขัดข้อง กรุณาลองใหม่อีกครั้ง', 'text-danger');
        } finally {
          if (submitBtn) submitBtn.disabled = false;
        }
      });
    }
  }

  /* =========================================================================
     5. Shareable Weekly Wrapped 9:16 1080x1920 Canvas Card
     ========================================================================= */
  function roundRectPath(ctx, x, y, w, h, r) {
    ctx.beginPath();
    ctx.moveTo(x + r, y);
    ctx.arcTo(x + w, y, x + w, y + h, r);
    ctx.arcTo(x + w, y + h, x, y + h, r);
    ctx.arcTo(x, y + h, x, y, r);
    ctx.arcTo(x, y, x + w, y, r);
    ctx.closePath();
  }

  function renderWeeklyWrappedCanvas(raw) {
    var d = (raw && raw.data) ? raw.data : (raw || {});
    var cv = document.createElement('canvas');
    cv.width = 1080;
    cv.height = 1920;
    var ctx = cv.getContext('2d');

    // Rich iOS 18 mesh gradient backdrop
    var bg = ctx.createLinearGradient(0, 0, 1080, 1920);
    bg.addColorStop(0, '#0f172a');
    bg.addColorStop(0.45, '#1e1b4b');
    bg.addColorStop(1, '#0c1322');
    ctx.fillStyle = bg;
    ctx.fillRect(0, 0, 1080, 1920);

    // Ambient glow orbs
    var orbs = [
      { x: 180, y: 260, r: 420, c: 'rgba(244, 63, 94, 0.28)' },
      { x: 920, y: 620, r: 460, c: 'rgba(56, 189, 248, 0.24)' },
      { x: 300, y: 1520, r: 440, c: 'rgba(16, 185, 129, 0.24)' }
    ];
    orbs.forEach(function (o) {
      var g = ctx.createRadialGradient(o.x, o.y, 10, o.x, o.y, o.r);
      g.addColorStop(0, o.c);
      g.addColorStop(1, 'rgba(0,0,0,0)');
      ctx.fillStyle = g;
      ctx.fillRect(0, 0, 1080, 1920);
    });

    var fontStack = '"Prompt", -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif';

    // Top brand pill
    roundRectPath(ctx, 84, 110, 460, 68, 34);
    ctx.fillStyle = 'rgba(255, 255, 255, 0.12)';
    ctx.fill();
    ctx.strokeStyle = 'rgba(255, 255, 255, 0.22)';
    ctx.lineWidth = 2;
    ctx.stroke();

    ctx.fillStyle = '#38bdf8';
    ctx.font = '700 30px ' + fontStack;
    ctx.fillText('DREAM TEAM 2026', 124, 155);

    ctx.fillStyle = 'rgba(255,255,255,0.68)';
    ctx.font = '600 28px ' + fontStack;
    ctx.fillText('WEEKLY WRAPPED • 7 DAYS', 84, 240);

    // User display name
    var name = d.display_name || d.fname || d.username || 'Dream Team Athlete';
    ctx.fillStyle = '#ffffff';
    ctx.font = '700 72px ' + fontStack;
    ctx.fillText(String(name).slice(0, 22), 84, 336);

    // Rank & PB pills
    var rankVal = d.rank != null ? ('Rank #' + d.rank) : 'Active Member';
    roundRectPath(ctx, 84, 376, 300, 62, 31);
    ctx.fillStyle = 'rgba(245, 158, 11, 0.22)';
    ctx.fill();
    ctx.strokeStyle = 'rgba(251, 191, 36, 0.5)';
    ctx.stroke();
    ctx.fillStyle = '#fde68a';
    ctx.font = '700 30px ' + fontStack;
    ctx.fillText(rankVal, 120, 417);

    if (d.pb_badge || d.badge) {
      roundRectPath(ctx, 404, 376, 590, 62, 31);
      ctx.fillStyle = 'rgba(16, 185, 129, 0.2)';
      ctx.fill();
      ctx.strokeStyle = 'rgba(52, 211, 153, 0.45)';
      ctx.stroke();
      ctx.fillStyle = '#a7f3d0';
      ctx.font = '600 28px ' + fontStack;
      ctx.fillText(String(d.pb_badge || d.badge).slice(0, 28), 436, 417);
    }

    // Hero Card: 7-Day Workouts & Hours
    roundRectPath(ctx, 84, 490, 912, 360, 44);
    ctx.fillStyle = 'rgba(255, 255, 255, 0.09)';
    ctx.fill();
    ctx.strokeStyle = 'rgba(255, 255, 255, 0.16)';
    ctx.lineWidth = 2;
    ctx.stroke();

    var workouts = Number(d.workouts != null ? d.workouts : (d.workout_count || d.days || 0));
    var hours = Number(d.hours != null ? d.hours : ((d.minutes || 0) / 60));

    ctx.fillStyle = '#fda4af';
    ctx.font = '600 32px ' + fontStack;
    ctx.fillText('WORKOUTS THIS WEEK', 140, 568);

    ctx.fillStyle = '#ffffff';
    ctx.font = '700 132px ' + fontStack;
    ctx.fillText(String(workouts), 140, 718);

    ctx.fillStyle = 'rgba(255,255,255,0.75)';
    ctx.font = '600 36px ' + fontStack;
    ctx.fillText('ครั้งใน 7 วันล่าสุด', 140, 788);

    ctx.fillStyle = '#38bdf8';
    ctx.font = '700 84px ' + fontStack;
    ctx.fillText(fmtNum(hours, 1) + ' ชม.', 580, 700);
    ctx.fillStyle = 'rgba(255,255,255,0.68)';
    ctx.font = '500 32px ' + fontStack;
    ctx.fillText('เวลารวมสะสม', 580, 760);

    // 2x2 Bento Stat Grid
    var km = Number(d.km != null ? d.km : (d.distance || 0));
    var steps = Number(d.steps != null ? d.steps : (d.total_steps || 0));
    var streak = Number(d.streak != null ? d.streak : (d.current_streak || 0));
    var weightDelta = d.weight_delta;
    var weightStr = (weightDelta == null || weightDelta === '')
      ? '--'
      : ((Number(weightDelta) > 0 ? '+' : '') + fmtNum(weightDelta, 1) + ' kg');

    var tiles = [
      { label: 'DISTANCE', val: fmtNum(km, 1) + ' km', sub: 'ระยะทางรวม 7 วัน', color: '#34d399', x: 84, y: 896 },
      { label: 'STEPS', val: fmtNum(steps, 0), sub: 'ก้าวเดินสะสม', color: '#38bdf8', x: 560, y: 896 },
      { label: 'STREAK', val: fmtNum(streak, 0) + ' วัน', sub: 'ออกกำลังกายต่อเนื่อง', color: '#fb923c', x: 84, y: 1244 },
      { label: 'WEIGHT DELTA', val: weightStr, sub: 'เปลี่ยนแปลงน้ำหนัก', color: '#c084fc', x: 560, y: 1244 }
    ];

    tiles.forEach(function (t) {
      roundRectPath(ctx, t.x, t.y, 436, 304, 38);
      ctx.fillStyle = 'rgba(255, 255, 255, 0.08)';
      ctx.fill();
      ctx.strokeStyle = 'rgba(255, 255, 255, 0.14)';
      ctx.lineWidth = 2;
      ctx.stroke();

      ctx.fillStyle = t.color;
      ctx.font = '700 28px ' + fontStack;
      ctx.fillText(t.label, t.x + 42, t.y + 72);

      ctx.fillStyle = '#ffffff';
      ctx.font = '700 68px ' + fontStack;
      ctx.fillText(t.val, t.x + 42, t.y + 186);

      ctx.fillStyle = 'rgba(255,255,255,0.65)';
      ctx.font = '500 28px ' + fontStack;
      ctx.fillText(t.sub, t.x + 42, t.y + 248);
    });

    // Footer branding
    roundRectPath(ctx, 84, 1630, 912, 160, 34);
    ctx.fillStyle = 'rgba(255, 255, 255, 0.06)';
    ctx.fill();
    ctx.fillStyle = '#ffffff';
    ctx.font = '700 36px ' + fontStack;
    ctx.fillText('Dream Team 2026 • Season 2027', 132, 1702);
    ctx.fillStyle = 'rgba(255,255,255,0.64)';
    ctx.font = '500 28px ' + fontStack;
    ctx.fillText('Consistency Beats Intensity • ' + todayIso(), 132, 1752);

    return cv;
  }

  async function openWeeklyWrapped() {
    var modalEl = document.getElementById('dtWeeklyWrappedModal');
    if (!modalEl) return;
    haptic('light');

    if (window.bootstrap && bootstrap.Modal) {
      bootstrap.Modal.getOrCreateInstance(modalEl).show();
    }

    var imgEl = document.getElementById('dtWrappedPreviewImg');
    var skelEl = document.getElementById('dtWrappedSkeleton');
    var errEl = document.getElementById('dtWrappedError');
    var shareBtn = document.getElementById('dtWrappedShareBtn');
    var dlBtn = document.getElementById('dtWrappedDownloadBtn');

    if (imgEl) imgEl.classList.add('d-none');
    if (skelEl) skelEl.classList.remove('d-none');
    if (errEl) errEl.classList.add('d-none');
    if (shareBtn) shareBtn.disabled = true;
    if (dlBtn) dlBtn.disabled = true;

    try {
      var resp = await fetch('/api_v14/weekly_wrapped');
      if (!resp.ok) throw new Error('HTTP ' + resp.status);
      var data = await resp.json();
      var canvas = renderWeeklyWrappedCanvas(data);
      _wrappedDataUrl = canvas.toDataURL('image/png');
      canvas.toBlob(function (b) { _wrappedBlob = b; }, 'image/png');

      if (imgEl) {
        imgEl.src = _wrappedDataUrl;
        imgEl.classList.remove('d-none');
      }
      if (skelEl) skelEl.classList.add('d-none');
      if (shareBtn) shareBtn.disabled = false;
      if (dlBtn) dlBtn.disabled = false;
      haptic('success');
    } catch (_) {
      if (skelEl) skelEl.classList.add('d-none');
      if (errEl) {
        errEl.textContent = 'ไม่สามารถสร้างการ์ดสรุปรายสัปดาห์ได้ในขณะนี้ กรุณาลองใหม่';
        errEl.classList.remove('d-none');
      }
    }
  }

  function initWeeklyWrappedActions() {
    var shareBtn = document.getElementById('dtWrappedShareBtn');
    var dlBtn = document.getElementById('dtWrappedDownloadBtn');

    if (dlBtn) {
      dlBtn.addEventListener('click', function () {
        if (!_wrappedDataUrl) return;
        haptic('medium');
        var a = document.createElement('a');
        a.href = _wrappedDataUrl;
        a.download = 'dreamteam-weekly-wrapped-' + todayIso() + '.png';
        document.body.appendChild(a);
        a.click();
        a.remove();
      });
    }

    if (shareBtn) {
      shareBtn.addEventListener('click', async function () {
        if (!_wrappedDataUrl) return;
        haptic('medium');
        try {
          var blob = _wrappedBlob || dataUrlToBlob(_wrappedDataUrl);
          var file = new File([blob], 'dreamteam-weekly-wrapped.png', { type: 'image/png' });
          if (navigator.canShare && navigator.canShare({ files: [file] })) {
            await navigator.share({
              title: 'Dream Team 2026 — Weekly Wrapped',
              text: 'สรุปผลงานออกกำลังกาย 7 วันล่าสุดของฉันใน Dream Team 2026!',
              files: [file]
            });
            haptic('success');
            return;
          }
          if (navigator.share) {
            await navigator.share({
              title: 'Dream Team 2026 — Weekly Wrapped',
              text: 'สรุปผลงานออกกำลังกาย 7 วันล่าสุดของฉันใน Dream Team 2026!',
              url: window.location.origin + '/dashboard'
            });
            return;
          }
        } catch (err) {
          if (err && err.name === 'AbortError') return;
        }
        // Fallback to download
        if (dlBtn) dlBtn.click();
      });
    }
  }

  /* =========================================================================
     6. Shared Widget Renderers: 365-Day Heatmap & Personal Bests
     ========================================================================= */
  function ensureHeatmapTooltip() {
    if (_hmTooltipEl) return _hmTooltipEl;
    _hmTooltipEl = document.createElement('div');
    _hmTooltipEl.className = 'dt-heatmap-tooltip';
    document.body.appendChild(_hmTooltipEl);
    return _hmTooltipEl;
  }

  function normalizeHeatmapMap(raw) {
    if (!raw || typeof raw !== 'object') return {};
    if (raw.days && typeof raw.days === 'object' && !Array.isArray(raw.days)) return raw.days;
    if (raw.heatmap && typeof raw.heatmap === 'object' && !Array.isArray(raw.heatmap)) return raw.heatmap;
    if (raw.data && typeof raw.data === 'object' && !Array.isArray(raw.data)) return raw.data;
    return raw;
  }

  async function renderHeatmap(containerId, username) {
    var el = typeof containerId === 'string' ? document.getElementById(containerId) : containerId;
    if (!el) return;

    el.innerHTML =
      '<div class="dt-skeleton dt-skeleton-line mb-2" style="width:45%;"></div>' +
      '<div class="dt-skeleton" style="height:108px;width:100%;"></div>';

    try {
      var url = username
        ? '/api_v14/heatmap/' + encodeURIComponent(username)
        : '/api_v14/heatmap';
      var resp = await fetch(url);
      if (!resp.ok) throw new Error('HTTP ' + resp.status);
      var json = await resp.json();
      var map = normalizeHeatmapMap(json);

      var today = new Date();
      today.setHours(0, 0, 0, 0);
      var start = new Date(today);
      start.setDate(start.getDate() - 364);
      // Align start back to Sunday so rows match Sun..Sat
      start.setDate(start.getDate() - start.getDay());

      var monthNames = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
      var cellsHtml = [];
      var monthLabels = [];
      var lastMonth = -1;
      var activeDays = 0;
      var totalMinutes = 0;
      var cur = new Date(start);
      var colIdx = 0;

      while (cur <= today) {
        if (cur.getDay() === 0) {
          var m = cur.getMonth();
          monthLabels.push(m !== lastMonth ? monthNames[m] : '');
          lastMonth = m;
          colIdx++;
        }
        var iso = cur.getFullYear() + '-' + String(cur.getMonth() + 1).padStart(2, '0') + '-' + String(cur.getDate()).padStart(2, '0');
        var rec = map[iso];
        var cnt = 0;
        var mins = 0;
        var dist = 0;
        if (rec && typeof rec === 'object') {
          cnt = Number(rec.count || rec.sessions || 0);
          mins = Number(rec.minutes || rec.time || 0);
          dist = Number(rec.distance || rec.km || 0);
        } else if (typeof rec === 'number') {
          cnt = rec;
        }
        if (cnt > 0 || mins > 0) {
          activeDays++;
          totalMinutes += mins;
        }

        var lvl = 0;
        if (mins >= 90 || cnt >= 3) lvl = 4;
        else if (mins >= 60 || cnt === 2) lvl = 3;
        else if (mins >= 30 || cnt === 1) lvl = 2;
        else if (mins > 0 || cnt > 0) lvl = 1;

        var tip = iso + (cnt > 0 || mins > 0
          ? (' • ' + (cnt || 1) + ' ครั้ง' + (mins ? ' (' + fmtNum(mins, 0) + ' นาที)' : '') + (dist ? ' • ' + fmtNum(dist, 1) + ' กม.' : ''))
          : ' • ไม่มีบันทึก');

        cellsHtml.push(
          '<div class="dt-heatmap-cell dt-hm-' + lvl + '" data-tip="' + escHtml(tip) + '" title="' + escHtml(tip) + '"></div>'
        );
        cur.setDate(cur.getDate() + 1);
      }

      var monthsHtml = monthLabels.map(function (lbl) {
        return '<span>' + escHtml(lbl) + '</span>';
      }).join('');

      el.innerHTML =
        '<div class="dt-heatmap-scroll">' +
          '<div class="dt-heatmap-inner">' +
            '<div class="dt-heatmap-months">' + monthsHtml + '</div>' +
            '<div class="dt-heatmap-body">' +
              '<div class="dt-heatmap-weekdays"><span></span><span>M</span><span></span><span>W</span><span></span><span>F</span><span></span></div>' +
              '<div class="dt-heatmap-grid">' + cellsHtml.join('') + '</div>' +
            '</div>' +
          '</div>' +
        '</div>' +
        '<div class="dt-heatmap-legend">' +
          '<span class="dt14-num"><strong>' + fmtNum(activeDays, 0) + '</strong> วันที่ออกกำลังกายในรอบ 365 วัน' +
            (totalMinutes > 0 ? ' • <strong>' + fmtNum(totalMinutes / 60, 1) + '</strong> ชม.' : '') +
          '</span>' +
          '<span class="dt-heatmap-scale">' +
            '<span>น้อย</span>' +
            '<span class="dt-heatmap-cell dt-hm-0"></span>' +
            '<span class="dt-heatmap-cell dt-hm-1"></span>' +
            '<span class="dt-heatmap-cell dt-hm-2"></span>' +
            '<span class="dt-heatmap-cell dt-hm-3"></span>' +
            '<span class="dt-heatmap-cell dt-hm-4"></span>' +
            '<span>มาก</span>' +
          '</span>' +
        '</div>';

      // Auto-scroll to newest (rightmost) weeks on mobile
      var scrollBox = el.querySelector('.dt-heatmap-scroll');
      if (scrollBox) scrollBox.scrollLeft = scrollBox.scrollWidth;

      // Floating tooltip on hover/tap
      var tipEl = ensureHeatmapTooltip();
      el.querySelectorAll('.dt-heatmap-cell[data-tip]').forEach(function (cell) {
        function showTip() {
          var rect = cell.getBoundingClientRect();
          tipEl.textContent = cell.getAttribute('data-tip') || '';
          tipEl.style.left = Math.round(rect.left + rect.width / 2) + 'px';
          tipEl.style.top = Math.round(rect.top) + 'px';
          tipEl.classList.add('show');
        }
        cell.addEventListener('mouseenter', showTip);
        cell.addEventListener('click', function () {
          showTip();
          haptic('light');
          setTimeout(function () { tipEl.classList.remove('show'); }, 2200);
        });
        cell.addEventListener('mouseleave', function () {
          tipEl.classList.remove('show');
        });
      });
    } catch (_) {
      el.innerHTML = '<div class="text-muted small py-2"><i class="bi bi-calendar3 me-1"></i>ไม่สามารถโหลด Heatmap 365 วันได้ในขณะนี้</div>';
    }
  }

  async function renderPersonalBests(containerId, username) {
    var el = typeof containerId === 'string' ? document.getElementById(containerId) : containerId;
    if (!el) return;

    el.innerHTML =
      '<div class="dt-pb-strip">' +
        '<div class="dt-skeleton" style="height:86px;"></div>' +
        '<div class="dt-skeleton" style="height:86px;"></div>' +
        '<div class="dt-skeleton" style="height:86px;"></div>' +
        '<div class="dt-skeleton" style="height:86px;"></div>' +
      '</div>';

    try {
      var url = '/api_v14/personal_bests' + (username ? ('?username=' + encodeURIComponent(username)) : '');
      var resp = await fetch(url);
      if (!resp.ok) throw new Error('HTTP ' + resp.status);
      var json = await resp.json();
      var d = (json && json.data) ? json.data : (json || {});

      var bestDist = d.best_distance != null ? d.best_distance : (d.max_distance || 0);
      var bestMin = d.best_duration != null ? d.best_duration : (d.max_minutes || d.best_minutes || 0);
      var bestSteps = d.best_steps != null ? d.best_steps : (d.max_daily_steps || 0);
      var longestStreak = d.longest_streak != null ? d.longest_streak : (d.best_streak || 0);
      var currentStreak = d.current_streak != null ? d.current_streak : 0;
      var lowestWeight = d.lowest_weight_90d != null ? d.lowest_weight_90d : d.lowest_weight;

      var cards = [
        {
          icon: 'bi-trophy-fill', bg: 'rgba(245,158,11,0.16)', color: '#d97706',
          val: fmtNum(bestDist, 1) + ' km', label: 'ระยะทางสูงสุด/ครั้ง', sub: d.best_distance_date || 'Personal Best'
        },
        {
          icon: 'bi-stopwatch-fill', bg: 'rgba(244,63,94,0.15)', color: '#e11d48',
          val: fmtNum(bestMin, 0) + ' นาที', label: 'เวลานานที่สุด/ครั้ง', sub: d.best_duration_date || 'Personal Best'
        },
        {
          icon: 'bi-footprints', bg: 'rgba(16,185,129,0.15)', color: '#059669',
          val: fmtNum(bestSteps, 0), label: 'ก้าวเดินสูงสุด/วัน', sub: d.best_steps_date || 'Daily Record'
        },
        {
          icon: 'bi-fire', bg: 'rgba(249,115,22,0.16)', color: '#ea580c',
          val: fmtNum(longestStreak, 0) + ' วัน', label: 'Streak สูงสุด', sub: 'ปัจจุบัน ' + fmtNum(currentStreak, 0) + ' วัน'
        }
      ];

      if (lowestWeight != null && Number(lowestWeight) > 0) {
        cards.push({
          icon: 'bi-heart-pulse-fill', bg: 'rgba(6,182,212,0.15)', color: '#0891b2',
          val: fmtNum(lowestWeight, 1) + ' kg', label: 'น้ำหนักต่ำสุด (90 วัน)', sub: 'Health PB'
        });
      }

      el.innerHTML = '<div class="dt-pb-strip">' + cards.map(function (c) {
        return '<div class="dt-pb-card">' +
          '<span class="dt-pb-icon" style="background:' + c.bg + ';color:' + c.color + ';"><i class="bi ' + c.icon + '"></i></span>' +
          '<div class="dt-pb-val">' + escHtml(c.val) + '</div>' +
          '<div class="dt-pb-label">' + escHtml(c.label) + '</div>' +
          '<div class="dt-pb-sub text-truncate">' + escHtml(c.sub) + '</div>' +
        '</div>';
      }).join('') + '</div>';
    } catch (_) {
      el.innerHTML = '<div class="text-muted small py-2"><i class="bi bi-trophy me-1"></i>ไม่สามารถโหลดสถิติ Personal Best ได้ในขณะนี้</div>';
    }
  }

  /* =========================================================================
     7. Public API & Initialization
     ========================================================================= */
  window.DTv14 = {
    haptic: haptic,
    openQuickLog: openQuickLog,
    closeQuickLog: closeQuickLog,
    openWeeklyWrapped: openWeeklyWrapped,
    renderHeatmap: renderHeatmap,
    renderPersonalBests: renderPersonalBests,
    flushOfflineQueue: flushOfflineQueue,
    getOfflineQueueCount: function () { return readOfflineQueue().length; }
  };

  document.addEventListener('DOMContentLoaded', function () {
    bindAutoHaptics();
    initPullToRefresh();
    initQuickLogSheet();
    initWeeklyWrappedActions();
    updateOfflinePillFromQueue();
  });

  window.addEventListener('online', function () {
    flushOfflineQueue();
  });

  window.addEventListener('offline', function () {
    updateOfflinePillFromQueue();
  });
})();
