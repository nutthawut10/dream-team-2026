from server import get_db_connection, close_db_connection
import pymysql

def create_health_table():
    conn = get_db_connection()
    try:
        with conn.cursor() as cursor:
            # Check if table exists
            cursor.execute("SHOW TABLES LIKE 'tb_health_data'")
            if cursor.fetchone():
                print("Table tb_health_data already exists.")
            else:
                sql = """
                CREATE TABLE tb_health_data (
                    id INT AUTO_INCREMENT PRIMARY KEY,
                    mem_fname VARCHAR(255) NOT NULL,
                    weight DECIMAL(5,2),
                    bp_sys INT,
                    bp_dia INT,
                    body_fat DECIMAL(5,2),
                    muscle_mass DECIMAL(5,2),
                    visceral_fat INT,
                    bmr INT,
                    metabolic_age INT,
                    recorded_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                    INDEX (mem_fname),
                    INDEX (recorded_at)
                ) CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
                """
                cursor.execute(sql)
                conn.commit()
                print("Table tb_health_data created successfully.")
    except Exception as e:
        print(f"Error creating table: {e}")
    finally:
        close_db_connection(conn)

if __name__ == "__main__":
    create_health_table()
