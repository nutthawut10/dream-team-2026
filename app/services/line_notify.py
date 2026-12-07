from flask import Blueprint, render_template, request, redirect, url_for, session, flash
from server import get_db_connection, close_db_connection, HOST, USER, PASS, DATABASE
import pymysql
import requests
from PIL import Image
from io import BytesIO
import base64

# Local get_db_connection removed, using server.get_db_connection


def get_line_token():
    """ดึง LINE token จาก database"""
    con = None
    try:
        con = get_db_connection()
        if not con:
            return None
            
        cur = con.cursor()
        sql = "SELECT * FROM tb_setting" 
        cur.execute(sql)
        rows = cur.fetchall()
        if rows:
            return rows[0]['set_linetoken']
        return None
    except Exception as e:
        print(f"Error getting LINE token: {str(e)}")
        return None
    finally:
        if con:
            close_db_connection(con)

def linenotify(message, event_type='general'):
    """ส่งข้อความผ่าน LINE Messaging API Bot (หลัก) หรือ Fallback ไปยัง LINE Notify เดิม"""
    try:
        from app.services.line_bot_service import is_line_bot_ready, push_to_group
        if is_line_bot_ready():
            code, _ = push_to_group(message, event_type=event_type)
            return code
    except Exception as _bot_err:
        print(f"LINE Bot push fallback: {_bot_err}")

    url = 'https://asia-southeast1-lineoa-notify.cloudfunctions.net/api/notify'
    token = get_line_token()
    
    if not token:
        print("Cannot get LINE token")
        return 500
    
    headers = {
        'Authorization': 'Bearer ' + token
    }
    
    payload = {'message': message}
    
    try:
        # เพิ่ม timeout
        response = requests.post(url, headers=headers, data=payload, timeout=30)
        return response.status_code
    except requests.exceptions.Timeout:
        print("LINE Notify timeout")
        return 408
    except Exception as e:
        print(f"Error: {str(e)}")
        return 500

def resize_image_from_url(image_url, max_size=(240, 240)):
    """ดึงรูปจาก URL และย่อขนาด"""
    try:
        # ดึงรูปจาก URL พร้อม timeout
        response = requests.get(image_url, timeout=10)
        if response.status_code != 200:
            return None
            
        # เปิดรูปด้วย PIL
        img = Image.open(BytesIO(response.content))
        
        # แปลงเป็น RGB ถ้าเป็น RGBA
        if img.mode == 'RGBA':
            bg = Image.new('RGB', img.size, (255, 255, 255))
            bg.paste(img, mask=img.split()[3])
            img = bg
        
        # ย่อขนาดรูป
        img.thumbnail(max_size, Image.Resampling.LANCZOS)
        
        # แปลงเป็น base64
        buffered = BytesIO()
        img.save(buffered, format="JPEG", quality=85)
        img_base64 = base64.b64encode(buffered.getvalue()).decode()
        
        return f"data:image/jpeg;base64,{img_base64}"
        
    except requests.exceptions.Timeout:
        print("Image download timeout")
        return None
    except Exception as e:
        print(f"Error resizing image: {str(e)}")
        return None

