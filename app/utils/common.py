from functools import wraps
from flask import request, copy_current_request_context
import threading
import logging
from server import cleanup_connections, return_thread_connection

logger = logging.getLogger(__name__)

# Request timeout decorator
def timeout(seconds=30):
    def decorator(f):
        @wraps(f)
        def wrapper(*args, **kwargs):
            result = [None]
            exception = [None]
            
            # Create a target function that preserves the request context
            @copy_current_request_context
            def target():
                try:
                    result[0] = f(*args, **kwargs)
                except Exception as e:
                    exception[0] = e
                finally:
                    return_thread_connection()
            
            thread = threading.Thread(target=target, daemon=True)
            thread.start()
            thread.join(seconds)
            
            if thread.is_alive():
                logger.error(f"Request timeout: {request.path}")
                # Don't try to kill thread (unsafe in Python), but cleanup resources
                cleanup_connections()
                return "Request processing timed out. Please try again.", 504
            
            if exception[0]:
                raise exception[0]
            return result[0]
        
        return wrapper
    return decorator
