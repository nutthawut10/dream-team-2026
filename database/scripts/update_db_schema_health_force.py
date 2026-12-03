
from server import get_db_connection, close_db_connection

def update_schema():
    con = get_db_connection()
    try:
        cur = con.cursor()
        
        # Check if columns exist
        cur.execute("SHOW COLUMNS FROM tb_setting LIKE 'set_health_force_enabled'")
        if not cur.fetchone():
            print("Adding set_health_force_enabled column...")
            cur.execute("ALTER TABLE tb_setting ADD COLUMN set_health_force_enabled VARCHAR(10) DEFAULT 'off'")
        else:
            print("set_health_force_enabled column already exists.")

        cur.execute("SHOW COLUMNS FROM tb_setting LIKE 'set_health_force_date'")
        if not cur.fetchone():
            print("Adding set_health_force_date column...")
            cur.execute("ALTER TABLE tb_setting ADD COLUMN set_health_force_date INT DEFAULT 1")
        else:
            print("set_health_force_date column already exists.")
            
        con.commit()
        print("Schema update completed successfully.")
        
    except Exception as e:
        print(f"Error updating schema: {e}")
        con.rollback()
    finally:
        close_db_connection(con)

if __name__ == "__main__":
    update_schema()
