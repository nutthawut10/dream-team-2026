
from server import get_db_connection, close_db_connection
from datetime import datetime

def debug_health_status(username):
    con = get_db_connection()
    try:
        cur = con.cursor()
        current_month = datetime.now().strftime('%Y-%m')
        print(f"Checking for user: {username}")
        print(f"Current month: {current_month}")

        # Check ALL records for this user in this month
        sql_all = """
            SELECT id, health_status, recorded_at, DATE_FORMAT(recorded_at, '%%Y-%%m') as month_str
            FROM tb_health_data 
            WHERE mem_fname = %s 
            ORDER BY recorded_at DESC
        """
        cur.execute(sql_all, (username,))
        records = cur.fetchall()
        
        print(f"Found {len(records)} total records for user:")
        for r in records:
            print(f"ID: {r['id']}, Status: {r['health_status']} ({type(r['health_status'])}), Date: {r['recorded_at']}, MonthStr: {r['month_str']}")
            
            # Simulate the check logic
            is_match_month = r['month_str'] == current_month
            is_approved = str(r['health_status']) == '1'
            print(f"  -> Match Month? {is_match_month}, Is Approved? {is_approved}")

        # Run the actual check logic
        sql_check = """
            SELECT COUNT(*) 
            FROM tb_health_data 
            WHERE mem_fname = %s 
            AND DATE_FORMAT(recorded_at, '%%Y-%%m') = %s
            AND health_status = 1
        """
        cur.execute(sql_check, (username, current_month))
        result = cur.fetchone()
        print(f"\nQUERY RESULT: {result[0]}")
        
    except Exception as e:
        print(f"Error: {e}")
    finally:
        close_db_connection(con)

if __name__ == "__main__":
    # You might need to change 'admin' to the actual username causing issues
    debug_health_status('admin') 
