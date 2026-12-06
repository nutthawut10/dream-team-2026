from flask import Blueprint, render_template ,request, redirect, url_for, session, flash, jsonify
from server import get_db_connection, close_db_connection
import os
import shutil
import subprocess
from werkzeug.utils import secure_filename
from datetime import datetime

content = Blueprint('content',__name__)

# Configuration for uploads
UPLOAD_FOLDER = 'static/images/content'
ALLOWED_EXTENSIONS_IMG = {'png', 'jpg', 'jpeg', 'gif', 'webp', 'heic', 'heif'}
ALLOWED_EXTENSIONS_VIDEO = {'mp4', 'webm', 'ogg', 'mov', 'm4v', '3gp'}

def allowed_file(filename):
    return '.' in filename and \
           (filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS_IMG or
            filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS_VIDEO)

def is_video(filename):
    return '.' in filename and \
           filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS_VIDEO


def _save_content_image(file_storage, img_folder, prefix):
    """Save uploaded image; convert iPhone HEIC/HEIF to JPG and auto-orient EXIF."""
    raw_filename = file_storage.filename or "image.jpg"
    raw_ext = raw_filename.rsplit('.', 1)[-1].lower() if '.' in raw_filename else 'jpg'
    if raw_ext not in ALLOWED_EXTENSIONS_IMG:
        raw_ext = 'jpg'
    orig_name = secure_filename(raw_filename)
    if not orig_name or '.' not in orig_name:
        orig_name = f"image.{raw_ext}"
    ext = raw_ext
    stem = orig_name.rsplit('.', 1)[0] if '.' in orig_name else orig_name
    raw_name = f"{prefix}_{orig_name}"
    raw_path = os.path.join(img_folder, raw_name)
    file_storage.save(raw_path)

    if ext in ('heic', 'heif'):
        try:
            import pillow_heif
            from PIL import Image, ImageOps
            pillow_heif.register_heif_opener()
            with Image.open(raw_path) as im:
                im = ImageOps.exif_transpose(im).convert('RGB')
                jpg_name = f"{prefix}_{stem}.jpg"
                jpg_path = os.path.join(img_folder, jpg_name)
                im.save(jpg_path, format='JPEG', quality=90, optimize=True)
            if os.path.exists(raw_path) and raw_path != jpg_path:
                try: os.remove(raw_path)
                except: pass
            return f"{UPLOAD_FOLDER}/{jpg_name}"
        except Exception as e:
            print(f"HEIC convert fallback for {orig_name}: {e}")
            return f"{UPLOAD_FOLDER}/{raw_name}"

    if ext in ('jpg', 'jpeg'):
        try:
            from PIL import Image, ImageOps
            with Image.open(raw_path) as im:
                transposed = ImageOps.exif_transpose(im)
                if transposed is not im:
                    transposed.convert('RGB').save(raw_path, format='JPEG', quality=92)
        except Exception:
            pass

    return f"{UPLOAD_FOLDER}/{raw_name}"


def _save_content_video(file_storage, img_folder, prefix):
    """Save uploaded video; transcode iPhone .mov/.m4v/.3gp to H.264 .mp4 when ffmpeg is available."""
    raw_filename = file_storage.filename or "video.mp4"
    raw_ext = raw_filename.rsplit('.', 1)[-1].lower() if '.' in raw_filename else 'mp4'
    if raw_ext not in ALLOWED_EXTENSIONS_VIDEO:
        raw_ext = 'mp4'
    orig_name = secure_filename(raw_filename)
    if not orig_name or '.' not in orig_name:
        orig_name = f"video.{raw_ext}"
    ext = raw_ext
    stem = orig_name.rsplit('.', 1)[0] if '.' in orig_name else orig_name
    raw_name = f"{prefix}_{orig_name}"
    raw_path = os.path.join(img_folder, raw_name)
    file_storage.save(raw_path)

    if ext in ('mov', 'm4v', '3gp'):
        ffmpeg_bin = shutil.which('ffmpeg')
        if ffmpeg_bin:
            mp4_name = f"{prefix}_{stem}.mp4"
            mp4_path = os.path.join(img_folder, mp4_name)
            try:
                proc = subprocess.run(
                    [
                        ffmpeg_bin, '-y', '-i', raw_path,
                        '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '23',
                        '-pix_fmt', 'yuv420p',
                        '-c:a', 'aac', '-b:a', '128k',
                        '-movflags', '+faststart',
                        mp4_path
                    ],
                    capture_output=True,
                    timeout=180
                )
                if proc.returncode == 0 and os.path.exists(mp4_path) and os.path.getsize(mp4_path) > 0:
                    if raw_path != mp4_path and os.path.exists(raw_path):
                        try: os.remove(raw_path)
                        except: pass
                    return f"{UPLOAD_FOLDER}/{mp4_name}"
            except Exception as e:
                print(f"Video transcode fallback for {orig_name}: {e}")

    return f"{UPLOAD_FOLDER}/{raw_name}"

