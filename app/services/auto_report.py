import pymysql
import sys
import os
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '../../')))

from server import get_db_connection, close_db_connection, HOST, USER, PASS, DATABASE
import requests
import schedule
import random
from datetime import datetime, timedelta
import time
from io import BytesIO
from PIL import Image

try:
    from selenium import webdriver
    from selenium.webdriver.common.by import By
    from selenium.webdriver.support import expected_conditions as EC
    from selenium.webdriver.support.ui import WebDriverWait
    from selenium.webdriver.chrome.service import Service
    from selenium.webdriver.common.keys import Keys
    from selenium.webdriver.common.action_chains import ActionChains
except ImportError:
    webdriver = None
    By = EC = WebDriverWait = Service = Keys = ActionChains = None

# Local get_db_connection removed, using server.get_db_connection


def clickableElement(xpath):
    return WebDriverWait(driver, 10).until(EC.element_to_be_clickable((By.XPATH, xpath)))

def linenotify_weekly_report_pic(message,pic):
    try:
        from app.services.line_bot_service import is_line_bot_ready, push_to_group
        if is_line_bot_ready(feature='report'):
            push_to_group('Weekly Report ' + str(message or ''), event_type='report')
            return
    except Exception as _bot_err:
        print(f"LINE Bot weekly report fallback: {_bot_err}")

    con = None
    try:
        con = get_db_connection()
        if not con:
            print("Cannot connect to database")
            return
            
        cur = con.cursor()
        sql = "SELECT * FROM tb_setting" 
        cur.execute(sql)
        rows = cur.fetchall()
        ACCESS_lineTOKEN = rows[0]['set_linetoken']

        url = 'https://asia-southeast1-lineoa-notify.cloudfunctions.net/api/notify'
        token = ACCESS_lineTOKEN
        img = {'imageFile': open('D:/Dream Team/' + str(pic),'rb')}
        data = {'message': 'Weekly Report' + message}
        headers = {'Authorization':'Bearer ' + token}
        session = requests.Session()
        session_post = session.post(url, headers=headers, data=data, timeout=30)
        
    except requests.exceptions.Timeout:
        print("LINE Notify timeout")
    except Exception as e:
        print(f"Error: {e}")
    finally:
        if con:
            close_db_connection(con)


def linenotify(message):
    try:
        from app.services.line_bot_service import is_line_bot_ready, push_to_group
        if is_line_bot_ready(feature='report'):
            sc, _ = push_to_group(str(message or ''), event_type='report')
            if sc == 200:
                return
            print(f"LINE Bot push_to_group returned {sc}, falling back to lineoa-notify...")
    except Exception as _bot_err:
        print(f"LINE Bot report fallback: {_bot_err}")

    con = None
    try:
        sticker_list = random.choice([[[446],[1988]],[[446],[1989]],[[446],[1990]],[[446],[1991]],[[446],[1992]],[[446],[1993]],[[446],[1994]],[[446],[1995]],[[446],[1996]],[[446],[1997]],[[446],[1998]],[[446],[1999]],[[446],[2000]],[[446],[2001]],[[446],[2002]],[[446],[2003]],[[446],[2004]],[[446],[2005]],[[446],[2006]],[[446],[2007]],[[446],[2008]],[[446],[2009]],[[446],[2010]],[[446],[2011]],[[446],[2012]],[[446],[2013]],[[446],[2014]],[[446],[2015]],[[446],[2016]],[[446],[2017]],[[446],[2018]],[[446],[2019]],[[446],[2020]],[[446],[2021]],[[446],[2022]],[[446],[2023]],[[446],[2024]],[[446],[2025]],[[446],[2026]],[[446],[2027]]])

        con = get_db_connection()
        if not con:
            print("Cannot connect to database")
            return
            
        cur = con.cursor()
        sql = "SELECT * FROM tb_setting" 
        cur.execute(sql)
        rows = cur.fetchall()
        ACCESS_lineTOKEN = rows[0]['set_linetoken']

        url = 'https://asia-southeast1-lineoa-notify.cloudfunctions.net/api/notify'
        token = ACCESS_lineTOKEN
        data = {'message': message}
        headers = {'Authorization':'Bearer ' + token}
        session = requests.Session()
        session_post = session.post(url, headers=headers, data=data, timeout=30)
        
    except requests.exceptions.Timeout:
        print("LINE Notify timeout")
    except Exception as e:
        print(f"Error: {e}")
    finally:
        if con:
            close_db_connection(con)

