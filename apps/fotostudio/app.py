import base64
import sys
from functools import lru_cache
import csv
import io
import tempfile
import json
import os
import re
import socket
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path
from xml.sax.saxutils import escape as xml_escape

import cv2
import numpy as np
from flask import Flask, Response, abort, jsonify, render_template_string, request, send_from_directory
from PIL import Image, ImageDraw, ImageFont, ImageOps
from pyzbar.pyzbar import decode
from werkzeug.serving import make_server

import gemini_studio
import photo_queue
import uploader
import supplier_media as media

app = Flask(__name__)

BASE_DIR = Path(__file__).resolve().parent
TRELAWNEY_DIR = BASE_DIR.parent.parent
SHARED_DIR = TRELAWNEY_DIR / "shared"
ARTICLES_DIR = SHARED_DIR / "articles"
CONFIG_DIR = SHARED_DIR / "config"
FLOUR_CSV = SHARED_DIR / "latest_flour.csv"
QUEUE_FILE = SHARED_DIR / "fotostudio_queue.json"
UPLOAD_CONFIG_PATH = str(CONFIG_DIR / "upload_config.json")

CERT_FILE = BASE_DIR / "cert.pem"
KEY_FILE = BASE_DIR / "key.pem"

CLEAN_MAIN_DIR = SHARED_DIR / "clean_main"
ARTICLES_DIR.mkdir(parents=True, exist_ok=True)
CONFIG_DIR.mkdir(parents=True, exist_ok=True)
CLEAN_MAIN_DIR.mkdir(parents=True, exist_ok=True)

# gemini_studio auf zentrale Pfade in ~/trelawney/shared/ umleiten
gemini_studio.CONFIG_PATH = CONFIG_DIR / "gemini_config.json"
gemini_studio.FLOUR_CSV_PATH = FLOUR_CSV

HTTP_PORT = 5000
HTTPS_PORT = 5443

COPYRIGHT_HOLDER = "Trelawney MerQonn"
COPYRIGHT_URL = "https://www.trelawney-group.com"
AI_BADGE_LINES = ["MerQonn AI-Support", "Lieferung ohne Dekoration"]
AI_BADGE_TEXT = " · ".join(AI_BADGE_LINES)

MIN_ZOOM = 1.0
MAX_ZOOM = 3.0

# Live-Kamera-Zustand (iPhone 7 <-> Node-Monitor)
cam_lock = threading.Lock()
capture_request_lock = threading.Lock()
capture_event = threading.Event()
cam_state = {
    "last_seen": 0.0,
    "latest_preview": None,
    "resolution": "",
    "crop_resolution": "",
    "zoom": 1.0,
    "pending_cmd": None,
    "capture_cmd_id": None,
    "capture_bytes": None,
}

# Temporärer Zwischenspeicher für unbestätigte Aufnahmen (im RAM)
pending_lock = threading.Lock()
pending_shots = {}


def clamp_zoom(value):
    try:
        z = round(float(value), 2)
    except (TypeError, ValueError):
        return 1.0
    return max(MIN_ZOOM, min(MAX_ZOOM, z))


def get_local_ip():
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("10.255.255.255", 1))
            return s.getsockname()[0]
    except OSError:
        return "DEINE-NODE-IP"


def is_camera_online():
    with cam_lock:
        return (time.time() - cam_state["last_seen"]) < 4.5 and cam_state["latest_preview"] is not None


def sanitize_id(raw):
    return re.sub(r"[^a-zA-Z0-9_-]", "", str(raw or "").strip())


def lookup_flour_by_query(query):
    """Sucht in latest_flour.csv per Artikel-Nr ODER Basisartikel-EAN."""
    q = str(query or "").strip()
    if not q or not FLOUR_CSV.exists():
        return None
    raw = FLOUR_CSV.read_text(encoding="utf-8-sig", errors="replace")
    rows = list(csv.DictReader(io.StringIO(raw), delimiter=";"))
    ean_by_art = {}
    art_by_ean = {}
    for r in rows:
        a = (r.get("Artikel-Nr") or "").strip()
        e = (r.get("EAN") or "").strip()
        if a and e:
            ean_by_art[a] = e
            art_by_ean[e] = a

    target = None
    for r in rows:
        if (r.get("Artikel-Nr") or "").strip() == q:
            target = r
            break

    if target is None:
        base_art = art_by_ean.get(q)
        for r in rows:
            if (r.get("EAN") or "").strip() == q:
                target = r
                break
        if base_art:
            for r in rows:
                if (r.get("Bundle Artikelnummer: 0") or "").strip() == base_art:
                    target = r
                    break

    if not target:
        return None

    art_nr = (target.get("Artikel-Nr") or "").strip()
    ref = (target.get("Bundle Artikelnummer: 0") or "").strip()
    return {
        "artikel_nr": art_nr,
        "bezeichnung": (target.get("Bezeichnung") or "").strip(),
        "hersteller": (target.get("Hersteller") or "").strip(),
        "bundle_ref": ref,
        "bundle_menge": (target.get("Bundle Menge: 0") or "").strip(),
        "ean": ean_by_art.get(ref) or (target.get("EAN") or "").strip(),
        "vk_brutto": (target.get("Preis: Endkundenpreis") or "").strip(),
        "hermes": (target.get("Individualfeld: Hermes-Paket") or "").strip(),
    }


def list_article_images(art_id):
    art_dir = ARTICLES_DIR / art_id
    if not art_dir.is_dir():
        return []
    return sorted(
        f.name for f in art_dir.iterdir()
        if f.is_file() and re.fullmatch(r"[0-9]{2,4}\.webp", f.name)
    )


def next_webp_filename(art_id, force_main=False):
    art_dir = ARTICLES_DIR / art_id
    art_dir.mkdir(parents=True, exist_ok=True)
    if force_main:
        return "01.webp", art_dir / "01.webp"
    idx = 1
    while (art_dir / f"{idx:02d}.webp").exists():
        idx += 1
    fname = f"{idx:02d}.webp"
    return fname, art_dir / fname


def store_pending(img_bytes, is_ai=False, clean_bytes=None, raw_bytes=None):
    shot_id = uuid.uuid4().hex[:12]
    with pending_lock:
        if len(pending_shots) > 20:
            oldest = next(iter(pending_shots))
            pending_shots.pop(oldest, None)
        pending_shots[shot_id] = {"bytes": img_bytes, "is_ai": is_ai, "clean_bytes": clean_bytes, "raw_bytes": raw_bytes}
    return shot_id


# =====================================================================
# BILDVERARBEITUNG (FREISTELLER, STEMPEL, HINWEIS-BALKEN, WEBP + ©)
# =====================================================================
def load_font(font_size, bold=False):
    candidates = (
        [
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
        ]
        if bold
        else [
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
        ]
    )
    for path in candidates:
        if os.path.exists(path):
            try:
                return ImageFont.truetype(path, font_size)
            except OSError:
                pass
    return ImageFont.load_default()