VALID_REACTIONS = {'like', 'love', 'haha', 'wow', 'sad', 'angry'}
_content_tables_ready = False


def ensure_content_social_tables(con):
    """Ensure Facebook-style emotion reaction & comment tables exist for tb_content."""
    global _content_tables_ready
    if _content_tables_ready:
        return
    try:
        with con.cursor() as cur:
            cur.execute("""
                CREATE TABLE IF NOT EXISTS tb_content_likes (
                    id INT AUTO_INCREMENT PRIMARY KEY,
                    content_id INT NOT NULL,
                    mem_user VARCHAR(100) NOT NULL,
                    reaction_type VARCHAR(20) NOT NULL DEFAULT 'like',
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    UNIQUE KEY uq_content_user (content_id, mem_user),
                    INDEX idx_like_content (content_id)
                ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
            """)
            cur.execute("SHOW COLUMNS FROM tb_content_likes")
            cols = {r['Field'] for r in cur.fetchall()}
            if 'reaction_type' not in cols:
                cur.execute("ALTER TABLE tb_content_likes ADD COLUMN reaction_type VARCHAR(20) NOT NULL DEFAULT 'like'")
            cur.execute("""
                CREATE TABLE IF NOT EXISTS tb_content_comments (
                    id INT AUTO_INCREMENT PRIMARY KEY,
                    content_id INT NOT NULL,
                    mem_user VARCHAR(100) NOT NULL,
                    comment_text TEXT NOT NULL,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    INDEX idx_comment_content (content_id)
                ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
            """)
            cur.execute("""
                CREATE TABLE IF NOT EXISTS tb_content_videos (
                    id INT AUTO_INCREMENT PRIMARY KEY,
                    content_id INT NOT NULL,
                    video_path VARCHAR(500) NOT NULL,
                    INDEX idx_cv_content (content_id)
                ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
            """)
            con.commit()
            _content_tables_ready = True
    except Exception as e:
        print(f"Error ensuring content social tables: {e}")


def _build_like_summary(cur, content_id: int, current_user: str):
    cur.execute("""
        SELECT l.mem_user, COALESCE(NULLIF(l.reaction_type, ''), 'like') AS reaction_type,
               COALESCE(NULLIF(m.mem_fname, ''), l.mem_user) AS display_name
        FROM tb_content_likes l
        LEFT JOIN tb_member m ON LOWER(l.mem_user) = LOWER(m.mem_user)
        WHERE l.content_id = %s
        ORDER BY (LOWER(l.mem_user) = LOWER(%s)) DESC, l.id DESC
    """, (content_id, current_user))
    rows = cur.fetchall() or []
    total = len(rows)
    my_reaction = None
    counts = {}
    for r in rows:
        rtype = r.get('reaction_type') or 'like'
        if rtype not in VALID_REACTIONS:
            rtype = 'like'
        counts[rtype] = counts.get(rtype, 0) + 1
        if (r.get('mem_user') or '').lower() == (current_user or '').lower():
            my_reaction = rtype

    top_reactions = [k for k, _ in sorted(counts.items(), key=lambda kv: kv[1], reverse=True)[:3]]

    if total == 0:
        summary = ''
    elif total == 1:
        summary = 'คุณ' if my_reaction else rows[0]['display_name']
    elif total == 2:
        first = 'คุณ' if my_reaction else rows[0]['display_name']
        second = rows[1]['display_name']
        summary = f'{first} และ {second}'
    else:
        first = 'คุณ' if my_reaction else rows[0]['display_name']
        summary = f'{first} และอีก {total - 1} คน'
    return total, my_reaction, top_reactions, summary