def linenotify_random(message):
    try:
        from app.services.line_bot_service import is_line_bot_ready, push_to_group
        if is_line_bot_ready(feature='report'):
            sc, _ = push_to_group(str(message or ''), event_type='report')
            if sc == 200:
                return
            print(f"LINE Bot random push returned {sc}, falling back to lineoa-notify...")
    except Exception as _bot_err:
        print(f"LINE Bot random fallback: {_bot_err}")

    con = None
    try:
        con = get_db_connection()
        if not con:
            print("Cannot connect to database")
            return
            
        cur = con.cursor()
        sql = "SELECT * FROM tb_setting" 
        cur.execute(sql)
        rows = cur.fetchall()
        ACCESS_lineTOKEN = rows[0]['set_linetoken']

        url = 'https://asia-southeast1-lineoa-notify.cloudfunctions.net/api/notify'
        token = ACCESS_lineTOKEN
        data = {'message': message}
        headers = {'Authorization':'Bearer ' + token}
        session = requests.Session()
        session_post = session.post(url, headers=headers, data=data, timeout=30)
        
    except requests.exceptions.Timeout:
        print("LINE Notify timeout")
    except Exception as e:
        print(f"Error: {e}")
    finally:
        if con:
            close_db_connection(con)

def bot_random_wo_notify():
    global wo_pic
    con = None
    try:
        date_yesterday = datetime.now() - timedelta(days=1)
        date_yesterday_convert = datetime.strftime(date_yesterday, '%Y-%m-%d')

        con = get_db_connection()
        if not con:
            print("Cannot connect to database")
            return
            
        cur = con.cursor()
        sql = "SELECT id FROM tb_workout_inputdata WHERE wo_date = %s AND wo_linenoti_check = 0" 
        cur.execute(sql,(date_yesterday_convert,))
        id_wo_yesterday = cur.fetchall()

        id_separate_list = []
        for i in range(len(id_wo_yesterday)):
            id_separate = id_wo_yesterday[i]['id']
            id_separate_list.append(id_separate)

        rd_old = ''
        rd_list = []

        for i in range(3):
            rd = random.choice(id_separate_list)
            if rd != rd_old:
                rd_old = rd
                rd_list.append(rd)
            else:
                pass

        for i in range(len(rd_list)):
            id_individual = rd_list[i]
            print(id_individual)

            cur = con.cursor()
            sql = "SELECT * FROM tb_workout_inputdata WHERE id = %s" 
            cur.execute(sql,(id_individual,))
            datas_wo_yesterday = cur.fetchall()

            wo_distance = float(datas_wo_yesterday[0]["wo_distance"])
            fname = datas_wo_yesterday[0]["wo_fname"]
            wo_pic = datas_wo_yesterday[0]["wo_pic"]
            wo_time = datas_wo_yesterday[0]["wo_time"]
            wo_date = datas_wo_yesterday[0]["wo_date"]

            wo_checking = int(datas_wo_yesterday[0]["wo_checking"])

            if wo_checking == 0:
                wo_checking = 'รอ'
            elif wo_checking == 1:
                wo_checking = 'ผ่าน'
            else:
                wo_checking = 'ไม่ผ่าน'

            if wo_distance == 0:
                message = '\n- Random ดึงข้อมูล -'+'\nข้อมูลการออกกำลังกาย' + '\nประจำวันที่: ' + str(wo_date) + '\nของคุณ: ' + str(fname) + '\nระยะเวลา: ' + str(wo_time) + ' นาที'  + '\nสถานะ: ' + str(wo_checking) 
                linenotify_random(message)
            else:
                message = '\n- Random ดึงข้อมูล -'+'\nข้อมูลการออกกำลังกาย' + '\nประจำวันที่: ' + str(wo_date) + '\nของคุณ: ' + str(fname) + '\nระยะทาง: ' + str(wo_distance) + ' km.' + '\nระยะเวลา: ' + str(wo_time) + ' นาที'  + '\nสถานะ: ' + str(wo_checking) 
                linenotify_random(message)

            sql = "UPDATE tb_workout_inputdata set wo_linenoti_check = 1 WHERE id = %s"
            cur.execute(sql,(id_individual,))
            con.commit()

            time.sleep(5)
            
    except Exception as e:
        print(f"Error in bot_random_wo_notify: {e}")
    finally:
        if con:
            close_db_connection(con)

