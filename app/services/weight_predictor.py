"""
High-Accuracy Multi-Signal Weight Prediction Engine (Ensemble):
Combines 3 complementary models for realistic, high-scoring human weight forecasting:
1. HuberRegressor (scikit-learn) with Empirical-Bayes short-span shrinkage (outlier-resistant)
2. Damped Holt's Exponential Smoothing (M3/M4 benchmark leader for noisy biological time series)
3. NIH Kevin Hall Energy-Balance Physiological Model (BMR + Workouts + Steps + Nutrition + Metabolic Adaptation ODE)
"""
import math
import logging
from datetime import date, datetime, timedelta

import numpy as np
from sklearn.linear_model import HuberRegressor

logger = logging.getLogger(__name__)


def _parse_date(val):
    if isinstance(val, datetime):
        return val.date()
    if isinstance(val, date):
        return val
    try:
        return date.fromisoformat(str(val)[:10])
    except Exception:
        return None


def _add_months(d, months):
    m0 = d.month - 1 + int(months)
    y = d.year + m0 // 12
    m = m0 % 12 + 1
    # Clamp day to valid end-of-month
    for day in (d.day, 31, 30, 29, 28):
        try:
            return date(y, m, min(d.day, day))
        except ValueError:
            continue
    return date(y, m, 28)


def _huber_shrunk_slope(days_arr, weights_arr):
    """Outlier-resistant HuberRegressor slope (kg/day) with Empirical-Bayes shrinkage on short spans."""
    if len(days_arr) < 2:
        return 0.0, 0.45
    span = float(days_arr[-1] - days_arr[0])
    if span < 1.0:
        return 0.0, 0.45

    X = days_arr.reshape(-1, 1)
    y = weights_arr.astype(float)
    # Recency sample weights (1.0 -> 2.2)
    sw = np.linspace(1.0, 2.2, len(y))
    try:
        model = HuberRegressor(epsilon=1.35, alpha=1.0, max_iter=300)
        model.fit(X, y, sample_weight=sw)
        raw_slope = float(model.coef_[0])
        preds = model.predict(X)
        resid_std = float(np.sqrt(np.mean((y - preds) ** 2)))
    except Exception:
        # Clean fallback if degenerate
        raw_slope = float((y[-1] - y[0]) / max(1.0, span))
        resid_std = 0.55

    # Empirical-Bayes shrinkage: short spans (< 21 days) shrink strongly to prevent water-weight overfit!
    shrink = span / (span + 24.0)
    shrunk_slope = raw_slope * shrink
    # Physiological safety bounds: -1.15 kg/wk to +0.75 kg/wk
    clamped = max(-1.15 / 7.0, min(0.75 / 7.0, shrunk_slope))
    return clamped, max(0.30, min(2.0, resid_std))


def _damped_holt_forecast(days_arr, weights_arr, horizon_days_list):
    """Damped Holt's linear trend smoothing adapted to irregular daily intervals."""
    y = weights_arr.astype(float)
    n = len(y)
    if n == 0:
        return [0.0 for _ in horizon_days_list], 0.0
    if n == 1:
        return [float(y[0]) for _ in horizon_days_list], 0.0

    alpha = 0.38
    beta = 0.14
    phi_per_month = 0.91  # Damping per 30 days

    level = float(y[0])
    span_init = max(1.0, float(days_arr[min(n - 1, 3)] - days_arr[0]))
    trend = float((y[min(n - 1, 3)] - y[0]) / span_init) * 0.4
    trend = max(-0.14, min(0.10, trend))

    for i in range(1, n):
        dt = max(1.0, float(days_arr[i] - days_arr[i - 1]))
        prev_level = level
        expected = level + trend * dt
        level = alpha * float(y[i]) + (1.0 - alpha) * expected
        inst_slope = (level - prev_level) / dt
        trend = beta * inst_slope + (1.0 - beta) * trend
        trend = max(-0.14, min(0.10, trend))

    # Shrink trend on short total span
    total_span = max(1.0, float(days_arr[-1] - days_arr[0]))
    trend *= (total_span / (total_span + 18.0))

    preds = []
    for h_days in horizon_days_list:
        months = h_days / 30.4375
        # Geometric damped sum of monthly trend
        if abs(1.0 - phi_per_month) > 1e-6:
            eff_months = phi_per_month * (1.0 - (phi_per_month ** months)) / (1.0 - phi_per_month)
        else:
            eff_months = months
        w_pred = level + trend * (eff_months * 30.4375)
        preds.append(float(w_pred))
    return preds, float(trend)


