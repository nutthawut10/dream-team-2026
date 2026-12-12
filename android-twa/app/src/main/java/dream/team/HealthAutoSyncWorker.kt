package dream.team

import android.content.Context
import android.content.pm.PackageManager
import android.os.Build
import androidx.health.connect.client.HealthConnectClient
import androidx.health.connect.client.aggregate.AggregateMetric
import androidx.health.connect.client.permission.HealthPermission
import androidx.health.connect.client.records.ActiveCaloriesBurnedRecord
import androidx.health.connect.client.records.BasalMetabolicRateRecord
import androidx.health.connect.client.records.BloodPressureRecord
import androidx.health.connect.client.records.BodyFatRecord
import androidx.health.connect.client.records.DistanceRecord
import androidx.health.connect.client.records.ExerciseSessionRecord
import androidx.health.connect.client.records.HeartRateRecord
import androidx.health.connect.client.records.HydrationRecord
import androidx.health.connect.client.records.LeanBodyMassRecord
import androidx.health.connect.client.records.OxygenSaturationRecord
import androidx.health.connect.client.records.RestingHeartRateRecord
import androidx.health.connect.client.records.SleepSessionRecord
import androidx.health.connect.client.records.StepsRecord
import androidx.health.connect.client.records.TotalCaloriesBurnedRecord
import androidx.health.connect.client.records.WeightRecord
import androidx.health.connect.client.request.AggregateRequest
import androidx.health.connect.client.request.ReadRecordsRequest
import androidx.health.connect.client.time.TimeRangeFilter
import androidx.work.Constraints
import androidx.work.CoroutineWorker
import androidx.work.ExistingPeriodicWorkPolicy
import androidx.work.NetworkType
import androidx.work.PeriodicWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.launch
import kotlinx.coroutines.withTimeout
import org.json.JSONArray
import org.json.JSONObject
import java.io.OutputStreamWriter
import java.net.HttpURLConnection
import java.net.URL
import java.time.Instant
import java.time.LocalDate
import java.time.ZoneId
import java.time.temporal.ChronoUnit
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicBoolean
import kotlin.math.max
import kotlin.math.roundToInt

object HealthSyncPrefs {
    private const val PREF_NAME = "dt_health_sync_prefs"
    private const val KEY_TOKEN = "sync_token"
    private const val KEY_ENDPOINT = "api_endpoint"
    private const val KEY_SOURCE = "selected_source"
    private const val KEY_LAST_SYNC_MS = "last_auto_sync_ms"

    const val DEFAULT_ENDPOINT = "https://dreamteam.nutthawut.dev/api_health_sync/push"

    fun saveConfig(context: Context, token: String, endpoint: String, sourceKey: String = "all") {
        if (token.isBlank()) return
        val cleanEndpoint = if (endpoint.startsWith("https://")) endpoint else DEFAULT_ENDPOINT
        context.applicationContext.getSharedPreferences(PREF_NAME, Context.MODE_PRIVATE).edit()
            .putString(KEY_TOKEN, token.trim())
            .putString(KEY_ENDPOINT, cleanEndpoint.trim())
            .putString(KEY_SOURCE, sourceKey.ifBlank { "all" })
            .apply()
    }

    fun getToken(context: Context): String =
        context.applicationContext.getSharedPreferences(PREF_NAME, Context.MODE_PRIVATE)
            .getString(KEY_TOKEN, "") ?: ""

    fun getEndpoint(context: Context): String =
        context.applicationContext.getSharedPreferences(PREF_NAME, Context.MODE_PRIVATE)
            .getString(KEY_ENDPOINT, DEFAULT_ENDPOINT) ?: DEFAULT_ENDPOINT

    fun getLastSyncMs(context: Context): Long =
        context.applicationContext.getSharedPreferences(PREF_NAME, Context.MODE_PRIVATE)
            .getLong(KEY_LAST_SYNC_MS, 0L)

