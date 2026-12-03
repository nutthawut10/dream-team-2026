from server import get_db_connection, close_db_connection
import sys

def check_columns():
    conn = None
    try:
        conn = get_db_connection()
        if not conn:
            print("Failed to connect to database")
            return

        with conn.cursor() as cursor:
            print("Checking tb_health_data columns...")
            cursor.execute("DESCRIBE tb_health_data")
            rows = cursor.fetchall()
            print(f"First row type: {type(rows[0])}")
            print(f"First row content: {rows[0]}")
            
            # Handle DictCursor
            if isinstance(rows[0], dict):
                columns = [row['Field'] for row in rows]
            else:
                columns = [row[0] for row in rows]
                
            print(f"Columns: {columns}")
            
            if 'health_status' in columns:
                print("health_status exists.")
            else:
                print("health_status MISSING.")
                
    except Exception as e:
        print(f"Error checking columns: {e}")
        import traceback
        traceback.print_exc()
    finally:
        if conn:
            close_db_connection(conn)

if __name__ == "__main__":
    check_columns()
