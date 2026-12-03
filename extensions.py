from authlib.integrations.flask_client import OAuth
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from flask_wtf.csrf import CSRFProtect

oauth = OAuth()
limiter = Limiter(key_func=get_remote_address, default_limits=["300 per minute"])
csrf = CSRFProtect()