@content.route("/content_view")
def Content_view():
    if 'username' not in session:
        return redirect(url_for('user.Login'))
    
    con = None
    try:
        con = get_db_connection()
        if not con:
            raise Exception("Cannot connect to database")

        ensure_content_social_tables(con)
        cur = con.cursor()
        current_user = session['username']

        cur.execute("SELECT mem_pic, mem_fname FROM tb_member WHERE LOWER(mem_user) = LOWER(%s) LIMIT 1", (current_user,))
        me_row = cur.fetchone() or {}
        current_user_pic = me_row.get('mem_pic') or ''
        
        # Fetch all contents ordered by date desc
        sql = "SELECT * FROM tb_content ORDER BY date DESC, id DESC"
        cur.execute(sql)
        contents = cur.fetchall() or []

        if contents:
            cids = [item['id'] for item in contents]
            ph = ','.join(['%s'] * len(cids))

            cur.execute(f"SELECT content_id, image_path FROM tb_content_images WHERE content_id IN ({ph})", cids)
            imgs_by_cid = {}
            for r in (cur.fetchall() or []):
                imgs_by_cid.setdefault(r['content_id'], []).append(r['image_path'])

            cur.execute(f"SELECT content_id, video_path FROM tb_content_videos WHERE content_id IN ({ph}) ORDER BY id ASC", cids)
            vids_by_cid = {}
            for r in (cur.fetchall() or []):
                if r.get('video_path'):
                    vids_by_cid.setdefault(r['content_id'], []).append(r['video_path'])

            cur.execute(f"""
                SELECT l.content_id, l.mem_user, COALESCE(NULLIF(l.reaction_type, ''), 'like') AS reaction_type,
                       COALESCE(NULLIF(m.mem_fname, ''), l.mem_user) AS display_name
                FROM tb_content_likes l
                LEFT JOIN tb_member m ON LOWER(l.mem_user) = LOWER(m.mem_user)
                WHERE l.content_id IN ({ph})
                ORDER BY (LOWER(l.mem_user) = LOWER(%s)) DESC, l.id DESC
            """, cids + [current_user])
            likes_by_cid = {}
            for r in (cur.fetchall() or []):
                likes_by_cid.setdefault(r['content_id'], []).append(r)

            cur.execute(f"""
                SELECT c.id, c.content_id, c.mem_user, c.comment_text, c.created_at,
                       COALESCE(NULLIF(CONCAT(m.mem_fname, ' ', COALESCE(m.mem_lname, '')), ' '), c.mem_user) AS display_name,
                       m.mem_fname, m.mem_pic
                FROM tb_content_comments c
                LEFT JOIN tb_member m ON LOWER(c.mem_user) = LOWER(m.mem_user)
                WHERE c.content_id IN ({ph})
                ORDER BY c.created_at ASC, c.id ASC
            """, cids)
            cmts_by_cid = {}
            for cm in (cur.fetchall() or []):
                cm['display_name'] = (cm.get('display_name') or cm.get('mem_user') or '').strip()
                cm['initials'] = (cm.get('mem_fname') or cm.get('mem_user') or 'U')[:1].upper()
                dt = cm.get('created_at')
                cm['time_label'] = dt.strftime('%d/%m/%Y %H:%M') if hasattr(dt, 'strftime') else str(dt or '')
                cm['can_delete'] = (
                    (cm.get('mem_user') or '').lower() == current_user.lower()
                    or session.get('class') == 'admin'
                )
                cmts_by_cid.setdefault(cm['content_id'], []).append(cm)

            for item in contents:
                cid = item['id']
                item['images'] = imgs_by_cid.get(cid, [])
                videos = list(vids_by_cid.get(cid, []))
                if item.get('video_path') and item['video_path'] not in videos:
                    videos.insert(0, item['video_path'])
                item['videos'] = videos

                lrows = likes_by_cid.get(cid, [])
                total = len(lrows)
                my_reaction = None
                counts = {}
                for r in lrows:
                    rtype = r.get('reaction_type') or 'like'
                    if rtype not in VALID_REACTIONS:
                        rtype = 'like'
                    counts[rtype] = counts.get(rtype, 0) + 1
                    if (r.get('mem_user') or '').lower() == (current_user or '').lower():
                        my_reaction = rtype
                top_reactions = [k for k, _ in sorted(counts.items(), key=lambda kv: kv[1], reverse=True)[:3]]
                if total == 0:
                    like_summary = ''
                elif total == 1:
                    like_summary = 'คุณ' if my_reaction else lrows[0]['display_name']
                elif total == 2:
                    first = 'คุณ' if my_reaction else lrows[0]['display_name']
                    like_summary = f'{first} และ {lrows[1]["display_name"]}'
                else:
                    first = 'คุณ' if my_reaction else lrows[0]['display_name']
                    like_summary = f'{first} และอีก {total - 1} คน'

                item['like_count'] = total
                item['my_reaction'] = my_reaction
                item['is_liked'] = bool(my_reaction)
                item['top_reactions'] = top_reactions
                item['like_summary'] = like_summary
                item['comments'] = cmts_by_cid.get(cid, [])
            
        return render_template('content/content.html', headername='ข่าวสารและกิจกรรม', contents=contents, current_user_pic=current_user_pic)
        
    except Exception as e:
        print(f"Error in Content_view: {str(e)}")
        flash("เกิดข้อผิดพลาดในการโหลดข้อมูลข่าวสาร")
        return redirect(url_for('dashboard.Dashboarddata'))
    finally:
        if con: close_db_connection(con)