    fun markSyncedNow(context: Context) {
        context.applicationContext.getSharedPreferences(PREF_NAME, Context.MODE_PRIVATE).edit()
            .putLong(KEY_LAST_SYNC_MS, System.currentTimeMillis())
            .apply()
    }
}

enum class SyncOutcome {
    SUCCESS,
    SKIPPED,
    RETRYABLE_ERROR
}

object HealthConnectFullReader {
    val PERM_STEPS = HealthPermission.getReadPermission(StepsRecord::class)
    val PERM_EXERCISE = HealthPermission.getReadPermission(ExerciseSessionRecord::class)
    val PERM_DISTANCE = HealthPermission.getReadPermission(DistanceRecord::class)
    val PERM_CALORIES = HealthPermission.getReadPermission(TotalCaloriesBurnedRecord::class)
    val PERM_ACTIVE_CAL = HealthPermission.getReadPermission(ActiveCaloriesBurnedRecord::class)
    val PERM_WEIGHT = HealthPermission.getReadPermission(WeightRecord::class)
    val PERM_BODY_FAT = HealthPermission.getReadPermission(BodyFatRecord::class)
    val PERM_LEAN_MASS = HealthPermission.getReadPermission(LeanBodyMassRecord::class)
    val PERM_HR = HealthPermission.getReadPermission(HeartRateRecord::class)
    val PERM_RHR = HealthPermission.getReadPermission(RestingHeartRateRecord::class)
    val PERM_BP = HealthPermission.getReadPermission(BloodPressureRecord::class)
    val PERM_SPO2 = HealthPermission.getReadPermission(OxygenSaturationRecord::class)
    val PERM_SLEEP = HealthPermission.getReadPermission(SleepSessionRecord::class)
    val PERM_HYDRATION = HealthPermission.getReadPermission(HydrationRecord::class)
    val PERM_BMR = HealthPermission.getReadPermission(BasalMetabolicRateRecord::class)
    const val PERM_BACKGROUND = "android.permission.health.READ_HEALTH_DATA_IN_BACKGROUND"

    val CORE_READ_PERMISSIONS: Set<String> = setOf(
        PERM_STEPS, PERM_EXERCISE, PERM_DISTANCE, PERM_CALORIES, PERM_ACTIVE_CAL,
        PERM_WEIGHT, PERM_BODY_FAT, PERM_LEAN_MASS,
        PERM_HR, PERM_RHR, PERM_BP, PERM_SPO2, PERM_SLEEP, PERM_HYDRATION, PERM_BMR
    )

    val ALL_READ_PERMISSIONS: Set<String> = CORE_READ_PERMISSIONS + PERM_BACKGROUND

    fun supportedPermissions(context: Context): Set<String> {
        return try {
            val client = HealthConnectClient.getOrCreate(context)
            val status = client.features.getFeatureStatus(
                androidx.health.connect.client.HealthConnectFeatures.FEATURE_READ_HEALTH_DATA_IN_BACKGROUND
            )
            if (status == androidx.health.connect.client.HealthConnectFeatures.FEATURE_STATUS_AVAILABLE) {
                ALL_READ_PERMISSIONS
            } else {
                CORE_READ_PERMISSIONS
            }
        } catch (_: Exception) {
            CORE_READ_PERMISSIONS
        }
    }

