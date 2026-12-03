from datetime import datetime, date
from server import get_db_connection, close_db_connection
from app.services.line_notify import linenotify
import time
import logging

logger = logging.getLogger(__name__)

# List of 20 Unique Birthday Wishes (Thai)
BIRTHDAY_MESSAGES = [
    "🎂 สุขสันต์วันเกิด! ขอให้มีความสุขมาก ๆ สุขภาพแข็งแรง ตลอดปีและตลอดไปนะ 🎉",
    "🎉 HBD! ขอให้ปีนี้เป็นปีที่ดีที่สุด ร่ำรวยความสุขและเงินทอง คิดสิ่งใดก็สมปรารถนา 🎁",
    "🎂 สุขสันต์วันเกิด! ขอให้ทุกวันเต็มไปด้วยรอยยิ้ม และความสำเร็จในทุก ๆ ด้านนะ ✨",
    "🎁 Happy Birthday! ขอให้สุขภาพแข็งแรง ไม่มีโรคภัย ไข้เจ็บ และมีความสุขมาก ๆ 🎉",
    "🎉 สุขสันต์วันเกิด! ขอให้ชีวิตมีแต่เรื่องราวดี ๆ เข้ามา และสมหวังในทุกสิ่งที่ตั้งใจนะ 🎂",
    "🎂 HBD! ขอให้มีความสุข สนุกกับการใช้ชีวิต และขอให้ปีนี้เป็นปีแห่งความสำเร็จ 🎉",
    "✨ สุขสันต์วันเกิด! ขอให้รวย ๆ เฮง ๆ ปัง ๆ สุขภาพแข็งแรง ตลอดปี ตลอดไป 🎁",
    "🎉 Happy Birthday! ขอให้มีความสุขกาย สบายใจ พบเจอแต่กัลยาณมิตรที่ดีนะ 🎂",
    "🎂 สุขสันต์วันเกิด! ขอให้โลกใจดีกับคุณเสมอ ยิ้มเยอะ ๆ มีความสุขมาก ๆ นะ 🎉",
    "🎁 HBD! ขอให้เป็นปีที่สดใส ราบรื่นทุกเรื่อง และประสบความสำเร็จอย่างงดงาม ✨",
    "🎉 สุขสันต์วันเกิด! ขอให้สุขภาพแข็งแรง มีแรงกายแรงใจทำตามความฝันให้สำเร็จนะ 🎂",
    "🎂 Happy Birthday! ขอให้เงินทองไหลมาเทมา มีใช้ไม่ขาดมือ และมีความสุขทุกวัน 🎉",
    "✨ สุขสันต์วันเกิด! ขอให้ปีนี้พาคุณไปพบกับโอกาสใหม่ ๆ และความสำเร็จที่ยิ่งใหญ่ 🎁",
    "🎉 HBD! ขอให้มีความสุขมาก ๆ คิดเงินได้เงิน คิดทองได้ทอง สมปรารถนาทุกประการ 🎂",
    "🎂 สุขสันต์วันเกิด! ขอให้ความสุขโอบกอดคุณไว้เสมอ ในทุกช่วงเวลาของชีวิต 🎉",
    "🎁 Happy Birthday! ขอให้แข็งแรงทั้งกายและใจ พร้อมลุยกับทุกเรื่องในปีใหม่นี้ ✨",
    "🎉 สุขสันต์วันเกิด! ขอให้ชีวิตราบรื่นเหมือนโรยด้วยกลีบกุหลาบ สุขสมหวังทุกอย่างนะ 🎂",
    "🎂 HBD! ขอให้เป็นคนเก่ง คนดี และมีความสุขในแบบของตัวเองตลอดไป 🎉",
    "✨ สุขสันต์วันเกิด! ขอให้ปีนี้เป็นปีแห่งการเติบโต และความก้าวหน้าในทุก ๆ ด้าน 🎁",
    "🎉 Happy Birthday! ขอให้คุณพบเจอแต่ความรัก ความอบอุ่น และความสุขที่แท้จริงนะ 🎂"
]

def get_birthday_settings(con):
    """Retrieve birthday settings from database."""
    try:
        with con.cursor() as cur:
            cur.execute("SELECT set_bd_notify, set_bd_time, set_bd_msg_index, set_bd_last_run, set_linetoken FROM tb_setting LIMIT 1")
            return cur.fetchone()
    except Exception as e:
        logger.error(f"Error fetching birthday settings: {e}")
        return None

def update_birthday_last_run(con, msg_index):
    """Update the last run date and increment message index."""
    try:
        with con.cursor() as cur:
            next_index = (msg_index + 1) % len(BIRTHDAY_MESSAGES)
            today_str = date.today().strftime('%Y-%m-%d')
            cur.execute("UPDATE tb_setting SET set_bd_last_run = %s, set_bd_msg_index = %s", (today_str, next_index))
            con.commit()
            return True
    except Exception as e:
        logger.error(f"Error updating birthday run status: {e}")
        return False