@content.route("/add_content_view")
def Add_content_view():
    if 'username' not in session or session.get('class') != 'admin':
        return redirect(url_for('user.Login'))
    return render_template('content/add_content.html', headername='เพิ่มข่าวสาร')

@content.route("/add_content_news", methods=["POST"])
def Add_content_news():
    if 'username' not in session or session.get('class') != 'admin':
        return redirect(url_for('user.Login'))

    if request.method == "POST":
        topic = (request.form.get("topic") or "").strip()
        detail = request.form.get('ckeditor')
        date_str = (request.form.get('date') or '').strip() or datetime.now().strftime('%Y-%m-%d')
        
        files = request.files.getlist('files')
        video_files = request.files.getlist('video_files') + request.files.getlist('video_file')
        
        con = None
        try:
            con = get_db_connection()
            if not con:
                raise Exception("Cannot connect to database")

            ensure_content_social_tables(con)
            cur = con.cursor()
            
            # Prepare uploads folder (project root)
            app_folder = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
            img_folder = os.path.join(app_folder, UPLOAD_FOLDER)
            if not os.path.exists(img_folder):
                os.makedirs(img_folder)
            
            # Collect videos from both video_files and any video dropped into files
            saved_videos = []
            all_video_uploads = [vf for vf in video_files if vf and vf.filename] + [
                f for f in files if f and f.filename and is_video(f.filename)
            ]
            for v_idx, vf in enumerate(all_video_uploads):
                if allowed_file(vf.filename) and is_video(vf.filename):
                    timestamp = datetime.now().strftime("%Y%m%d%H%M%S")
                    v_db_path = _save_content_video(vf, img_folder, f"video_{timestamp}_{v_idx}")
                    saved_videos.append(v_db_path)

            first_video = saved_videos[0] if saved_videos else None

            # Insert Content (with first video_path for backward compatibility)
            sql = "INSERT INTO tb_content (topic, detail, date, video_path) VALUES (%s, %s, %s, %s)"
            cur.execute(sql, (topic, detail, date_str, first_video))
            content_id = cur.lastrowid

            for v_path in saved_videos:
                cur.execute("INSERT INTO tb_content_videos (content_id, video_path) VALUES (%s, %s)", (content_id, v_path))
            
            # Handle Images
            for idx, file in enumerate(files):
                if file and allowed_file(file.filename) and not is_video(file.filename):
                    timestamp = datetime.now().strftime("%Y%m%d%H%M%S")
                    db_path = _save_content_image(file, img_folder, f"{content_id}_{timestamp}_{idx}")
                    sql_img = "INSERT INTO tb_content_images (content_id, image_path) VALUES (%s, %s)"
                    cur.execute(sql_img, (content_id, db_path))
            
            con.commit()
            try:
                from app.services.engagement_service import log_admin_action
                log_admin_action(
                    con,
                    session.get('username'),
                    'CREATE_CONTENT',
                    'tb_content',
                    content_id,
                    f"เพิ่มข่าวสารใหม่: '{topic[:80]}' (วันที่ {date_str})",
                    severity='success',
                    meta={'content_id': content_id, 'topic': topic, 'date': date_str, 'videos': len(saved_videos)}
                )
            except Exception:
                pass
            flash("บันทึกข่าวสารสำเร็จ")
            return redirect(url_for('content.Content_view'))
            
        except Exception as e:
            print(f"Error in Add_content_news: {str(e)}")
            if con: con.rollback()
            flash("เกิดข้อผิดพลาดในการบันทึกข้อมูล")
            return redirect(url_for('content.Add_content_view'))
        finally:
            if con: close_db_connection(con)

@content.route("/edit_content_view")
def Edit_content_view():
    if 'username' not in session or session.get('class') != 'admin':
        return redirect(url_for('user.Login'))
    
    con = None
    try:
        con = get_db_connection()
        if not con:
            raise Exception("Cannot connect to database")
        
        cur = con.cursor()
        sql = """
            SELECT c.*, (SELECT COUNT(*) FROM tb_content_images ci WHERE ci.content_id = c.id) AS img_count
            FROM tb_content c
            ORDER BY c.date DESC, c.id DESC
        """
        cur.execute(sql)
        contents = cur.fetchall()
        
        return render_template('content/edit_content.html', headername='จัดการข่าวสาร', contents=contents)
    except Exception as e:
        print(f"Error loading edit view: {e}")
        return redirect(url_for('content.Content_view'))
    finally:
        if con: close_db_connection(con)