def bot_weekly_report():
    global driver
    try:
        option = webdriver.ChromeOptions()
        option.add_argument("start-maximized")
        option.add_argument("--window-size=400,1050")
        option.add_argument('--disable-gpu')
        option.add_argument('--no-sandbox')
        option.add_argument('--disable-dev-shm-usage')
        option.add_argument('--ignore-ssl-errors=yes')
        option.add_argument('--ignore-certificate-errors')
        option.add_experimental_option("detach", True)

        s = Service('D:/Dream Team/chromedriver.exe')
        driver = webdriver.Chrome(service=s,options=option)
        web = 'http://127.0.0.1:80'
        driver.get(web)

        clickableElement('//*/body/div[2]/div/form/div[1]/input').send_keys('0949')
        clickableElement('//*/body/div[2]/div/form/div[2]/input').send_keys('0949')
        clickableElement('//*/body/div[2]/div/form/div[3]/div/button').click()
        clickableElement('//*/body/div[2]/div[1]/div/a[1]').click()

        ###### snapshot 1 ######
        time.sleep(2)
        png = driver.get_screenshot_as_png() 
        im = Image.open(BytesIO(png))
        im = im.crop((20, 291,463, 639))
        im.save(r'D:/Dream Team/screenshot.png')

        clickableElement('//*/body/div[2]/div[3]/div/div/ul/li[2]/button').click()

        ###### snapshot 1 ######
        time.sleep(2)
        png = driver.get_screenshot_as_png() 
        im = Image.open(BytesIO(png))
        im = im.crop((20, 291,463, 639))
        im.save(r'D:/Dream Team/screenshot1.png')

        driver.execute_script("window.scrollBy(0,1140)", "")

        ###### snapshot 2 ######
        time.sleep(2)
        png = driver.get_screenshot_as_png() 
        im = Image.open(BytesIO(png))
        im = im.crop((19, 2,463, 882))
        im.save(r'D:/Dream Team/screenshot2.png')

        driver.close()

        list_pic = ['screenshot.png','screenshot1.png','screenshot2.png']
        message_list = ['\nกราฟ Top 10 เวลา','\nกราฟ Top 10 ระยะทาง','\nตารางลำดับคะแนน']

        for i in range(len(list_pic)):
            message = message_list[i]
            pic = list_pic[i]
            linenotify_weekly_report_pic(message,pic)
            
    except Exception as e:
        print(f"Error in bot_weekly_report: {e}")
        if 'driver' in locals():
            driver.quit()

def bot_fullreport():
    global driver
    try:
        option = webdriver.ChromeOptions()
        option.add_argument("start-maximized")
        option.add_argument("--window-size=400,1050")
        option.add_argument('--disable-gpu')
        option.add_argument('--no-sandbox')
        option.add_argument('--disable-dev-shm-usage')
        option.add_argument('--ignore-ssl-errors=yes')
        option.add_argument('--ignore-certificate-errors')
        option.add_experimental_option("detach", True)

        s = Service('D:/Dream Team/chromedriver.exe')
        driver = webdriver.Chrome(service=s,options=option)
        web = 'http://127.0.0.1:80'
        driver.get(web)

        clickableElement('//*/body/div[2]/div/form/div[1]/input').send_keys('0949')
        clickableElement('//*/body/div[2]/div/form/div[2]/input').send_keys('0949')
        clickableElement('//*/body/div[2]/div/form/div[3]/div/button').click()
        clickableElement('//*/body/div[2]/div[1]/div/a[1]').click()
        clickableElement('//*/body/div[2]/div[1]/div/button[1]').click()
        clickableElement('//*/body/div[106]/div/div/div[3]/form[1]/button').click()

        time.sleep(5)

        driver.quit()

        list_pic = ['DT_Report1.png','DT_Report2.png']
        message_list = ['\nOfficial Report (Page 1)','\nOfficial Report (Page 2)']

        for i in range(len(list_pic)):
            message = message_list[i]
            pic = list_pic[i]
            linenotify_weekly_report_pic(message,pic)
            
    except Exception as e:
        print(f"Error in bot_fullreport: {e}")
        if 'driver' in locals():
            driver.quit()



