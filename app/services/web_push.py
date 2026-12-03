import base64
import hashlib
import json
import logging
import threading
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives import serialization
from pywebpush import webpush, WebPushException
from server import get_db_connection, close_db_connection

logger = logging.getLogger(__name__)


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b'=').decode('ascii')


def _generate_vapid_keypair():
    """Generate an ECDSA P-256 VAPID keypair in URL-safe base64 format."""
    private_key = ec.generate_private_key(ec.SECP256R1())
    priv_num = private_key.private_numbers().private_value
    priv_bytes = priv_num.to_bytes(32, byteorder='big')
    pub_bytes = private_key.public_key().public_bytes(
        encoding=serialization.Encoding.X962,
        format=serialization.PublicFormat.UncompressedPoint
    )
    return _b64url_encode(pub_bytes), _b64url_encode(priv_bytes)


def ensure_push_schema_and_keys(con=None):
    """Ensure push subscription/log tables and VAPID keys exist in DB."""
    own_con = False
    if con is None:
        con = get_db_connection()
        own_con = True
    if not con:
        return None, None

    try:
        with con.cursor() as cur:
            cur.execute("""
                CREATE TABLE IF NOT EXISTS tb_push_subscriptions (
                    id INT AUTO_INCREMENT PRIMARY KEY,
                    mem_user VARCHAR(100) NOT NULL,
                    endpoint TEXT NOT NULL,
                    endpoint_hash VARCHAR(64) NOT NULL UNIQUE,
                    p256dh VARCHAR(255) NOT NULL,
                    auth VARCHAR(255) NOT NULL,
                    user_agent VARCHAR(255) DEFAULT '',
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP
                ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
            """)
            cur.execute("""
                CREATE TABLE IF NOT EXISTS tb_push_logs (
                    id INT AUTO_INCREMENT PRIMARY KEY,
                    title VARCHAR(200) NOT NULL,
                    body TEXT NOT NULL,
                    target_url VARCHAR(255) DEFAULT '/dashboard',
                    target_scope VARCHAR(100) DEFAULT 'all',
                    sent_count INT DEFAULT 0,
                    failed_count INT DEFAULT 0,
                    created_by VARCHAR(100) DEFAULT 'Admin',
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
            """)

            cur.execute("SHOW COLUMNS FROM tb_setting")
            cols = {r['Field'] for r in cur.fetchall()}
            if 'set_vapid_public' not in cols:
                cur.execute("ALTER TABLE tb_setting ADD COLUMN set_vapid_public TEXT DEFAULT NULL")
            if 'set_vapid_private' not in cols:
                cur.execute("ALTER TABLE tb_setting ADD COLUMN set_vapid_private TEXT DEFAULT NULL")
            con.commit()

            cur.execute("SELECT id, set_vapid_public, set_vapid_private FROM tb_setting LIMIT 1")
            row = cur.fetchone()
            if row and row.get('set_vapid_public') and row.get('set_vapid_private'):
                return row['set_vapid_public'], row['set_vapid_private']

            pub_key, priv_key = _generate_vapid_keypair()
            if row:
                cur.execute(
                    "UPDATE tb_setting SET set_vapid_public = %s, set_vapid_private = %s WHERE id = %s",
                    (pub_key, priv_key, row['id'])
                )
                con.commit()
            return pub_key, priv_key
    except Exception as e:
        logger.error(f"ensure_push_schema_and_keys error: {e}")
        return None, None
    finally:
        if own_con and con:
            close_db_connection(con)


_ALLOWED_PUSH_SUFFIXES = (
    'fcm.googleapis.com',
    'android.googleapis.com',
    'updates.push.services.mozilla.com',
    'push.services.mozilla.com',
    'notify.windows.com',
    'push.apple.com',
)


def _is_valid_push_endpoint(endpoint: str) -> bool:
    """Validate Web Push subscription endpoint to prevent SSRF to internal/private hosts."""
    try:
        from urllib.parse import urlparse
        parsed = urlparse(endpoint)
        if parsed.scheme != 'https' or not parsed.hostname:
            return False
        host = parsed.hostname.lower()
        return any(host == s or host.endswith('.' + s) for s in _ALLOWED_PUSH_SUFFIXES)
    except Exception:
        return False


def save_push_subscription(mem_user: str, sub_json: dict, user_agent: str = '') -> bool:
    """Upsert a browser PushSubscription into tb_push_subscriptions."""
    endpoint = (sub_json.get('endpoint') or '').strip()
    keys = sub_json.get('keys') or {}
    p256dh = (keys.get('p256dh') or '').strip()
    auth = (keys.get('auth') or '').strip()
    if not endpoint or not p256dh or not auth or not _is_valid_push_endpoint(endpoint):
        return False

    ep_hash = hashlib.sha256(endpoint.encode('utf-8')).hexdigest()
    con = get_db_connection()
    if not con:
        return False
    try:
        ensure_push_schema_and_keys(con)
        with con.cursor() as cur:
            cur.execute(
                """
                INSERT INTO tb_push_subscriptions (mem_user, endpoint, endpoint_hash, p256dh, auth, user_agent)
                VALUES (%s, %s, %s, %s, %s, %s)
                ON DUPLICATE KEY UPDATE
                    mem_user = VALUES(mem_user),
                    p256dh = VALUES(p256dh),
                    auth = VALUES(auth),
                    user_agent = VALUES(user_agent),
                    updated_at = CURRENT_TIMESTAMP
                """,
                (mem_user, endpoint, ep_hash, p256dh, auth, (user_agent or '')[:250])
            )
            con.commit()
        return True
    except Exception as e:
        logger.error(f"save_push_subscription error: {e}")
        return False
    finally:
        close_db_connection(con)