@content.route("/get_content_details/<int:id>")
def Get_content_details(id):
    if 'username' not in session or session.get('class') != 'admin':
        return jsonify({'error': 'Unauthorized'}), 401
        
    con = None
    try:
        con = get_db_connection()
        if not con:
            return jsonify({'error': 'Database unavailable'}), 503
        cur = con.cursor()
        
        # Get content
        cur.execute("SELECT * FROM tb_content WHERE id = %s", (id,))
        content = cur.fetchone()
        
        if not content:
            return jsonify({'error': 'Not found'}), 404
            
        # Get images & videos
        cur.execute("SELECT id, image_path FROM tb_content_images WHERE content_id = %s", (id,))
        images = cur.fetchall()
        cur.execute("SELECT id, video_path FROM tb_content_videos WHERE content_id = %s ORDER BY id ASC", (id,))
        videos = cur.fetchall() or []
        
        # Convert date to string
        if content['date']:
            content['date'] = content['date'].strftime('%Y-%m-%d')
        if content['created_at']:
            content['created_at'] = content['created_at'].strftime('%Y-%m-%d %H:%M:%S')
            
        return jsonify({'content': content, 'images': images, 'videos': videos})
    except Exception as e:
        print(f"Error in Get_content_details: {e}")
        return jsonify({'error': 'Failed to load content details'}), 500
    finally:
        if con: close_db_connection(con)

@content.route("/update_content", methods=["POST"])
def Update_content():
    if 'username' not in session or session.get('class') != 'admin':
        return redirect(url_for('user.Login'))
        
    if request.method == "POST":
        content_id = (request.form.get('id') or '').strip()
        topic = (request.form.get('topic') or '').strip()
        if not content_id or not topic:
            flash("กรุณากรอกข้อมูลให้ครบถ้วน")
            return redirect(url_for('content.Edit_content_view'))
        detail = request.form.get('ckeditor')
        date_str = request.form.get('date', datetime.now().strftime('%Y-%m-%d'))
        
        delete_images = request.form.getlist('delete_images')
        delete_videos = request.form.getlist('delete_videos')
        new_files = request.files.getlist('files')
        
        # Multi-Video Logic (plus legacy single video_file / delete_video support)
        new_videos = request.files.getlist('video_files') + request.files.getlist('video_file')
        delete_video = request.form.get('delete_video')
        
        con = None
        try:
            con = get_db_connection()
            if not con:
                raise Exception("Cannot connect to database")
            ensure_content_social_tables(con)
            cur = con.cursor()
            
            # 1. Update basic info first
            sql = "UPDATE tb_content SET topic=%s, detail=%s, date=%s WHERE id=%s"
            cur.execute(sql, (topic, detail, date_str, content_id))
            
            app_folder = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
            img_folder = os.path.join(app_folder, UPLOAD_FOLDER)
            os.makedirs(img_folder, exist_ok=True)
            
            # 2. Handle Video Deletions & Additions
            if delete_videos:
                fmt_v = ','.join(['%s'] * len(delete_videos))
                v_params = tuple(delete_videos) + (content_id,)
                cur.execute(f"SELECT video_path FROM tb_content_videos WHERE id IN ({fmt_v}) AND content_id = %s", v_params)
                for vr in (cur.fetchall() or []):
                    vp = os.path.join(app_folder, vr['video_path'])
                    if os.path.exists(vp):
                        try: os.remove(vp)
                        except: pass
                cur.execute(f"DELETE FROM tb_content_videos WHERE id IN ({fmt_v}) AND content_id = %s", v_params)

            if delete_video == 'true':
                cur.execute("SELECT video_path FROM tb_content WHERE id=%s", (content_id,))
                old_vid_row = cur.fetchone()
                if old_vid_row and old_vid_row['video_path']:
                    full_old_path = os.path.join(app_folder, old_vid_row['video_path'])
                    if os.path.exists(full_old_path):
                        try: os.remove(full_old_path)
                        except: pass
                    cur.execute("DELETE FROM tb_content_videos WHERE content_id=%s AND video_path=%s", (content_id, old_vid_row['video_path']))
                    cur.execute("UPDATE tb_content SET video_path=NULL WHERE id=%s", (content_id,))
            
            for v_idx, vf in enumerate(new_videos):
                if vf and vf.filename and allowed_file(vf.filename) and is_video(vf.filename):
                    timestamp = datetime.now().strftime("%Y%m%d%H%M%S")
                    video_db_path = _save_content_video(vf, img_folder, f"video_{timestamp}_{v_idx}")
                    cur.execute("INSERT INTO tb_content_videos (content_id, video_path) VALUES (%s, %s)", (content_id, video_db_path))

            # Sync tb_content.video_path with first remaining video
            cur.execute("SELECT video_path FROM tb_content_videos WHERE content_id=%s ORDER BY id ASC LIMIT 1", (content_id,))
            first_v = cur.fetchone()
            if first_v:
                cur.execute("UPDATE tb_content SET video_path=%s WHERE id=%s", (first_v['video_path'], content_id))
            elif delete_videos or delete_video == 'true':
                cur.execute("UPDATE tb_content SET video_path=NULL WHERE id=%s", (content_id,))

            # 3. Handle Delete Images
            if delete_images:
                format_strings = ','.join(['%s'] * len(delete_images))
                params = tuple(delete_images) + (content_id,)
                cur.execute(f"SELECT image_path FROM tb_content_images WHERE id IN ({format_strings}) AND content_id = %s", params)
                paths_to_delete = cur.fetchall()
                
                for item in paths_to_delete:
                    full_path = os.path.join(app_folder, item['image_path'])
                    if os.path.exists(full_path):
                        try: os.remove(full_path)
                        except: pass
                
                cur.execute(f"DELETE FROM tb_content_images WHERE id IN ({format_strings}) AND content_id = %s", params)
            
            # 4. Handle New Images
            for idx, file in enumerate(new_files):
                if file and allowed_file(file.filename) and not is_video(file.filename):
                    timestamp = datetime.now().strftime("%Y%m%d%H%M%S")
                    db_path = _save_content_image(file, img_folder, f"{content_id}_{timestamp}_{idx}")
                    sql_img = "INSERT INTO tb_content_images (content_id, image_path) VALUES (%s, %s)"
                    cur.execute(sql_img, (content_id, db_path))
            
            con.commit()
            try:
                from app.services.engagement_service import log_admin_action
                log_admin_action(
                    con,
                    session.get('username'),
                    'EDIT_CONTENT',
                    'tb_content',
                    content_id,
                    f"แก้ไขข่าวสาร #{content_id}: '{topic[:80]}'",
                    meta={'content_id': content_id, 'topic': topic, 'date': date_str}
                )
            except Exception:
                pass
            flash("อัพเดทข้อมูลสำเร็จ")
            return redirect(url_for('content.Edit_content_view'))
            
        except Exception as e:
            print(f"Error updating content: {e}")
            if con: con.rollback()
            flash("เกิดข้อผิดพลาดในการอัพเดท")
            return redirect(url_for('content.Edit_content_view'))
        finally:
            if con: close_db_connection(con)

