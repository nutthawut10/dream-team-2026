/* Modern Table Enhancer: Smart Sorters, Search Clear/Icon, Status Filter Pills */
(function () {
    'use strict';

    function stripHtml(val) {
        if (val === null || val === undefined) return '';
        var str = String(val);
        if (str.indexOf('<') !== -1) {
            var tmp = document.createElement('div');
            tmp.innerHTML = str;
            str = tmp.textContent || tmp.innerText || '';
        }
        return str.replace(/\s+/g, ' ').trim();
    }

    function parseNumeric(val) {
        var text = stripHtml(val).replace(/,/g, '');
        if (!text || text === '-' || text === '--') return null;
        var match = text.match(/[+-]?\d+(?:\.\d+)?/);
        if (!match) return null;
        var num = parseFloat(match[0]);
        return Number.isNaN(num) ? null : num;
    }

    window.dtStripHtml = stripHtml;

    window.dtNumericSorter = function (a, b) {
        var na = parseNumeric(a);
        var nb = parseNumeric(b);
        if (na === null && nb === null) return 0;
        if (na === null) return -1;
        if (nb === null) return 1;
        return na - nb;
    };

    window.dtTextSorter = function (a, b) {
        var ta = stripHtml(a);
        var tb = stripHtml(b);
        return ta.localeCompare(tb, undefined, { numeric: true, sensitivity: 'base' });
    };

    function enhanceSearchBox(container) {
        var searchBoxes = (container || document).querySelectorAll('.fixed-table-toolbar .search');
        searchBoxes.forEach(function (box) {
            var input = box.querySelector('input');
            if (!input || box.dataset.dtEnhanced === '1') return;
            box.dataset.dtEnhanced = '1';
            box.classList.add('dt-search-box');

            var icon = document.createElement('i');
            icon.className = 'bi bi-search dt-table-search-icon';
            icon.setAttribute('aria-hidden', 'true');
            box.appendChild(icon);

            var clearBtn = document.createElement('button');
            clearBtn.type = 'button';
            clearBtn.className = 'dt-table-search-clear d-none';
            clearBtn.setAttribute('aria-label', 'ล้างคำค้นหา');
            clearBtn.innerHTML = '<i class="bi bi-x-lg"></i>';
            box.appendChild(clearBtn);

            function syncClearVisibility() {
                clearBtn.classList.toggle('d-none', !input.value);
            }

            clearBtn.addEventListener('click', function () {
                input.value = '';
                syncClearVisibility();
                input.dispatchEvent(new Event('input', { bubbles: true }));
                input.dispatchEvent(new Event('keyup', { bubbles: true }));
                input.dispatchEvent(new Event('change', { bubbles: true }));
                if (window.jQuery) {
                    window.jQuery(input).trigger('keyup').trigger('search');
                }
                input.focus();
            });

            input.addEventListener('input', syncClearVisibility);
            syncClearVisibility();
        });
    }

    function enhanceCustomSearchInputs() {
        document.querySelectorAll('.dt-custom-search-wrap').forEach(function (wrap) {
            var input = wrap.querySelector('input');
            var clearBtn = wrap.querySelector('.dt-table-search-clear');
            if (!input || !clearBtn || wrap.dataset.dtEnhanced === '1') return;
            wrap.dataset.dtEnhanced = '1';

            function syncClear() {
                clearBtn.classList.toggle('d-none', !input.value);
            }
            clearBtn.addEventListener('click', function () {
                input.value = '';
                syncClear();
                input.dispatchEvent(new Event('input', { bubbles: true }));
                input.dispatchEvent(new Event('keyup', { bubbles: true }));
                if (window.jQuery) {
                    window.jQuery(input).trigger('keyup').trigger('search');
                }
                input.focus();
            });
            input.addEventListener('input', syncClear);
            syncClear();
        });
    }

    function initFilterPills() {
        document.querySelectorAll('.dt-filter-pills[data-table-target]').forEach(function (group) {
            if (group.dataset.dtBound === '1') return;
            group.dataset.dtBound = '1';

            var targetSelector = group.getAttribute('data-table-target');
            var filterField = group.getAttribute('data-filter-field') || 'status';

            group.addEventListener('click', function (e) {
                var btn = e.target.closest('.dt-filter-pill');
                if (!btn) return;

                group.querySelectorAll('.dt-filter-pill').forEach(function (b) {
                    b.classList.remove('active');
                });
                btn.classList.add('active');

                var val = btn.getAttribute('data-filter-value') || 'all';
                if (!window.jQuery) return;
                var $tbl = window.jQuery(targetSelector);
                if (!$tbl.length || typeof $tbl.bootstrapTable !== 'function') return;

                if (val === 'all') {
                    $tbl.bootstrapTable('filterBy', {});
                } else {
                    var filterObj = {};
                    filterObj[filterField] = val;
                    $tbl.bootstrapTable('filterBy', filterObj, {
                        filterAlgorithm: function (row, filters) {
                            var target = (filters[filterField] || '').toLowerCase().trim();
                            var cellText = stripHtml(row[filterField]).toLowerCase().trim();
                            if (!target) return true;

                            function classifyStatus(s) {
                                if (!s) return '';
                                if (s.indexOf('ไม่ผ่าน') !== -1 || s.indexOf('ไม่อนุมัติ') !== -1 || /\brejected?\b/.test(s)) return 'rejected';
                                if (/\binactive\b/.test(s) || s.indexOf('ระงับ') !== -1 || s.indexOf('ปิดใช้งาน') !== -1) return 'inactive';
                                if (s.indexOf('ผ่าน') !== -1 || s.indexOf('อนุมัติ') !== -1 || /\bapproved?\b/.test(s)) return 'approved';
                                if (s.indexOf('รอ') !== -1 || /\bpending\b/.test(s)) return 'pending';
                                if (s.indexOf('ร่าง') !== -1 || /\bdraft\b/.test(s)) return 'draft';
                                if (/\bactive\b/.test(s) || s.indexOf('ใช้งาน') !== -1 || s.indexOf('ปกติ') !== -1) return 'active';
                                return '';
                            }

                            var tCat = classifyStatus(target);
                            if (tCat) {
                                return classifyStatus(cellText) === tCat;
                            }
                            return cellText === target || cellText.indexOf(target) !== -1;
                        }
                    });
                }
            });
        });
    }

    function runAllEnhancements() {
        enhanceSearchBox(document);
        enhanceCustomSearchInputs();
        initFilterPills();
    }

    document.addEventListener('DOMContentLoaded', function () {
        runAllEnhancements();
        setTimeout(runAllEnhancements, 200);
        setTimeout(runAllEnhancements, 600);

        if (window.jQuery) {
            window.jQuery(document).on('post-header.bs.table post-body.bs.table all.bs.table', function () {
                runAllEnhancements();
            });
        }
    });
})();