def linenotify_with_image(message, image_url=None, event_type='workout'):
    """ส่งข้อความพร้อมรูปภาพผ่าน LINE Messaging API Bot (หลัก) หรือ Fallback"""
    try:
        from app.services.line_bot_service import is_line_bot_ready, push_to_group
        if is_line_bot_ready():
            code, _ = push_to_group(message or 'ข้อมูลการออกกำลังกาย', image_url=image_url, event_type=event_type)
            return code
    except Exception as _bot_err:
        print(f"LINE Bot image push fallback: {_bot_err}")

    url = 'https://asia-southeast1-lineoa-notify.cloudfunctions.net/api/notify'
    token = get_line_token()
    
    if not token:
        print("Cannot get LINE token")
        return 500
    
    # ตรวจสอบว่า message ไม่ว่าง
    if not message or message.strip() == '':
        message = 'ข้อมูลการออกกำลังกาย'  # ข้อความ default
    
    headers = {
        'Authorization': 'Bearer ' + token
    }
    
    payload = {'message': message}
    
    if image_url:
        # Debug: แสดง URL ต้นฉบับ
        print(f"[linenotify_with_image] Original URL: {image_url}")
        
        # ตรวจสอบว่าเป็น URL จาก Screenshot หรือไม่
        if 'Screenshot' in image_url and '%20' in image_url:
            # ใช้ URL โดยตรง ไม่ผ่าน proxy
            print("[linenotify_with_image] Screenshot URL detected, using direct URL")
            payload['imageThumbnail'] = image_url
            payload['imageFullsize'] = image_url
        else:
            # ใช้บริการย่อรูปออนไลน์สำหรับรูปปกติ
            thumbnail_url = f"https://images.weserv.nl/?url={image_url}&w=240&h=240&fit=cover&output=jpg"
            fullsize_url = f"https://images.weserv.nl/?url={image_url}&w=1024&h=1024&fit=inside&output=jpg"
            
            payload['imageThumbnail'] = thumbnail_url
            payload['imageFullsize'] = fullsize_url
    
    # Debug: แสดง payload
    print(f"[linenotify_with_image] Sending payload: {payload}")
    
    try:
        # เพิ่ม timeout
        response = requests.post(url, headers=headers, data=payload, timeout=30)
        if response.status_code != 200:
            print(f"Error: {response.text}")
        return response.status_code
    except requests.exceptions.Timeout:
        print("LINE Notify timeout")
        return 408
    except Exception as e:
        print(f"Error: {str(e)}")
        return 500

def linenotify_with_link(message, image_url=None):
    """ส่งข้อความพร้อม link รูปภาพ"""
    if image_url:
        message = f"{message}\n\n📸 ดูรูปภาพ: {image_url}"
    
    return linenotify(message)

def send_workout_notification(message, image_url=None):
    """ฟังก์ชันหลักสำหรับส่งการแจ้งเตือน (ใช้ LINE Messaging API Bot เป็นหลัก ส่งข้อความ+รูปในครั้งเดียว)"""
    try:
        from app.services.line_bot_service import is_line_bot_ready, push_to_group
        if is_line_bot_ready(feature='workout'):
            code, _ = push_to_group(message, image_url=image_url, event_type='workout')
            return code
    except Exception as _bot_err:
        print(f"LINE Bot workout push fallback: {_bot_err}")
    
    # 1. ส่งข้อความก่อนเสมอ (เพื่อให้มั่นใจว่าข้อความจะถูกเห็นแน่นอน)
    print("[NOTIFY] Sending text message first...")
    status1 = linenotify(message)
    print(f"[NOTIFY] Text message status: {status1}")
    
    # 2. ถ้าไม่มีรูป ก็จบแค่นี้
    if not image_url:
        return status1
    
    # 3. ถ้ามีรูป ส่งรูปตามมาแยกเป็นอีกข้อความ
    print(f"[NOTIFY] Sending image: {image_url}")
    
    # ใช้ Caption สั้นๆ สำหรับรูป
    image_caption = "📸 รูปภาพประกอบ"
    status2 = linenotify_with_image(image_caption, image_url)
    
    if status2 == 200:
        print("✅ ส่งรูปสำเร็จ")
        return status1 # ถือว่าสำเร็จถ้าส่งข้อความหลักได้
    
    # 4. ถ้าส่งรูปไม่ได้ ส่งเป็น Link แทน
    print("ส่งรูปไม่ได้ จะส่งเป็น link แทน")
    print("ส่งรูปไม่ได้ จะส่งเป็น link แทน")
    return linenotify_with_link("ดูรูปภาพจาก Link", image_url)