@content.route("/delete_content/<int:id>", methods=["POST"])
def Delete_content(id):
    if 'username' not in session or session.get('class') != 'admin':
        return redirect(url_for('user.Login'))
        
    con = None
    try:
        con = get_db_connection()
        if not con:
            raise Exception("Cannot connect to database")
        cur = con.cursor()
        
        # Get content (for video path)
        cur.execute("SELECT topic, video_path FROM tb_content WHERE id = %s", (id,))
        content = cur.fetchone()
        
        app_folder = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        
        # Delete Video Files (both tb_content_videos and legacy tb_content.video_path)
        cur.execute("SELECT video_path FROM tb_content_videos WHERE content_id = %s", (id,))
        vid_rows = cur.fetchall() or []
        vid_paths = {vr['video_path'] for vr in vid_rows if vr.get('video_path')}
        if content and content.get('video_path'):
            vid_paths.add(content['video_path'])
        for vp in vid_paths:
            full_vid_path = os.path.join(app_folder, vp)
            if os.path.exists(full_vid_path):
                try: os.remove(full_vid_path)
                except: pass
        cur.execute("DELETE FROM tb_content_videos WHERE content_id = %s", (id,))

        # Get images to delete files
        cur.execute("SELECT image_path FROM tb_content_images WHERE content_id = %s", (id,))
        images = cur.fetchall()
        
        for img in images:
            full_path = os.path.join(app_folder, img['image_path'])
            if os.path.exists(full_path):
                try:
                    os.remove(full_path)
                except OSError:
                    pass
        
        # Cascading delete will handle DB rows if set up, otherwise we delete manually
        # Since I used ON DELETE CASCADE in creation, it should be fine. But to be safe/explicit:
        cur.execute("DELETE FROM tb_content WHERE id = %s", (id,))
        
        con.commit()
        try:
            from app.services.engagement_service import log_admin_action
            del_topic = (content.get('topic') if content else '') or f"Content #{id}"
            log_admin_action(
                con,
                session.get('username'),
                'DELETE_CONTENT',
                'tb_content',
                id,
                f"ลบข่าวสาร #{id}: '{del_topic[:80]}'",
                severity='danger',
                meta={'content_id': id, 'topic': del_topic}
            )
        except Exception:
            pass
        flash("ลบข้อมูลสำเร็จ")
    except Exception as e:
        print(f"Error deleting content: {e}")
        flash("เกิดข้อผิดพลาดในการลบ")
    finally:
        if con: close_db_connection(con)
    
    return redirect(url_for('content.Edit_content_view'))


