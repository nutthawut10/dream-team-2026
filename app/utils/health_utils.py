from server import get_db_connection, close_db_connection
from datetime import datetime
import time

_HEALTH_CACHE = {}
_HEALTH_CACHE_TTL = 30.0


def invalidate_health_cache(username=None):
    """Clear monthly health check cache for a user (or all users)."""
    if not username:
        _HEALTH_CACHE.clear()
        return
    u_low = str(username).strip().lower()
    for k in list(_HEALTH_CACHE.keys()):
        if isinstance(k, tuple) and len(k) >= 1 and k[0] == u_low:
            _HEALTH_CACHE.pop(k, None)


def check_monthly_health_data(username):
    """
    Check if the user has submitted (pending=0 or approved=1) health data for the current month.
    Uses a 30-second in-memory cache to avoid opening a DB connection on every page load.
    """
    if not username:
        return False
    current_month = datetime.now().strftime('%Y-%m')
    cache_key = (username.lower(), current_month)
    now_ts = time.time()
    cached = _HEALTH_CACHE.get(cache_key)
    if cached and (now_ts - cached[1]) < _HEALTH_CACHE_TTL:
        return cached[0]

    con = get_db_connection()
    if not con:
        return False
    try:
        cur = con.cursor()
        sql = """
            SELECT health_status
            FROM tb_health_data
            WHERE LOWER(mem_fname) = LOWER(%s)
            AND DATE_FORMAT(recorded_at, '%%Y-%%m') = %s
        """
        cur.execute(sql, (username, current_month))
        rows = cur.fetchall()

        has_data = False
        for row in rows:
            status = row['health_status'] if isinstance(row, dict) else row[0]
            # Accept both Pending (0) and Approved (1) so submitting the monthly form unlocks the user immediately
            if str(status) in ('0', '0.0', '1', '1.0'):
                has_data = True
                break

        if len(_HEALTH_CACHE) > 500:
            _HEALTH_CACHE.clear()
        _HEALTH_CACHE[cache_key] = (has_data, now_ts)
        return has_data

    except Exception as e:
        print(f"Error checking monthly health data: {e}")
        return False
    finally:
        close_db_connection(con)