def send_cheer_notification(sender_name, receiver_name, activity_date, activity_desc):
    """ส่งแจ้งเตือนเมื่อมีคนกดส่งกำลังใจ"""
    message = (
        f"\n🎉 มีกำลังใจใหม่ถึงคุณ {receiver_name}!\n\n"
        f"คุณ {sender_name} ส่งกำลังใจ ❤️ ให้ครับ\n"
        f"📅 วันที่: {activity_date}\n"
        f"🏃 ข้อมูล: {activity_desc}\n\n"
        f"สู้ๆ ครับ! ✌️"
    )
    return linenotify(message)

def convert_path_to_url(path, base_url="https://dreamteam.nutthawut.dev"):
    """แปลง path เป็น URL เต็ม และ encode space เป็น %20"""
    if not path:
        return None
    
    # ถ้าเป็น URL เต็มแล้ว
    if path.startswith('https://') or path.startswith('http://'):
        # แปลง space เป็น %20 ถ้ามี
        if ' ' in path:
            path = path.replace(' ', '%20')
        return path
    
    # ถ้าเป็น path
    if path.startswith('/'):
        full_url = base_url + path
    else:
        full_url = base_url + '/' + path
    
    # แปลง space เป็น %20
    if ' ' in full_url:
        full_url = full_url.replace(' ', '%20')
    
    return full_url

def send_workout_notification_separate(message, image_url=None):
    """ส่งข้อความและรูปแยกกัน (ส่งข้อความก่อน แล้วตามด้วยรูป)"""
    
    # 1. ส่งข้อความก่อน
    print("[NOTIFY] Sending text message first...")
    status1 = linenotify(message)
    print(f"[NOTIFY] Text message status: {status1}")
    
    # 2. ถ้ามีรูป ส่งรูปตามมา
    if image_url:
        print(f"[NOTIFY] Sending image: {image_url}")
        
        # ตรวจสอบว่า URL มีปัญหาหรือไม่
        # ถ้ามี %20 หรือมีคำว่า Screenshot แสดงว่าเป็นรูปจาก Huawei Health
        # ซึ่งอาจมีปัญหา ให้ลองส่งรูปดูก่อน ถ้าไม่ได้ค่อยส่ง link
        image_message = "📸 รูปภาพการออกกำลังกาย"
        status2 = linenotify_with_image(image_message, image_url)
        
        # ถ้าส่งรูปไม่ได้ (500 error) ส่ง link แทน
        if status2 != 200:
            print(f"[NOTIFY] Failed to send image (status: {status2}), sending as link instead")
            link_message = f"📸 รูปภาพการออกกำลังกาย\n\nดูรูปได้ที่: {image_url}"
            status2 = linenotify(link_message)
        
        print(f"[NOTIFY] Final status: {status2}")
        
        # Return status ของการส่งทั้งสอง
        if status1 == 200 and status2 == 200:
            return 200
        elif status1 == 200:
            return status2
        else:
            return status1
    
    return status1

line = Blueprint('line',__name__)