@content.route("/content/like/<int:content_id>", methods=["POST"])
def toggle_content_like(content_id):
    if 'username' not in session:
        return jsonify({'status': 'error', 'message': 'Unauthorized'}), 401

    data = request.get_json(silent=True) or {}
    req_reaction = (data.get('reaction_type') or '').strip().lower()
    explicit_set = req_reaction in VALID_REACTIONS

    current_user = session['username']
    con = None
    try:
        con = get_db_connection()
        if not con:
            return jsonify({'status': 'error', 'message': 'DB error'}), 500
        ensure_content_social_tables(con)

        with con.cursor() as cur:
            cur.execute(
                "SELECT id, reaction_type FROM tb_content_likes WHERE content_id = %s AND LOWER(mem_user) = LOWER(%s) LIMIT 1",
                (content_id, current_user)
            )
            existing = cur.fetchone()
            if existing:
                if explicit_set and existing.get('reaction_type') != req_reaction:
                    cur.execute("UPDATE tb_content_likes SET reaction_type = %s WHERE id = %s", (req_reaction, existing['id']))
                else:
                    cur.execute("DELETE FROM tb_content_likes WHERE id = %s", (existing['id'],))
            else:
                rtype = req_reaction if explicit_set else 'like'
                cur.execute(
                    "INSERT INTO tb_content_likes (content_id, mem_user, reaction_type) VALUES (%s, %s, %s)",
                    (content_id, current_user, rtype)
                )
            con.commit()

            like_count, my_reaction, top_reactions, like_summary = _build_like_summary(cur, content_id, current_user)

        return jsonify({
            'status': 'success',
            'liked': bool(my_reaction),
            'my_reaction': my_reaction,
            'top_reactions': top_reactions,
            'like_count': like_count,
            'like_summary': like_summary
        })
    except Exception as e:
        print(f"Error toggling content like: {e}")
        return jsonify({'status': 'error', 'message': 'ไม่สามารถอัปเดตความรู้สึกได้'}), 500
    finally:
        if con:
            close_db_connection(con)


@content.route("/content/reactions/<int:content_id>", methods=["GET"])
def get_content_reactions(content_id):
    if 'username' not in session:
        return jsonify({'status': 'error', 'message': 'Unauthorized'}), 401

    con = None
    try:
        con = get_db_connection()
        if not con:
            return jsonify({'status': 'error', 'message': 'DB error'}), 500
        ensure_content_social_tables(con)

        with con.cursor() as cur:
            cur.execute("""
                SELECT l.mem_user, COALESCE(NULLIF(l.reaction_type, ''), 'like') AS reaction_type,
                       COALESCE(NULLIF(CONCAT(m.mem_fname, ' ', COALESCE(m.mem_lname, '')), ' '), l.mem_user) AS display_name,
                       m.mem_fname, m.mem_company, m.mem_pic
                FROM tb_content_likes l
                LEFT JOIN tb_member m ON LOWER(l.mem_user) = LOWER(m.mem_user)
                WHERE l.content_id = %s
                ORDER BY l.id DESC
            """, (content_id,))
            rows = cur.fetchall() or []

        items = []
        counts = {}
        for r in rows:
            rt = r.get('reaction_type') or 'like'
            if rt not in VALID_REACTIONS:
                rt = 'like'
            counts[rt] = counts.get(rt, 0) + 1
            dname = (r.get('display_name') or r.get('mem_user') or '').strip()
            items.append({
                'mem_user': r.get('mem_user'),
                'display_name': dname,
                'initials': (r.get('mem_fname') or r.get('mem_user') or 'U')[:1].upper(),
                'mem_company': r.get('mem_company') or '',
                'mem_pic': r.get('mem_pic') or '',
                'reaction_type': rt
            })

        return jsonify({
            'status': 'success',
            'total': len(items),
            'counts': counts,
            'reactions': items
        })
    except Exception as e:
        print(f"Error fetching reactions: {e}")
        return jsonify({'status': 'error', 'message': 'ไม่สามารถโหลดรายชื่อได้'}), 500
    finally:
        if con:
            close_db_connection(con)


