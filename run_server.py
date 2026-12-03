import subprocess
import os
import time
import sys
from datetime import datetime, timedelta

def start_server():
    """Function to start the Flask server as a subprocess."""
    print(f"[{datetime.now()}] Starting Flask server...")
    # ใช้ sys.executable เพื่อให้แน่ใจว่าใช้ Python interpreter เดียวกัน
    env = os.environ.copy()
    env["DT_WATCH_PARENT"] = "1"
    # Create subprocess with stdin pipe for monitoring
    process = subprocess.Popen([sys.executable, 'view.py'], stdin=subprocess.PIPE, env=env)
    return process

if __name__ == '__main__':
    # กำหนดเวลารีสตาร์ท (2 ชั่วโมง)
    restart_interval = timedelta(hours=2)

    server_process = start_server()
    next_restart_time = datetime.now() + restart_interval

    try:
        while True:
            # ตรวจสอบว่าถึงเวลารีสตาร์ทที่กำหนดหรือยัง
            if datetime.now() >= next_restart_time:
                print(f"[{datetime.now()}] Performing scheduled restart...")
                server_process.terminate() # สั่งปิดโปรเซสเดิม
                server_process.wait() # รอให้โปรเซสปิดสนิท

                server_process = start_server() # เริ่มโปรเซสใหม่
                next_restart_time = datetime.now() + restart_interval # ตั้งเวลาใหม่
                print(f"[{datetime.now()}] Server restarted successfully. Next restart at {next_restart_time}")

            # ตรวจสอบว่าโปรเซส Flask หยุดทำงานเองหรือไม่
            if server_process.poll() is not None:
                print(f"[{datetime.now()}] Server process terminated unexpectedly. Restarting in 10 seconds...")
                time.sleep(10) # หน่วงเวลา 10 วินาที ก่อนเริ่มใหม่

                server_process = start_server()
                next_restart_time = datetime.now() + restart_interval # ตั้งเวลาใหม่หลังเกิดปัญหา

            time.sleep(1) # ตรวจสอบทุกๆ 1 วินาที
    except KeyboardInterrupt:
        print(f"[{datetime.now()}] Shutting down monitor and server...")
        server_process.terminate()
        server_process.wait()
        print("Server has been shut down.")
    except Exception as e:
        print(f"An error occurred in the monitor script: {e}")
        server_process.terminate()
        server_process.wait()