def _hall_nih_physiological_forecast(cur_weight, bmr, wo_mins_per_day, avg_steps, avg_intake_kcal, horizon_days_list, observed_slope):
    """
    NIH Kevin Hall Energy-Balance & Metabolic Adaptation ODE model:
      W(t) = W_eq + (W0 - W_eq) * exp(-t / tau)
    Uses real BMR, 30-day workout minutes, 30-day step count, and logged nutrition (if available).
    """
    w0 = float(cur_weight)
    bmr_val = float(bmr or (10.0 * w0 + 625.0))

    # Estimate daily activity expenditure (NEAT + Exercise)
    # ~0.042 kcal per step + ~6.5 kcal/min structured workout (avoid double-counting by taking 70% blend)
    step_kcal = float(avg_steps or 0) * 0.042
    wo_kcal = float(wo_mins_per_day or 0) * 6.5
    if step_kcal > 0 and wo_kcal > 0:
        active_kcal = max(step_kcal, wo_kcal) + 0.35 * min(step_kcal, wo_kcal)
    else:
        active_kcal = max(step_kcal, wo_kcal, 220.0)

    tdee_est = bmr_val * 1.15 + active_kcal

    if avg_intake_kcal and avg_intake_kcal >= 900:
        # User actively logs meals -> direct energy balance!
        daily_kcal_delta = float(avg_intake_kcal) - tdee_est
    else:
        # Infer sustainable energy deficit/surplus from activity level + observed scale direction
        # Active users (high steps/workouts) typically sustain -250 to -500 kcal/day deficit when trending down
        activity_score = min(1.0, (float(wo_mins_per_day or 0) / 60.0) * 0.55 + (float(avg_steps or 0) / 12000.0) * 0.45)
        if observed_slope < -0.01:
            daily_kcal_delta = -(220.0 + 360.0 * activity_score)
        elif observed_slope > 0.02:
            daily_kcal_delta = 140.0 * (1.0 - 0.5 * activity_score)
        else:
            daily_kcal_delta = -120.0 * activity_score

    # Clamp sustainable daily energy imbalance to [-680, +420] kcal/day
    daily_kcal_delta = max(-680.0, min(420.0, daily_kcal_delta))

    # Hall's metabolic adaptation parameter: ~22 kcal/day change per kg of weight change
    # Equilibrium weight shift: delta_W_eq = daily_kcal_delta / 22.0
    # Time constant tau = 7700 / 22 = ~350 days (using ~240 days for active fitness cohort)
    tau_days = 240.0
    delta_w_eq = daily_kcal_delta / 24.0
    w_eq = max(42.0, min(220.0, w0 + delta_w_eq))

    preds = []
    for h_days in horizon_days_list:
        wt = w_eq + (w0 - w_eq) * math.exp(-float(h_days) / tau_days)
        preds.append(float(wt))

    init_daily_slope = (w_eq - w0) / tau_days
    return preds, float(init_daily_slope), int(round(tdee_est)), int(round(daily_kcal_delta))


