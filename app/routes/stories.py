import os
import re
import uuid
import json
import urllib.request
import urllib.parse
from datetime import datetime, timedelta
from flask import Blueprint, request, jsonify, session, current_app
from werkzeug.utils import secure_filename
from PIL import Image, ImageOps
from server import get_db_connection, close_db_connection
from app.services.engagement_service import ensure_engagement_tables, create_notification

try:
    import pillow_heif
    pillow_heif.register_heif_opener()
except Exception:
    pass

stories_bp = Blueprint('stories', __name__)

ALLOWED_IMAGE_EXTS = {'.jpg', '.jpeg', '.png', '.webp', '.gif', '.heic', '.heif', '.bmp'}
ALLOWED_VIDEO_EXTS = {'.mp4', '.mov', '.webm', '.m4v'}
MAX_VIDEO_BYTES = 45 * 1024 * 1024  # 45 MB
MAX_IMAGE_BYTES = 20 * 1024 * 1024  # 20 MB

BUILTIN_TRACKS = [
    {'id': 'synth:edm_mainstage', 'title': 'Tomorrowland Mainstage Drop (128 BPM)', 'artist': 'Dream Team EDM Festival', 'cover': '', 'preview_url': 'synth:edm_mainstage', 'badge': '🎆 Mainstage'},
    {'id': 'synth:future_rave', 'title': 'Future Rave Ibiza (126 BPM)', 'artist': ' Guetta & Morten Style', 'cover': '', 'preview_url': 'synth:future_rave', 'badge': '⚡ Future Rave'},
    {'id': 'synth:bigroom_banger', 'title': 'Big Room Festival Tsunami (130 BPM)', 'artist': 'Mainstage Arena', 'cover': '', 'preview_url': 'synth:bigroom_banger', 'badge': '🔊 Big Room'},
    {'id': 'synth:bass_house', 'title': 'Dirty Bass House Shuffle (128 BPM)', 'artist': 'Club Bassline', 'cover': '', 'preview_url': 'synth:bass_house', 'badge': '🔥 Bass House'},
    {'id': 'synth:gym_phonk', 'title': 'Gym Drift Phonk Overdrive (135 BPM)', 'artist': 'PR Destroyer', 'cover': '', 'preview_url': 'synth:gym_phonk', 'badge': '💪 Gym Phonk'},
    {'id': 'synth:hardstyle_pr', 'title': 'Hardstyle PR Crusher (150 BPM)', 'artist': 'Defqon Power', 'cover': '', 'preview_url': 'synth:hardstyle_pr', 'badge': '💥 Hardstyle'},
    {'id': 'synth:dnb_nitro', 'title': 'Drum & Bass Nitro Sprint (172 BPM)', 'artist': 'High Velocity DnB', 'cover': '', 'preview_url': 'synth:dnb_nitro', 'badge': '🚀 DnB 172'},
    {'id': 'synth:progressive_anthem', 'title': 'Progressive Euphoria Levels (128 BPM)', 'artist': 'Avicii & Garrix Vibe', 'cover': '', 'preview_url': 'synth:progressive_anthem', 'badge': '✨ Progressive'},
    {'id': 'synth:cyber_techno', 'title': 'Afterlife Melodic Techno (126 BPM)', 'artist': 'Midnight Warehouse', 'cover': '', 'preview_url': 'synth:cyber_techno', 'badge': '🌌 Techno'},
    {'id': 'synth:slap_house', 'title': 'Midnight Slap House Bounce (126 BPM)', 'artist': 'Night Drive EDM', 'cover': '', 'preview_url': 'synth:slap_house', 'badge': '🎧 Slap House'},
    {'id': 'synth:trance_uplift', 'title': 'Uplifting Trance Runner (138 BPM)', 'artist': 'A State of Cardio', 'cover': '', 'preview_url': 'synth:trance_uplift', 'badge': '🪽 Trance'},
    {'id': 'synth:psytrance_blast', 'title': 'Full-On Psytrance Sprint (142 BPM)', 'artist': 'Triplet Gallop', 'cover': '', 'preview_url': 'synth:psytrance_blast', 'badge': '🌀 Psytrance'},
    {'id': 'synth:eurodance_90s', 'title': '90s Eurodance Turbo (136 BPM)', 'artist': 'Neon Aerobics', 'cover': '', 'preview_url': 'synth:eurodance_90s', 'badge': '🕺 Eurodance'},
    {'id': 'synth:acid_rave', 'title': '303 Acid Warehouse Rave (135 BPM)', 'artist': 'TB-303 Overdrive', 'cover': '', 'preview_url': 'synth:acid_rave', 'badge': '🧪 Acid 303'},
    {'id': 'synth:festival_trap', 'title': 'Festival Hybrid Trap Drop (145 BPM)', 'artist': '808 Sub Cannon', 'cover': '', 'preview_url': 'synth:festival_trap', 'badge': '💣 Trap EDM'},
    {'id': 'synth:electro_punk', 'title': 'Cyber Electro Surge (132 BPM)', 'artist': ' Chainsaw Synth', 'cover': '', 'preview_url': 'synth:electro_punk', 'badge': '⚡ Electro'},
    {'id': 'synth:uk_garage', 'title': 'UK Garage Speed Run (134 BPM)', 'artist': 'London 2-Step', 'cover': '', 'preview_url': 'synth:uk_garage', 'badge': '🇬🇧 UKG'},
    {'id': 'synth:tropical_house', 'title': 'Sunset Tropical EDM (122 BPM)', 'artist': 'Beach Club Pluck', 'cover': '', 'preview_url': 'synth:tropical_house', 'badge': '🌴 Tropical'},
    {'id': 'synth:synthwave_turbo', 'title': 'Outrun Synthwave 1984 (124 BPM)', 'artist': 'Retro Arpeggio', 'cover': '', 'preview_url': 'synth:synthwave_turbo', 'badge': '🌅 Synthwave'},
    {'id': 'synth:workout_pump', 'title': 'Dream Team Pump (128 BPM)', 'artist': 'Fitness Electro', 'cover': '', 'preview_url': 'synth:workout_pump', 'badge': '⚡ Workout'},
    {'id': 'synth:hiit_sprint', 'title': 'HIIT Hyperdrive (140 BPM)', 'artist': 'High Intensity', 'cover': '', 'preview_url': 'synth:hiit_sprint', 'badge': '🔥 HIIT'},
    {'id': 'synth:victory_hype', 'title': 'Stadium Champion Drop (130 BPM)', 'artist': 'Victory Anthem', 'cover': '', 'preview_url': 'synth:victory_hype', 'badge': '🏆 Victory'},
    {'id': 'synth:morning_run', 'title': 'Morning Run Energy (125 BPM)', 'artist': 'Cardio Groove', 'cover': '', 'preview_url': 'synth:morning_run', 'badge': '🏃‍♂️ Cardio'},
    {'id': 'synth:lofi_chill', 'title': 'Cooldown Lo-Fi Chill (95 BPM)', 'artist': 'Recovery Beats', 'cover': '', 'preview_url': 'synth:lofi_chill', 'badge': '🎧 Cooldown'},
]

