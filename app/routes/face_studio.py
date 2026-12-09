import os
import io
import math
import uuid
import shutil
import zipfile
import subprocess
import threading
import base64
import secrets
from datetime import datetime, date, timedelta
from flask import Blueprint, render_template, request, jsonify, session, redirect, url_for, send_from_directory, send_file
from werkzeug.utils import secure_filename
from PIL import Image, ImageOps, ImageDraw, ImageFont
from server import get_db_connection, close_db_connection
from app.services.engagement_service import ensure_engagement_tables
from app.routes.stories import ensure_story_tables
from app.services.face_audio_service import get_or_create_bgm_wav, normalize_bgm_style

try:
    import pillow_heif
    pillow_heif.register_heif_opener()
except Exception:
    pass

try:
    import cv2
    import numpy as np
    HAS_CV2 = True
except Exception:
    HAS_CV2 = False

face_studio_bp = Blueprint('face_studio', __name__)

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
FACE_UPLOAD_ROOT = os.path.join(PROJECT_ROOT, 'static', 'uploads', 'face_daily')
FACE_EXPORT_ROOT = os.path.join(PROJECT_ROOT, 'static', 'uploads', 'face_exports')
LOGO_PATH = os.path.join(PROJECT_ROOT, 'static', 'login_logo.png')
YUNET_MODEL_PATH = os.path.join(PROJECT_ROOT, 'app', 'models', 'face_detection_yunet_2023mar.onnx')

_face_tables_ready = False
_yunet_detector = None
_yunet_lock = threading.Lock()


def _detect_yunet_face_and_eyes(det_rgb, is_body=False):
    """Detect primary face + exact left/right eye landmarks using OpenCV FaceDetectorYN (YuNet)."""
    global _yunet_detector
    if not HAS_CV2 or not hasattr(cv2, 'FaceDetectorYN') or not os.path.exists(YUNET_MODEL_PATH):
        return None
    det_bgr = cv2.cvtColor(det_rgb, cv2.COLOR_RGB2BGR)
    h, w = det_bgr.shape[:2]
    if w < 40 or h < 40:
        return None
    score_thresh = 0.42 if is_body else 0.50
    with _yunet_lock:
        if _yunet_detector is None:
            _yunet_detector = cv2.FaceDetectorYN.create(YUNET_MODEL_PATH, '', (w, h), 0.40, 0.3, 5000)
        _yunet_detector.setInputSize((w, h))
        _, faces = _yunet_detector.detect(det_bgr)
    if faces is None or len(faces) == 0:
        return None
    faces = [f for f in faces if float(f[14]) >= score_thresh]
    if not faces:
        return None
    best = max(faces, key=lambda f: float(f[2]) * float(f[3]) * (0.5 + float(f[14])))
    fx, fy, fw, fh = float(best[0]), float(best[1]), float(best[2]), float(best[3])
    e1x, e1y = float(best[4]), float(best[5])
    e2x, e2y = float(best[6]), float(best[7])
    if e1x <= e2x:
        lx, ly, rx, ry = e1x, e1y, e2x, e2y
    else:
        lx, ly, rx, ry = e2x, e2y, e1x, e1y
    return fx, fy, fw, fh, lx, ly, rx, ry


def ensure_face_tables(con):
    global _face_tables_ready
    if _face_tables_ready:
        return
    with con.cursor() as cur:
        cur.execute("""
            CREATE TABLE IF NOT EXISTS tb_face_daily (
                id INT AUTO_INCREMENT PRIMARY KEY,
                mem_user VARCHAR(100) NOT NULL,
                studio_mode VARCHAR(16) NOT NULL DEFAULT 'face',
                photo_date DATE NOT NULL,
                image_path VARCHAR(255) NOT NULL,
                weight_kg DECIMAL(5,2) DEFAULT NULL,
                note_text VARCHAR(255) DEFAULT NULL,
                auto_aligned TINYINT(1) NOT NULL DEFAULT 0,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                UNIQUE KEY uq_face_user_mode_date (mem_user, studio_mode, photo_date),
                INDEX idx_face_user_date (mem_user, studio_mode, photo_date)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
        """)
        cur.execute("SHOW COLUMNS FROM tb_face_daily LIKE 'studio_mode'")
        if not cur.fetchone():
            cur.execute("ALTER TABLE tb_face_daily ADD COLUMN studio_mode VARCHAR(16) NOT NULL DEFAULT 'face' AFTER mem_user")
            try:
                cur.execute("ALTER TABLE tb_face_daily DROP INDEX uq_face_user_date")
            except Exception:
                pass
            try:
                cur.execute("ALTER TABLE tb_face_daily ADD UNIQUE KEY uq_face_user_mode_date (mem_user, studio_mode, photo_date)")
            except Exception:
                pass

        cur.execute("""
            CREATE TABLE IF NOT EXISTS tb_face_share (
                id INT AUTO_INCREMENT PRIMARY KEY,
                mem_user VARCHAR(100) NOT NULL,
                studio_mode VARCHAR(16) NOT NULL DEFAULT 'face',
                share_token VARCHAR(64) NOT NULL,
                is_public TINYINT(1) NOT NULL DEFAULT 0,
                title VARCHAR(180) DEFAULT 'My Face Transformation',
                frame_ms INT NOT NULL DEFAULT 420,
                exported_video_path VARCHAR(255) DEFAULT NULL,
                views_count INT NOT NULL DEFAULT 0,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
                UNIQUE KEY uq_face_share_user_mode (mem_user, studio_mode),
                UNIQUE KEY uq_face_share_token (share_token)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
        """)
        cur.execute("SHOW COLUMNS FROM tb_face_share LIKE 'studio_mode'")
        if not cur.fetchone():
            cur.execute("ALTER TABLE tb_face_share ADD COLUMN studio_mode VARCHAR(16) NOT NULL DEFAULT 'face' AFTER mem_user")
            try:
                cur.execute("ALTER TABLE tb_face_share DROP INDEX uq_face_share_user")
            except Exception:
                pass
            try:
                cur.execute("ALTER TABLE tb_face_share ADD UNIQUE KEY uq_face_share_user_mode (mem_user, studio_mode)")
            except Exception:
                pass
        cur.execute("SHOW COLUMNS FROM tb_face_share LIKE 'eye_x_pct'")
        if not cur.fetchone():
            cur.execute("ALTER TABLE tb_face_share ADD COLUMN eye_x_pct FLOAT NOT NULL DEFAULT 50.0")
        cur.execute("SHOW COLUMNS FROM tb_face_share LIKE 'eye_y_pct'")
        if not cur.fetchone():
            cur.execute("ALTER TABLE tb_face_share ADD COLUMN eye_y_pct FLOAT NOT NULL DEFAULT 39.0")
        cur.execute("SHOW COLUMNS FROM tb_face_share LIKE 'show_on_profile'")
        if not cur.fetchone():
            cur.execute("ALTER TABLE tb_face_share ADD COLUMN show_on_profile TINYINT(1) NOT NULL DEFAULT 0")
        cur.execute("SHOW COLUMNS FROM tb_face_share LIKE 'profile_view_mode'")
        if not cur.fetchone():
            cur.execute("ALTER TABLE tb_face_share ADD COLUMN profile_view_mode VARCHAR(16) NOT NULL DEFAULT 'dual'")
    con.commit()
    _face_tables_ready = True


ASPECT_PRESETS = {
    '4:5': (1080, 1350),
    '9:16': (1080, 1920),
    '1:1': (1080, 1080),
    '16:9': (1920, 1080),
}


def _normalize_aspect(raw):
    k = str(raw or '4:5').strip()
    return k if k in ASPECT_PRESETS else '4:5'


def _normalize_mode(raw):
    m = str(raw or 'face').strip().lower()
    return 'body' if m == 'body' else 'face'


def _clamp_eye_pct(x_raw, y_raw, studio_mode='face'):
    """Clamp user-selected target eye position (percent of frame width/height) to safe bounds."""
    default_y = 17.0 if studio_mode == 'body' else 39.0
    try:
        ex = float(x_raw) if x_raw is not None else 50.0
    except (TypeError, ValueError):
        ex = 50.0
    try:
        ey = float(y_raw) if y_raw is not None else default_y
    except (TypeError, ValueError):
        ey = default_y
    return round(max(30.0, min(70.0, ex)), 1), round(max(12.0, min(65.0, ey)), 1)


def _get_eye_target_ratios(share_row, studio_mode='face'):
    """Return (eye_x_ratio, eye_y_ratio) in [0..1] from user's share settings row."""
    default_y = 17.0 if studio_mode == 'body' else 39.0
    raw_x = (share_row or {}).get('eye_x_pct')
    raw_y = (share_row or {}).get('eye_y_pct')
    if raw_y is None:
        raw_y = default_y
    ex, ey = _clamp_eye_pct(raw_x if raw_x is not None else 50.0, raw_y, studio_mode)
    return ex / 100.0, ey / 100.0


def _versioned_image_url(rel_path):
    """Return URL with file mtime query string so browsers immediately reload updated/re-aligned images."""
    clean_rel = str(rel_path or '').lstrip('/')
    abs_p = os.path.join(PROJECT_ROOT, clean_rel.replace('/', os.sep))
    try:
        ver = int(os.path.getmtime(abs_p))
        return f"/{clean_rel}?t={ver}"
    except OSError:
        return f"/{clean_rel}"


def _versioned_orig_url(rel_path):
    """Return versioned URL for the _orig.jpg backup if it exists, else fallback to aligned image URL."""
    clean_rel = str(rel_path or '').lstrip('/')
    orig_rel = clean_rel.replace('.jpg', '_orig.jpg') if clean_rel.endswith('.jpg') else clean_rel
    orig_abs = os.path.join(PROJECT_ROOT, orig_rel.replace('/', os.sep))
    if os.path.exists(orig_abs):
        return _versioned_image_url(orig_rel)
    return _versioned_image_url(clean_rel)


def _render_original_contain_pil(pil_im, target_w, target_h):
    """Fit full original photo without cropping inside (target_w, target_h) over a soft blurred backdrop."""
    src = ImageOps.exif_transpose(pil_im).convert('RGB')
    bg = ImageOps.fit(src, (target_w, target_h), method=Image.Resampling.BILINEAR)
    if HAS_CV2:
        bg_arr = cv2.GaussianBlur(np.array(bg, dtype=np.uint8), (0, 0), sigmaX=28, sigmaY=28)
        bg_arr = (bg_arr.astype(np.float32) * 0.45).astype(np.uint8)
        bg = Image.fromarray(bg_arr)
    fg = ImageOps.contain(src, (target_w, target_h), method=Image.Resampling.LANCZOS)
    ox = (target_w - fg.size[0]) // 2
    oy = (target_h - fg.size[1]) // 2
    bg.paste(fg, (ox, oy))
    return bg


def _remove_face_image_pair(rel_path):
    """Remove both the aligned face/body image and its _orig.jpg backup if present."""
    if not rel_path or not str(rel_path).startswith('static/uploads/face_daily/'):
        return
    abs_p = os.path.join(PROJECT_ROOT, str(rel_path).lstrip('/').replace('/', os.sep))
    for p in (abs_p, abs_p.replace('.jpg', '_orig.jpg')):
        if os.path.exists(p):
            try:
                os.remove(p)
            except OSError:
                pass


def _detect_best_face(gray, is_body=False):
    """Multi-pass OpenCV face/head detector using CLAHE + raw grayscale at normalized resolution."""
    if not hasattr(cv2, 'CascadeClassifier'):
        return None
    clahe = cv2.createCLAHE(clipLimit=2.2, tileGridSize=(8, 8))
    gray_clahe = clahe.apply(gray)
    min_sz = (28, 28) if is_body else (44, 44)

    passes = [
        ('haarcascade_frontalface_alt2.xml', gray_clahe, 1.07, 4),
        ('haarcascade_frontalface_default.xml', gray_clahe, 1.07, 4),
        ('haarcascade_frontalface_alt.xml', gray_raw := gray, 1.07, 3),
        ('haarcascade_frontalface_alt2.xml', gray_raw, 1.07, 3),
        ('haarcascade_frontalface_default.xml', gray_raw, 1.08, 3),
    ]
    for xml_name, img_g, sf, mn in passes:
        cpath = os.path.join(cv2.data.haarcascades, xml_name)
        if not os.path.exists(cpath):
            continue
        det = cv2.CascadeClassifier(cpath)
        faces = det.detectMultiScale(img_g, scaleFactor=sf, minNeighbors=mn, minSize=min_sz)
        if len(faces) > 0:
            fx, fy, fw, fh = max(faces, key=lambda b: b[2] * b[3])
            return int(fx), int(fy), int(fw), int(fh), False

    if is_body:
        ub_path = os.path.join(cv2.data.haarcascades, 'haarcascade_upperbody.xml')
        if os.path.exists(ub_path):
            ub_det = cv2.CascadeClassifier(ub_path)
            bodies = ub_det.detectMultiScale(gray_clahe, scaleFactor=1.07, minNeighbors=3, minSize=(70, 70))
            if len(bodies) > 0:
                ux, uy, uw, uh = max(bodies, key=lambda b: b[2] * b[3])
                # Estimate head box from upper-body bounding box
                fw = int(uw * 0.34)
                fh = int(fw * 1.15)
                fx = int(ux + (uw - fw) * 0.5)
                fy = int(uy + uh * 0.06)
                return fx, fy, fw, fh, True
    return None


def _detect_eye_pair(roi_gray, fw, fh):
    """Detect symmetric left/right eye pair inside upper face ROI using standard + eyeglass cascades."""
    if not hasattr(cv2, 'CascadeClassifier'):
        return None
    for xml_name in ('haarcascade_eye.xml', 'haarcascade_eye_tree_eyeglasses.xml'):
        epath = os.path.join(cv2.data.haarcascades, xml_name)
        if not os.path.exists(epath):
            continue
        edet = cv2.CascadeClassifier(epath)
        eyes = edet.detectMultiScale(roi_gray, scaleFactor=1.06, minNeighbors=4, minSize=(10, 10))
        if len(eyes) >= 2:
            cand = sorted(eyes, key=lambda e: e[2] * e[3], reverse=True)[:5]
            best_pair = None
            best_sep = 0
            for i in range(len(cand)):
                for j in range(i + 1, len(cand)):
                    e1, e2 = cand[i], cand[j]
                    c1x, c1y = e1[0] + e1[2] * 0.5, e1[1] + e1[3] * 0.5
                    c2x, c2y = e2[0] + e2[2] * 0.5, e2[1] + e2[3] * 0.5
                    sep = abs(c1x - c2x)
                    ydiff = abs(c1y - c2y)
                    if sep >= fw * 0.18 and ydiff <= fh * 0.24 and sep > best_sep:
                        best_sep = sep
                        best_pair = (e1, e2) if c1x < c2x else (e2, e1)
            if best_pair:
                return best_pair
    return None


def _plan_crop_box(src_w, src_h, anchor_x, anchor_y, desired_w, aspect, eye_y_ratio, shrink=1.0, eye_x_ratio=0.50):
    """Plan a 4:5 crop window that keeps the anchor (eye centre) on its target point whenever the photo allows."""
    max_crop_w = min(src_w, int(math.floor(src_h * aspect)))
    min_crop_w = min(max_crop_w, max(240, int(max_crop_w * 0.40)))
    ex = max(0.25, min(0.75, float(eye_x_ratio)))
    ey = max(0.10, min(0.75, float(eye_y_ratio)))

    # Largest window that still lets the anchor sit exactly on (ex, ey)
    # (so the eye-lock is exact instead of being nudged by clamping at the photo edge).
    feas_w = max(0.0, min(
        anchor_x / ex,
        (src_w - anchor_x) / (1.0 - ex),
        aspect * anchor_y / ey,
        aspect * (src_h - anchor_y) / (1.0 - ey),
    ))

    crop_w = min(max_crop_w, desired_w)
    if feas_w >= min_crop_w:
        crop_w = min(crop_w, int(feas_w))
    crop_w = max(min_crop_w, int(crop_w * shrink))
    crop_h = min(src_h, int(round(crop_w / aspect)))
    crop_w = min(src_w, int(round(crop_h * aspect)))

    x0 = int(round(anchor_x - crop_w * ex))
    y0 = int(round(anchor_y - crop_h * ey))
    x0 = max(0, min(src_w - crop_w, x0))
    y0 = max(0, min(src_h - crop_h, y0))
    return x0, y0, crop_w, crop_h