    fun resolveAppVersion(context: Context): String {
        return try {
            val pm = context.packageManager
            val info = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
                pm.getPackageInfo(context.packageName, PackageManager.PackageInfoFlags.of(0))
            } else {
                @Suppress("DEPRECATION")
                pm.getPackageInfo(context.packageName, 0)
            }
            info.versionName?.takeIf { it.isNotBlank() } ?: "1.3.0"
        } catch (_: Exception) {
            "1.3.0"
        }
    }

    fun friendlyExerciseName(type: Int): String {
        return when (type) {
            ExerciseSessionRecord.EXERCISE_TYPE_RUNNING -> "Running"
            ExerciseSessionRecord.EXERCISE_TYPE_RUNNING_TREADMILL -> "Treadmill Run"
            ExerciseSessionRecord.EXERCISE_TYPE_WALKING -> "Walking"
            ExerciseSessionRecord.EXERCISE_TYPE_BIKING -> "Cycling"
            ExerciseSessionRecord.EXERCISE_TYPE_BIKING_STATIONARY -> "Indoor Cycling"
            ExerciseSessionRecord.EXERCISE_TYPE_SWIMMING_POOL, ExerciseSessionRecord.EXERCISE_TYPE_SWIMMING_OPEN_WATER -> "Swimming"
            ExerciseSessionRecord.EXERCISE_TYPE_WEIGHTLIFTING, ExerciseSessionRecord.EXERCISE_TYPE_STRENGTH_TRAINING -> "Weight Training"
            ExerciseSessionRecord.EXERCISE_TYPE_YOGA -> "Yoga"
            ExerciseSessionRecord.EXERCISE_TYPE_PILATES -> "Pilates"
            ExerciseSessionRecord.EXERCISE_TYPE_HIKING -> "Hiking"
            ExerciseSessionRecord.EXERCISE_TYPE_HIGH_INTENSITY_INTERVAL_TRAINING -> "HIIT Workout"
            ExerciseSessionRecord.EXERCISE_TYPE_BADMINTON -> "Badminton"
            ExerciseSessionRecord.EXERCISE_TYPE_SOCCER -> "Football"
            ExerciseSessionRecord.EXERCISE_TYPE_BASKETBALL -> "Basketball"
            ExerciseSessionRecord.EXERCISE_TYPE_TENNIS -> "Tennis"
            ExerciseSessionRecord.EXERCISE_TYPE_ELLIPTICAL -> "Elliptical"
            ExerciseSessionRecord.EXERCISE_TYPE_ROWING_MACHINE -> "Rowing"
            else -> "Workout"
        }
    }

    fun friendlyOriginName(pkg: String): String {
        val low = pkg.lowercase()
        return when {
            low.contains("samsung") || low.contains("shealth") -> "Samsung Health"
            low.contains("huawei") -> "Huawei Health"
            low.contains("garmin") -> "Garmin Connect"
            low.contains("strava") -> "Strava"
            low.contains("fitbit") -> "Fitbit"
            low.contains("withings") || low.contains("wiscale") -> "Withings"
            low.contains("hm.health") || low.contains("zepplife") -> "Zepp Life"
            low.contains("xiaomi") || low.contains("mi.health") -> "Mi Fitness"
            low.contains("huami") || low.contains("zepp") -> "Zepp / Amazfit"
            low.contains("heytap") -> "OHealth"
            low.contains("google") && low.contains("fit") -> "Google Fit"
            low.contains("polar") -> "Polar Flow"
            low.contains("suunto") -> "Suunto"
            low.contains("coros") -> "COROS"
            low.isNotBlank() -> pkg.substringAfterLast('.').replaceFirstChar { it.uppercase() }
            else -> "Health Connect"
        }
    }

    /**
     * Reads all granted body & vital health metrics (Weight, Body Fat, Muscle, HR, Resting HR,
     * Blood Pressure, SpO2, Sleep, Hydration, BMR) across the given time window.
     */
    suspend fun readHealthMetricsJson(
        client: HealthConnectClient,
        granted: Set<String>,
        rangeStart: Instant,
        rangeEnd: Instant,
        zone: ZoneId,
        seenPackages: MutableSet<String>
    ): JSONArray {
        val byDate = linkedMapOf<String, MutableMap<String, Any>>()

        fun bucket(d: LocalDate, pkg: String): MutableMap<String, Any> {
            if (pkg.isNotBlank()) seenPackages.add(pkg)
            val m = byDate.getOrPut(d.toString()) { mutableMapOf("date" to d.toString()) }
            if (pkg.isNotBlank() && !m.containsKey("source_app")) {
                m["source_app"] = friendlyOriginName(pkg)
            }
            return m
        }

        val filter = TimeRangeFilter.between(rangeStart, rangeEnd)

        if (granted.contains(PERM_WEIGHT)) {
            try {
                val r = withTimeout(3000L) { client.readRecords(ReadRecordsRequest(WeightRecord::class, filter)) }
                for (rec in r.records) {
                    val d = rec.time.atZone(zone).toLocalDate()
                    val kg = (rec.weight.inKilograms * 100.0).roundToInt() / 100.0
                    if (kg in 20.0..350.0) bucket(d, rec.metadata.dataOrigin.packageName)["weight_kg"] = kg
                }
            } catch (_: Exception) {}
        }

        if (granted.contains(PERM_BODY_FAT)) {
            try {
                val r = withTimeout(3000L) { client.readRecords(ReadRecordsRequest(BodyFatRecord::class, filter)) }
                for (rec in r.records) {
                    val d = rec.time.atZone(zone).toLocalDate()
                    val pct = (rec.percentage.value * 100.0).roundToInt() / 100.0
                    if (pct in 2.0..75.0) bucket(d, rec.metadata.dataOrigin.packageName)["body_fat_pct"] = pct
                }
            } catch (_: Exception) {}
        }

        if (granted.contains(PERM_LEAN_MASS)) {
            try {
                val r = withTimeout(3000L) { client.readRecords(ReadRecordsRequest(LeanBodyMassRecord::class, filter)) }
                for (rec in r.records) {
                    val d = rec.time.atZone(zone).toLocalDate()
                    val kg = (rec.mass.inKilograms * 100.0).roundToInt() / 100.0
                    if (kg in 10.0..150.0) bucket(d, rec.metadata.dataOrigin.packageName)["muscle_mass_kg"] = kg
                }
            } catch (_: Exception) {}
        }

        if (granted.contains(PERM_HR)) {
            try {
                val r = withTimeout(3500L) { client.readRecords(ReadRecordsRequest(HeartRateRecord::class, filter, pageSize = 500)) }
                val hrSum = mutableMapOf<String, Long>()
                val hrCnt = mutableMapOf<String, Int>()
                val hrPkg = mutableMapOf<String, String>()
                for (rec in r.records) {
                    val dStr = rec.startTime.atZone(zone).toLocalDate().toString()
                    hrPkg.putIfAbsent(dStr, rec.metadata.dataOrigin.packageName)
                    for (s in rec.samples) {
                        if (s.beatsPerMinute in 30L..230L) {
                            hrSum[dStr] = (hrSum[dStr] ?: 0L) + s.beatsPerMinute
                            hrCnt[dStr] = (hrCnt[dStr] ?: 0) + 1
                        }
                    }
                }
                for ((dStr, cnt) in hrCnt) {
                    if (cnt > 0) {
                        val avg = ((hrSum[dStr] ?: 0L).toDouble() / cnt).roundToInt()
                        bucket(LocalDate.parse(dStr), hrPkg[dStr] ?: "")["heart_rate_avg"] = avg
                    }
                }
            } catch (_: Exception) {}
        }

        if (granted.contains(PERM_RHR)) {
            try {
                val r = withTimeout(3000L) { client.readRecords(ReadRecordsRequest(RestingHeartRateRecord::class, filter)) }
                for (rec in r.records) {
                    val d = rec.time.atZone(zone).toLocalDate()
                    if (rec.beatsPerMinute in 30L..180L) {
                        bucket(d, rec.metadata.dataOrigin.packageName)["resting_hr"] = rec.beatsPerMinute.toInt()
                    }
                }
            } catch (_: Exception) {}
        }

        if (granted.contains(PERM_BP)) {
            try {
                val r = withTimeout(3000L) { client.readRecords(ReadRecordsRequest(BloodPressureRecord::class, filter)) }
                for (rec in r.records) {
                    val d = rec.time.atZone(zone).toLocalDate()
                    val sys = rec.systolic.inMillimetersOfMercury.roundToInt()
                    val dia = rec.diastolic.inMillimetersOfMercury.roundToInt()
                    if (sys in 60..260 && dia in 30..160) {
                        val b = bucket(d, rec.metadata.dataOrigin.packageName)
                        b["bp_sys"] = sys
                        b["bp_dia"] = dia
                    }
                }
            } catch (_: Exception) {}
        }

        if (granted.contains(PERM_SPO2)) {
            try {
                val r = withTimeout(3000L) { client.readRecords(ReadRecordsRequest(OxygenSaturationRecord::class, filter)) }
                for (rec in r.records) {
                    val d = rec.time.atZone(zone).toLocalDate()
                    val pct = (rec.percentage.value * 10.0).roundToInt() / 10.0
                    if (pct in 50.0..100.0) bucket(d, rec.metadata.dataOrigin.packageName)["spo2_pct"] = pct
                }
            } catch (_: Exception) {}
        }

        if (granted.contains(PERM_SLEEP)) {
            try {
                val r = withTimeout(3000L) { client.readRecords(ReadRecordsRequest(SleepSessionRecord::class, filter)) }
                val sleepByDate = mutableMapOf<String, Int>()
                val sleepPkg = mutableMapOf<String, String>()
                for (rec in r.records) {
                    val dStr = rec.endTime.atZone(zone).toLocalDate().toString()
                    val mins = ChronoUnit.MINUTES.between(rec.startTime, rec.endTime).toInt().coerceIn(0, 1440)
                    if (mins >= 15) {
                        sleepByDate[dStr] = (sleepByDate[dStr] ?: 0) + mins
                        sleepPkg.putIfAbsent(dStr, rec.metadata.dataOrigin.packageName)
                    }
                }
                for ((dStr, mins) in sleepByDate) {
                    bucket(LocalDate.parse(dStr), sleepPkg[dStr] ?: "")["sleep_min"] = mins.coerceAtMost(1440)
                }
            } catch (_: Exception) {}
        }

        if (granted.contains(PERM_HYDRATION)) {
            try {
                val r = withTimeout(3000L) { client.readRecords(ReadRecordsRequest(HydrationRecord::class, filter)) }
                val waterByDate = mutableMapOf<String, Int>()
                val waterPkg = mutableMapOf<String, String>()
                for (rec in r.records) {
                    val dStr = rec.startTime.atZone(zone).toLocalDate().toString()
                    val ml = rec.volume.inMilliliters.roundToInt()
                    if (ml > 0) {
                        waterByDate[dStr] = (waterByDate[dStr] ?: 0) + ml
                        waterPkg.putIfAbsent(dStr, rec.metadata.dataOrigin.packageName)
                    }
                }
                for ((dStr, ml) in waterByDate) {
                    bucket(LocalDate.parse(dStr), waterPkg[dStr] ?: "")["water_ml"] = ml.coerceAtMost(15000)
                }
            } catch (_: Exception) {}
        }

        if (granted.contains(PERM_BMR)) {
            try {
                val r = withTimeout(2500L) { client.readRecords(ReadRecordsRequest(BasalMetabolicRateRecord::class, filter)) }
                for (rec in r.records) {
                    val d = rec.time.atZone(zone).toLocalDate()
                    val kcal = rec.basalMetabolicRate.inKilocaloriesPerDay.roundToInt()
                    if (kcal in 500..6000) bucket(d, rec.metadata.dataOrigin.packageName)["bmr_kcal"] = kcal
                }
            } catch (_: Exception) {}
        }

        val arr = JSONArray()
        for ((_, map) in byDate) {
            if (map.keys.any { it != "date" && it != "source_app" }) {
                arr.put(JSONObject(map))
            }
        }
        return arr
    }

    /**
     * Silent full sync (Steps + Workouts + All External Health Metrics) used by both
     * background WorkManager and foreground LauncherActivity auto-sync.
     */
    suspend fun performSilentSync(context: Context, isBackground: Boolean = false): SyncOutcome {
        val token = HealthSyncPrefs.getToken(context)
        val endpoint = HealthSyncPrefs.getEndpoint(context)
        if (token.isBlank()) return SyncOutcome.SKIPPED

        val status = try { HealthConnectClient.getSdkStatus(context) } catch (_: Exception) { return SyncOutcome.SKIPPED }
        if (status != HealthConnectClient.SDK_AVAILABLE) return SyncOutcome.SKIPPED

        val client = HealthConnectClient.getOrCreate(context)
        val granted = try {
            withTimeout(5000L) { client.permissionController.getGrantedPermissions() }
        } catch (_: Exception) {
            return SyncOutcome.RETRYABLE_ERROR
        }
        if (granted.isEmpty()) return SyncOutcome.SKIPPED

        if (isBackground && !granted.contains(PERM_BACKGROUND)) {
            val bgSupported = try {
                client.features.getFeatureStatus(
                    androidx.health.connect.client.HealthConnectFeatures.FEATURE_READ_HEALTH_DATA_IN_BACKGROUND
                ) == androidx.health.connect.client.HealthConnectFeatures.FEATURE_STATUS_AVAILABLE
            } catch (_: Exception) {
                false
            }
            if (bgSupported) {
                return SyncOutcome.SKIPPED
            }
        }

        val hasSteps = granted.contains(PERM_STEPS)
        val hasExercise = granted.contains(PERM_EXERCISE)
        val hasDistance = granted.contains(PERM_DISTANCE)
        val hasCalories = granted.contains(PERM_CALORIES)

        val zone = ZoneId.systemDefault()
        val today = LocalDate.now(zone)
        val startDate7d = today.minusDays(6)
        val rangeStart = startDate7d.atStartOfDay(zone).toInstant()
        val rangeEnd = Instant.now()

        val seenPackages = linkedSetOf<String>()
        val perDayOriginSteps = mutableMapOf<LocalDate, MutableMap<String, Long>>()

        if (hasSteps) {
            try {
                var pageToken: String? = null
                var pages = 0
                do {
                    val resp = withTimeout(5000L) {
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
                        val m = perDayOriginSteps.getOrPut(d) { mutableMapOf() }
                        m[pkg] = (m[pkg] ?: 0L) + rec.count
                    }
                    pageToken = resp.pageToken
                    pages++
                } while (pageToken != null && pages < 4)
            } catch (_: Exception) {}
        }

        val dayMetrics = mutableSetOf<AggregateMetric<*>>()
        if (hasSteps) dayMetrics.add(StepsRecord.COUNT_TOTAL)
        if (hasDistance) dayMetrics.add(DistanceRecord.DISTANCE_TOTAL)
        if (hasCalories) dayMetrics.add(TotalCaloriesBurnedRecord.ENERGY_TOTAL)

        val dailyStepsArr = JSONArray()
        for (offset in 0..6) {
            val d = startDate7d.plusDays(offset.toLong())
            val dStart = d.atStartOfDay(zone).toInstant()
            val dEnd = if (d == today) Instant.now() else d.plusDays(1).atStartOfDay(zone).toInstant()

            var aggSteps = 0L
            var aggDistKm = 0.0
            var aggKcal = 0
            if (dayMetrics.isNotEmpty() && dEnd.isAfter(dStart)) {
                try {
                    val agg = withTimeout(2200L) {
                        client.aggregate(AggregateRequest(dayMetrics, TimeRangeFilter.between(dStart, dEnd)))
                    }
                    if (hasSteps) aggSteps = agg[StepsRecord.COUNT_TOTAL] ?: 0L
                    if (hasDistance) aggDistKm = ((agg[DistanceRecord.DISTANCE_TOTAL]?.inKilometers ?: 0.0) * 100.0).roundToInt() / 100.0
                    if (hasCalories) aggKcal = (agg[TotalCaloriesBurnedRecord.ENERGY_TOTAL]?.inKilocalories ?: 0.0).roundToInt()
                } catch (_: Exception) {}
            }

            val dayOrigins = perDayOriginSteps[d].orEmpty()
            val rawMax = dayOrigins.values.maxOrNull() ?: 0L
            val steps = max(aggSteps, rawMax)
            val topPkg = dayOrigins.maxByOrNull { it.value }?.key ?: ""
            val srcName = if (topPkg.isNotBlank()) friendlyOriginName(topPkg) else "Health Connect"
            val finalDist = if (aggDistKm > 0.0) aggDistKm else ((steps * 0.00074) * 100.0).roundToInt() / 100.0
            val finalKcal = if (aggKcal > 0) aggKcal else (steps * 0.042).roundToInt()

            if (steps > 0 || d == today) {
                dailyStepsArr.put(JSONObject().apply {
                    put("date", d.toString())
                    put("steps", steps)
                    put("distance_km", finalDist)
                    put("calories_kcal", finalKcal)
                    put("source_app", srcName)
                })
            }
        }

        val workoutsArr = JSONArray()
        if (hasExercise) {
            try {
                val exResp = withTimeout(4500L) {
                    client.readRecords(ReadRecordsRequest(ExerciseSessionRecord::class, TimeRangeFilter.between(rangeStart, rangeEnd)))
                }
                for (ex in exResp.records) {
                    val pkg = ex.metadata.dataOrigin.packageName
                    seenPackages.add(pkg)
                    val durMin = max(1.0, ChronoUnit.SECONDS.between(ex.startTime, ex.endTime) / 60.0)
                    var wkDist = 0.0
                    var wkKcal = 0
                    val wkMetrics = mutableSetOf<AggregateMetric<*>>()
                    if (hasDistance) wkMetrics.add(DistanceRecord.DISTANCE_TOTAL)
                    if (hasCalories) wkMetrics.add(TotalCaloriesBurnedRecord.ENERGY_TOTAL)
                    if (wkMetrics.isNotEmpty() && ex.endTime.isAfter(ex.startTime)) {
                        try {
                            val wAgg = withTimeout(1500L) {
                                client.aggregate(AggregateRequest(wkMetrics, TimeRangeFilter.between(ex.startTime, ex.endTime)))
                            }
                            if (hasDistance) wkDist = ((wAgg[DistanceRecord.DISTANCE_TOTAL]?.inKilometers ?: 0.0) * 100.0).roundToInt() / 100.0
                            if (hasCalories) wkKcal = (wAgg[TotalCaloriesBurnedRecord.ENERGY_TOTAL]?.inKilocalories ?: 0.0).roundToInt()
                        } catch (_: Exception) {}
                    }
                    val readableType = friendlyExerciseName(ex.exerciseType)
                    val origin = friendlyOriginName(pkg)
                    val titleStr = ex.title?.takeIf { it.isNotBlank() } ?: "$readableType ($origin)"
                    workoutsArr.put(JSONObject().apply {
                        put("external_id", ex.metadata.id)
                        put("activity_type", readableType.lowercase().replace(" ", "_"))
                        put("title", titleStr)
                        put("duration_min", (durMin * 10.0).roundToInt() / 10.0)
                        put("distance_km", wkDist)
                        put("calories_kcal", wkKcal)
                        put("start_time", ex.startTime.atZone(zone).toLocalDateTime().toString())
                        put("end_time", ex.endTime.atZone(zone).toLocalDateTime().toString())
                        put("source_app", origin)
                    })
                }
            } catch (_: Exception) {}
        }

        val healthMetricsArr = readHealthMetricsJson(client, granted, rangeStart, rangeEnd, zone, seenPackages)

        val sourcesDetected = JSONArray()
        seenPackages.map { friendlyOriginName(it) }.distinct().forEach { sourcesDetected.put(it) }

        val payload = JSONObject().apply {
            put("token", token)
            put("via", "health_connect")
            put("auto_sync", true)
            put("source", if (sourcesDetected.length() > 0) sourcesDetected.getString(0) else "Health Connect")
            put("sources_detected", sourcesDetected)
            put("daily_steps", dailyStepsArr)
            put("workouts", workoutsArr)
            put("health_metrics", healthMetricsArr)
        }.toString()

        val userAgent = "DreamTeam-Android/${resolveAppVersion(context)}"
        val outcome = postSilentJson(endpoint, token, userAgent, payload)
        if (outcome == SyncOutcome.SUCCESS) {
            HealthSyncPrefs.markSyncedNow(context)
        }
        return outcome
    }

    private fun postSilentJson(
        urlStr: String,
        token: String,
        userAgent: String,
        payload: String,
        hops: Int = 0
    ): SyncOutcome {
        var conn: HttpURLConnection? = null
        return try {
            conn = (URL(urlStr).openConnection() as HttpURLConnection).apply {
                requestMethod = "POST"
                instanceFollowRedirects = false
                doOutput = true
                connectTimeout = 12000
                readTimeout = 15000
                setRequestProperty("Content-Type", "application/json; charset=UTF-8")
                setRequestProperty("X-Sync-Token", token)
                setRequestProperty("User-Agent", userAgent)
            }
            OutputStreamWriter(conn.outputStream, Charsets.UTF_8).use { it.write(payload) }
            val code = conn.responseCode
            val loc = conn.getHeaderField("Location")
            if ((code == 301 || code == 302 || code == 307 || code == 308) && !loc.isNullOrBlank() && hops < 2) {
                val nextUrl = if (loc.startsWith("http://") && !loc.lowercase().startsWith("http://localhost")) {
                    "https://" + loc.removePrefix("http://")
                } else loc
                conn.disconnect()
                conn = null
                return postSilentJson(nextUrl, token, userAgent, payload, hops + 1)
            }
            when {
                code in 200..299 -> SyncOutcome.SUCCESS
                code == 401 || code == 403 || code == 400 -> SyncOutcome.SKIPPED
                else -> SyncOutcome.RETRYABLE_ERROR
            }
        } catch (_: Exception) {
            SyncOutcome.RETRYABLE_ERROR
        } finally {
            try { conn?.disconnect() } catch (_: Exception) {}
        }
    }
}

