import os
try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

HOST = os.environ.get("DB_HOST", "localhost")
USER = os.environ.get("DB_USER", "root")
PASS = os.environ.get("DB_PASS", "")
DATABASE = os.environ.get("DB_NAME", "db_dreamteam")

import pymysql
import threading
import time
import logging
from queue import Queue, Empty
from contextlib import contextmanager
import gc
import signal
import sys
from datetime import datetime, timedelta

# Setup logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Global variables for cleanup
_cleanup_registered = False
_pool_instance = None

class OptimizedConnectionPool:
    def __init__(self, host, user, password, database, max_connections=100):
        self.host = host
        self.user = user
        self.password = password
        self.database = database
        self.max_connections = max_connections
        self._pool = Queue(maxsize=max_connections)
        self._all_connections = []
        self._in_use = set()
        self._connection_info = {}  # Track connection creation time
        self.lock = threading.Lock()
        self._closed = False
        
        # Create minimum connections
        for _ in range(min(2, max_connections)):
            conn = self._create_connection()
            if conn:
                self._pool.put(conn)
    
    def _create_connection(self):
        """Create a new database connection with optimized settings"""
        if self._closed:
            return None
            
        try:
            conn = pymysql.connect(
                host=self.host,
                user=self.user,
                password=self.password,
                database=self.database,
                charset='utf8mb4',
                cursorclass=pymysql.cursors.DictCursor,
                connect_timeout=10,
                read_timeout=60,
                write_timeout=30,
                autocommit=False,
                max_allowed_packet=16*1024*1024  # 16MB
            )
            
            # Track connection info
            with self.lock:
                self._all_connections.append(conn)
                self._connection_info[id(conn)] = {
                    'created': datetime.now(),
                    'last_used': datetime.now()
                }
            
            # Set connection parameters
            with conn.cursor() as cursor:
                cursor.execute("SET SESSION wait_timeout=600")
                cursor.execute("SET SESSION interactive_timeout=600")
                # Commented out for MySQL < 5.7.8 compatibility
# cursor.execute("# Commented out for MySQL < 5.7.8 compatibility
# SET SESSION max_execution_time=30000")
                
            return conn
        except Exception as e:
            logger.error(f"Failed to create connection: {e}")
            return None
    
    def get_connection(self, timeout=10):
        """Get a connection from the pool with health check"""
        if self._closed:
            return None
            
        start_time = time.time()
        
        while time.time() - start_time < timeout:
            try:
                # Try to get from pool
                try:
                    conn = self._pool.get_nowait()
                except Empty:
                    # Create new if under limit
                    # Create new if under limit (Check with lock, Create without lock)
                    should_create = False
                    with self.lock:
                        if len(self._all_connections) < self.max_connections:
                            should_create = True
                            
                    if should_create:
                        conn = self._create_connection()
                        if conn:
                            with self.lock:
                                self._in_use.add(id(conn))
                            return conn
                                
                    # Wait a bit before retry
                    time.sleep(0.1)
                    continue
                
                # Check if connection is still tracked (not removed by cleanup)
                with self.lock:
                    if conn not in self._all_connections:
                        # This is a zombie connection (removed by cleanup but was in queue)
                        # Make sure it's closed and discard
                        try:
                            conn.close()
                        except:
                            pass
                        continue

                # Test connection health only if idle > 30s (avoids remote ping RTT on hot connections)
                try:
                    needs_ping = True
                    with self.lock:
                        info = self._connection_info.get(id(conn))
                        if info and (datetime.now() - info['last_used']).total_seconds() < 30:
                            needs_ping = False
                    if needs_ping:
                        conn.ping(reconnect=True)
                    with self.lock:
                        self._in_use.add(id(conn))
                        if id(conn) in self._connection_info:
                            self._connection_info[id(conn)]['last_used'] = datetime.now()
                    return conn
                except:
                    # Connection dead, remove it
                    self._remove_connection(conn)
                    continue
                    
            except Exception as e:
                logger.error(f"Error getting connection: {e}")
                time.sleep(0.1)
        
        logger.error("Timeout getting connection from pool")
        return None
    
    def return_connection(self, conn):
        """Return connection to pool with cleanup"""
        if not conn or self._closed:
            return
            
        try:
            # Check if connection is still valid
            if getattr(conn, '_closed', True):
                self._remove_connection(conn)
                return

            with self.lock:
                if id(conn) not in self._in_use and conn in list(self._pool.queue):
                    return
                self._in_use.discard(id(conn))
                if id(conn) in self._connection_info:
                    self._connection_info[id(conn)]['last_used'] = datetime.now()
                
            # Reset connection state
            try:
                conn.rollback()
            except:
                self._remove_connection(conn)
                return
            
            # Return to pool if healthy
            try:
                self._pool.put_nowait(conn)
            except:
                # Pool full, close connection
                self._remove_connection(conn)
                
        except Exception as e:
            logger.error(f"Error returning connection: {e}")
            self._remove_connection(conn)
    
    def _remove_connection(self, conn):
        """Remove a connection from tracking"""
        try:
            conn.close()
        except:
            pass
            
        with self.lock:
            self._in_use.discard(id(conn))
            if conn in self._all_connections:
                self._all_connections.remove(conn)
            if id(conn) in self._connection_info:
                del self._connection_info[id(conn)]
    
    def cleanup_idle_connections(self, max_idle_time=300):
        """Remove connections idle for too long (only those not currently in use)"""
        if self._closed:
            return
            
        current_time = datetime.now()
        to_remove = []
        
        with self.lock:
            for conn in self._all_connections[:]:
                conn_id = id(conn)
                if conn_id in self._in_use:
                    continue
                if conn_id in self._connection_info:
                    last_used = self._connection_info[conn_id]['last_used']
                    if (current_time - last_used).total_seconds() > max_idle_time:
                        to_remove.append(conn)
        
        for conn in to_remove:
            logger.info(f"Removing idle connection: {id(conn)}")
            self._remove_connection(conn)
    
    def get_pool_status(self):
        """Get current pool status"""
        with self.lock:
            return {
                'total_connections': len(self._all_connections),
                'available_connections': self._pool.qsize(),
                'max_connections': self.max_connections
            }
    
    def close_all(self):
        """Close all connections and mark pool as closed"""
        self._closed = True
        
        # Empty the queue
        while not self._pool.empty():
            try:
                conn = self._pool.get_nowait()
                conn.close()
            except:
                pass
        
        # Close all tracked connections
        with self.lock:
            for conn in self._all_connections[:]:
                try:
                    conn.close()
                except:
                    pass
            self._all_connections.clear()
            self._connection_info.clear()