_tables_ready = False


def ensure_story_tables(con):
    global _tables_ready
    if _tables_ready:
        return
    with con.cursor() as cur:
        cur.execute("""
            CREATE TABLE IF NOT EXISTS tb_stories (
                id INT AUTO_INCREMENT PRIMARY KEY,
                mem_user VARCHAR(100) NOT NULL,
                media_type VARCHAR(16) NOT NULL DEFAULT 'image',
                media_path VARCHAR(255) DEFAULT NULL,
                bg_gradient VARCHAR(64) DEFAULT 'ig-grad-1',
                caption VARCHAR(500) DEFAULT NULL,
                caption_style VARCHAR(32) DEFAULT 'glass',
                caption_pos VARCHAR(16) DEFAULT 'bottom',
                caption_color VARCHAR(24) DEFAULT '#ffffff',
                filter_css VARCHAR(32) DEFAULT 'none',
                sticker_text VARCHAR(120) DEFAULT NULL,
                music_title VARCHAR(180) DEFAULT NULL,
                music_artist VARCHAR(140) DEFAULT NULL,
                music_cover VARCHAR(500) DEFAULT NULL,
                music_preview_url VARCHAR(500) DEFAULT NULL,
                is_highlight TINYINT(1) NOT NULL DEFAULT 0,
                highlight_title VARCHAR(60) DEFAULT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                expires_at DATETIME NOT NULL,
                INDEX idx_story_active (expires_at, created_at),
                INDEX idx_story_user (mem_user, expires_at)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
        """)
        # Safe schema migration for existing tb_stories tables
        cur.execute("SHOW COLUMNS FROM tb_stories LIKE 'caption_color'")
        if not cur.fetchone():
            cur.execute("ALTER TABLE tb_stories ADD COLUMN caption_color VARCHAR(24) DEFAULT '#ffffff' AFTER caption_pos")
        cur.execute("SHOW COLUMNS FROM tb_stories LIKE 'layout_json'")
        if not cur.fetchone():
            cur.execute("ALTER TABLE tb_stories ADD COLUMN layout_json VARCHAR(500) DEFAULT NULL AFTER music_preview_url")
        cur.execute("""
            CREATE TABLE IF NOT EXISTS tb_story_views (
                id INT AUTO_INCREMENT PRIMARY KEY,
                story_id INT NOT NULL,
                viewer_user VARCHAR(100) NOT NULL,
                viewed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                UNIQUE KEY uq_story_viewer (story_id, viewer_user),
                INDEX idx_sv_story (story_id)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
        """)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS tb_story_reactions (
                id INT AUTO_INCREMENT PRIMARY KEY,
                story_id INT NOT NULL,
                sender_user VARCHAR(100) NOT NULL,
                reaction_type VARCHAR(24) DEFAULT NULL,
                reply_text VARCHAR(400) DEFAULT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                INDEX idx_sr_story (story_id, created_at)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
        """)
    con.commit()
    _tables_ready = True


def _format_time_ago(dt):
    if not dt or not isinstance(dt, datetime):
        return 'เมื่อสักครู่'
    now = datetime.now()
    diff = max(0, int((now - dt).total_seconds()))
    if diff < 60:
        return 'เมื่อสักครู่'
    if diff < 3600:
        return f'{diff // 60} นาทีที่แล้ว'
    if diff < 86400:
        return f'{diff // 3600} ชม. ที่แล้ว'
    days = diff // 86400
    return f'{days} วันที่แล้ว'


def _save_story_media(file_obj, media_type):
    upload_dir = os.path.join(current_app.root_path, 'static', 'uploads', 'stories')
    os.makedirs(upload_dir, exist_ok=True)

    raw_name = file_obj.filename or 'story'
    ext = os.path.splitext(raw_name)[1].lower()
    if not ext:
        orig_name = secure_filename(raw_name)
        ext = os.path.splitext(orig_name)[1].lower()
    uid = uuid.uuid4().hex[:14]

    if media_type == 'video' or ext in ALLOWED_VIDEO_EXTS:
        if ext not in ALLOWED_VIDEO_EXTS:
            raise ValueError('รองรับไฟล์วิดีโอ .mp4, .mov, .webm เท่านั้น')
        file_obj.seek(0, os.SEEK_END)
        size = file_obj.tell()
        file_obj.seek(0)
        if size > MAX_VIDEO_BYTES:
            raise ValueError('ไฟล์วิดีโอใหญ่เกิน 45 MB')
        fname = f"story_{uid}{ext}"
        full_path = os.path.join(upload_dir, fname)
        file_obj.save(full_path)
        return 'video', f"static/uploads/stories/{fname}"

    if ext and ext not in ALLOWED_IMAGE_EXTS:
        raise ValueError('รองรับไฟล์รูปภาพ JPG, PNG, WEBP, GIF, HEIC เท่านั้น')

    file_obj.seek(0, os.SEEK_END)
    size = file_obj.tell()
    file_obj.seek(0)
    if size > MAX_IMAGE_BYTES:
        raise ValueError('ไฟล์รูปภาพใหญ่เกิน 20 MB')

    if ext == '.gif':
        fname = f"story_{uid}.gif"
        full_path = os.path.join(upload_dir, fname)
        file_obj.save(full_path)
        return 'image', f"static/uploads/stories/{fname}"

    # Convert & optimize image (including HEIC/HEIF from iPhone) to clean 1080px max JPEG
    with Image.open(file_obj) as _raw_img:
        img = ImageOps.exif_transpose(_raw_img).copy()
    if img.mode in ('RGBA', 'LA', 'P'):
        bg = Image.new('RGB', img.size, (15, 23, 42))
        if img.mode == 'P':
            img = img.convert('RGBA')
        bg.paste(img, mask=img.split()[-1] if img.mode in ('RGBA', 'LA') else None)
        img = bg
    elif img.mode != 'RGB':
        img = img.convert('RGB')

    img.thumbnail((1080, 1920), Image.Resampling.LANCZOS)
    fname = f"story_{uid}.jpg"
    full_path = os.path.join(upload_dir, fname)
    img.save(full_path, format='JPEG', quality=86, optimize=True)
    return 'image', f"static/uploads/stories/{fname}"


@stories_bp.route('/stories/feed', methods=['GET'])
def get_stories_feed():
    if 'username' not in session:
        return jsonify({'status': 'error', 'message': 'Unauthorized'}), 401

    viewer = session['username']
    filter_user = (request.args.get('user') or '').strip()
    include_highlights = request.args.get('include_highlights') == '1'

    con = None
    try:
        con = get_db_connection()
        if not con:
            return jsonify({'status': 'error', 'message': 'DB error'}), 500
        ensure_story_tables(con)

        with con.cursor() as cur:
            params = [viewer, viewer]
            where_parts = []
            if filter_user:
                where_parts.append("LOWER(s.mem_user) = LOWER(%s)")
                params.append(filter_user)
            if include_highlights:
                where_parts.append("(s.expires_at > NOW() OR s.is_highlight = 1)")
            else:
                where_parts.append("s.expires_at > NOW()")

            where_sql = " AND ".join(where_parts)
            cur.execute(f"""
                SELECT s.id, s.mem_user, s.media_type, s.media_path, s.bg_gradient,
                       s.caption, s.caption_style, s.caption_pos, s.caption_color, s.filter_css, s.sticker_text,
                       s.music_title, s.music_artist, s.music_cover, s.music_preview_url, s.layout_json,
                       s.is_highlight, s.highlight_title, s.created_at, s.expires_at,
                       COALESCE(NULLIF(TRIM(CONCAT(COALESCE(m.mem_fname,''), ' ', COALESCE(m.mem_lname,''))), ''), s.mem_user) AS display_name,
                       m.mem_fname, m.mem_pic,
                       (SELECT COUNT(*) FROM tb_story_views v WHERE v.story_id = s.id) AS view_count,
                       (SELECT COUNT(*) FROM tb_story_reactions r WHERE r.story_id = s.id) AS reaction_count,
                       EXISTS(SELECT 1 FROM tb_story_views v2 WHERE v2.story_id = s.id AND LOWER(v2.viewer_user) = LOWER(%s)) AS viewed_by_me,
                       EXISTS(SELECT 1 FROM tb_story_reactions r2 WHERE r2.story_id = s.id AND LOWER(r2.sender_user) = LOWER(%s) AND r2.reaction_type = '❤️') AS liked_by_me
                FROM tb_stories s
                LEFT JOIN tb_member m ON LOWER(s.mem_user) = LOWER(m.mem_user)
                WHERE {where_sql}
                ORDER BY s.created_at ASC
            """, tuple(params))
            rows = cur.fetchall() or []

            # Fetch recent viewer avatars for the owner's stories (for IG "Seen by" avatar stack)
            my_story_ids = [r['id'] for r in rows if (r.get('mem_user') or '').lower() == viewer.lower()]
            recent_viewers_by_story = {}
            if my_story_ids:
                fmt_ids = ",".join(str(int(sid)) for sid in my_story_ids)
                cur.execute(f"""
                    SELECT v.story_id, v.viewer_user, m.mem_fname, m.mem_pic
                    FROM tb_story_views v
                    LEFT JOIN tb_member m ON LOWER(v.viewer_user) = LOWER(m.mem_user)
                    WHERE v.story_id IN ({fmt_ids})
                    ORDER BY v.viewed_at DESC
                """)
                for vr in (cur.fetchall() or []):
                    sid = vr['story_id']
                    arr = recent_viewers_by_story.setdefault(sid, [])
                    if len(arr) < 3:
                        arr.append({
                            'pic': ('/' + vr['mem_pic'].lstrip('/')) if vr.get('mem_pic') else '',
                            'initial': ((vr.get('mem_fname') or vr.get('viewer_user') or 'U')[:1]).upper()
                        })

            # Fetch viewer avatar & today's workout summary for the "+ Your Story" tile / workout sticker
            cur.execute(
                "SELECT mem_user, mem_fname, mem_lname, mem_pic FROM tb_member WHERE LOWER(mem_user) = LOWER(%s) LIMIT 1",
                (viewer,)
            )
            me_row = cur.fetchone() or {}
            cur.execute("""
                SELECT COALESCE(SUM(wo_time), 0) AS mins, COALESCE(SUM(wo_distance), 0) AS dist
                FROM tb_workout_inputdata
                WHERE LOWER(mem_user) = LOWER(%s) AND DATE(wo_date) = CURDATE() AND wo_checking IN (0, 1)
            """, (viewer,))
            today_wo = cur.fetchone() or {}

        groups_map = {}
        now_dt = datetime.now()
        for r in rows:
            u_key = (r['mem_user'] or '').lower()
            if u_key not in groups_map:
                fname = (r.get('mem_fname') or r['mem_user'] or 'U').strip()
                groups_map[u_key] = {
                    'mem_user': r['mem_user'],
                    'display_name': r.get('display_name') or r['mem_user'],
                    'short_name': fname.split()[0] if fname else r['mem_user'],
                    'initials': (fname[:1] if fname else 'U').upper(),
                    'mem_pic': ('/' + r['mem_pic'].lstrip('/')) if r.get('mem_pic') else '',
                    'is_me': (u_key == viewer.lower()),
                    'has_unseen': False,
                    'latest_ts': 0,
                    'stories': [],
                }

            exp_dt = r.get('expires_at')
            is_expired = bool(exp_dt and isinstance(exp_dt, datetime) and exp_dt <= now_dt)
            viewed = bool(r.get('viewed_by_me'))
            if not viewed and not is_expired:
                groups_map[u_key]['has_unseen'] = True

            created_dt = r.get('created_at')
            ts = int(created_dt.timestamp()) if isinstance(created_dt, datetime) else 0
            if ts > groups_map[u_key]['latest_ts']:
                groups_map[u_key]['latest_ts'] = ts

            media_url = ('/' + r['media_path'].lstrip('/')) if r.get('media_path') else ''
            layout_obj = {}
            if r.get('layout_json'):
                try:
                    layout_obj = json.loads(r['layout_json']) if isinstance(r['layout_json'], str) else {}
                except Exception:
                    layout_obj = {}
            groups_map[u_key]['stories'].append({
                'id': r['id'],
                'mem_user': r['mem_user'],
                'media_type': r.get('media_type') or 'image',
                'media_url': media_url,
                'bg_gradient': r.get('bg_gradient') or 'ig-grad-1',
                'caption': r.get('caption') or '',
                'caption_style': r.get('caption_style') or 'glass',
                'caption_pos': r.get('caption_pos') or 'bottom',
                'caption_color': r.get('caption_color') or '#ffffff',
                'filter_css': r.get('filter_css') or 'none',
                'sticker_text': r.get('sticker_text') or '',
                'music_title': r.get('music_title') or '',
                'music_artist': r.get('music_artist') or '',
                'music_cover': r.get('music_cover') or '',
                'music_preview_url': r.get('music_preview_url') or '',
                'layout': layout_obj,
                'is_highlight': bool(r.get('is_highlight')),
                'highlight_title': r.get('highlight_title') or '',
                'is_expired': is_expired,
                'time_ago': _format_time_ago(created_dt),
                'view_count': int(r.get('view_count') or 0),
                'reaction_count': int(r.get('reaction_count') or 0),
                'viewed_by_me': viewed,
                'liked_by_me': bool(r.get('liked_by_me')),
                'recent_viewers': recent_viewers_by_story.get(r['id'], []),
                'is_mine': (u_key == viewer.lower()),
                'can_delete': (u_key == viewer.lower()) or (session.get('class') == 'admin'),
            })

        # Sort: current user first, then unseen (newest first), then seen (newest first)
        groups = sorted(
            groups_map.values(),
            key=lambda g: (0 if g['is_me'] else (1 if g['has_unseen'] else 2), -g['latest_ts'])
        )

        me_fname = (me_row.get('mem_fname') or viewer or 'U').strip()
        me_info = {
            'mem_user': viewer,
            'short_name': me_fname.split()[0] if me_fname else viewer,
            'initials': (me_fname[:1] if me_fname else 'U').upper(),
            'mem_pic': ('/' + me_row['mem_pic'].lstrip('/')) if me_row.get('mem_pic') else '',
            'today_mins': int(round(float(today_wo.get('mins') or 0))),
            'today_dist': round(float(today_wo.get('dist') or 0), 1),
        }

        return jsonify({
            'status': 'success',
            'me': me_info,
            'groups': groups,
        })
    except Exception as e:
        print(f"Error in get_stories_feed: {e}")
        return jsonify({'status': 'error', 'message': 'ไม่สามารถโหลดสตอรี่ได้'}), 500
    finally:
        if con:
            close_db_connection(con)


@stories_bp.route('/stories/upload', methods=['POST'])
def upload_story():
    if 'username' not in session:
        return jsonify({'status': 'error', 'message': 'Unauthorized'}), 401

    user = session['username']
    media_type = (request.form.get('media_type') or 'image').strip().lower()
    if media_type not in ('image', 'video', 'text'):
        media_type = 'image'

    bg_gradient = (request.form.get('bg_gradient') or 'ig-grad-1').strip()[:60]
    caption = (request.form.get('caption') or '').strip()[:500]
    caption_style = (request.form.get('caption_style') or 'glass').strip()[:30]
    caption_pos = (request.form.get('caption_pos') or 'bottom').strip()[:16]
    caption_color = (request.form.get('caption_color') or '#ffffff').strip()[:24]
    if not re.match(r'^#[0-9a-fA-F]{3,8}$', caption_color):
        caption_color = '#ffffff'
    filter_css = (request.form.get('filter_css') or 'none').strip()[:30]
    sticker_text = (request.form.get('sticker_text') or '').strip()[:120]

    music_title = (request.form.get('music_title') or '').strip()[:180]
    music_artist = (request.form.get('music_artist') or '').strip()[:140]
    music_cover = (request.form.get('music_cover') or '').strip()[:500]
    music_preview_url = (request.form.get('music_preview_url') or '').strip()[:500]
    layout_raw = (request.form.get('layout_json') or '').strip()[:500]
    layout_json = None
    if layout_raw:
        try:
            parsed_l = json.loads(layout_raw)
            if isinstance(parsed_l, dict):
                layout_json = json.dumps(parsed_l, separators=(',', ':'))[:500]
        except Exception:
            layout_json = None

    is_highlight = 1 if request.form.get('is_highlight') in ('1', 'true', 'on') else 0
    highlight_title = (request.form.get('highlight_title') or '').strip()[:60]

    # Validate music URL safety
    if music_preview_url and not (
        music_preview_url.startswith('https://') or music_preview_url.startswith('synth:')
    ):
        music_preview_url = ''
    if music_cover and not music_cover.startswith('https://'):
        music_cover = ''

    media_path = None
    if media_type != 'text':
        file_obj = request.files.get('media_file')
        if not file_obj or not file_obj.filename:
            return jsonify({'status': 'error', 'message': 'กรุณาเลือกรูปภาพหรือวิดีโอสำหรับสตอรี่'}), 400
        try:
            media_type, media_path = _save_story_media(file_obj, media_type)
        except ValueError as ve:
            return jsonify({'status': 'error', 'message': str(ve)}), 400
        except Exception as img_err:
            print(f"Story media save error: {img_err}")
            return jsonify({'status': 'error', 'message': 'ไม่สามารถประมวลผลไฟล์ได้ กรุณาลองไฟล์อื่น'}), 400
    else:
        if not caption and not sticker_text:
            return jsonify({'status': 'error', 'message': 'กรุณาพิมพ์ข้อความสำหรับสตอรี่'}), 400

    expires_at = datetime.now() + timedelta(hours=24)

    con = None
    try:
        con = get_db_connection()
        if not con:
            return jsonify({'status': 'error', 'message': 'DB error'}), 500
        ensure_story_tables(con)

        with con.cursor() as cur:
            cur.execute("""
                INSERT INTO tb_stories (
                    mem_user, media_type, media_path, bg_gradient,
                    caption, caption_style, caption_pos, caption_color, filter_css, sticker_text,
                    music_title, music_artist, music_cover, music_preview_url, layout_json,
                    is_highlight, highlight_title, expires_at
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            """, (
                user, media_type, media_path, bg_gradient,
                caption, caption_style, caption_pos, caption_color, filter_css, sticker_text,
                music_title, music_artist, music_cover, music_preview_url, layout_json,
                is_highlight, highlight_title, expires_at
            ))
            new_id = cur.lastrowid
        con.commit()
        return jsonify({
            'status': 'success',
            'story_id': new_id,
            'message': 'ลงสตอรี่เรียบร้อยแล้ว!'
        })
    except Exception as e:
        print(f"Error in upload_story: {e}")
        return jsonify({'status': 'error', 'message': 'ไม่สามารถบันทึกสตอรี่ได้'}), 500
    finally:
        if con:
            close_db_connection(con)


@stories_bp.route('/stories/<int:story_id>/view', methods=['POST'])
def mark_story_viewed(story_id):
    if 'username' not in session:
        return jsonify({'status': 'error', 'message': 'Unauthorized'}), 401
    viewer = session['username']

    con = None
    try:
        con = get_db_connection()
        if not con:
            return jsonify({'status': 'error', 'message': 'DB error'}), 500
        ensure_story_tables(con)

        with con.cursor() as cur:
            cur.execute(
                "INSERT IGNORE INTO tb_story_views (story_id, viewer_user) VALUES (%s, %s)",
                (story_id, viewer)
            )
            cur.execute("SELECT COUNT(*) AS cnt FROM tb_story_views WHERE story_id = %s", (story_id,))
            cnt = int((cur.fetchone() or {}).get('cnt') or 0)
        con.commit()
        return jsonify({'status': 'success', 'view_count': cnt})
    except Exception as e:
        print(f"Error in mark_story_viewed: {e}")
        return jsonify({'status': 'error', 'message': 'Error'}), 500
    finally:
        if con:
            close_db_connection(con)


@stories_bp.route('/stories/<int:story_id>/viewers', methods=['GET'])
def get_story_viewers(story_id):
    if 'username' not in session:
        return jsonify({'status': 'error', 'message': 'Unauthorized'}), 401
    viewer = session['username']
    is_admin = session.get('class') == 'admin'

    con = None
    try:
        con = get_db_connection()
        if not con:
            return jsonify({'status': 'error', 'message': 'DB error'}), 500
        ensure_story_tables(con)

        with con.cursor() as cur:
            cur.execute("SELECT mem_user FROM tb_stories WHERE id = %s LIMIT 1", (story_id,))
            st = cur.fetchone()
            if not st:
                return jsonify({'status': 'error', 'message': 'ไม่พบสตอรี่'}), 404
            if st['mem_user'].lower() != viewer.lower() and not is_admin:
                return jsonify({'status': 'error', 'message': 'Forbidden'}), 403

            cur.execute("""
                SELECT v.viewer_user, v.viewed_at,
                       COALESCE(NULLIF(TRIM(CONCAT(COALESCE(m.mem_fname,''), ' ', COALESCE(m.mem_lname,''))), ''), v.viewer_user) AS display_name,
                       m.mem_fname, m.mem_pic
                FROM tb_story_views v
                LEFT JOIN tb_member m ON LOWER(v.viewer_user) = LOWER(m.mem_user)
                WHERE v.story_id = %s
                ORDER BY v.viewed_at DESC
                LIMIT 100
            """, (story_id,))
            v_rows = cur.fetchall() or []

            cur.execute("""
                SELECT r.sender_user, r.reaction_type, r.reply_text, r.created_at,
                       COALESCE(NULLIF(TRIM(CONCAT(COALESCE(m.mem_fname,''), ' ', COALESCE(m.mem_lname,''))), ''), r.sender_user) AS display_name,
                       m.mem_fname, m.mem_pic
                FROM tb_story_reactions r
                LEFT JOIN tb_member m ON LOWER(r.sender_user) = LOWER(m.mem_user)
                WHERE r.story_id = %s
                ORDER BY r.created_at DESC
                LIMIT 100
            """, (story_id,))
            r_rows = cur.fetchall() or []

        viewers_list = [{
            'user': r['viewer_user'],
            'display_name': r['display_name'],
            'initials': (r.get('mem_fname') or r['viewer_user'] or 'U')[:1].upper(),
            'mem_pic': ('/' + r['mem_pic'].lstrip('/')) if r.get('mem_pic') else '',
            'time_ago': _format_time_ago(r.get('viewed_at')),
        } for r in v_rows]

        reactions_list = [{
            'user': r['sender_user'],
            'display_name': r['display_name'],
            'initials': (r.get('mem_fname') or r['sender_user'] or 'U')[:1].upper(),
            'mem_pic': ('/' + r['mem_pic'].lstrip('/')) if r.get('mem_pic') else '',
            'reaction_type': r.get('reaction_type') or '',
            'reply_text': r.get('reply_text') or '',
            'time_ago': _format_time_ago(r.get('created_at')),
        } for r in r_rows]

        return jsonify({
            'status': 'success',
            'viewers': viewers_list,
            'reactions': reactions_list,
        })
    except Exception as e:
        print(f"Error in get_story_viewers: {e}")
        return jsonify({'status': 'error', 'message': 'Error'}), 500
    finally:
        if con:
            close_db_connection(con)


@stories_bp.route('/stories/<int:story_id>/react', methods=['POST'])
def react_story(story_id):
    if 'username' not in session:
        return jsonify({'status': 'error', 'message': 'Unauthorized'}), 401
    sender = session['username']
    data = request.get_json(silent=True) or {}
    reaction_type = (data.get('reaction_type') or '').strip()[:24]
    reply_text = (data.get('reply_text') or '').strip()[:400]
    if not reaction_type and not reply_text:
        return jsonify({'status': 'error', 'message': 'กรุณาส่งอิโมจิหรือข้อความ'}), 400

    con = None
    try:
        con = get_db_connection()
        if not con:
            return jsonify({'status': 'error', 'message': 'DB error'}), 500
        ensure_story_tables(con)
        ensure_engagement_tables(con)

        with con.cursor() as cur:
            cur.execute("SELECT mem_user FROM tb_stories WHERE id = %s LIMIT 1", (story_id,))
            st = cur.fetchone()
            if not st:
                return jsonify({'status': 'error', 'message': 'ไม่พบสตอรี่'}), 404
            owner = st['mem_user']

            toggled_off = False
            if reaction_type and not reply_text:
                cur.execute(
                    "SELECT id FROM tb_story_reactions WHERE story_id = %s AND LOWER(sender_user) = LOWER(%s) AND reaction_type = %s AND (reply_text IS NULL OR reply_text = '') LIMIT 1",
                    (story_id, sender, reaction_type)
                )
                existing_rx = cur.fetchone()
                if existing_rx:
                    if reaction_type == '❤️':
                        cur.execute("DELETE FROM tb_story_reactions WHERE id = %s", (existing_rx['id'],))
                        toggled_off = True
                    else:
                        cur.execute("UPDATE tb_story_reactions SET created_at = NOW() WHERE id = %s", (existing_rx['id'],))
                else:
                    cur.execute(
                        "INSERT INTO tb_story_reactions (story_id, sender_user, reaction_type, reply_text) VALUES (%s, %s, %s, NULL)",
                        (story_id, sender, reaction_type)
                    )
            else:
                cur.execute(
                    "INSERT INTO tb_story_reactions (story_id, sender_user, reaction_type, reply_text) VALUES (%s, %s, %s, %s)",
                    (story_id, sender, reaction_type or None, reply_text or None)
                )
            cur.execute("SELECT COUNT(*) AS cnt FROM tb_story_reactions WHERE story_id = %s", (story_id,))
            r_cnt = int((cur.fetchone() or {}).get('cnt') or 0)
        con.commit()

        if not toggled_off and owner.lower() != sender.lower():
            actor_name = session.get('fname') or sender
            if reply_text:
                title = f"{actor_name} ตอบกลับสตอรี่ของคุณ"
                body = reply_text[:120]
            else:
                title = f"{actor_name} ส่ง {reaction_type} ให้สตอรี่ของคุณ"
                body = ""
            create_notification(con, owner, sender, 'story_react', title, body, f"/profile/{owner}")

        return jsonify({'status': 'success', 'reaction_count': r_cnt, 'liked': not toggled_off})
    except Exception as e:
        print(f"Error in react_story: {e}")
        return jsonify({'status': 'error', 'message': 'ไม่สามารถส่งความรู้สึกได้'}), 500
    finally:
        if con:
            close_db_connection(con)


@stories_bp.route('/stories/<int:story_id>/highlight', methods=['POST'])
def toggle_story_highlight(story_id):
    if 'username' not in session:
        return jsonify({'status': 'error', 'message': 'Unauthorized'}), 401
    user = session['username']
    is_admin = session.get('class') == 'admin'

    con = None
    try:
        con = get_db_connection()
        if not con:
            return jsonify({'status': 'error', 'message': 'DB error'}), 500
        ensure_story_tables(con)

        with con.cursor() as cur:
            cur.execute("SELECT mem_user, is_highlight FROM tb_stories WHERE id = %s LIMIT 1", (story_id,))
            st = cur.fetchone()
            if not st:
                return jsonify({'status': 'error', 'message': 'ไม่พบสตอรี่'}), 404
            if st['mem_user'].lower() != user.lower() and not is_admin:
                return jsonify({'status': 'error', 'message': 'Forbidden'}), 403
            new_val = 0 if st.get('is_highlight') else 1
            cur.execute("UPDATE tb_stories SET is_highlight = %s WHERE id = %s", (new_val, story_id))
        con.commit()
        return jsonify({'status': 'success', 'is_highlight': bool(new_val)})
    except Exception as e:
        print(f"Error in toggle_story_highlight: {e}")
        return jsonify({'status': 'error', 'message': 'Error'}), 500
    finally:
        if con:
            close_db_connection(con)


@stories_bp.route('/stories/<int:story_id>/delete', methods=['POST'])
def delete_story(story_id):
    if 'username' not in session:
        return jsonify({'status': 'error', 'message': 'Unauthorized'}), 401
    user = session['username']
    is_admin = session.get('class') == 'admin'

    con = None
    try:
        con = get_db_connection()
        if not con:
            return jsonify({'status': 'error', 'message': 'DB error'}), 500
        ensure_story_tables(con)

        media_path = None
        with con.cursor() as cur:
            cur.execute("SELECT mem_user, media_path FROM tb_stories WHERE id = %s LIMIT 1", (story_id,))
            st = cur.fetchone()
            if not st:
                return jsonify({'status': 'error', 'message': 'ไม่พบสตอรี่'}), 404
            if st['mem_user'].lower() != user.lower() and not is_admin:
                return jsonify({'status': 'error', 'message': 'Forbidden'}), 403
            media_path = st.get('media_path')
            cur.execute("DELETE FROM tb_story_views WHERE story_id = %s", (story_id,))
            cur.execute("DELETE FROM tb_story_reactions WHERE story_id = %s", (story_id,))
            cur.execute("DELETE FROM tb_stories WHERE id = %s", (story_id,))
        con.commit()

        can_remove_file = False
        if media_path:
            rel_clean = media_path.lstrip('/').replace('\\', '/')
            # Only remove files stored directly inside static/images/stories/ when no other story references them
            if rel_clean.startswith('static/images/stories/'):
                with con.cursor() as cur:
                    cur.execute("SELECT COUNT(*) AS cnt FROM tb_stories WHERE media_path = %s", (media_path,))
                    still_used = int((cur.fetchone() or {}).get('cnt') or 0)
                    can_remove_file = (still_used == 0)
        if can_remove_file and media_path:
            full_p = os.path.abspath(os.path.join(current_app.root_path, media_path.lstrip('/')))
            stories_dir = os.path.abspath(os.path.join(current_app.root_path, 'static', 'images', 'stories'))
            try:
                if full_p.startswith(stories_dir + os.sep) and os.path.isfile(full_p):
                    os.remove(full_p)
            except Exception:
                pass

        return jsonify({'status': 'success'})
    except Exception as e:
        print(f"Error in delete_story: {e}")
        return jsonify({'status': 'error', 'message': 'ไม่สามารถลบสตอรี่ได้'}), 500
    finally:
        if con:
            close_db_connection(con)


@stories_bp.route('/stories/music/search', methods=['GET'])
def search_story_music():
    if 'username' not in session:
        return jsonify({'status': 'error', 'message': 'Unauthorized'}), 401

    q = (request.args.get('q') or '').strip()
    if not q or q.lower() in ('builtin', 'beats'):
        return jsonify({'status': 'success', 'tracks': BUILTIN_TRACKS})

    tracks = []
    try:
        url = (
            "https://itunes.apple.com/search?"
            + urllib.parse.urlencode({
                'term': q,
                'media': 'music',
                'entity': 'song',
                'limit': 22,
                'country': 'TH',
            })
        )
        req = urllib.request.Request(url, headers={'User-Agent': 'DreamTeamStoryPlayer/1.0'})
        with urllib.request.urlopen(req, timeout=4.5) as resp:
            payload = json.loads(resp.read().decode('utf-8', errors='ignore'))
            seen_keys = set()
            for item in (payload.get('results') or []):
                prev = item.get('previewUrl') or ''
                if not prev:
                    continue
                t_name = (item.get('trackName') or 'Unknown Track').strip()
                a_name = (item.get('artistName') or '').strip()
                dedup_key = (t_name.lower(), a_name.lower())
                if dedup_key in seen_keys:
                    continue
                seen_keys.add(dedup_key)
                cover = (item.get('artworkUrl100') or item.get('artworkUrl60') or '').replace('http://', 'https://')
                tracks.append({
                    'id': str(item.get('trackId') or ''),
                    'title': t_name,
                    'artist': a_name,
                    'cover': cover,
                    'preview_url': prev.replace('http://', 'https://'),
                    'badge': '🎵 30s',
                })
    except Exception as e:
        print(f"iTunes music search fallback: {e}")

    if not tracks:
        tracks = BUILTIN_TRACKS
    return jsonify({'status': 'success', 'tracks': tracks})
