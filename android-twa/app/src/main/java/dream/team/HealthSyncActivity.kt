package dream.team

import android.animation.ObjectAnimator
import android.content.Intent
import android.content.pm.PackageManager
import android.content.res.Configuration
import android.graphics.Color
import android.graphics.Typeface
import android.graphics.drawable.ClipDrawable
import android.graphics.drawable.GradientDrawable
import android.graphics.drawable.LayerDrawable
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.SystemClock
import android.provider.Settings
import android.text.TextUtils
import android.util.TypedValue
import android.view.Gravity
import android.view.View
import android.view.animation.DecelerateInterpolator
import android.widget.Button
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.ProgressBar
import android.widget.ScrollView
import android.widget.TextView
import androidx.appcompat.app.AppCompatActivity
import androidx.core.content.ContextCompat
import androidx.core.content.res.ResourcesCompat
import androidx.core.view.ViewCompat
import androidx.core.view.WindowCompat
import androidx.core.view.WindowInsetsCompat
import androidx.health.connect.client.HealthConnectClient
import androidx.health.connect.client.PermissionController
import androidx.health.connect.client.aggregate.AggregateMetric
import androidx.health.connect.client.permission.HealthPermission
import androidx.health.connect.client.records.DistanceRecord
import androidx.health.connect.client.records.ExerciseSessionRecord
import androidx.health.connect.client.records.StepsRecord
import androidx.health.connect.client.records.TotalCaloriesBurnedRecord
import androidx.health.connect.client.request.AggregateRequest
import androidx.health.connect.client.request.ReadRecordsRequest
import androidx.health.connect.client.time.TimeRangeFilter
import androidx.lifecycle.lifecycleScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import kotlinx.coroutines.withTimeout
import org.json.JSONArray
import org.json.JSONObject
import java.io.BufferedReader
import java.io.InputStreamReader
import java.io.OutputStreamWriter
import java.net.HttpURLConnection
import java.net.URL
import java.time.Instant
import java.time.LocalDate
import java.time.ZoneId
import java.time.temporal.ChronoUnit
import kotlin.math.max
import kotlin.math.roundToInt

class HealthSyncActivity : AppCompatActivity() {

    private val permSteps = HealthPermission.getReadPermission(StepsRecord::class)
    private val permExercise = HealthPermission.getReadPermission(ExerciseSessionRecord::class)
    private val permDistance = HealthPermission.getReadPermission(DistanceRecord::class)
    private val permCalories = HealthPermission.getReadPermission(TotalCaloriesBurnedRecord::class)

    private val permissions = HealthConnectFullReader.ALL_READ_PERMISSIONS

    private data class SourceOption(
        val key: String,
        val icon: String,
        val label: String,
        val sub: String,
        val colorHex: String,
        val packages: List<String>,
        val setupTip: String
    )

    private val sourceOptions = listOf(
        SourceOption(
            "all", "✦", "ทุกแอป (All)", "Health Connect Hub", "#2563EB",
            emptyList(),
            "อ่านข้อมูลก้าวเดิน & การออกกำลังกาย 7 วันล่าสุดจากทุกแอปสุขภาพที่เชื่อมไว้กับ Health Connect ในเครื่อง"
        ),
        SourceOption(
            "samsung", "◉", "Samsung Health", "Galaxy Watch / Phone", "#1D4ED8",
            listOf("com.sec.android.app.shealth"),
            "เปิดแอป Samsung Health → เมนู (⋮) → การตั้งค่า → Health Connect → กดอนุญาตทั้งหมด (Allow all) 1 ครั้ง แล้วกลับมาซิงก์"
        ),
        SourceOption(
            "huawei", "◈", "Huawei Health", "Watch GT / Fit / Band", "#EF4444",
            listOf("com.huawei.health"),
            "เปิด Huawei Health → ฉัน → การจัดการความเป็นส่วนตัว → แชร์ข้อมูลและการอนุญาต → เปิดเชื่อม Health Connect"
        ),
        SourceOption(
            "googlefit", "♥", "Google Fit", "Wear OS / Android", "#0284C7",
            listOf("com.google.android.apps.fitness"),
            "เปิด Google Fit → โปรไฟล์ → การตั้งค่า → เปิด 'ซิงก์ Fit กับ Health Connect'"
        ),
        SourceOption(
            "garmin", "◆", "Garmin Connect", "Forerunner / Venu", "#0EA5E9",
            listOf("com.garmin.android.apps.connectmobile"),
            "เปิด Garmin Connect → Settings → Connected Apps → เปิดแชร์เข้า Health Connect"
        ),
        SourceOption(
            "strava", "⚡", "Strava", "Running / Cycling", "#F97316",
            listOf("com.strava"),
            "เปิด Strava → Settings → Health Connect / Link Other Services แล้วเปิดอนุญาต"
        ),
        SourceOption(
            "withings", "◉", "Withings", "Body+ / ScanWatch", "#0284C7",
            listOf("com.withings.wiscale2"),
            "เปิดแอป Withings → Share (หรือ Profile → Settings) → Health Connect → กดเปิดอนุญาตน้ำหนัก, ไขมัน, ชีพจร, ความดัน และการนอน แล้วกลับมาซิงก์"
        ),
        SourceOption(
            "zepplife", "◎", "Zepp Life", "Mi Band / Mi Scale", "#F97316",
            listOf("com.xiaomi.hm.health", "com.huami.watch.hmwatchmanager"),
            "เปิดแอป Zepp Life → โปรไฟล์ → เพิ่มบัญชี (Add accounts) → Health Connect หรือ Google Fit (แล้วเปิดซิงก์ Fit เข้า Health Connect) จากนั้นกลับมาซิงก์"
        ),
        SourceOption(
            "xiaomi", "◎", "Mi / Zepp", "Xiaomi Band / Amazfit", "#F59E0B",
            listOf("com.xiaomi.wearable", "com.mi.health", "com.xiaomi.hm.health", "com.huami.watch.hmwatchmanager"),
            "เปิด Mi Fitness / Zepp / Zepp Life → โปรไฟล์ → Connected Apps → เปิดเชื่อม Health Connect"
        ),
        SourceOption(
            "fitbit", "❖", "Fitbit / อื่นๆ", "Fitbit / OHealth", "#0D9488",
            listOf("com.fitbit.FitbitMobile", "com.heytap.health"),
            "เปิดแอป Fitbit / OHealth → Settings → Health Connect เพื่อแชร์ก้าวเดินและกิจกรรม"
        )
    )

    private var selectedSourceKey: String = "all"
    private val chipViews = mutableMapOf<String, LinearLayout>()
    private val chipChecks = mutableMapOf<String, TextView>()
    private val stepPillViews = mutableListOf<TextView>()
    private val permChipViews = mutableMapOf<String, TextView>()

    private var fontReg: Typeface? = null
    private var fontSemi: Typeface? = null
    private var fontBold: Typeface? = null
    private var isDark: Boolean = false
    private var appVersionName: String = "1.3.0"
    private var progressAnimator: ObjectAnimator? = null

    private lateinit var rootContainer: LinearLayout
    private lateinit var statusDot: View
    private lateinit var statusBadge: TextView
    private lateinit var progressPctText: TextView
    private lateinit var statusView: TextView
    private lateinit var detailView: TextView
    private lateinit var progressBar: ProgressBar
    private lateinit var statsRow: LinearLayout
    private lateinit var statStepsVal: TextView
    private lateinit var statDistVal: TextView
    private lateinit var statWkVal: TextView
    private lateinit var primaryBtn: Button
    private lateinit var secondaryBtn: Button
    private lateinit var helperTitle: TextView
    private lateinit var helperDesc: TextView
    private lateinit var helperLaunchAppBtn: Button
    private lateinit var helperHcDataBtn: Button

    private var syncToken: String = ""
    private var apiEndpoint: String = "https://dreamteam.nutthawut.dev/api_health_sync/push"

    private var initJob: Job? = null
    private var syncJob: Job? = null
    @Volatile private var isSyncing: Boolean = false
    @Volatile private var awaitingPermissionReturn: Boolean = false
    @Volatile private var wasPausedForPermission: Boolean = false
    @Volatile private var awaitingSettingsReturn: Boolean = false
    @Volatile private var awaitingExternalAppReturn: Boolean = false
    private var permLaunchAtMs: Long = 0L