def _crop_aligned_region(pil_img, anchor_x, anchor_y, ref_span, ref_ratio, angle_deg, target_w, target_h, is_body=False, eye_x_ratio=0.50, eye_y_ratio=None):
    """Exact sub-pixel Head & Eye Lock via 2D Affine transform over a soft ambient backdrop.

    Guarantees that (anchor_x, anchor_y) maps to the exact target (eye_x_ratio * target_w, eye_y_ratio * target_h)
    and levels head tilt without ever clamping/jumping or leaving black wedges at frame borders.
    """
    src_w, src_h = pil_img.size
    aspect = float(target_w) / float(target_h)
    if eye_y_ratio is None:
        eye_y_ratio = 0.17 if is_body else 0.39
    desired_w = max(64.0, float(ref_span) / max(0.03, float(ref_ratio)))

    if HAS_CV2:
        try:
            src_rgb = np.array(pil_img, dtype=np.uint8)
            scale = float(target_w) / desired_w
            # Guard extreme zoom while keeping lock intact
            scale = max(0.18, min(3.2, scale))
            rot_deg = float(angle_deg) if abs(float(angle_deg)) > 0.6 else 0.0

            dst_x = float(target_w) * max(0.25, min(0.75, float(eye_x_ratio)))
            dst_y = float(target_h) * max(0.10, min(0.75, float(eye_y_ratio)))

            M = cv2.getRotationMatrix2D((float(anchor_x), float(anchor_y)), rot_deg, scale)
            M[0, 2] += (dst_x - float(anchor_x))
            M[1, 2] += (dst_y - float(anchor_y))

            interp = cv2.INTER_AREA if scale < 0.95 else cv2.INTER_CUBIC
            warped = cv2.warpAffine(
                src_rgb, M, (int(target_w), int(target_h)),
                flags=interp, borderMode=cv2.BORDER_CONSTANT, borderValue=(0, 0, 0)
            )

            # Build soft validity mask to blend edges seamlessly onto a blurred ambient backdrop
            src_mask = np.full((src_h, src_w), 255, dtype=np.uint8)
            warped_mask = cv2.warpAffine(
                src_mask, M, (int(target_w), int(target_h)),
                flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=0
            )

            if np.min(warped_mask) < 254:
                bg_pil = ImageOps.fit(pil_img, (int(target_w), int(target_h)), method=Image.Resampling.BILINEAR)
                bg_arr = cv2.GaussianBlur(np.array(bg_pil, dtype=np.uint8), (0, 0), sigmaX=26, sigmaY=26)
                bg_arr = (bg_arr.astype(np.float32) * 0.52).astype(np.uint8)
                # Feather the mask slightly for a seamless studio edge
                feather = cv2.GaussianBlur(warped_mask, (0, 0), sigmaX=3.0, sigmaY=3.0).astype(np.float32) / 255.0
                alpha_m = feather[..., None]
                comp = (warped.astype(np.float32) * alpha_m + bg_arr.astype(np.float32) * (1.0 - alpha_m))
                return Image.fromarray(np.clip(comp, 0, 255).astype(np.uint8))
            return Image.fromarray(warped)
        except Exception:
            pass

    # Fallback pure-PIL crop when OpenCV is unavailable
    work_img = pil_img
    box = None
    if abs(angle_deg) > 1.2:
        rotated = pil_img.rotate(
            angle_deg, resample=Image.Resampling.BICUBIC,
            center=(anchor_x, anchor_y), expand=False
        )
        valid = Image.new('L', (src_w, src_h), 255).rotate(
            angle_deg, resample=Image.Resampling.BICUBIC,
            center=(anchor_x, anchor_y), expand=False
        )
        for shrink in (1.0, 0.94, 0.88, 0.82, 0.76, 0.70, 0.64, 0.58, 0.52, 0.46, 0.40):
            cand = _plan_crop_box(src_w, src_h, anchor_x, anchor_y, int(round(desired_w)), aspect, eye_y_ratio, shrink, eye_x_ratio=eye_x_ratio)
            x0, y0, cw, ch = cand
            if valid.crop((x0, y0, x0 + cw, y0 + ch)).getextrema()[0] == 255:
                work_img, box = rotated, cand
                break

    if box is None:
        box = _plan_crop_box(src_w, src_h, anchor_x, anchor_y, int(round(desired_w)), aspect, eye_y_ratio, 1.0, eye_x_ratio=eye_x_ratio)

    x0, y0, crop_w, crop_h = box
    cropped = work_img.crop((x0, y0, x0 + crop_w, y0 + crop_h))
    if crop_w > target_w or crop_h > target_h:
        cropped = cropped.resize((target_w, target_h), Image.Resampling.LANCZOS)
    return cropped


def _align_and_crop_face(pil_img, target_w=1080, target_h=1350, do_face_detect=True, studio_mode='face', eye_x_ratio=0.50, eye_y_ratio=None, zoom_scale=1.0):
    """Auto-orient, detect face/head & both eyes, and pure-crop align without stretching."""
    pil_img = ImageOps.exif_transpose(pil_img).convert('RGB')
    src_w, src_h = pil_img.size
    aligned_flag = 0
    is_body = (studio_mode == 'body')
    if eye_y_ratio is None:
        eye_y_ratio = 0.17 if is_body else 0.39
    z_clamped = max(0.65, min(1.65, float(zoom_scale or 1.0)))

    if HAS_CV2 and do_face_detect and src_w >= 120 and src_h >= 120:
        try:
            arr = np.array(pil_img)
            det_scale = 1.0
            max_dim = max(src_w, src_h)
            if max_dim > 960:
                det_scale = 960.0 / float(max_dim)
                det_w = max(1, int(round(src_w * det_scale)))
                det_h = max(1, int(round(src_h * det_scale)))
                det_arr = cv2.resize(arr, (det_w, det_h), interpolation=cv2.INTER_AREA)
            else:
                det_arr = arr

            inv = 1.0 / det_scale
            ipd_ratio = (0.095 if is_body else 0.26) * z_clamped

            # 1. Primary: YuNet deep-learning face + exact 5-landmark eye lock
            yunet_hit = _detect_yunet_face_and_eyes(det_arr, is_body=is_body)
            if yunet_hit is not None:
                fx_d, fy_d, fw_d, fh_d, lx_d, ly_d, rx_d, ry_d = yunet_hit
                lx, ly, rx, ry = lx_d * inv, ly_d * inv, rx_d * inv, ry_d * inv
                dx, dy = rx - lx, ry - ly
                dist = math.hypot(dx, dy)
                angle_deg = math.degrees(math.atan2(dy, dx))
                max_ang = 18.0 if is_body else 25.0
                if dist > 8 and -max_ang <= angle_deg <= max_ang:
                    eyes_cx, eyes_cy = (lx + rx) * 0.5, (ly + ry) * 0.5
                    cropped = _crop_aligned_region(
                        pil_img, eyes_cx, eyes_cy, dist, ipd_ratio, angle_deg, target_w, target_h,
                        is_body=is_body, eye_x_ratio=eye_x_ratio, eye_y_ratio=eye_y_ratio
                    )
                    return cropped, 2

            gray = cv2.cvtColor(det_arr, cv2.COLOR_RGB2GRAY)
            found = _detect_best_face(gray, is_body=is_body)
            if found is not None:
                fx_d, fy_d, fw_d, fh_d, is_head_est = found
                fx, fy, fw, fh = fx_d * inv, fy_d * inv, fw_d * inv, fh_d * inv

                if not is_head_est:
                    y0 = max(0, int(fy_d))
                    y1 = min(gray.shape[0], int(fy_d + fh_d * 0.65))
                    x0 = max(0, int(fx_d))
                    x1 = min(gray.shape[1], int(fx_d + fw_d))
                    roi_gray = gray[y0:y1, x0:x1]
                    pair = _detect_eye_pair(roi_gray, fw_d, fh_d) if roi_gray.size > 0 else None
                    if pair:
                        le, re_ = pair
                        lx = (x0 + le[0] + le[2] * 0.5) * inv
                        ly = (y0 + le[1] + le[3] * 0.5) * inv
                        rx = (x0 + re_[0] + re_[2] * 0.5) * inv
                        ry = (y0 + re_[1] + re_[3] * 0.5) * inv
                        dx, dy = rx - lx, ry - ly
                        dist = math.hypot(dx, dy)
                        angle_deg = math.degrees(math.atan2(dy, dx))
                        max_ang = 15.0 if is_body else 25.0
                        if dist > 8 and -max_ang <= angle_deg <= max_ang:
                            eyes_cx, eyes_cy = (lx + rx) * 0.5, (ly + ry) * 0.5
                            cropped = _crop_aligned_region(
                                pil_img, eyes_cx, eyes_cy, dist, ipd_ratio, angle_deg, target_w, target_h,
                                is_body=is_body, eye_x_ratio=eye_x_ratio, eye_y_ratio=eye_y_ratio
                            )
                            return cropped, 2

                # Face/Head-box pure crop fallback
                face_cx = fx + fw * 0.50
                face_cy = fy + fh * 0.40
                face_ratio = (0.18 if is_body else 0.48) * z_clamped
                cropped = _crop_aligned_region(
                    pil_img, face_cx, face_cy, fw, face_ratio, 0.0, target_w, target_h,
                    is_body=is_body, eye_x_ratio=eye_x_ratio, eye_y_ratio=eye_y_ratio
                )
                return cropped, 1
        except Exception:
            aligned_flag = 0

    # No-face fallback: pure crop respecting user eye_x_ratio / eye_y_ratio without upscaling
    aspect = float(target_w) / float(target_h)
    cw = min(src_w, int(math.floor(src_h * aspect)))
    ch = min(src_h, int(round(cw / aspect)))
    cw = min(src_w, int(round(ch * aspect)))
    cx = max(0, min(src_w - cw, int(round((src_w - cw) * float(eye_x_ratio)))))
    cy = max(0, min(src_h - ch, int(round((src_h - ch) * float(eye_y_ratio)))))
    final_img = pil_img.crop((cx, cy, cx + cw, cy + ch))
    if cw > target_w or ch > target_h:
        final_img = final_img.resize((target_w, target_h), Image.Resampling.LANCZOS)
    return final_img, aligned_flag


_WM_ASSET_CACHE = {}


def _get_watermark_assets(sc):
    """Cache resized circular logo + TrueType fonts per scale so 30fps MP4 rendering stays fast."""
    key = round(float(sc), 3)
    cached = _WM_ASSET_CACHE.get(key)
    if cached is not None:
        return cached
    logo_img = None
    logo_mask = None
    logo_sz = max(16, int(36 * sc))
    if os.path.exists(LOGO_PATH):
        try:
            with Image.open(LOGO_PATH) as _l:
                logo_img = _l.convert('RGBA').resize((logo_sz, logo_sz), Image.Resampling.LANCZOS)
            logo_mask = Image.new('L', (logo_sz, logo_sz), 0)
            ImageDraw.Draw(logo_mask).ellipse((0, 0, logo_sz, logo_sz), fill=255)
        except Exception:
            logo_img, logo_mask = None, None
    try:
        font_bold = ImageFont.truetype("arialbd.ttf", max(10, int(15 * sc)))
        font_sub = ImageFont.truetype("arial.ttf", max(8, int(11 * sc)))
        font_day = ImageFont.truetype("arialbd.ttf", max(10, int(16 * sc)))
    except Exception:
        font_bold = ImageFont.load_default()
        font_sub = ImageFont.load_default()
        font_day = ImageFont.load_default()
    assets = (logo_img, logo_mask, font_bold, font_sub, font_day)
    _WM_ASSET_CACHE[key] = assets
    return assets


DEFAULT_OVERLAY_CFG = {
    'show_logo': True,
    'show_day': True,
    'show_weight': True,
    'show_fat': True,
    'show_muscle': False,
    'show_chart': True,
    'chart_metric': 'weight',
    'ov_scale': 1.0,
    'logo_x': 82.0,
    'logo_y': 5.5,
    'info_x': 50.0,
    'info_y': 93.5,
    'chart_x': 24.0,
    'chart_y': 79.5,
}


def _normalize_overlay_cfg(raw, fallback_show_weight=True):
    src = raw if isinstance(raw, dict) else {}
    def _b(key, default):
        v = src.get(key)
        return default if v is None else bool(v)
    def _f(key, default, lo=2.0, hi=98.0):
        try:
            v = float(src.get(key))
            return max(lo, min(hi, v))
        except (TypeError, ValueError):
            return default
    metric = str(src.get('chart_metric') or 'weight').strip().lower()
    if metric not in ('weight', 'body_fat', 'muscle_mass'):
        metric = 'weight'
    return {
        'show_logo': _b('show_logo', True),
        'show_day': _b('show_day', True),
        'show_weight': _b('show_weight', bool(fallback_show_weight)),
        'show_fat': _b('show_fat', bool(fallback_show_weight)),
        'show_muscle': _b('show_muscle', False),
        'show_chart': _b('show_chart', True),
        'chart_metric': metric,
        'ov_scale': _f('ov_scale', 1.0, 0.72, 1.35),
        'logo_x': _f('logo_x', 82.0),
        'logo_y': _f('logo_y', 5.5),
        'info_x': _f('info_x', 50.0),
        'info_y': _f('info_y', 93.5),
        'chart_x': _f('chart_x', 24.0),
        'chart_y': _f('chart_y', 79.5),
    }


def _place_box_by_center_pct(w, h, bw, bh, cx_pct, cy_pct, pad):
    """Convert normalized center (cx_pct, cy_pct) in [0..100] to clamped top-left (x, y) inside frame."""
    x = int(round((cx_pct / 100.0) * w - bw / 2.0))
    y = int(round((cy_pct / 100.0) * h - bh / 2.0))
    x = max(pad, min(max(pad, w - bw - pad), x))
    y = max(pad, min(max(pad, h - bh - pad), y))
    return x, y


def _draw_dynamic_chart_overlay(draw, w, h, sc, cfg, chart_series, progress_idx):
    """Draw animated Glass HUD line chart showing metric progression up to float progress_idx."""
    if not cfg.get('show_chart') or not chart_series:
        return
    metric = cfg.get('chart_metric', 'weight')
    pts = [(i, float(v)) for i, v in enumerate(chart_series) if v is not None]
    if not pts:
        return

    meta_map = {
        'weight':      ('WEIGHT', 'kg', (56, 189, 248, 255), (56, 189, 248, 58)),
        'body_fat':    ('BODY FAT', '%', (251, 191, 36, 255), (251, 191, 36, 58)),
        'muscle_mass': ('MUSCLE', '%', (52, 211, 153, 255), (52, 211, 153, 58)),
    }
    title, unit, stroke_rgba, fill_rgba = meta_map.get(metric, meta_map['weight'])

    cw = min(int(268 * sc), w - int(32 * sc))
    ch = int(104 * sc)
    pad = int(16 * sc)
    cx, cy = _place_box_by_center_pct(w, h, cw, ch, cfg['chart_x'], cfg['chart_y'], pad)

    draw.rounded_rectangle(
        [cx, cy, cx + cw, cy + ch],
        radius=int(18 * sc),
        fill=(15, 23, 42, 184),
        outline=(255, 255, 255, 72),
        width=max(1, int(1.3 * sc))
    )

    _, _, font_bold, font_sub, _ = _get_watermark_assets(sc)
    vals = [v for _, v in pts]
    min_v, max_v = min(vals), max(vals)
    if max_v - min_v < 0.6:
        min_v -= 0.5
        max_v += 0.5
    n_total = max(1, len(chart_series) - 1)

    gx0 = cx + int(14 * sc)
    gx1 = cx + cw - int(14 * sc)
    gy0 = cy + int(38 * sc)
    gy1 = cy + ch - int(14 * sc)
    gw = max(10, gx1 - gx0)
    gh = max(10, gy1 - gy0)

    def _to_xy(idx_f, val_f):
        px = gx0 + (0.5 if len(chart_series) <= 1 else (idx_f / float(n_total))) * gw
        py = gy0 + (1.0 - (val_f - min_v) / float(max_v - min_v)) * gh
        return float(px), float(py)

    all_xy = [_to_xy(i, v) for i, v in pts]
    # Subtle background guide line
    if len(all_xy) >= 2:
        draw.line(all_xy, fill=(255, 255, 255, 48), width=max(1, int(2 * sc)))

    # Build animated active polyline up to progress_idx (interpolated smoothly!)
    p_clamped = max(0.0, min(float(len(chart_series) - 1), float(progress_idx)))
    active_xy = []
    cur_val = pts[0][1]
    for k, (idx_k, val_k) in enumerate(pts):
        if idx_k <= p_clamped:
            active_xy.append(all_xy[k])
            cur_val = val_k
        else:
            if k > 0:
                prev_i, prev_v = pts[k - 1]
                span = max(1e-6, float(idx_k - prev_i))
                frac = max(0.0, min(1.0, (p_clamped - prev_i) / span))
                cur_val = prev_v + (val_k - prev_v) * frac
                active_xy.append(_to_xy(p_clamped, cur_val))
            break
    if not active_xy:
        active_xy = [all_xy[0]]

    # Soft translucent fill under active progress curve
    if len(active_xy) >= 2:
        poly = list(active_xy) + [(active_xy[-1][0], gy1), (active_xy[0][0], gy1)]
        draw.polygon(poly, fill=fill_rgba)
        draw.line(active_xy, fill=stroke_rgba, width=max(2, int(3.0 * sc)))

    # Glowing tip dot
    tip_x, tip_y = active_xy[-1]
    r_halo = int(8 * sc)
    r_dot = int(4.5 * sc)
    draw.ellipse([tip_x - r_halo, tip_y - r_halo, tip_x + r_halo, tip_y + r_halo], fill=fill_rgba)
    draw.ellipse([tip_x - r_dot, tip_y - r_dot, tip_x + r_dot, tip_y + r_dot], fill=stroke_rgba, outline=(255, 255, 255, 255), width=max(1, int(1.5 * sc)))

    # Header: metric title + live value + delta from first point
    delta = cur_val - pts[0][1]
    d_str = f" ({'+' if delta > 0 else ''}{delta:.1f})" if abs(delta) >= 0.05 else ""
    draw.text((cx + int(14 * sc), cy + int(10 * sc)), title, fill=(148, 163, 184, 240), font=font_sub)
    val_txt = f"{cur_val:.1f} {unit}{d_str}"
    draw.text((cx + int(92 * sc), cy + int(8 * sc)), val_txt, fill=(255, 255, 255, 250), font=font_bold)


