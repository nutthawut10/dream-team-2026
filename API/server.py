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