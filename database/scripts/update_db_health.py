
from server import get_db_connection, close_db_connection

def update_database():
    print("Connecting to database...")
    connection = None
    try:
        connection = get_db_connection()
        if not connection:
            print("Failed to connect to database.")
            return

        print("Connected!")
        
        with connection.cursor() as cursor:
            # Check if column exists
            print("Checking if 'health_pic' column exists in 'tb_health_data'...")
            cursor.execute("SHOW COLUMNS FROM tb_health_data LIKE 'health_pic'")
            result = cursor.fetchone()
            
            if not result:
                print("Column 'health_pic' does not exist. Adding it...")
                sql = "ALTER TABLE tb_health_data ADD COLUMN health_pic VARCHAR(255) DEFAULT NULL AFTER recorded_at"
                cursor.execute(sql)
                connection.commit()
                print("Column 'health_pic' added successfully.")
            else:
                print("Column 'health_pic' already exists.")
                
    except Exception as e:
        print(f"An error occurred: {e}")
    finally:
        close_db_connection(connection)
        print("Connection closed.")

if __name__ == "__main__":
    update_database()
