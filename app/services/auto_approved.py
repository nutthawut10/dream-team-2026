import time
import logging
from datetime import datetime, timedelta
from server import get_db_connection, close_db_connection

logger = logging.getLogger(__name__)

STATUS = {
    'status': 'Stopped',
    'last_run': 'Never',
    'next_run': 'Auto (Every 30s Check)',
    'message': 'Waiting to start',
    'last_workout_approved': 0,
    'last_health_approved': 0,
}

_last_workout_interval_ts = 0.0
_last_health_interval_ts = 0.0
_auto_approve_cols_ready = False


def ensure_auto_approve_columns(con):
    """Ensure auto-approve schedule columns exist on tb_setting (cached per process)."""
    global _auto_approve_cols_ready
    if _auto_approve_cols_ready:
        return
    needed = [
        ("set_autoapprove_mode", "VARCHAR(20) NOT NULL DEFAULT 'daily_time'"),
        ("set_autoapprove_time", "VARCHAR(10) NOT NULL DEFAULT '21:00'"),
        ("set_autoapprove_last_run", "VARCHAR(25) DEFAULT NULL"),
        ("set_autoapprove_daily_done", "VARCHAR(15) DEFAULT NULL"),
        ("set_health_autoapprove", "VARCHAR(10) NOT NULL DEFAULT 'off'"),
        ("set_health_autoapprove_mode", "VARCHAR(20) NOT NULL DEFAULT 'daily_time'"),
        ("set_health_autoapprove_time", "VARCHAR(10) NOT NULL DEFAULT '21:00'"),
        ("set_health_autoapprove_interval", "VARCHAR(20) NOT NULL DEFAULT '1'"),
        ("set_health_autoapprove_last_run", "VARCHAR(25) DEFAULT NULL"),
        ("set_health_autoapprove_daily_done", "VARCHAR(15) DEFAULT NULL"),
    ]
    try:
        with con.cursor() as cur:
            cur.execute("SHOW COLUMNS FROM tb_setting")
            existing = {row['Field'] for row in cur.fetchall()}
            added = False
            for col_name, col_def in needed:
                if col_name not in existing:
                    cur.execute(f"ALTER TABLE tb_setting ADD COLUMN {col_name} {col_def}")
                    added = True
            if added:
                con.commit()
            _auto_approve_cols_ready = True
    except Exception as e:
        logger.warning(f"Could not ensure auto_approve columns: {e}")


def approve_pending_workouts(con, setting):
    """Approve pending workout records according to AI or legacy mode.
    Returns tuple (approved_count, skipped_ai_count, ai_confidence)."""
    ai_status = setting.get('set_ai_status', 'off')
    try:
        ai_confidence = int(setting.get('set_ai_confidence', 80) or 80)
    except (ValueError, TypeError):
        ai_confidence = 80

    approved_count = 0
    skipped_ai_count = 0
    with con.cursor() as cur:
        cur.execute("SELECT id, mem_user, wo_pic FROM tb_workout_inputdata WHERE wo_checking = 0 ORDER BY wo_date DESC")
        pending_items = cur.fetchall()
        if not pending_items:
            return 0, 0, ai_confidence

        if ai_status == 'on':
            from app.services.ai_service import predict
            for item in pending_items:
                score, _ = predict(item['mem_user'], item['wo_pic'])
                if score >= ai_confidence:
                    comment = f"AI: Confidence {score:.1f}% (Passed {ai_confidence}%)"
                    cur.execute(
                        "UPDATE tb_workout_inputdata SET wo_checking = 1, wo_approvedby = 'AI Bot', wo_comment = %s WHERE id = %s",
                        (comment, item['id'])
                    )
                    approved_count += 1
                else:
                    comment = f"AI: Confidence {score:.1f}% (Required {ai_confidence}%)"
                    cur.execute("UPDATE tb_workout_inputdata SET wo_comment = %s WHERE id = %s", (comment, item['id']))
                    skipped_ai_count += 1
        else:
            cur.execute("UPDATE tb_workout_inputdata SET wo_checking = 1, wo_approvedby = 'Bot' WHERE wo_checking = 0")
            approved_count = cur.rowcount

        con.commit()
    return approved_count, skipped_ai_count, ai_confidence


def approve_pending_health(con):
    """Approve all pending health records. Returns approved count."""
    with con.cursor() as cur:
        cur.execute("UPDATE tb_health_data SET health_status = 1, health_approvedby = 'AutoBot' WHERE health_status = 0")
        approved_count = cur.rowcount
        con.commit()
    return approved_count