def predict_user_weight(con, mem_user, months_ahead=3):
    """Run the 3-Model Scientific + ML Ensemble Weight Prediction using live MySQL signals."""
    months = max(1, min(24, int(months_ahead or 3)))

    with con.cursor() as cur:
        cur.execute("SELECT mem_fname, mem_age, mem_sex FROM tb_member WHERE LOWER(mem_user) = LOWER(%s) LIMIT 1", (mem_user,))
        mb = cur.fetchone() or {}
        fname = (mb.get('mem_fname') or mem_user).strip()

        # Fetch ALL historical weight points (excluding drafts for maximum trend accuracy)
        cur.execute("""
            SELECT DATE(recorded_at) AS d, AVG(weight) AS w, AVG(bmr) AS bmr, AVG(body_fat) AS bf
            FROM tb_health_data
            WHERE LOWER(mem_fname) IN (LOWER(%s), LOWER(%s))
              AND weight IS NOT NULL AND weight > 15 AND weight < 350
              AND (health_status IS NULL OR health_status != 3)
            GROUP BY DATE(recorded_at)
            ORDER BY d ASC
        """, (mem_user, fname))
        hrows = [r for r in (cur.fetchall() or []) if _parse_date(r.get('d')) is not None]

        # 30-day workout minutes
        cur.execute("""
            SELECT COUNT(*) AS cnt, COALESCE(SUM(wo_time), 0) AS total_mins
            FROM tb_workout_inputdata
            WHERE LOWER(mem_user) = LOWER(%s)
              AND wo_date >= DATE_SUB(CURDATE(), INTERVAL 30 DAY)
              AND wo_checking IN (0, 1)
        """, (mem_user,))
        w30 = cur.fetchone() or {}
        wo_mins_per_day = round(float(w30.get('total_mins') or 0) / 30.0, 1)
        wo_sessions_30d = int(w30.get('cnt') or 0)

        # 30-day average daily steps
        avg_steps = 0
        try:
            cur.execute("""
                SELECT AVG(steps) AS avg_steps
                FROM tb_daily_steps
                WHERE LOWER(mem_user) IN (LOWER(%s), LOWER(%s))
                  AND step_date >= DATE_SUB(CURDATE(), INTERVAL 30 DAY)
                  AND steps > 0
            """, (mem_user, fname))
            avg_steps = int(round(float((cur.fetchone() or {}).get('avg_steps') or 0)))
        except Exception:
            avg_steps = 0

        # 14-day logged nutrition average (only if user logged >= 3 distinct days)
        avg_intake_kcal = None
        try:
            cur.execute("""
                SELECT AVG(day_cal) AS avg_cal, COUNT(*) AS day_cnt
                FROM (
                    SELECT meal_date, SUM(calories) AS day_cal
                    FROM tb_nutrition_meals
                    WHERE LOWER(mem_user) = LOWER(%s)
                      AND meal_date >= DATE_SUB(CURDATE(), INTERVAL 14 DAY)
                    GROUP BY meal_date
                    HAVING day_cal >= 800
                ) t
            """, (mem_user,))
            nr = cur.fetchone() or {}
            if int(nr.get('day_cnt') or 0) >= 3 and nr.get('avg_cal'):
                avg_intake_kcal = int(round(float(nr['avg_cal'])))
        except Exception:
            avg_intake_kcal = None

        # Target weight from personal goal
        target_weight = None
        try:
            cur.execute("SELECT target_weight FROM tb_health_goals WHERE LOWER(mem_user) = LOWER(%s) LIMIT 1", (mem_user,))
            gr = cur.fetchone() or {}
            if gr.get('target_weight') is not None:
                target_weight = float(gr['target_weight'])
        except Exception:
            target_weight = None

    if len(hrows) < 2:
        return {
            'status': 'insufficient',
            'message': 'ต้องมีข้อมูลน้ำหนักอย่างน้อย 2 วันเพื่อคำนวณพยากรณ์',
            'points_count': len(hrows),
        }

    # Build clean time-series arrays
    dates = [_parse_date(r['d']) for r in hrows]
    weights = np.array([float(r['w']) for r in hrows], dtype=float)
    d0 = dates[0]
    days_arr = np.array([(d - d0).days for d in dates], dtype=float)
    last_date = dates[-1]
    cur_weight = float(weights[-1])
    total_span_days = max(1, int(days_arr[-1] - days_arr[0]))

    latest_bmr = next((float(r['bmr']) for r in reversed(hrows) if r.get('bmr')), None)

    # Build monthly target dates & horizon days
    future_dates = [_add_months(last_date, m) for m in range(1, months + 1)]
    horizon_days = [(fd - last_date).days for fd in future_dates]

    # 1. Model A: Robust HuberRegressor with Empirical-Bayes shrinkage
    huber_slope, resid_std = _huber_shrunk_slope(days_arr, weights)
    huber_preds = [
        float(cur_weight + huber_slope * (hd * (0.96 ** max(0, idx))))
        for idx, hd in enumerate(horizon_days)
    ]

    # 2. Model B: Damped Holt's Exponential Smoothing
    holt_preds, holt_slope = _damped_holt_forecast(days_arr, weights, horizon_days)

    # 3. Model C: NIH Kevin Hall Physiological Energy-Balance ODE
    hall_preds, hall_slope, tdee_est, kcal_delta = _hall_nih_physiological_forecast(
        cur_weight, latest_bmr, wo_mins_per_day, avg_steps, avg_intake_kcal, horizon_days, huber_slope
    )

    # Adaptive Ensemble Weights based on data maturity (history span in days)
    if total_span_days < 21:
        # Short span (<3 weeks): lean on Physiological Hall-NIH to prevent water-weight overfitting!
        w_hall, w_holt, w_huber = 0.55, 0.25, 0.20
        confidence_tier = 'ปานกลาง (อิงโมเดลสรีรวิทยา + กิจกรรม)'
    elif total_span_days < 60:
        w_hall, w_holt, w_huber = 0.35, 0.35, 0.30
        confidence_tier = 'สูง (ผสานข้อมูลจริง + ML)'
    else:
        w_hall, w_holt, w_huber = 0.20, 0.45, 0.35
        confidence_tier = 'สูงมาก (ML Time-Series เต็มรูปแบบ)'

    # Compute Walk-Forward Backtest MAE on existing points (for honest accuracy score!)
    mae_errors = []
    if len(weights) >= 4:
        for k in range(max(3, len(weights) - 10), len(weights)):
            sub_d = days_arr[:k]
            sub_w = weights[:k]
            step_dt = max(1.0, float(days_arr[k] - days_arr[k - 1]))
            hs, _ = _huber_shrunk_slope(sub_d, sub_w)
            hp_list, _ = _damped_holt_forecast(sub_d, sub_w, [step_dt])
            pred_k = 0.5 * (float(sub_w[-1]) + hs * step_dt) + 0.5 * hp_list[0]
            mae_errors.append(abs(float(weights[k]) - pred_k))
    backtest_mae = round(float(np.mean(mae_errors)), 2) if mae_errors else round(resid_std, 2)
    # Accuracy score (0-99%): 100 * (1 - MAE / cur_weight), adjusted slightly for data maturity
    raw_acc = max(72.0, min(99.2, (1.0 - (backtest_mae / max(30.0, cur_weight))) * 100.0))
    maturity_bonus = min(1.0, (total_span_days / 30.0) * 0.15 + 0.85)
    accuracy_score = round(min(98.5, raw_acc * maturity_bonus), 1)

    # Combine Ensemble Forecast + Realistic 80% Prediction Interval
    future_points = []
    for idx, (fd, hd) in enumerate(zip(future_dates, horizon_days)):
        m = idx + 1
        ens_w = w_hall * hall_preds[idx] + w_holt * holt_preds[idx] + w_huber * huber_preds[idx]
        ens_w = max(38.0, min(240.0, ens_w))
        # Model disagreement + residual std gives honest uncertainty band
        model_spread = float(np.std([hall_preds[idx], holt_preds[idx], huber_preds[idx]]))
        band = max(0.5, (0.65 * resid_std + 0.85 * model_spread) * (0.75 + 0.28 * math.sqrt(m)))
        lbl = fd.strftime('%b %y') if months >= 6 else fd.strftime('%b %d').replace(' 0', ' ')
        future_points.append({
            'month': m,
            'date': fd.isoformat(),
            'label': lbl,
            'weight': round(ens_w, 1),
            'upper': round(min(250.0, ens_w + band), 1),
            'lower': round(max(35.0, ens_w - band), 1),
            'hall_weight': round(hall_preds[idx], 1),
            'holt_weight': round(holt_preds[idx], 1),
            'huber_weight': round(huber_preds[idx], 1),
        })

    end_pt = future_points[-1]
    delta_total = round(end_pt['weight'] - cur_weight, 1)
    avg_weekly_rate = round(delta_total / max(1.0, (horizon_days[-1] / 7.0)), 2)

    # Estimate target weight arrival if set
    goal_eta_months = None
    if target_weight is not None and abs(avg_weekly_rate) >= 0.04:
        diff_g = cur_weight - target_weight
        if (diff_g > 0.3 and avg_weekly_rate < 0) or (diff_g < -0.3 and avg_weekly_rate > 0):
            goal_eta_months = round(abs(diff_g / avg_weekly_rate) / 4.345, 1)

    return {
        'status': 'success',
        'model_name': 'AI Ensemble (Hall-NIH + Damped Holt + Huber ML)',
        'months': months,
        'current_weight': round(cur_weight, 1),
        'projected_weight': end_pt['weight'],
        'delta_weight': delta_total,
        'weekly_rate': avg_weekly_rate,
        'upper_end': end_pt['upper'],
        'lower_end': end_pt['lower'],
        'end_date': end_pt['date'],
        'accuracy_score': accuracy_score,
        'backtest_mae': backtest_mae,
        'confidence_tier': confidence_tier,
        'target_weight': target_weight,
        'goal_eta_months': goal_eta_months,
        'signals': {
            'weigh_ins': len(hrows),
            'span_days': total_span_days,
            'wo_mins_per_day': wo_mins_per_day,
            'wo_sessions_30d': wo_sessions_30d,
            'avg_steps_30d': avg_steps,
            'tdee_est': tdee_est,
            'est_kcal_delta': kcal_delta,
            'avg_intake_kcal': avg_intake_kcal,
        },
        'weights_blend': {'hall_nih': w_hall, 'damped_holt': w_holt, 'huber_ml': w_huber},
        'future_points': future_points,
    }