@line.route("/line_notify", methods=["POST"])
def Line_notify():
    if 'username' not in session:
        return redirect(url_for('user.Login'))
    if request.method == "POST":
        cur_user = session['username']
        is_admin = (session.get('class') == 'admin')
        wo_id = request.form.get("id")
        if not wo_id:
            flash("ไม่พบข้อมูลรายการออกกำลังกาย")
            return redirect(url_for('mydata.mydata_view'))

        con = None
        try:
            con = get_db_connection()
            if not con:
                raise Exception("Cannot connect to database")

            with con.cursor() as cur:
                if is_admin:
                    cur.execute("SELECT * FROM tb_workout_inputdata WHERE id = %s LIMIT 1", (wo_id,))
                else:
                    cur.execute("SELECT * FROM tb_workout_inputdata WHERE id = %s AND LOWER(mem_user) = LOWER(%s) LIMIT 1", (wo_id, cur_user))
                row = cur.fetchone()
                if not row:
                    flash("ไม่พบข้อมูลหรือไม่มีสิทธิ์ส่งแจ้งเตือนรายการนี้")
                    return redirect(url_for('mydata.mydata_view'))

                cur.execute("UPDATE tb_workout_inputdata SET wo_linenoti_check = 1 WHERE id = %s", (row['id'],))
            con.commit()

            wo_distance = float(row.get('wo_distance') or 0)
            fname = row.get('wo_fname') or row.get('mem_user') or ''
            wo_pic = str(row.get('wo_pic') or '').strip()
            wo_time = row.get('wo_time') or 0
            wo_date = row.get('wo_date')
            chk_val = int(row.get('wo_checking') or 0)
            wo_checking = 'รอ' if chk_val == 0 else ('ผ่าน' if chk_val == 1 else 'ไม่ผ่าน')

            if wo_distance == 0:
                message = f'ข้อมูลการออกกำลังกาย\nประจำวันที่: {wo_date}\nของคุณ: {fname}\nระยะเวลา: {wo_time} นาที\nสถานะ: {wo_checking}'
            else:
                message = f'ข้อมูลการออกกำลังกาย\nประจำวันที่: {wo_date}\nของคุณ: {fname}\nระยะทาง: {wo_distance} km.\nระยะเวลา: {wo_time} นาที\nสถานะ: {wo_checking}'

            image_url = None
            if wo_pic and wo_pic != 'None' and not wo_pic.lower().startswith(('http://', 'https://')):
                clean_rel = wo_pic.lstrip('/').replace(' ', '%20')
                if clean_rel.startswith('static/'):
                    image_url = "https://dreamteam.nutthawut.dev/" + clean_rel

            send_workout_notification(message, image_url)
            flash("ส่งข้อมูล สำเร็จ")
            return redirect(url_for('mydata.mydata_view'))
        except Exception as e:
            print(f"Error in Line_notify: {str(e)}")
            flash("เกิดข้อผิดพลาดในการส่งข้อมูล")
            return redirect(url_for('mydata.mydata_view'))
        finally:
            if con:
                close_db_connection(con)
    
@line.route("/line_notify_report",methods = ["POST"])
def Line_notify_report():
    if 'username' not in session:
        return redirect(url_for('user.Login'))
    if request.method == "POST":
        id = request.form["id"]
        topic_report = request.form["topic_report"]
        detail_report = request.form["detail_report"]

        con = None
        try:
            # ดึงข้อมูลจากฐานข้อมูล
            con = get_db_connection()
            if not con:
                raise Exception("Cannot connect to database")
                
            cur = con.cursor()
            sql = "SELECT * FROM tb_workout_inputdata WHERE id = %s" 
            cur.execute(sql,(id,))
            datas_report = cur.fetchall()
            if not datas_report:
                flash("ไม่พบข้อมูลรายการที่ต้องการแจ้งเตือน")
                return redirect(url_for('mydata.mydata_view'))

            wo_date = datas_report[0]['wo_date']
            wo_fname = datas_report[0]['wo_fname']
            wo_time = datas_report[0]['wo_time']
            wo_pic = datas_report[0]['wo_pic']
            
            # เตรียมข้อความ
            message = f'\nข้อมูลการออกกำลังกาย\nประจำวันที่: {wo_date}\nของคุณ: {wo_fname}\nระยะเวลา: {wo_time} นาที\n-----------------------\n* แจ้งกิจกรรมผิดปกติ *\nหัวข้อ: {topic_report}\nรายละเอียด: {detail_report}'

            # แปลง path เป็น URL เต็ม
            image_url = None
            if wo_pic and wo_pic.startswith('/'):
                base_url = "https://dreamteam.nutthawut.dev"
                image_url = base_url + wo_pic
            elif wo_pic and wo_pic.startswith('https://'):
                image_url = wo_pic
            
            # ส่งข้อความ
            send_workout_notification(message, image_url)

            flash("ส่งข้อมูล สำเร็จ")
            return redirect(url_for('dashboard.Dashboarddata'))
        except Exception as e:
            print(f"Error in Line_notify_report: {str(e)}")
            flash("เกิดข้อผิดพลาดในการส่งข้อมูล")
            return redirect(url_for('dashboard.Dashboarddata'))
        finally:
            if con:
                close_db_connection(con)