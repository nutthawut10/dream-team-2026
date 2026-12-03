import pymysql
from server import get_db_connection, close_db_connection

def update_db():
    conn = None
    try:
        conn = get_db_connection()
        if not conn:
            print("Cannot connect to database")
            return

        with conn.cursor() as cursor:
            # Create tb_auto_gen_config table
            sql = """
            CREATE TABLE IF NOT EXISTS `tb_auto_gen_config` (
              `id` int(11) NOT NULL AUTO_INCREMENT,
              `mem_user` varchar(100) NOT NULL,
              `auto_time` varchar(10) NOT NULL DEFAULT '08:00',
              `enabled` int(1) DEFAULT 1,
              `last_run_date` date DEFAULT NULL,
              `created_at` timestamp DEFAULT CURRENT_TIMESTAMP,
              PRIMARY KEY (`id`)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
            """
            cursor.execute(sql)
            print("Table 'tb_auto_gen_config' created or already exists.")
            
        conn.commit()
        print("Database schema updated successfully.")

    except Exception as e:
        print(f"Error updating database: {e}")
        if conn:
            conn.rollback()
    finally:
        if conn:
            close_db_connection(conn)

if __name__ == "__main__":
    update_db()