def run_auto_approve_once(target='both', force=False):
    """Run auto-approve check (or forced run). Returns dict with counts and details."""
    global _last_workout_interval_ts, _last_health_interval_ts
    con = None
    result = {
        'workout_approved': 0,
        'workout_skipped_ai': 0,
        'ai_status': 'off',
        'ai_confidence': 80,
        'health_approved': 0,
    }
    now_dt = datetime.now()
    now_hm = now_dt.strftime("%H:%M")
    today_str = now_dt.strftime("%Y-%m-%d")
    now_display = now_dt.strftime("%Y-%m-%d %H:%M")
    now_ts = time.time()

    try:
        con = get_db_connection()
        if not con:
            return result

        ensure_auto_approve_columns(con)
        with con.cursor() as cur:
            cur.execute("SELECT * FROM tb_setting LIMIT 1")
            setting = cur.fetchone()
        if not setting:
            return result

        result['ai_status'] = setting.get('set_ai_status', 'off')
        try:
            result['ai_confidence'] = int(setting.get('set_ai_confidence', 80) or 80)
        except (ValueError, TypeError):
            result['ai_confidence'] = 80

        # 1. Workout Auto Approve
        if target in ('both', 'workout'):
            wo_enabled = setting.get('set_autoapprove') == 'on'
            wo_mode = setting.get('set_autoapprove_mode') or 'daily_time'
            wo_time = (setting.get('set_autoapprove_time') or '21:00').strip()
            wo_daily_done = setting.get('set_autoapprove_daily_done')
            try:
                wo_interval_hrs = max(0.05, float(setting.get('set_interval') or 1))
            except (ValueError, TypeError):
                wo_interval_hrs = 1.0

            should_run_wo = force
            scheduled_daily_wo = False
            if not force and wo_enabled:
                if wo_mode == 'daily_time':
                    if now_hm >= wo_time and wo_daily_done != today_str:
                        should_run_wo = True
                        scheduled_daily_wo = True
                else:
                    if (_last_workout_interval_ts == 0.0) or ((now_ts - _last_workout_interval_ts) >= wo_interval_hrs * 3600):
                        should_run_wo = True

            if should_run_wo:
                cnt, skipped_ai, conf = approve_pending_workouts(con, setting)
                result['workout_approved'] = cnt
                result['workout_skipped_ai'] = skipped_ai
                result['ai_confidence'] = conf
                _last_workout_interval_ts = now_ts
                with con.cursor() as cur:
                    if scheduled_daily_wo:
                        cur.execute(
                            "UPDATE tb_setting SET set_autoapprove_last_run = %s, set_autoapprove_daily_done = %s WHERE id = %s",
                            (now_display, today_str, setting['id'])
                        )
                    else:
                        cur.execute(
                            "UPDATE tb_setting SET set_autoapprove_last_run = %s WHERE id = %s",
                            (now_display, setting['id'])
                        )
                    con.commit()
                STATUS['last_workout_approved'] = cnt

        # 2. Health Auto Approve
        if target in ('both', 'health'):
            h_enabled = setting.get('set_health_autoapprove') == 'on'
            h_mode = setting.get('set_health_autoapprove_mode') or 'daily_time'
            h_time = (setting.get('set_health_autoapprove_time') or '21:00').strip()
            h_daily_done = setting.get('set_health_autoapprove_daily_done')
            try:
                h_interval_hrs = max(0.05, float(setting.get('set_health_autoapprove_interval') or 1))
            except (ValueError, TypeError):
                h_interval_hrs = 1.0

            should_run_h = force
            scheduled_daily_h = False
            if not force and h_enabled:
                if h_mode == 'daily_time':
                    if now_hm >= h_time and h_daily_done != today_str:
                        should_run_h = True
                        scheduled_daily_h = True
                else:
                    if (_last_health_interval_ts == 0.0) or ((now_ts - _last_health_interval_ts) >= h_interval_hrs * 3600):
                        should_run_h = True

            if should_run_h:
                cnt_h = approve_pending_health(con)
                result['health_approved'] = cnt_h
                _last_health_interval_ts = now_ts
                with con.cursor() as cur:
                    if scheduled_daily_h:
                        cur.execute(
                            "UPDATE tb_setting SET set_health_autoapprove_last_run = %s, set_health_autoapprove_daily_done = %s WHERE id = %s",
                            (now_display, today_str, setting['id'])
                        )
                    else:
                        cur.execute(
                            "UPDATE tb_setting SET set_health_autoapprove_last_run = %s WHERE id = %s",
                            (now_display, setting['id'])
                        )
                    con.commit()
                STATUS['last_health_approved'] = cnt_h

        if result['workout_approved'] > 0 or result['health_approved'] > 0 or force:
            STATUS['last_run'] = now_dt.strftime("%Y-%m-%d %H:%M:%S")
            STATUS['message'] = f"Approved Workout: {result['workout_approved']}, Health: {result['health_approved']}"

    except Exception as e:
        logger.error(f"Error in run_auto_approve_once: {e}")
        STATUS['message'] = f"Error: {str(e)}"
    finally:
        if con:
            close_db_connection(con)
    return result


def bot():
    """Legacy entrypoint wrapper."""
    return run_auto_approve_once(target='workout', force=True)


def start_auto_approve_loop():
    logger.info("Bot Auto Approve Scheduler Starting (30s tick)...")
    STATUS['status'] = 'Running'

    while True:
        try:
            STATUS['status'] = 'Active'
            run_auto_approve_once(target='both', force=False)
            next_check = datetime.now() + timedelta(seconds=30)
            STATUS['next_run'] = next_check.strftime("%H:%M:%S")
        except Exception as e:
            logger.error(f"Error in start_auto_approve_loop: {e}")
            STATUS['message'] = f"Error: {str(e)}"
        time.sleep(30)


if __name__ == '__main__':
    start_auto_approve_loop()