def send_browser_push(title: str, body: str, target_url: str = '/dashboard',
                      target_users=None, created_by: str = 'Admin') -> dict:
    """Send Web Push notifications to target users (or all subscribers)."""
    con = get_db_connection()
    if not con:
        return {'sent': 0, 'failed': 0, 'total': 0, 'error': 'DB connection failed'}

    sent = 0
    failed = 0
    expired_ids = []
    subs = []
    try:
        pub_key, priv_key = ensure_push_schema_and_keys(con)
        if not priv_key:
            return {'sent': 0, 'failed': 0, 'total': 0, 'error': 'Missing VAPID keys'}

        with con.cursor() as cur:
            clean_users = [str(u).strip().lower() for u in (target_users or []) if str(u).strip()]
            if clean_users:
                placeholders = ','.join(['%s'] * len(clean_users))
                cur.execute(
                    f"SELECT * FROM tb_push_subscriptions WHERE LOWER(mem_user) IN ({placeholders})",
                    tuple(clean_users)
                )
                scope_label = ','.join(clean_users)[:95]
            else:
                cur.execute("SELECT * FROM tb_push_subscriptions")
                scope_label = 'all'
            subs = cur.fetchall() or []

        payload = json.dumps({
            'title': title,
            'body': body,
            'url': target_url or '/dashboard',
            'icon': '/static/icons/icon-192.png',
            'badge': '/static/icons/icon-192.png',
        }, ensure_ascii=False)

        for sub in subs:
            if not _is_valid_push_endpoint(sub.get('endpoint') or ''):
                expired_ids.append(sub['id'])
                continue
            sub_info = {
                'endpoint': sub['endpoint'],
                'keys': {
                    'p256dh': sub['p256dh'],
                    'auth': sub['auth'],
                }
            }
            try:
                vapid_claims = {'sub': 'mailto:admin@dreamteam.local'}
                webpush(
                    subscription_info=sub_info,
                    data=payload,
                    vapid_private_key=priv_key,
                    vapid_claims=vapid_claims,
                    ttl=86400
                )
                sent += 1
            except WebPushException as ex:
                failed += 1
                status_code = getattr(getattr(ex, 'response', None), 'status_code', None)
                if status_code in (404, 410):
                    expired_ids.append(sub['id'])
                logger.warning(f"WebPush failed for sub #{sub['id']} ({status_code}): {ex}")
            except Exception as ex:
                failed += 1
                logger.warning(f"WebPush error for sub #{sub['id']}: {ex}")

        with con.cursor() as cur:
            if expired_ids:
                ph = ','.join(['%s'] * len(expired_ids))
                cur.execute(f"DELETE FROM tb_push_subscriptions WHERE id IN ({ph})", tuple(expired_ids))
            cur.execute(
                """
                INSERT INTO tb_push_logs (title, body, target_url, target_scope, sent_count, failed_count, created_by)
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                """,
                (title[:200], body, target_url[:255], scope_label, sent, failed, created_by)
            )
            con.commit()

        return {'sent': sent, 'failed': failed, 'total': len(subs), 'cleaned': len(expired_ids)}
    except Exception as e:
        logger.error(f"send_browser_push error: {e}")
        return {'sent': sent, 'failed': failed, 'total': len(subs), 'error': str(e)}
    finally:
        close_db_connection(con)


def send_browser_push_async(title: str, body: str, target_url: str = '/dashboard',
                            target_users=None, created_by: str = 'System'):
    """Send Web Push asynchronously in a daemon thread so routes stay fast."""
    def _worker():
        try:
            send_browser_push(
                title=title,
                body=body,
                target_url=target_url,
                target_users=target_users,
                created_by=created_by
            )
        except Exception as e:
            logger.warning(f"send_browser_push_async error: {e}")

    threading.Thread(target=_worker, daemon=True).start()


def notify_admins_push_async(title: str, body: str, target_url: str = '/approval_view',
                             created_by: str = 'System'):
    """Look up admin accounts and push notification asynchronously."""
    def _worker():
        con = get_db_connection()
        if not con:
            return
        admins = []
        try:
            with con.cursor() as cur:
                cur.execute("SELECT mem_user FROM tb_member WHERE LOWER(mem_class) = 'admin'")
                admins = [r['mem_user'] for r in (cur.fetchall() or []) if r.get('mem_user')]
        except Exception as e:
            logger.warning(f"notify_admins_push_async lookup error: {e}")
        finally:
            close_db_connection(con)

        if admins:
            send_browser_push(
                title=title,
                body=body,
                target_url=target_url,
                target_users=admins,
                created_by=created_by
            )

    threading.Thread(target=_worker, daemon=True).start()