def _stamp_dreamteam_watermark(
    pil_frame, day_idx=None, total_days=None, date_label='',
    weight_kg=None, body_fat=None, muscle_mass=None, studio_mode='face',
    overlay_cfg=None, chart_series=None, progress_idx=0.0
):
    """Stamp customizable Dream Team Logo, Data Pill, and Dynamic Animated Chart at user-chosen positions."""
    cfg = _normalize_overlay_cfg(overlay_cfg, fallback_show_weight=(weight_kg is not None))
    frame = pil_frame.convert('RGBA')
    w, h = frame.size
    sc = (min(w, h) / 720.0) * float(cfg.get('ov_scale', 1.0))
    overlay = Image.new('RGBA', (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    pad = int(16 * (min(w, h) / 720.0))

    logo_img, logo_mask, font_bold, font_sub, font_day = _get_watermark_assets(sc)

    # 1. Dream Team Logo Capsule (movable)
    if cfg['show_logo']:
        pill_w, pill_h = int(218 * sc), int(50 * sc)
        px, py = _place_box_by_center_pct(w, h, pill_w, pill_h, cfg['logo_x'], cfg['logo_y'], pad)
        draw.rounded_rectangle(
            [px, py, px + pill_w, py + pill_h],
            radius=pill_h // 2,
            fill=(15, 23, 42, 188),
            outline=(255, 255, 255, 85),
            width=max(1, int(1.5 * sc))
        )
        if logo_img is not None and logo_mask is not None:
            overlay.paste(logo_img, (px + int(7 * sc), py + int(7 * sc)), logo_mask)
        sub_txt = "DUAL STUDIO" if studio_mode == 'dual' else ("BODY STUDIO" if studio_mode == 'body' else "FACE STUDIO")
        draw.text((px + int(50 * sc), py + int(8 * sc)), "DREAM TEAM", fill=(255, 255, 255, 245), font=font_bold)
        draw.text((px + int(50 * sc), py + int(27 * sc)), sub_txt, fill=(147, 197, 253, 235), font=font_sub)

    # 2. Dynamic Animated Chart Widget (movable)
    if cfg['show_chart'] and chart_series:
        _draw_dynamic_chart_overlay(draw, w, h, sc, cfg, chart_series, progress_idx)

    # 3. Customizable Data Pill (movable)
    parts = []
    if day_idx is not None and cfg['show_day']:
        parts.append(f"DAY {day_idx}/{total_days}")
        if date_label:
            parts.append(str(date_label))
    if cfg['show_weight'] and weight_kg is not None:
        parts.append(f"{weight_kg} kg")
    if cfg['show_fat'] and body_fat is not None:
        parts.append(f"Fat {body_fat}%")
    if cfg['show_muscle'] and muscle_mass is not None:
        parts.append(f"Mus {muscle_mass}%")

    if parts:
        badge_text = "  |  ".join(parts)
        try:
            bbox = draw.textbbox((0, 0), badge_text, font=font_day)
            text_w = bbox[2] - bbox[0]
        except Exception:
            text_w = int(len(badge_text) * 9.0 * sc)
        bw = min(w - pad * 2, max(int(120 * sc), int(text_w + 34 * sc)))
        bh = int(42 * sc)
        bx, by = _place_box_by_center_pct(w, h, bw, bh, cfg['info_x'], cfg['info_y'], pad)
        draw.rounded_rectangle(
            [bx, by, bx + bw, by + bh],
            radius=bh // 2,
            fill=(15, 23, 42, 184),
            outline=(255, 255, 255, 68),
            width=max(1, int(1.2 * sc))
        )
        draw.text((bx + int(16 * sc), by + int(11 * sc)), badge_text, fill=(255, 255, 255, 245), font=font_day)

    return Image.alpha_composite(frame, overlay).convert('RGB')


def _get_or_create_share_row(con, username, studio_mode='face'):
    with con.cursor() as cur:
        cur.execute("SELECT * FROM tb_face_share WHERE LOWER(mem_user) = LOWER(%s) AND studio_mode = %s LIMIT 1", (username, studio_mode))
        row = cur.fetchone()
        if not row:
            token = secrets.token_urlsafe(16)
            label = "Body Transformation" if studio_mode == 'body' else "Face Transformation"
            default_ey = 17.0 if studio_mode == 'body' else 39.0
            cur.execute(
                "INSERT INTO tb_face_share (mem_user, studio_mode, share_token, is_public, title, frame_ms, eye_x_pct, eye_y_pct) VALUES (%s, %s, %s, 0, %s, 120, 50.0, %s)",
                (username, studio_mode, token, f"{label} - {session.get('fname') or username}", default_ey)
            )
            con.commit()
            cur.execute("SELECT * FROM tb_face_share WHERE LOWER(mem_user) = LOWER(%s) AND studio_mode = %s LIMIT 1", (username, studio_mode))
            row = cur.fetchone()
    return row


def _get_health_metrics_by_date(con, username, fname=None):
    """Fetch Body Composition & Weight per date from tb_health_data (Health-first source of truth)."""
    health_map = {}
    latest_health = None
    if not con or not username:
        return health_map, latest_health
    with con.cursor() as cur:
        try:
            lookup_fname = (fname or '').strip()
            if not lookup_fname:
                cur.execute("SELECT mem_fname FROM tb_member WHERE LOWER(mem_user) = LOWER(%s) LIMIT 1", (username,))
                m_row = cur.fetchone()
                lookup_fname = (m_row or {}).get('mem_fname') or username
            cur.execute("""
                SELECT DATE(recorded_at) AS d, weight, body_fat, muscle_mass, visceral_fat, bmr, metabolic_age
                FROM tb_health_data
                WHERE LOWER(mem_fname) IN (LOWER(%s), LOWER(%s))
                  AND (health_status IS NULL OR health_status != 3)
                ORDER BY recorded_at ASC, id ASC
            """, (username, lookup_fname))
            for hr in (cur.fetchall() or []):
                d_val = hr.get('d')
                if not d_val:
                    continue
                d_str = d_val.isoformat() if hasattr(d_val, 'isoformat') else str(d_val)[:10]

                def _clean_num(val, lo, hi, ndigits=2):
                    if val is None:
                        return None
                    try:
                        f = float(val)
                        if f < lo or f > hi:
                            return None
                        return round(f, ndigits) if ndigits > 0 else int(round(f))
                    except (TypeError, ValueError):
                        return None

                rec = {
                    'date': d_str,
                    'weight': _clean_num(hr.get('weight'), 15, 350, 2),
                    'body_fat': _clean_num(hr.get('body_fat'), 2, 75, 1),
                    'muscle_mass': _clean_num(hr.get('muscle_mass'), 10, 150, 1),
                    'visceral_fat': _clean_num(hr.get('visceral_fat'), 1, 60, 1),
                    'bmr': _clean_num(hr.get('bmr'), 500, 6000, 0),
                    'metabolic_age': _clean_num(hr.get('metabolic_age'), 10, 110, 0),
                }
                # Merge with existing same-day record so non-null fields aren't lost
                prev = health_map.get(d_str)
                if prev:
                    for k in ('weight', 'body_fat', 'muscle_mass', 'visceral_fat', 'bmr', 'metabolic_age'):
                        if rec[k] is None:
                            rec[k] = prev.get(k)
                if any(rec[k] is not None for k in ('weight', 'body_fat', 'muscle_mass', 'visceral_fat', 'bmr', 'metabolic_age')):
                    health_map[d_str] = rec
                    latest_health = rec
        except Exception:
            pass
    return health_map, latest_health


def _get_known_weights_by_date(con, username, fname=None, health_map=None):
    """Build {YYYY-MM-DD: float(weight_kg)} with tb_health_data as PRIMARY source (overrides Face/Body)."""
    weights_map = {}
    weight_sources = {}
    if not con or not username:
        return weights_map, weight_sources

    # 1. Secondary fallback from tb_face_daily (both Face and Body modes)
    with con.cursor() as cur:
        try:
            cur.execute("""
                SELECT photo_date, weight_kg
                FROM tb_face_daily
                WHERE LOWER(mem_user) = LOWER(%s) AND weight_kg IS NOT NULL
                ORDER BY created_at ASC, id ASC
            """, (username,))
            for fr in (cur.fetchall() or []):
                d_val = fr.get('photo_date')
                if d_val and fr.get('weight_kg') is not None:
                    d_str = d_val.isoformat() if hasattr(d_val, 'isoformat') else str(d_val)[:10]
                    weights_map[d_str] = round(float(fr['weight_kg']), 2)
                    weight_sources[d_str] = 'studio'
        except Exception:
            pass

    # 2. Primary source from tb_health_data (always takes precedence when present!)
    if health_map is None:
        health_map, _ = _get_health_metrics_by_date(con, username, fname)
    for d_str, hrec in (health_map or {}).items():
        if hrec.get('weight') is not None:
            weights_map[d_str] = hrec['weight']
            weight_sources[d_str] = 'health'
    return weights_map, weight_sources


def _get_workout_stats_between(con, username, start_date_str, end_date_str):
    """Fetch approved workout count & total hours between two ISO date strings for End Card summary."""
    if not con or not username or not start_date_str or not end_date_str:
        return None
    try:
        with con.cursor() as cur:
            cur.execute("""
                SELECT COUNT(*) AS cnt, COALESCE(SUM(wo_time), 0) AS total_mins
                FROM tb_workout_inputdata
                WHERE LOWER(mem_user) = LOWER(%s) AND wo_checking = 1
                  AND wo_date >= %s AND wo_date <= %s
            """, (username, str(start_date_str)[:10], str(end_date_str)[:10]))
            r = cur.fetchone() or {}
            cnt = int(r.get('cnt') or 0)
            mins = float(r.get('total_mins') or 0)
            if cnt > 0:
                return {'count': cnt, 'hours': round(mins / 60.0, 1)}
    except Exception:
        pass
    return None


def _build_dual_synced_entries(con, username, health_map=None, known_weights=None):
    """Pair Face + Body photos chronologically by date (carrying forward latest photo on missing side)."""
    if not con or not username:
        return []
    with con.cursor() as cur:
        cur.execute("""
            SELECT id, studio_mode, photo_date, image_path, weight_kg, note_text, auto_aligned
            FROM tb_face_daily
            WHERE LOWER(mem_user) = LOWER(%s) AND studio_mode IN ('face', 'body')
            ORDER BY photo_date ASC, id ASC
        """, (username,))
        all_rows = cur.fetchall() or []

    face_by_d, body_by_d = {}, {}
    for r in all_rows:
        d_str = r['photo_date'].isoformat() if hasattr(r['photo_date'], 'isoformat') else str(r['photo_date'])[:10]
        if _normalize_mode(r.get('studio_mode')) == 'body':
            body_by_d[d_str] = r
        else:
            face_by_d[d_str] = r

    if not face_by_d or not body_by_d:
        return []

    all_dates = sorted(set(face_by_d.keys()) | set(body_by_d.keys()))
    first_face = face_by_d[sorted(face_by_d.keys())[0]]
    first_body = body_by_d[sorted(body_by_d.keys())[0]]
    cur_f, cur_b = first_face, first_body
    dual = []
    for d_str in all_dates:
        if d_str in face_by_d:
            cur_f = face_by_d[d_str]
        if d_str in body_by_d:
            cur_b = body_by_d[d_str]
        h_day = (health_map or {}).get(d_str) or {}
        if h_day.get('weight') is not None:
            w_val = h_day['weight']
        elif cur_f.get('weight_kg') is not None:
            w_val = round(float(cur_f['weight_kg']), 2)
        elif cur_b.get('weight_kg') is not None:
            w_val = round(float(cur_b['weight_kg']), 2)
        else:
            w_val = (known_weights or {}).get(d_str)
        dual.append({
            'id': int(cur_f['id']) * 100000 + int(cur_b['id']),
            'face_id': int(cur_f['id']),
            'body_id': int(cur_b['id']),
            'photo_date': d_str,
            'face_path': cur_f['image_path'],
            'body_path': cur_b['image_path'],
            'face_url': _versioned_image_url(cur_f['image_path']),
            'body_url': _versioned_image_url(cur_b['image_path']),
            'face_orig_url': _versioned_orig_url(cur_f['image_path']),
            'body_orig_url': _versioned_orig_url(cur_b['image_path']),
            'face_aligned': int(cur_f.get('auto_aligned') or 0),
            'body_aligned': int(cur_b.get('auto_aligned') or 0),
            'weight_kg': w_val,
            'body_fat': h_day.get('body_fat'),
            'muscle_mass': h_day.get('muscle_mass'),
            'visceral_fat': h_day.get('visceral_fat'),
            'bmr': h_day.get('bmr'),
            'metabolic_age': h_day.get('metabolic_age'),
            'note_text': cur_f.get('note_text') or cur_b.get('note_text') or '',
        })
    return dual


def _compose_dual_frame_pil(face_im, body_im, target_w, target_h):
    """Compose crisp side-by-side Face (left) + Body (right) split-screen frame."""
    half_w = target_w // 2
    right_w = target_w - half_w
    left_pil = ImageOps.fit(face_im.convert('RGB'), (half_w, target_h), method=Image.Resampling.LANCZOS)
    right_pil = ImageOps.fit(body_im.convert('RGB'), (right_w, target_h), method=Image.Resampling.LANCZOS)
    canvas = Image.new('RGB', (target_w, target_h), (15, 23, 42))
    canvas.paste(left_pil, (0, 0))
    canvas.paste(right_pil, (half_w, 0))
    draw = ImageDraw.Draw(canvas)
    sc = min(target_w, target_h) / 720.0
    sep_w = max(2, int(2.5 * sc))
    draw.rectangle([half_w - sep_w // 2, 0, half_w + sep_w // 2, target_h], fill=(255, 255, 255))
    return canvas


def _compute_face_streak(dates_desc):
    if not dates_desc:
        return 0
    today = date.today()
    latest = dates_desc[0]
    if (today - latest).days > 1:
        return 0
    streak = 1
    for i in range(1, len(dates_desc)):
        if (dates_desc[i - 1] - dates_desc[i]).days == 1:
            streak += 1
        else:
            break
    return streak


@face_studio_bp.route('/face_studio')
def face_studio_view():
    if 'username' not in session:
        return redirect(url_for('user.Login'))

    username = session['username']
    studio_mode = _normalize_mode(request.args.get('mode'))
    con = None
    try:
        con = get_db_connection()
        ensure_face_tables(con)
        share_cfg = _get_or_create_share_row(con, username, studio_mode)
        with con.cursor() as cur:
            cur.execute("""
                SELECT id, photo_date, image_path, weight_kg, note_text, auto_aligned, created_at
                FROM tb_face_daily
                WHERE LOWER(mem_user) = LOWER(%s) AND studio_mode = %s
                ORDER BY photo_date ASC, id ASC
            """, (username, studio_mode))
            rows = cur.fetchall() or []

            cur.execute("SELECT studio_mode, COUNT(*) AS cnt FROM tb_face_daily WHERE LOWER(mem_user) = LOWER(%s) GROUP BY studio_mode", (username,))
            mode_counts = {'face': 0, 'body': 0}
            for mc in (cur.fetchall() or []):
                mode_counts[_normalize_mode(mc.get('studio_mode'))] = int(mc.get('cnt') or 0)

        health_map, latest_health = _get_health_metrics_by_date(con, username, session.get('fname'))
        known_weights, weight_sources = _get_known_weights_by_date(con, username, session.get('fname'), health_map=health_map)

        entries = []
        date_objs = []
        today_uploaded = False
        today_str = date.today().isoformat()

        for r in rows:
            pdate = r['photo_date']
            d_str = pdate.isoformat() if hasattr(pdate, 'isoformat') else str(pdate)
            if hasattr(pdate, 'year'):
                date_objs.append(pdate)
            if d_str == today_str:
                today_uploaded = True
            h_day = health_map.get(d_str) or {}
            # Health-first priority: if tb_health_data has weight on this date, always use it!
            if h_day.get('weight') is not None:
                row_weight = h_day['weight']
                w_src = 'health'
            elif r.get('weight_kg') is not None:
                row_weight = round(float(r['weight_kg']), 2)
                w_src = 'studio'
            else:
                row_weight = known_weights.get(d_str)
                w_src = weight_sources.get(d_str, 'studio') if row_weight is not None else None
            entries.append({
                'id': r['id'],
                'photo_date': d_str,
                'image_url': _versioned_image_url(r['image_path']),
                'orig_url': _versioned_orig_url(r['image_path']),
                'weight_kg': row_weight,
                'weight_source': w_src,
                'body_fat': h_day.get('body_fat'),
                'muscle_mass': h_day.get('muscle_mass'),
                'visceral_fat': h_day.get('visceral_fat'),
                'bmr': h_day.get('bmr'),
                'metabolic_age': h_day.get('metabolic_age'),
                'note_text': r.get('note_text') or '',
                'auto_aligned': int(r.get('auto_aligned') or 0),
            })

        streak = _compute_face_streak(sorted(date_objs, reverse=True))
        weight_delta = None
        weights = [e['weight_kg'] for e in entries if e['weight_kg'] is not None]
        if len(weights) >= 2:
            weight_delta = round(weights[-1] - weights[0], 2)

        # Compute Body Composition deltas across Health history for the modern dashboard card
        health_series = [health_map[k] for k in sorted(health_map.keys())]
        def _metric_delta(key):
            vals = [h[key] for h in health_series if h.get(key) is not None]
            return round(vals[-1] - vals[0], 1) if len(vals) >= 2 else None

        body_comp_summary = {
            'has_data': latest_health is not None,
            'latest': latest_health or {},
            'fat_delta': _metric_delta('body_fat'),
            'muscle_delta': _metric_delta('muscle_mass'),
            'visceral_delta': _metric_delta('visceral_fat'),
            'records_count': len(health_series),
        }

        eye_x_pct, eye_y_pct = _clamp_eye_pct(
            (share_cfg or {}).get('eye_x_pct'),
            (share_cfg or {}).get('eye_y_pct'),
            studio_mode
        )
        today_weight = known_weights.get(today_str)
        today_weight_source = weight_sources.get(today_str)
        dual_entries = _build_dual_synced_entries(con, username, health_map=health_map, known_weights=known_weights)
        return render_template(
            'face_studio.html',
            headername=('Body Transformation Studio' if studio_mode == 'body' else 'Face Transformation Studio'),
            studio_mode=studio_mode,
            mode_counts=mode_counts,
            entries=entries,
            dual_entries=dual_entries,
            total_photos=len(entries),
            face_streak=streak,
            today_uploaded=today_uploaded,
            today_str=today_str,
            today_weight=today_weight,
            today_weight_source=today_weight_source,
            known_weights=known_weights,
            weight_sources=weight_sources,
            body_comp_summary=body_comp_summary,
            latest_health=latest_health or {},
            weight_delta=weight_delta,
            share_cfg=share_cfg,
            eye_x_pct=eye_x_pct,
            eye_y_pct=eye_y_pct,
            has_cv2=HAS_CV2,
        )
    finally:
        if con:
            close_db_connection(con)


@face_studio_bp.route('/api_face/upload', methods=['POST'])
def api_face_upload():
    if 'username' not in session:
        return jsonify({'status': 'error', 'message': 'Unauthorized'}), 401

    username = session['username']
    studio_mode = _normalize_mode(request.form.get('studio_mode'))
    photo_date_str = (request.form.get('photo_date') or date.today().isoformat()).strip()
    try:
        photo_date = datetime.strptime(photo_date_str, '%Y-%m-%d').date()
    except ValueError:
        return jsonify({'status': 'error', 'message': 'รูปแบบวันที่ไม่ถูกต้อง'}), 400

    if photo_date > date.today():
        return jsonify({'status': 'error', 'message': 'ไม่สามารถเลือกรูปภาพล่วงหน้าเกินวันปัจจุบันได้'}), 400

    weight_raw = (request.form.get('weight_kg') or '').strip()
    weight_val = None
    if weight_raw:
        try:
            weight_val = round(float(weight_raw), 2)
            if weight_val <= 15 or weight_val > 350:
                weight_val = None
        except ValueError:
            weight_val = None

    note_text = (request.form.get('note_text') or '').strip()[:240]
    auto_align = (request.form.get('auto_align', '1') == '1')

    raw_bytes = None
    file_obj = request.files.get('photo')
    camera_b64 = request.form.get('camera_data')

    if file_obj and file_obj.filename:
        raw_bytes = file_obj.read()
    elif camera_b64 and ',' in camera_b64:
        try:
            raw_bytes = base64.b64decode(camera_b64.split(',', 1)[1])
        except Exception:
            return jsonify({'status': 'error', 'message': 'ข้อมูลภาพจากกล้องไม่ถูกต้อง'}), 400

    if not raw_bytes:
        return jsonify({'status': 'error', 'message': 'กรุณาเลือกรูปภาพหรือถ่ายเซลฟี่ก่อนบันทึก'}), 400

    if len(raw_bytes) > 20 * 1024 * 1024:
        return jsonify({'status': 'error', 'message': 'ขนาดรูปภาพต้องไม่เกิน 20 MB'}), 400

    eye_x_ratio, eye_y_ratio = 0.50, (0.17 if studio_mode == 'body' else 0.39)
    try:
        _c_tmp = get_db_connection()
        if _c_tmp:
            try:
                ensure_face_tables(_c_tmp)
                _s_row = _get_or_create_share_row(_c_tmp, username, studio_mode)
                eye_x_ratio, eye_y_ratio = _get_eye_target_ratios(_s_row, studio_mode)
            finally:
                close_db_connection(_c_tmp)
    except Exception:
        pass

    try:
        with Image.open(io.BytesIO(raw_bytes)) as _raw_pil:
            pil_img = ImageOps.exif_transpose(_raw_pil).convert('RGB')
        processed_img, aligned_flag = _align_and_crop_face(
            pil_img, 1080, 1350, do_face_detect=auto_align, studio_mode=studio_mode,
            eye_x_ratio=eye_x_ratio, eye_y_ratio=eye_y_ratio
        )
    except Exception as e:
        return jsonify({'status': 'error', 'message': f'ไม่สามารถอ่านไฟล์รูปภาพได้ ({e})'}), 400

    safe_user = ''.join(c for c in username if c.isalnum() or c in ('_', '-')) or 'member'
    user_dir = os.path.join(FACE_UPLOAD_ROOT, safe_user)
    os.makedirs(user_dir, exist_ok=True)

    fname = f"{studio_mode}_{photo_date.strftime('%Y%m%d')}_{uuid.uuid4().hex[:8]}.jpg"
    abs_path = os.path.join(user_dir, fname)
    orig_abs = abs_path.replace('.jpg', '_orig.jpg')
    orig_copy = pil_img.copy()
    if max(orig_copy.size) > 4096:
        orig_copy.thumbnail((4096, 4096), Image.Resampling.LANCZOS)
    orig_copy.save(orig_abs, format='JPEG', quality=98, subsampling=0, optimize=True)
    processed_img.save(abs_path, format='JPEG', quality=96, subsampling=0, optimize=True)
    rel_path = f"static/uploads/face_daily/{safe_user}/{fname}"

    con = None
    try:
        con = get_db_connection()
        ensure_face_tables(con)
        health_map_up, _ = _get_health_metrics_by_date(con, username, session.get('fname'))
        h_today_w = (health_map_up.get(photo_date.isoformat()) or {}).get('weight')
        if h_today_w is not None:
            # Always prioritize Health weight when present on this date
            weight_val = h_today_w
        elif weight_val is None:
            known_w, _ = _get_known_weights_by_date(con, username, session.get('fname'), health_map=health_map_up)
            weight_val = known_w.get(photo_date.isoformat())
        with con.cursor() as cur:
            cur.execute(
                "SELECT id, image_path FROM tb_face_daily WHERE LOWER(mem_user) = LOWER(%s) AND studio_mode = %s AND photo_date = %s",
                (username, studio_mode, photo_date)
            )
            existing = cur.fetchone()
            old_rel_to_remove = None
            if existing:
                old_rel = existing.get('image_path') or ''
                cur.execute("""
                    UPDATE tb_face_daily
                    SET image_path = %s, weight_kg = %s, note_text = %s, auto_aligned = %s, created_at = NOW()
                    WHERE id = %s
                """, (rel_path, weight_val, note_text, aligned_flag, existing['id']))
                entry_id = existing['id']
                if old_rel and old_rel != rel_path:
                    old_rel_to_remove = old_rel
            else:
                cur.execute("""
                    INSERT INTO tb_face_daily (mem_user, studio_mode, photo_date, image_path, weight_kg, note_text, auto_aligned)
                    VALUES (%s, %s, %s, %s, %s, %s, %s)
                """, (username, studio_mode, photo_date, rel_path, weight_val, note_text, aligned_flag))
                entry_id = cur.lastrowid

            # Auto-fill weight into sibling mode (Face <-> Body) on the same date if it was empty
            if weight_val is not None:
                cur.execute("""
                    UPDATE tb_face_daily
                    SET weight_kg = %s
                    WHERE LOWER(mem_user) = LOWER(%s) AND photo_date = %s AND weight_kg IS NULL
                """, (weight_val, username, photo_date))
        con.commit()
        if old_rel_to_remove:
            _remove_face_image_pair(old_rel_to_remove)
        mode_msg = 'บันทึกรูปหุ่นประจำวันเรียบร้อยแล้ว' if studio_mode == 'body' else 'บันทึกรูปใบหน้าประจำวันเรียบร้อยแล้ว'
        return jsonify({
            'status': 'success',
            'message': mode_msg + (' (จัดแนวและครอปอัตโนมัติ)' if aligned_flag else ''),
            'entry': {
                'id': entry_id,
                'photo_date': photo_date.isoformat(),
                'image_url': _versioned_image_url(rel_path),
                'weight_kg': weight_val,
                'note_text': note_text,
                'auto_aligned': aligned_flag,
            }
        })
    finally:
        if con:
            close_db_connection(con)


@face_studio_bp.route('/api_face/delete/<int:photo_id>', methods=['POST'])
def api_face_delete(photo_id):
    if 'username' not in session:
        return jsonify({'status': 'error', 'message': 'Unauthorized'}), 401
    username = session['username']
    con = None
    try:
        con = get_db_connection()
        ensure_face_tables(con)
        with con.cursor() as cur:
            cur.execute(
                "SELECT id, image_path FROM tb_face_daily WHERE id = %s AND LOWER(mem_user) = LOWER(%s)",
                (photo_id, username)
            )
            row = cur.fetchone()
            if not row:
                return jsonify({'status': 'error', 'message': 'ไม่พบรูปภาพนี้'}), 404
            cur.execute("DELETE FROM tb_face_daily WHERE id = %s", (photo_id,))
        con.commit()
        _remove_face_image_pair(row.get('image_path') or '')
        return jsonify({'status': 'success'})
    finally:
        if con:
            close_db_connection(con)


@face_studio_bp.route('/api_face/edit/<int:photo_id>', methods=['POST'])
def api_face_edit(photo_id):
    if 'username' not in session:
        return jsonify({'status': 'error', 'message': 'Unauthorized'}), 401
    username = session['username']
    photo_date_str = (request.form.get('photo_date') or '').strip()
    try:
        new_date = datetime.strptime(photo_date_str, '%Y-%m-%d').date()
    except ValueError:
        return jsonify({'status': 'error', 'message': 'รูปแบบวันที่ไม่ถูกต้อง'}), 400

    if new_date > date.today():
        return jsonify({'status': 'error', 'message': 'ไม่สามารถเลือกวันที่ล่วงหน้าเกินวันปัจจุบันได้'}), 400

    weight_raw = (request.form.get('weight_kg') or '').strip()
    weight_val = None
    if weight_raw:
        try:
            weight_val = round(float(weight_raw), 2)
            if weight_val <= 15 or weight_val > 350:
                weight_val = None
        except ValueError:
            weight_val = None

    note_text = (request.form.get('note_text') or '').strip()[:240]
    auto_align = (request.form.get('auto_align', '1') == '1')
    file_obj = request.files.get('photo')

    con = None
    try:
        con = get_db_connection()
        ensure_face_tables(con)
        with con.cursor() as cur:
            cur.execute(
                "SELECT * FROM tb_face_daily WHERE id = %s AND LOWER(mem_user) = LOWER(%s)",
                (photo_id, username)
            )
            existing = cur.fetchone()
            if not existing:
                return jsonify({'status': 'error', 'message': 'ไม่พบรูปภาพนี้'}), 404

            studio_mode = _normalize_mode(existing.get('studio_mode'))
            # Prevent date collision with another entry
            cur.execute(
                "SELECT id FROM tb_face_daily WHERE LOWER(mem_user) = LOWER(%s) AND studio_mode = %s AND photo_date = %s AND id != %s",
                (username, studio_mode, new_date, photo_id)
            )
            if cur.fetchone():
                return jsonify({'status': 'error', 'message': f'มีรูปภาพในวันที่ {new_date.isoformat()} อยู่แล้ว กรุณาเลือกวันอื่น'}), 400

            rel_path = existing['image_path']
            aligned_flag = int(existing.get('auto_aligned') or 0)
            old_to_delete = None

            if file_obj and file_obj.filename:
                raw_bytes = file_obj.read()
                if len(raw_bytes) > 20 * 1024 * 1024:
                    return jsonify({'status': 'error', 'message': 'ขนาดรูปภาพต้องไม่เกิน 20 MB'}), 400
                share_row = _get_or_create_share_row(con, username, studio_mode)
                ex_r, ey_r = _get_eye_target_ratios(share_row, studio_mode)
                try:
                    with Image.open(io.BytesIO(raw_bytes)) as _raw_pil:
                        pil_img = ImageOps.exif_transpose(_raw_pil).convert('RGB')
                    processed_img, aligned_flag = _align_and_crop_face(
                        pil_img, 1080, 1350, do_face_detect=auto_align, studio_mode=studio_mode,
                        eye_x_ratio=ex_r, eye_y_ratio=ey_r
                    )
                except Exception as e:
                    return jsonify({'status': 'error', 'message': f'ไม่สามารถอ่านไฟล์รูปภาพได้ ({e})'}), 400

                safe_user = ''.join(c for c in username if c.isalnum() or c in ('_', '-')) or 'member'
                user_dir = os.path.join(FACE_UPLOAD_ROOT, safe_user)
                os.makedirs(user_dir, exist_ok=True)
                fname = f"{studio_mode}_{new_date.strftime('%Y%m%d')}_{uuid.uuid4().hex[:8]}.jpg"
                abs_path = os.path.join(user_dir, fname)
                orig_abs = abs_path.replace('.jpg', '_orig.jpg')
                orig_copy = pil_img.copy()
                if max(orig_copy.size) > 4096:
                    orig_copy.thumbnail((4096, 4096), Image.Resampling.LANCZOS)
                orig_copy.save(orig_abs, format='JPEG', quality=98, subsampling=0, optimize=True)
                processed_img.save(abs_path, format='JPEG', quality=96, subsampling=0, optimize=True)
                old_to_delete = rel_path
                rel_path = f"static/uploads/face_daily/{safe_user}/{fname}"

            cur.execute("""
                UPDATE tb_face_daily
                SET photo_date = %s, image_path = %s, weight_kg = %s, note_text = %s, auto_aligned = %s
                WHERE id = %s AND LOWER(mem_user) = LOWER(%s)
            """, (new_date, rel_path, weight_val, note_text, aligned_flag, photo_id, username))
        con.commit()

        if old_to_delete and old_to_delete != rel_path:
            _remove_face_image_pair(old_to_delete)

        return jsonify({
            'status': 'success',
            'message': 'แก้ไขข้อมูลเรียบร้อยแล้ว',
            'entry': {
                'id': photo_id,
                'photo_date': new_date.isoformat(),
                'image_url': _versioned_image_url(rel_path),
                'weight_kg': weight_val,
                'note_text': note_text,
                'auto_aligned': aligned_flag,
            }
        })
    finally:
        if con:
            close_db_connection(con)


VALID_TRANSITION_MODES = {'cinema_morph', 'motion_blur', 'optical_flow', 'whip_zoom', 'crossfade', 'cut'}
VALID_COLOR_GRADES = {'natural', 'cinema', 'warm', 'crisp', 'bw'}
VALID_DATE_RANGES = {'all', '30d', '90d', 'year'}


def _normalize_transition(val):
    v = (val or 'cinema_morph').strip().lower()
    return v if v in VALID_TRANSITION_MODES else 'cinema_morph'


def _normalize_color_grade(val):
    v = (val or 'natural').strip().lower()
    return v if v in VALID_COLOR_GRADES else 'natural'


def _apply_color_grade_rgb(rgb, grade='natural'):
    """Apply production-grade filmic color grading & subtle vignette to an RGB numpy frame."""
    g = _normalize_color_grade(grade)
    if g == 'natural' or not HAS_CV2:
        return rgb
    arr = rgb.astype(np.float32)
    h, w = arr.shape[:2]
    if g == 'cinema':
        # Teal-amber cinema S-curve + subtle edge vignette
        arr = (arr - 128.0) * 1.09 + 128.0
        arr[..., 0] = arr[..., 0] * 1.04 + 3.0
        arr[..., 1] = arr[..., 1] * 1.01
        arr[..., 2] = arr[..., 2] * 0.96 + 5.0
        yy = np.linspace(-1.0, 1.0, h, dtype=np.float32)[:, None]
        xx = np.linspace(-1.0, 1.0, w, dtype=np.float32)[None, :]
        vig = np.clip(1.0 - 0.19 * (xx * xx + yy * yy), 0.72, 1.0)[..., None]
        arr *= vig
    elif g == 'warm':
        # Golden sunlit editorial film tone
        arr = (arr - 128.0) * 1.05 + 131.0
        arr[..., 0] = arr[..., 0] * 1.07 + 4.0
        arr[..., 1] = arr[..., 1] * 1.02 + 2.0
        arr[..., 2] = arr[..., 2] * 0.91
    elif g == 'crisp':
        # High-clarity studio pop (contrast + subtle unsharp mask)
        arr = (arr - 128.0) * 1.12 + 129.0
        out_u8 = np.clip(arr, 0, 255).astype(np.uint8)
        blur = cv2.GaussianBlur(out_u8, (0, 0), sigmaX=1.4)
        return cv2.addWeighted(out_u8, 1.22, blur, -0.22, 0)
    elif g == 'bw':
        # High-contrast editorial monochrome + soft vignette
        luma = 0.299 * arr[..., 0] + 0.587 * arr[..., 1] + 0.114 * arr[..., 2]
        luma = (luma - 128.0) * 1.16 + 128.0
        yy = np.linspace(-1.0, 1.0, h, dtype=np.float32)[:, None]
        xx = np.linspace(-1.0, 1.0, w, dtype=np.float32)[None, :]
        vig = np.clip(1.0 - 0.22 * (xx * xx + yy * yy), 0.68, 1.0)
        luma = np.clip(luma * vig, 0, 255).astype(np.uint8)
        return np.stack([luma, luma, luma], axis=-1)
    return np.clip(arr, 0, 255).astype(np.uint8)


def _normalize_date_range(val):
    v = (val or 'all').strip().lower()
    return v if v in VALID_DATE_RANGES else 'all'


def _filter_rows_by_date_range(rows, date_range):
    dr = _normalize_date_range(date_range)
    if dr == 'all' or not rows:
        return rows
    today = date.today()
    if dr == '30d':
        cutoff = today - timedelta(days=30)
    elif dr == '90d':
        cutoff = today - timedelta(days=90)
    elif dr == 'year':
        cutoff = date(today.year, 1, 1)
    else:
        return rows
    filtered = []
    for r in rows:
        pd = r.get('photo_date')
        if isinstance(pd, str):
            try:
                pd = datetime.strptime(pd[:10], '%Y-%m-%d').date()
            except ValueError:
                continue
        if hasattr(pd, 'year') and pd >= cutoff:
            filtered.append(r)
    return filtered


def _apply_lab_color_match(raw_frames, l_strength=0.65, ab_strength=0.38):
    """Equalize brightness and white-balance across daily photos in LAB space to eliminate timelapse flicker."""
    if not HAS_CV2 or len(raw_frames) < 2:
        return raw_frames
    labs = []
    l_means, l_stds, a_means, b_means = [], [], [], []
    for rgb in raw_frames:
        lab = cv2.cvtColor(rgb, cv2.COLOR_RGB2LAB).astype(np.float32)
        labs.append(lab)
        l_ch, a_ch, b_ch = lab[..., 0], lab[..., 1], lab[..., 2]
        l_means.append(float(np.mean(l_ch)))
        l_stds.append(max(8.0, float(np.std(l_ch))))
        a_means.append(float(np.mean(a_ch)))
        b_means.append(float(np.mean(b_ch)))

    tgt_l_mean = float(np.median(l_means))
    tgt_l_std = float(np.median(l_stds))
    tgt_a = float(np.median(a_means))
    tgt_b = float(np.median(b_means))

    matched = []
    for idx, lab in enumerate(labs):
        out = lab.copy()
        cur_lm, cur_ls = l_means[idx], l_stds[idx]
        scale = max(0.75, min(1.32, tgt_l_std / cur_ls))
        adj_l = (out[..., 0] - cur_lm) * scale + tgt_l_mean
        out[..., 0] = np.clip(out[..., 0] * (1.0 - l_strength) + adj_l * l_strength, 0.0, 255.0)

        adj_a = out[..., 1] + (tgt_a - a_means[idx]) * ab_strength
        adj_b = out[..., 2] + (tgt_b - b_means[idx]) * ab_strength
        out[..., 1] = np.clip(adj_a, 0.0, 255.0)
        out[..., 2] = np.clip(adj_b, 0.0, 255.0)
        matched.append(cv2.cvtColor(out.astype(np.uint8), cv2.COLOR_LAB2RGB))
    return matched


def _render_end_card_rgb(
    first_raw, last_raw, first_meta, last_meta, target_w, target_h, total_days,
    show_weight=True, studio_mode='face', workout_stats=None
):
    """Render a clean, social-ready Before/After End Card matching any aspect ratio."""
    w, h = int(target_w), int(target_h)
    sc = min(w, h) / 720.0
    card = Image.new('RGBA', (w, h), (15, 23, 42, 255))
    draw = ImageDraw.Draw(card)

    # Subtle radial-like vertical gradient bands
    for band in range(0, h, max(4, h // 48)):
        ratio = band / float(max(1, h))
        r_c = int(15 + 14 * ratio)
        g_c = int(23 + 20 * ratio)
        b_c = int(42 + 34 * ratio)
        draw.rectangle([0, band, w, min(h, band + max(4, h // 48))], fill=(r_c, g_c, b_c, 255))

    logo_img, logo_mask, font_bold, font_sub, font_day = _get_watermark_assets(sc)
    try:
        font_title = ImageFont.truetype("arialbd.ttf", max(14, int(24 * sc)))
        font_stat = ImageFont.truetype("arialbd.ttf", max(12, int(19 * sc)))
        font_tag = ImageFont.truetype("arialbd.ttf", max(10, int(13 * sc)))
    except Exception:
        font_title = font_bold
        font_stat = font_day
        font_tag = font_sub

    pad = int(28 * sc)
    top_y = int(28 * sc)
    if logo_img is not None and logo_mask is not None:
        card.paste(logo_img, (pad, top_y), logo_mask)
        tx = pad + logo_img.size[0] + int(12 * sc)
    else:
        tx = pad
    title_str = "BODY TRANSFORMATION" if studio_mode == 'body' else "FACE TRANSFORMATION"
    draw.text((tx, top_y + int(1 * sc)), title_str, fill=(255, 255, 255, 250), font=font_title)
    draw.text((tx, top_y + int(28 * sc)), "DREAM TEAM 2027  |  BEFORE & AFTER", fill=(147, 197, 253, 235), font=font_sub)

    # Side-by-side Before / After photo frames
    gap = int(16 * sc)
    grid_top = top_y + int(68 * sc)
    footer_h = int(102 * sc)
    avail_h = max(120, h - grid_top - footer_h - pad)
    box_w = max(80, (w - pad * 2 - gap) // 2)
    # Keep photo boxes well proportioned inside tall 9:16 or wide 16:9
    box_h = min(avail_h, int(box_w * 1.32))
    grid_y = grid_top + max(0, (avail_h - box_h) // 2)
    rad = int(20 * sc)

    mask_round = Image.new('L', (box_w, box_h), 0)
    ImageDraw.Draw(mask_round).rounded_rectangle([0, 0, box_w, box_h], radius=rad, fill=255)

    def _paste_side(raw_arr, x_pos, tag_txt, date_txt, accent_rgba):
        pil_side = ImageOps.fit(Image.fromarray(raw_arr), (box_w, box_h), method=Image.Resampling.LANCZOS)
        card.paste(pil_side, (x_pos, grid_y), mask_round)
        draw.rounded_rectangle([x_pos, grid_y, x_pos + box_w, grid_y + box_h], radius=rad, outline=accent_rgba, width=max(2, int(2.5 * sc)))
        # Top pill tag
        tw_box = int(96 * sc)
        th_box = int(28 * sc)
        draw.rounded_rectangle([x_pos + int(12 * sc), grid_y + int(12 * sc), x_pos + int(12 * sc) + tw_box, grid_y + int(12 * sc) + th_box], radius=th_box // 2, fill=(15, 23, 42, 200))
        draw.text((x_pos + int(22 * sc), grid_y + int(18 * sc)), tag_txt, fill=(255, 255, 255, 245), font=font_tag)
        # Bottom date strip
        dh_strip = int(34 * sc)
        draw.rounded_rectangle([x_pos + int(10 * sc), grid_y + box_h - dh_strip - int(10 * sc), x_pos + box_w - int(10 * sc), grid_y + box_h - int(10 * sc)], radius=dh_strip // 2, fill=(15, 23, 42, 195))
        draw.text((x_pos + int(22 * sc), grid_y + box_h - dh_strip - int(2 * sc)), date_txt, fill=(226, 232, 240, 245), font=font_tag)

    _paste_side(first_raw, pad, "BEFORE", f"DAY 1  |  {first_meta[1]}", (148, 163, 184, 150))
    _paste_side(last_raw, pad + box_w + gap, "AFTER", f"DAY {total_days}  |  {last_meta[1]}", (56, 189, 248, 220))

    # Bottom summary pill
    stat_y = h - footer_h + int(8 * sc)
    stat_h = int(68 * sc)
    draw.rounded_rectangle(
        [pad, stat_y, w - pad, stat_y + stat_h],
        radius=int(20 * sc),
        fill=(30, 41, 59, 225),
        outline=(96, 165, 250, 120),
        width=max(1, int(1.5 * sc))
    )
    line1 = f"{total_days} DAYS JOURNEY   ({first_meta[1]}  ->  {last_meta[1]})"
    if workout_stats and workout_stats.get('count', 0) > 0:
        line1 = f"{total_days} DAYS   |   {workout_stats['count']} WORKOUTS ({workout_stats['hours']} HRS)"
    w_first, w_last = first_meta[2], last_meta[2]
    bf_first = first_meta[3] if len(first_meta) > 3 else None
    bf_last = last_meta[3] if len(last_meta) > 3 else None
    if show_weight and w_first is not None and w_last is not None:
        diff = w_last - w_first
        sign = "+" if diff > 0 else ""
        line2 = f"WEIGHT: {w_first:.1f} -> {w_last:.1f} kg ({sign}{diff:.1f})"
        if bf_first is not None and bf_last is not None:
            bf_diff = bf_last - bf_first
            bf_sign = "+" if bf_diff > 0 else ""
            line2 += f"   |   FAT: {bf_first:.1f}% -> {bf_last:.1f}% ({bf_sign}{bf_diff:.1f}%)"
    elif show_weight and bf_first is not None and bf_last is not None:
        bf_diff = bf_last - bf_first
        bf_sign = "+" if bf_diff > 0 else ""
        line2 = f"BODY FAT: {bf_first:.1f}%  ->  {bf_last:.1f}%  ({bf_sign}{bf_diff:.1f}%)"
    else:
        line2 = "CONSISTENCY BUILDS RESULTS  |  DREAM TEAM STUDIO"

    draw.text((pad + int(20 * sc), stat_y + int(12 * sc)), line1, fill=(255, 255, 255, 250), font=font_stat)
    draw.text((pad + int(20 * sc), stat_y + int(39 * sc)), line2, fill=(125, 211, 252, 240), font=font_tag)

    return np.array(card.convert('RGB'), dtype=np.uint8)


def _apply_micro_zoom_rgb(img_rgb, zoom_factor):
    """Subtle center zoom (e.g. 1.0 -> 1.022) for silky cinematic motion transitions."""
    if zoom_factor <= 1.0005:
        return img_rgb
    h, w = img_rgb.shape[:2]
    nw = max(2, int(round(w / zoom_factor)))
    nh = max(2, int(round(h / zoom_factor)))
    x0 = (w - nw) // 2
    y0 = (h - nh) // 2
    crop = img_rgb[y0:y0 + nh, x0:x0 + nw]
    return cv2.resize(crop, (w, h), interpolation=cv2.INTER_LINEAR)


def _compute_optical_flow_pair(img_a, img_b):
    """Compute bidirectional Farneback optical flow at downscaled resolution for fast Full-HD morphing."""
    h, w = img_a.shape[:2]
    scale = min(1.0, 320.0 / float(max(w, 1)))
    sw = max(64, int(round(w * scale)))
    sh = max(64, int(round(h * scale)))
    g_a = cv2.cvtColor(cv2.resize(img_a, (sw, sh), interpolation=cv2.INTER_AREA), cv2.COLOR_RGB2GRAY)
    g_b = cv2.cvtColor(cv2.resize(img_b, (sw, sh), interpolation=cv2.INTER_AREA), cv2.COLOR_RGB2GRAY)
    flow_ab_s = cv2.calcOpticalFlowFarneback(g_a, g_b, None, 0.5, 3, 15, 3, 5, 1.2, 0)
    flow_ba_s = cv2.calcOpticalFlowFarneback(g_b, g_a, None, 0.5, 3, 15, 3, 5, 1.2, 0)
    inv_sx = float(w) / float(sw)
    inv_sy = float(h) / float(sh)
    flow_ab = cv2.resize(flow_ab_s, (w, h), interpolation=cv2.INTER_LINEAR)
    flow_ba = cv2.resize(flow_ba_s, (w, h), interpolation=cv2.INTER_LINEAR)
    flow_ab[..., 0] *= inv_sx
    flow_ab[..., 1] *= inv_sy
    flow_ba[..., 0] *= inv_sx
    flow_ba[..., 1] *= inv_sy
    return flow_ab, flow_ba


def _warp_flow_blend_rgb(img_a, img_b, flow_ab, flow_ba, alpha, grid_x, grid_y):
    """Bidirectional optical-flow morph between img_a and img_b at interpolation factor alpha in (0, 1)."""
    map_ax = (grid_x - alpha * flow_ab[..., 0]).astype(np.float32)
    map_ay = (grid_y - alpha * flow_ab[..., 1]).astype(np.float32)
    map_bx = (grid_x - (1.0 - alpha) * flow_ba[..., 0]).astype(np.float32)
    map_by = (grid_y - (1.0 - alpha) * flow_ba[..., 1]).astype(np.float32)
    warp_a = cv2.remap(img_a, map_ax, map_ay, interpolation=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT_101)
    warp_b = cv2.remap(img_b, map_bx, map_by, interpolation=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT_101)
    return cv2.addWeighted(warp_a, 1.0 - alpha, warp_b, alpha, 0)


BEAT_SYNC_MS = {
    'upbeat': 242,  # 124 BPM half-beat
    'chill': 333,   # 90 BPM half-beat
    'epic': 278,    # 108 BPM half-beat
}


def _render_timelapse_mp4_for_user(
    con, username, frame_ms=120, studio_mode='face', aspect_ratio='4:5',
    transition_mode='cinema_morph', color_match=True, show_weight=True,
    date_range='all', bgm_style='none', end_card=True, overlay_cfg=None,
    speed_ramp=False, beat_sync=False, exclude_ids=None, dual_mode=False,
    photo_scale_mode='standard', photo_zoom=1.0, color_grade='natural', ken_burns=True
):
    """Build watermarked MP4 timelapse video from user's daily face/body (or Dual split-screen) photos."""
    if not HAS_CV2:
        return None, 'เซิร์ฟเวอร์ไม่มีโมดูล OpenCV กรุณาใช้ปุ่ม Export WebM บนเบราว์เซอร์'

    transition_mode = _normalize_transition(transition_mode)
    color_grade = _normalize_color_grade(color_grade)
    ken_burns = bool(ken_burns)
    date_range = _normalize_date_range(date_range)
    bgm_style = normalize_bgm_style(bgm_style)
    color_match = bool(color_match)
    show_weight = bool(show_weight)
    end_card = bool(end_card)
    speed_ramp = bool(speed_ramp)
    beat_sync = bool(beat_sync) and (bgm_style != 'none')
    dual_mode = bool(dual_mode) or (str(studio_mode or '').strip().lower() == 'dual')
    scale_mode = str(photo_scale_mode or 'standard').strip().lower()
    if scale_mode not in ('original', 'wide', 'standard', 'close'):
        scale_mode = 'standard'
    try:
        zoom_val_cfg = max(0.65, min(1.65, float(photo_zoom or 1.0)))
    except (TypeError, ValueError):
        zoom_val_cfg = 1.0
    if scale_mode == 'wide' and abs(zoom_val_cfg - 1.0) < 0.01:
        zoom_val_cfg = 0.78
    elif scale_mode == 'close' and abs(zoom_val_cfg - 1.0) < 0.01:
        zoom_val_cfg = 1.25
    if beat_sync and bgm_style in BEAT_SYNC_MS:
        frame_ms = BEAT_SYNC_MS[bgm_style]
    ov_cfg = _normalize_overlay_cfg(overlay_cfg, fallback_show_weight=show_weight)
    excluded_set = set()
    if isinstance(exclude_ids, (list, tuple, set)):
        for eid in exclude_ids:
            try:
                excluded_set.add(int(eid))
            except (TypeError, ValueError):
                pass

    health_map, _ = _get_health_metrics_by_date(con, username)
    known_weights, _ = _get_known_weights_by_date(con, username, health_map=health_map)

    os.makedirs(FACE_EXPORT_ROOT, exist_ok=True)
    safe_user = ''.join(c for c in username if c.isalnum() or c in ('_', '-')) or 'member'
    aspect_key = _normalize_aspect(aspect_ratio)
    target_w, target_h = ASPECT_PRESETS[aspect_key]
    ratio_tag = aspect_key.replace(':', 'x')
    out_mode_tag = 'dual' if dual_mode else studio_mode
    out_name = f"dreamteam_{out_mode_tag}_{ratio_tag}_{safe_user}_{uuid.uuid4().hex[:8]}.mp4"
    out_abs = os.path.join(FACE_EXPORT_ROOT, out_name)
    out_rel = f"static/uploads/face_exports/{out_name}"

    fps = 30
    total_per_photo = max(6, int(round((max(120, min(1500, int(frame_ms))) / 1000.0) * fps)))
    if transition_mode == 'cut':
        fade_frames = 0
        hold_frames = total_per_photo
    else:
        fade_frames = max(4, int(round(total_per_photo * 0.80)))
        hold_frames = max(2, total_per_photo - fade_frames)

    raw_frames = []
    frame_meta = []

    if dual_mode:
        dual_rows = _build_dual_synced_entries(con, username, health_map=health_map, known_weights=known_weights)
        dual_rows = _filter_rows_by_date_range(dual_rows, date_range)
        dual_rows = [r for r in dual_rows if r['id'] not in excluded_set and r['face_id'] not in excluded_set and r['body_id'] not in excluded_set]
        if not dual_rows:
            return None, 'โหมด Dual ต้องมีรูปทั้ง Face และ Body อย่างน้อยอย่างละ 1 รูป'
        half_w = target_w // 2
        right_w = target_w - half_w
        f_share = _get_or_create_share_row(con, username, 'face')
        b_share = _get_or_create_share_row(con, username, 'body')
        f_ex, f_ey = _get_eye_target_ratios(f_share, 'face')
        b_ex, b_ey = _get_eye_target_ratios(b_share, 'body')
        for idx, dr in enumerate(dual_rows, start=1):
            f_abs = os.path.join(PROJECT_ROOT, str(dr['face_path']).lstrip('/').replace('/', os.sep))
            b_abs = os.path.join(PROJECT_ROOT, str(dr['body_path']).lstrip('/').replace('/', os.sep))
            if not os.path.exists(f_abs) or not os.path.exists(b_abs):
                continue
            try:
                f_orig = f_abs.replace('.jpg', '_orig.jpg')
                b_orig = b_abs.replace('.jpg', '_orig.jpg')
                with Image.open(f_orig if os.path.exists(f_orig) else f_abs) as _fi:
                    if scale_mode == 'original':
                        f_pil = _render_original_contain_pil(_fi.copy(), half_w, target_h)
                    else:
                        f_pil, _ = _align_and_crop_face(_fi.copy(), half_w, target_h, do_face_detect=(dr['face_aligned'] > 0), studio_mode='face', eye_x_ratio=f_ex, eye_y_ratio=f_ey, zoom_scale=zoom_val_cfg)
                with Image.open(b_orig if os.path.exists(b_orig) else b_abs) as _bi:
                    if scale_mode == 'original':
                        b_pil = _render_original_contain_pil(_bi.copy(), right_w, target_h)
                    else:
                        b_pil, _ = _align_and_crop_face(_bi.copy(), right_w, target_h, do_face_detect=(dr['body_aligned'] > 0), studio_mode='body', eye_x_ratio=b_ex, eye_y_ratio=b_ey, zoom_scale=zoom_val_cfg)
                comp = _compose_dual_frame_pil(f_pil, b_pil, target_w, target_h)
                raw_frames.append(np.array(comp, dtype=np.uint8))
                frame_meta.append((idx, dr['photo_date'], dr['weight_kg'], dr['body_fat'], dr['muscle_mass']))
            except Exception:
                continue
    else:
        with con.cursor() as cur:
            cur.execute("""
                SELECT id, photo_date, image_path, weight_kg, auto_aligned
                FROM tb_face_daily
                WHERE LOWER(mem_user) = LOWER(%s) AND studio_mode = %s
                ORDER BY photo_date ASC, id ASC
            """, (username, studio_mode))
            rows = cur.fetchall() or []

        rows = _filter_rows_by_date_range(rows, date_range)
        if excluded_set:
            rows = [r for r in rows if int(r.get('id') or 0) not in excluded_set]
        if not rows:
            return None, 'ไม่พบรูปภาพที่ใช้งานได้ในช่วงเวลาที่เลือก กรุณาตรวจสอบการซ่อนรูปหรือช่วงเวลา'

        share_row = _get_or_create_share_row(con, username, studio_mode)
        ex_r, ey_r = _get_eye_target_ratios(share_row, studio_mode)
        for idx, r in enumerate(rows, start=1):
            img_abs = os.path.join(PROJECT_ROOT, str(r['image_path']).lstrip('/').replace('/', os.sep))
            orig_abs = img_abs.replace('.jpg', '_orig.jpg')
            if not os.path.exists(img_abs):
                continue
            try:
                if scale_mode == 'original':
                    src_for_orig = orig_abs if os.path.exists(orig_abs) else img_abs
                    with Image.open(src_for_orig) as _im:
                        pil_im = _render_original_contain_pil(_im.copy(), target_w, target_h)
                elif os.path.exists(orig_abs):
                    with Image.open(orig_abs) as _im:
                        pil_im, _ = _align_and_crop_face(
                            _im.copy(), target_w, target_h,
                            do_face_detect=(int(r.get('auto_aligned') or 0) > 0),
                            studio_mode=studio_mode,
                            eye_x_ratio=ex_r, eye_y_ratio=ey_r,
                            zoom_scale=zoom_val_cfg
                        )
                else:
                    with Image.open(img_abs) as _im:
                        pil_im = _im.convert('RGB')
                    if pil_im.size != (target_w, target_h):
                        pil_im = ImageOps.fit(pil_im, (target_w, target_h), method=Image.Resampling.LANCZOS, centering=(ex_r, ey_r))
                d_lbl = r['photo_date'].isoformat() if hasattr(r['photo_date'], 'isoformat') else str(r['photo_date'])
                if pil_im.size != (target_w, target_h):
                    pil_im = ImageOps.fit(pil_im, (target_w, target_h), method=Image.Resampling.LANCZOS, centering=(ex_r, ey_r))
                h_day = health_map.get(d_lbl) or {}
                if h_day.get('weight') is not None:
                    w_val = h_day['weight']
                elif r.get('weight_kg') is not None:
                    w_val = round(float(r['weight_kg']), 2)
                else:
                    w_val = known_weights.get(d_lbl)
                bf_val = h_day.get('body_fat')
                mus_val = h_day.get('muscle_mass')
                raw_frames.append(np.array(pil_im, dtype=np.uint8))
                frame_meta.append((idx, d_lbl, w_val, bf_val, mus_val))
            except Exception:
                continue

    if not raw_frames:
        return None, 'ไม่พบไฟล์รูปภาพที่ใช้งานได้'

    # Auto Color & Brightness Match across all daily frames to eliminate flicker
    if color_match and len(raw_frames) >= 2:
        try:
            raw_frames = _apply_lab_color_match(raw_frames)
        except Exception:
            pass

    # Apply chosen filmic Color Grade LUT (WYSIWYG with live Cinema Canvas)
    if color_grade != 'natural':
        try:
            raw_frames = [_apply_color_grade_rgb(f, color_grade) for f in raw_frames]
        except Exception:
            pass

    total_valid = len(raw_frames)
    # Optional continuous Ken Burns progressive micro-zoom across the sequence
    if ken_burns and total_valid >= 2:
        try:
            kb_frames = []
            for idx_kb, f_kb in enumerate(raw_frames):
                prog = idx_kb / float(max(1, total_valid - 1))
                ease_p = prog * prog * (3.0 - 2.0 * prog)
                kb_frames.append(_apply_micro_zoom_rgb(f_kb, 1.0 + 0.036 * ease_p))
            raw_frames = kb_frames
        except Exception:
            pass
    metric_idx_map = {'weight': 2, 'body_fat': 3, 'muscle_mass': 4}
    m_col = metric_idx_map.get(ov_cfg['chart_metric'], 2)
    chart_series = [fm[m_col] for fm in frame_meta]

    stamped_rgb = []
    for i, raw_arr in enumerate(raw_frames):
        _, d_lbl, w_val, bf_val, mus_val = frame_meta[i]
        stamped = _stamp_dreamteam_watermark(
            Image.fromarray(raw_arr),
            day_idx=i + 1, total_days=total_valid,
            date_label=d_lbl, weight_kg=w_val, body_fat=bf_val, muscle_mass=mus_val,
            studio_mode=out_mode_tag, overlay_cfg=ov_cfg,
            chart_series=chart_series, progress_idx=float(i)
        )
        stamped_rgb.append(np.array(stamped, dtype=np.uint8))

    end_card_rgb = None
    end_fade_frames = 10
    end_hold_frames = int(fps * 2.0)
    if end_card and total_valid >= 2:
        try:
            wo_stats = _get_workout_stats_between(con, username, frame_meta[0][1], frame_meta[-1][1])
            end_card_rgb = _render_end_card_rgb(
                raw_frames[0], raw_frames[-1],
                frame_meta[0], frame_meta[-1],
                target_w, target_h, total_valid,
                show_weight=ov_cfg['show_weight'], studio_mode=out_mode_tag,
                workout_stats=wo_stats
            )
        except Exception:
            end_card_rgb = None

    def _hold_for_index(idx_i):
        if not speed_ramp or total_valid < 3:
            return hold_frames
        if idx_i == 0 or idx_i == total_valid - 1:
            return max(hold_frames + 4, int(round(total_per_photo * 2.1)))
        if idx_i == 1 or idx_i == total_valid - 2:
            return max(hold_frames + 1, int(round(total_per_photo * 0.75)))
        return hold_frames

    # Estimate total clip duration for BGM synthesizer
    est_frames = sum(_hold_for_index(i) for i in range(total_valid)) + max(0, total_valid - 1) * fade_frames + fps
    if end_card_rgb is not None:
        est_frames += end_fade_frames + end_hold_frames
    est_duration_sec = max(3.0, est_frames / float(fps))

    grid_x, grid_y = (None, None)
    if transition_mode == 'optical_flow' and total_valid > 1:
        grid_x, grid_y = np.meshgrid(
            np.arange(target_w, dtype=np.float32),
            np.arange(target_h, dtype=np.float32)
        )

    def _iter_video_rgb_frames():
        for i, frm_stamped in enumerate(stamped_rgb):
            for _ in range(_hold_for_index(i)):
                yield frm_stamped
            if fade_frames > 0 and i + 1 < total_valid:
                raw_a = raw_frames[i]
                raw_b = raw_frames[i + 1]
                prev_raw = raw_frames[i - 1] if i > 0 else None
                flow_ab, flow_ba = (None, None)
                if transition_mode == 'optical_flow':
                    try:
                        flow_ab, flow_ba = _compute_optical_flow_pair(raw_a, raw_b)
                    except Exception:
                        flow_ab, flow_ba = (None, None)

                for step in range(1, fade_frames + 1):
                    t = step / float(fade_frames + 1)
                    alpha = t * t * t * (t * (t * 6.0 - 15.0) + 10.0)
                    bell = math.sin(math.pi * alpha)

                    if transition_mode == 'optical_flow' and flow_ab is not None:
                        blended = _warp_flow_blend_rgb(raw_a, raw_b, flow_ab, flow_ba, alpha, grid_x, grid_y)
                        if bell > 0.12:
                            sigma = 1.6 * bell
                            blended = cv2.GaussianBlur(blended, (0, 0), sigmaX=sigma, sigmaY=sigma)
                    elif transition_mode == 'cinema_morph':
                        # Silky directional push-pull dissolve + soft cinema bloom
                        za = _apply_micro_zoom_rgb(raw_a, 1.0 + 0.020 * alpha)
                        zb = _apply_micro_zoom_rgb(raw_b, 1.0 + 0.016 * (1.0 - alpha))
                        blended = cv2.addWeighted(za, 1.0 - alpha, zb, alpha, 0)
                        if bell > 0.08:
                            sigma = max(0.3, 1.9 * bell)
                            blended = cv2.GaussianBlur(blended, (0, 0), sigmaX=sigma, sigmaY=sigma)
                    elif transition_mode == 'whip_zoom':
                        # Viral TikTok/Reels Whip-Zoom punch-in/punch-out transition
                        if alpha < 0.5:
                            p_in = alpha * 2.0
                            z_in = 1.0 + 0.095 * (p_in * p_in)
                            blended = _apply_micro_zoom_rgb(raw_a, z_in)
                        else:
                            p_out = (1.0 - alpha) * 2.0
                            z_out = 1.0 + 0.095 * (p_out * p_out)
                            blended = _apply_micro_zoom_rgb(raw_b, z_out)
                        if bell > 0.15:
                            sigma = max(0.5, 5.2 * bell)
                            blended = cv2.GaussianBlur(blended, (0, 0), sigmaX=sigma, sigmaY=sigma * 0.65)
                    elif transition_mode == 'motion_blur':
                        zoom_val = 1.0 + 0.022 * bell
                        za = _apply_micro_zoom_rgb(raw_a, zoom_val)
                        zb = _apply_micro_zoom_rgb(raw_b, zoom_val)
                        blended = cv2.addWeighted(za, 1.0 - alpha, zb, alpha, 0)
                        if prev_raw is not None and alpha < 0.45:
                            trail_w = 0.14 * (1.0 - alpha / 0.45)
                            blended = cv2.addWeighted(blended, 1.0 - trail_w, prev_raw, trail_w, 0)
                        sigma = max(0.3, 4.2 * bell)
                        blended = cv2.GaussianBlur(blended, (0, 0), sigmaX=sigma, sigmaY=sigma * 0.75)
                    else:
                        blended = cv2.addWeighted(raw_a, 1.0 - alpha, raw_b, alpha, 0)

                    m_pos = i + 1 if alpha >= 0.5 else i
                    _, m_date, m_weight, m_bf, m_mus = frame_meta[m_pos]
                    stamped_step = _stamp_dreamteam_watermark(
                        Image.fromarray(blended),
                        day_idx=m_pos + 1, total_days=total_valid,
                        date_label=m_date,
                        weight_kg=m_weight,
                        body_fat=m_bf,
                        muscle_mass=m_mus,
                        studio_mode=out_mode_tag,
                        overlay_cfg=ov_cfg,
                        chart_series=chart_series,
                        progress_idx=float(i) + float(alpha)
                    )
                    yield np.array(stamped_step, dtype=np.uint8)

        last_stamped = stamped_rgb[-1]
        for _ in range(int(fps * (0.7 if end_card_rgb is not None else 1.0))):
            yield last_stamped

        if end_card_rgb is not None:
            for step in range(1, end_fade_frames + 1):
                t = step / float(end_fade_frames + 1)
                alpha = t * t * (3.0 - 2.0 * t)
                yield cv2.addWeighted(last_stamped, 1.0 - alpha, end_card_rgb, alpha, 0)
            for _ in range(end_hold_frames):
                yield end_card_rgb

    ffmpeg_bin = shutil.which('ffmpeg')
    if ffmpeg_bin:
        import tempfile
        stderr_tmp = tempfile.TemporaryFile()
        bgm_wav = None
        if bgm_style != 'none':
            try:
                bgm_cache = os.path.join(FACE_EXPORT_ROOT, '_bgm_cache')
                bgm_wav = get_or_create_bgm_wav(bgm_cache, bgm_style, est_duration_sec)
            except Exception:
                bgm_wav = None

        cmd = [
            ffmpeg_bin, '-y', '-loglevel', 'warning',
            '-f', 'rawvideo',
            '-vcodec', 'rawvideo',
            '-pix_fmt', 'rgb24',
            '-s', f'{target_w}x{target_h}',
            '-r', str(fps),
            '-i', '-',
        ]
        if bgm_wav and os.path.exists(bgm_wav):
            cmd.extend(['-i', bgm_wav, '-map', '0:v:0', '-map', '1:a:0'])
        cmd.extend([
            '-c:v', 'libx264',
            '-preset', 'medium',
            '-crf', '17',
            '-pix_fmt', 'yuv420p',
        ])
        if bgm_wav and os.path.exists(bgm_wav):
            cmd.extend(['-c:a', 'aac', '-b:a', '128k', '-shortest'])
        cmd.extend(['-movflags', '+faststart', out_abs])

        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=stderr_tmp
        )
        try:
            for out_frm in _iter_video_rgb_frames():
                proc.stdin.write(out_frm.tobytes())
            proc.stdin.close()
            proc.wait(timeout=120)
        except Exception as exc:
            try:
                proc.kill()
            except Exception:
                pass
            stderr_tmp.close()
            return None, f'ไม่สามารถสร้างวิดีโอความละเอียดสูงได้ ({exc})'

        stderr_tmp.seek(0)
        err_msg = stderr_tmp.read().decode('utf-8', errors='ignore')[-200:]
        stderr_tmp.close()
        if proc.returncode != 0 or not os.path.exists(out_abs) or os.path.getsize(out_abs) < 500:
            return None, f'FFmpeg export failed: {err_msg}'
    else:
        fourcc = cv2.VideoWriter_fourcc(*'mp4v')
        writer = cv2.VideoWriter(out_abs, fourcc, fps, (target_w, target_h))
        if writer is None or not writer.isOpened():
            return None, 'ไม่สามารถเริ่มระบบเข้ารหัสวิดีโอ MP4 ได้'
        try:
            for out_frm in _iter_video_rgb_frames():
                writer.write(cv2.cvtColor(out_frm, cv2.COLOR_RGB2BGR))
        finally:
            writer.release()

    with con.cursor() as cur:
        cur.execute("SELECT exported_video_path FROM tb_face_share WHERE LOWER(mem_user) = LOWER(%s) AND studio_mode = %s", (username, studio_mode))
        prev = cur.fetchone()
        old_vid = (prev or {}).get('exported_video_path') or ''
        cur.execute("""
            UPDATE tb_face_share
            SET exported_video_path = %s, frame_ms = %s
            WHERE LOWER(mem_user) = LOWER(%s) AND studio_mode = %s
        """, (out_rel, int(frame_ms), username, studio_mode))
    con.commit()

    if old_vid and old_vid.startswith('static/uploads/face_exports/') and old_vid != out_rel:
        in_active_story = False
        try:
            with con.cursor() as cur:
                cur.execute(
                    "SELECT 1 FROM tb_stories WHERE media_path = %s AND expires_at > NOW() LIMIT 1",
                    (old_vid,)
                )
                in_active_story = cur.fetchone() is not None
        except Exception:
            in_active_story = True
        if not in_active_story:
            old_abs = os.path.join(PROJECT_ROOT, old_vid.replace('/', os.sep))
            if os.path.exists(old_abs):
                try:
                    os.remove(old_abs)
                except OSError:
                    pass

    return '/' + out_rel, None


@face_studio_bp.route('/api_face/realign_all', methods=['POST'])
def api_face_realign_all():
    """Re-run Affine Eye/Head-Lock stabilization on all existing daily photos for this user & mode."""
    if 'username' not in session:
        return jsonify({'status': 'error', 'message': 'Unauthorized'}), 401
    username = session['username']
    data = request.get_json(silent=True) or {}
    studio_mode = _normalize_mode(data.get('studio_mode'))
    con = None
    try:
        con = get_db_connection()
        ensure_face_tables(con)
        share_row = _get_or_create_share_row(con, username, studio_mode)
        if 'eye_x_pct' in data or 'eye_y_pct' in data:
            eye_x_pct, eye_y_pct = _clamp_eye_pct(
                data.get('eye_x_pct', share_row.get('eye_x_pct')),
                data.get('eye_y_pct', share_row.get('eye_y_pct')),
                studio_mode
            )
            with con.cursor() as cur:
                cur.execute(
                    "UPDATE tb_face_share SET eye_x_pct = %s, eye_y_pct = %s WHERE LOWER(mem_user) = LOWER(%s) AND studio_mode = %s",
                    (eye_x_pct, eye_y_pct, username, studio_mode)
                )
            con.commit()
        else:
            eye_x_pct, eye_y_pct = _clamp_eye_pct(share_row.get('eye_x_pct'), share_row.get('eye_y_pct'), studio_mode)
        ex_r, ey_r = eye_x_pct / 100.0, eye_y_pct / 100.0

        with con.cursor() as cur:
            cur.execute("SELECT id, image_path FROM tb_face_daily WHERE LOWER(mem_user) = LOWER(%s) AND studio_mode = %s", (username, studio_mode))
            rows = cur.fetchall() or []

            eye_locked_count = 0
            face_locked_count = 0
            for r in rows:
                img_abs = os.path.join(PROJECT_ROOT, str(r['image_path']).lstrip('/').replace('/', os.sep))
                if not os.path.exists(img_abs):
                    continue
                try:
                    src_abs = img_abs.replace('.jpg', '_orig.jpg') if os.path.exists(img_abs.replace('.jpg', '_orig.jpg')) else img_abs
                    with Image.open(src_abs) as _im:
                        pil_im = _im.copy()
                    aligned_im, flag = _align_and_crop_face(
                        pil_im, 1080, 1350, do_face_detect=True, studio_mode=studio_mode,
                        eye_x_ratio=ex_r, eye_y_ratio=ey_r
                    )
                    if flag > 0:
                        aligned_im.save(img_abs, format='JPEG', quality=96, subsampling=0, optimize=True)
                        cur.execute("UPDATE tb_face_daily SET auto_aligned = %s WHERE id = %s", (flag, r['id']))
                        if flag == 2:
                            eye_locked_count += 1
                        else:
                            face_locked_count += 1
                except Exception:
                    continue
        con.commit()
        return jsonify({
            'status': 'success',
            'eye_locked': eye_locked_count,
            'face_locked': face_locked_count,
            'eye_x_pct': eye_x_pct,
            'eye_y_pct': eye_y_pct,
            'message': f'ล็อกตำแหน่งดวงตาที่ ({eye_x_pct:.0f}%, {eye_y_pct:.0f}%) เรียบร้อย ({eye_locked_count} ภาพ Eye-Lock, {face_locked_count} ภาพ Face-Lock)'
        })
    finally:
        if con:
            close_db_connection(con)


@face_studio_bp.route('/api_face/export_mp4', methods=['POST'])
def api_face_export_mp4():
    if 'username' not in session:
        return jsonify({'status': 'error', 'message': 'Unauthorized'}), 401
    username = session['username']
    data = request.get_json(silent=True) or {}
    try:
        frame_ms = int(data.get('frame_ms') or 120)
    except (TypeError, ValueError):
        frame_ms = 120
    studio_mode = _normalize_mode(data.get('studio_mode'))
    aspect_ratio = _normalize_aspect(data.get('aspect_ratio'))
    transition_mode = _normalize_transition(data.get('transition_mode'))
    color_match = bool(data.get('color_match', True))
    show_weight = bool(data.get('show_weight', True))
    date_range = _normalize_date_range(data.get('date_range'))
    bgm_style = normalize_bgm_style(data.get('bgm_style'))
    end_card = bool(data.get('end_card', True))
    speed_ramp = bool(data.get('speed_ramp', False))
    beat_sync = bool(data.get('beat_sync', False))
    dual_mode = bool(data.get('dual_mode', False))
    color_grade = _normalize_color_grade(data.get('color_grade'))
    ken_burns = bool(data.get('ken_burns', True))
    photo_scale_mode = str(data.get('photo_scale_mode') or 'standard').strip().lower()
    try:
        photo_zoom = float(data.get('photo_zoom') or 1.0)
    except (TypeError, ValueError):
        photo_zoom = 1.0
    exclude_ids = data.get('exclude_ids') if isinstance(data.get('exclude_ids'), list) else None
    overlay_cfg = data.get('overlay_cfg') if isinstance(data.get('overlay_cfg'), dict) else None
    tw, th = ASPECT_PRESETS[aspect_ratio]

    con = None
    try:
        con = get_db_connection()
        ensure_face_tables(con)
        _get_or_create_share_row(con, username, studio_mode)
        video_url, err = _render_timelapse_mp4_for_user(
            con, username, frame_ms=frame_ms, studio_mode=studio_mode,
            aspect_ratio=aspect_ratio, transition_mode=transition_mode,
            color_match=color_match, show_weight=show_weight,
            date_range=date_range, bgm_style=bgm_style, end_card=end_card,
            overlay_cfg=overlay_cfg, speed_ramp=speed_ramp,
            beat_sync=beat_sync, exclude_ids=exclude_ids, dual_mode=dual_mode,
            photo_scale_mode=photo_scale_mode, photo_zoom=photo_zoom,
            color_grade=color_grade, ken_burns=ken_burns
        )
        if err:
            return jsonify({'status': 'error', 'message': err}), 400
        fname = os.path.basename(video_url)
        download_url = url_for('face_studio.api_face_download', filename=fname)
        return jsonify({
            'status': 'success',
            'video_url': video_url,
            'download_url': download_url,
            'aspect_ratio': aspect_ratio,
            'resolution': f'{tw}×{th}',
            'message': f'สร้างวิดีโอ Full HD ({tw}×{th} • {aspect_ratio}) พร้อมโลโก้ Dream Team มุมขวาบนเรียบร้อยแล้ว'
        })
    finally:
        if con:
            close_db_connection(con)


@face_studio_bp.route('/api_face/download/<filename>')
def api_face_download(filename):
    """Serve exported MP4 with ownership or public-share authorization check."""
    safe_name = secure_filename(filename)
    if not safe_name or not safe_name.endswith('.mp4'):
        return jsonify({'status': 'error', 'message': 'Invalid file'}), 400
    abs_file = os.path.join(FACE_EXPORT_ROOT, safe_name)
    if not os.path.exists(abs_file):
        return jsonify({'status': 'error', 'message': 'File not found'}), 404

    rel_target = f"static/uploads/face_exports/{safe_name}"
    con = None
    try:
        con = get_db_connection()
        if not con:
            return jsonify({'status': 'error', 'message': 'Database unavailable'}), 503
        ensure_face_tables(con)
        with con.cursor() as cur:
            cur.execute(
                "SELECT mem_user, is_public FROM tb_face_share WHERE exported_video_path = %s LIMIT 1",
                (rel_target,)
            )
            row = cur.fetchone()
    finally:
        if con:
            close_db_connection(con)

    cur_user = (session.get('username') or '').lower()
    is_admin = (session.get('class') == 'admin')
    if not row:
        if not cur_user:
            return jsonify({'status': 'error', 'message': 'Unauthorized'}), 401
    else:
        owner = (row.get('mem_user') or '').lower()
        is_pub = int(row.get('is_public') or 0) == 1
        if not (is_pub or is_admin or (cur_user and cur_user == owner)):
            return jsonify({'status': 'error', 'message': 'Forbidden'}), 403

    return send_from_directory(
        FACE_EXPORT_ROOT,
        safe_name,
        as_attachment=True,
        download_name=safe_name,
        mimetype='video/mp4'
    )


@face_studio_bp.route('/api_face/export_zip')
def api_face_export_zip():
    """Bundle daily photos into a ZIP download (supports type=all or type=original)."""
    if 'username' not in session:
        return jsonify({'status': 'error', 'message': 'Unauthorized'}), 401
    username = session['username']
    studio_mode = _normalize_mode(request.args.get('mode'))
    export_type = (request.args.get('type') or 'all').strip().lower()

    con = None
    try:
        con = get_db_connection()
        ensure_face_tables(con)
        with con.cursor() as cur:
            cur.execute("""
                SELECT photo_date, image_path
                FROM tb_face_daily
                WHERE LOWER(mem_user) = LOWER(%s) AND studio_mode = %s
                ORDER BY photo_date ASC, id ASC
            """, (username, studio_mode))
            rows = cur.fetchall() or []
    finally:
        if con:
            close_db_connection(con)

    if not rows:
        return jsonify({'status': 'error', 'message': 'ยังไม่มีรูปภาพสำหรับส่งออก'}), 404

    zip_buf = io.BytesIO()
    added = 0
    with zipfile.ZipFile(zip_buf, 'w', compression=zipfile.ZIP_DEFLATED) as zf:
        for idx, r in enumerate(rows, start=1):
            rel = str(r.get('image_path') or '').lstrip('/')
            abs_p = os.path.join(PROJECT_ROOT, rel.replace('/', os.sep))
            orig_p = abs_p.replace('.jpg', '_orig.jpg')
            d_lbl = r['photo_date'].isoformat() if hasattr(r['photo_date'], 'isoformat') else str(r['photo_date'])

            if export_type == 'original':
                src_p = orig_p if os.path.exists(orig_p) else abs_p
                if not os.path.exists(src_p):
                    continue
                zf.write(src_p, arcname=f"day_{idx:02d}_{d_lbl}_original.jpg")
                added += 1
            else:
                if not os.path.exists(abs_p):
                    continue
                zf.write(abs_p, arcname=f"day_{idx:02d}_{d_lbl}.jpg")
                added += 1
                if os.path.exists(orig_p):
                    zf.write(orig_p, arcname=f"originals/day_{idx:02d}_{d_lbl}_orig.jpg")

    if added == 0:
        return jsonify({'status': 'error', 'message': 'ไม่พบไฟล์รูปภาพบนเซิร์ฟเวอร์'}), 404

    zip_buf.seek(0)
    safe_user = ''.join(c for c in username if c.isalnum() or c in ('_', '-')) or 'member'
    suffix = 'originals' if export_type == 'original' else 'photos'
    dl_name = f"dreamteam_{studio_mode}_{safe_user}_{suffix}.zip"
    return send_file(zip_buf, mimetype='application/zip', as_attachment=True, download_name=dl_name)


@face_studio_bp.route('/api_face/share_settings', methods=['POST'])
def api_face_share_settings():
    if 'username' not in session:
        return jsonify({'status': 'error', 'message': 'Unauthorized'}), 401
    username = session['username']
    data = request.get_json(silent=True) or {}
    studio_mode = _normalize_mode(data.get('studio_mode'))

    con = None
    try:
        con = get_db_connection()
        ensure_face_tables(con)
        row = _get_or_create_share_row(con, username, studio_mode)
        token = row['share_token']
        if data.get('regenerate_token'):
            token = secrets.token_urlsafe(16)
        is_public = 1 if data.get('is_public') else 0
        title = (data.get('title') or row.get('title') or 'My Transformation').strip()[:160]
        try:
            frame_ms = max(120, min(1500, int(data.get('frame_ms') or row.get('frame_ms') or 420)))
        except (TypeError, ValueError):
            frame_ms = 420

        with con.cursor() as cur:
            cur.execute("""
                UPDATE tb_face_share
                SET share_token = %s, is_public = %s, title = %s, frame_ms = %s
                WHERE LOWER(mem_user) = LOWER(%s) AND studio_mode = %s
            """, (token, is_public, title, frame_ms, username, studio_mode))
        con.commit()

        share_url = request.host_url.rstrip('/') + url_for('face_studio.public_face_share', token=token)
        return jsonify({
            'status': 'success',
            'is_public': is_public,
            'share_token': token,
            'share_url': share_url,
            'title': title,
        })
    finally:
        if con:
            close_db_connection(con)


@face_studio_bp.route('/api_face/share_profile', methods=['POST'])
def api_face_share_profile():
    """Toggle pinning the Face/Body Transformation Player on /profile_editview."""
    if 'username' not in session:
        return jsonify({'status': 'error', 'message': 'Unauthorized'}), 401
    username = session['username']
    data = request.get_json(silent=True) or {}
    studio_mode = _normalize_mode(data.get('studio_mode'))
    show_on_profile = 1 if data.get('show_on_profile') else 0
    view_mode = str(data.get('profile_view_mode') or 'dual').strip().lower()
    if view_mode not in ('dual', 'video', 'compare'):
        view_mode = 'dual'
    title = (data.get('title') or '').strip()[:160]

    con = None
    try:
        con = get_db_connection()
        if not con:
            return jsonify({'status': 'error', 'message': 'Database unavailable'}), 500
        ensure_face_tables(con)
        row = _get_or_create_share_row(con, username, studio_mode)
        final_title = title or row.get('title') or ('Body Transformation' if studio_mode == 'body' else 'Face Transformation')

        with con.cursor() as cur:
            cur.execute("""
                UPDATE tb_face_share
                SET show_on_profile = %s, profile_view_mode = %s, title = %s
                WHERE LOWER(mem_user) = LOWER(%s) AND studio_mode = %s
            """, (show_on_profile, view_mode, final_title, username, studio_mode))
            # If user turns OFF from profile page with mode='all', disable both face & body
            if not show_on_profile and data.get('disable_all'):
                cur.execute("""
                    UPDATE tb_face_share SET show_on_profile = 0
                    WHERE LOWER(mem_user) = LOWER(%s)
                """, (username,))
        con.commit()
        return jsonify({
            'status': 'success',
            'show_on_profile': show_on_profile,
            'profile_view_mode': view_mode,
            'studio_mode': studio_mode,
            'title': final_title,
            'profile_url': url_for('profile_edit.Profile_editview'),
            'message': 'แชร์ Transformation ไปที่หน้าโปรไฟล์เรียบร้อยแล้ว' if show_on_profile else 'ซ่อน Transformation จากหน้าโปรไฟล์แล้ว',
        })
    except Exception as e:
        print(f"api_face_share_profile error: {e}")
        return jsonify({'status': 'error', 'message': 'ไม่สามารถบันทึกการตั้งค่าแชร์โปรไฟล์ได้'}), 500
    finally:
        if con:
            close_db_connection(con)


def get_profile_transformation_showcase(con, target_user):
    """Return pinned Face/Body Transformation showcase payload for /profile_editview if user enabled sharing."""
    empty = {'enabled': False}
    if not con or not target_user:
        return empty
    try:
        ensure_face_tables(con)
        with con.cursor() as cur:
            cur.execute("""
                SELECT studio_mode, show_on_profile, profile_view_mode, title, frame_ms, updated_at
                FROM tb_face_share
                WHERE LOWER(mem_user) = LOWER(%s) AND show_on_profile = 1
                ORDER BY updated_at DESC
            """, (target_user,))
            share_rows = cur.fetchall() or []
            if not share_rows:
                return empty

            primary_share = share_rows[0]
            active_studio = _normalize_mode(primary_share.get('studio_mode'))
            pref_view_mode = str(primary_share.get('profile_view_mode') or 'dual').strip().lower()
            if pref_view_mode not in ('dual', 'video', 'compare'):
                pref_view_mode = 'dual'

            # Load health data map for weight / body_fat / muscle_mass overlays
            cur.execute("SELECT mem_fname FROM tb_member WHERE LOWER(mem_user) = LOWER(%s) LIMIT 1", (target_user,))
            m_row = cur.fetchone() or {}
            fname = (m_row.get('mem_fname') or target_user).strip()

            health_map = {}
            known_weights = {}
            try:
                cur.execute("""
                    SELECT DATE(recorded_at) AS d, weight, body_fat, muscle_mass
                    FROM tb_health_data
                    WHERE LOWER(mem_fname) IN (LOWER(%s), LOWER(%s))
                    ORDER BY recorded_at ASC, id ASC
                """, (target_user, fname))
                for hr in (cur.fetchall() or []):
                    if not hr.get('d'):
                        continue
                    dk = hr['d'].isoformat() if hasattr(hr['d'], 'isoformat') else str(hr['d'])[:10]
                    w_v = round(float(hr['weight']), 2) if hr.get('weight') is not None else None
                    f_v = round(float(hr['body_fat']), 1) if hr.get('body_fat') is not None else None
                    m_v = round(float(hr['muscle_mass']), 1) if hr.get('muscle_mass') is not None else None
                    health_map[dk] = {'weight': w_v, 'body_fat': f_v, 'muscle_mass': m_v}
                    if w_v is not None:
                        known_weights[dk] = w_v
            except Exception:
                pass

            cur.execute("""
                SELECT id, studio_mode, photo_date, image_path, weight_kg, note_text
                FROM tb_face_daily
                WHERE LOWER(mem_user) = LOWER(%s) AND studio_mode IN ('face', 'body')
                ORDER BY photo_date ASC, id ASC
            """, (target_user,))
            all_photos = cur.fetchall() or []

        face_entries, body_entries = [], []
        for r in all_photos:
            d_str = r['photo_date'].isoformat() if hasattr(r['photo_date'], 'isoformat') else str(r['photo_date'])[:10]
            h_day = health_map.get(d_str) or {}
            w_val = h_day.get('weight')
            if w_val is None and r.get('weight_kg') is not None:
                w_val = round(float(r['weight_kg']), 2)
            item = {
                'id': int(r['id']),
                'photo_date': d_str,
                'image_url': _versioned_image_url(r['image_path']),
                'weight_kg': w_val,
                'body_fat': h_day.get('body_fat'),
                'muscle_mass': h_day.get('muscle_mass'),
                'note_text': (r.get('note_text') or '').strip(),
            }
            if _normalize_mode(r.get('studio_mode')) == 'body':
                body_entries.append(item)
            else:
                face_entries.append(item)

        if not face_entries and not body_entries:
            return empty

        dual_entries = _build_dual_synced_entries(con, target_user, health_map=health_map, known_weights=known_weights)
        if active_studio == 'body' and not body_entries and face_entries:
            active_studio = 'face'
        elif active_studio == 'face' and not face_entries and body_entries:
            active_studio = 'body'

        if pref_view_mode == 'dual' and not dual_entries:
            pref_view_mode = 'video'

        primary_list = dual_entries if (pref_view_mode == 'dual' and dual_entries) else (body_entries if active_studio == 'body' else face_entries)
        weights = [e['weight_kg'] for e in primary_list if e.get('weight_kg') is not None]
        fats = [e['body_fat'] for e in primary_list if e.get('body_fat') is not None]
        muscles = [e['muscle_mass'] for e in primary_list if e.get('muscle_mass') is not None]

        return {
            'enabled': True,
            'title': primary_share.get('title') or 'Transformation Showcase',
            'active_studio': active_studio,
            'default_mode': pref_view_mode,
            'frame_ms': int(primary_share.get('frame_ms') or 420),
            'has_dual': len(dual_entries) > 0,
            'face_entries': face_entries,
            'body_entries': body_entries,
            'dual_entries': [
                {
                    'photo_date': d['photo_date'],
                    'face_url': d['face_url'],
                    'body_url': d['body_url'],
                    'weight_kg': d.get('weight_kg'),
                    'body_fat': d.get('body_fat'),
                    'muscle_mass': d.get('muscle_mass'),
                    'note_text': (d.get('note_text') or '').strip(),
                }
                for d in dual_entries
            ],
            'stats': {
                'total_days': len(primary_list),
                'face_days': len(face_entries),
                'body_days': len(body_entries),
                'first_date': primary_list[0]['photo_date'] if primary_list else '',
                'last_date': primary_list[-1]['photo_date'] if primary_list else '',
                'weight_start': weights[0] if weights else None,
                'weight_latest': weights[-1] if weights else None,
                'weight_delta': round(weights[-1] - weights[0], 1) if len(weights) >= 2 else None,
                'fat_latest': fats[-1] if fats else None,
                'fat_delta': round(fats[-1] - fats[0], 1) if len(fats) >= 2 else None,
                'muscle_latest': muscles[-1] if muscles else None,
                'muscle_delta': round(muscles[-1] - muscles[0], 1) if len(muscles) >= 2 else None,
            },
        }
    except Exception as e:
        print(f"get_profile_transformation_showcase error: {e}")
        return empty


@face_studio_bp.route('/api_face/share_internal_story', methods=['POST'])
def api_face_share_internal_story():
    """Share watermarked Face/Body Transformation MP4 directly to Dream Team internal 24h Stories!"""
    if 'username' not in session:
        return jsonify({'status': 'error', 'message': 'Unauthorized'}), 401
    username = session['username']
    data = request.get_json(silent=True) or {}
    studio_mode = _normalize_mode(data.get('studio_mode'))
    default_cap = 'Body Transformation ของฉันใน Dream Team 2027! 🔥💪' if studio_mode == 'body' else 'Face Transformation ของฉันใน Dream Team 2027! 🔥✨'
    caption = (data.get('caption') or default_cap).strip()[:300]
    try:
        frame_ms = int(data.get('frame_ms') or 120)
    except (TypeError, ValueError):
        frame_ms = 120
    aspect_ratio = _normalize_aspect(data.get('aspect_ratio') or '9:16')
    transition_mode = _normalize_transition(data.get('transition_mode'))
    color_match = bool(data.get('color_match', True))
    show_weight = bool(data.get('show_weight', True))
    date_range = _normalize_date_range(data.get('date_range'))
    bgm_style = normalize_bgm_style(data.get('bgm_style'))
    end_card = bool(data.get('end_card', True))
    speed_ramp = bool(data.get('speed_ramp', False))
    beat_sync = bool(data.get('beat_sync', False))
    dual_mode = bool(data.get('dual_mode', False))
    color_grade = _normalize_color_grade(data.get('color_grade'))
    ken_burns = bool(data.get('ken_burns', True))
    photo_scale_mode = str(data.get('photo_scale_mode') or 'standard').strip().lower()
    try:
        photo_zoom = float(data.get('photo_zoom') or 1.0)
    except (TypeError, ValueError):
        photo_zoom = 1.0
    exclude_ids = data.get('exclude_ids') if isinstance(data.get('exclude_ids'), list) else None
    overlay_cfg = data.get('overlay_cfg') if isinstance(data.get('overlay_cfg'), dict) else None

    con = None
    try:
        con = get_db_connection()
        ensure_face_tables(con)
        ensure_engagement_tables(con)
        ensure_story_tables(con)
        _get_or_create_share_row(con, username, studio_mode)

        video_url, err = _render_timelapse_mp4_for_user(
            con, username, frame_ms=frame_ms, studio_mode=studio_mode,
            aspect_ratio=aspect_ratio, transition_mode=transition_mode,
            color_match=color_match, show_weight=show_weight,
            date_range=date_range, bgm_style=bgm_style, end_card=end_card,
            overlay_cfg=overlay_cfg, speed_ramp=speed_ramp,
            beat_sync=beat_sync, exclude_ids=exclude_ids, dual_mode=dual_mode,
            photo_scale_mode=photo_scale_mode, photo_zoom=photo_zoom,
            color_grade=color_grade, ken_burns=ken_burns
        )
        if err:
            return jsonify({'status': 'error', 'message': err}), 400

        rel_media = video_url.lstrip('/')
        expires_at = datetime.now() + timedelta(hours=24)
        sticker_txt = '💪 Body Transformation' if studio_mode == 'body' else '✨ Face Transformation'
        with con.cursor() as cur:
            cur.execute("""
                INSERT INTO tb_stories
                (mem_user, media_type, media_path, bg_gradient, caption, caption_style, caption_pos, caption_color, sticker_text, expires_at)
                VALUES (%s, 'video', %s, 'ig-grad-1', %s, 'glass', 'bottom', '#ffffff', %s, %s)
            """, (username, rel_media, caption, sticker_txt, expires_at))
        con.commit()
        return jsonify({
            'status': 'success',
            'video_url': video_url,
            'message': 'แชร์วิดีโอลงสตอรี่ของทีมเรียบร้อยแล้ว! ดูได้ที่หน้า Dashboard'
        })
    finally:
        if con:
            close_db_connection(con)


@face_studio_bp.route('/face_share/<token>')
def public_face_share(token):
    con = None
    try:
        con = get_db_connection()
        ensure_face_tables(con)
        with con.cursor() as cur:
            cur.execute("""
                SELECT s.*, m.mem_fname, m.mem_lname, m.mem_pic
                FROM tb_face_share s
                LEFT JOIN tb_member m ON LOWER(s.mem_user) = LOWER(m.mem_user)
                WHERE s.share_token = %s LIMIT 1
            """, (token,))
            share = cur.fetchone()
            if not share or (int(share.get('is_public') or 0) != 1 and session.get('username', '').lower() != share['mem_user'].lower()):
                return render_template('face_share_public.html', share=None, entries=[]), 404

            studio_mode = _normalize_mode(share.get('studio_mode'))
            cur.execute("UPDATE tb_face_share SET views_count = views_count + 1 WHERE id = %s", (share['id'],))
            con.commit()

            cur.execute("""
                SELECT photo_date, image_path, weight_kg, note_text
                FROM tb_face_daily
                WHERE LOWER(mem_user) = LOWER(%s) AND studio_mode = %s
                ORDER BY photo_date ASC, id ASC
            """, (share['mem_user'], studio_mode))
            rows = cur.fetchall() or []

        health_map, _ = _get_health_metrics_by_date(con, share['mem_user'], share.get('mem_fname'))
        known_weights, _ = _get_known_weights_by_date(con, share['mem_user'], share.get('mem_fname'), health_map=health_map)
        entries = []
        for r in rows:
            d_str = r['photo_date'].isoformat() if hasattr(r['photo_date'], 'isoformat') else str(r['photo_date'])
            h_day = health_map.get(d_str) or {}
            if h_day.get('weight') is not None:
                w_val = h_day['weight']
            elif r.get('weight_kg') is not None:
                w_val = round(float(r['weight_kg']), 2)
            else:
                w_val = known_weights.get(d_str)
            entries.append({
                'photo_date': d_str,
                'image_url': _versioned_image_url(r['image_path']),
                'weight_kg': w_val,
                'body_fat': h_day.get('body_fat'),
                'note_text': r.get('note_text') or '',
            })

        exp_rel = (share.get('exported_video_path') or '').lstrip('/')
        exp_abs = os.path.join(PROJECT_ROOT, exp_rel.replace('/', os.sep)) if exp_rel else ''
        valid_video_url = ('/' + exp_rel) if (exp_rel and os.path.exists(exp_abs)) else None

        display_name = f"{share.get('mem_fname') or ''} {share.get('mem_lname') or ''}".strip() or share['mem_user']
        return render_template(
            'face_share_public.html',
            share=share,
            display_name=display_name,
            entries=entries,
            video_url=valid_video_url,
        )
    finally:
        if con:
            close_db_connection(con)
