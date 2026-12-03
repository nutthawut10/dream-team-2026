from server import get_db_connection, close_db_connection

def update_schema():
    con = get_db_connection()
    if not con:
        print("Failed to connect to DB")
        return

    try:
        cur = con.cursor()
        
        # Add oauth_provider column
        try:
            cur.execute("ALTER TABLE tb_member ADD COLUMN oauth_provider VARCHAR(50) DEFAULT NULL")
            print("Added oauth_provider column")
        except Exception as e:
            print(f"oauth_provider column might already exist: {e}")

        # Add oauth_uid column
        try:
            cur.execute("ALTER TABLE tb_member ADD COLUMN oauth_uid VARCHAR(255) DEFAULT NULL")
            print("Added oauth_uid column")
        except Exception as e:
            print(f"oauth_uid column might already exist: {e}")

        # Modify mem_pass to be nullable
        try:
            cur.execute("ALTER TABLE tb_member MODIFY COLUMN mem_pass VARCHAR(255) NULL")
            print("Modified mem_pass to be NULL")
        except Exception as e:
            print(f"Failed to modify mem_pass: {e}")

        con.commit()
        print("Schema update completed successfully")

    except Exception as e:
        print(f"Schema update failed: {e}")
    finally:
        close_db_connection(con)

if __name__ == "__main__":
    update_schema()