def label_ai_scene(image):
    """Add the two notices below the scene without covering product details."""
    image = image.convert("RGB")
    width, height = image.size
    font = load_font(max(1, min(width // 28, round(width * .024))))
    left, top, right, bottom = font.getbbox(AI_BADGE_TEXT)
    bar = max(round(width * .053), bottom - top + 8)
    result = Image.new("RGB", (width, height + bar), "#1b2022")
    result.paste(image)
    ImageDraw.Draw(result).text((round(width * .019) - left,
        height + (bar - (bottom - top)) // 2 - top), AI_BADGE_TEXT, font=font, fill="white")
    return result


def add_ai_badge(pil_img, lines=None, x_pct=None, y_pct=None, return_meta=False):
    use_lines = [AI_BADGE_TEXT] if lines is None else [str(s).strip() for s in lines if str(s).strip()]
    if not use_lines:
        return (pil_img, None) if return_meta else pil_img
    base = pil_img.convert("RGBA")
    w, h = base.size
    main_size = max(15, int(min(w, h) * 0.022))
    sub_size = max(11, int(main_size * 0.76))
    main_font, sub_font = load_font(main_size, False), load_font(sub_size, False)
    overlay = Image.new("RGBA", base.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    metrics = []
    for idx, line in enumerate(use_lines):
        font = main_font if idx == 0 else sub_font
        color = (255, 255, 255, 248) if idx == 0 else (225, 225, 232, 225)
        l, t, r, b = draw.textbbox((0, 0), line, font=font)
        metrics.append((line, font, color, l, t, r - l, b - t))
    max_w = max(m[5] for m in metrics)
    gap = max(4, int(main_size * 0.24))
    tot_h = sum(m[6] for m in metrics) + gap * (len(metrics) - 1)
    px, py = max(11, int(main_size * 0.65)), max(7, int(main_size * 0.40))
    box_w = max_w + 2 * px
    box_h = tot_h + 2 * py
    margin = max(14, int(min(w, h) * 0.02))
    if x_pct is None or y_pct is None:
        x2, y2 = w - margin, h - margin
        x1, y1 = x2 - box_w, y2 - box_h
    else:
        cx = int(round((_clamp_pct(x_pct, 85.0) / 100.0) * w))
        cy = int(round((_clamp_pct(y_pct, 92.0) / 100.0) * h))
        x1 = max(0, min(w - box_w, cx - box_w // 2))
        y1 = max(0, min(h - box_h, cy - box_h // 2))
        x2, y2 = x1 + box_w, y1 + box_h
    align_left = (x1 + x2) < w
    draw.rounded_rectangle([x1, y1, x2, y2], radius=max(7, int(main_size * 0.35)), fill=(20, 20, 22, 178))
    cy = y1 + py
    for line, font, color, l, t, lw, lh in metrics:
        tx = (x1 + px - l) if align_left else (x2 - px - lw - l)
        draw.text((tx, cy - t), line, font=font, fill=color)
        cy += lh + gap
    out_img = Image.alpha_composite(base, overlay).convert("RGB")
    if return_meta:
        return out_img, {"x1": x1, "y1": y1, "x2": x2, "y2": y2}
    return out_img

def _clamp_pct(val, default=50.0):
    try:
        return max(0.0, min(100.0, float(val)))
    except (TypeError, ValueError):
        return default


def add_bundle_badge(pil_img, text, position="top-right", style="merqonn", x_pct=None, y_pct=None, return_meta=False):
    clean = (text or "").strip()
    if not clean:
        return (pil_img, None) if return_meta else pil_img
    base = pil_img.convert("RGBA")
    w, h = base.size
    overlay = Image.new("RGBA", base.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    size = max(44, int(min(w, h) * (0.075 if len(clean) <= 4 else 0.055)))
    font = load_font(size, True)
    l, t, r, b = draw.textbbox((0, 0), clean, font=font)
    tw, th = r - l, b - t
    margin = max(28, int(min(w, h) * 0.035))
    bg = (32, 34, 36, 238) if style == "dark" else (27, 83, 82, 242)
    is_circle = len(clean) <= 4
    if is_circle:
        pw = ph = max(tw, th) + int(size * 0.95)
    else:
        pw, ph = tw + max(26, int(size * 0.65)) * 2, th + max(16, int(size * 0.40)) * 2
    avail_w = max(0, w - 2 * margin - pw)
    avail_h = max(0, h - 2 * margin - ph)
    if position == "custom" and x_pct is not None and y_pct is not None:
        xp = _clamp_pct(x_pct, 100.0) / 100.0
        yp = _clamp_pct(y_pct, 0.0) / 100.0
        x1 = int(margin + xp * avail_w)
        y1 = int(margin + yp * avail_h)
    else:
        x1 = margin if "left" in position else w - margin - pw
        y1 = margin if "top" in position else (h - margin - ph if "bottom" in position else int((h - ph) / 2))
    bw = max(3, int(min(w, h) * 0.003))
    if is_circle:
        draw.ellipse([x1, y1, x1 + pw, y1 + ph], fill=bg, outline=(255, 255, 255, 235), width=bw)
    else:
        draw.rounded_rectangle([x1, y1, x1 + pw, y1 + ph], radius=ph // 2, fill=bg, outline=(255, 255, 255, 235), width=bw)
    draw.text((x1 + (pw - tw) / 2.0 - l, y1 + (ph - th) / 2.0 - t), clean, font=font, fill=(255, 255, 255, 255))
    out_img = Image.alpha_composite(base, overlay).convert("RGB")
    if return_meta:
        meta = {
            "x": x1 / w,
            "y": y1 / h,
            "w": pw / w,
            "h": ph / h,
            "mx": margin / w,
            "my": margin / h,
            "avail_w": avail_w / w,
            "avail_h": avail_h / h,
            "is_circle": is_circle,
            "text": clean,
            "style": style,
            "font_rel": size / h,
        }
        return out_img, meta
    return out_img


def add_info_banner(pil_img, text, position="bottom-bar", style="merqonn", y_pct=None, return_meta=False):
    clean = (text or "").strip()
    if not clean:
        return (pil_img, None) if return_meta else pil_img
    base = pil_img.convert("RGBA")
    w, h = base.size
    overlay = Image.new("RGBA", base.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    margin = max(24, int(min(w, h) * 0.025))
    size = max(22, int(min(w, h) * 0.025))
    font = load_font(size, True)
    l, t, r, b = draw.textbbox((0, 0), clean, font=font)
    tw, th = r - l, b - t
    px, py = max(18, int(size * 0.65)), max(11, int(size * 0.40))
    pw, ph = tw + 2 * px, th + 2 * py
    avail_h = max(0, h - 2 * margin - ph)
    x1 = int((w - pw) / 2)
    if position == "custom" and y_pct is not None:
        yp = _clamp_pct(y_pct, 100.0) / 100.0
        y1 = int(margin + yp * avail_h)
    elif position == "top-bar":
        y1 = margin
    elif position == "middle-bar":
        y1 = int((h - ph) / 2)
    else:
        y1 = h - margin - ph
    bg = (24, 26, 28, 232) if style == "dark" else (27, 83, 82, 238)
    draw.rounded_rectangle([x1, y1, x1 + pw, y1 + ph], radius=ph // 2, fill=bg, outline=(255, 255, 255, 220), width=2)
    draw.text((x1 + px - l, y1 + py - t), clean, font=font, fill=(255, 255, 255, 255))
    out_img = Image.alpha_composite(base, overlay).convert("RGB")
    if return_meta:
        meta = {
            "x": x1 / w,
            "y": y1 / h,
            "w": pw / w,
            "h": ph / h,
            "my": margin / h,
            "avail_h": avail_h / h,
            "text": clean,
            "style": style,
            "font_rel": size / h,
        }
        return out_img, meta
    return out_img


def suppress_magenta_spill(img_bgr, mask_binary):
    h, w = img_bgr.shape[:2]
    edge_px = max(9, min(25, int(min(h, w) * 0.025))) | 1
    outer = cv2.dilate(mask_binary, np.ones((3, 3), np.uint8), iterations=2)
    inner = cv2.erode(mask_binary, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (edge_px, edge_px)), iterations=1)
    edge_w = cv2.GaussianBlur(cv2.subtract(outer, inner), (max(5, (edge_px // 2) * 2 + 1),) * 2, 0).astype(np.float32) / 255.0
    b, g, r = cv2.split(img_bgr.astype(np.float32))
    exc = np.maximum(0.0, np.minimum(r, b) - g)
    return cv2.merge([
        np.clip(b - exc * edge_w * 0.95, 0, 255).astype(np.uint8),
        np.clip(g + exc * edge_w * 0.15, 0, 255).astype(np.uint8),
        np.clip(r - exc * edge_w * 0.55, 0, 255).astype(np.uint8),
    ])


def save_webp_with_copyright(pil_img, filepath, art_id, is_ai=False):
    year = datetime.now().year
    notice = f"© {year} {COPYRIGHT_HOLDER}"
    rgb = pil_img.convert("RGB")
    w, h = rgb.size
    if max(w, h) > 1600:
        scale = 1600.0 / float(max(w, h))
        rgb = rgb.resize((int(w * scale), int(h * scale)), getattr(Image, "Resampling", Image).LANCZOS)
    exif = rgb.getexif()
    exif[270] = f"Produktfoto {art_id} - {COPYRIGHT_HOLDER}" + (f" ({AI_BADGE_TEXT})" if is_ai else "")
    exif[305] = "Trelawney Fotostudio"
    exif[315] = COPYRIGHT_HOLDER
    exif[33432] = notice
    xmp = f'''<?xpacket begin="" id="W5M0MpCehiHzreSzNTczkc9d"?>
<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">
<rdf:Description rdf:about="" xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:xmpRights="http://ns.adobe.com/xap/1.0/rights/">
<dc:creator><rdf:Seq><rdf:li>{xml_escape(COPYRIGHT_HOLDER)}</rdf:li></rdf:Seq></dc:creator>
<dc:rights><rdf:Alt><rdf:li xml:lang="x-default">{xml_escape(notice)}</rdf:li></rdf:Alt></dc:rights>
<xmpRights:Marked>True</xmpRights:Marked><xmpRights:WebStatement>{xml_escape(COPYRIGHT_URL)}</xmpRights:WebStatement>
</rdf:Description></rdf:RDF></x:xmpmeta><?xpacket end="w"?>'''.encode("utf-8")
    rgb.save(str(filepath), format="WEBP", quality=90, method=6, exif=exif.tobytes(), xmp=xmp)
    return notice


def _center_crop_white_bg(raw_bytes, max_canvas=1800, margin_ratio=0.04):
    """Gleicht ungleichmäßige Beleuchtung auf weißem Papier aus (Flat-Field) und nutzt exakt denselben engen Rand wie Magenta/Schwarz."""
    pil_img = ImageOps.exif_transpose(Image.open(io.BytesIO(raw_bytes))).convert("RGB")
    rgb = np.array(pil_img)
    h, w = rgb.shape[:2]

    # 1. Glatte 2D-Beleuchtungsfläche (Flat-Field) auf verkleinertem Bild schätzen
    sw = 240
    sh = max(60, int(round(h * sw / max(1, w))))
    small = cv2.resize(rgb, (sw, sh), interpolation=cv2.INTER_AREA).astype(np.float32)

    sy, sx = np.mgrid[0:sh, 0:sw].astype(np.float32)
    xn = sx / max(1, sw - 1)
    yn = sy / max(1, sh - 1)

    m_out, m_in = 0.035, 0.20
    border_ring = (
        (xn >= m_out) & (xn <= 1.0 - m_out) & (yn >= m_out) & (yn <= 1.0 - m_out) &
        ((xn <= m_in) | (xn >= 1.0 - m_in) | (yn <= m_in) | (yn >= 1.0 - m_in))
    )

    s_gray = small.mean(axis=2)
    s_chroma = small.max(axis=2) - small.min(axis=2)
    ring_vals = s_gray[border_ring]
    lum_cut = max(75.0, float(np.percentile(ring_vals, 25)) - 22.0)
    valid = border_ring & (s_gray >= lum_cut) & (s_chroma <= 45.0)
    if int(valid.sum()) < 40:
        valid = border_ring

    def _fit_quad(mask_pts):
        xv = xn[mask_pts]
        yv = yn[mask_pts]
        A = np.column_stack([np.ones_like(xv), xv, yv, xv * xv, xv * yv, yv * yv])
        surf = np.empty_like(small)
        for c in range(3):
            coef, _, _, _ = np.linalg.lstsq(A, small[:, :, c][mask_pts], rcond=None)
            surf[:, :, c] = (
                coef[0] + coef[1] * xn + coef[2] * yn +
                coef[3] * xn * xn + coef[4] * xn * yn + coef[5] * yn * yn
            )
        return surf

    surf = _fit_quad(valid)
    resid = np.abs(small - surf).mean(axis=2)
    interior_bg = (
        (xn >= m_out) & (xn <= 1.0 - m_out) & (yn >= m_out) & (yn <= 1.0 - m_out) &
        (resid < 14.0) & (s_chroma <= 35.0) & (s_gray >= lum_cut)
    )
    if int(interior_bg.sum()) > 200:
        surf = _fit_quad(interior_bg)

    bg_med = np.median(surf[valid], axis=0)
    is_white_bg = (float(bg_med.mean()) >= 95.0) and (float(bg_med.max() - bg_med.min()) <= 45.0)

    if is_white_bg:
        bg_full = np.clip(cv2.resize(surf, (w, h), interpolation=cv2.INTER_CUBIC), 60.0, 255.0)
        gain = np.clip(255.0 / bg_full, 1.0, 2.25)
        work = np.clip(rgb.astype(np.float32) * gain, 0, 255).astype(np.uint8)
        w_f = work.astype(np.float32)
        w_min = w_f.min(axis=2)
        w_chroma = w_f.max(axis=2) - w_min
        lift = np.clip((w_min - 232.0) / 18.0, 0.0, 1.0) * np.clip((26.0 - w_chroma) / 14.0, 0.0, 1.0)
        work = np.clip(w_f * (1.0 - lift[..., None]) + 255.0 * lift[..., None], 0, 255).astype(np.uint8)
    else:
        work = rgb.copy()

    # 2. Engen Objekt-Rahmen ohne Schatten-Aufblähung bestimmen
    lab = cv2.cvtColor(work, cv2.COLOR_RGB2LAB).astype(np.float32)
    dist = np.linalg.norm(lab - np.array([255.0, 128.0, 128.0], dtype=np.float32), axis=2)

    hsv = cv2.cvtColor(work, cv2.COLOR_RGB2HSV)
    sat, val = hsv[:, :, 1], hsv[:, :, 2]

    gray = cv2.cvtColor(work, cv2.COLOR_RGB2GRAY)
    blur = cv2.GaussianBlur(gray, (5, 5), 0)
    grad = cv2.magnitude(cv2.Sobel(blur, cv2.CV_32F, 1, 0, ksize=3), cv2.Sobel(blur, cv2.CV_32F, 0, 1, ksize=3))

    fg_mask = (
        (dist > 38.0) |
        ((sat > 24) & (val < 248)) |
        (grad > 24.0)
    ).astype(np.uint8) * 255

    ex = max(6, int(w * 0.03))
    ey = max(6, int(h * 0.03))
    fg_mask[:ey, :] = 0
    fg_mask[h - ey:, :] = 0
    fg_mask[:, :ex] = 0
    fg_mask[:, w - ex:] = 0

    fg_mask = cv2.morphologyEx(fg_mask, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3)))
    fg_mask = cv2.morphologyEx(fg_mask, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (17, 17)))

    contours, _ = cv2.findContours(fg_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    min_area = h * w * 0.0008
    cand = [(cv2.contourArea(c), cv2.boundingRect(c)) for c in contours]
    cand = [(a, b) for a, b in cand if min_area <= a <= h * w * 0.85]

    if cand:
        max_area = max(a for a, _ in cand)
        keep = [b for a, b in cand if a >= max(min_area, max_area * 0.025)]
        x1 = min(b[0] for b in keep)
        y1 = min(b[1] for b in keep)
        x2 = max(b[0] + b[2] for b in keep)
        y2 = max(b[1] + b[3] for b in keep)
    else:
        x1, y1, x2, y2 = 0, 0, w, h

    obj_w = max(1, x2 - x1)
    obj_h = max(1, y2 - y1)
    obj_side = max(obj_w, obj_h)

    # Einziger, enger Rand exakt passend zu Magenta/Schwarz (ohne doppeltes Padding)
    margin = max(6, int(round(obj_side * margin_ratio)))
    sq = obj_side + 2 * margin

    # Schmale Übergangszone strikt AUSSERHALB des Objektrahmens in #FFFFFF ausblenden
    f_pad = min(margin, max(4, int(round(obj_side * 0.015))))
    cx1, cy1 = max(0, x1 - f_pad), max(0, y1 - f_pad)
    cx2, cy2 = min(w, x2 + f_pad), min(h, y2 + f_pad)
    crop = work[cy1:cy2, cx1:cx2].copy()
    ch, cw = crop.shape[:2]

    if is_white_bg and min(ch, cw) > 20:
        wy = np.ones(ch, dtype=np.float32)
        wx = np.ones(cw, dtype=np.float32)
        pt = max(0, y1 - cy1)
        pb = max(0, cy2 - y2)
        pl = max(0, x1 - cx1)
        pr = max(0, cx2 - x2)
        if pt > 1:
            wy[:pt] = np.linspace(0.0, 1.0, pt, dtype=np.float32)
        if pb > 1:
            wy[-pb:] = np.linspace(1.0, 0.0, pb, dtype=np.float32)
        if pl > 1:
            wx[:pl] = np.linspace(0.0, 1.0, pl, dtype=np.float32)
        if pr > 1:
            wx[-pr:] = np.linspace(1.0, 0.0, pr, dtype=np.float32)
        alpha = np.outer(wy, wx)[..., None]
        crop = (crop.astype(np.float32) * alpha + 255.0 * (1.0 - alpha)).clip(0, 255).astype(np.uint8)

    canvas = Image.new("RGB", (sq, sq), (255, 255, 255))
    paste_x = (sq - obj_w) // 2 - (x1 - cx1)
    paste_y = (sq - obj_h) // 2 - (y1 - cy1)
    canvas.paste(Image.fromarray(crop), (paste_x, paste_y))

    if max_canvas and sq > max_canvas:
        canvas = canvas.resize((max_canvas, max_canvas), Image.Resampling.LANCZOS)

    buf = io.BytesIO()
    canvas.save(buf, format="JPEG", quality=95)
    return buf.getvalue()



def cutout_main_image(img_bytes, bg_mode="magenta", badge_text="", info_text=""):
    if str(bg_mode or "").strip().lower() == "none":
        return _center_crop_white_bg(img_bytes)
    npimg = np.frombuffer(img_bytes, np.uint8)
    img = cv2.imdecode(npimg, cv2.IMREAD_COLOR)
    if img is None:
        raise ValueError("Bild konnte nicht gelesen werden.")
    h, w = img.shape[:2]
    if max(h, w) > 3600:
        s = 3600.0 / float(max(h, w))
        img = cv2.resize(img, (int(w * s), int(h * s)), interpolation=cv2.INTER_AREA)
        h, w = img.shape[:2]
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    if bg_mode == "magenta":
        b_i, g_i, r_i = img[:, :, 0].astype(np.int16), img[:, :, 1].astype(np.int16), img[:, :, 2].astype(np.int16)
        m_raw = cv2.inRange(hsv, np.array([138, 70, 70]), np.array([168, 255, 255]))
        m_raw = np.where((m_raw > 0) & ((b_i - g_i) >= 15) & ((r_i - g_i) >= 15), 255, 0).astype(np.uint8)
    else:
        chroma = np.max(img, axis=2).astype(np.int16) - np.min(img, axis=2).astype(np.int16)
        m_raw = np.where((hsv[:, :, 2] <= 65) | ((hsv[:, :, 2] <= 130) & (hsv[:, :, 1] <= 70) & (chroma <= 35)), 255, 0).astype(np.uint8)
    _, labels_bg = cv2.connectedComponents(m_raw, connectivity=8)
    border_labels = np.unique(np.concatenate([labels_bg[0, :], labels_bg[-1, :], labels_bg[:, 0], labels_bg[:, -1]]))
    border_labels = border_labels[border_labels > 0]
    mask = np.where(np.isin(labels_bg, border_labels), 255, 0).astype(np.uint8)
    mask_inv = cv2.bitwise_not(mask)
    k = np.ones((3 if max(h, w) <= 1800 else 5,) * 2, np.uint8)
    m_clean = cv2.morphologyEx(cv2.morphologyEx(mask_inv, cv2.MORPH_OPEN, k), cv2.MORPH_CLOSE, k)
    n_lbl, lbls, stats, _ = cv2.connectedComponentsWithStats(m_clean, connectivity=8)
    min_area = max(400, int((h * w) * 0.0005))
    comps = [(i, int(stats[i, cv2.CC_STAT_AREA])) for i in range(1, n_lbl) if int(stats[i, cv2.CC_STAT_AREA]) > min_area]
    m_obj = np.zeros_like(m_clean)
    if comps:
        max_a = max(a for _, a in comps)
        for cid, a in comps:
            if a >= max_a * 0.05:
                m_obj[lbls == cid] = 255
    m_eroded = cv2.erode(m_obj, np.ones((3, 3), np.uint8), iterations=1)
    work = suppress_magenta_spill(img, m_eroded) if bg_mode == "magenta" else img
    alpha = np.dstack([cv2.GaussianBlur(m_eroded, (3, 3), 0).astype(float) / 255.0] * 3)
    final = ((work.astype(float) * alpha) + (255.0 * (1.0 - alpha))).astype(np.uint8)
    coords = cv2.findNonZero(m_eroded)
    if coords is not None:
        x, y, wo, ho = cv2.boundingRect(coords)
        sq = int(max(wo, ho) * 1.08)
        canvas = np.ones((sq, sq, 3), dtype=np.uint8) * 255
        canvas[(sq - ho) // 2:(sq - ho) // 2 + ho, (sq - wo) // 2:(sq - wo) // 2 + wo] = final[y:y + ho, x:x + wo]
        final = cv2.resize(canvas, (1600, 1600), interpolation=cv2.INTER_AREA) if sq > 1600 else canvas
    blurred = cv2.GaussianBlur(final, (0, 0), sigmaX=1.1)
    final = cv2.addWeighted(final, 1.30, blurred, -0.30, 0)
    pil_img = Image.fromarray(cv2.cvtColor(final, cv2.COLOR_BGR2RGB))
    buf = io.BytesIO()
    pil_img.save(buf, format="JPEG", quality=95)
    return buf.getvalue()


def render_main_overlay(
    clean_bytes,
    badge_text="",
    badge_pos="top-right",
    badge_style="merqonn",
    badge_x=None,
    badge_y=None,
    info_text="",
    info_pos="bottom-bar",
    info_style="merqonn",
    info_y=None,
    return_boxes=False,
    copies=1,
):
    pil_img = ImageOps.exif_transpose(Image.open(io.BytesIO(clean_bytes))).convert("RGB")
    from mengenbild import layout
    pil_img = layout(pil_img, int(copies))
    boxes = {"badge": None, "info": None}
    if (badge_text or "").strip():
        pil_img, bmeta = add_bundle_badge(
            pil_img,
            badge_text,
            position=badge_pos or "top-right",
            style=badge_style or "merqonn",
            x_pct=badge_x,
            y_pct=badge_y,
            return_meta=True,
        )
        boxes["badge"] = bmeta
    if (info_text or "").strip():
        pil_img, imeta = add_info_banner(
            pil_img,
            info_text,
            position=info_pos or "bottom-bar",
            style=info_style or "merqonn",
            y_pct=info_y,
            return_meta=True,
        )
        boxes["info"] = imeta
    buf = io.BytesIO()
    pil_img.save(buf, format="JPEG", quality=92)
    out = buf.getvalue()
    if return_boxes:
        return out, boxes
    return out


def decode_ean_from_bytes(img_bytes):
    img = cv2.imdecode(np.frombuffer(img_bytes, np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        return None, "Bild konnte nicht gelesen werden."
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    barcodes = decode(gray) or decode(cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8)).apply(gray))
    if barcodes:
        return barcodes[0].data.decode("utf-8"), None
    return None, "Kein Barcode erkannt – bitte näher oder schärfer ins Bild halten."


def trigger_remote_capture(mode, timeout=10.0):
    if not is_camera_online():
        return None, "Das iPhone 7 ist aktuell nicht mit /kamera verbunden."
    with capture_request_lock:
        cmd_id = str(uuid.uuid4())
        capture_event.clear()
        with cam_lock:
            cam_state["pending_cmd"] = {"id": cmd_id, "mode": mode}
            cam_state["capture_cmd_id"] = None
            cam_state["capture_bytes"] = None
        got = capture_event.wait(timeout=timeout)
        with cam_lock:
            cam_state["pending_cmd"] = None
            if got and cam_state["capture_cmd_id"] == cmd_id and cam_state["capture_bytes"]:
                return cam_state["capture_bytes"], None
        return None, "Zeitüberschreitung – ist Safari auf dem iPhone im Vordergrund?"


# =====================================================================
# OBERFLÄCHE: GEFÜHRTER ASSISTENT (SCHRITTE 1–9 + 1&1-UPLOAD)
# =====================================================================
WIZARD_HTML = r"""<!DOCTYPE html>
<html lang="de">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>MerQonn Fotostudio</title>
<style>
  * { box-sizing: border-box; }
  body { font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; margin: 0; padding: 20px; background: #121214; color: #f5f5f7; }
  .wrap { max-width: 1120px; margin: 0 auto; }
  header { display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 12px; margin-bottom: 16px; }
  h1 { margin: 0; font-size: 24px; }
  .stepper { display: flex; gap: 8px; flex-wrap: wrap; }
  .step-pill { padding: 7px 14px; border-radius: 999px; font-size: 13px; font-weight: 600; background: #222226; color: #8e8e93; border: 1px solid #323238; cursor: pointer; }
  .step-pill.active { background: #0a84ff; color: #fff; border-color: #0a84ff; }
  .step-pill.done { background: rgba(48,209,88,0.16); color: #30d158; border-color: rgba(48,209,88,0.4); }
  .card { background: #1e1e22; border: 1px solid #303036; border-radius: 14px; padding: 18px; margin-bottom: 16px; }
  .grid { display: grid; grid-template-columns: 1.1fr 0.9fr; gap: 18px; align-items: start; }
  @media (max-width: 860px) { .grid { grid-template-columns: 1fr; } }
  .row { display: flex; gap: 10px; align-items: center; flex-wrap: wrap; }
  input[type="text"], input[type="password"], select { padding: 10px 12px; border-radius: 9px; border: 1px solid #44444a; background: #121214; color: #fff; font-size: 14px; }
  .btn { border: none; border-radius: 10px; padding: 11px 16px; font-size: 14px; font-weight: 600; cursor: pointer; display: inline-flex; align-items: center; gap: 7px; }
  .btn:disabled { opacity: 0.4; cursor: not-allowed; }
  .btn-blue { background: #0a84ff; color: #fff; }
  .btn-green { background: #30d158; color: #08200f; }
  .btn-dark { background: #2c2c30; color: #f5f5f7; border: 1px solid #44444a; }
  .btn-red { background: rgba(255,69,58,0.18); color: #ff6961; border: 1px solid rgba(255,69,58,0.4); }
  .badge { padding: 4px 10px; border-radius: 999px; font-size: 12px; font-weight: 600; background: #2c2c30; color: #a1a1a6; }
  .badge.on { background: rgba(48,209,88,0.16); color: #30d158; }
  .viewfinder { width: 100%; aspect-ratio: 4/3; background: #0b0b0d; border: 1px solid #303036; border-radius: 12px; overflow: hidden; display: flex; align-items: center; justify-content: center; margin-bottom: 10px; }
  .viewfinder img { width: 100%; height: 100%; object-fit: contain; display: none; }
  .vf-hint { text-align: center; color: #8e8e93; font-size: 13px; padding: 16px; line-height: 1.6; }
  .url-chip { display: inline-block; margin-top: 6px; padding: 5px 10px; border-radius: 8px; background: #18181b; border: 1px solid #3a3a40; color: #64d2ff; font-family: monospace; user-select: all; }
  .preview-box { min-height: 280px; background: #141417; border: 1px solid #303036; border-radius: 12px; display: flex; flex-direction: column; align-items: center; justify-content: center; padding: 12px; text-align: center; }
  .preview-box img { max-width: 100%; max-height: 400px; border-radius: 8px; display: none; background: #fff; }
  .preview-stage { position: relative; display: none; line-height: 0; max-width: 100%; user-select: none; -webkit-user-select: none; overflow: hidden; border-radius: 8px; }
  .preview-stage img { display: block; max-width: 100%; max-height: 400px; width: auto; height: auto; border-radius: 8px; background: #fff; pointer-events: none; }
  .drag-handle { position: absolute; box-sizing: border-box; border: 2px dashed transparent; cursor: grab; touch-action: none; display: none; align-items: center; justify-content: center; text-align: center; font-weight: 700; line-height: 1; white-space: nowrap; color: #fff; transition: border-color 0.12s; }
  .drag-handle:hover { border-color: rgba(10,132,255,0.95); background: rgba(10,132,255,0.10); }
  .drag-handle.dragging { cursor: grabbing; border: 2px solid #fff; box-shadow: 0 4px 16px rgba(0,0,0,0.45); }
  .drag-tip { display: none; font-size: 12px; color: #64d2ff; margin-top: 8px; }
  .bg-toggle { display: inline-flex; gap: 6px; align-items: center; flex-wrap: wrap; }
  .bg-pill { display: inline-flex; align-items: center; gap: 6px; padding: 6px 12px; border-radius: 999px; border: 1px solid #44444a; background: #26262b; color: #e5e5ea; font-size: 13px; font-weight: 600; cursor: pointer; user-select: none; }
  .bg-pill input { display: none; }
  .bg-pill .dot { width: 12px; height: 12px; border-radius: 50%; border: 1px solid rgba(255,255,255,0.55); display: inline-block; }
  .bg-pill .dot-magenta { background: #e6007e; }
  .bg-pill .dot-black { background: #141416; }
  .bg-pill .dot-none { background: linear-gradient(135deg,#8e8e93 50%,#3a3a3c 50%); }
  .bg-pill.active { border-color: #0a84ff; background: rgba(10,132,255,0.25); color: #fff; }
  .bg-label { font-size: 12px; color: #a1a1a6; margin-right: 4px; }
  .img-size-badge { display: none; margin-top: 8px; padding: 4px 10px; border-radius: 999px; background: #222226; border: 1px solid #3c3c44; color: #d1d1d6; font-size: 12px; font-weight: 600; font-variant-numeric: tabular-nums; line-height: 1.4; }
  .img-size-badge.scaled { border-color: rgba(10,132,255,0.45); color: #64d2ff; background: rgba(10,132,255,0.12); }
  .decision-box { margin-top: 12px; padding: 12px; border-radius: 10px; background: #25252a; border: 1px solid #3c3c44; display: none; }
  .thumbs { display: flex; flex-wrap: wrap; gap: 10px; margin-top: 10px; }
  .thumb { position: relative; width: 96px; border-radius: 8px; overflow: hidden; border: 1px solid #3c3c44; background: #121214; text-align: center; font-size: 11px; color: #a1a1a6; }
  .thumb img { width: 96px; height: 96px; object-fit: cover; display: block; background: #fff; }
  .thumb-foot { display: flex; justify-content: space-between; align-items: center; padding: 3px 5px; }
  .thumb-del { border: none; background: rgba(255,69,58,0.22); color: #ff6961; border-radius: 5px; padding: 2px 6px; font-size: 11px; cursor: pointer; font-weight: 700; }
  .thumb-del:hover { background: rgba(255,69,58,0.45); color: #fff; }
  .alert { padding: 12px 14px; border-radius: 10px; background: rgba(255,159,10,0.14); border: 1px solid rgba(255,159,10,0.4); color: #ffd08a; margin-top: 12px; font-size: 14px; }
  .info { font-size: 13px; color: #a1a1a6; margin-top: 6px; }
  .status { font-size: 13px; color: #30d158; font-weight: 600; margin-top: 8px; min-height: 18px; }
  .step-section { display: none; }
  .step-section.active { display: block; }
  .chip { padding: 5px 10px; border-radius: 999px; border: 1px solid #44444a; background: #28282d; color: #d1d1d6; font-size: 12px; cursor: pointer; }
  .chip:hover { border-color: #0a84ff; color: #fff; }
  .queue-list { display: flex; flex-direction: column; gap: 8px; margin-top: 10px; }
  .queue-item { display: flex; justify-content: space-between; align-items: center; gap: 10px; flex-wrap: wrap; padding: 10px 12px; border-radius: 10px; background: #16161a; border: 1px solid #32323a; cursor: pointer; }
  .queue-item:hover { border-color: #0a84ff; background: #1c222d; }
  .queue-item.selected { border-color: #30d158; background: rgba(48,209,88,0.10); }
  .queue-meta { font-size: 12px; color: #a1a1a6; margin-top: 2px; }
  input[type="file"] { display: none; }

  /* --- Stage 2 --- */
  .s2-modal-bg { position:fixed; inset:0; background:rgba(0,0,0,0.72); display:none; align-items:center; justify-content:center; z-index:9999; padding:16px; }
  .s2-modal { background:#1c1c1e; border:1px solid #3a3a40; border-radius:14px; max-width:560px; width:100%; padding:20px; color:#f5f5f7; }
  .s2-field { margin-bottom:10px; }
  .s2-field label { display:block; font-size:12px; color:#a1a1a6; margin-bottom:4px; }
  .s2-field input, .s2-field select, .s2-field textarea { width:100%; box-sizing:border-box; background:#2c2c30; border:1px solid #44444a; color:#fff; border-radius:8px; padding:8px 10px; font-size:14px; font-family:inherit; }
  .s2-table { width:100%; border-collapse:collapse; font-size:13px; margin-top:10px; }
  .s2-table th, .s2-table td { padding:8px 10px; border-bottom:1px solid #323238; text-align:left; }
  .s2-table th { color:#a1a1a6; font-weight:600; }
  .s5-photos { border:0; cursor:pointer; text-decoration:underline; text-underline-offset:2px; }
  .s5-photos:hover { outline:1px solid currentColor; }
  .s2-tag { display:inline-block; padding:2px 7px; border-radius:999px; font-size:11px; font-weight:600; }
  .s2-ok { background:rgba(48,209,88,0.18); color:#30d158; }
  .s2-wait { background:rgba(255,208,138,0.15); color:#ffd08a; }
  .s2-thumb-grid { display:flex; flex-wrap:wrap; gap:10px; margin-top:10px; }
  .s2-thumb { background:#25252a; border:1px solid #3c3c44; border-radius:8px; padding:6px; text-align:center; width:110px; font-size:12px; }
  .s2-thumb img { width:96px; height:96px; object-fit:contain; background:#fff; border-radius:6px; display:block; margin:0 auto 5px; }
</style>
</head>
<body>
<div class="wrap">
  <header>
    <div>
      <h1>📸 MerQonn Fotostudio</h1>
      <div id="activeArticleBar" class="info">Kein Artikel geladen</div>
    </div>
    <div class="stepper">
      <button class="step-pill active" id="pill-1" onclick="goStep(1)">1. Artikel &amp; Prüfung</button>
      <button class="step-pill" id="pill-2" onclick="goStep(2)">2. Hauptfoto (01)</button>
      <button class="step-pill" id="pill-3" onclick="goStep(3)">3. Galerie, Zusatzfotos &amp; KI</button>
      <button type="button" class="step-pill" id="pill-4" onclick="goStep(4)">4. Textbesprechung</button>
      <button type="button" class="step-pill" id="pill-5" onclick="goStep(5)">5. Übersicht &amp; Export</button>
      <button type="button" class="btn btn-dark" style="padding:6px 12px; font-size:13px; margin-left:auto;" onclick="openAiSettings()">⚙️ KI-Einstellungen</button>
    </div>
  </header>

  <!-- SCHRITT 1: ARTIKEL SCANNEN / PRÜFEN -->
  <div id="step-1" class="step-section active">
    <div class="card" style="padding:14px 18px;">
      <div class="row" style="justify-content:space-between;">
        <div>
          <strong style="font-size:14px;">Datenbasis (<code>shared/latest_flour.csv</code>)</strong>
          <div id="flourCsvStatus" class="info" style="margin-top:3px;">Prüfe aktuelle flour-CSV…</div>
        </div>
        <div>
          <label for="flourCsvInput" class="btn btn-dark">📄 Neue flour-CSV einlesen</label>
          <input type="file" id="flourCsvInput" accept=".csv,text/csv" onchange="uploadFlourCsv(this)">
        </div>
      </div>
    </div>
    <div class="card">
      <div class="row" style="justify-content:space-between;">
        <div>
          <h2 style="margin:0; font-size:18px;">📋 Fotoliste &amp; Warteschlange <span id="queueCountBadge" class="badge">0</span></h2>
          <div class="info">Fotolisten und Freigaben aus dem Planer · Artikel zum Laden anklicken. <span id="queueStatus"></span></div>
        </div>
        <button class="btn btn-dark" style="padding:7px 12px; font-size:13px;" onclick="loadFotostudioQueue()">🔄 Warteschlange aktualisieren</button>
      </div>
      <div id="fotostudioQueueList" class="queue-list"><div class="info">Lade Warteschlange…</div></div>
    </div>
    <div class="card">
      <h2 style="margin-top:0; font-size:18px;">Schritt 1: Artikel-Prüfung (manuell / EAN-Scan)</h2>
      <div class="row">
        <input type="text" id="artQuery" placeholder="z. B. 10833 oder EAN scannen" style="min-width:260px; font-size:17px; font-weight:600;">
        <button class="btn btn-blue" onclick="checkArticle()">🔍 Artikel prüfen</button>
        <button class="btn btn-green" id="scanEanBtn" onclick="remoteScanEan()" disabled>📷 EAN per iPhone scannen</button>
        <span id="camBadgeTop" class="badge">iPhone offline</span>
      </div>
      <div id="checkResult"></div>
    </div>
  </div>

  <!-- SCHRITT 2: HAUPTFOTO -->
  <div id="step-2" class="step-section">
    <div class="grid">
      <div class="card">
        <div class="row" style="justify-content:space-between; margin-bottom:10px;">
          <strong>Live-Sucher (iPhone 7)</strong>
          <span id="camBadge" class="badge">Warte auf Kamera…</span>
        </div>
        <div class="viewfinder">
          <img id="liveImg" alt="Livebild">
          <div id="vfHint" class="vf-hint">
            Auf dem iPhone 7 in Safari öffnen:<br>
            <span class="url-chip">{{ camera_url }}</span><br>
            und <strong>„▶ Kamera starten“</strong> tippen.
          </div>
        </div>
        <div class="row" style="margin-bottom:8px;">
          <span style="font-size:13px; color:#a1a1a6;">Zoom:</span>
          <input type="range" id="zoomSlider" min="1.0" max="3.0" step="0.1" value="1.0" style="flex:1;" oninput="setZoom(this.value)">
          <span id="zoomVal" style="font-size:13px; color:#64d2ff; min-width:38px;">1.0×</span>
        </div>
        <div class="row" style="margin-bottom:10px;">
          <span class="bg-label">Hintergrund (Freisteller):</span>
          <div class="bg-toggle">
            <label class="bg-pill"><input type="radio" name="bgMode" value="none" onchange="onMainBgChange()"><span class="dot dot-none"></span>Weiß / Original</label>
            <label class="bg-pill active"><input type="radio" name="bgMode" value="magenta" checked onchange="onMainBgChange()"><span class="dot dot-magenta"></span>Magenta</label>
            <label class="bg-pill"><input type="radio" name="bgMode" value="black" onchange="onMainBgChange()"><span class="dot dot-black"></span>Schwarz</label>
          </div>
        </div>

        <div class="row">
          <button class="btn btn-blue" id="takeMainBtn" onclick="takeMainPhoto()" disabled style="flex:1;">📸 Hauptfoto aufnehmen</button>
          <label for="mainFileInput" class="btn btn-dark">📁 Datei</label>
          <input type="file" id="mainFileInput" accept="image/*" onchange="uploadMainFile(this)">
        </div>
      </div>

      <div class="card">
        <strong>Vorschau Hauptfoto (01.webp)</strong>
        <div style="padding:12px 0">
          <button class="btn btn-blue" onclick="loadSavedCleanMain()">Vorschau aus Bild 02 ab 2 Stück</button>
          <label>Identische Artikel im Hauptbild
            <input id="photoCopies" type="number" min="1" max="100" step="1" value="1" autocomplete="off" style="width:85px" oninput="scheduleMainRender()">
          </label>
          <div class="info">Für Mengenbilder muss Bild 02 genau ein Stück zeigen. Das neue Bild ersetzt Bild 01. Bild 02 bleibt erhalten. Bei 20 Stück entstehen vier Reihen zu fünf.</div>
        </div>
        <div class="preview-box" style="margin-top:10px;">
          <div id="mainEmpty" class="info">
            Produkt mittig auflegen und <strong>Hauptfoto aufnehmen</strong>.
            <div style="margin-top:10px;">
              <button class="btn btn-dark" onclick="loadSavedCleanMain()" style="padding:8px 12px; font-size:13px;">🔁 Gespeichertes Hauptfoto nachbearbeiten</button>
            </div>
          </div>
          <div id="mainStage" class="preview-stage">
            <img id="mainPreview" alt="Hauptfoto Vorschau">
            <img id="mainCleanImg" alt="Freisteller" style="display:none;">
            <div id="badgeHandle" class="drag-handle" title="Mengen-Stempel mit der Maus verschieben"></div>
            <div id="infoHandle" class="drag-handle" title="Hinweis-Balken hoch/runter ziehen"></div>
          </div>
          <div id="mainSize" class="img-size-badge"></div>
          <div id="dragTip" class="drag-tip">💡 Mengen-Stempel frei ziehen · Hinweis-Balken hoch/runter ziehen (oder unten feste Position wählen)</div>
        </div>

        <div style="margin-top:12px; padding:12px; border-radius:10px; background:#25252a; border:1px solid #3c3c44;">
          <div style="font-weight:600; font-size:13px; margin-bottom:8px;">Für eBay ohne Einblendungen fotografieren. Menge im Titel und Versand in den Versandangaben nennen.</div>

          <div style="font-size:12px; color:#a1a1a6; margin-bottom:4px;">Mengen-Stempel (nur für andere Kanäle)</div>
          <div class="row" style="margin-bottom:6px;">
            <input type="text" id="badgeText" autocomplete="off" placeholder="z. B. 24× (leer = aus)" style="width:155px;" oninput="scheduleMainRender()">
            <select id="badgePos" onchange="onBadgePosChange()">
              <option value="top-right" selected>Oben rechts</option>
              <option value="top-left">Oben links</option>
              <option value="middle-right">Mitte rechts</option>
              <option value="middle-left">Mitte links</option>
              <option value="bottom-right">Unten rechts</option>
              <option value="bottom-left">Unten links</option>
              <option value="custom">Frei (X/Y)</option>
            </select>
            <select id="badgeStyle" onchange="scheduleMainRender()">
              <option value="merqonn" selected>MerQonn</option>
              <option value="dark">Dunkel</option>
            </select>
          </div>
          <div id="badgeCustomWrap" style="display:none; margin-bottom:8px;">
            <div class="row" style="font-size:12px; color:#a1a1a6;">
              <span style="min-width:18px;">X:</span>
              <input type="range" id="badgeX" min="0" max="100" value="100" style="flex:1;" oninput="onCustomSlider()">
              <span id="badgeXVal" style="min-width:34px; color:#64d2ff;">100%</span>
              <span style="min-width:18px;">Y:</span>
              <input type="range" id="badgeY" min="0" max="100" value="0" style="flex:1;" oninput="onCustomSlider()">
              <span id="badgeYVal" style="min-width:34px; color:#64d2ff;">0%</span>
            </div>
          </div>

          <div style="font-size:12px; color:#a1a1a6; margin-bottom:4px; margin-top:8px;">Hinweis-Balken (nur für andere Kanäle)</div>
          <div class="row" style="margin-bottom:6px;">
            <input type="text" id="infoText" value="" autocomplete="off" placeholder="leer = aus" style="flex:1; min-width:180px;" oninput="scheduleMainRender()">
            <select id="infoPos" onchange="onInfoPosChange()">
              <option value="bottom-bar" selected>Unten</option>
              <option value="top-bar">Oben</option>
              <option value="middle-bar">Mitte</option>
              <option value="custom">Frei (Y)</option>
            </select>
            <select id="infoStyle" onchange="scheduleMainRender()">
              <option value="merqonn" selected>MerQonn</option>
              <option value="dark">Dunkel</option>
            </select>
          </div>
          <div id="infoCustomWrap" style="display:none;">
            <div class="row" style="font-size:12px; color:#a1a1a6;">
              <span style="min-width:18px;">Y:</span>
              <input type="range" id="infoY" min="0" max="100" value="100" style="flex:1;" oninput="onCustomSlider()">
              <span id="infoYVal" style="min-width:34px; color:#64d2ff;">100%</span>
            </div>
          </div>
        </div>

        <label id="keepMainRow" hidden><input type="checkbox" id="keepMain" checked> Bisheriges Hauptbild als Bild 2 behalten</label>
        <div id="mainStatus" class="status"></div>
        <div id="mainDecision" class="decision-box">
          <div style="font-weight:600; margin-bottom:10px;">Soll dieses Bild als Hauptfoto (01.webp) gespeichert werden?</div>
          <div class="row">
            <button class="btn btn-green" onclick="confirmMainPhoto()">✅ Ja, speichern &amp; weiter zu Zusatzfotos</button>
            <button class="btn btn-red" onclick="discardMainPhoto()">🔄 Nein, neu aufnehmen</button>
          </div>
        </div>
      </div>
    </div>
  </div>

  <!-- SCHRITT 3: ZUSATZFOTOS & KI-ABFRAGE -->
  <div id="step-3" class="step-section">
    <div class="card" id="supplierGallery" hidden style="margin-bottom:14px"></div>
    <div class="grid">
      <div class="card">
        <div class="row" style="justify-content:space-between; margin-bottom:10px;">
          <strong>Zusatzfoto aufnehmen (für KI oder direkt)</strong>
          <span id="camBadge3" class="badge">Warte auf Kamera…</span>
        </div>
        <div class="viewfinder">
          <img id="liveImg3" alt="Livebild">
          <div id="vfHint3" class="vf-hint">iPhone-Livebild erscheint hier, sobald verbunden.</div>
        </div>
        <div class="row" style="margin-bottom:8px;">
          <span style="font-size:13px; color:#a1a1a6;">Zoom:</span>
          <input type="range" id="zoomSlider3" min="1.0" max="3.0" step="0.1" value="1.0" style="flex:1;" oninput="setZoom(this.value)">
          <span id="zoomVal3" style="font-size:13px; color:#64d2ff; min-width:38px;">1.0×</span>
        </div>
        <div class="row" style="margin-bottom:10px;">
          <span class="bg-label">Hintergrund (Zusatzfoto):</span>
          <div class="bg-toggle">
            <label class="bg-pill active"><input type="radio" name="extraBgMode" value="none" checked onchange="onExtraBgChange()"><span class="dot dot-none"></span>Original</label>
            <label class="bg-pill"><input type="radio" name="extraBgMode" value="white" onchange="onExtraBgChange()"><span class="dot dot-none"></span>Weiß / Original</label>
            <label class="bg-pill"><input type="radio" name="extraBgMode" value="magenta" onchange="onExtraBgChange()"><span class="dot dot-magenta"></span>Magenta</label>
            <label class="bg-pill"><input type="radio" name="extraBgMode" value="black" onchange="onExtraBgChange()"><span class="dot dot-black"></span>Schwarz</label>
          </div>
        </div>
        <div class="row">
          <button class="btn btn-blue" id="takeExtraBtn" onclick="takeExtraPhoto()" disabled style="flex:1;">📷 Zusatzfoto aufnehmen</button>
          <label for="extraFileInput" class="btn btn-dark">📁 Datei</label>
          <input type="file" id="extraFileInput" accept="image/*" onchange="uploadExtraFile(this)">
        </div>

        <div style="margin-top:14px; padding-top:12px; border-top:1px solid #303036;">
          <div class="row" style="justify-content:space-between;">
            <strong style="font-size:14px;">Gespeicherte Fotos dieses Artikels</strong>
            <button class="btn btn-green" style="padding:7px 12px; font-size:13px;" onclick="uploadArticleToSftp()">☁️ Auf 1&amp;1 hochladen</button>
          </div>
          <div id="galleryThumbs" class="thumbs"></div>
          <div id="sftpStatus" class="status"></div>
        </div>
      </div>



      <div class="card">
        <strong>Entscheidung für dieses Zusatzfoto</strong>
        <div class="preview-box" style="margin-top:10px;">
          <div id="extraEmpty" class="info">Nimm links ein Zusatzfoto auf – danach fragt das Studio, ob es mit KI bearbeitet oder direkt gespeichert werden soll.</div>
          <img id="extraPreview" alt="Zusatzfoto Vorschau">
          <div id="extraSize" class="img-size-badge"></div>
        </div>
        <div id="extraStatus" class="status"></div>

        <div id="extraBadgePanel" style="margin-top:10px; padding:12px; border-radius:10px; background:#25252a; border:1px solid #3c3c44;">
          <div class="row" style="justify-content:space-between; margin-bottom:6px;">
            <span style="font-weight:600; font-size:13px;">Hinweis-Stempel (nur für andere Kanäle)</span>
            <label style="font-size:12px; color:#e5e5ea; display:inline-flex; align-items:center; gap:6px; cursor:pointer;">
              <input type="checkbox" id="extraBadgeEnabled" autocomplete="off" onchange="syncExtraBadge()"> Einblenden
            </label>
          </div>
          <textarea id="extraBadgeText" rows="2" placeholder="Ein Hinweis pro Zeile (leer = aus)" style="width:100%; box-sizing:border-box; padding:8px 10px; border-radius:8px; border:1px solid #44444a; background:#121214; color:#fff; font-size:13px; resize:vertical; font-family:inherit;" oninput="syncExtraBadge()"></textarea>
          <div class="row" style="margin-top:8px; gap:6px; flex-wrap:wrap;">
            <span style="font-size:12px; color:#a1a1a6;">Position:</span>
            <button type="button" class="chip" onclick="setExtraBadgePreset('tl')">Oben links</button>
            <button type="button" class="chip" onclick="setExtraBadgePreset('tr')">Oben rechts</button>
            <button type="button" class="chip" onclick="setExtraBadgePreset('bl')">Unten links</button>
            <button type="button" class="chip" onclick="setExtraBadgePreset('br')">Unten rechts</button>
            <span id="extraBadgePosLabel" style="font-size:11px; color:#64d2ff; margin-left:auto;">Oben links</span>
          </div>
        </div>

        <div id="extraDecision" class="decision-box">
          <div style="font-weight:600; margin-bottom:8px;">Soll dieses Foto mit KI (Szenenfoto) bearbeitet werden?</div>
          <div class="row" style="margin-bottom:8px;">
            <button class="chip" onclick="setScene('Heller Holztisch bei natuerlichem Tageslicht')">Holztisch</button>
            <button class="chip" onclick="setScene('Gemuetlicher Spieleabend am Holztisch, warmes Licht')">Spieleabend</button>
            <button class="chip" onclick="setScene('Handwerker-Werkbank aus Holz, aufgeraeumt')">Werkbank</button>
          </div>
          <input type="text" id="sceneHint" placeholder="Szenen-Wunsch (optional)" style="width:100%; margin-bottom:10px;">
          <div class="row">
            <button class="btn btn-blue" id="aiGenBtn" onclick="generateAiForExtra()">✨ Ja, mit KI bearbeiten</button>
            <button class="btn btn-green" id="directSave" onclick="saveExtraNow(false)">💾 Nein, direkt speichern</button>
            <button class="btn btn-red" onclick="discardExtra()">🗑️ Verwerfen</button>
          </div>
        </div>

        <div id="aiDecision" class="decision-box">
          <div style="font-weight:600; margin-bottom:8px;">KI-Szenenfoto gefällt Dir?</div>
          <div class="row">
            <button class="btn btn-green" onclick="saveExtraNow(true)">✅ Ja, als WebP speichern</button>
            <button class="btn btn-blue" onclick="generateAiForExtra()">🔄 Neu generieren</button>
            <button class="btn btn-red" onclick="discardExtra()">🗑️ Verwerfen</button>
          </div>
        </div>
      </div>
    </div>
  </div>
</div>

<script>
let currentStep = 1;
let currentArt = null;
let camOnline = false;
let previewRunning = false;
let pendingMainId = null;
let pendingExtraId = null;
let pendingAiId = null;

function esc(s){ return String(s ?? '').replace(/[&<>"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c])); }
function setScene(t){ document.getElementById('sceneHint').value = t; }

function goStep(n) {
  const activeArt = window.currentArt || currentArt;
  if (n > 1 && n < 5 && !activeArt) { alert('Bitte zuerst in Schritt 1 einen Artikel prüfen/laden.'); return; }
  if (activeArt && activeArt !== currentArt && pendingMainId) discardMainPhoto();
  if (activeArt) { currentArt = activeArt; window.currentArt = activeArt; }
  currentStep = n;
  [1,2,3,4,5].forEach(i => {
    const sec = document.getElementById('step-' + i);
    const pill = document.getElementById('pill-' + i);
    if (sec) sec.classList.toggle('active', i === n);
    if (pill) pill.classList.toggle('active', i === n);
  });
  if (n === 1) { loadFlourStatus(); loadFotostudioQueue(); }
  if (n === 3) refreshGallery();
}

async function loadFlourStatus() {
  const el = document.getElementById('flourCsvStatus');
  if (!el) return;
  try {
    const d = await (await fetch('/api/flour/status')).json();
    if (d.exists) {
      el.style.color = '#30d158';
      el.textContent = `✓ Aktiv: ${d.articles} Artikel (${d.bundles} Bundles) · Stand: ${d.updated_at} (${d.size_kb} KB)`;
    } else {
      el.style.color = '#ffd08a';
      el.textContent = '⚠️ Noch keine flour-CSV hinterlegt – bitte rechts einlesen.';
    }
  } catch (e) {
    el.style.color = '#ff6961';
    el.textContent = 'CSV-Status konnte nicht gelesen werden.';
  }
}

async function uploadFlourCsv(input) {
  const file = input.files && input.files[0];
  if (!file) return;
  const el = document.getElementById('flourCsvStatus');
  el.style.color = '#64d2ff';
  el.textContent = 'Lese ' + file.name + ' ein…';
  const fd = new FormData();
  fd.append('csv', file);
  try {
    const r = await fetch('/api/flour/upload', { method: 'POST', body: fd });
    const d = await r.json();
    if (d.success) {
      el.style.color = '#30d158';
      el.textContent = `✓ Eingelesen: ${d.articles} Artikel (${d.bundles} Bundles) · Stand: ${d.updated_at} (${d.size_kb} KB)`;
      if (document.getElementById('artQuery').value.trim()) checkArticle();
    } else {
      el.style.color = '#ff6961';
      el.textContent = '⚠️ ' + (d.error || 'CSV ungültig.');
    }
  } catch (e) {
    el.style.color = '#ff6961';
    el.textContent = 'Verbindungsfehler beim CSV-Upload.';
  } finally {
    input.value = '';
  }
}

async function loadFotostudioQueue() {
  const box = document.getElementById('fotostudioQueueList');
  const badge = document.getElementById('queueCountBadge');
  if (!box) return;
  try {
    const status = document.getElementById('queueStatus');
    status.textContent = 'Wird aktualisiert …';
    const response = await fetch('/api/queue', {cache: 'no-store'});
    const d = await response.json();
    if (!response.ok || !d.success) throw new Error('queue');
    status.textContent = 'Geprüft um ' + new Date().toLocaleTimeString('de-DE');
    const items = d.items || [];
    if (badge) badge.textContent = items.length + ' Artikel';
    if (!items.length) {
      box.innerHTML = '<div class="info">Keine offenen Fotoaufträge.</div>';
      return;
    }
    box.innerHTML = items.map(it => {
      const selCls = (String(currentArt || '') === String(it.artikel_nr)) ? ' selected' : '';
      const vkTxt = it.ebay_vk > 0 ? (Number(it.ebay_vk).toFixed(2).replace('.', ',') + ' €') : '—';
      const photoTag = `<span class="badge${it.photo_count > 0 ? ' on' : ''}">${it.photo_count} Foto(s)</span>`;
      const textTag = `<span class="badge${it.has_text ? ' on' : ''}">${it.has_text ? '✓ Text' : 'Text offen'}</span>`;
      return `
        <div class="queue-item${selCls}" onclick="selectQueueArticle('${esc(it.artikel_nr)}', ${Number(it.ebay_qty || 1)})">
          <div>
            <strong>#${esc(it.artikel_nr)}</strong> · ${esc(it.bezeichnung || '(ohne Bezeichnung)')}
            <div class="queue-meta">Menge: ${esc(it.ebay_qty || 1)}× · Plan-VK: ${esc(vkTxt)} · EAN: ${esc(it.ean || '—')} · Freigegeben: ${esc(it.released_at || '—')}</div>
          </div>
          <div class="row">
            ${photoTag}
            ${textTag}
            <button type="button" class="btn btn-dark" style="padding:5px 9px; font-size:12px;" onclick="removeFromQueue('${esc(it.artikel_nr)}', event)">✓ Erledigt</button>
          </div>
        </div>`;
    }).join('');
  } catch (e) {
    document.getElementById('queueStatus').textContent = 'Aktualisierung fehlgeschlagen.';
    box.innerHTML = '<div class="info" style="color:#ff6961;">Warteschlange konnte nicht geladen werden.</div>';
  }
}

async function selectQueueArticle(artNr, qty) {
  const input = document.getElementById('artQuery');
  if (input) input.value = artNr;
  await checkArticle();
  if (currentArt === artNr && qty >= 1 && qty <= 100) {
    document.getElementById('photoCopies').value = qty;
    scheduleMainRender();
  }
  loadFotostudioQueue();
}

async function removeFromQueue(artNr, ev) {
  if (ev) ev.stopPropagation();
  await fetch('/api/queue/remove', {
    method: 'POST',
    headers: {'Content-Type':'application/json'},
    body: JSON.stringify({ artikel_nr: artNr }),
  });
  loadFotostudioQueue();
}

let articleRevision = 0;
async function checkArticle(expected = null) {
  const revision = ++articleRevision;
  const q = document.getElementById('artQuery').value.trim();
  if (!q) return;
  const res = await fetch('/api/article/check?q=' + encodeURIComponent(q));
  const d = await res.json();
  if (revision !== articleRevision) return false;
  if (typeof expected === 'string' && expected !== d.artikel_nr) throw Error('Artikelnummer stimmt nicht überein.');
  if (currentArt !== d.artikel_nr) {
    discardExtra();
    if (pendingMainId) discardMainPhoto();
  }
  document.getElementById('keepMainRow').hidden = !d.images.includes('01.webp');
  document.getElementById('keepMain').checked = true;
  currentArt = d.artikel_nr;
  window.currentArt = currentArt;
  document.getElementById('activeArticleBar').innerHTML =
    'Aktiver Artikel: <strong>#' + esc(d.artikel_nr) + '</strong>' +
    (d.flour ? (' · ' + esc(d.flour.bezeichnung) + ' (Basis-EAN: ' + esc(d.flour.ean || '—') + ')') : ' (nicht in latest_flour.csv)');
  document.getElementById('photoCopies').value = 1;
  document.getElementById('badgeText').value = '';
  document.getElementById('infoText').value = '';
  document.getElementById('extraBadgeEnabled').checked = false;
  document.getElementById('extraBadgeText').value = '';
  syncExtraBadge();
  const box = document.getElementById('checkResult');
  if (d.images.length > 0) {
    box.innerHTML =
      '<div class="alert">⚠️ Artikel <strong>#' + esc(d.artikel_nr) + '</strong> wurde bereits bearbeitet (' + d.images.length + ' Foto(s): ' + esc(d.images.join(', ')) + '). Möchtest Du etwas ergänzen?' +
      '<div class="row" style="margin-top:10px;">' +
      '<button class="btn btn-green" onclick="goStep(3)">➕ Zusatzfotos ergänzen</button>' +
      '<button class="btn btn-blue" onclick="goStep(2)">📸 Hauptfoto neu aufnehmen</button>' +
      '</div></div>';
  } else {
    box.innerHTML =
      '<div class="status" style="margin-top:12px;">✓ Neuer Artikel #' + esc(d.artikel_nr) + ' – noch keine Fotos vorhanden.</div>' +
      '<div class="row" style="margin-top:10px;"><button class="btn btn-green" onclick="goStep(2)">➡️ Weiter zu Schritt 2: Hauptfoto aufnehmen</button></div>';
  }
  if (d.scene_count) {
    box.insertAdjacentHTML('beforeend', '<button class="btn btn-blue" style="margin-top:12px" onclick="goStep(3)">Szenenvorlagen öffnen (' + d.scene_count + ')</button>');
  }
  if (d.manufacturer_count) {
    box.insertAdjacentHTML('beforeend', '<button class="btn btn-blue" style="margin-top:12px" onclick="goStep(3)">Pica-Herstellerbilder auswählen (' + d.manufacturer_count + ')</button>');
  }
  return true;
}

async function remoteScanEan() {
  const r = await fetch('/api/remote_scan_ean', { method: 'POST' });
  const d = await r.json();
  if (d.success) {
    document.getElementById('artQuery').value = d.ean;
    checkArticle();
  } else {
    alert(d.error);
  }
}

function setZoom(v) {
  const txt = parseFloat(v).toFixed(1) + '×';
  ['zoomVal', 'zoomVal3'].forEach(id => { const el = document.getElementById(id); if (el) el.textContent = txt; });
  ['zoomSlider', 'zoomSlider3'].forEach(id => { const el = document.getElementById(id); if (el && el.value !== String(v)) el.value = v; });
  fetch('/api/cam/zoom', { method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify({zoom: parseFloat(v)}) });
}

function syncBgPills(name) {
  document.querySelectorAll('input[name="' + name + '"]').forEach(inp => {
    if (inp.parentElement) inp.parentElement.classList.toggle('active', inp.checked);
  });
}

async function onMainBgChange() {
  syncBgPills('bgMode');
  if (!pendingMainId) return;
  const bgMode = document.querySelector('input[name="bgMode"]:checked').value;
  document.getElementById('mainStatus').textContent = 'Stelle neu frei (' + (bgMode === 'black' ? 'Schwarz' : (bgMode === 'none' ? 'Original' : 'Magenta')) + ')...';
  const r = await fetch('/api/recut/main', {
    method: 'POST',
    headers: {'Content-Type':'application/json'},
    body: JSON.stringify({ shot_id: pendingMainId, bgMode, ...getOverlayParams() }),
  });
  const d = await r.json();
  if (d.success) {
    const cleanImg = document.getElementById('mainCleanImg');
    if (cleanImg) cleanImg.src = '/api/clean_preview/' + encodeURIComponent(pendingMainId) + '.jpg?t=' + Date.now();
    const img = document.getElementById('mainPreview');
    img.src = 'data:image/jpeg;base64,' + d.image_b64;
    img.style.display = 'block';
    if (cleanImg) cleanImg.style.display = 'none';
    if (typeof applyOverlayHandles === 'function') applyOverlayHandles(d.boxes);
    document.getElementById('mainStatus').textContent = '✓ Hintergrund neu freigestellt (' + (bgMode === 'black' ? 'Schwarz' : (bgMode === 'none' ? 'Original' : 'Magenta')) + ').';
  } else {
    document.getElementById('mainStatus').textContent = '⚠️ ' + (d.error || 'Freistellung konnte nicht geändert werden.');
  }
}

async function onExtraBgChange() {
  syncBgPills('extraBgMode');
  if (!pendingExtraId || pendingAiId) return;
  const bgMode = document.querySelector('input[name="extraBgMode"]:checked').value;
  const label = bgMode === 'black' ? 'Schwarz' : (bgMode === 'magenta' ? 'Magenta' : (bgMode === 'white' ? 'Weiß / Original' : 'Original'));
  document.getElementById('extraStatus').textContent = 'Aktualisiere Vorschau (' + label + ')...';
  const r = await fetch('/api/recut/extra', {
    method: 'POST',
    headers: {'Content-Type':'application/json'},
    body: JSON.stringify({ shot_id: pendingExtraId, bgMode }),
  });
  const d = await r.json();
  if (d.success) {
    document.getElementById('extraPreview').src = 'data:image/jpeg;base64,' + d.image_b64;
    document.getElementById('extraStatus').textContent = '✓ Ansicht: ' + label + ' – bitte wählen:';
  } else {
    document.getElementById('extraStatus').textContent = '⚠️ ' + (d.error || 'Umschaltung fehlgeschlagen.');
  }
}

async function pollCam() {
  try {
    const d = await (await fetch('/api/cam/status')).json();
    camOnline = d.online;
    ['camBadgeTop','camBadge','camBadge3'].forEach(id => {
      const el = document.getElementById(id);
      if (!el) return;
      el.className = 'badge' + (camOnline ? ' on' : '');
      el.textContent = camOnline ? '● iPhone 7 verbunden' : 'iPhone offline';
    });
    document.getElementById('scanEanBtn').disabled = !camOnline;
    document.getElementById('takeMainBtn').disabled = !camOnline;
    document.getElementById('takeExtraBtn').disabled = !camOnline;
    ['liveImg','liveImg3'].forEach(id => document.getElementById(id).style.display = camOnline ? 'block' : 'none');
    ['vfHint','vfHint3'].forEach(id => document.getElementById(id).style.display = camOnline ? 'none' : 'block');
    if (camOnline && !previewRunning) startPreview();
  } catch (e) {}
}

function startPreview() {
  previewRunning = true;
  (function loop() {
    if (!camOnline) { previewRunning = false; return; }
    const img = new Image();
    img.onload = () => {
      document.getElementById('liveImg').src = img.src;
      document.getElementById('liveImg3').src = img.src;
      setTimeout(loop, 220);
    };
    img.onerror = () => setTimeout(loop, 600);
    img.src = '/api/cam/latest.jpg?t=' + Date.now();
  })();
}
initOverlayDrag();
function updateImageSizeBadge(imgId, badgeId, containerId) {
  const img = document.getElementById(imgId);
  const el = document.getElementById(badgeId);
  if (!img || !el) return;
  const host = containerId ? document.getElementById(containerId) : img;
  if (!host || host.style.display === 'none' || !img.naturalWidth || !img.naturalHeight) {
    el.style.display = 'none';
    el.classList.remove('scaled');
    el.textContent = '';
    return;
  }
  const w = img.naturalWidth;
  const h = img.naturalHeight;
  const ratio = w === h ? 'Quadratisch (1:1)' : (w > h ? 'Querformat' : 'Hochformat');
  let txt = `📐 ${w} × ${h} px · ${ratio}`;
  const isScaled = Math.max(w, h) > 1600;
  if (isScaled) {
    const scale = 1600 / Math.max(w, h);
    const sw = Math.floor(w * scale);
    const sh = Math.floor(h * scale);
    txt += ` → beim Speichern: ${sw} × ${sh} px (WebP)`;
  }
  el.textContent = txt;
  el.classList.toggle('scaled', isScaled);
  el.style.display = 'inline-block';
}

function hideImageSizeBadge(imgId, badgeId) {
  const el = document.getElementById(badgeId);
  if (el) {
    el.style.display = 'none';
    el.classList.remove('scaled');
    el.textContent = '';
  }
  const img = document.getElementById(imgId);
  if (img) img.removeAttribute('src');
}

function initImageSizeDisplay() {
  const pairs = [
    ['mainPreview', 'mainSize', 'mainStage'],
    ['extraPreview', 'extraSize', null],
  ];
  pairs.forEach(([imgId, badgeId, containerId]) => {
    const img = document.getElementById(imgId);
    if (!img) return;
    img.addEventListener('load', () => updateImageSizeBadge(imgId, badgeId, containerId));
    img.addEventListener('error', () => hideImageSizeBadge(imgId, badgeId));
  });
}

initImageSizeDisplay();
setInterval(pollCam, 1200);
pollCam();
loadFlourStatus();
loadFotostudioQueue();

let mainRenderTimer = null;
let lastBadgePreset = 'top-right';
let lastInfoPreset = 'bottom-bar';
const BADGE_PRESET_XY = {
  'top-left': [0, 0],
  'top-right': [100, 0],
  'middle-left': [0, 50],
  'middle-right': [100, 50],
  'bottom-left': [0, 100],
  'bottom-right': [100, 100],
};
const INFO_PRESET_Y = {
  'top-bar': 0,
  'middle-bar': 50,
  'bottom-bar': 100,
};

function getOverlayParams() {
  return {
    copies: document.getElementById('photoCopies').value,
    artikel_nr: currentArt,
    badgeText: document.getElementById('badgeText').value.trim(),
    badgePos: document.getElementById('badgePos').value,
    badgeStyle: document.getElementById('badgeStyle').value,
    badgeX: parseFloat(document.getElementById('badgeX').value),
    badgeY: parseFloat(document.getElementById('badgeY').value),
    infoText: document.getElementById('infoText').value.trim(),
    infoPos: document.getElementById('infoPos').value,
    infoStyle: document.getElementById('infoStyle').value,
    infoY: parseFloat(document.getElementById('infoY').value),
  };
}

function syncSliderLabels() {
  document.getElementById('badgeXVal').textContent = document.getElementById('badgeX').value + '%';
  document.getElementById('badgeYVal').textContent = document.getElementById('badgeY').value + '%';
  document.getElementById('infoYVal').textContent = document.getElementById('infoY').value + '%';
}

function onBadgePosChange() {
  const pos = document.getElementById('badgePos').value;
  if (pos === 'custom') {
    const xy = BADGE_PRESET_XY[lastBadgePreset] || [100, 0];
    document.getElementById('badgeX').value = xy[0];
    document.getElementById('badgeY').value = xy[1];
    syncSliderLabels();
    document.getElementById('badgeCustomWrap').style.display = 'block';
  } else {
    lastBadgePreset = pos;
    document.getElementById('badgeCustomWrap').style.display = 'none';
  }
  scheduleMainRender();
}

function onInfoPosChange() {
  const pos = document.getElementById('infoPos').value;
  if (pos === 'custom') {
    document.getElementById('infoY').value = INFO_PRESET_Y[lastInfoPreset] ?? 100;
    syncSliderLabels();
    document.getElementById('infoCustomWrap').style.display = 'block';
  } else {
    lastInfoPreset = pos;
    document.getElementById('infoCustomWrap').style.display = 'none';
  }
  scheduleMainRender();
}

function onCustomSlider() {
  syncSliderLabels();
  scheduleMainRender();
}

function scheduleMainRender() {
  if (!pendingMainId) return;
  clearTimeout(mainRenderTimer);
  mainRenderTimer = setTimeout(renderMainPreview, 120);
}

async function renderMainPreview() {
  if (!pendingMainId) return;
  clearTimeout(mainRenderTimer);
  const r = await fetch('/api/render/main', {
    method: 'POST',
    headers: {'Content-Type':'application/json'},
    body: JSON.stringify({ shot_id: pendingMainId, ...getOverlayParams() }),
  });
  const d = await r.json();
  if (d.success) {
    const img = document.getElementById('mainPreview');
    img.src = 'data:image/jpeg;base64,' + d.image_b64;
    img.style.display = 'block';
    document.getElementById('mainCleanImg').style.display = 'none';
    applyOverlayHandles(d.boxes);
    document.getElementById('mainStatus').textContent = 'Vorschau aktualisiert (noch nicht gespeichert).';
    return true;
  } else if (d.error) {
    clearHandleGhostStyles();
    document.getElementById('mainCleanImg').style.display = 'none';
    document.getElementById('mainPreview').style.display = 'block';
    document.getElementById('mainStatus').textContent = '⚠️ ' + d.error;
  }
}

async function loadSavedCleanMain() {
  if (!currentArt) return;
  document.getElementById('mainStatus').textContent = 'Lade unbeschrifteten Freisteller...';
  const r = await fetch('/api/load_clean_main', {
    method: 'POST',
    headers: {'Content-Type':'application/json'},
    body: JSON.stringify({ artikel_nr: currentArt, ...getOverlayParams() }),
  });
  const result = await r.json();
  if (result.success && Number(document.getElementById('photoCopies').value)>1) {
    document.getElementById('keepMainRow').hidden = true;
  }
  showMainCandidate(result);
}

async function takeMainPhoto() {
  document.getElementById('photoCopies').value = 1;
  const article = currentArt;
  document.getElementById('mainStatus').textContent = 'Nehme Hauptfoto auf & stelle frei...';
  const r = await fetch('/api/capture/main', {
    method: 'POST',
    headers: {'Content-Type':'application/json'},
    body: JSON.stringify({
      bgMode: document.querySelector('input[name="bgMode"]:checked').value,
      ...getOverlayParams(),
    }),
  });
  const result = await r.json();
  if (article === currentArt && currentStep === 2) showMainCandidate(result);
}

async function uploadMainFile(input) {
  document.getElementById('photoCopies').value = 1;
  const article = currentArt;
  if (!input.files[0]) return;
  const fd = new FormData();
  fd.append('image', input.files[0]);
  fd.append('bgMode', document.querySelector('input[name="bgMode"]:checked').value);
  const ov = getOverlayParams();
  Object.keys(ov).forEach(k => fd.append(k, ov[k]));
  const r = await fetch('/api/upload/main', { method: 'POST', body: fd });
  const result = await r.json();
  if (article === currentArt && currentStep === 2) showMainCandidate(result);
  input.value = '';
}

let lastOverlayBoxes = { badge: null, info: null };
let dragState = null;

function clearHandleGhostStyles() {
  ['badge', 'info'].forEach(k => {
    const hEl = document.getElementById(k + 'Handle');
    if (!hEl) return;
    hEl.classList.remove('dragging');
    hEl.style.background = '';
    hEl.style.borderColor = '';
    hEl.style.borderStyle = '';
    hEl.style.fontSize = '';
    hEl.textContent = '';
  });
}

function applyOverlayHandles(boxes) {
  lastOverlayBoxes = boxes || { badge: null, info: null };
  const stage = document.getElementById('mainStage');
  const stageVisible = stage && stage.style.display !== 'none';
  const bEl = document.getElementById('badgeHandle');
  const iEl = document.getElementById('infoHandle');
  const tip = document.getElementById('dragTip');

  clearHandleGhostStyles();

  const place = (el, meta) => {
    if (!stageVisible || !meta) { el.style.display = 'none'; return; }
    el.style.display = 'flex';
    el.style.left = (meta.x * 100) + '%';
    el.style.top = (meta.y * 100) + '%';
    el.style.width = (meta.w * 100) + '%';
    el.style.height = (meta.h * 100) + '%';
    el.style.borderRadius = meta.is_circle ? '50%' : '999px';
  };

  place(bEl, lastOverlayBoxes.badge);
  place(iEl, lastOverlayBoxes.info);
  if (tip) tip.style.display = (stageVisible && (lastOverlayBoxes.badge || lastOverlayBoxes.info)) ? 'block' : 'none';
}

function initOverlayDrag() {
  const startDrag = (kind, ev) => {
    if (!pendingMainId || !lastOverlayBoxes[kind]) return;
    ev.preventDefault();
    const stage = document.getElementById('mainStage');
    const preview = document.getElementById('mainPreview');
    const cleanImg = document.getElementById('mainCleanImg');
    const rect = stage.getBoundingClientRect();
    if (!rect.width || !rect.height) return;

    const meta = lastOverlayBoxes[kind];
    const el = ev.currentTarget;
    if (el.setPointerCapture) el.setPointerCapture(ev.pointerId);
    el.classList.add('dragging');

    // Sauberen Freisteller während des Ziehens zeigen, damit kein Doppelbild entsteht
    if (cleanImg.complete && cleanImg.naturalWidth > 0) {
      preview.style.display = 'none';
      cleanImg.style.display = 'block';
      ['badge', 'info'].forEach(k => {
        const m = lastOverlayBoxes[k];
        const hEl = document.getElementById(k + 'Handle');
        if (!m || !hEl) return;
        hEl.style.background = m.style === 'dark' ? 'rgba(28,30,32,0.92)' : 'rgba(27,83,82,0.94)';
        hEl.style.borderColor = k === kind ? '#fff' : 'rgba(255,255,255,0.85)';
        hEl.style.borderStyle = 'solid';
        hEl.style.fontSize = Math.max(8, m.font_rel * rect.height) + 'px';
        hEl.textContent = m.text;
      });
    }

    dragState = {
      kind,
      pointerId: ev.pointerId,
      startX: ev.clientX,
      startY: ev.clientY,
      rectW: rect.width,
      rectH: rect.height,
      origX: meta.x,
      origY: meta.y,
      curX: meta.x,
      curY: meta.y,
      meta,
      moved: false,
    };
  };

  const moveDrag = (kind, ev) => {
    if (!dragState || dragState.kind !== kind || dragState.pointerId !== ev.pointerId) return;
    const dx = (ev.clientX - dragState.startX) / dragState.rectW;
    const dy = (ev.clientY - dragState.startY) / dragState.rectH;
    if (Math.abs(ev.clientX - dragState.startX) > 2 || Math.abs(ev.clientY - dragState.startY) > 2) {
      dragState.moved = true;
    }
    const m = dragState.meta;
    let nx = dragState.origX;
    let ny = dragState.origY;
    if (kind === 'badge') {
      nx = Math.max(m.mx, Math.min(m.mx + m.avail_w, dragState.origX + dx));
      ny = Math.max(m.my, Math.min(m.my + m.avail_h, dragState.origY + dy));
      ev.currentTarget.style.left = (nx * 100) + '%';
    } else {
      ny = Math.max(m.my, Math.min(m.my + m.avail_h, dragState.origY + dy));
    }
    ev.currentTarget.style.top = (ny * 100) + '%';
    dragState.curX = nx;
    dragState.curY = ny;
  };

  const endDrag = async (kind, ev) => {
    if (!dragState || dragState.kind !== kind || dragState.pointerId !== ev.pointerId) return;
    const st = dragState;
    dragState = null;

    if (st.moved) {
      const m = st.meta;
      if (kind === 'badge') {
        const xp = m.avail_w > 0 ? Math.round(((st.curX - m.mx) / m.avail_w) * 100) : 0;
        const yp = m.avail_h > 0 ? Math.round(((st.curY - m.my) / m.avail_h) * 100) : 0;
        document.getElementById('badgePos').value = 'custom';
        document.getElementById('badgeCustomWrap').style.display = 'block';
        document.getElementById('badgeX').value = Math.max(0, Math.min(100, xp));
        document.getElementById('badgeY').value = Math.max(0, Math.min(100, yp));
      } else {
        const yp = m.avail_h > 0 ? Math.round(((st.curY - m.my) / m.avail_h) * 100) : 0;
        document.getElementById('infoPos').value = 'custom';
        document.getElementById('infoCustomWrap').style.display = 'block';
        document.getElementById('infoY').value = Math.max(0, Math.min(100, yp));
      }
      syncSliderLabels();
      await renderMainPreview();
    } else {
      clearHandleGhostStyles();
      document.getElementById('mainCleanImg').style.display = 'none';
      document.getElementById('mainPreview').style.display = 'block';
    }
  };

  ['badge', 'info'].forEach(kind => {
    const el = document.getElementById(kind + 'Handle');
    if (!el) return;
    el.addEventListener('pointerdown', ev => startDrag(kind, ev));
    el.addEventListener('pointermove', ev => moveDrag(kind, ev));
    el.addEventListener('pointerup', ev => endDrag(kind, ev));
    el.addEventListener('pointercancel', ev => endDrag(kind, ev));
  });
}

function showMainCandidate(d) {
  if (!d.success) { document.getElementById('mainStatus').textContent = ''; alert(d.error); return; }
  pendingMainId = d.shot_id;
  document.getElementById('mainEmpty').style.display = 'none';
  document.getElementById('mainStage').style.display = 'inline-block';
  const cleanImg = document.getElementById('mainCleanImg');
  cleanImg.style.display = 'none';
  cleanImg.src = '/api/clean_preview/' + encodeURIComponent(d.shot_id) + '.jpg?t=' + Date.now();
  const img = document.getElementById('mainPreview');
  img.src = 'data:image/jpeg;base64,' + d.image_b64;
  img.style.display = 'block';
  applyOverlayHandles(d.boxes);
  document.getElementById('mainStatus').textContent = 'Vorschau bereit – per Maus ziehen oder feste Position wählen.';
  document.getElementById('mainDecision').style.display = 'block';
}

async function confirmMainPhoto() {
  if (!pendingMainId || !currentArt) return;
  const article = currentArt, candidate = pendingMainId;
  if (!await renderMainPreview()) return;
  if (currentArt !== article || pendingMainId !== candidate) return;
  const r = await fetch('/api/save_shot', {
    method: 'POST',
    headers: {'Content-Type':'application/json'},
    body: JSON.stringify({ artikel_nr: currentArt, shot_id: pendingMainId, force_main: true, keep_main: document.getElementById("keepMain").checked }),
  });
  const d = await r.json();
  if (d.success) {
    if (article !== currentArt || candidate !== pendingMainId) return;
    document.getElementById('keepMainRow').hidden = false;
    pendingMainId = null;
    document.getElementById('mainDecision').style.display = 'none';
    document.getElementById('mainStatus').textContent = '✓ Gespeichert als ' + d.saved_path;
    document.getElementById('pill-2').classList.add('done');
    goStep(3);
  } else {
    alert(d.error);
  }
}

function discardMainPhoto() {
  pendingMainId = null;
  document.getElementById('mainStage').style.display = 'none';
  hideImageSizeBadge('mainPreview', 'mainSize');
  document.getElementById('mainPreview').style.display = 'none';
  document.getElementById('mainCleanImg').style.display = 'none';
  applyOverlayHandles(null);
  document.getElementById('mainEmpty').style.display = 'block';
  document.getElementById('mainDecision').style.display = 'none';
  document.getElementById('mainStatus').textContent = 'Verworfen – bitte neu aufnehmen.';
}

async function takeExtraPhoto() {
  const bgMode = document.querySelector('input[name="extraBgMode"]:checked').value;
  document.getElementById('extraStatus').textContent = 'Nehme Zusatzfoto auf...';
  const r = await fetch('/api/capture/extra', {
    method: 'POST',
    headers: {'Content-Type':'application/json'},
    body: JSON.stringify({ bgMode }),
  });
  showExtraCandidate(await r.json());
}

async function uploadExtraFile(input) {
  if (!input.files[0]) return;
  const fd = new FormData();
  fd.append('image', input.files[0]);
  fd.append('bgMode', document.querySelector('input[name="extraBgMode"]:checked').value);
  const r = await fetch('/api/upload/extra', { method: 'POST', body: fd });
  showExtraCandidate(await r.json());
  input.value = '';
}

function showExtraCandidate(d) {
  if (!d.success) { document.getElementById('extraStatus').textContent = ''; alert(d.error); return; }
  document.getElementById('directSave').style.display = (d.manufacturer || d.scene_only) ? 'none' : '';
  pendingExtraId = d.shot_id;
  pendingAiId = null;
  document.getElementById('extraEmpty').style.display = 'none';
  const img = document.getElementById('extraPreview');
  img.src = 'data:image/jpeg;base64,' + d.image_b64;
  img.style.display = 'block';
  document.getElementById('extraStatus').textContent = 'Zusatzfoto aufgenommen – bitte wählen:';
  document.getElementById('extraDecision').style.display = 'block';
  document.getElementById('aiDecision').style.display = 'none';
}

async function generateAiForExtra() {
  if (!pendingExtraId || !currentArt) return;
  const article = currentArt, sourceId = pendingExtraId;
  const btn = document.getElementById('aiGenBtn');
  btn.disabled = true;
  document.getElementById('extraStatus').textContent = 'Gemini erstellt Szenenfoto...';
  try {
    const r = await fetch('/api/gemini/scene_from_shot', {
      method: 'POST',
      headers: {'Content-Type':'application/json'},
      body: JSON.stringify({
        artikel_nr: currentArt,
        shot_id: pendingExtraId,
        scene_hint: document.getElementById('sceneHint').value.trim(),
      }),
    });
    const d = await r.json();
    if (currentArt !== article || sourceId !== pendingExtraId) return;
    if (d.success) {
      pendingAiId = d.shot_id;
      document.getElementById('extraBadgeEnabled').checked = false;
      document.getElementById('extraPreview').src = 'data:image/jpeg;base64,' + d.image_b64;
      document.getElementById('extraStatus').textContent = 'KI-Vorschlag bereit:';
      document.getElementById('extraDecision').style.display = 'none';
      document.getElementById('aiDecision').style.display = 'block';
    } else {
      alert('Gemini-Fehler: ' + d.error);
      document.getElementById('extraStatus').textContent = '';
    }
  } finally {
    btn.disabled = false;
  }
}

async function saveExtraNow(useAi) {
  const sid = useAi ? pendingAiId : pendingExtraId;
  if (!sid || !currentArt) return;
  const r = await fetch('/api/save_shot', {
    method: 'POST',
    headers: {'Content-Type':'application/json'},
    body: JSON.stringify({ artikel_nr: currentArt, shot_id: sid, force_main: false }),
  });
  const d = await r.json();
  if (d.success) {
    discardExtra();
    document.getElementById('extraStatus').textContent = '✓ Gespeichert als ' + d.saved_path;
    refreshGallery();
  } else {
    alert(d.error);
  }
}

function discardExtra() {
  pendingExtraId = null;
  pendingAiId = null;
  document.getElementById('extraPreview').style.display = 'none';
  hideImageSizeBadge('extraPreview', 'extraSize');
  document.getElementById('extraEmpty').style.display = 'block';
  document.getElementById('extraDecision').style.display = 'none';
  document.getElementById('aiDecision').style.display = 'none';
}

async function refreshGallery() {
  if (!currentArt) return;
  document.getElementById('supplierGallery').hidden = true;
  document.getElementById('galleryThumbs').replaceChildren();
  const d = await (await fetch('/api/article/check?q=' + encodeURIComponent(currentArt))).json();
  if (d.artikel_nr !== currentArt) return;
  loadSupplierGallery(currentArt);
  const box = document.getElementById('galleryThumbs');
  box.innerHTML = d.images.length
    ? d.images.map(f => '<div class="thumb"><img src="/article_img/' + esc(currentArt) + '/' + esc(f) + '?t=' + Date.now() + '"><div class="thumb-foot"><span>' + esc(f) + '</span><button type="button" class="thumb-del" title="Bild löschen" onclick="deleteArticleImg(\'' + esc(f) + '\')">✕</button></div></div>').join('')
    : '<div class="info">Noch keine Fotos gespeichert.</div>';
}

async function deleteArticleImg(filename) {
  if (!currentArt || !confirm('Bild ' + filename + ' von #' + currentArt + ' wirklich löschen?')) return;
  const r = await fetch('/api/article/delete_img', {
    method: 'POST',
    headers: {'Content-Type':'application/json'},
    body: JSON.stringify({ artikel_nr: currentArt, filename }),
  });
  const d = await r.json();
  if (d.success) {
    document.getElementById('extraStatus').textContent = '✓ ' + filename + ' gelöscht – Du kannst jetzt ein neues Bild speichern.';
    refreshGallery();
  } else {
    alert(d.error || 'Löschen fehlgeschlagen.');
  }
}

async function uploadArticleToSftp() {
  if (!currentArt) return;
  if (galleryDirty) return alert('Bitte zuerst die Bildfolge speichern.');
  document.getElementById('sftpStatus').textContent = 'Lade auf 1&1 hoch...';
  const r = await fetch('/api/sftp/upload', {
    method: 'POST',
    headers: {'Content-Type':'application/json'},
    body: JSON.stringify({ artikel_nr: currentArt }),
  });
  const d = await r.json();
  document.getElementById('sftpStatus').textContent = d.success ? ('✓ ' + d.message) : ('⚠️ ' + d.error);
}

const extraBadgeState = { preset: 'tl', xPct: 20.0, yPct: 8.0 };

function getExtraImgBox(img) {
  const cw = img.clientWidth;
  const ch = img.clientHeight;
  const nw = img.naturalWidth;
  const nh = img.naturalHeight;
  if (!cw || !ch || !nw || !nh) return null;
  const natRatio = nw / nh;
  const boxRatio = cw / ch;
  let rw = cw;
  let rh = ch;
  let ox = 0;
  let oy = 0;
  if (natRatio > boxRatio) {
    rh = cw / natRatio;
    oy = (ch - rh) / 2;
  } else {
    rw = ch * natRatio;
    ox = (cw - rw) / 2;
  }
  return { x: img.offsetLeft + ox, y: img.offsetTop + oy, w: rw, h: rh };
}

function bindExtraBadgeDrag(handle, img) {
  let dragging = false;
  let startX = 0;
  let startY = 0;
  let origLeft = 0;
  let origTop = 0;
  handle.addEventListener('pointerdown', (e) => {
    const box = getExtraImgBox(img);
    if (!box) return;
    dragging = true;
    startX = e.clientX;
    startY = e.clientY;
    origLeft = parseFloat(handle.style.left) || box.x;
    origTop = parseFloat(handle.style.top) || box.y;
    handle.style.cursor = 'grabbing';
    if (handle.setPointerCapture) {
      handle.setPointerCapture(e.pointerId);
    }
    e.preventDefault();
  });
  handle.addEventListener('pointermove', (e) => {
    if (!dragging) return;
    const box = getExtraImgBox(img);
    if (!box) return;
    const hw = handle.offsetWidth;
    const hh = handle.offsetHeight;
    const nl = Math.max(box.x, Math.min(box.x + box.w - hw, origLeft + (e.clientX - startX)));
    const nt = Math.max(box.y, Math.min(box.y + box.h - hh, origTop + (e.clientY - startY)));
    handle.style.left = nl + 'px';
    handle.style.top = nt + 'px';
    extraBadgeState.preset = 'custom';
    extraBadgeState.xPct = ((nl - box.x + hw / 2) / box.w) * 100.0;
    extraBadgeState.yPct = ((nt - box.y + hh / 2) / box.h) * 100.0;
    handle.style.textAlign = extraBadgeState.xPct < 50 ? 'left' : 'right';
    const lbl = document.getElementById('extraBadgePosLabel');
    if (lbl) {
      lbl.textContent = 'Frei (' + Math.round(extraBadgeState.xPct) + '% / ' + Math.round(extraBadgeState.yPct) + '%)';
    }
  });
  const endDrag = () => {
    if (!dragging) return;
    dragging = false;
    handle.style.cursor = 'grab';
  };
  handle.addEventListener('pointerup', endDrag);
  handle.addEventListener('pointercancel', endDrag);
}

function ensureExtraStage() {
  const img = document.getElementById('extraPreview');
  if (!img) return null;
  let stage = document.getElementById('extraStage');
  if (!stage) {
    stage = document.createElement('div');
    stage.id = 'extraStage';
    stage.style.cssText = 'position:relative; display:inline-block; max-width:100%; line-height:0;';
    img.parentNode.insertBefore(stage, img);
    stage.appendChild(img);
    const handle = document.createElement('div');
    handle.id = 'extraBadgeHandle';
    handle.title = 'Hinweis mit der Maus verschieben';
    handle.style.cssText = 'position:absolute; display:none; box-sizing:border-box; cursor:grab; user-select:none; -webkit-user-select:none; touch-action:none; background:rgba(20,20,22,0.70); border:1px dashed rgba(100,210,255,0.85); color:rgba(255,255,255,0.97); z-index:10; white-space:pre;';
    stage.appendChild(handle);
    bindExtraBadgeDrag(handle, img);
    const mo = new MutationObserver(() => {
      window.syncExtraBadge();
    });
    mo.observe(img, { attributes: true, attributeFilter: ['src', 'style', 'class'] });
    img.addEventListener('load', window.syncExtraBadge);
    window.addEventListener('resize', window.syncExtraBadge);
  }
  return stage;
}

window.syncExtraBadge = function() {
  const stage = ensureExtraStage();
  const img = document.getElementById('extraPreview');
  const handle = document.getElementById('extraBadgeHandle');
  const enEl = document.getElementById('extraBadgeEnabled');
  const txtEl = document.getElementById('extraBadgeText');
  if (!stage || !img || !handle) return;

  const hasSrc = !!img.getAttribute('src') && img.style.display !== 'none';
  stage.style.display = hasSrc ? 'inline-block' : 'none';
  if (!hasSrc || !img.naturalWidth) {
    handle.style.display = 'none';
    return;
  }

  const raw = (txtEl ? txtEl.value : '').replaceAll(String.fromCharCode(13), '');
  const lines = raw.split(String.fromCharCode(10)).map(s => s.trim()).filter(Boolean);
  if (!enEl || !enEl.checked || !lines.length) {
    handle.style.display = 'none';
    return;
  }

  const box = getExtraImgBox(img);
  if (!box) {
    handle.style.display = 'none';
    return;
  }

  const minSide = Math.min(box.w, box.h);
  const mainSize = Math.max(7, minSide * 0.022);
  const subSize = Math.max(6, mainSize * 0.76);
  const gap = Math.max(2, mainSize * 0.24);
  const px = Math.max(4, mainSize * 0.65);
  const py = Math.max(3, mainSize * 0.40);
  const rad = Math.max(3, mainSize * 0.35);
  const margin = Math.max(4, minSide * 0.02);

  handle.innerHTML = '';
  lines.forEach((line, idx) => {
    const row = document.createElement('div');
    row.textContent = line;
    row.style.fontSize = (idx === 0 ? mainSize : subSize).toFixed(2) + 'px';
    row.style.lineHeight = '1.15';
    row.style.color = idx === 0 ? 'rgba(255,255,255,0.97)' : 'rgba(225,225,232,0.88)';
    if (idx > 0) row.style.marginTop = gap.toFixed(2) + 'px';
    handle.appendChild(row);
  });
  handle.style.padding = py.toFixed(1) + 'px ' + px.toFixed(1) + 'px';
  handle.style.borderRadius = rad.toFixed(1) + 'px';
  handle.style.display = 'block';

  const hw = handle.offsetWidth;
  const hh = handle.offsetHeight;
  let left = box.x + margin;
  let top = box.y + margin;
  const p = extraBadgeState.preset;
  if (p === 'tr') {
    left = box.x + box.w - margin - hw;
    top = box.y + margin;
  } else if (p === 'bl') {
    left = box.x + margin;
    top = box.y + box.h - margin - hh;
  } else if (p === 'br') {
    left = box.x + box.w - margin - hw;
    top = box.y + box.h - margin - hh;
  } else if (p === 'custom') {
    const cx = box.x + (extraBadgeState.xPct / 100.0) * box.w;
    const cy = box.y + (extraBadgeState.yPct / 100.0) * box.h;
    left = Math.max(box.x, Math.min(box.x + box.w - hw, cx - hw / 2));
    top = Math.max(box.y, Math.min(box.y + box.h - hh, cy - hh / 2));
  }
  handle.style.left = left + 'px';
  handle.style.top = top + 'px';
  extraBadgeState.xPct = ((left - box.x + hw / 2) / box.w) * 100.0;
  extraBadgeState.yPct = ((top - box.y + hh / 2) / box.h) * 100.0;
  handle.style.textAlign = extraBadgeState.xPct < 50 ? 'left' : 'right';
};

window.setExtraBadgePreset = function(p) {
  extraBadgeState.preset = p;
  const lbl = document.getElementById('extraBadgePosLabel');
  const names = { tl: 'Oben links', tr: 'Oben rechts', bl: 'Unten links', br: 'Unten rechts' };
  if (lbl) lbl.textContent = names[p] || 'Frei';
  window.syncExtraBadge();
};

if (typeof window.saveExtraNow === 'function' && !window.saveExtraNow._badgeWrapped) {
  const origSaveExtraNow = window.saveExtraNow;
  const wrapped = async function(isAi) {
    const sid = isAi ? pendingAiId : pendingExtraId;
    if (sid) {
      const enEl = document.getElementById('extraBadgeEnabled');
      const txtEl = document.getElementById('extraBadgeText');
      const enabled = enEl ? !!enEl.checked : false;
      const text = txtEl ? txtEl.value : '';
      try {
        const r = await fetch('/api/render/extra_badge', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            shot_id: sid,
            enabled: enabled,
            text: text,
            x_pct: extraBadgeState.xPct,
            y_pct: extraBadgeState.yPct
          })
        });
        const d = await r.json();
        if (!d.success) {
          alert(d.error || 'Hinweis-Stempel konnte nicht angewendet werden.');
          return;
        }
      } catch (err) {
        alert('Fehler beim Übernehmen des Hinweis-Stempels: ' + err);
        return;
      }
    }
    return await origSaveExtraNow(isAi);
  };
  wrapped._badgeWrapped = true;
  window.saveExtraNow = wrapped;
}

if (document.readyState === 'loading') {
  document.addEventListener('DOMContentLoaded', () => {
    ensureExtraStage();
    window.syncExtraBadge();
  });
} else {
  ensureExtraStage();
  window.syncExtraBadge();
}
</script>
<link rel="stylesheet" href="/stage2.css">
<script src="/static/supplier_media.js?v=library1"></script>
<script src="/stage2.js"></script>
</body>
</html>
"""

CAMERA_HTML = r"""<!DOCTYPE html>
<html lang="de"><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1.0,maximum-scale=1.0,user-scalable=no">
<title>Trelawney Kamera</title>
<style>body{margin:0;padding:16px;background:#0d0d0f;color:#f5f5f7;font-family:-apple-system,sans-serif;text-align:center}
video{width:100%;max-width:460px;border-radius:12px;background:#000}
button{width:100%;max-width:460px;padding:14px;font-size:17px;font-weight:700;border:none;border-radius:12px;margin-top:12px;background:#30d158;color:#08200f}</style>
</head><body>
<h3>Trelawney Kamera (iPhone 7)</h3>
<div id="st">Bereit</div>
<video id="v" autoplay playsinline muted></video>
<button id="b" onclick="startCam()">▶ Kamera starten</button>
<script>
const v=document.getElementById('v'),st=document.getElementById('st'),pc=document.createElement('canvas'),cc=document.createElement('canvas');
let running=false,lastCmd=null,zoom=1.0;
const toBlob=(c,q)=>new Promise(r=>c.toBlob(r,'image/jpeg',q));
async function startCam(){
  const s=await navigator.mediaDevices.getUserMedia({video:{facingMode:{ideal:'environment'},width:{ideal:3840},height:{ideal:2160}},audio:false});
  v.srcObject=s; await v.play(); running=true; document.getElementById('b').style.display='none'; st.textContent='Live verbunden';
  while(running){
    const vw=v.videoWidth,vh=v.videoHeight;
    if(vw>0){
      const sw=Math.round(vw/zoom),sh=Math.round(vh/zoom),sx=Math.floor((vw-sw)/2),sy=Math.floor((vh-sh)/2);
      const tw=Math.min(640,sw),th=Math.max(1,Math.round(sh*(tw/sw)));
      pc.width=tw; pc.height=th; pc.getContext('2d').drawImage(v,sx,sy,sw,sh,0,0,tw,th);
      const fd=new FormData(); fd.append('frame',await toBlob(pc,0.65),'f.jpg');
      try{
        const d=await (await fetch('/api/cam/frame',{method:'POST',body:fd})).json();
        if(d.zoom) zoom=d.zoom;
        if(d.cmd && d.cmd.id!==lastCmd){
          lastCmd=d.cmd.id; cc.width=sw; cc.height=sh; cc.getContext('2d').drawImage(v,sx,sy,sw,sh,0,0,sw,sh);
          const cfd=new FormData(); cfd.append('cmd_id',d.cmd.id); cfd.append('image',await toBlob(cc,0.95),'c.jpg');
          await fetch('/api/cam/capture_result',{method:'POST',body:cfd});
        }
      }catch(e){}
    }
    await new Promise(r=>setTimeout(r,200));
  }
}
</script></body></html>"""


# =====================================================================
# ROUTEN
# =====================================================================
@app.route("/")
def index():
    return render_template_string(WIZARD_HTML, camera_url=f"https://{get_local_ip()}:{HTTPS_PORT}/kamera")


@app.route("/kamera")
def kamera():
    return render_template_string(CAMERA_HTML)


@app.route("/article_img/<art_id>/<filename>")
def serve_article_img(art_id, filename):
    safe = sanitize_id(art_id)
    if not safe or not re.fullmatch(r"[0-9]{2,4}\.webp", filename):
        abort(404)
    return send_from_directory(str(ARTICLES_DIR / safe), filename)


def _flour_csv_stats():
    if not FLOUR_CSV.exists():
        return {"exists": False, "articles": 0, "bundles": 0, "updated_at": "", "size_kb": 0}
    raw = FLOUR_CSV.read_text(encoding="utf-8-sig", errors="replace")
    rows = list(csv.DictReader(io.StringIO(raw), delimiter=";"))
    articles = sum(1 for r in rows if (r.get("Artikel-Nr") or "").strip())
    bundles = sum(1 for r in rows if (r.get("Bundle Artikelnummer: 0") or "").strip())
    st = FLOUR_CSV.stat()
    updated_at = datetime.fromtimestamp(st.st_mtime).strftime("%d.%m.%Y %H:%M")
    return {
        "exists": True,
        "articles": articles,
        "bundles": bundles,
        "updated_at": updated_at,
        "size_kb": round(st.st_size / 1024, 1),
    }


@app.route("/api/flour/status")
def api_flour_status():
    return jsonify(_flour_csv_stats())


@app.route("/api/flour/upload", methods=["POST"])
def api_flour_upload():
    f = request.files.get("csv")
    if not f:
        return jsonify({"success": False, "error": "Keine CSV-Datei empfangen."}), 400
    raw_bytes = f.read()
    try:
        text = raw_bytes.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw_bytes.decode("cp1252", errors="replace")

    reader = csv.DictReader(io.StringIO(text), delimiter=";")
    headers = [h.strip() for h in (reader.fieldnames or [])]
    if "Artikel-Nr" not in headers:
        return jsonify({
            "success": False,
            "error": "Ungültige flour-CSV (Spalte 'Artikel-Nr' fehlt oder falsches Trennzeichen – erwartet wird Semikolon ';').",
        }), 400

    rows = list(reader)
    if not rows:
        return jsonify({"success": False, "error": "Die CSV-Datei enthält keine Datenzeilen."}), 400

    # Alte Version als Backup sichern
    if FLOUR_CSV.exists():
        backup_dir = SHARED_DIR / "csv_backups"
        backup_dir.mkdir(exist_ok=True)
        stamp_b = datetime.now().strftime("%Y%m%d_%H%M%S")
        (backup_dir / f"flour_{stamp_b}.csv").write_bytes(FLOUR_CSV.read_bytes())

    # Einheitlich als UTF-8 speichern (atomar über temporäre Datei)
    tmp_path = FLOUR_CSV.with_suffix(".csv.tmp")
    tmp_path.write_text(text, encoding="utf-8")
    tmp_path.replace(FLOUR_CSV)

    stats = _flour_csv_stats()
    return jsonify({"success": True, **stats})


def _load_queue():
    if QUEUE_FILE.exists():
        try:
            data = json.loads(QUEUE_FILE.read_text(encoding="utf-8"))
            if isinstance(data, dict) and isinstance(data.get("items"), list):
                return data
        except Exception:
            pass
    return {"updated_at": "", "items": []}


def _save_queue(queue_data):
    queue_data["updated_at"] = datetime.now().strftime("%d.%m.%Y %H:%M")
    tmp = QUEUE_FILE.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(queue_data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(QUEUE_FILE)


@app.route("/api/queue")
def api_queue_list():
    try:
        q = photo_queue.sync(TRELAWNEY_DIR)
    except (OSError, ValueError, photo_queue.sqlite3.Error):
        app.logger.exception("Fotoliste konnte nicht geladen werden")
        return jsonify(success=False), 500
    enriched = []
    for item in q.get("items", []):
        art_nr = sanitize_id(item.get("artikel_nr"))
        if not art_nr:
            continue
        imgs = list_article_images(art_nr)
        meta_path = ARTICLES_DIR / art_nr / "meta.json"
        has_text = False
        if meta_path.exists():
            try:
                m = json.loads(meta_path.read_text(encoding="utf-8"))
                has_text = bool((m.get("titel") or "").strip() and (m.get("html") or "").strip())
            except Exception:
                pass
        enriched.append({
            **item,
            "artikel_nr": art_nr,
            "photo_count": len(imgs),
            "has_text": has_text,
        })
    response = jsonify(success=True, updated_at=q.get("updated_at", ""), items=enriched)
    response.cache_control.no_store = True
    return response


@app.route("/api/queue/remove", methods=["POST"])
def api_queue_remove():
    art_nr = sanitize_id((request.get_json(silent=True) or {}).get("artikel_nr"))
    if not art_nr:
        return jsonify({"success": False, "error": "Artikel-Nr. fehlt."}), 400
    q = _load_queue()
    q["items"] = [x for x in q.get("items", []) if sanitize_id(x.get("artikel_nr")) != art_nr]
    _save_queue(q)
    return jsonify({"success": True, "remaining": len(q["items"])})


PICA_DIR = SHARED_DIR / "catalogs" / "pica"


@lru_cache(maxsize=128)
def _catalog_lookup(nr, csv_path, csv_version, manifest_path, manifest_version):
    return media.catalog(manifest_path.parent, nr, lookup_flour_by_query(nr))


def manufacturer_images(nr):
    manifest = PICA_DIR / "manifest.json"
    if not manifest.is_file() or not FLOUR_CSV.is_file():
        return {}
    return _catalog_lookup(nr, FLOUR_CSV, FLOUR_CSV.stat().st_mtime_ns,
                           manifest, manifest.stat().st_mtime_ns)


@app.get("/api/manufacturer/<nr>/<filename>")
def manufacturer_image(nr, filename):
    if not sanitize_id(nr) == nr or filename not in manufacturer_images(nr):
        abort(404)
    if request.args.get("preview"):
        return Response(media.converted(PICA_DIR / filename, 340, "JPEG"), mimetype="image/jpeg")
    return send_from_directory(PICA_DIR, filename)


@app.post("/api/manufacturer/<nr>/<filename>/scene")
def manufacturer_scene(nr, filename):
    if sanitize_id(nr) != nr or filename not in manufacturer_images(nr):
        abort(404)
    jpg = media.converted(PICA_DIR / filename, 1600, "JPEG")
    return jsonify(success=True, manufacturer=True, shot_id=store_pending(jpg),
                   image_b64=base64.b64encode(jpg).decode("ascii"))


SCENE_SOURCES = SHARED_DIR / "catalogs" / "scene_sources"


sys.path.insert(0, str(SHARED_DIR))
import product_gallery
SCENE_ARTICLES = product_gallery.GROUPS
LIBRARY_DIR = product_gallery.LIBRARY

def library_base(nr):
    record = next((v for v in SCENE_ARTICLES.values() if v["article"] == nr), {})
    return record.get("base") or (lookup_flour_by_query(nr) or {}).get("bundle_ref") or nr


def library_info(base, existing):
    return dict(base=base, variants=product_gallery.variants(base),
                images=[dict(key=key, selected=key in existing.values())
                        for key in product_gallery.assets(base, LIBRARY_DIR)])


@app.get("/api/gallery/<nr>/library/<key>")
def library_image(nr, key):
    if sanitize_id(nr) != nr:
        abort(404)
    path = product_gallery.assets(library_base(nr), LIBRARY_DIR).get(key)
    if not path:
        abort(404)
    return send_from_directory(path.parent, path.name)


@app.post("/api/gallery/<nr>/library")
def update_library(nr):
    if sanitize_id(nr) != nr:
        abort(404)
    base = library_base(nr)
    body = request.get_json(silent=True) or {}
    if not isinstance(body, dict) or base != body.get('base') or not base or sanitize_id(base) != base:
        abort(400)
    folder = ARTICLES_DIR / nr
    with media.gallery_lock:
        existing = media.snapshot(folder, list_article_images(nr))
        if existing != body.get("snapshot"):
            return jsonify(error="Bildfolge geändert. Bitte neu laden."), 409
        operation = body.get('operation')
        key = body.get('key')
        if not isinstance(key, str):
            abort(400)
        if operation == 'share':
            if key not in existing or key == '01.webp' or (folder / key).is_symlink():
                return jsonify(error="Nur Zusatzbilder können geteilt werden."), 400
            target = LIBRARY_DIR / base
            if target.is_symlink():
                abort(400)
            target.mkdir(parents=True, exist_ok=True)
            dest = target / (existing[key] + '.webp')
            if not dest.exists():
                with tempfile.TemporaryDirectory(dir=target) as tmp:
                    staged = Path(tmp) / dest.name
                    staged.write_bytes((folder / key).read_bytes())
                    staged.replace(dest)
        elif operation == 'append':
            path = product_gallery.assets(base, LIBRARY_DIR).get(key)
            if not path:
                abort(404)
            if not existing.get('01.webp') or key in existing.values():
                return jsonify(error="Hauptbild fehlt oder Zusatzbild ist schon vorhanden."), 409
            index = max(int(Path(name).stem) for name in existing) + 1
            if index > 99:
                return jsonify(error="Bildfolge voll."), 409
            with tempfile.TemporaryDirectory(dir=folder) as tmp:
                staged = Path(tmp) / path.name
                staged.write_bytes(path.read_bytes())
                if media.snapshot(Path(tmp), [path.name])[path.name] != key:
                    return jsonify(error="Bibliotheksbild wurde verändert."), 409
                staged.replace(folder / f'{index:02}.webp')
            _touch_meta(nr, {"uploaded_1und1_at": ""})
        else:
            abort(400)
    return jsonify(success=True)





def scene_sources(nr):
    base = library_base(nr)
    if not base or sanitize_id(base) != base:
        return {}
    return {f.name: f for f in (SCENE_SOURCES / base).glob("*")
            if f.is_file() and not f.is_symlink() and f.suffix.lower() in {".jpg", ".jpeg", ".png", ".webp"}}


@app.route("/api/gallery/<nr>/scene/<filename>", methods=["GET", "POST"])
def gallery_scene(nr, filename):
    if not nr or sanitize_id(nr) != nr:
        abort(404)
    with media.gallery_lock:
        if request.args.get("source") == "base":
            path = scene_sources(nr).get(filename)
            if not path:
                abort(404)
        else:
            if filename == "01.webp" or filename not in list_article_images(nr):
                abort(404)
            path = ARTICLES_DIR / nr / filename
            if path.is_symlink():
                abort(404)
            if media.snapshot(path.parent, [filename])[filename] != request.args.get("version"):
                return jsonify(error="Bild geändert. Bitte Galerie neu laden."), 409
        if request.method == "GET":
            return Response(media.converted(path, 340, "JPEG"), mimetype="image/jpeg")
        jpg = media.converted(path, 1600, "JPEG")
    return jsonify(success=True, scene_only=True, shot_id=store_pending(jpg),
                   image_b64=base64.b64encode(jpg).decode("ascii"))


@app.route("/api/gallery/<nr>", methods=["GET", "POST"])
def article_gallery(nr):
    if not nr or sanitize_id(nr) != nr:
        abort(404)
    folder = ARTICLES_DIR / nr
    allowed = manufacturer_images(nr)
    with media.gallery_lock:
        existing = media.snapshot(folder, list_article_images(nr))
        if request.method == "POST":
            b = request.get_json(silent=True) or {}
            if existing != b.get("snapshot"):
                return jsonify(error="Die Galerie wurde geändert. Bitte Artikel neu laden."), 409
            order = b.get('order')
            if isinstance(order, list) and order and isinstance(order[0], str) and order[0] != "01.webp":
                shared = product_gallery.assets(library_base(nr), LIBRARY_DIR)
                if existing.get(order[0]) in shared:
                    return jsonify(error="Bibliotheksbilder bleiben Zusatzbilder."), 400
            try:
                media.save(folder, PICA_DIR, allowed, existing, b.get("order"))
            except (ValueError, OSError) as exc:
                return jsonify(error=str(exc)), 400
            existing = media.snapshot(folder, list_article_images(nr))
        sources = media.metadata(folder).get("supplier_media", {})
        qty = int((lookup_flour_by_query(nr) or {}).get("bundle_menge") or 0)
        return jsonify(snapshot=existing, library=library_info(library_base(nr), existing), scene_sources=sorted(scene_sources(nr)), images=list(allowed.values()), bundle_qty=qty,
                       details=media.detail_sources(allowed) if qty > 1 else [],
                       sources={name:sources.get(digest) for name,digest in existing.items()})


@app.route("/api/article/check")
def api_article_check():
    raw = request.args.get("q", "").strip()
    query = SCENE_ARTICLES.get(raw, {}).get("article", raw)
    flour = lookup_flour_by_query(query)
    art_nr = sanitize_id(flour["artikel_nr"] if flour else query)
    return jsonify({"artikel_nr": art_nr, "flour": flour, "scene_count": len(scene_sources(art_nr)), "images": list_article_images(art_nr), "manufacturer_count": len(media.catalog(PICA_DIR, art_nr, flour))})


@app.route("/api/cam/zoom", methods=["POST"])
def api_cam_zoom():
    z = clamp_zoom((request.get_json(silent=True) or {}).get("zoom", 1.0))
    with cam_lock:
        cam_state["zoom"] = z
    return jsonify({"ok": True, "zoom": z})


@app.route("/api/cam/frame", methods=["POST"])
def api_cam_frame():
    f = request.files.get("frame")
    if not f:
        return jsonify({"ok": False}), 400
    data = f.read()
    with cam_lock:
        cam_state["latest_preview"] = data
        cam_state["last_seen"] = time.time()
        cmd, zoom = cam_state["pending_cmd"], cam_state["zoom"]
    return jsonify({"ok": True, "cmd": cmd, "zoom": zoom})


@app.route("/api/cam/capture_result", methods=["POST"])
def api_cam_capture_result():
    cmd_id, f = request.form.get("cmd_id", ""), request.files.get("image")
    if not f or not cmd_id:
        return jsonify({"ok": False}), 400
    raw = f.read()
    with cam_lock:
        if cam_state["pending_cmd"] and cam_state["pending_cmd"]["id"] == cmd_id:
            cam_state["capture_cmd_id"] = cmd_id
            cam_state["capture_bytes"] = raw
            cam_state["pending_cmd"] = None
            capture_event.set()
    return jsonify({"ok": True})


@app.route("/api/cam/status")
def api_cam_status():
    return jsonify({"online": is_camera_online()})


@app.route("/api/cam/latest.jpg")
def api_cam_latest():
    with cam_lock:
        data = cam_state["latest_preview"]
    if not data:
        abort(404)
    return Response(data, mimetype="image/jpeg", headers={"Cache-Control": "no-store"})


@app.route("/api/remote_scan_ean", methods=["POST"])
def api_remote_scan_ean():
    raw, err = trigger_remote_capture("ean")
    if err:
        return jsonify({"success": False, "error": err})
    ean, e2 = decode_ean_from_bytes(raw)
    return jsonify({"success": bool(ean), "ean": ean, "error": e2})


def second_photo(art_nr):
    path = ARTICLES_DIR / art_nr / "02.webp"
    if not art_nr or not path.is_file() or path.is_symlink():
        raise ValueError("Für ein Mengenbild zuerst ein Einzelstück als Bild 02 speichern.")
    return path.read_bytes()


def _overlay_kwargs(src_dict):
    return {
        "copies": 1,
        "badge_text": src_dict.get("badgeText", ""),
        "badge_pos": src_dict.get("badgePos", "top-right"),
        "badge_style": src_dict.get("badgeStyle", "merqonn"),
        "badge_x": src_dict.get("badgeX"),
        "badge_y": src_dict.get("badgeY"),
        "info_text": src_dict.get("infoText", ""),
        "info_pos": src_dict.get("infoPos", "bottom-bar"),
        "info_style": src_dict.get("infoStyle", "merqonn"),
        "info_y": src_dict.get("infoY"),
    }


@app.route("/api/capture/main", methods=["POST"])
def api_capture_main():
    b = request.get_json(silent=True) or {}
    raw, err = trigger_remote_capture("photo")
    if err:
        return jsonify({"success": False, "error": err})
    try:
        clean = cutout_main_image(raw, b.get("bgMode", "magenta"))
        out, boxes = render_main_overlay(clean, return_boxes=True, **_overlay_kwargs(b))
        sid = store_pending(out, is_ai=False, clean_bytes=clean, raw_bytes=raw)
        return jsonify({"success": True, "shot_id": sid, "image_b64": base64.b64encode(out).decode("utf-8"), "boxes": boxes})
    except Exception as exc:
        return jsonify({"success": False, "error": str(exc)})


@app.route("/api/upload/main", methods=["POST"])
def api_upload_main():
    f = request.files.get("image")
    if not f:
        return jsonify({"success": False, "error": "Kein Bild empfangen."})
    try:
        raw = f.read()
        clean = cutout_main_image(raw, request.form.get("bgMode", "magenta"))
        out, boxes = render_main_overlay(clean, return_boxes=True, **_overlay_kwargs(request.form))
        sid = store_pending(out, is_ai=False, clean_bytes=clean, raw_bytes=raw)
        return jsonify({"success": True, "shot_id": sid, "image_b64": base64.b64encode(out).decode("utf-8"), "boxes": boxes})
    except Exception as exc:
        return jsonify({"success": False, "error": str(exc)})


@app.route("/api/clean_preview/<shot_id>.jpg")
def api_clean_preview(shot_id):
    with pending_lock:
        item = pending_shots.get(str(shot_id))
        clean = item.get("clean_bytes") if item else None
    if not clean:
        abort(404)
    return Response(clean, mimetype="image/jpeg", headers={"Cache-Control": "no-store"})


@app.route("/api/render/main", methods=["POST"])
def api_render_main():
    b = request.get_json(silent=True) or {}
    shot_id = str(b.get("shot_id", ""))
    with pending_lock:
        item = pending_shots.get(shot_id)
        clean = item.get("clean_bytes") if item else None
    if not item or not clean:
        return jsonify({"success": False, "error": "Freisteller nicht mehr im Speicher – bitte neu aufnehmen."})
    try:
        count = int(b.get("copies",1))
        if item.get("second_article"):
            if count < 2 or item["second_article"] != sanitize_id(b.get("artikel_nr")):
                raise ValueError("Bitte die Vorschau aus Bild 02 erneut laden.")
            out, boxes = render_main_overlay(clean, copies=count, return_boxes=True)
        elif count != 1:
            raise ValueError("Bitte die Vorschau aus Bild 02 laden. Das Hauptfoto wird nicht vervielfältigt.")
        else:
            out, boxes = render_main_overlay(clean, return_boxes=True, **_overlay_kwargs(b))
        with pending_lock:
            if shot_id in pending_shots:
                pending_shots[shot_id]["bytes"] = out
        return jsonify({"success": True, "image_b64": base64.b64encode(out).decode("utf-8"), "boxes": boxes})
    except Exception as exc:
        return jsonify({"success": False, "error": str(exc)})


@app.route("/api/load_clean_main", methods=["POST"])
def api_load_clean_main():
    b = request.get_json(silent=True) or {}
    art_nr = sanitize_id(b.get("artikel_nr"))
    if str(b.get("copies", 1)) != "1":
        try:
            count = int(b["copies"])
            clean = second_photo(art_nr)
            out, boxes = render_main_overlay(clean, copies=count, return_boxes=True)
            sid = store_pending(out, clean_bytes=clean)
            with pending_lock:
                pending_shots[sid]["second_article"] = art_nr
            return jsonify(success=True, shot_id=sid, image_b64=base64.b64encode(out).decode(), boxes=boxes)
        except Exception as exc:
            return jsonify(success=False, error=str(exc))
    clean_path = CLEAN_MAIN_DIR / f"{art_nr}.jpg"
    if art_nr and clean_path.exists():
        folder = ARTICLES_DIR / art_nr
        main = folder / "01.webp"
        if main.is_file() and media.snapshot(folder, ["01.webp"])["01.webp"] in media.metadata(folder).get("supplier_media", {}):
            return jsonify(success=False, error="Das Hauptbild stammt aus der Herstellergalerie. Bitte dort das Original auswählen.")
    if not art_nr or not clean_path.exists():
        return jsonify({"success": False, "error": "Für diesen Artikel ist noch kein unbeschrifteter Freisteller gespeichert (erst ab dem nächsten Speichern verfügbar)."})
    try:
        clean = clean_path.read_bytes()
        out, boxes = render_main_overlay(clean, return_boxes=True, **_overlay_kwargs(b))
        sid = store_pending(out, is_ai=False, clean_bytes=clean)
        return jsonify({"success": True, "shot_id": sid, "image_b64": base64.b64encode(out).decode("utf-8"), "boxes": boxes})
    except Exception as exc:
        return jsonify({"success": False, "error": str(exc)})


@app.route("/api/recut/main", methods=["POST"])
def api_recut_main():
    b = request.get_json(silent=True) or {}
    shot_id = str(b.get("shot_id", ""))
    bg_mode = b.get("bgMode", "magenta")
    if bg_mode not in ("magenta", "black", "none"):
        bg_mode = "magenta"
    with pending_lock:
        item = pending_shots.get(shot_id)
        raw = item.get("raw_bytes") if item else None
    if not item or not raw:
        return jsonify({"success": False, "error": "Originalfoto nicht mehr im Speicher – bitte neu aufnehmen."})
    try:
        clean = cutout_main_image(raw, bg_mode)
        out, boxes = render_main_overlay(clean, return_boxes=True, **_overlay_kwargs(b))
        with pending_lock:
            if shot_id in pending_shots:
                pending_shots[shot_id]["clean_bytes"] = clean
                pending_shots[shot_id]["bytes"] = out
        return jsonify({"success": True, "image_b64": base64.b64encode(out).decode("utf-8"), "boxes": boxes})
    except Exception as exc:
        return jsonify({"success": False, "error": str(exc)})


@app.route("/api/capture/extra", methods=["POST"])
def api_capture_extra():
    b = request.get_json(silent=True) or {}
    bg_mode = b.get("bgMode", "none")
    raw, err = trigger_remote_capture("photo")
    if err:
        return jsonify({"success": False, "error": err})
    try:
        out = cutout_main_image(raw, "none" if bg_mode == "white" else bg_mode) if bg_mode in ("magenta", "black", "white") else raw
        sid = store_pending(out, is_ai=False, raw_bytes=raw)
        return jsonify({"success": True, "shot_id": sid, "image_b64": base64.b64encode(out).decode("utf-8")})
    except Exception as exc:
        return jsonify({"success": False, "error": str(exc)})


@app.route("/api/upload/extra", methods=["POST"])
def api_upload_extra():
    f = request.files.get("image")
    if not f:
        return jsonify({"success": False, "error": "Kein Bild empfangen."})
    bg_mode = request.form.get("bgMode", "none")
    raw = f.read()
    try:
        out = cutout_main_image(raw, "none" if bg_mode == "white" else bg_mode) if bg_mode in ("magenta", "black", "white") else raw
        sid = store_pending(out, is_ai=False, raw_bytes=raw)
        return jsonify({"success": True, "shot_id": sid, "image_b64": base64.b64encode(out).decode("utf-8")})
    except Exception as exc:
        return jsonify({"success": False, "error": str(exc)})


@app.route("/api/recut/extra", methods=["POST"])
def api_recut_extra():
    b = request.get_json(silent=True) or {}
    shot_id = str(b.get("shot_id", ""))
    bg_mode = b.get("bgMode", "none")
    with pending_lock:
        item = pending_shots.get(shot_id)
        raw = item.get("raw_bytes") if item else None
    if not item or not raw:
        return jsonify({"success": False, "error": "Originalfoto nicht mehr im Speicher – bitte neu aufnehmen."})
    try:
        out = cutout_main_image(raw, "none" if bg_mode == "white" else bg_mode) if bg_mode in ("magenta", "black", "white") else raw
        with pending_lock:
            if shot_id in pending_shots:
                pending_shots[shot_id]["bytes"] = out
        return jsonify({"success": True, "image_b64": base64.b64encode(out).decode("utf-8")})
    except Exception as exc:
        return jsonify({"success": False, "error": str(exc)})


@app.route("/api/gemini/scene_from_shot", methods=["POST"])
def api_gemini_scene_from_shot():
    b = request.get_json(silent=True) or {}
    art_nr = sanitize_id(b.get("artikel_nr"))
    shot_id = str(b.get("shot_id", ""))
    with pending_lock:
        item = pending_shots.get(shot_id)
    if not item:
        return jsonify({"success": False, "error": "Zwischenbild nicht mehr im Speicher."})
    try:
        flour = lookup_flour_by_query(art_nr)
        out_bytes = gemini_studio.generate_scene_image(
            item["bytes"], mime_type="image/jpeg", scene_hint=b.get("scene_hint", ""), article_info=flour
        )
        pil_img = ImageOps.exif_transpose(Image.open(io.BytesIO(out_bytes))).convert("RGB")
        buf = io.BytesIO()
        pil_img.save(buf, format="JPEG", quality=92)
        jpg = buf.getvalue()
        ai_sid = store_pending(jpg, is_ai=True)
        preview = io.BytesIO()
        label_ai_scene(pil_img).save(preview, format="JPEG", quality=92)
        jpg = preview.getvalue()
        return jsonify({"success": True, "shot_id": ai_sid, "image_b64": base64.b64encode(jpg).decode("utf-8")})
    except Exception as exc:
        return jsonify({"success": False, "error": str(exc)})


@app.route("/api/render/extra_badge", methods=["POST"])
def api_render_extra_badge():
    import hashlib as _hashlib
    b = request.get_json(silent=True) or {}
    shot_id = str(b.get("shot_id", "")).strip()
    enabled = bool(b.get("enabled", False))
    raw_text = str(b.get("text") or "").replace("\r", "")
    lines = [ln.strip() for ln in raw_text.split("\n") if ln.strip()]
    x_pct = b.get("x_pct")
    y_pct = b.get("y_pct")

    with pending_lock:
        item = pending_shots.get(shot_id)
        if not item:
            return jsonify({"success": False, "error": "Bild nicht mehr im Speicher – bitte erneut laden."})
        if item.get("is_ai"):
            # AI scenes receive the standard caption once at save time.
            return jsonify(success=True)
        cur_bytes = item.get("bytes")
        if not cur_bytes:
            return jsonify({"success": False, "error": "Bilddaten fehlen."})
        cur_sha = _hashlib.sha1(cur_bytes).hexdigest()
        if cur_sha != item.get("_badged_sha1"):
            src_bytes = cur_bytes
            item["_unbadged_bytes"] = cur_bytes
        else:
            src_bytes = item.get("_unbadged_bytes") or cur_bytes

    try:
        if enabled and lines:
            pil_img = ImageOps.exif_transpose(Image.open(io.BytesIO(src_bytes))).convert("RGB")
            badged = add_ai_badge(pil_img, lines=lines, x_pct=x_pct, y_pct=y_pct)
            buf = io.BytesIO()
            badged.save(buf, format="WEBP", quality=95, method=4)
            out_bytes = buf.getvalue()
        else:
            out_bytes = src_bytes
        out_sha = _hashlib.sha1(out_bytes).hexdigest()
        with pending_lock:
            if shot_id in pending_shots:
                pending_shots[shot_id]["bytes"] = out_bytes
                pending_shots[shot_id]["_badged_sha1"] = out_sha
                pending_shots[shot_id]["badge_handled"] = True
        return jsonify({"success": True})
    except Exception as exc:
        return jsonify({"success": False, "error": str(exc)})


@app.route("/api/save_shot", methods=["POST"])
def api_save_shot():
    b = request.get_json(silent=True) or {}
    art_nr = sanitize_id(b.get("artikel_nr"))
    shot_id = str(b.get("shot_id", ""))
    force_main = bool(b.get("force_main", False))
    with pending_lock:
        item = pending_shots.get(shot_id)
    if not art_nr or not item:
        return jsonify({"success": False, "error": "Artikel-Nr. oder Bild fehlt."})
    try:
        pil_img = ImageOps.exif_transpose(Image.open(io.BytesIO(item["bytes"]))).convert("RGB")
        if item.get("is_ai"):
            pil_img = label_ai_scene(pil_img)
        is_ai = bool(item.get("is_ai"))
        with media.gallery_lock:
            if item.get("is_ai") and (force_main or not (ARTICLES_DIR / art_nr / "01.webp").is_file()):
                return jsonify(success=False, error="KI-Szenen sind Zusatzbilder. Bitte zuerst ein Original als Hauptbild speichern.")
            fname, fpath = next_webp_filename(art_nr, force_main=force_main)
            if item.get("second_article"):
                if not force_main or item["second_article"] != art_nr or second_photo(art_nr) != item["clean_bytes"]:
                    raise ValueError("Bild 02 hat sich geändert. Bitte die Vorschau neu laden.")
            if force_main and not item.get("second_article") and b.get("keep_main") and fpath.is_file():
                with tempfile.TemporaryDirectory() as tmp:
                    photo = Path(tmp) / fname
                    save_webp_with_copyright(pil_img, photo, art_nr, is_ai=is_ai)
                    existing = media.snapshot(fpath.parent, list_article_images(art_nr))
                    media.prepend_main(fpath.parent, existing, photo.read_bytes())
            else:
                save_webp_with_copyright(pil_img, fpath, art_nr, is_ai=is_ai)
                _touch_meta(art_nr, {"uploaded_1und1_at": ""})
        if force_main and not item.get("second_article") and item.get("clean_bytes"):
            (CLEAN_MAIN_DIR / f"{art_nr}.jpg").write_bytes(item["clean_bytes"])
        return jsonify({"success": True, "filename": fname, "saved_path": f"{art_nr}/{fname}"})
    except Exception as exc:
        return jsonify({"success": False, "error": str(exc)})


def _touch_meta(art_nr, patch):
    art_dir = ARTICLES_DIR / art_nr
    art_dir.mkdir(parents=True, exist_ok=True)
    mp = art_dir / "meta.json"
    cur = {}
    if mp.exists():
        try:
            cur = json.loads(mp.read_text(encoding="utf-8"))
        except Exception:
            cur = {}
    cur.update(patch)
    cur["updated_at"] = datetime.now().strftime("%d.%m.%Y %H:%M")
    mp.write_text(json.dumps(cur, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


@app.route("/api/article/delete_img", methods=["POST"])
def api_article_delete_img():
    b = request.get_json(silent=True) or {}
    art_nr = sanitize_id(b.get("artikel_nr"))
    filename = str(b.get("filename") or "").strip()
    if not art_nr or not re.fullmatch(r"[0-9]{2,4}\.webp", filename):
        return jsonify({"success": False, "error": "Ungültige Artikel-Nr. oder Datei."}), 400
    target = ARTICLES_DIR / art_nr / filename
    if not target.is_file():
        return jsonify({"success": False, "error": "Datei nicht gefunden."}), 404
    with media.gallery_lock:
        target.unlink()
        _touch_meta(art_nr, {"uploaded_1und1_at": ""})
    return jsonify({"success": True, "images": list_article_images(art_nr)})


@app.route("/api/sftp/upload", methods=["POST"])
def api_sftp_upload():
    art_nr = sanitize_id((request.get_json(silent=True) or {}).get("artikel_nr"))
    res = uploader.upload_article_folder(art_nr, save_dir=str(ARTICLES_DIR), config_path=UPLOAD_CONFIG_PATH)
    if res.get("success") and art_nr:
        _touch_meta(art_nr, {"uploaded_1und1_at": datetime.now().strftime("%d.%m.%Y %H:%M")})
    return jsonify(res)


def start_https_server():
    if not (CERT_FILE.exists() and KEY_FILE.exists()):
        return
    srv = make_server("0.0.0.0", HTTPS_PORT, app, threaded=True, ssl_context=(str(CERT_FILE), str(KEY_FILE)))
    srv.serve_forever()


from stage2 import register_stage2
register_stage2(app, SHARED_DIR, ARTICLES_DIR, CONFIG_DIR, FLOUR_CSV, UPLOAD_CONFIG_PATH)

if __name__ == "__main__":
    threading.Thread(target=start_https_server, daemon=True).start()
    app.run(host="0.0.0.0", port=HTTP_PORT, threaded=True, use_reloader=False)