# Create global connection pool with optimized settings
def create_connection_pool():
    global _pool_instance
    if _pool_instance is None:
        _pool_instance = OptimizedConnectionPool(
            host=HOST,
            user=USER,
            password=PASS,
            database=DATABASE,
            max_connections=100  # Increased for performance
        )
    return _pool_instance

# Get or create pool
connection_pool = create_connection_pool()

# Thread-local storage with re-entrant reference counting
class ThreadLocalManager:
    def __init__(self):
        self._locals = threading.local()
    
    def get_connection(self):
        return getattr(self._locals, 'connection', None)
    
    def get_depth(self):
        return getattr(self._locals, 'depth', 0)
    
    def set_connection(self, conn):
        self._locals.connection = conn
        self._locals.depth = 1

    def inc_depth(self):
        self._locals.depth = getattr(self._locals, 'depth', 0) + 1

    def dec_depth(self):
        d = max(0, getattr(self._locals, 'depth', 0) - 1)
        self._locals.depth = d
        return d
    
    def clear_connection(self):
        self._locals.connection = None
        self._locals.depth = 0

thread_manager = ThreadLocalManager()

def get_db_connection():
    """Get database connection with re-entrant reference counting and health check"""
    try:
        # Check thread-local first
        conn = thread_manager.get_connection()
        if conn:
            try:
                if not getattr(conn, '_closed', True):
                    thread_manager.inc_depth()
                    return conn
            except Exception:
                pass
            logger.warning("Thread-local connection is dead. Getting a new one.")
            thread_manager.clear_connection()
            if connection_pool:
                connection_pool._remove_connection(conn)

        # Get from pool
        if connection_pool and not connection_pool._closed:
            logger.debug(f"Pool status before getting connection: {connection_pool.get_pool_status()}")
            conn = connection_pool.get_connection()
            if conn:
                thread_manager.set_connection(conn)
                logger.debug(f"Got connection {id(conn)} from pool.")
                return conn

        # ถ้าไม่สามารถดึง connection จาก pool ได้ ให้แสดง error แทนการสร้างใหม่
        if connection_pool:
            logger.error(f"Could not get connection from pool. Pool status: {connection_pool.get_pool_status()}")
        raise Exception("Could not get a database connection from the pool.")

    except Exception as e:
        logger.error(f"Database connection error: {e}")
        return None

def close_db_connection(conn):
    """Close connection safely (only returns to pool when re-entrant depth reaches 0)"""
    if not conn:
        return
        
    try:
        if thread_manager.get_connection() == conn:
            remaining = thread_manager.dec_depth()
            if remaining > 0:
                return
            thread_manager.clear_connection()
        
        # Return to pool
        if connection_pool and not connection_pool._closed:
            connection_pool.return_connection(conn)
        else:
            # Direct close if pool is closed
            try:
                conn.close()
            except:
                pass
                
    except Exception as e:
        logger.error(f"Error closing connection: {e}")