class HealthAutoSyncWorker(
    appContext: Context,
    params: WorkerParameters
) : CoroutineWorker(appContext, params) {

    override suspend fun doWork(): Result {
        return try {
            val outcome = HealthConnectFullReader.performSilentSync(applicationContext, isBackground = true)
            if (outcome == SyncOutcome.RETRYABLE_ERROR && runAttemptCount < 3) {
                Result.retry()
            } else {
                Result.success()
            }
        } catch (_: Exception) {
            if (runAttemptCount < 3) Result.retry() else Result.success()
        }
    }
}

object HealthAutoSyncScheduler {
    private const val WORK_NAME = "dt_health_auto_sync_periodic"
    private const val MIN_FOREGROUND_INTERVAL_MS = 10L * 60L * 1000L // 10 minutes debounce
    private val bgScope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private val isSilentSyncRunning = AtomicBoolean(false)

    @JvmStatic
    fun schedule(context: Context) {
        if (HealthSyncPrefs.getToken(context).isBlank()) return
        try {
            val constraints = Constraints.Builder()
                .setRequiredNetworkType(NetworkType.CONNECTED)
                .build()
            val req = PeriodicWorkRequestBuilder<HealthAutoSyncWorker>(1, TimeUnit.HOURS)
                .setConstraints(constraints)
                .build()
            WorkManager.getInstance(context.applicationContext).enqueueUniquePeriodicWork(
                WORK_NAME,
                ExistingPeriodicWorkPolicy.KEEP,
                req
            )
        } catch (_: Exception) {}
    }

    @JvmStatic
    fun ensureScheduledAndSilentSync(context: Context) {
        val appCtx = context.applicationContext
        if (HealthSyncPrefs.getToken(appCtx).isBlank()) return
        schedule(appCtx)
        val elapsed = System.currentTimeMillis() - HealthSyncPrefs.getLastSyncMs(appCtx)
        if (elapsed < MIN_FOREGROUND_INTERVAL_MS) return
        if (!isSilentSyncRunning.compareAndSet(false, true)) return
        bgScope.launch {
            try {
                HealthConnectFullReader.performSilentSync(appCtx, isBackground = false)
            } catch (_: Exception) {
            } finally {
                isSilentSyncRunning.set(false)
            }
        }
    }
}
