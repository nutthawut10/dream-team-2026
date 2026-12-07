package dream.team

import android.content.Intent
import android.content.res.Configuration
import android.graphics.Color
import android.graphics.drawable.GradientDrawable
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.util.TypedValue
import android.view.Gravity
import android.widget.Button
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import androidx.appcompat.app.AppCompatActivity
import androidx.core.content.res.ResourcesCompat
import androidx.core.view.ViewCompat
import androidx.core.view.WindowCompat
import androidx.core.view.WindowInsetsCompat
import kotlin.math.roundToInt

class PermissionsRationaleActivity : AppCompatActivity() {

    private fun dp(v: Int): Int = TypedValue.applyDimension(
        TypedValue.COMPLEX_UNIT_DIP, v.toFloat(), resources.displayMetrics
    ).roundToInt()

    private fun roundedBg(fillHex: String, radiusDp: Int, strokeHex: String? = null): GradientDrawable {
        return GradientDrawable().apply {
            shape = GradientDrawable.RECTANGLE
            cornerRadius = dp(radiusDp).toFloat()
            setColor(Color.parseColor(fillHex))
            if (strokeHex != null) setStroke(dp(1), Color.parseColor(strokeHex))
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)

        val isDark = (resources.configuration.uiMode and Configuration.UI_MODE_NIGHT_MASK) == Configuration.UI_MODE_NIGHT_YES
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

        val fontReg = ResourcesCompat.getFont(this, R.font.prompt_regular)
        val fontBold = ResourcesCompat.getFont(this, R.font.prompt_bold)

        val scroll = ScrollView(this).apply {
            isFillViewport = true
            setBackgroundColor(Color.parseColor(if (isDark) "#0B1120" else "#F2F5FA"))
        }

        val root = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER
            setPadding(dp(20), dp(28), dp(20), dp(28))
        }
        ViewCompat.setOnApplyWindowInsetsListener(root) { v, insets ->
            val bars = insets.getInsets(WindowInsetsCompat.Type.systemBars())
            v.setPadding(dp(20), bars.top + dp(20), dp(20), bars.bottom + dp(24))
            insets
        }

        val card = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = roundedBg(if (isDark) "#162032" else "#FFFFFF", 22, if (isDark) "#27354D" else "#E2E8F0")
            setPadding(dp(22), dp(24), dp(22), dp(24))
            elevation = dp(3).toFloat()
        }

        val badge = TextView(this).apply {
            text = "HEALTH CONNECT PRIVACY"
            typeface = fontBold
            setTextColor(Color.parseColor("#2563EB"))
            textSize = 11f
            setPadding(dp(10), dp(4), dp(10), dp(4))
            background = roundedBg(if (isDark) "#1E293B" else "#EFF6FF", 99)
        }

        val title = TextView(this).apply {
            text = "สิทธิ์ข้อมูลสุขภาพ Dream Team 2027"
            typeface = fontBold
            setTextColor(Color.parseColor(if (isDark) "#F8FAFC" else "#0F172A"))
            textSize = 18.5f
            setPadding(0, dp(10), 0, dp(10))
        }

        val body = TextView(this).apply {
            text = "Dream Team 2027 ขอสิทธิ์อ่านข้อมูลจาก Android Health Connect เฉพาะ:\n\n" +
                "• Steps & Exercise (ก้าวเดินและกิจกรรมการออกกำลังกาย)\n" +
                "• Distance & Calories Burned (ระยะทางและแคลอรี)\n" +
                "• Body Composition (น้ำหนัก เปอร์เซ็นต์ไขมัน มวลกล้ามเนื้อ BMR)\n" +
                "• Vitals & Recovery (อัตราการเต้นหัวใจ ความดันโลหิต SpO2 การนอน และการดื่มน้ำ)\n" +
                "• Background Sync (ซิงก์ข้อมูลอัตโนมัติในพื้นหลัง)\n\n" +
                "ข้อมูลเหล่านี้ใช้เพื่อแสดงความก้าวหน้าสุขภาพในบัญชีของคุณเท่านั้น ไม่มีการขายข้อมูลหรือใช้เพื่อโฆษณา และคุณสามารถยกเลิกสิทธิ์ได้ทุกเมื่อ\n\n" +
                "Dream Team 2027 complies strictly with the Google Play Health Connect Limited Use Policy."
            typeface = fontReg
            setTextColor(Color.parseColor(if (isDark) "#CBD5E1" else "#475569"))
            textSize = 13.5f
            setPadding(0, 0, 0, dp(18))
        }

        val btnPrivacy = Button(this).apply {
            text = "อ่านนโยบายความเป็นส่วนตัว (Privacy Policy)"
            typeface = fontBold
            background = roundedBg("#2563EB", 99)
            setTextColor(Color.WHITE)
            isAllCaps = false
            setPadding(dp(14), dp(11), dp(14), dp(11))
            setOnClickListener {
                try {
                    startActivity(Intent(Intent.ACTION_VIEW, Uri.parse("https://dreamteam.nutthawut.dev/privacy")))
                } catch (_: Exception) {}
            }
        }

        val btnClose = Button(this).apply {
            text = "ปิดหน้าต่าง"
            typeface = fontBold
            background = roundedBg(if (isDark) "#252B3B" else "#F1F5F9", 99)
            setTextColor(Color.parseColor(if (isDark) "#E2E8F0" else "#334155"))
            isAllCaps = false
            setPadding(dp(14), dp(10), dp(14), dp(10))
            setOnClickListener { finish() }
        }

        card.addView(badge, LinearLayout.LayoutParams(LinearLayout.LayoutParams.WRAP_CONTENT, LinearLayout.LayoutParams.WRAP_CONTENT))
        card.addView(title)
        card.addView(body)
        card.addView(btnPrivacy, LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT).apply { bottomMargin = dp(8) })
        card.addView(btnClose, LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT))
        root.addView(card)
        scroll.addView(root)
        setContentView(scroll)
    }
}
