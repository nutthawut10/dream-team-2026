import logging
import secrets
from urllib.parse import urlencode
from flask import Blueprint, request, jsonify, session, redirect
from server import get_db_connection, close_db_connection
from extensions import limiter
from app.services.engagement_service import (
    get_activity_rings,
    add_water_glasses,
    get_risk_radar,
    send_buddy_nudge,
    get_weekly_duels,
    create_weekly_duel,
    get_personal_bests,
    get_workout_heatmap,
    get_weekly_wrapped,
    get_ai_weekly_coach,
    get_strava_config,
    get_strava_status,
    exchange_strava_code,
    sync_strava_activities,
)

logger = logging.getLogger(__name__)

v14_bp = Blueprint('v14_features', __name__)


def _require_user():
    u = (session.get('username') or '').strip()
    if not u:
        return None, (jsonify({'status': 'error', 'message': 'Unauthorized'}), 401)
    return u, None


# -----------------------------------------------------------------------------
# 1. Activity Rings & Water Logger
# -----------------------------------------------------------------------------
@v14_bp.route('/api_v14/activity_rings', methods=['GET'])
def api_v14_activity_rings():
    username, err = _require_user()
    if err:
        return err
    con = None
    try:
        con = get_db_connection()
        if not con:
            return jsonify({'status': 'error', 'message': 'Database unavailable'}), 500
        data = get_activity_rings(con, username)
        return jsonify({'status': 'success', **data})
    except Exception as e:
        logger.error(f"api_v14_activity_rings error: {e}")
        return jsonify({'status': 'error', 'message': 'Unable to load activity rings'}), 500
    finally:
        if con:
            close_db_connection(con)


@v14_bp.route('/api_v14/water_add', methods=['POST'])
@limiter.limit("30 per minute")
def api_v14_water_add():
    username, err = _require_user()
    if err:
        return err
    payload = request.get_json(silent=True) or {}
    amount = payload.get('amount', 1)
    con = None
    try:
        con = get_db_connection()
        if not con:
            return jsonify({'status': 'error', 'message': 'Database unavailable'}), 500
        data = add_water_glasses(con, username, amount=amount)
        return jsonify({'status': 'success', **data})
    except Exception as e:
        logger.error(f"api_v14_water_add error: {e}")
        return jsonify({'status': 'error', 'message': 'Unable to update water intake'}), 500
    finally:
        if con:
            close_db_connection(con)


# -----------------------------------------------------------------------------
# 2. 80% Risk Radar & Buddy Nudge
# -----------------------------------------------------------------------------
@v14_bp.route('/api_v14/risk_radar', methods=['GET'])
def api_v14_risk_radar():
    username, err = _require_user()
    if err:
        return err
    con = None
    try:
        con = get_db_connection()
        if not con:
            return jsonify({'status': 'error', 'message': 'Database unavailable'}), 500
        data = get_risk_radar(con, current_username=username)
        return jsonify({'status': 'success', **data})
    except Exception as e:
        logger.error(f"api_v14_risk_radar error: {e}")
        return jsonify({'status': 'error', 'message': 'Unable to load risk radar'}), 500
    finally:
        if con:
            close_db_connection(con)


@v14_bp.route('/api_v14/nudge', methods=['POST'])
@limiter.limit("15 per minute")
def api_v14_nudge():
    username, err = _require_user()
    if err:
        return err
    payload = request.get_json(silent=True) or {}
    target_user = (payload.get('target_user') or '').strip()
    custom_message = (payload.get('message') or '').strip()
    con = None
    try:
        con = get_db_connection()
        if not con:
            return jsonify({'status': 'error', 'message': 'Database unavailable'}), 500
        ok, msg, code = send_buddy_nudge(con, username, target_user, custom_message=custom_message)
        return jsonify({'status': 'success' if ok else 'error', 'message': msg}), code
    except Exception as e:
        logger.error(f"api_v14_nudge error: {e}")
        return jsonify({'status': 'error', 'message': 'Unable to send buddy nudge'}), 500
    finally:
        if con:
            close_db_connection(con)