    private val requestPermissionsLauncher = registerForActivityResult(
        PermissionController.createRequestPermissionResultContract()
    ) { returnedGranted ->
        initJob?.cancel()
        val elapsed = SystemClock.elapsedRealtime() - permLaunchAtMs
        val wasSuppressed = returnedGranted.isEmpty() && elapsed < 900L && !wasPausedForPermission
        awaitingPermissionReturn = false
        wasPausedForPermission = false
        isSyncing = false

        postDiag("perm_callback", "elapsed=${elapsed}ms returned=${returnedGranted.size} suppressed=$wasSuppressed")
        if (wasSuppressed) {
            lifecycleScope.launch {
                val effective = queryEffectivePermissions()
                updatePermChips(effective)
                if (effective.contains(permSteps) || effective.contains(permExercise)) {
                    runHealthConnectSync(effective)
                } else {
                    showPermissionGuide(true)
                }
            }
        } else {
            handlePostPermissionReturn(returnedGranted)
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)

        isDark = (resources.configuration.uiMode and Configuration.UI_MODE_NIGHT_MASK) == Configuration.UI_MODE_NIGHT_YES
        appVersionName = HealthConnectFullReader.resolveAppVersion(this)

        fontReg = ResourcesCompat.getFont(this, R.font.prompt_regular)
        fontSemi = ResourcesCompat.getFont(this, R.font.prompt_semibold)
        fontBold = ResourcesCompat.getFont(this, R.font.prompt_bold)

        applySystemBarTheme()
        parseIntentParams(intent)
        buildDreamTeamUi()
        updateChipSelection()

        primaryBtn.isEnabled = false
        primaryBtn.text = "กำลังตรวจสอบสิทธิ์..."
        postDiag("open", "app=$selectedSourceKey api=$apiEndpoint")

        initJob = lifecycleScope.launch {
            val granted = queryEffectivePermissions()
            updatePermChips(granted)
            primaryBtn.isEnabled = true
            if (syncToken.isNotBlank() && (granted.contains(permSteps) || granted.contains(permExercise))) {
                runHealthConnectSync(granted)
            } else {
                setProgressUi(12, 0, "พร้อมเชื่อมต่อ Health Connect", "เลือกแอปสุขภาพด้านล่าง แล้วแตะปุ่มเพื่ออนุญาตสิทธิ์และซิงก์เข้า Dream Team")
                setBadge("พร้อมเชื่อมต่อ", "#FFFFFF", "#1E3A8A")
                primaryBtn.text = "อนุญาตสิทธิ์ & ซิงก์ข้อมูลเลย"
                primaryBtn.visibility = View.VISIBLE
                primaryBtn.setOnClickListener { startSyncFlow() }
            }
        }
    }

    override fun onPause() {
        super.onPause()
        if (awaitingPermissionReturn) {
            wasPausedForPermission = true
        }
    }

    override fun onResume() {
        super.onResume()
        if (awaitingPermissionReturn && wasPausedForPermission && !isSyncing) {
            lifecycleScope.launch {
                delay(450)
                if (awaitingPermissionReturn && !isSyncing) {
                    awaitingPermissionReturn = false
                    wasPausedForPermission = false
                    handlePostPermissionReturn(emptySet())
                }
            }
        } else if (!isSyncing && !awaitingPermissionReturn) {
            val fromSettings = awaitingSettingsReturn || awaitingExternalAppReturn
            awaitingSettingsReturn = false
            awaitingExternalAppReturn = false
            lifecycleScope.launch {
                val granted = queryEffectivePermissions()
                updatePermChips(granted)
                if (fromSettings && !isSyncing) {
                    if (granted.contains(permSteps) || granted.contains(permExercise)) {
                        if (syncToken.isNotBlank()) {
                            runHealthConnectSync(granted)
                        } else {
                            setProgressUi(38, 1, "เปิดสิทธิ์ Health Connect สำเร็จ!", "กลับเข้าหน้าเว็บ Dream Team แล้วกด 'ซิงก์จากมือถือ'")
                            setBadge("เปิดสิทธิ์แล้ว ✓", "#10B981", "#FFFFFF")
                        }
                    } else {
                        showPermissionGuide(false)
                    }
                }
            }
        }
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        parseIntentParams(intent)
        updateChipSelection()
        if (syncToken.isNotBlank() && !isSyncing) {
            startSyncFlow()
        }
    }

    override fun onDestroy() {
        progressAnimator?.cancel()
        progressAnimator = null
        super.onDestroy()
    }