def bot():
    con = None
    try:
        con = get_db_connection()
        if not con:
            print("Cannot connect to database")
            return
            
        cur = con.cursor()
        sql_setting = "SELECT set_report_year FROM tb_setting"
        cur.execute(sql_setting)
        setting_res = cur.fetchone()
        report_year = setting_res['set_report_year'] if setting_res and setting_res.get('set_report_year') else 2025
        
        sql = "SELECT wo_fname, COUNT(DISTINCT DATE(wo_date)) as NUM FROM tb_workout_inputdata WHERE wo_checking = 1 AND year(wo_date) = %s GROUP BY wo_fname ORDER BY NUM DESC" 
        cur.execute(sql, (report_year,))
        report = cur.fetchall()

        cur = con.cursor()
        sql = "SELECT * FROM tb_setting"
        cur.execute(sql)
        datas_setting = cur.fetchall()

        operation_day = int(datas_setting[0]['set_dayoperation'])

        # Initialize all members (preserving classic order + Nitiwadee, plus any other active members)
        default_order = [
            'Nutthawut', 'Sirima', 'Samart', 'ธนกร', 'อรรถพล', 'Ronnakit',
            'Adul', 'Nitiwadee', 'Thiti', 'สุภาพร', 'supatsajee', 'Tik',
            'ศุภัทรกริศณ์', 'ธงไชย', 'ธีรพันธ์', 'สุทธิชัย', 'ปรีดา',
            'Pawaris', 'ฐณชน'
        ]
        members = {name: {'name': name, 'num': 0, 'percent': 0.0} for name in default_order}

        # Also include any other active real members from tb_member (excluding review/test accounts)
        try:
            cur.execute("SELECT mem_user, mem_fname FROM tb_member WHERE mem_status = 1 ORDER BY mem_fname")
            for mrow in (cur.fetchall() or []):
                u = (mrow.get('mem_user') or '').strip().lower()
                fn = (mrow.get('mem_fname') or '').strip()
                if fn and fn not in members and u not in ('playreview',) and fn.lower() != 'google':
                    members[fn] = {'name': fn, 'num': 0, 'percent': 0.0}
        except Exception:
            pass

        # Update with actual data
        for i in range(len(report)):
            member_name = report[i]['wo_fname']
            if member_name in members:
                members[member_name]['num'] = report[i]['NUM']
                members[member_name]['percent'] = round((report[i]['NUM']) / max(operation_day, 1) * 100, 1)

        # Build message
        message = 'Activity Daily Report\n  -- รายงานข้อมูลสะสม -- \nรายบุคคล        จำนวน     %\n'

        for name, data in members.items():
            # Format spacing safely
            name_padding = max(2, 20 - len(name))
            num_padding = max(2, 10 - len(str(data['num'])))

            message += f"{name}{' ' * name_padding}{data['num']}{' ' * num_padding}{data['percent']}\n"

        linenotify(message)
        return message
        
    except Exception as e:
        print(f"Error in bot: {e}")
    finally:
        if con:
            close_db_connection(con)

STATUS = {
    'status': 'Stopped',
    'last_run': 'Never',
    'next_run': 'Unknown',
    'message': 'Waiting to start'
}

def start_auto_report_loop():
    print('Bot Auto Report Starting....')
    global STATUS
    STATUS['status'] = 'Running'

    # Initial schedule - will be updated in loop
    current_schedule_time = "09:00"
    schedule.every().day.at(current_schedule_time).do(bot)
    
    while True:
        try:
            STATUS['status'] = 'Checking Schedule'
            STATUS['last_run'] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            
            # Check database setting
            con = get_db_connection()
            run_report = False
            new_schedule_time = current_schedule_time
            
            if con:
                try:
                    cur = con.cursor()
                    sql = "SELECT set_autoreport, set_report_time FROM tb_setting"
                    cur.execute(sql)
                    result = cur.fetchone()
                    if result:
                        if result['set_autoreport'] == 'on':
                            run_report = True
                        
                        # Check if time changed
                        if result.get('set_report_time'):
                            new_schedule_time = result['set_report_time']
                            
                except Exception as e:
                    print(f"Error check setting: {e}")
                    STATUS['message'] = f"Error DB: {e}"
                finally:
                    close_db_connection(con)

            # Update schedule if time changed
            if new_schedule_time != current_schedule_time:
                print(f"Rescheduling report from {current_schedule_time} to {new_schedule_time}")
                schedule.clear()
                schedule.every().day.at(new_schedule_time).do(bot)
                current_schedule_time = new_schedule_time
                STATUS['message'] = f"Rescheduled to {new_schedule_time}"

            if run_report:
                STATUS['message'] = f'Active (Run at {current_schedule_time})'
                schedule.run_pending()
            else:
                STATUS['message'] = 'Disabled (Setting OFF)'
            
            # print(datetime.now())
            STATUS['status'] = 'Sleeping'
            STATUS['next_run'] = (datetime.now() + timedelta(seconds=60)).strftime("%Y-%m-%d %H:%M:%S")
            time.sleep(60) # Check every minute
            
        except Exception as e:
            print(f"Error in main loop: {e}")
            STATUS['message'] = f"Error: {e}"
            time.sleep(60)

if __name__ == '__main__':
    start_auto_report_loop()