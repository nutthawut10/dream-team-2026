from server import get_db_connection, close_db_connection

def check_columns():
    conn = get_db_connection()
    try:
        with conn.cursor() as cursor:
            cursor.execute("DESCRIBE tb_health_data")
            columns = [row[0] for row in cursor.fetchall()]
            print(columns)
    except Exception as e:
        print(f"Error: {e}")
    finally:
        close_db_connection(conn)

if __name__ == "__main__":
    check_columns()