@content.route("/content/comment/<int:content_id>", methods=["POST"])
def add_content_comment(content_id):
    if 'username' not in session:
        return jsonify({'status': 'error', 'message': 'Unauthorized'}), 401

    data = request.get_json(silent=True) or {}
    text = (data.get('comment_text') or request.form.get('comment_text') or '').strip()
    if not text:
        return jsonify({'status': 'error', 'message': 'กรุณาพิมพ์ข้อความความคิดเห็น'}), 400
    if len(text) > 1000:
        text = text[:1000]

    current_user = session['username']
    con = None
    try:
        con = get_db_connection()
        if not con:
            return jsonify({'status': 'error', 'message': 'DB error'}), 500
        ensure_content_social_tables(con)

        with con.cursor() as cur:
            cur.execute(
                "INSERT INTO tb_content_comments (content_id, mem_user, comment_text) VALUES (%s, %s, %s)",
                (content_id, current_user, text)
            )
            new_id = cur.lastrowid
            con.commit()

            cur.execute("""
                SELECT c.id, c.mem_user, c.comment_text, c.created_at,
                       COALESCE(NULLIF(CONCAT(m.mem_fname, ' ', COALESCE(m.mem_lname, '')), ' '), c.mem_user) AS display_name,
                       m.mem_fname, m.mem_pic
                FROM tb_content_comments c
                LEFT JOIN tb_member m ON LOWER(c.mem_user) = LOWER(m.mem_user)
                WHERE c.id = %s LIMIT 1
            """, (new_id,))
            cm = cur.fetchone() or {}

            cur.execute("SELECT COUNT(*) AS cnt FROM tb_content_comments WHERE content_id = %s", (content_id,))
            comment_count = (cur.fetchone() or {}).get('cnt', 0)

        dt = cm.get('created_at')
        return jsonify({
            'status': 'success',
            'comment_count': comment_count,
            'comment': {
                'id': cm.get('id', new_id),
                'mem_user': current_user,
                'display_name': (cm.get('display_name') or current_user).strip(),
                'initials': (cm.get('mem_fname') or current_user or 'U')[:1].upper(),
                'mem_pic': cm.get('mem_pic') or '',
                'comment_text': cm.get('comment_text', text),
                'time_label': dt.strftime('%d/%m/%Y %H:%M') if hasattr(dt, 'strftime') else 'เมื่อสักครู่',
                'can_delete': True
            }
        })
    except Exception as e:
        print(f"Error adding content comment: {e}")
        return jsonify({'status': 'error', 'message': 'ไม่สามารถบันทึกความคิดเห็นได้'}), 500
    finally:
        if con:
            close_db_connection(con)


@content.route("/content/comment/delete/<int:comment_id>", methods=["POST"])
def delete_content_comment(comment_id):
    if 'username' not in session:
        return jsonify({'status': 'error', 'message': 'Unauthorized'}), 401

    current_user = session['username']
    is_admin = session.get('class') == 'admin'
    con = None
    try:
        con = get_db_connection()
        if not con:
            return jsonify({'status': 'error', 'message': 'DB error'}), 500
        ensure_content_social_tables(con)

        with con.cursor() as cur:
            cur.execute("SELECT id, content_id, mem_user FROM tb_content_comments WHERE id = %s LIMIT 1", (comment_id,))
            row = cur.fetchone()
            if not row:
                return jsonify({'status': 'error', 'message': 'ไม่พบความคิดเห็น'}), 404
            if not is_admin and (row.get('mem_user') or '').lower() != current_user.lower():
                return jsonify({'status': 'error', 'message': 'ไม่มีสิทธิ์ลบความคิดเห็นนี้'}), 403

            content_id = row['content_id']
            cur.execute("DELETE FROM tb_content_comments WHERE id = %s", (comment_id,))
            con.commit()

            cur.execute("SELECT COUNT(*) AS cnt FROM tb_content_comments WHERE content_id = %s", (content_id,))
            comment_count = (cur.fetchone() or {}).get('cnt', 0)

        return jsonify({'status': 'success', 'content_id': content_id, 'comment_count': comment_count})
    except Exception as e:
        print(f"Error deleting content comment: {e}")
        return jsonify({'status': 'error', 'message': 'ไม่สามารถลบความคิดเห็นได้'}), 500
    finally:
        if con:
            close_db_connection(con)