# -----------------------------------------------------------------------------
# 3. 1v1 Weekly Duels
# -----------------------------------------------------------------------------
@v14_bp.route('/api_v14/duels', methods=['GET'])
def api_v14_duels():
    username, err = _require_user()
    if err:
        return err
    con = None
    try:
        con = get_db_connection()
        if not con:
            return jsonify({'status': 'error', 'message': 'Database unavailable'}), 500
        data = get_weekly_duels(con, username)
        return jsonify({'status': 'success', **data})
    except Exception as e:
        logger.error(f"api_v14_duels error: {e}")
        return jsonify({'status': 'error', 'message': 'Unable to load weekly duels'}), 500
    finally:
        if con:
            close_db_connection(con)


@v14_bp.route('/api_v14/duels/create', methods=['POST'])
@limiter.limit("10 per minute")
def api_v14_duels_create():
    username, err = _require_user()
    if err:
        return err
    payload = request.get_json(silent=True) or {}
    opponent = (payload.get('opponent') or '').strip()
    metric = (payload.get('metric') or 'distance').strip().lower()
    con = None
    try:
        con = get_db_connection()
        if not con:
            return jsonify({'status': 'error', 'message': 'Database unavailable'}), 500
        ok, msg, duel_id, code = create_weekly_duel(con, username, opponent, metric=metric)
        res = {'status': 'success' if ok else 'error', 'message': msg}
        if duel_id is not None:
            res['duel_id'] = duel_id
        return jsonify(res), code
    except Exception as e:
        logger.error(f"api_v14_duels_create error: {e}")
        return jsonify({'status': 'error', 'message': 'Unable to create duel'}), 500
    finally:
        if con:
            close_db_connection(con)


# -----------------------------------------------------------------------------
# 4. Personal Bests (PB)
# -----------------------------------------------------------------------------
@v14_bp.route('/api_v14/personal_bests', methods=['GET'])
def api_v14_personal_bests():
    username, err = _require_user()
    if err:
        return err
    target = (request.args.get('username') or username).strip()
    con = None
    try:
        con = get_db_connection()
        if not con:
            return jsonify({'status': 'error', 'message': 'Database unavailable'}), 500
        data = get_personal_bests(con, target)
        return jsonify({'status': 'success', **data})
    except Exception as e:
        logger.error(f"api_v14_personal_bests error: {e}")
        return jsonify({'status': 'error', 'message': 'Unable to load personal bests'}), 500
    finally:
        if con:
            close_db_connection(con)


# -----------------------------------------------------------------------------
# 5. 365-Day Workout Heatmap
# -----------------------------------------------------------------------------
@v14_bp.route('/api_v14/heatmap', methods=['GET'])
@v14_bp.route('/api_v14/heatmap/<username>', methods=['GET'])
def api_v14_heatmap(username=None):
    session_user, err = _require_user()
    if err:
        return err
    target = (username or session_user).strip()
    con = None
    try:
        con = get_db_connection()
        if not con:
            return jsonify({'status': 'error', 'message': 'Database unavailable'}), 500
        data = get_workout_heatmap(con, target)
        return jsonify({'status': 'success', **data})
    except Exception as e:
        logger.error(f"api_v14_heatmap error: {e}")
        return jsonify({'status': 'error', 'message': 'Unable to load heatmap'}), 500
    finally:
        if con:
            close_db_connection(con)


# -----------------------------------------------------------------------------
# 6. Weekly Wrapped
# -----------------------------------------------------------------------------
@v14_bp.route('/api_v14/weekly_wrapped', methods=['GET'])
def api_v14_weekly_wrapped():
    username, err = _require_user()
    if err:
        return err
    con = None
    try:
        con = get_db_connection()
        if not con:
            return jsonify({'status': 'error', 'message': 'Database unavailable'}), 500
        data = get_weekly_wrapped(con, username)
        return jsonify({'status': 'success', **data})
    except Exception as e:
        logger.error(f"api_v14_weekly_wrapped error: {e}")
        return jsonify({'status': 'error', 'message': 'Unable to generate weekly wrapped'}), 500
    finally:
        if con:
            close_db_connection(con)


