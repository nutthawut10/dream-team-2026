from server import get_db_connection
import pymysql

def update_schema():
    con = get_db_connection()
    if not con:
        print("Failed to connect to database")
        return

    try:
        cur = con.cursor()
        
        # Check if column exists first
        print("Checking for video_path column...")
        cur.execute("SHOW COLUMNS FROM tb_content LIKE 'video_path'")
        result = cur.fetchone()
        
        if not result:
            print("Adding video_path column to tb_content...")
            cur.execute("ALTER TABLE tb_content ADD COLUMN video_path VARCHAR(255) DEFAULT NULL")
            con.commit()
            print("Column added successfully!")
        else:
            print("Column video_path already exists.")
            
    except Exception as e:
        print(f"Error updating schema: {e}")
        con.rollback()
    finally:
        con.close()

if __name__ == "__main__":
    update_schema()
