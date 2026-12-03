import pymysql
from server import get_db_connection, close_db_connection

def update_schema():
    con = get_db_connection()
    if not con:
        print("Cannot connect to database")
        return

    try:
        cur = con.cursor()
        
        # Check if column exists
        print("Checking for set_report_year column...")
        cur.execute("SHOW COLUMNS FROM tb_setting LIKE 'set_report_year'")
        result = cur.fetchone()
        
        if not result:
            print("Column set_report_year not found. Adding it...")
            # Add the column, default current year (e.g., 2025)
            sql = "ALTER TABLE tb_setting ADD COLUMN set_report_year INT DEFAULT 2025"
            cur.execute(sql)
            con.commit()
            print("Column set_report_year added successfully.")
        else:
            print("Column set_report_year already exists.")
            
    except Exception as e:
        print(f"Error updating schema: {str(e)}")
        con.rollback()
    finally:
        if con:
            close_db_connection(con)

if __name__ == "__main__":
    update_schema()
