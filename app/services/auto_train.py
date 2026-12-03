import time
from datetime import datetime, timedelta
from server import get_db_connection, close_db_connection
from app.services.ai_service import start_training_async, get_training_status

STATUS = {
    'status': 'Stopped',
    'last_run': 'Never',
    'next_attempt': 'Unknown',
    'message': 'Waiting to start'
}

def auto_train_check():
    """
    Checks if it's time to run auto-training.
    """
    global STATUS
    con = get_db_connection()
    if not con:
        STATUS['message'] = "DB Check Failed"
        return

    try:
        cur = con.cursor()
        sql = "SELECT set_ai_autotrain_days, set_ai_autotrain_time, set_ai_last_trained FROM tb_setting LIMIT 1"
        cur.execute(sql)
        row = cur.fetchone()
        
        if not row:
            return

        days_freq = int(row['set_ai_autotrain_days'] or 0)
        target_time_str = row['set_ai_autotrain_time'] or '00:00'
        last_trained = row['set_ai_last_trained']

        if days_freq <= 0:
            STATUS['status'] = 'Idle (Disabled)'
            STATUS['message'] = 'Auto-train is disabled.'
            return

        now = datetime.now()
        current_time_str = now.strftime("%H:%M")
        
        # Check if time matches (within a small window to avoid missing it, but we run hourly/minutely? 
        # Better: check if "last run was > freq days ago AND current time >= target time")
        
        # Logic:
        # 1. If never trained, run today if time >= target_time
        # 2. If trained, check if (today - last_trained).days >= freq
        # 3. AND check if current_time >= target_time
        # 4. AND check if we haven't already run TODAY (check last_trained date part)
        
        should_run = False
        
        try:
            target_hour, target_min = map(int, target_time_str.split(':'))
            target_time_today = now.replace(hour=target_hour, minute=target_min, second=0, microsecond=0)
        except Exception:
            target_hour, target_min = 0, 0
            target_time_today = now.replace(hour=0, minute=0, second=0, microsecond=0) # Fallback

        if not last_trained:
            # Never run before. Run if we passed the time today.
            if now >= target_time_today:
                should_run = True
        else:
            # Check days diff
            # Reset last_trained time to midnight for accurate day diff
            last_date = last_trained.replace(hour=0, minute=0, second=0, microsecond=0)
            today_date = now.replace(hour=0, minute=0, second=0, microsecond=0)
            
            days_diff = (today_date - last_date).days
            
            if days_diff >= days_freq:
                # Time to run?
                if now >= target_time_today:
                    should_run = True
        
        # Check if already running
        train_status = get_training_status()
        if train_status['status'] == 'running':
            should_run = False
            STATUS['message'] = 'Training already in progress'

        if should_run:
            print(f"[AutoTrain] Triggering training (Freq: {days_freq} days, Target: {target_time_str})")
            STATUS['status'] = 'Triggering Training'
            STATUS['message'] = 'Starting training...'
            
            # Start Training (Both types?)
            # Let's do Approval first, assume that covers it or user preference? 
            # Prompt didn't specify, but "Auto Train Ai" implies general. 
            # Usually one would train both.
            # `start_training_async` launches a thread.
            # We can chain them or just pick one. 
            # Given `ai_service.py` allows one type at a time, we should sequence them or just do 'approval' as priority.
            # Or better, let's create a 'train_all' in ai_service eventually? 
            # reliably: calling start_training_async('approval') is safer for now.
            
            success = start_training_async('approval')
            
            if success:
                # Update last_trained immediately to prevent double trigger
                cur.execute("UPDATE tb_setting SET set_ai_last_trained = %s", (now,))
                con.commit()
                STATUS['last_run'] = now.strftime("%Y-%m-%d %H:%M:%S")
                STATUS['message'] = 'Training triggered successfully'
            else:
                STATUS['message'] = 'Failed to trigger training'

        else:
            STATUS['status'] = 'Monitoring'
            next_run_date = "Unknown"
            if last_trained:
                 next_date = last_trained + timedelta(days=days_freq)
                 STATUS['next_attempt'] = (next_date.replace(hour=target_hour, minute=target_min)).strftime("%Y-%m-%d %H:%M")
            else:
                 STATUS['next_attempt'] = target_time_today.strftime("%H:%M Today")
            STATUS['message'] = f"Waiting for schedule (Freq: {days_freq}d)"

    except Exception as e:
        print(f"[AutoTrain] Error: {e}")
        STATUS['message'] = f"Error: {e}"
        STATUS['status'] = 'Error'
    finally:
        close_db_connection(con)


def start_auto_train_loop():
    print('Auto Train Scheduler Starting...')
    global STATUS
    STATUS['status'] = 'Running'
    
    while True:
        try:
            auto_train_check()
        except Exception as e:
            print(f"[AutoTrain] Loop Error: {e}")
        
        # Check every 10 seconds
        time.sleep(10)

if __name__ == '__main__':
    start_auto_train_loop()
