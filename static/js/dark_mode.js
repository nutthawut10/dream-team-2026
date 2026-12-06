// Safe storage helpers (guards private browsing / restricted storage)
function dtGetStoredTheme() {
    try {
        return localStorage.getItem('theme');
    } catch (e) {
        return null;
    }
}

function dtSetStoredTheme(val) {
    try {
        localStorage.setItem('theme', val);
    } catch (e) {
        // ignore storage quota / privacy errors
    }
}

function dtUpdateMetaThemeColor(isDark) {
    var meta = document.querySelector('meta[name="theme-color"]');
    if (meta) {
        meta.setAttribute('content', isDark ? '#0b0e14' : '#f5f7fb');
    }
    var statusMeta = document.querySelector('meta[name="apple-mobile-web-app-status-bar-style"]');
    if (statusMeta) {
        statusMeta.setAttribute('content', isDark ? 'black-translucent' : 'default');
    }
}

// Apply theme immediately on root + body (prevents white FOUC on navigation)
(function () {
    if (dtGetStoredTheme() === 'dark-mode') {
        if (document.documentElement) {
            document.documentElement.classList.add('dark-mode');
            document.documentElement.setAttribute('data-theme', 'dark');
        }
        if (document.body) {
            document.body.classList.add('dark-mode');
        }
        dtUpdateMetaThemeColor(true);
    }
})();

document.addEventListener('DOMContentLoaded', function () {
    var toggleSwitch = document.querySelector('.theme-switch input[type="checkbox"]');
    var dockBtn = document.getElementById('floatingDarkModeBtn');

    function syncThemeUI(isDark) {
        if (toggleSwitch) {
            toggleSwitch.checked = isDark;
        }
        if (dockBtn) {
            var icon = dockBtn.querySelector('.dt-theme-icon');
            if (icon) {
                icon.className = isDark
                    ? 'bi bi-sun-fill dt-theme-icon'
                    : 'bi bi-moon-stars-fill dt-theme-icon';
            }
            dockBtn.setAttribute('aria-pressed', isDark ? 'true' : 'false');
        }
        var sheetIcon = document.getElementById('sheetThemeIcon');
        if (sheetIcon) {
            sheetIcon.className = isDark ? 'bi bi-sun-fill' : 'bi bi-moon-stars-fill';
        }
        var sheetSub = document.getElementById('sheetThemeSub');
        if (sheetSub) {
            sheetSub.textContent = isDark ? 'โหมดมืด (Dark)' : 'โหมดสว่าง (Light)';
        }
        dtUpdateMetaThemeColor(isDark);
    }

    function applyTheme(isDark, persist) {
        if (document.documentElement) {
            document.documentElement.classList.toggle('dark-mode', isDark);
            if (isDark) {
                document.documentElement.setAttribute('data-theme', 'dark');
            } else {
                document.documentElement.removeAttribute('data-theme');
            }
        }
        if (document.body) {
            document.body.classList.toggle('dark-mode', isDark);
        }
        if (persist !== false) {
            dtSetStoredTheme(isDark ? 'dark-mode' : 'light');
        }
        syncThemeUI(isDark);
        updateCharts(isDark);
        try {
            window.dispatchEvent(new CustomEvent('dt:theme-change', { detail: { isDark: isDark } }));
        } catch (e) {
            // ignore
        }
    }

    var initialDark = dtGetStoredTheme() === 'dark-mode'
        || (document.documentElement && document.documentElement.classList.contains('dark-mode'))
        || (document.body && document.body.classList.contains('dark-mode'));
    if (document.documentElement) {
        document.documentElement.classList.toggle('dark-mode', initialDark);
        if (initialDark) {
            document.documentElement.setAttribute('data-theme', 'dark');
        } else {
            document.documentElement.removeAttribute('data-theme');
        }
    }
    if (document.body) {
        document.body.classList.toggle('dark-mode', initialDark);
    }
    syncThemeUI(initialDark);
    updateCharts(initialDark);

    if (toggleSwitch) {
        toggleSwitch.addEventListener('change', function (e) {
            applyTheme(Boolean(e.target.checked), true);
        }, false);
    }

    if (dockBtn && dockBtn.dataset.themeBound !== '1') {
        dockBtn.dataset.themeBound = '1';
        dockBtn.addEventListener('click', function () {
            var nextDark = !(document.body && document.body.classList.contains('dark-mode'));
            applyTheme(nextDark, true);
        });
    }

    // Keep multiple open tabs synchronized
    window.addEventListener('storage', function (e) {
        if (e.key === 'theme') {
            applyTheme(e.newValue === 'dark-mode', false);
        }
    });

    document.addEventListener('chartsLoaded', function () {
        var isDark = Boolean(document.body && document.body.classList.contains('dark-mode'));
        updateCharts(isDark);
    });
});

function updateCharts(isDark) {
    if (typeof Chart === 'undefined') return;

    var textColor = isDark ? '#d1d5db' : '#64748b';
    var gridColor = isDark ? '#2d2d2d' : '#e2e8f0';

    if (Chart.defaults) {
        Chart.defaults.color = textColor;
        Chart.defaults.borderColor = gridColor;
    }

    if (!Chart.instances) return;

    var instances = Array.isArray(Chart.instances)
        ? Chart.instances
        : Object.keys(Chart.instances).map(function (k) { return Chart.instances[k]; });

    instances.forEach(function (instance) {
        if (!instance || !instance.options) return;
        try {
            var scales = instance.options.scales;
            if (scales) {
                if (scales.x) {
                    if (scales.x.ticks) scales.x.ticks.color = textColor;
                    if (scales.x.grid) scales.x.grid.color = 'transparent';
                    if (scales.x.title) scales.x.title.color = textColor;
                }
                if (scales.y) {
                    if (scales.y.ticks) scales.y.ticks.color = textColor;
                    if (scales.y.grid) scales.y.grid.color = gridColor;
                    if (scales.y.title) scales.y.title.color = textColor;
                }
                if (scales.y1) {
                    if (scales.y1.ticks && scales.y1.ticks.color !== '#10b981') scales.y1.ticks.color = textColor;
                    if (scales.y1.title && scales.y1.title.color !== '#10b981') scales.y1.title.color = textColor;
                }
                if (scales.r) {
                    if (scales.r.angleLines) scales.r.angleLines.color = gridColor;
                    if (scales.r.grid) scales.r.grid.color = gridColor;
                    if (scales.r.pointLabels) scales.r.pointLabels.color = textColor;
                    if (scales.r.ticks) scales.r.ticks.color = textColor;
                }
            }

            var plugins = instance.options.plugins;
            if (plugins) {
                if (plugins.legend && plugins.legend.labels) {
                    plugins.legend.labels.color = textColor;
                }
                if (plugins.title) {
                    plugins.title.color = textColor;
                }
            }

            instance.update('none');
        } catch (err) {
            // Never let a single chart instance break theme switching
        }
    });
}