def check_birthday_task():
    """Main task to check for birthdays and send notifications."""
    con = None
    try:
        con = get_db_connection()
        if not con:
            logger.error("Birthday Task: Cannot connect to DB")
            return

        settings = get_birthday_settings(con)
        if not settings:
            return

        # Check if feature is enabled
        if settings['set_bd_notify'] != 1:
            return # Disabled

        # Check LINE Bot OR legacy token
        from app.services.line_bot_service import is_line_bot_ready, push_to_group
        bot_ready = is_line_bot_ready(feature='birthday')
        if not bot_ready and not settings['set_linetoken']:
            return

        # Check if already run today
        today = date.today()
        today_str = today.strftime('%Y-%m-%d')
        last_run = settings['set_bd_last_run']
        if last_run:
            last_run_str = last_run.strftime('%Y-%m-%d') if hasattr(last_run, 'strftime') else str(last_run)[:10]
            if last_run_str == today_str:
                return # Already ran today

        # Check time (Simple check: is current time >= set time)
        # We rely on this running periodically (e.g. every minute)
        # Note: If server restarts or loop misses exact minute, >= ensures it runs eventually today
        target_time_str = settings['set_bd_time'] or '09:00'
        current_time_str = datetime.now().strftime('%H:%M')
        
        if current_time_str < target_time_str:
            return # Not time yet

        # --- Process Birthdays ---
        
        # Find members born today
        # Note: MySQL MONTH(bdate) and DAY(bdate)
        with con.cursor() as cur:
            # Check for members whose birthday is today (ignoring year)
            # Filter active members? Assuming all members.
            # typo in db: mem_birdthdate
            sql = """
                SELECT mem_fname, mem_lname, DATE_FORMAT(mem_birdthdate, '%Y') as birth_year 
                FROM tb_member 
                WHERE mem_status = 1 AND MONTH(mem_birdthdate) = MONTH(CURRENT_DATE()) AND DAY(mem_birdthdate) = DAY(CURRENT_DATE())
            """
            cur.execute(sql)
            birthday_members = cur.fetchall()

        if birthday_members:
            # Prepare Message
            msg_index = int(settings['set_bd_msg_index'] or 0) % len(BIRTHDAY_MESSAGES)
            base_msg = BIRTHDAY_MESSAGES[msg_index]
            
            names = [f"{m['mem_fname']} {m['mem_lname']}" for m in birthday_members]
            names_str = ", ".join(names)
            
            final_msg = f"{base_msg}\n\nวันนี้เป็นวันเกิดของ: {names_str} \n🎂 มาร่วมอวยพรกันเถอะ!"
            
            logger.info(f"Sending Birthday Message: {final_msg}")
            
            # Send via LINE Bot (preferred) or legacy LINE Notify
            if bot_ready:
                res, _ = push_to_group(final_msg, event_type='birthday', con=con)
            else:
                res = linenotify(final_msg)
            
            if res == 200:
                logger.info("Birthday Notification Sent Successfully")
            else:
                logger.error(f"Failed to send Birthday Notification: {res}")

        # Update last run regardless of finding members? 
        # YES, so we don't keep checking today.
        # Even if no one has a birthday, we mark today as 'checked' to avoid unnecessary DB hits?
        # Better: Mark as run so we don't check again today.
        
        update_birthday_last_run(con, settings['set_bd_msg_index'] or 0)
        
    except Exception as e:
        logger.error(f"Error in check_birthday_task: {e}")
    finally:
        if con:
            close_db_connection(con)

def get_upcoming_birthdays():
    """Get list of members ordered by upcoming birthdays."""
    con = None
    try:
        con = get_db_connection()
        if not con:
            return []
            
        with con.cursor() as cur:
            # Complex logic to sort by next birthday
            # We want: If birthday is today or later this year -> current year birthday
            # If birthday passed this year -> next year birthday
            # Then sort by that calculated date.
            
            # Simplified SQL approach:
            # Calculate 'Next Birthday' date and sort by it.
            # Using mem_birdthdate
            sql = """
            SELECT 
                mem_fname, 
                mem_lname, 
                mem_birdthdate as bdate,
                CASE 
                    WHEN DATE_ADD(mem_birdthdate, INTERVAL YEAR(CURDATE()) - YEAR(mem_birdthdate) YEAR) >= CURDATE()
                    THEN DATE_FORMAT(DATE_ADD(mem_birdthdate, INTERVAL YEAR(CURDATE()) - YEAR(mem_birdthdate) YEAR), '%Y-%m-%d')
                    ELSE DATE_FORMAT(DATE_ADD(mem_birdthdate, INTERVAL YEAR(CURDATE()) - YEAR(mem_birdthdate) + 1 YEAR), '%Y-%m-%d')
                END as next_birthday
            FROM tb_member
            WHERE mem_status = 1 AND mem_birdthdate IS NOT NULL
            ORDER BY next_birthday ASC
            LIMIT 50
            """
            cur.execute(sql)
            return cur.fetchall()
    except Exception as e:
        logger.error(f"Error getting upcoming birthdays: {e}")
        return []
    finally:
        if con:
            close_db_connection(con)