# -----------------------------------------------------------------------------
# 7. AI Weekly Health Coach
# -----------------------------------------------------------------------------
@v14_bp.route('/api_v14/ai_weekly_coach', methods=['GET'])
@limiter.limit("12 per minute")
def api_v14_ai_weekly_coach():
    username, err = _require_user()
    if err:
        return err
    force_refresh = request.args.get('refresh') in ('1', 'true', 'yes')
    con = None
    try:
        con = get_db_connection()
        if not con:
            return jsonify({'status': 'error', 'message': 'Database unavailable'}), 500
        data = get_ai_weekly_coach(con, username, force_refresh=force_refresh)
        return jsonify({'status': 'success', **data})
    except Exception as e:
        logger.error(f"api_v14_ai_weekly_coach error: {e}")
        return jsonify({'status': 'error', 'message': 'Unable to generate AI coaching insight'}), 500
    finally:
        if con:
            close_db_connection(con)


# -----------------------------------------------------------------------------
# 8. Strava OAuth Integration
# -----------------------------------------------------------------------------
@v14_bp.route('/integrations/strava/status', methods=['GET'])
def strava_status():
    username, err = _require_user()
    if err:
        return err
    con = None
    try:
        con = get_db_connection()
        if not con:
            return jsonify({'status': 'error', 'message': 'Database unavailable'}), 500
        data = get_strava_status(con, username)
        return jsonify({'status': 'success', **data})
    except Exception as e:
        logger.error(f"strava_status error: {e}")
        return jsonify({'status': 'error', 'message': 'Unable to check Strava status'}), 500
    finally:
        if con:
            close_db_connection(con)


@v14_bp.route('/integrations/strava/connect', methods=['GET'])
def strava_connect():
    username, err = _require_user()
    if err:
        return err
    cfg = get_strava_config()
    if not cfg['configured']:
        return jsonify({
            'status': 'success',
            'configured': False,
            'message': 'ยังไม่ได้ตั้งค่า STRAVA_CLIENT_ID และ STRAVA_CLIENT_SECRET ในระบบ',
        })
    state = secrets.token_urlsafe(24)
    session['strava_oauth_state'] = state
    base = cfg['base_url'] or request.url_root.rstrip('/')
    redirect_uri = f"{base}/integrations/strava/callback"
    params = urlencode({
        'client_id': cfg['client_id'],
        'response_type': 'code',
        'redirect_uri': redirect_uri,
        'approval_prompt': 'auto',
        'scope': 'read,activity:read_all',
        'state': state,
    })
    return redirect(f"https://www.strava.com/oauth/authorize?{params}")


@v14_bp.route('/integrations/strava/callback', methods=['GET'])
def strava_callback():
    username, err = _require_user()
    if err:
        return err
    cfg = get_strava_config()
    if not cfg['configured']:
        return jsonify({
            'status': 'success',
            'configured': False,
            'message': 'ยังไม่ได้ตั้งค่า Strava OAuth ในระบบ',
        })
    error_param = request.args.get('error')
    if error_param:
        return jsonify({'status': 'error', 'configured': True, 'message': 'ผู้ใช้ยกเลิกการเชื่อมต่อ Strava'}), 400
    code = (request.args.get('code') or '').strip()
    state = (request.args.get('state') or '').strip()
    expected_state = session.pop('strava_oauth_state', None)
    if not code or not expected_state or state != expected_state:
        return jsonify({'status': 'error', 'configured': True, 'message': 'Invalid OAuth state or missing code'}), 400

    con = None
    try:
        con = get_db_connection()
        if not con:
            return jsonify({'status': 'error', 'message': 'Database unavailable'}), 500
        ok, msg = exchange_strava_code(con, username, code)
        if not ok:
            return jsonify({'status': 'error', 'configured': True, 'message': msg}), 400
        return redirect('/health_sync?strava=connected')
    except Exception as e:
        logger.error(f"strava_callback error: {e}")
        return jsonify({'status': 'error', 'message': 'Strava callback failed'}), 500
    finally:
        if con:
            close_db_connection(con)


@v14_bp.route('/integrations/strava/sync', methods=['POST'])
@limiter.limit("6 per minute")
def strava_sync():
    username, err = _require_user()
    if err:
        return err
    con = None
    try:
        con = get_db_connection()
        if not con:
            return jsonify({'status': 'error', 'message': 'Database unavailable'}), 500
        ok, payload, code = sync_strava_activities(con, username)
        return jsonify({'status': 'success' if ok else 'error', **payload}), code
    except Exception as e:
        logger.error(f"strava_sync error: {e}")
        return jsonify({'status': 'error', 'message': 'Unable to sync Strava activities'}), 500
    finally:
        if con:
            close_db_connection(con)
