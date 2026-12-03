package dream.team

import android.content.Intent
import android.content.res.Configuration
import android.graphics.Color
import android.graphics.drawable.GradientDrawable
import android.net.Uri
import android.os.Bundle
import android.util.TypedValue
import android.view.Gravity
import android.widget.Button
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import androidx.appcompat.app.AppCompatActivity
import androidx.core.content.res.ResourcesCompat
import androidx.core.view.WindowCompat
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
            window.statusBarColor = Color.parseColor(if (isDark) "#0F172A" else "#F8FAFC")
            WindowCompat.getInsetsController(window, window.decorView)?.isAppearanceLightStatusBars = !isDark
        } catch (_: Exception) {}

        val fontReg = ResourcesCompat.getFont(this, R.font.prompt_regular)
        val fontBold = ResourcesCompat.getFont(this, R.font.prompt_bold)

        val scroll = ScrollView(this).apply {
            isFillViewport = true
            setBackgroundColor(Color.parseColor(if (isDark) "#0F172A" else "#F8FAFC"))
        }

        val root = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER
            setPadding(dp(20), dp(28), dp(20), dp(28))
        }

        val card = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = roundedBg(if (isDark) "#1E2028" else "#FFFFFF", 22, if (isDark) "#34373E" else "#E2E8F0")
            setPadding(dp(22), dp(24), dp(22), dp(24))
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
                "• Steps (ก้าวเดินรายวัน)\n" +
                "• Exercise Sessions (กิจกรรมการออกกำลังกาย)\n" +
                "• Distance & Total Calories Burned (ระยะทางและแคลอรี)\n\n" +
                "ข้อมูลเหล่านี้ใช้เพื่อแสดงความก้าวหน้าการออกกำลังกายในบัญชีของคุณเท่านั้น ไม่มีการขายข้อมูลหรือใช้เพื่อโฆษณา และคุณสามารถยกเลิกสิทธิ์ได้ทุกเมื่อ\n\n" +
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
                startActivity(Intent(Intent.ACTION_VIEW, Uri.parse("https://dreamteam.que-home.com/privacy")))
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
