
# Load OAuth credentials from environment variables (.env)
import os
try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

OAUTH_CONFIG = {
    'google': {
        'client_id': os.environ.get('GOOGLE_CLIENT_ID', 'YOUR_GOOGLE_CLIENT_ID'),
        'client_secret': os.environ.get('GOOGLE_CLIENT_SECRET', 'YOUR_GOOGLE_CLIENT_SECRET'),
        'server_metadata_url': 'https://accounts.google.com/.well-known/openid-configuration',
        'client_kwargs': {'scope': 'openid email profile'}
    },
    'facebook': {
        'client_id': 'YOUR_FACEBOOK_CLIENT_ID',
        'client_secret': 'YOUR_FACEBOOK_CLIENT_SECRET',
        'api_base_url': 'https://graph.facebook.com/v18.0/',
        'access_token_url': 'https://graph.facebook.com/v18.0/oauth/access_token',
        'authorize_url': 'https://www.facebook.com/v18.0/dialog/oauth',
        'client_kwargs': {'scope': 'email public_profile'}
    },
    'line': {
        'client_id': 'YOUR_LINE_CLIENT_ID',
        'client_secret': 'YOUR_LINE_CLIENT_SECRET',
        'api_base_url': 'https://api.line.me/',
        'access_token_url': 'https://api.line.me/oauth2/v2.1/token',
        'authorize_url': 'https://access.line.me/oauth2/v2.1/authorize',
        'client_kwargs': {'scope': 'profile openid email'}
    },
    'microsoft': {
        'client_id': 'YOUR_MICROSOFT_CLIENT_ID',
        'client_secret': 'YOUR_MICROSOFT_CLIENT_SECRET',
        'server_metadata_url': 'https://login.microsoftonline.com/common/v2.0/.well-known/openid-configuration',
        'client_kwargs': {'scope': 'User.Read openid email profile'}
    }
}
