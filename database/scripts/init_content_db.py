from server import get_db_connection
import pymysql

def init_tables():
    con = get_db_connection()
    if not con:
        print("Failed to connect to database")
        return

    try:
        cur = con.cursor()
        
        # Create tb_content
        print("Creating tb_content...")
        cur.execute("""
            CREATE TABLE IF NOT EXISTS tb_content (
                id INT AUTO_INCREMENT PRIMARY KEY,
                topic VARCHAR(255) NOT NULL,
                detail TEXT,
                date DATE NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            ) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
        """)
        
        # Create tb_content_images
        print("Creating tb_content_images...")
        cur.execute("""
            CREATE TABLE IF NOT EXISTS tb_content_images (
                id INT AUTO_INCREMENT PRIMARY KEY,
                content_id INT NOT NULL,
                image_path VARCHAR(255) NOT NULL,
                FOREIGN KEY (content_id) REFERENCES tb_content(id) ON DELETE CASCADE
            ) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
        """)
        
        con.commit()
        print("Tables created successfully!")
        
    except Exception as e:
        print(f"Error creating tables: {e}")
        con.rollback()
    finally:
        con.close()

if __name__ == "__main__":
    init_tables()