def return_thread_connection():
    """Force-return any leaked thread-local DB connection at request teardown (fast, no gc.collect)."""
    try:
        conn = thread_manager.get_connection()
        thread_manager.clear_connection()
        if conn:
            if connection_pool and not connection_pool._closed:
                connection_pool.return_connection(conn)
            else:
                try:
                    conn.close()
                except Exception:
                    pass
    except Exception as e:
        logger.error(f"return_thread_connection error: {e}")

def execute_query(query, params=None, commit=False):
    """Execute query with automatic connection management"""
    conn = None
    cursor = None
    try:
        conn = get_db_connection()
        if not conn:
            raise Exception("Cannot get database connection")
        
        cursor = conn.cursor()
        cursor.execute(query, params)
        
        if commit:
            conn.commit()
            return cursor.lastrowid if cursor.lastrowid else cursor.rowcount
        else:
            return cursor.fetchall()
            
    except Exception as e:
        if conn and commit:
            try:
                conn.rollback()
            except:
                pass
        logger.error(f"Query error: {e}")
        raise
    finally:
        if cursor:
            try:
                cursor.close()
            except:
                pass
        close_db_connection(conn)

def cleanup_connections():
    """Cleanup idle connections and return any leaked thread-local connection"""
    try:
        return_thread_connection()
        
        # Cleanup idle connections in pool
        if connection_pool and not connection_pool._closed:
            connection_pool.cleanup_idle_connections()
            
    except Exception as e:
        logger.error(f"Cleanup error: {e}")

def cleanup_pool():
    """Complete cleanup of connection pool"""
    global connection_pool
    if connection_pool:
        try:
            connection_pool.close_all()
            logger.info("Connection pool closed")
        except Exception as e:
            logger.error(f"Error closing pool: {e}")

def check_db_health():
    """Check database health"""
    try:
        result = execute_query("SELECT 1 as health")
        return bool(result)
    except:
        return False

@contextmanager
def get_db():
    """Context manager for database connections"""
    conn = None
    try:
        conn = get_db_connection()
        yield conn
    finally:
        if conn:
            close_db_connection(conn)

# Register cleanup handlers
def register_cleanup_handlers():
    global _cleanup_registered
    if not _cleanup_registered:
        import atexit
        atexit.register(cleanup_pool)
        
        # Handle signals
        def signal_handler(sig, frame):
            logger.info('Shutting down gracefully...')
            cleanup_pool()
            sys.exit(0)
        
        if threading.current_thread() is threading.main_thread():
            signal.signal(signal.SIGINT, signal_handler)
            signal.signal(signal.SIGTERM, signal_handler)
        _cleanup_registered = True

# Auto-register cleanup
register_cleanup_handlers()

# Background cleanup task
def start_background_cleanup(interval=300):
    """Start background cleanup task"""
    def cleanup_task():
        while True:
            try:
                time.sleep(interval)
                cleanup_connections()
                status = connection_pool.get_pool_status() if connection_pool else {}
                logger.info(f"Pool status: {status}")
            except Exception as e:
                logger.error(f"Background cleanup error: {e}")
    
    import threading
    cleanup_thread = threading.Thread(target=cleanup_task, daemon=True)
    cleanup_thread.start()

# Start background cleanup
# Reduced frequency to avoid locking (every 10 minutes)
start_background_cleanup(interval=600)

# Auto Gen background task should be started from the main application entry point
# to avoid circular imports and 'app' not defined errors.


def ensure_performance_indexes():
    """Create missing DB indexes on hot lookup/filter columns (idempotent)."""
    indexes = [
        ("tb_workout_inputdata", "idx_wo_user_date", "(mem_user, wo_date)"),
        ("tb_workout_inputdata", "idx_wo_chk_date", "(wo_checking, wo_date)"),
        ("tb_health_data", "idx_hl_user_rec", "(mem_fname, recorded_at)"),
        ("tb_health_data", "idx_hl_status", "(health_status)"),
        ("tb_workout_cheers", "idx_wc_wo_sender", "(workout_id, sender_user)"),
        ("tb_member", "idx_mem_user_status", "(mem_user, mem_status)"),
    ]
    con = None
    try:
        con = get_db_connection()
        if not con:
            return
        with con.cursor() as cur:
            for tbl, idx_name, cols in indexes:
                try:
                    cur.execute(f"CREATE INDEX {idx_name} ON {tbl} {cols}")
                except Exception:
                    pass
        con.commit()
    except Exception as e:
        logger.warning(f"ensure_performance_indexes warning: {e}")
    finally:
        if con:
            close_db_connection(con)