from server import get_db_connection, close_db_connection
import pymysql

def update_db_health_approval():
    conn = get_db_connection()
    try:
        with conn.cursor() as cursor:
            # Check if columns already exist by checking schema
            cursor.execute("DESCRIBE tb_health_data")
            columns = [row['Field'] for row in cursor.fetchall()]
            print(f"Current columns: {columns}")

            alter_queries = []
            
            if 'health_status' not in columns:
                alter_queries.append("ADD COLUMN health_status INT DEFAULT 0 COMMENT '0=Pending, 1=Passed, 2=Not Passed'")
            
            if 'health_approvedby' not in columns:
                alter_queries.append("ADD COLUMN health_approvedby VARCHAR(100) DEFAULT NULL")
                
            if 'health_comment' not in columns:
                alter_queries.append("ADD COLUMN health_comment TEXT DEFAULT NULL")

            if alter_queries:
                sql = f"ALTER TABLE tb_health_data {', '.join(alter_queries)}"
                print(f"Executing: {sql}")
                cursor.execute(sql)
                conn.commit()
                print("Table tb_health_data updated successfully.")
            else:
                print("Table tb_health_data already has the required columns.")

    except Exception as e:
        print(f"Error updating table: {e}")
        import traceback
        traceback.print_exc()
    finally:
        close_db_connection(conn)

if __name__ == "__main__":
    update_db_health_approval()