    private fun applySystemBarTheme() {
        try {
            WindowCompat.setDecorFitsSystemWindows(window, false)
            if (Build.VERSION.SDK_INT < Build.VERSION_CODES.VANILLA_ICE_CREAM) {
                @Suppress("DEPRECATION")
                window.statusBarColor = Color.TRANSPARENT
                @Suppress("DEPRECATION")
                window.navigationBarColor = Color.TRANSPARENT
            }
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
                window.isNavigationBarContrastEnforced = false
            }
            WindowCompat.getInsetsController(window, window.decorView)?.apply {
                isAppearanceLightStatusBars = !isDark
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O_MR1) {
                    isAppearanceLightNavigationBars = !isDark
                }
            }
        } catch (_: Exception) {}
    }

    private fun parseIntentParams(intent: Intent?) {
        val data: Uri? = intent?.data
        val tok = data?.getQueryParameter("token")
        if (!tok.isNullOrBlank()) {
            syncToken = tok.trim()
        } else if (syncToken.isBlank()) {
            val savedTok = HealthSyncPrefs.getToken(this)
            if (savedTok.isNotBlank()) syncToken = savedTok
        }
        val customApi = data?.getQueryParameter("api")
        if (!customApi.isNullOrBlank()) {
            apiEndpoint = sanitizeApiUrl(customApi)
        } else {
            val savedApi = HealthSyncPrefs.getEndpoint(this)
            if (savedApi.startsWith("https://")) apiEndpoint = savedApi
        }
        val appParam = data?.getQueryParameter("app")?.lowercase()
        if (!appParam.isNullOrBlank() && sourceOptions.any { it.key == appParam }) {
            selectedSourceKey = appParam
        }
        if (syncToken.isNotBlank()) {
            HealthSyncPrefs.saveConfig(this, syncToken, apiEndpoint, selectedSourceKey)
            HealthAutoSyncScheduler.schedule(this)
        }
    }

    private fun sanitizeApiUrl(raw: String): String {
        val trimmed = raw.trim()
        if (!trimmed.startsWith("http://") && !trimmed.startsWith("https://")) {
            return apiEndpoint
        }
        if (trimmed.startsWith("http://")) {
            val low = trimmed.lowercase()
            val isLocal = low.startsWith("http://localhost") ||
                low.startsWith("http://127.0.0.1") ||
                low.startsWith("http://10.0.2.2")
            if (!isLocal) {
                return "https://" + trimmed.removePrefix("http://")
            }
        }
        return trimmed
    }

    private fun diagEndpoint(): String {
        return if (apiEndpoint.endsWith("/push")) {
            apiEndpoint.removeSuffix("/push") + "/diag"
        } else {
            "https://dreamteam.nutthawut.dev/api_health_sync/diag"
        }
    }

    private suspend fun queryEffectivePermissions(): Set<String> {
        val result = mutableSetOf<String>()
        for (p in permissions) {
            try {
                if (ContextCompat.checkSelfPermission(this, p) == PackageManager.PERMISSION_GRANTED) {
                    result.add(p)
                }
            } catch (_: Exception) {}
        }
        try {
            val availability = HealthConnectClient.getSdkStatus(this)
            if (availability == HealthConnectClient.SDK_AVAILABLE) {
                val client = HealthConnectClient.getOrCreate(this)
                val ipcGranted = withContext(Dispatchers.IO) {
                    withTimeout(4500L) { client.permissionController.getGrantedPermissions() }
                }
                result.addAll(ipcGranted)
            }
        } catch (_: Exception) {}
        return result
    }

    private fun handlePostPermissionReturn(returnedGranted: Set<String>) {
        if (isSyncing) return
        isSyncing = true
        setProgressUi(25, 1, "กำลังยืนยันสิทธิ์ Health Connect...", "ตรวจสอบสิทธิ์ที่อนุญาตจากระบบ Android")

        syncJob?.cancel()
        syncJob = lifecycleScope.launch {
            var effective = (returnedGranted + queryEffectivePermissions()).toSet()
            val waits = longArrayOf(450L, 900L)
            for (w in waits) {
                if (effective.contains(permSteps) || effective.contains(permExercise)) break
                delay(w)
                effective = (returnedGranted + queryEffectivePermissions()).toSet()
            }
            updatePermChips(effective)

            if (effective.contains(permSteps) || effective.contains(permExercise)) {
                isSyncing = false
                runHealthConnectSync(effective)
            } else {
                postDiag("perm_denied", "effective=${effective.size}")
                showPermissionGuide(false)
            }
        }
    }

    private fun dp(v: Int): Int = TypedValue.applyDimension(
        TypedValue.COMPLEX_UNIT_DIP, v.toFloat(), resources.displayMetrics
    ).roundToInt()

    private fun isNarrowScreen(): Boolean {
        val widthDp = resources.displayMetrics.widthPixels / resources.displayMetrics.density
        return widthDp < 380f
    }

    private fun roundedBg(fillHex: String, radiusDp: Int, strokeHex: String? = null, strokeDp: Int = 1): GradientDrawable {
        return GradientDrawable().apply {
            shape = GradientDrawable.RECTANGLE
            cornerRadius = dp(radiusDp).toFloat()
            setColor(Color.parseColor(fillHex))
            if (strokeHex != null) setStroke(dp(strokeDp), Color.parseColor(strokeHex))
        }
    }

    private fun roundedRgbaBg(fillColor: Int, radiusDp: Int, strokeColor: Int? = null, strokeDp: Int = 1): GradientDrawable {
        return GradientDrawable().apply {
            shape = GradientDrawable.RECTANGLE
            cornerRadius = dp(radiusDp).toFloat()
            setColor(fillColor)
            if (strokeColor != null) setStroke(dp(strokeDp), strokeColor)
        }
    }

    private fun gradientBg(startHex: String, midHex: String?, endHex: String, radiusDp: Int, strokeColor: Int? = null): GradientDrawable {
        val colors = if (midHex != null) {
            intArrayOf(Color.parseColor(startHex), Color.parseColor(midHex), Color.parseColor(endHex))
        } else {
            intArrayOf(Color.parseColor(startHex), Color.parseColor(endHex))
        }
        return GradientDrawable(GradientDrawable.Orientation.TL_BR, colors).apply {
            cornerRadius = dp(radiusDp).toFloat()
            if (strokeColor != null) setStroke(dp(1), strokeColor)
        }
    }

    private fun buildDreamTeamProgressDrawable(): LayerDrawable {
        val track = roundedRgbaBg(Color.argb(56, 255, 255, 255), 99)
        val fillGrad = GradientDrawable(
            GradientDrawable.Orientation.LEFT_RIGHT,
            intArrayOf(Color.parseColor("#34D399"), Color.parseColor("#38BDF8"))
        ).apply {
            cornerRadius = dp(99).toFloat()
        }
        val clip = ClipDrawable(fillGrad, Gravity.START, ClipDrawable.HORIZONTAL)
        val ld = LayerDrawable(arrayOf(track, clip))
        ld.setId(0, android.R.id.background)
        ld.setId(1, android.R.id.progress)
        return ld
    }

    private fun buildDreamTeamUi() {
        val narrow = isNarrowScreen()
        val hPad = dp(if (narrow) 14 else 18)

        val pageBg = if (isDark) "#0B1120" else "#F2F5FA"
        val cardBg = if (isDark) "#162032" else "#FFFFFF"
        val cardBorder = if (isDark) "#27354D" else "#E2E8F0"
        val titleColor = if (isDark) "#F8FAFC" else "#0F172A"
        val mutedColor = if (isDark) "#94A3B8" else "#64748B"

        val scroll = ScrollView(this).apply {
            isFillViewport = true
            setBackgroundColor(Color.parseColor(pageBg))
        }

        rootContainer = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(hPad, dp(14), hPad, dp(24))
        }

        ViewCompat.setOnApplyWindowInsetsListener(rootContainer) { v, insets ->
            val bars = insets.getInsets(WindowInsetsCompat.Type.systemBars())
            v.setPadding(hPad, bars.top + dp(10), hPad, bars.bottom + dp(22))
            insets
        }

        // 1. Dream Team 2027 Brand Header Bar
        val topBar = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(dp(12), dp(10), dp(12), dp(10))
            background = roundedBg(cardBg, 20, cardBorder, 1)
            elevation = dp(2).toFloat()
        }
        val appIcon = ImageView(this).apply {
            setImageResource(R.mipmap.ic_launcher)
            scaleType = ImageView.ScaleType.CENTER_CROP
            background = roundedBg("#EFF6FF", 10)
            setPadding(dp(2), dp(2), dp(2), dp(2))
        }
        val titleWrap = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(10), 0, dp(8), 0)
        }
        val topTitle = TextView(this).apply {
            text = "Dream Team 2027"
            typeface = fontBold
            setTextColor(Color.parseColor(titleColor))
            textSize = if (narrow) 14.5f else 16f
            maxLines = 1
            ellipsize = TextUtils.TruncateAt.END
        }
        val topSub = TextView(this).apply {
            text = "HEALTH CONNECT • v$appVersionName"
            typeface = fontSemi
            setTextColor(Color.parseColor(if (isDark) "#60A5FA" else "#2563EB"))
            textSize = if (narrow) 10f else 11f
            maxLines = 1
            ellipsize = TextUtils.TruncateAt.END
        }
        titleWrap.addView(topTitle)
        titleWrap.addView(topSub)

        statusDot = View(this).apply {
            background = roundedBg("#10B981", 99)
        }

        val backPill = TextView(this).apply {
            text = "‹ กลับ"
            typeface = fontSemi
            setTextColor(Color.parseColor(if (isDark) "#93C5FD" else "#2563EB"))
            textSize = 12f
            setPadding(dp(11), dp(6), dp(11), dp(6))
            background = roundedBg(if (isDark) "#252B3B" else "#EFF6FF", 99)
            setOnClickListener { finish() }
        }

        topBar.addView(appIcon, LinearLayout.LayoutParams(dp(36), dp(36)))
        topBar.addView(titleWrap, LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f))
        topBar.addView(statusDot, LinearLayout.LayoutParams(dp(8), dp(8)).apply { rightMargin = dp(8) })
        topBar.addView(backPill, LinearLayout.LayoutParams(LinearLayout.LayoutParams.WRAP_CONTENT, LinearLayout.LayoutParams.WRAP_CONTENT))
        rootContainer.addView(topBar, LinearLayout.LayoutParams(
            LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT
        ).apply { bottomMargin = dp(12) })

        // 2. Signature Dream Team Royal Blue -> Teal Hero Sync Card
        val heroCard = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(if (narrow) 15 else 20), dp(16), dp(if (narrow) 15 else 20), dp(16))
            background = gradientBg("#1E3A8A", "#2563EB", "#0D9488", 24, Color.argb(45, 255, 255, 255))
            elevation = dp(6).toFloat()
        }

        val badgeRow = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
        }
        statusBadge = TextView(this).apply {
            text = "พร้อมเชื่อมต่อ"
            typeface = fontBold
            setTextColor(Color.parseColor("#1E3A8A"))
            textSize = 10.5f
            setPadding(dp(11), dp(4), dp(11), dp(4))
            background = roundedBg("#FFFFFF", 99)
        }
        progressPctText = TextView(this).apply {
            text = "10%"
            typeface = fontBold
            setTextColor(Color.WHITE)
            textSize = 13.5f
            gravity = Gravity.END
        }
        badgeRow.addView(statusBadge, LinearLayout.LayoutParams(LinearLayout.LayoutParams.WRAP_CONTENT, LinearLayout.LayoutParams.WRAP_CONTENT))
        badgeRow.addView(progressPctText, LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f))
        heroCard.addView(badgeRow, LinearLayout.LayoutParams(
            LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT
        ).apply { bottomMargin = dp(10) })

        progressBar = ProgressBar(this, null, android.R.attr.progressBarStyleHorizontal).apply {
            max = 100
            progress = 10
            progressDrawable = buildDreamTeamProgressDrawable()
        }
        heroCard.addView(progressBar, LinearLayout.LayoutParams(
            LinearLayout.LayoutParams.MATCH_PARENT, dp(8)
        ).apply { bottomMargin = dp(10) })

        // 3-Step Visual Stepper Row
        val stepperRow = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
        }
        stepPillViews.clear()
        val stepLabels = listOf("1. เปิดสิทธิ์", "2. ดึงข้อมูล", "3. บันทึกเว็บ")
        for (i in stepLabels.indices) {
            val pill = TextView(this).apply {
                text = stepLabels[i]
                typeface = fontSemi
                textSize = if (narrow) 10f else 11f
                gravity = Gravity.CENTER
                maxLines = 1
                ellipsize = TextUtils.TruncateAt.END
                setPadding(dp(6), dp(4), dp(6), dp(4))
                setTextColor(Color.argb(215, 255, 255, 255))
                background = roundedRgbaBg(Color.argb(38, 255, 255, 255), 99, Color.argb(55, 255, 255, 255))
            }
            stepPillViews.add(pill)
            stepperRow.addView(pill, LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f).apply {
                if (i < 2) rightMargin = dp(6)
            })
        }
        heroCard.addView(stepperRow, LinearLayout.LayoutParams(
            LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT
        ).apply { bottomMargin = dp(12) })

        statusView = TextView(this).apply {
            text = "พร้อมเชื่อมต่อ Health Connect"
            typeface = fontBold
            setTextColor(Color.WHITE)
            textSize = if (narrow) 15f else 16.5f
        }
        heroCard.addView(statusView, LinearLayout.LayoutParams(
            LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT
        ).apply { bottomMargin = dp(3) })

        detailView = TextView(this).apply {
            text = "แตะปุ่มด้านล่างเพื่ออนุญาตสิทธิ์และซิงก์ก้าวเดิน + กิจกรรม"
            typeface = fontReg
            setTextColor(Color.argb(230, 241, 245, 249))
            textSize = if (narrow) 11.5f else 12.5f
        }
        heroCard.addView(detailView, LinearLayout.LayoutParams(
            LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT
        ).apply { bottomMargin = dp(11) })

        // 4 Permission Chips
        val permRow = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
        }
        permChipViews.clear()
        val permMeta = listOf(
            Pair(permSteps, "Steps"),
            Pair(permExercise, "Exercise"),
            Pair(permDistance, "Dist"),
            Pair(permCalories, "Kcal")
        )
        for (i in permMeta.indices) {
            val (pKey, pLbl) = permMeta[i]
            val chip = TextView(this).apply {
                text = "○ $pLbl"
                typeface = fontSemi
                textSize = if (narrow) 9.5f else 10.5f
                gravity = Gravity.CENTER
                maxLines = 1
                setPadding(dp(4), dp(4), dp(4), dp(4))
                setTextColor(Color.argb(215, 255, 255, 255))
                background = roundedRgbaBg(Color.argb(32, 15, 23, 42), 10, Color.argb(60, 255, 255, 255))
            }
            permChipViews[pKey] = chip
            permRow.addView(chip, LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f).apply {
                if (i < permMeta.lastIndex) rightMargin = dp(5)
            })
        }
        heroCard.addView(permRow, LinearLayout.LayoutParams(
            LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT
        ).apply { bottomMargin = dp(12) })

        // 3-Metric Result Strip
        statsRow = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            visibility = View.GONE
        }
        fun makeStatTile(label: String): Pair<LinearLayout, TextView> {
            val box = LinearLayout(this).apply {
                orientation = LinearLayout.VERTICAL
                gravity = Gravity.CENTER
                setPadding(dp(6), dp(9), dp(6), dp(9))
                background = roundedRgbaBg(Color.argb(46, 15, 23, 42), 14, Color.argb(75, 255, 255, 255))
            }
            val valTv = TextView(this).apply {
                text = "0"
                typeface = fontBold
                setTextColor(Color.WHITE)
                textSize = if (narrow) 13.5f else 15f
                maxLines = 1
                ellipsize = TextUtils.TruncateAt.END
            }
            val lblTv = TextView(this).apply {
                text = label
                typeface = fontReg
                setTextColor(Color.argb(215, 226, 232, 240))
                textSize = 10f
                maxLines = 1
            }
            box.addView(valTv)
            box.addView(lblTv)
            return Pair(box, valTv)
        }
        val (b1, t1) = makeStatTile("ก้าววันนี้")
        val (b2, t2) = makeStatTile("ระยะทาง")
        val (b3, t3) = makeStatTile("กิจกรรม")
        statStepsVal = t1; statDistVal = t2; statWkVal = t3
        statsRow.addView(b1, LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f).apply { rightMargin = dp(6) })
        statsRow.addView(b2, LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f).apply { rightMargin = dp(6) })
        statsRow.addView(b3, LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f))
        heroCard.addView(statsRow, LinearLayout.LayoutParams(
            LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT
        ).apply { bottomMargin = dp(12) })

        // Primary White/Emerald CTA Button inside Dream Team Hero Card
        primaryBtn = Button(this).apply {
            text = "อนุญาตสิทธิ์ & ซิงก์ข้อมูลเลย"
            typeface = fontBold
            setTextColor(Color.parseColor("#1E3A8A"))
            textSize = if (narrow) 13.5f else 14.5f
            isAllCaps = false
            background = roundedBg("#FFFFFF", 99)
            setPadding(dp(16), dp(11), dp(16), dp(11))
            setOnClickListener { startSyncFlow() }
        }
        heroCard.addView(primaryBtn, LinearLayout.LayoutParams(
            LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT
        ).apply { bottomMargin = dp(8) })

        val utilRow = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
        }
        secondaryBtn = Button(this).apply {
            text = "กลับเข้า Dream Team"
            typeface = fontSemi
            setTextColor(Color.WHITE)
            textSize = if (narrow) 11.5f else 12.5f
            isAllCaps = false
            background = roundedRgbaBg(Color.argb(42, 255, 255, 255), 99, Color.argb(90, 255, 255, 255))
            setPadding(dp(10), dp(8), dp(10), dp(8))
            setOnClickListener { finish() }
        }
        val manageBtn = Button(this).apply {
            text = "ตั้งค่าสิทธิ์ HC"
            typeface = fontSemi
            setTextColor(Color.WHITE)
            textSize = if (narrow) 11.5f else 12.5f
            isAllCaps = false
            background = roundedRgbaBg(Color.argb(42, 15, 23, 42), 99, Color.argb(90, 255, 255, 255))
            setPadding(dp(10), dp(8), dp(10), dp(8))
            setOnClickListener { openManagePermissions() }
        }
        utilRow.addView(secondaryBtn, LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1.15f).apply { rightMargin = dp(6) })
        utilRow.addView(manageBtn, LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f))
        heroCard.addView(utilRow, LinearLayout.LayoutParams(
            LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT
        ))

        rootContainer.addView(heroCard, LinearLayout.LayoutParams(
            LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT
        ).apply { bottomMargin = dp(12) })

        // 3. Contextual External App Helper Card (Open Samsung Health / Selected App + HC Sources)
        val helperCard = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(14), dp(12), dp(14), dp(12))
            background = roundedBg(cardBg, 20, cardBorder, 1)
            elevation = dp(2).toFloat()
        }
        helperTitle = TextView(this).apply {
            text = "คำแนะนำการเชื่อมต่อแอปสุขภาพ"
            typeface = fontBold
            setTextColor(Color.parseColor(titleColor))
            textSize = if (narrow) 12.5f else 13.5f
        }
        helperDesc = TextView(this).apply {
            text = ""
            typeface = fontReg
            setTextColor(Color.parseColor(mutedColor))
            textSize = if (narrow) 11f else 12f
            setPadding(0, dp(3), 0, dp(8))
        }
        val helperBtnRow = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
        }
        helperLaunchAppBtn = Button(this).apply {
            text = "เปิดแอปสุขภาพ"
            typeface = fontSemi
            setTextColor(Color.WHITE)
            textSize = if (narrow) 11.5f else 12f
            isAllCaps = false
            background = roundedBg("#2563EB", 99)
            setPadding(dp(10), dp(7), dp(10), dp(7))
            visibility = View.GONE
        }
        helperHcDataBtn = Button(this).apply {
            text = "แหล่งข้อมูล Health Connect"
            typeface = fontSemi
            setTextColor(Color.parseColor(if (isDark) "#E2E8F0" else "#334155"))
            textSize = if (narrow) 11.5f else 12f
            isAllCaps = false
            background = roundedBg(if (isDark) "#252B3B" else "#F1F5F9", 99, cardBorder, 1)
            setPadding(dp(10), dp(7), dp(10), dp(7))
            setOnClickListener { openHealthConnectHome() }
        }
        helperBtnRow.addView(helperLaunchAppBtn, LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f).apply { rightMargin = dp(6) })
        helperBtnRow.addView(helperHcDataBtn, LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f))
        helperCard.addView(helperTitle)
        helperCard.addView(helperDesc)
        helperCard.addView(helperBtnRow)
        rootContainer.addView(helperCard, LinearLayout.LayoutParams(
            LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT
        ).apply { bottomMargin = dp(14) })

        // 4. 2-Column Selector Grid for All 8 External Health Apps
        val pickerTitle = TextView(this).apply {
            text = "เลือกแอปสุขภาพภายนอก (รองรับทุกยี่ห้อ)"
            typeface = fontBold
            setTextColor(Color.parseColor(titleColor))
            textSize = 13f
        }
        rootContainer.addView(pickerTitle, LinearLayout.LayoutParams(
            LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT
        ).apply { bottomMargin = dp(8) })

        val pairs = sourceOptions.chunked(2)
        for (pair in pairs) {
            val row = LinearLayout(this).apply {
                orientation = LinearLayout.HORIZONTAL
            }
            for (idx in pair.indices) {
                val opt = pair[idx]
                val installedPkg = resolveInstalledPackage(opt)
                val tile = LinearLayout(this).apply {
                    orientation = LinearLayout.VERTICAL
                    setPadding(dp(11), dp(10), dp(11), dp(10))
                    background = roundedBg(cardBg, 16, cardBorder, 1)
                    setOnClickListener {
                        selectedSourceKey = opt.key
                        updateChipSelection()
                    }
                }
                val topLine = LinearLayout(this).apply {
                    orientation = LinearLayout.HORIZONTAL
                    gravity = Gravity.CENTER_VERTICAL
                }
                val ico = TextView(this).apply {
                    text = opt.icon
                    typeface = fontBold
                    setTextColor(Color.WHITE)
                    textSize = 13f
                    gravity = Gravity.CENTER
                    background = roundedBg(opt.colorHex, 10)
                }
                val badgeSlot = LinearLayout(this).apply {
                    orientation = LinearLayout.HORIZONTAL
                    gravity = Gravity.END or Gravity.CENTER_VERTICAL
                }
                if (installedPkg != null) {
                    val instBadge = TextView(this).apply {
                        text = "● ในเครื่อง"
                        typeface = fontSemi
                        setTextColor(Color.parseColor("#059669"))
                        textSize = 9.5f
                        setPadding(0, 0, dp(4), 0)
                    }
                    badgeSlot.addView(instBadge)
                }
                val chk = TextView(this).apply {
                    text = "✓"
                    typeface = fontBold
                    setTextColor(Color.parseColor(opt.colorHex))
                    textSize = 14f
                    visibility = View.INVISIBLE
                }
                badgeSlot.addView(chk)
                topLine.addView(ico, LinearLayout.LayoutParams(dp(28), dp(28)))
                topLine.addView(badgeSlot, LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f))

                val lbl = TextView(this).apply {
                    text = opt.label
                    typeface = fontBold
                    setTextColor(Color.parseColor(titleColor))
                    textSize = if (narrow) 12.2f else 13.2f
                    maxLines = 1
                    ellipsize = TextUtils.TruncateAt.END
                    setPadding(0, dp(6), 0, 0)
                }
                val sub = TextView(this).apply {
                    text = opt.sub
                    typeface = fontReg
                    setTextColor(Color.parseColor(mutedColor))
                    textSize = 10.5f
                    maxLines = 1
                    ellipsize = TextUtils.TruncateAt.END
                }
                tile.addView(topLine)
                tile.addView(lbl)
                tile.addView(sub)

                chipViews[opt.key] = tile
                chipChecks[opt.key] = chk

                row.addView(tile, LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f).apply {
                    if (idx == 0 && pair.size > 1) rightMargin = dp(8)
                })
            }
            if (pair.size == 1) {
                row.addView(View(this), LinearLayout.LayoutParams(0, 1, 1f))
            }
            rootContainer.addView(row, LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT
            ).apply { bottomMargin = dp(8) })
        }

        scroll.addView(rootContainer)
        setContentView(scroll)
    }

    private fun resolveInstalledPackage(opt: SourceOption): String? {
        for (pkg in opt.packages) {
            try {
                if (packageManager.getLaunchIntentForPackage(pkg) != null) return pkg
            } catch (_: Exception) {}
        }
        return null
    }

    private fun updateChipSelection() {
        val cardBg = if (isDark) "#162032" else "#FFFFFF"
        val cardBorder = if (isDark) "#27354D" else "#E2E8F0"
        val activeBg = if (isDark) "#1E293B" else "#EFF6FF"

        for (opt in sourceOptions) {
            val v = chipViews[opt.key] ?: continue
            val chk = chipChecks[opt.key]
            if (opt.key == selectedSourceKey) {
                v.background = roundedBg(activeBg, 16, opt.colorHex, 2)
                chk?.visibility = View.VISIBLE
            } else {
                v.background = roundedBg(cardBg, 16, cardBorder, 1)
                chk?.visibility = View.INVISIBLE
            }
        }
        refreshHelperCard(null)
    }

    private fun refreshHelperCard(extraHint: String?) {
        val opt = sourceOptions.firstOrNull { it.key == selectedSourceKey } ?: sourceOptions[0]
        helperTitle.text = if (opt.key == "all") "คำแนะนำ Health Connect (ทุกแอป)" else "วิธีเชื่อม ${opt.label}"
        helperDesc.text = extraHint ?: opt.setupTip

        val pkg = resolveInstalledPackage(opt) ?: if (opt.key == "all") {
            sourceOptions.drop(1).firstNotNullOfOrNull { resolveInstalledPackage(it) }
        } else null

        if (pkg != null) {
            val appLabel = sourceOptions.firstOrNull { pkg in it.packages }?.label ?: "แอปสุขภาพ"
            helperLaunchAppBtn.text = "เปิดแอป $appLabel"
            helperLaunchAppBtn.visibility = View.VISIBLE
            helperLaunchAppBtn.setOnClickListener { launchExternalHealthApp(pkg) }
        } else {
            helperLaunchAppBtn.visibility = View.GONE
        }
    }

    private fun launchExternalHealthApp(pkg: String) {
        awaitingExternalAppReturn = true
        try {
            val launch = packageManager.getLaunchIntentForPackage(pkg)
            if (launch != null) {
                startActivity(launch)
                return
            }
        } catch (_: Exception) {}
        try {
            startActivity(Intent(Intent.ACTION_VIEW, Uri.parse("market://details?id=$pkg")))
        } catch (_: Exception) {}
    }

    private fun openHealthConnectHome() {
        awaitingSettingsReturn = true
        val candidates = listOf(
            Intent("android.health.connect.action.HEALTH_HOME_SETTINGS"),
            try { HealthConnectClient.getHealthConnectManageDataIntent(this) } catch (_: Exception) { null },
            packageManager.getLaunchIntentForPackage("com.google.android.apps.healthdata")
        )
        for (i in candidates) {
            if (i == null) continue
            try {
                if (i.resolveActivity(packageManager) != null) {
                    startActivity(i)
                    return
                }
            } catch (_: Exception) {}
        }
        openManagePermissions()
    }

    private fun updatePermChips(granted: Set<String>) {
        val labels = mapOf(
            permSteps to "Steps",
            permExercise to "Exercise",
            permDistance to "Dist",
            permCalories to "Kcal"
        )
        for ((pKey, lbl) in labels) {
            val tv = permChipViews[pKey] ?: continue
            if (granted.contains(pKey)) {
                tv.text = "✓ $lbl"
                tv.setTextColor(Color.WHITE)
                tv.background = roundedRgbaBg(Color.argb(95, 16, 185, 129), 10, Color.parseColor("#34D399"))
            } else {
                tv.text = "○ $lbl"
                tv.setTextColor(Color.argb(200, 255, 255, 255))
                tv.background = roundedRgbaBg(Color.argb(32, 15, 23, 42), 10, Color.argb(60, 255, 255, 255))
            }
        }
    }

    private fun animateProgressTo(target: Int) {
        val clamped = target.coerceIn(0, 100)
        progressPctText.text = "$clamped%"
        progressAnimator?.cancel()
        progressAnimator = ObjectAnimator.ofInt(progressBar, "progress", progressBar.progress, clamped).apply {
            duration = 320
            interpolator = DecelerateInterpolator()
            start()
        }
    }

    private fun updateStepPills(activeStep: Int) {
        for (i in stepPillViews.indices) {
            val pill = stepPillViews[i]
            val idx = i + 1
            when {
                activeStep > idx || activeStep == 4 -> {
                    pill.setTextColor(Color.WHITE)
                    pill.background = roundedRgbaBg(Color.argb(95, 16, 185, 129), 99, Color.parseColor("#34D399"))
                }
                activeStep == idx -> {
                    pill.setTextColor(Color.parseColor("#1E3A8A"))
                    pill.background = roundedBg("#FFFFFF", 99)
                }
                else -> {
                    pill.setTextColor(Color.argb(215, 255, 255, 255))
                    pill.background = roundedRgbaBg(Color.argb(38, 255, 255, 255), 99, Color.argb(55, 255, 255, 255))
                }
            }
        }
    }

    private fun setProgressUi(pct: Int, stepIdx: Int, title: String, desc: String) {
        animateProgressTo(pct)
        updateStepPills(stepIdx)
        statusView.text = title
        statusView.setTextColor(Color.WHITE)
        detailView.text = desc
        if (stepIdx in 1..3) {
            setBadge("กำลังซิงก์ $pct%", "#FFFFFF", "#1E3A8A")
            primaryBtn.visibility = View.GONE
            statsRow.visibility = View.GONE
        }
    }

    private fun openManagePermissions() {
        awaitingSettingsReturn = true
        val candidates = mutableListOf<Intent>()
        candidates.add(Intent("android.health.connect.action.MANAGE_HEALTH_PERMISSIONS").putExtra(Intent.EXTRA_PACKAGE_NAME, packageName))
        candidates.add(
            Intent("androidx.health.ACTION_MANAGE_HEALTH_PERMISSIONS")
                .putExtra(Intent.EXTRA_PACKAGE_NAME, packageName)
                .setPackage("com.google.android.apps.healthdata")
        )
        try { candidates.add(HealthConnectClient.getHealthConnectManageDataIntent(this)) } catch (_: Exception) {}
        candidates.add(Intent("android.health.connect.action.HEALTH_HOME_SETTINGS"))
        for (i in candidates) {
            try {
                if (i.resolveActivity(packageManager) != null) {
                    startActivity(i)
                    return
                }
            } catch (_: Exception) {}
        }
        try {
            startActivity(Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, Uri.parse("package:$packageName")))
        } catch (_: Exception) {}
    }

    private fun showPermissionGuide(suppressed: Boolean) {
        isSyncing = false
        animateProgressTo(30)
        updateStepPills(1)
        setBadge("ต้องเปิดสิทธิ์เอง", "#F59E0B", "#FFFFFF")
        statusView.text = if (suppressed) "ระบบไม่ได้เด้งหน้าต่างขอสิทธิ์" else "กรุณาเปิดสิทธิ์ Health Connect"
        statusView.setTextColor(Color.parseColor("#FDE68A"))
        val grantedCount = permissions.count {
            try { ContextCompat.checkSelfPermission(this, it) == PackageManager.PERMISSION_GRANTED } catch (_: Exception) { false }
        }
        detailView.text = "แตะปุ่มด้านล่าง แล้วเปิดสวิตช์ Steps / Exercise / Distance / Calories ของ Dream Team 2027 จากนั้นกลับมาระบบจะซิงก์ต่ออัตโนมัติ\n" +
            "(Android ${Build.VERSION.SDK_INT} • HC ${HealthConnectClient.getSdkStatus(this)} • สิทธิ์ $grantedCount/${permissions.size})"
        statsRow.visibility = View.GONE
        primaryBtn.text = "เปิดหน้าตั้งค่าสิทธิ์ใน Health Connect"
        primaryBtn.setTextColor(Color.parseColor("#1E3A8A"))
        primaryBtn.background = roundedBg("#FFFFFF", 99)
        primaryBtn.visibility = View.VISIBLE
        primaryBtn.setOnClickListener { openManagePermissions() }
    }

    private fun setBadge(text: String, bgHex: String, textHex: String = "#1E3A8A") {
        statusBadge.text = text
        statusBadge.background = roundedBg(bgHex, 99)
        statusBadge.setTextColor(Color.parseColor(textHex))
        statusDot.background = roundedBg(if (bgHex == "#FFFFFF") "#10B981" else bgHex, 99)
    }

    private fun startSyncFlow() {
        if (isSyncing) return
        if (syncToken.isBlank()) {
            showError("ไม่พบ Sync Token กรุณากดปุ่ม 'ซิงก์จากมือถือ' จากหน้าเว็บ Dream Team อีกครั้งครับ")
            return
        }
        initJob?.cancel()
        isSyncing = true
        setProgressUi(20, 1, "1/3 กำลังตรวจสอบสิทธิ์ Health Connect...", "ตรวจสอบความพร้อมของอุปกรณ์และสิทธิ์อ่านข้อมูล")

        val availability = HealthConnectClient.getSdkStatus(this)
        if (availability == HealthConnectClient.SDK_UNAVAILABLE) {
            isSyncing = false
            postDiag("hc_unavailable", "sdk=${Build.VERSION.SDK_INT}")
            showError("อุปกรณ์นี้ไม่รองรับ Health Connect — สามารถนำเข้าไฟล์ .GPX/.TCX/.CSV/.JSON บนหน้าเว็บแทนได้ครับ")
            return
        }

        if (availability == HealthConnectClient.SDK_UNAVAILABLE_PROVIDER_UPDATE_REQUIRED) {
            isSyncing = false
            postDiag("hc_update_required", "sdk=${Build.VERSION.SDK_INT}")
            setProgressUi(15, 0, "กรุณาติดตั้ง/อัปเดต Health Connect", "แตะปุ่มด้านล่างเพื่อเปิด Play Store ติดตั้งแอป Health Connect จาก Google")
            setBadge("ต้องติดตั้ง HC", "#F59E0B", "#FFFFFF")
            primaryBtn.text = "เปิด Play Store (Health Connect)"
            primaryBtn.visibility = View.VISIBLE
            primaryBtn.setOnClickListener {
                try {
                    startActivity(Intent(Intent.ACTION_VIEW, Uri.parse("market://details?id=com.google.android.apps.healthdata")))
                } catch (_: Exception) {
                    try {
                        startActivity(Intent(Intent.ACTION_VIEW, Uri.parse("https://play.google.com/store/apps/details?id=com.google.android.apps.healthdata")))
                    } catch (_: Exception) {}
                }
            }
            return
        }

        syncJob?.cancel()
        syncJob = lifecycleScope.launch {
            try {
                val granted = queryEffectivePermissions()
                updatePermChips(granted)
                if (granted.contains(permSteps) || granted.contains(permExercise)) {
                    isSyncing = false
                    runHealthConnectSync(granted)
                } else {
                    isSyncing = false
                    awaitingPermissionReturn = true
                    wasPausedForPermission = false
                    setProgressUi(30, 1, "กรุณากด “อนุญาตทั้งหมด” และ “อนุญาต”", "เปิดสวิตช์ Steps, Exercise, Distance, Calories ในหน้าต่าง Health Connect")
                    try {
                        permLaunchAtMs = SystemClock.elapsedRealtime()
                        requestPermissionsLauncher.launch(HealthConnectFullReader.supportedPermissions(this@HealthSyncActivity))
                    } catch (e: Exception) {
                        awaitingPermissionReturn = false
                        postDiag("perm_launch_err", e.localizedMessage ?: "launch_err")
                        showPermissionGuide(true)
                    }
                }
            } catch (e: Exception) {
                isSyncing = false
                postDiag("perm_check_err", e.localizedMessage ?: "timeout")
                showError("ตรวจสอบสิทธิ์ Health Connect ไม่สำเร็จ: ${e.localizedMessage ?: "Timeout"}")
            }
        }
    }

    private fun matchesSelectedSource(pkg: String): Boolean {
        if (selectedSourceKey == "all") return true
        val low = pkg.lowercase()
        return when (selectedSourceKey) {
            "samsung" -> low.contains("samsung") || low.contains("shealth")
            "huawei" -> low.contains("huawei")
            "googlefit" -> low.contains("google") && (low.contains("fit") || low.contains("gms"))
            "garmin" -> low.contains("garmin")
            "strava" -> low.contains("strava")
            "withings" -> low.contains("withings") || low.contains("wiscale")
            "zepplife" -> low.contains("hm.health") || low.contains("zepplife") || low.contains("huami") || low.contains("zepp")
            "xiaomi" -> low.contains("xiaomi") || low.contains("mi.health") || low.contains("hm.health") || low.contains("zepp") || low.contains("huami")
            "fitbit" -> low.contains("fitbit") || low.contains("heytap") || low.contains("polar")
            else -> true
        }
    }

    private data class SyncReadSummary(
        val payloadJson: String,
        val todaySteps: Long,
        val todayDistKm: Double,
        val workoutsCount: Int,
        val total7dSteps: Long,
        val sourcesSeen: List<String>,
        val selectedSourceMissingData: Boolean
    )

    private fun runHealthConnectSync(granted: Set<String>) {
        if (isSyncing) return
        isSyncing = true
        setProgressUi(52, 2, "2/3 กำลังอ่านก้าวเดิน & กิจกรรม 7 วัน...", "ดึงข้อมูลจาก ${defaultSourceLabel()} ผ่าน Health Connect")
        val client = HealthConnectClient.getOrCreate(this)

        val hasSteps = granted.contains(permSteps)
        val hasExercise = granted.contains(permExercise)
        val hasDistance = granted.contains(permDistance)
        val hasCalories = granted.contains(permCalories)

        syncJob?.cancel()
        syncJob = lifecycleScope.launch {
            try {
                val syncResult = withContext(Dispatchers.IO) {
                    withTimeout(22000L) {
                        val zone = ZoneId.systemDefault()
                        val today = LocalDate.now(zone)
                        val startDate7d = today.minusDays(6)
                        val rangeStart = startDate7d.atStartOfDay(zone).toInstant()
                        val rangeEnd = Instant.now()

                        // 1. Read raw StepsRecord directly (never stalls like aggregateGroupByPeriod & exposes every external source app)
                        val perDayOriginSteps = mutableMapOf<LocalDate, MutableMap<String, Long>>()
                        val seenPackages = linkedSetOf<String>()
                        if (hasSteps) {
                            try {
                                var pageToken: String? = null
                                var pages = 0
                                do {
                                    val resp = withTimeout(5500L) {
                                        client.readRecords(
                                            ReadRecordsRequest(
                                                recordType = StepsRecord::class,
                                                timeRangeFilter = TimeRangeFilter.between(rangeStart, rangeEnd),
                                                pageSize = 2000,
                                                pageToken = pageToken
                                            )
                                        )
                                    }
                                    for (rec in resp.records) {
                                        val d = rec.startTime.atZone(zone).toLocalDate()
                                        val pkg = rec.metadata.dataOrigin.packageName
                                        seenPackages.add(pkg)
                                        val originMap = perDayOriginSteps.getOrPut(d) { mutableMapOf() }
                                        originMap[pkg] = (originMap[pkg] ?: 0L) + rec.count
                                    }
                                    pageToken = resp.pageToken
                                    pages++
                                } while (pageToken != null && pages < 4)
                            } catch (_: Exception) {}
                        }

                        // 2. Per-day deduplicated aggregate with tight timeout per day (2s)
                        val dayMetrics = mutableSetOf<AggregateMetric<*>>()
                        if (hasSteps) dayMetrics.add(StepsRecord.COUNT_TOTAL)
                        if (hasDistance) dayMetrics.add(DistanceRecord.DISTANCE_TOTAL)
                        if (hasCalories) dayMetrics.add(TotalCaloriesBurnedRecord.ENERGY_TOTAL)

                        val dailyStepsArr = JSONArray()
                        var todayStepsVal = 0L
                        var todayDistVal = 0.0
                        var total7dSteps = 0L
                        var matchedAnyDay = false

                        for (offset in 0..6) {
                            val d = startDate7d.plusDays(offset.toLong())
                            val dStart = d.atStartOfDay(zone).toInstant()
                            val dEnd = if (d == today) Instant.now() else d.plusDays(1).atStartOfDay(zone).toInstant()

                            var aggSteps = 0L
                            var aggDistKm = 0.0
                            var aggKcal = 0
                            val aggOriginNames = mutableListOf<String>()

                            if (dayMetrics.isNotEmpty() && dEnd.isAfter(dStart)) {
                                try {
                                    val agg = withTimeout(2200L) {
                                        client.aggregate(
                                            AggregateRequest(
                                                metrics = dayMetrics,
                                                timeRangeFilter = TimeRangeFilter.between(dStart, dEnd)
                                            )
                                        )
                                    }
                                    if (hasSteps) aggSteps = agg[StepsRecord.COUNT_TOTAL] ?: 0L
                                    if (hasDistance) aggDistKm = ((agg[DistanceRecord.DISTANCE_TOTAL]?.inKilometers ?: 0.0) * 100.0).roundToInt() / 100.0
                                    if (hasCalories) aggKcal = (agg[TotalCaloriesBurnedRecord.ENERGY_TOTAL]?.inKilocalories ?: 0.0).roundToInt()
                                    for (org in agg.dataOrigins) {
                                        seenPackages.add(org.packageName)
                                        aggOriginNames.add(org.packageName)
                                    }
                                } catch (_: Exception) {}
                            }

                            val originMap = perDayOriginSteps[d] ?: emptyMap()
                            val selectedOriginEntry = if (selectedSourceKey != "all") {
                                originMap.entries
                                    .filter { matchesSelectedSource(it.key) }
                                    .maxByOrNull { it.value }
                            } else null

                            val topOriginEntry = originMap.entries.maxByOrNull { it.value }

                            val chosenSteps: Long
                            val chosenPkg: String
                            if (selectedOriginEntry != null && selectedOriginEntry.value > 0L) {
                                matchedAnyDay = true
                                chosenSteps = if (originMap.size <= 1) max(aggSteps, selectedOriginEntry.value) else selectedOriginEntry.value
                                chosenPkg = selectedOriginEntry.key
                            } else {
                                if (selectedSourceKey == "all") matchedAnyDay = true
                                chosenSteps = max(aggSteps, topOriginEntry?.value ?: 0L)
                                chosenPkg = topOriginEntry?.key
                                    ?: aggOriginNames.firstOrNull { matchesSelectedSource(it) }
                                    ?: aggOriginNames.firstOrNull()
                                    ?: ""
                            }

                            val finalDistKm = if (aggDistKm > 0.0) aggDistKm else ((chosenSteps * 0.00074 * 100.0).roundToInt() / 100.0)
                            val finalKcal = if (aggKcal > 0) aggKcal else (chosenSteps * 0.042).roundToInt()
                            val srcLabel = if (chosenPkg.isNotBlank()) friendlySourceName(chosenPkg) else defaultSourceLabel()

                            total7dSteps += chosenSteps
                            if (d == today) {
                                todayStepsVal = chosenSteps
                                todayDistVal = finalDistKm
                            }

                            if (chosenSteps > 0L || d == today) {
                                dailyStepsArr.put(JSONObject().apply {
                                    put("date", d.toString())
                                    put("steps", chosenSteps)
                                    put("distance_km", finalDistKm)
                                    put("calories_kcal", finalKcal)
                                    put("source_app", srcLabel)
                                })
                            }
                        }

                        // 3. Read Exercise Sessions (14 days, fallback to all sources if selected app has 0 sessions)
                        val workoutsArr = JSONArray()
                        if (hasExercise) {
                            try {
                                val wkStart = Instant.now().minus(14, ChronoUnit.DAYS)
                                val wkEnd = Instant.now()
                                val sessionsResp = withTimeout(5000L) {
                                    client.readRecords(
                                        ReadRecordsRequest(
                                            ExerciseSessionRecord::class,
                                            timeRangeFilter = TimeRangeFilter.between(wkStart, wkEnd),
                                            pageSize = 50
                                        )
                                    )
                                }

                                val allSessions = sessionsResp.records
                                for (r in allSessions) {
                                    seenPackages.add(r.metadata.dataOrigin.packageName)
                                }
                                val matchedSessions = if (selectedSourceKey == "all") {
                                    allSessions
                                } else {
                                    val filtered = allSessions.filter { matchesSelectedSource(it.metadata.dataOrigin.packageName) }
                                    if (filtered.isNotEmpty()) {
                                        matchedAnyDay = true
                                        filtered
                                    } else {
                                        allSessions
                                    }
                                }

                                val sessMetrics = mutableSetOf<AggregateMetric<*>>()
                                if (hasDistance) sessMetrics.add(DistanceRecord.DISTANCE_TOTAL)
                                if (hasCalories) sessMetrics.add(TotalCaloriesBurnedRecord.ENERGY_TOTAL)

                                for (rec in matchedSessions.take(25)) {
                                    val pkg = rec.metadata.dataOrigin.packageName
                                    val durMin = ChronoUnit.SECONDS.between(rec.startTime, rec.endTime) / 60.0
                                    val origin = friendlySourceName(pkg)
                                    var sessDistKm = 0.0
                                    var sessKcal = 0

                                    if (sessMetrics.isNotEmpty() && rec.endTime.isAfter(rec.startTime)) {
                                        try {
                                            val sAgg = withTimeout(1800L) {
                                                client.aggregate(
                                                    AggregateRequest(
                                                        metrics = sessMetrics,
                                                        timeRangeFilter = TimeRangeFilter.between(rec.startTime, rec.endTime)
                                                    )
                                                )
                                            }
                                            if (hasDistance) sessDistKm = ((sAgg[DistanceRecord.DISTANCE_TOTAL]?.inKilometers ?: 0.0) * 100.0).roundToInt() / 100.0
                                            if (hasCalories) sessKcal = (sAgg[TotalCaloriesBurnedRecord.ENERGY_TOTAL]?.inKilocalories ?: 0.0).roundToInt()
                                        } catch (_: Exception) {}
                                    }

                                    val readableType = HealthConnectFullReader.friendlyExerciseName(rec.exerciseType)
                                    val titleStr = if (!rec.title.isNullOrBlank()) rec.title!! else "$readableType ($origin)"

                                    workoutsArr.put(JSONObject().apply {
                                        put("external_id", rec.metadata.id)
                                        put("activity_type", readableType.lowercase().replace(" ", "_"))
                                        put("title", titleStr)
                                        put("duration_min", (durMin * 10.0).roundToInt() / 10.0)
                                        put("distance_km", sessDistKm)
                                        put("calories_kcal", sessKcal)
                                        put("start_time", rec.startTime.atZone(zone).toLocalDateTime().toString())
                                        put("end_time", rec.endTime.atZone(zone).toLocalDateTime().toString())
                                        put("source_app", origin)
                                    })
                                }
                            } catch (_: Exception) {}
                        }

                        val healthMetricsArr = HealthConnectFullReader.readHealthMetricsJson(
                            client, granted, rangeStart, rangeEnd, zone, seenPackages
                        )

                        val friendlySeen = seenPackages.map { friendlySourceName(it) }.distinct()
                        val detectedJson = JSONArray()
                        friendlySeen.forEach { detectedJson.put(it) }

                        val payload = JSONObject().apply {
                            put("token", syncToken)
                            put("via", "health_connect")
                            put("source", if (friendlySeen.isNotEmpty() && selectedSourceKey == "all") friendlySeen.take(3).joinToString(", ") else defaultSourceLabel())
                            put("sources_detected", detectedJson)
                            put("daily_steps", dailyStepsArr)
                            put("workouts", workoutsArr)
                            put("health_metrics", healthMetricsArr)
                        }

                        SyncReadSummary(
                            payloadJson = payload.toString(),
                            todaySteps = todayStepsVal,
                            todayDistKm = todayDistVal,
                            workoutsCount = workoutsArr.length(),
                            total7dSteps = total7dSteps,
                            sourcesSeen = friendlySeen,
                            selectedSourceMissingData = (selectedSourceKey != "all" && !matchedAnyDay)
                        )
                    }
                }

                postDiag(
                    "read_ok",
                    "today=${syncResult.todaySteps} tot7d=${syncResult.total7dSteps} wk=${syncResult.workoutsCount} srcs=${syncResult.sourcesSeen.joinToString(",")}",
                    stepsToday = syncResult.todaySteps.toInt(),
                    workoutsCount = syncResult.workoutsCount,
                    sourcesSeen = syncResult.sourcesSeen.joinToString(",")
                )

                setProgressUi(85, 3, "3/3 กำลังบันทึกเข้าสู่ Dream Team...", "ส่งข้อมูลอย่างปลอดภัยไปยัง ${sanitizeApiUrl(apiEndpoint)}")
                val targetUrl = sanitizeApiUrl(apiEndpoint)
                val postRes = withContext(Dispatchers.IO) {
                    withTimeout(14000L) { postJson(targetUrl, syncToken, syncResult.payloadJson) }
                }

                isSyncing = false
                if (postRes.first) {
                    HealthSyncPrefs.markSyncedNow(this@HealthSyncActivity)
                    HealthAutoSyncScheduler.schedule(this@HealthSyncActivity)
                    postDiag(
                        "push_ok",
                        "http_ok url=$targetUrl",
                        stepsToday = syncResult.todaySteps.toInt(),
                        workoutsCount = syncResult.workoutsCount,
                        sourcesSeen = syncResult.sourcesSeen.joinToString(",")
                    )
                    val noDataAtAll = syncResult.total7dSteps == 0L && syncResult.workoutsCount == 0
                    val srcSummary = if (syncResult.sourcesSeen.isNotEmpty()) syncResult.sourcesSeen.joinToString(", ") else defaultSourceLabel()

                    if (noDataAtAll) {
                        setProgressUi(100, 4, "เชื่อมสิทธิ์สำเร็จ • แต่ยังไม่มีข้อมูลใน Health Connect", "แอปสุขภาพภายนอก (${defaultSourceLabel()}) ยังไม่ได้ส่งข้อมูลเข้ามาใน Health Connect — กดปุ่มเปิดแอปด้านล่างเพื่อเปิดการแชร์ข้อมูลครับ")
                        setBadge("รอข้อมูลต้นทาง", "#F59E0B", "#FFFFFF")
                        refreshHelperCard("ยังพบ 0 ก้าวใน Health Connect: กรุณาเปิดแอป ${defaultSourceLabel()} → ตั้งค่า Health Connect → อนุญาตเขียนข้อมูล แล้วกลับมากดซิงก์อีกครั้ง")
                    } else if (syncResult.selectedSourceMissingData) {
                        setProgressUi(100, 4, "ซิงก์ข้อมูลเข้า Dream Team สำเร็จ!", "ดึงข้อมูลจาก $srcSummary • ยังไม่พบข้อมูลจาก ${defaultSourceLabel()} โดยตรง")
                        setBadge("ซิงก์สำเร็จ ✓", "#10B981", "#FFFFFF")
                        refreshHelperCard("ระบบดึงข้อมูลที่มีจาก $srcSummary ให้แล้ว หากต้องการข้อมูลจาก ${defaultSourceLabel()} ด้วย แตะปุ่มเปิดแอปด้านล่างเพื่อเปิดเชื่อม Health Connect")
                    } else {
                        setProgressUi(100, 4, "ซิงก์ข้อมูลเข้า Dream Team สำเร็จ!", "แหล่งข้อมูล: $srcSummary • ข้อมูลพร้อมแสดงบน Dashboard แล้ว")
                        setBadge("ซิงก์สำเร็จ ✓", "#10B981", "#FFFFFF")
                        refreshHelperCard(null)
                    }

                    statStepsVal.text = "%,d".format(syncResult.todaySteps)
                    statDistVal.text = "%.2f km".format(syncResult.todayDistKm)
                    statWkVal.text = "${syncResult.workoutsCount} รายการ"
                    statsRow.visibility = View.VISIBLE
                    primaryBtn.text = "ซิงก์ข้อมูลอีกครั้ง"
                    primaryBtn.setTextColor(Color.parseColor("#1E3A8A"))
                    primaryBtn.background = roundedBg("#FFFFFF", 99)
                    primaryBtn.visibility = View.VISIBLE
                    primaryBtn.setOnClickListener { startSyncFlow() }
                } else {
                    postDiag("push_err", postRes.second)
                    showError(postRes.second)
                }
            } catch (e: Exception) {
                isSyncing = false
                postDiag("sync_exception", e.localizedMessage ?: "unknown")
                showError("ซิงก์ไม่สำเร็จ: ${e.localizedMessage ?: "หมดเวลาเชื่อมต่อ"}")
            }
        }
    }

    private fun defaultSourceLabel(): String {
        return when (selectedSourceKey) {
            "samsung" -> "Samsung Health"
            "huawei" -> "Huawei Health"
            "googlefit" -> "Google Fit"
            "garmin" -> "Garmin Connect"
            "strava" -> "Strava"
            "withings" -> "Withings"
            "zepplife" -> "Zepp Life"
            "xiaomi" -> "Mi Fitness / Zepp"
            "fitbit" -> "Fitbit"
            else -> "Health Connect"
        }
    }

    private fun friendlySourceName(pkg: String): String {
        val low = pkg.lowercase()
        return when {
            low.contains("huawei") -> "Huawei Health"
            low.contains("shealth") || low.contains("samsung") -> "Samsung Health"
            low.contains("fitness") && low.contains("google") -> "Google Fit"
            low.contains("garmin") -> "Garmin Connect"
            low.contains("strava") -> "Strava"
            low.contains("withings") || low.contains("wiscale") -> "Withings"
            low.contains("hm.health") || low.contains("zepplife") -> "Zepp Life"
            low.contains("xiaomi") || low.contains("mi.health") -> "Mi Fitness"
            low.contains("zepp") || low.contains("huami") -> "Zepp"
            low.contains("fitbit") -> "Fitbit"
            low.contains("heytap") || low.contains("ohealth") -> "OHealth"
            low.contains("polar") -> "Polar Flow"
            low.contains("google.android.gms") -> "Google Fit / Android"
            else -> defaultSourceLabel()
        }
    }

    private fun postJson(urlStr: String, token: String, body: String, hops: Int = 0): Pair<Boolean, String> {
        var conn: HttpURLConnection? = null
        return try {
            conn = (URL(urlStr).openConnection() as HttpURLConnection).apply {
                requestMethod = "POST"
                instanceFollowRedirects = false
                connectTimeout = 10000
                readTimeout = 12000
                doOutput = true
                setRequestProperty("Content-Type", "application/json; charset=UTF-8")
                setRequestProperty("User-Agent", "DreamTeam-Android/$appVersionName")
                if (token.isNotBlank()) setRequestProperty("X-Sync-Token", token)
            }
            OutputStreamWriter(conn.outputStream, Charsets.UTF_8).use { it.write(body) }
            val code = conn.responseCode
            val loc = conn.getHeaderField("Location")
            val stream = if (code in 200..299) conn.inputStream else conn.errorStream
            val respText = if (stream != null) BufferedReader(InputStreamReader(stream, Charsets.UTF_8)).use { it.readText() } else ""

            if ((code == 301 || code == 302 || code == 307 || code == 308) && !loc.isNullOrBlank() && hops < 2) {
                val nextUrl = sanitizeApiUrl(loc)
                conn.disconnect()
                conn = null
                return postJson(nextUrl, token, body, hops + 1)
            }

            if (code in 200..299) {
                Pair(true, respText)
            } else {
                Pair(false, "เซิร์ฟเวอร์ตอบกลับ HTTP $code (${urlStr.take(40)}) กรุณาลองซิงก์ใหม่อีกครั้ง")
            }
        } catch (e: Exception) {
            Pair(false, "เชื่อมต่อเซิร์ฟเวอร์ไม่ได้: ${e.localizedMessage ?: "Network error"}")
        } finally {
            try { conn?.disconnect() } catch (_: Exception) {}
        }
    }

    private fun postDiag(
        stage: String,
        detail: String,
        stepsToday: Int = 0,
        workoutsCount: Int = 0,
        sourcesSeen: String = ""
    ) {
        lifecycleScope.launch(Dispatchers.IO) {
            try {
                val grantedList = permissions.filter {
                    try { ContextCompat.checkSelfPermission(this@HealthSyncActivity, it) == PackageManager.PERMISSION_GRANTED } catch (_: Exception) { false }
                }.map { it.substringAfterLast('.') }
                val payload = JSONObject().apply {
                    put("token", syncToken)
                    put("stage", stage)
                    put("sdk_int", Build.VERSION.SDK_INT)
                    put("hc_status", HealthConnectClient.getSdkStatus(this@HealthSyncActivity))
                    put("app_version", appVersionName)
                    put("selected_app", selectedSourceKey)
                    put("granted_perms", grantedList.joinToString(","))
                    put("steps_today", stepsToday)
                    put("workouts_count", workoutsCount)
                    put("sources_seen", sourcesSeen)
                    put("detail", detail.take(1200))
                }.toString()
                postJson(diagEndpoint(), syncToken, payload)
            } catch (_: Exception) {}
        }
    }

    private fun showError(msg: String) {
        statsRow.visibility = View.GONE
        animateProgressTo(0)
        updateStepPills(0)
        setBadge("ไม่สำเร็จ", "#EF4444", "#FFFFFF")
        statusView.text = "ไม่สามารถซิงก์ข้อมูลได้"
        statusView.setTextColor(Color.parseColor("#FECACA"))
        detailView.text = msg
        primaryBtn.text = "ลองซิงก์ใหม่อีกครั้ง"
        primaryBtn.setTextColor(Color.parseColor("#1E3A8A"))
        primaryBtn.background = roundedBg("#FFFFFF", 99)
        primaryBtn.visibility = View.VISIBLE
        primaryBtn.setOnClickListener { startSyncFlow() }
    }
}
