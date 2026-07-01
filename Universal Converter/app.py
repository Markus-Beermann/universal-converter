import os, subprocess, tempfile, uuid, math, zipfile, threading
from pathlib import Path
from flask import Flask, request, send_file, jsonify, render_template_string

try:
    from pillow_heif import register_heif_opener
    register_heif_opener()
    HEIF_SUPPORTED = True
except ImportError:
    HEIF_SUPPORTED = False

from PIL import Image, ImageDraw, ImageFont

app = Flask(__name__)
APP_DIR = Path(__file__).resolve().parent
PROJECT_DIR = APP_DIR.parent
UPLOAD_DIR = Path(tempfile.gettempdir()) / "universal_converter_uploads"
OUTPUT_DIR = Path(tempfile.gettempdir()) / "universal_converter_outputs"
CLOUD_OUTPUT_DIR = Path(os.environ.get("UNIVERSAL_CONVERTER_OUTPUT_DIR", PROJECT_DIR / "Universal Converter Export"))
UPLOAD_DIR.mkdir(exist_ok=True)
OUTPUT_DIR.mkdir(exist_ok=True)
CLOUD_OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

VIDEO_FORMATS = {"mp4","mov","avi","mkv","webm","flv","wmv","m4v","3gp","ts","ogv"}
AUDIO_FORMATS = {"mp3","wav","aac","flac","ogg","m4a","wma","opus","aiff","amr"}
IMAGE_FORMATS = {"jpg","jpeg","png","webp","heic","heif","bmp","tiff","gif","ico","avif"}

VIDEO_CODEC_MAP = {
    "mp4":  ["-c:v","libx264","-crf","23","-preset","fast","-c:a","aac","-b:a","128k"],
    "mov":  ["-c:v","libx264","-crf","23","-preset","fast","-c:a","aac","-b:a","128k"],
    "webm": ["-c:v","libvpx-vp9","-crf","30","-b:v","0","-c:a","libopus"],
    "mkv":  ["-c:v","libx264","-crf","23","-c:a","aac"],
    "avi":  ["-c:v","libxvid","-q:v","5","-c:a","mp3"],
    "flv":  ["-c:v","libx264","-ar","44100","-c:a","aac"],
    "m4v":  ["-c:v","libx264","-c:a","aac"],
    "3gp":  ["-c:v","libx264","-c:a","aac","-strict","experimental"],
    "ts":   ["-c:v","libx264","-c:a","aac"],
    "ogv":  ["-c:v","libtheora","-c:a","libvorbis"],
    "wmv":  ["-c:v","msmpeg4v2","-c:a","wmav2"],
}
AUDIO_CODEC_MAP = {
    "mp3":  ["-c:a","libmp3lame","-b:a","192k"],
    "wav":  ["-c:a","pcm_s16le"],
    "aac":  ["-c:a","aac","-b:a","192k"],
    "flac": ["-c:a","flac"],
    "ogg":  ["-c:a","libvorbis"],
    "m4a":  ["-c:a","aac","-b:a","192k"],
    "opus": ["-c:a","libopus"],
    "aiff": ["-c:a","pcm_s16le"],
    "amr":  ["-c:a","amr_nb","-ar","8000"],
    "wma":  ["-c:a","wmav2"],
}
PIL_FORMAT_MAP = {
    "jpg":"JPEG","jpeg":"JPEG","png":"PNG","webp":"WEBP",
    "bmp":"BMP","tiff":"TIFF","gif":"GIF","ico":"ICO","avif":"AVIF",
}

def get_category(ext):
    ext = ext.lower().lstrip(".")
    if ext in VIDEO_FORMATS: return "video"
    if ext in AUDIO_FORMATS: return "audio"
    if ext in IMAGE_FORMATS: return "image"
    return None

def upload_files(*field_names):
    files = []
    for field_name in field_names:
        files.extend(request.files.getlist(field_name))
    return [f for f in files if f and f.filename]

def save_upload(file):
    suffix = Path(file.filename).suffix or ".bin"
    tmp = UPLOAD_DIR / (uuid.uuid4().hex + suffix)
    file.save(tmp)
    return tmp

def safe_stem(filename, fallback="media"):
    stem = Path(filename or fallback).stem or fallback
    safe = "".join(ch if ch.isalnum() or ch in (" ", "-", "_") else "_" for ch in stem)
    safe = safe.strip(" ._")
    return safe or fallback

def unique_output_path(folder, filename):
    folder = Path(folder)
    path = folder / filename
    if not path.exists():
        return path
    stem = path.stem
    suffix = path.suffix
    counter = 2
    while True:
        candidate = folder / f"{stem}_{counter}{suffix}"
        if not candidate.exists():
            return candidate
        counter += 1

def send_outputs(outputs, zip_name):
    if len(outputs) == 1:
        out_path, download_name = outputs[0]
        return send_file(out_path, as_attachment=True, download_name=download_name)

    zip_path = OUTPUT_DIR / (uuid.uuid4().hex + ".zip")
    used_names = set()
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_STORED, allowZip64=True) as zf:
        for out_path, download_name in outputs:
            base = Path(download_name).stem
            suffix = Path(download_name).suffix
            arcname = download_name
            counter = 2
            while arcname in used_names:
                arcname = f"{base}_{counter}{suffix}"
                counter += 1
            used_names.add(arcname)
            zf.write(out_path, arcname=arcname)
    return send_file(zip_path, as_attachment=True, download_name=zip_name)

def convert_media(input_path, output_ext):
    output_ext = output_ext.lower().lstrip(".")
    src_ext = input_path.suffix.lower().lstrip(".")
    out_path = OUTPUT_DIR / (uuid.uuid4().hex + "." + output_ext)
    src_cat = get_category(src_ext)
    dst_cat = get_category(output_ext)
    if src_cat == "image" and dst_cat == "image":
        img = Image.open(input_path)
        fmt = PIL_FORMAT_MAP.get(output_ext)
        if not fmt: raise ValueError(f"Unsupported: {output_ext}")
        if img.mode in ("RGBA","P") and fmt == "JPEG": img = img.convert("RGB")
        if fmt == "ICO": img.save(out_path, format=fmt, sizes=[(64,64),(32,32),(16,16)])
        else: img.save(out_path, format=fmt, quality=92)
        return out_path
    if src_cat == "video":
        codecs = VIDEO_CODEC_MAP.get(output_ext) if dst_cat=="video" else AUDIO_CODEC_MAP.get(output_ext)
        if not codecs: raise ValueError(f"Unsupported: {output_ext}")
        r = subprocess.run(["ffmpeg","-y","-i",str(input_path)]+codecs+[str(out_path)], capture_output=True, text=True)
        if r.returncode != 0: raise RuntimeError(r.stderr[-800:])
        return out_path
    if src_cat == "audio" and dst_cat == "audio":
        codecs = AUDIO_CODEC_MAP.get(output_ext)
        if not codecs: raise ValueError(f"Unsupported: {output_ext}")
        r = subprocess.run(["ffmpeg","-y","-i",str(input_path)]+codecs+[str(out_path)], capture_output=True, text=True)
        if r.returncode != 0: raise RuntimeError(r.stderr[-800:])
        return out_path
    raise ValueError(f"Cannot convert {src_ext} to {output_ext}")

def compress_video_full_hd(input_path, out_path=None):
    out_path = Path(out_path) if out_path else OUTPUT_DIR / (uuid.uuid4().hex + ".mp4")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    vf = "scale=w='min(1920,iw)':h='min(1080,ih)':force_original_aspect_ratio=decrease:force_divisible_by=2,setsar=1"
    cmd = [
        "ffmpeg", "-y", "-i", str(input_path),
        "-map", "0:v:0", "-map", "0:a?",
        "-map_metadata", "0",
        "-vf", vf,
        "-c:v", "libx264",
        "-preset", "medium",
        "-crf", "26",
        "-pix_fmt", "yuv420p",
        "-c:a", "aac",
        "-b:a", "128k",
        "-movflags", "+faststart",
        str(out_path),
    ]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(r.stderr[-1200:])
    return out_path

PAPER_SIZES_MM = {
    "A4":  (210, 297),
    "A3":  (297, 420),
    "A2":  (420, 594),
    "A1":  (594, 841),
    "Letter": (216, 279),
}

def make_checker_img(w, h, sq=16):
    img = Image.new("RGB", (w, h), (255, 255, 255))
    draw = ImageDraw.Draw(img)
    for cy in range(0, h, sq):
        for cx in range(0, w, sq):
            if (cx // sq + cy // sq) % 2 == 0:
                draw.rectangle([cx, cy, cx+sq-1, cy+sq-1], fill=(210, 210, 210))
    return img

def make_poster_pdf(img_path, grid, dpi=150, fit="contain",
                    align_x=0.5, align_y=0.5, bg_color="white",
                    paper="A4", single_page=False):
    cols, rows = map(int, grid.split("x"))
    MM = 25.4
    pw_mm, ph_mm = PAPER_SIZES_MM.get(paper, (210, 297))
    page_w = int(round(pw_mm / MM * dpi))
    page_h = int(round(ph_mm / MM * dpi))
    margin  = int(round(10 / MM * dpi))
    overlap = int(round(5  / MM * dpi))
    cell_w  = page_w - 2 * margin
    cell_h  = page_h - 2 * margin

    if single_page:
        cols, rows, overlap = 1, 1, 0

    total_w = cols * cell_w - (cols - 1) * overlap
    total_h = rows * cell_h - (rows - 1) * overlap

    src = Image.open(img_path).convert("RGBA")
    iW, iH = src.size

    if fit == "stretch":
        dW, dH, dX, dY = total_w, total_h, 0, 0
    elif fit == "cover":
        s = max(total_w / iW, total_h / iH)
        dW, dH = int(iW * s), int(iH * s)
        dX, dY = int((total_w - dW) * align_x), int((total_h - dH) * align_y)
    else:  # contain
        s = min(total_w / iW, total_h / iH)
        dW, dH = int(iW * s), int(iH * s)
        dX, dY = int((total_w - dW) * align_x), int((total_h - dH) * align_y)

    # Build poster canvas (fully transparent — we composite correctly per tile)
    poster_canvas = Image.new("RGBA", (total_w, total_h), (0, 0, 0, 0))
    scaled = src.resize((dW, dH), Image.LANCZOS)
    poster_canvas.paste(scaled, (dX, dY), mask=scaled.split()[3])

    # Background for flattening RGBA → RGB
    if bg_color == "white":
        flat_bg = (255, 255, 255)
        use_checker = False
    elif bg_color == "black":
        flat_bg = (0, 0, 0)
        use_checker = False
    else:
        flat_bg = (255, 255, 255)   # fallback, overridden by checker
        use_checker = True

    try:
        font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", max(12, dpi // 15))
    except Exception:
        font = ImageFont.load_default()

    sq = max(8, dpi // 20)   # checker square size scales with DPI

    pages = []
    for row in range(rows):
        for col in range(cols):
            sx = col * (cell_w - overlap)
            sy = row * (cell_h - overlap)
            tile = poster_canvas.crop((sx, sy, sx + cell_w, sy + cell_h))

            page = Image.new("RGB", (page_w, page_h), (255, 255, 255))

            # Correct background under tile
            if use_checker:
                bg_layer = make_checker_img(cell_w, cell_h, sq)
            else:
                bg_layer = Image.new("RGB", (cell_w, cell_h), flat_bg)

            # Alpha-composite: paste image over background using real alpha
            alpha = tile.split()[3]
            bg_layer.paste(tile.convert("RGB"), mask=alpha)
            page.paste(bg_layer, (margin, margin))
            draw = ImageDraw.Draw(page)
            gray = (175,175,175); mk = max(10,dpi//20)
            tx,ty,bx,by = margin,margin,margin+cell_w,margin+cell_h
            for (x,y,dx,dy) in [(tx,ty,-mk,0),(tx,ty,0,-mk),(bx,ty,mk,0),(bx,ty,0,-mk),
                                 (tx,by,-mk,0),(tx,by,0,mk),(bx,by,mk,0),(bx,by,0,mk)]:
                draw.line([(x,y),(x+dx,y+dy)], fill=gray, width=1)
            def dashed(x0,y0,x1,y1,d=8):
                ln=math.hypot(x1-x0,y1-y0); steps=max(1,int(ln/d))
                for i in range(0,steps,2):
                    t0,t1=i/steps,min((i+1)/steps,1)
                    draw.line([(x0+(x1-x0)*t0,y0+(y1-y0)*t0),(x0+(x1-x0)*t1,y0+(y1-y0)*t1)],fill=(210,210,210),width=1)
            if col>0: dashed(tx,ty,tx,by)
            if row>0: dashed(tx,ty,bx,ty)
            num = row*cols+col+1
            draw.text((margin, page_h-margin+4), f"Seite {num}/{rows*cols}  [{col+1},{row+1}]  {grid} Poster  {dpi}DPI", fill=(180,180,180), font=font)
            pages.append(page)

    out_path = OUTPUT_DIR / (uuid.uuid4().hex+"_poster.pdf")
    pages[0].save(out_path,"PDF",resolution=dpi,save_all=True,append_images=pages[1:])
    return out_path

@app.route("/")
def index():
    return render_template_string(HTML)

@app.route("/convert", methods=["POST"])
def convert():
    if "file" not in request.files: return jsonify(error="No file"),400
    file=request.files["file"]; target=request.form.get("target_format","").strip()
    if not target: return jsonify(error="No target"),400
    tmp=save_upload(file)
    try: out=convert_media(tmp,target)
    except Exception as e: tmp.unlink(missing_ok=True); return jsonify(error=str(e)),500
    tmp.unlink(missing_ok=True)
    return send_file(out,as_attachment=True,download_name=f"{safe_stem(file.filename)}.{target.lstrip('.')}")

@app.route("/convert-batch", methods=["POST"])
def convert_batch():
    files = upload_files("files", "file")
    target = request.form.get("target_format", "").strip().lstrip(".")
    if not files: return jsonify(error="No files"),400
    if not target: return jsonify(error="No target"),400

    tmp_paths = []
    outputs = []
    try:
        for file in files:
            tmp = save_upload(file)
            tmp_paths.append(tmp)
            out = convert_media(tmp, target)
            outputs.append((out, f"{safe_stem(file.filename)}.{target}"))
    except Exception as e:
        return jsonify(error=str(e)),500
    finally:
        for tmp in tmp_paths:
            tmp.unlink(missing_ok=True)

    return send_outputs(outputs, f"konvertiert_{target}.zip")

@app.route("/compress-videos", methods=["POST"])
def compress_videos():
    files = upload_files("files", "file")
    if not files: return jsonify(error="No files"),400

    tmp_paths = []
    outputs = []
    try:
        for file in files:
            src_ext = Path(file.filename).suffix.lower().lstrip(".")
            if get_category(src_ext) != "video":
                raise ValueError(f"{file.filename} ist kein unterstuetztes Video")
            tmp = save_upload(file)
            tmp_paths.append(tmp)
            out = compress_video_full_hd(tmp)
            outputs.append((out, f"{safe_stem(file.filename)}_full_hd.mp4"))
    except Exception as e:
        return jsonify(error=str(e)),500
    finally:
        for tmp in tmp_paths:
            tmp.unlink(missing_ok=True)

    return send_outputs(outputs, "full_hd_videos.zip")

@app.route("/compress-videos-save", methods=["POST"])
def compress_videos_save():
    files = upload_files("files", "file")
    if not files: return jsonify(error="No files"),400

    tmp_paths = []
    saved = []
    try:
        CLOUD_OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
        for file in files:
            src_ext = Path(file.filename).suffix.lower().lstrip(".")
            if get_category(src_ext) != "video":
                raise ValueError(f"{file.filename} ist kein unterstuetztes Video")
            tmp = save_upload(file)
            tmp_paths.append(tmp)
            out_name = f"{safe_stem(file.filename)}_full_hd.mp4"
            out_path = unique_output_path(CLOUD_OUTPUT_DIR, out_name)
            compress_video_full_hd(tmp, out_path)
            saved.append({"name": out_path.name, "path": str(out_path)})
    except Exception as e:
        return jsonify(error=str(e)),500
    finally:
        for tmp in tmp_paths:
            tmp.unlink(missing_ok=True)

    return jsonify(
        ok=True,
        count=len(saved),
        output_dir=str(CLOUD_OUTPUT_DIR),
        files=saved,
    )

@app.route("/open-output-folder", methods=["POST"])
def open_output_folder():
    CLOUD_OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    subprocess.run(["open", str(CLOUD_OUTPUT_DIR)], check=False)
    return jsonify(ok=True, output_dir=str(CLOUD_OUTPUT_DIR))

@app.route("/shutdown", methods=["POST"])
def shutdown():
    threading.Timer(0.4, lambda: os._exit(0)).start()
    return jsonify(ok=True, message="Universal Converter wird geschlossen.")

@app.route("/poster", methods=["POST"])
def poster():
    if "file" not in request.files: return jsonify(error="No file"),400
    file=request.files["file"]
    grid   = request.form.get("grid","2x2")
    dpi    = int(request.form.get("dpi","150"))
    fit    = request.form.get("fit","contain")
    ax     = float(request.form.get("align_x","0.5"))
    ay     = float(request.form.get("align_y","0.5"))
    bg     = request.form.get("bg","white")
    orient = request.form.get("orient","auto")
    paper  = request.form.get("paper","A4")       # NEW: A4, A3, A2, A1, Letter
    single = request.form.get("single_page","0") == "1"  # NEW: single large page

    if orient in ("landscape","portrait") and "x" in grid:
        c,r=map(int,grid.split("x"))
        if orient=="landscape" and r>c: grid=f"{r}x{c}"
        elif orient=="portrait" and c>r: grid=f"{r}x{c}"
    suffix=Path(file.filename).suffix or ".png"
    tmp=UPLOAD_DIR/(uuid.uuid4().hex+suffix); file.save(tmp)
    try: out=make_poster_pdf(tmp,grid,dpi,fit,ax,ay,bg,paper,single)
    except Exception as e: tmp.unlink(missing_ok=True); return jsonify(error=str(e)),500
    tmp.unlink(missing_ok=True)
    cols,rows=map(int,grid.split("x"))
    pages=1 if single else cols*rows
    return send_file(out,as_attachment=True,download_name=f"{Path(file.filename).stem}_poster_{paper}_{pages}s.pdf")

HTML = r"""<!DOCTYPE html>
<html lang="de">
<head>
<meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Universal Converter</title>
<link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&family=Space+Mono:wght@400;700&display=swap" rel="stylesheet">
<style>
:root{--bg:#0a0a0f;--surface:#12121a;--border:#1e1e2e;--accent:#e8ff47;--accent2:#ff6b35;--purple:#a064ff;--text:#e8e8f0;--muted:#5a5a7a;--r:12px;--font-main:'Inter',-apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif;--font-mono:'Space Mono',monospace}
*{box-sizing:border-box;margin:0;padding:0}
body{background:var(--bg);color:var(--text);font-family:var(--font-main);min-height:100vh;overflow-x:hidden}
body::before{content:'';position:fixed;inset:0;z-index:0;background-image:linear-gradient(var(--border) 1px,transparent 1px),linear-gradient(90deg,var(--border) 1px,transparent 1px);background-size:60px 60px;mask-image:radial-gradient(ellipse 80% 80% at 50% 20%,black 30%,transparent 100%);pointer-events:none}
.glow{position:fixed;top:-20%;left:50%;transform:translateX(-50%);width:600px;height:400px;background:radial-gradient(ellipse,rgba(232,255,71,.07) 0%,transparent 70%);pointer-events:none;z-index:0}
.wrap{position:relative;z-index:1;max-width:880px;margin:0 auto;padding:40px 22px 80px}
.app-close{position:fixed;top:18px;right:18px;z-index:5;padding:8px 12px;border-radius:8px;border:1.5px solid var(--border);background:rgba(18,18,26,.86);color:var(--muted);font-family:var(--font-main);font-size:.78rem;font-weight:800;text-transform:uppercase;cursor:pointer;transition:all .16s}
.app-close:hover{border-color:var(--accent2);color:var(--accent2);background:rgba(255,107,53,.1)}
header{text-align:center;margin-bottom:42px}
.logo{font-size:.75rem;letter-spacing:0;color:var(--accent);font-family:var(--font-mono);text-transform:uppercase;margin-bottom:13px}
h1{font-size:clamp(2.45rem,5.4vw,3.65rem);font-weight:800;line-height:1.04;background:linear-gradient(135deg,#fff 30%,var(--accent) 100%);-webkit-background-clip:text;-webkit-text-fill-color:transparent;background-clip:text}
.sub{margin-top:12px;color:var(--muted);font-size:.98rem;line-height:1.45}
.tabs{display:flex;gap:0;margin-bottom:30px;border:1.5px solid var(--border);border-radius:var(--r);overflow:hidden}
.tab{flex:1;padding:16px 13px;text-align:center;cursor:pointer;font-family:var(--font-main);font-size:1.05rem;font-weight:800;letter-spacing:0;text-transform:uppercase;transition:all .2s;color:var(--muted);background:var(--surface);border:none}
.tab:not(:last-child){border-right:1.5px solid var(--border)}
.tab.active{background:rgba(232,255,71,.07);color:var(--accent)}
.panel{display:none}.panel.active{display:block}
.dz{border:2px dashed var(--border);border-radius:var(--r);padding:46px 22px;text-align:center;cursor:pointer;transition:all .25s;background:var(--surface)}
.dz:hover,.dz.over{border-color:var(--accent);background:rgba(232,255,71,.03)}
.dz-icon{font-size:2rem;margin-bottom:11px;display:block}
.dz-title{font-size:1.3rem;font-weight:800;margin-bottom:5px}
.dz-sub{color:var(--muted);font-size:.9rem;line-height:1.45}
input[type=file]{display:none}
.fc{margin-top:13px;padding:8px 13px;background:rgba(232,255,71,.07);border-radius:7px;font-family:var(--font-mono);font-size:.77rem;color:var(--accent);display:none;word-break:break-all}
.lbl{font-size:1.16rem;letter-spacing:0;text-transform:uppercase;color:var(--text);font-weight:800;line-height:1.2;margin-bottom:10px}
.catbar{display:flex;gap:6px;flex-wrap:wrap;margin-bottom:13px}
.cpill{padding:6px 15px;border-radius:99px;border:1.5px solid var(--border);cursor:pointer;font-size:.84rem;font-weight:700;letter-spacing:0;text-transform:uppercase;font-family:var(--font-main);transition:all .18s;background:var(--surface);color:var(--muted)}
.cpill.active,.cpill:hover{border-color:var(--accent);color:var(--accent);background:rgba(232,255,71,.05)}
.fmts{display:flex;flex-wrap:wrap;gap:6px}
.fb{padding:6px 12px;border-radius:7px;border:1.5px solid var(--border);background:var(--surface);color:var(--muted);cursor:pointer;font-family:var(--font-mono);font-size:.72rem;text-transform:uppercase;transition:all .16s;letter-spacing:0}
.fb:hover{border-color:var(--accent2);color:var(--accent2)}
.fb.sel{border-color:var(--accent);background:rgba(232,255,71,.09);color:var(--accent);font-weight:700}
.video-tool{margin-bottom:18px;padding:14px;border:1.5px solid rgba(255,107,53,.28);border-radius:var(--r);background:rgba(255,107,53,.06)}
.preset{width:100%;padding:13px;border-radius:8px;border:1.5px solid var(--border);background:var(--surface);color:var(--muted);cursor:pointer;font-family:var(--font-main);font-size:1.05rem;font-weight:800;letter-spacing:0;text-transform:uppercase;text-align:left;transition:all .16s}
.preset:hover,.preset.active{border-color:var(--accent2);background:rgba(255,107,53,.12);color:var(--accent2)}
.queue-actions{display:grid;grid-template-columns:1fr 1fr;gap:8px;margin-top:10px}
@media(max-width:580px){.queue-actions{grid-template-columns:1fr}}
.small-action{padding:10px 11px;border-radius:8px;border:1.5px solid var(--border);background:var(--surface);color:var(--muted);cursor:pointer;font-family:var(--font-main);font-size:.86rem;font-weight:800;letter-spacing:0;text-transform:uppercase;transition:all .16s}
.small-action:hover{border-color:var(--accent2);color:var(--accent2);background:rgba(255,107,53,.08)}
.small-action:disabled{opacity:.35;cursor:not-allowed}
.video-report{margin-top:13px;border:1.5px solid rgba(255,107,53,.18);border-radius:9px;background:rgba(10,10,15,.34);overflow:hidden}
.vitem{padding:12px;border-top:1px solid rgba(255,107,53,.14)}
.vitem:first-child{border-top:none}
.vhead{display:flex;justify-content:space-between;gap:12px;align-items:flex-start}
.vname{font-size:.98rem;font-weight:800;line-height:1.35;word-break:break-word}
.vmeta{font-family:var(--font-mono);font-size:.66rem;color:var(--muted);line-height:1.65;white-space:nowrap;text-align:right}
.vtargets{display:grid;grid-template-columns:repeat(3,1fr);gap:7px;margin-top:10px}
.vtarget{padding:9px;border:1.5px solid var(--border);border-radius:8px;background:rgba(18,18,26,.75);min-width:0}
.vfmt{font-family:var(--font-mono);font-size:.68rem;letter-spacing:0;color:var(--accent2);font-weight:700}
.vsize{font-size:1rem;font-weight:800;margin-top:4px;color:var(--text)}
.vres{font-family:var(--font-mono);font-size:.63rem;color:var(--muted);margin-top:3px;line-height:1.45}
@media(max-width:700px){.vhead{display:block}.vmeta{text-align:left;margin-top:5px;white-space:normal}.vtargets{grid-template-columns:1fr}}
.file-lines{margin-top:6px;display:grid;gap:3px;color:var(--text)}
.file-line{white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.file-more{color:var(--muted)}
/* poster opts */
.popts{display:grid;grid-template-columns:1fr 1fr 1fr;gap:13px;margin-top:20px}
@media(max-width:580px){.popts{grid-template-columns:1fr 1fr}}
.og>label{display:block;font-size:.95rem;letter-spacing:0;text-transform:uppercase;color:var(--text);font-weight:800;margin-bottom:7px}
.ocards{display:flex;gap:5px;flex-wrap:wrap}
.oc{padding:8px 11px;border-radius:8px;border:1.5px solid var(--border);cursor:pointer;font-family:var(--font-main);font-size:.82rem;font-weight:700;text-align:center;transition:all .16s;background:var(--surface);color:var(--muted);min-width:58px}
.oc:hover{border-color:var(--purple);color:var(--purple)}
.oc.sel{border-color:var(--purple);background:rgba(160,100,255,.1);color:var(--purple);font-weight:700}
.oc small{display:block;font-size:.61rem;margin-top:2px;opacity:.63}
/* placement box */
.place-box{display:flex;gap:24px;align-items:flex-start;flex-wrap:wrap;margin-top:20px;padding:16px;background:rgba(160,100,255,.05);border:1px solid rgba(160,100,255,.14);border-radius:var(--r)}
/* 3x3 grid */
.a9{display:inline-grid;grid-template-columns:repeat(3,42px);grid-template-rows:repeat(3,42px);gap:3px;background:var(--border);padding:3px;border-radius:8px}
.ac{width:42px;height:42px;background:var(--surface);border-radius:5px;cursor:pointer;display:flex;align-items:center;justify-content:center;font-size:1.05rem;transition:all .14s;border:1.5px solid transparent;color:var(--muted)}
.ac:hover{background:rgba(160,100,255,.15);border-color:var(--purple);color:var(--purple)}
.ac.sel{background:rgba(160,100,255,.22);border-color:var(--purple);color:#fff}
.ac-cap{font-size:.78rem;color:var(--muted);margin-top:5px;text-align:center}
/* toggles */
.tcol{flex:1;min-width:170px;display:flex;flex-direction:column;gap:13px}
.tg>label{display:block;font-size:.95rem;letter-spacing:0;text-transform:uppercase;color:var(--text);font-weight:800;margin-bottom:7px}
.prow{display:flex;gap:5px;flex-wrap:wrap}
.pp{padding:6px 12px;border-radius:99px;border:1.5px solid var(--border);font-family:var(--font-main);font-size:.82rem;font-weight:700;letter-spacing:0;text-transform:uppercase;cursor:pointer;color:var(--muted);background:var(--surface);transition:all .14s}
.pp:hover{border-color:var(--purple);color:var(--purple)}
.pp.sel{border-color:var(--purple);color:var(--purple);background:rgba(160,100,255,.09)}
.hint{font-size:.8rem;color:var(--muted);margin-top:5px;line-height:1.45}
/* preview */
.prev-wrap{margin-top:22px;background:var(--surface);border-radius:var(--r);border:1.5px solid var(--border);padding:15px}
.prev-inner{display:flex;gap:18px;align-items:flex-start;flex-wrap:wrap}
#canvas-grid{max-width:100%;border-radius:5px;box-shadow:0 3px 14px rgba(0,0,0,.5)}
.prev-right{flex:1;min-width:150px}
.prev-title{font-size:.95rem;letter-spacing:0;text-transform:uppercase;color:var(--purple);font-weight:800;margin-bottom:7px}
#canvas-page{background:#fff;border-radius:4px;box-shadow:0 2px 10px rgba(0,0,0,.4);display:block}
#prev-info{font-family:var(--font-mono);font-size:.7rem;color:var(--muted);line-height:1.75;margin-top:11px}
/* buttons */
.abtn{display:block;width:100%;margin-top:22px;padding:16px 14px;border:none;border-radius:var(--r);cursor:pointer;transition:all .2s;font-family:var(--font-main);font-size:1.08rem;font-weight:800;letter-spacing:0;text-transform:uppercase}
.abtn.primary{background:var(--accent);color:#0a0a0f}
.abtn.poster{background:var(--purple);color:#fff}
.abtn:hover{transform:translateY(-2px)}
.abtn.primary:hover{box-shadow:0 7px 24px rgba(232,255,71,.23)}
.abtn.poster:hover{box-shadow:0 7px 24px rgba(160,100,255,.26)}
.abtn:disabled{opacity:.35;cursor:not-allowed;transform:none;box-shadow:none}
.pw{margin-top:16px;display:none}
.pb{height:3px;background:var(--border);border-radius:99px;overflow:hidden;margin-bottom:7px}
.pf{height:100%;width:0%;border-radius:99px;transition:width .4s}
.pf.c{background:linear-gradient(90deg,var(--accent),var(--accent2))}
.pf.p{background:linear-gradient(90deg,var(--purple),#ff6b9d)}
.pl{font-family:var(--font-mono);font-size:.72rem;color:var(--muted);text-align:center}
.lower-overview{display:grid;gap:14px}
.target-strip{display:grid;grid-template-columns:repeat(3,1fr);gap:9px}
.target-static{border:1.5px solid var(--border);border-radius:8px;background:var(--surface);padding:12px;min-width:0}
.target-static strong{display:block;font-family:var(--font-mono);font-size:.95rem;letter-spacing:0;color:var(--accent2);margin-bottom:6px}
.target-static span{display:block;font-size:.78rem;line-height:1.55;color:var(--muted)}
.format-grid{display:grid;grid-template-columns:1fr 1fr 1fr;gap:10px}
.format-group{border:1.5px solid var(--border);border-radius:8px;background:var(--surface);padding:12px;min-width:0}
.format-head{display:flex;align-items:center;justify-content:space-between;gap:8px;margin-bottom:9px}
.format-title{font-size:1.14rem;font-weight:800;color:var(--text)}
.format-count{font-family:var(--font-mono);font-size:.62rem;color:var(--muted)}
.finfo{display:flex;gap:5px;flex-wrap:wrap;margin-top:0}
.tag{padding:3px 8px;border-radius:99px;font-size:.63rem;font-family:var(--font-mono);letter-spacing:0;text-transform:uppercase}
.tag.v{background:rgba(255,107,53,.13);color:var(--accent2);border:1px solid rgba(255,107,53,.27)}
.tag.a{background:rgba(100,180,255,.09);color:#64b4ff;border:1px solid rgba(100,180,255,.21)}
.tag.i{background:rgba(160,100,255,.09);color:var(--purple);border:1px solid rgba(160,100,255,.21)}
@media(max-width:760px){.target-strip,.format-grid{grid-template-columns:1fr}}
.div{border:none;border-top:1px solid var(--border);margin:26px 0}
.toast{position:fixed;bottom:26px;left:50%;transform:translateX(-50%) translateY(100px);padding:10px 22px;border-radius:99px;font-family:var(--font-mono);font-size:.77rem;transition:transform .4s cubic-bezier(.34,1.56,.64,1);z-index:999;pointer-events:none}
.toast.show{transform:translateX(-50%) translateY(0)}
.toast.ok{background:var(--accent);color:#0a0a0f}
.toast.err{background:#ff4444;color:#fff}
footer{text-align:center;color:var(--muted);font-family:var(--font-mono);font-size:.67rem;letter-spacing:0;margin-top:50px}
</style>
</head>
<body>
<div class="glow"></div>
<button class="app-close" id="app-close">App schlie&szlig;en</button>
<div class="wrap">

<header>
  <div class="logo">&#10022; Universal Converter</div>
  <h1>Universal<br>Converter</h1>
  <p class="sub">Video &middot; Audio &middot; Bild &middot; Poster-Druck</p>
</header>

<div class="tabs">
  <button class="tab active" data-mode="convert">&#x1F504; Konvertieren</button>
  <button class="tab" data-mode="poster">&#x1F5A8; Poster-Druck</button>
</div>

<!-- CONVERT -->
<div class="panel active" id="panel-convert">
  <div class="dz" id="dz-c"><span class="dz-icon">&#x2B06;</span><div class="dz-title">Dateien hierher ziehen</div><div class="dz-sub">mehrere Videos aus iCloud/Finder oder klicken</div><div class="fc" id="fc-c"></div><input type="file" id="fi-c" multiple></div>
  <div id="fmt-s" style="display:none;margin-top:24px">
    <hr class="div" style="margin-top:0">
    <div class="video-tool" id="video-tool" style="display:none">
      <div class="lbl">Video-Verkleinerung</div>
      <button type="button" class="preset active" id="fullhd-preset">Full-HD Warteschlange</button>
      <div class="hint">Max. 1920&times;1080, H.264/AAC. Speichert einzelne MP4-Dateien in den iCloud-Ordner Universal Converter Export.</div>
      <div class="video-report" id="video-report" style="display:none"></div>
      <div class="queue-actions">
        <button type="button" class="small-action" id="open-output">Ausgabeordner öffnen</button>
        <button type="button" class="small-action" id="zipbtn" disabled>ZIP erstellen</button>
      </div>
    </div>
    <div class="lbl">Kategorie</div>
    <div class="catbar" id="catbar">
      <button class="cpill active" data-cat="all">Alle</button>
      <button class="cpill" data-cat="video">&#x1F4F9; Video</button>
      <button class="cpill" data-cat="audio">&#x1F3B5; Audio</button>
      <button class="cpill" data-cat="image">&#x1F5BC; Bild</button>
    </div>
    <div class="lbl" style="margin-top:13px">Zielformat</div>
    <div class="fmts" id="fmtg"></div>
  </div>
  <button class="abtn primary" id="cbtn" disabled>Konvertieren &#x2192;</button>
  <div class="pw" id="pw-c"><div class="pb"><div class="pf c" id="pf-c"></div></div><div class="pl" id="pl-c">L&auml;uft&hellip;</div></div>
</div>

<!-- POSTER -->
<div class="panel" id="panel-poster">
  <div class="dz" id="dz-p"><span class="dz-icon">&#x1F5BC;</span><div class="dz-title">Bild hierher ziehen</div><div class="dz-sub">PNG &middot; JPG &middot; HEIC &middot; WEBP&hellip; oder klicken</div><div class="fc" id="fc-p"></div><input type="file" id="fi-p" accept="image/*,.heic,.heif"></div>

  <div class="popts">
    <div class="og"><label>Seitenanzahl</label><div class="ocards" id="gc">
      <div class="oc sel" data-grid="2x2">4<small>Seiten</small></div>
      <div class="oc" data-grid="2x4">8<small>Seiten</small></div>
      <div class="oc" data-grid="3x3">9<small>Seiten</small></div>
      <div class="oc" data-grid="4x4">16<small>Seiten</small></div>
    </div></div>
    <div class="og"><label>Seitenformat</label><div class="ocards" id="oc">
      <div class="oc sel" data-orient="auto">Auto</div>
      <div class="oc" data-orient="portrait">Hoch<small>format</small></div>
      <div class="oc" data-orient="landscape">Quer<small>format</small></div>
    </div></div>
    <div class="og"><label>Papier&shy;gr&ouml;&szlig;e</label><div class="ocards" id="pc">
      <div class="oc sel" data-paper="A4">A4<small>21&times;29.7</small></div>
      <div class="oc" data-paper="A3">A3<small>29.7&times;42</small></div>
      <div class="oc" data-paper="A2">A2<small>42&times;59.4</small></div>
      <div class="oc" data-paper="A1">A1<small>59.4&times;84.1</small></div>
      <div class="oc" data-paper="Letter">Letter<small>21.6&times;27.9</small></div>
    </div></div>
    <div class="og"><label>DPI / Qualit&auml;t</label><div class="ocards" id="dc">
      <div class="oc" data-dpi="100">100<small>Entwurf</small></div>
      <div class="oc sel" data-dpi="150">150<small>gut</small></div>
      <div class="oc" data-dpi="300">300<small>Druck</small></div>
    </div></div>
  </div>

  <!-- Placement -->
  <div class="place-box">
    <div>
      <div class="lbl" style="margin-bottom:8px">Bildposition</div>
      <div class="a9" id="a9">
        <div class="ac" data-ax="0"   data-ay="0"  >&#8598;</div>
        <div class="ac" data-ax="0.5" data-ay="0"  >&#8593;</div>
        <div class="ac" data-ax="1"   data-ay="0"  >&#8599;</div>
        <div class="ac" data-ax="0"   data-ay="0.5">&#8592;</div>
        <div class="ac sel" data-ax="0.5" data-ay="0.5">&#9675;</div>
        <div class="ac" data-ax="1"   data-ay="0.5">&#8594;</div>
        <div class="ac" data-ax="0"   data-ay="1"  >&#8601;</div>
        <div class="ac" data-ax="0.5" data-ay="1"  >&#8595;</div>
        <div class="ac" data-ax="1"   data-ay="1"  >&#8600;</div>
      </div>
      <div class="ac-cap" id="ac-cap">Mitte</div>
    </div>
    <div class="tcol">
      <div class="tg"><label>Skalierung</label>
        <div class="prow" id="fit-r">
          <div class="pp sel" data-fit="contain">Einpassen</div>
          <div class="pp" data-fit="cover">F&uuml;llen</div>
          <div class="pp" data-fit="stretch">Strecken</div>
        </div>
        <div class="hint" id="fit-h">Ganzes Bild sichtbar &mdash; freier Rand bleibt wei&szlig;</div>
      </div>
      <div class="tg"><label>Hintergrund</label>
        <div class="prow" id="bg-r">
          <div class="pp sel" data-bg="white">Wei&szlig;</div>
          <div class="pp" data-bg="transparent">Transparent</div>
        </div>
      </div>
    </div>
  </div>

  <!-- Preview -->
  <div class="prev-wrap" id="prev-wrap" style="display:none">
    <div class="lbl" style="margin-bottom:11px">Live-Vorschau</div>
    <div class="prev-inner">
      <canvas id="canvas-grid"></canvas>
      <div class="prev-right">
        <div class="prev-title">Seite 1 &mdash; Detailansicht</div>
        <canvas id="canvas-page" width="140" height="198"></canvas>
        <div id="prev-info"></div>
      </div>
    </div>
  </div>

  <button class="abtn poster" id="pbtn" disabled>&#x1F5A8; Poster-PDF erstellen</button>
  <div class="pw" id="pw-p"><div class="pb"><div class="pf p" id="pf-p"></div></div><div class="pl" id="pl-p">PDF wird erstellt&hellip;</div></div>
</div>

<hr class="div">
<div class="lower-overview">
  <div>
    <div class="lbl">Zielprofile</div>
    <div class="target-strip">
      <div class="target-static"><strong>MP4</strong><span>H.264 / AAC</span><span>max. 1920&times;1080</span></div>
      <div class="target-static"><strong>AVI</strong><span>Xvid / MP3</span><span>max. 1920&times;1080</span></div>
      <div class="target-static"><strong>MOV</strong><span>H.264 / AAC</span><span>max. 1920&times;1080</span></div>
    </div>
  </div>
  <div>
    <div class="lbl">Unterst&uuml;tzte Formate</div>
    <div class="format-grid">
      <div class="format-group">
        <div class="format-head"><div class="format-title">Video</div><div class="format-count">11</div></div>
        <div class="finfo">
          <span class="tag v">MP4</span><span class="tag v">MOV</span><span class="tag v">AVI</span><span class="tag v">MKV</span><span class="tag v">WEBM</span><span class="tag v">FLV</span><span class="tag v">WMV</span><span class="tag v">M4V</span><span class="tag v">3GP</span><span class="tag v">TS</span><span class="tag v">OGV</span>
        </div>
      </div>
      <div class="format-group">
        <div class="format-head"><div class="format-title">Audio</div><div class="format-count">10</div></div>
        <div class="finfo">
          <span class="tag a">MP3</span><span class="tag a">WAV</span><span class="tag a">AAC</span><span class="tag a">FLAC</span><span class="tag a">OGG</span><span class="tag a">M4A</span><span class="tag a">WMA</span><span class="tag a">OPUS</span><span class="tag a">AIFF</span><span class="tag a">AMR</span>
        </div>
      </div>
      <div class="format-group">
        <div class="format-head"><div class="format-title">Bild</div><div class="format-count">11</div></div>
        <div class="finfo">
          <span class="tag i">JPG</span><span class="tag i">JPEG</span><span class="tag i">PNG</span><span class="tag i">WEBP</span><span class="tag i">HEIC</span><span class="tag i">HEIF</span><span class="tag i">AVIF</span><span class="tag i">BMP</span><span class="tag i">TIFF</span><span class="tag i">GIF</span><span class="tag i">ICO</span>
        </div>
      </div>
    </div>
  </div>
</div>
<footer style="margin-top:38px">Powered by FFmpeg &middot; Pillow &middot; Universal Converter</footer>
</div>
<div class="toast" id="toast"></div>

<script>
// Tabs
document.querySelectorAll(".tab").forEach(t=>t.addEventListener("click",()=>{
  document.querySelectorAll(".tab,.panel").forEach(x=>x.classList.remove("active"));
  t.classList.add("active"); document.getElementById("panel-"+t.dataset.mode).classList.add("active");
}));

document.getElementById("app-close").addEventListener("click",async()=>{
  try{
    await fetch("/shutdown",{method:"POST"});
    document.body.innerHTML='<div style="min-height:100vh;display:grid;place-items:center;background:#0a0a0f;color:#e8e8f0;font-family:Inter,-apple-system,BlinkMacSystemFont,Segoe UI,sans-serif;text-align:center;padding:24px"><div><h1 style="font-size:2rem;margin-bottom:10px">Universal Converter wurde geschlossen.</h1><p style="color:#5a5a7a">Du kannst dieses Fenster jetzt schlie&szlig;en.</p></div></div>';
  }catch(e){
    toast("&#10007; App konnte nicht geschlossen werden","err");
  }
});

// Shared
const VF=["mp4","mov","avi","mkv","webm","flv","wmv","m4v","3gp","ts","ogv"];
const AF=["mp3","wav","aac","flac","ogg","m4a","wma","opus","aiff","amr"];
const IF=["jpg","jpeg","png","webp","bmp","tiff","gif","ico","avif"];
const IIN=[...IF,"heic","heif"];
const EX={};VF.forEach(f=>EX[f]="video");AF.forEach(f=>EX[f]="audio");IIN.forEach(f=>EX[f]="image");
function ext(n){return n.split(".").pop().toLowerCase()}
function cat(n){return EX[ext(n)]||"?"}
function esc(s){return String(s).replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]))}
function fmtSize(bytes){
  if(bytes>=1024*1024*1024)return (bytes/1024/1024/1024).toFixed(2)+"GB";
  return (bytes/1024/1024).toFixed(2)+"MB";
}
function toast(m,t){const e=document.getElementById("toast");e.innerHTML=m;e.className=`toast ${t} show`;setTimeout(()=>e.className=`toast ${t}`,3400)}
function drop(dz,fi,fc,cb,opt={}){
  const pick=files=>{
    const list=Array.from(files||[]).filter(f=>f&&f.name);
    if(!list.length)return;
    cb(opt.multiple?list:list[0],fc);
  };
  dz.addEventListener("click",()=>fi.click());
  dz.addEventListener("dragover",e=>{e.preventDefault();dz.classList.add("over")});
  dz.addEventListener("dragleave",()=>dz.classList.remove("over"));
  dz.addEventListener("drop",e=>{e.preventDefault();dz.classList.remove("over");pick(e.dataTransfer.files)});
  fi.addEventListener("change",()=>pick(fi.files));
}
async function run(pfId,plId,pwId,btnId,label,fn){
  const pf=document.getElementById(pfId),pl=document.getElementById(plId),
        pw=document.getElementById(pwId),btn=document.getElementById(btnId);
  btn.disabled=true;pw.style.display="block";pf.style.width="0%";pl.textContent="Verarbeitung...";
  let p=0;const iv=setInterval(()=>{p=Math.min(p+Math.random()*7,88);pf.style.width=p+"%"},350);
  try{
    const res=await fn();clearInterval(iv);
    if(!res.ok){
      let e={};
      try{e=await res.json()}catch(_){}
      throw new Error(e.error||res.statusText||"Fehler")
    }
    pf.style.width="100%";pl.innerHTML=label;
    const blob=await res.blob();
    const cd=res.headers.get("Content-Disposition")||"";
    const m=cd.match(/filename="?([^"]+)"?/);
    const a=document.createElement("a");a.href=URL.createObjectURL(blob);a.download=m?m[1]:"download";a.click();
    toast("&#10003; Fertig!","ok");
  }catch(e){clearInterval(iv);pf.style.width="0%";pl.textContent="";toast("&#10007; "+e.message,"err")}
  btn.disabled=false;
}
async function runJson(pfId,plId,pwId,btnId,label,fn){
  const pf=document.getElementById(pfId),pl=document.getElementById(plId),
        pw=document.getElementById(pwId),btn=document.getElementById(btnId);
  btn.disabled=true;pw.style.display="block";pf.style.width="0%";pl.textContent="Verarbeitung...";
  let p=0;const iv=setInterval(()=>{p=Math.min(p+Math.random()*7,88);pf.style.width=p+"%"},350);
  try{
    const res=await fn();clearInterval(iv);
    let data={};
    try{data=await res.json()}catch(_){}
    if(!res.ok)throw new Error(data.error||res.statusText||"Fehler");
    pf.style.width="100%";pl.innerHTML=typeof label==="function"?label(data):label;
    toast("&#10003; Fertig!","ok");
    btn.disabled=false;
    return data;
  }catch(e){clearInterval(iv);pf.style.width="0%";pl.textContent="";toast("&#10007; "+e.message,"err")}
  btn.disabled=false;
}

// CONVERT
let cFiles=[],cFmt=null,cMode="convert",aCat="all";
const cBtn=document.getElementById("cbtn");
const zipBtn=document.getElementById("zipbtn");
const fullHdBtn=document.getElementById("fullhd-preset");
const openOutputBtn=document.getElementById("open-output");
const videoReport=document.getElementById("video-report");
let analysisToken=0;
const EST_FORMATS=[
  {fmt:"MP4", codec:"H.264/AAC", factor:1, audioKbps:128, overhead:1.04},
  {fmt:"AVI", codec:"Xvid/MP3", factor:1.7, audioKbps:160, overhead:1.08},
  {fmt:"MOV", codec:"H.264/AAC", factor:1.05, audioKbps:128, overhead:1.06}
];
function fileSummary(files){
  const total=files.reduce((s,f)=>s+f.size,0);
  const names=files.slice(0,4).map(f=>`<div class="file-line">${esc(f.name)} (${fmtSize(f.size)})</div>`).join("");
  const more=files.length>4?`<div class="file-more">+ ${files.length-4} weitere Dateien</div>`:"";
  return `\uD83D\uDCCE ${files.length} Datei${files.length===1?"":"en"} · ${fmtSize(total)}<div class="file-lines">${names}${more}</div>`;
}
function fmtTime(seconds){
  if(!Number.isFinite(seconds)||seconds<=0)return "Dauer unbekannt";
  const s=Math.round(seconds),m=Math.floor(s/60),r=s%60,h=Math.floor(m/60),mm=m%60;
  return h?`${h}:${String(mm).padStart(2,"0")}:${String(r).padStart(2,"0")}`:`${m}:${String(r).padStart(2,"0")}`;
}
function targetRes(w,h){
  if(!w||!h)return null;
  const scale=Math.min(1,1920/w,1080/h);
  let tw=Math.max(2,Math.round(w*scale/2)*2);
  let th=Math.max(2,Math.round(h*scale/2)*2);
  return {w:tw,h:th};
}
function estimateOutputBytes(file,meta,format){
  if(!meta||!Number.isFinite(meta.duration)||meta.duration<=0){
    const fallback={MP4:.36,AVI:.62,MOV:.39}[format.fmt]||.4;
    return file.size*fallback;
  }
  const res=targetRes(meta.width,meta.height);
  const pixels=res?(res.w*res.h):(1280*720);
  const resFactor=Math.max(.22,Math.min(1,pixels/(1920*1080)));
  const sourceKbps=(file.size*8)/(meta.duration*1000);
  const baseKbps=2600*resFactor;
  const videoKbps=Math.max(550,Math.min(baseKbps*format.factor,sourceKbps*.82));
  return ((videoKbps+format.audioKbps)*1000/8)*meta.duration*format.overhead;
}
function readVideoMeta(file){
  return new Promise(resolve=>{
    const url=URL.createObjectURL(file);
    const video=document.createElement("video");
    const done=meta=>{URL.revokeObjectURL(url);resolve(meta)};
    video.preload="metadata";
    video.onloadedmetadata=()=>done({duration:video.duration,width:video.videoWidth,height:video.videoHeight});
    video.onerror=()=>done(null);
    video.src=url;
  });
}
function renderVideoReport(items,loading=false){
  if(!items.length){videoReport.style.display="none";videoReport.innerHTML="";return}
  videoReport.style.display="block";
  videoReport.innerHTML=items.map(({file,meta})=>{
    const srcFmt=ext(file.name).toUpperCase();
    const srcRes=meta&&meta.width?`${meta.width}&times;${meta.height}`:"Aufloesung wird gelesen";
    const duration=loading&&!meta?"Metadaten werden gelesen":fmtTime(meta?.duration);
    const res=meta?targetRes(meta.width,meta.height):null;
    const targetResText=res?`${res.w}&times;${res.h}`:"max. 1920&times;1080";
    const targets=EST_FORMATS.map(fmt=>{
      const est=estimateOutputBytes(file,meta,fmt);
      return `<div class="vtarget"><div class="vfmt">${fmt.fmt}</div><div class="vsize">ca. ${fmtSize(est)}</div><div class="vres">${targetResText}<br>${fmt.codec}</div></div>`;
    }).join("");
    return `<div class="vitem"><div class="vhead"><div class="vname">${esc(file.name)}</div><div class="vmeta">${srcFmt} · ${fmtSize(file.size)}<br>${srcRes} · ${duration}</div></div><div class="vtargets">${targets}</div></div>`;
  }).join("");
}
async function analyzeVideos(files){
  const token=++analysisToken;
  const items=files.map(file=>({file,meta:null}));
  renderVideoReport(items,true);
  const metas=await Promise.all(files.map(readVideoMeta));
  if(token!==analysisToken)return;
  renderVideoReport(files.map((file,i)=>({file,meta:metas[i]})),false);
}
function sourceCat(){
  return cFiles.length?cat(cFiles[0].name):"?";
}
function allVideos(){
  return cFiles.length>0&&cFiles.every(f=>cat(f.name)==="video");
}
function resetCategory(){
  aCat="all";
  document.querySelectorAll("#catbar .cpill").forEach(x=>x.classList.toggle("active",x.dataset.cat==="all"));
}
function updateConvertButton(){
  if(!cFiles.length){cBtn.disabled=true;zipBtn.disabled=true;cBtn.innerHTML="Konvertieren &#x2192;";return}
  if(cMode==="fullhd-save"){
    cBtn.disabled=!allVideos();
    zipBtn.disabled=!allVideos();
    cBtn.innerHTML=(cFiles.length>1?`${cFiles.length} Videos `:"")+"in Universal Converter Export speichern &#x2192;";
    return;
  }
  zipBtn.disabled=true;
  cBtn.disabled=!cFmt;
  cBtn.innerHTML=(cFiles.length>1?"Batch ":"")+"Konvertieren &#x2192;";
}
function selectFullHd(){
  cMode="fullhd-save";cFmt=null;
  fullHdBtn.classList.add("active");
  document.querySelectorAll(".fb").forEach(x=>x.classList.remove("sel"));
  updateConvertButton();
}
fullHdBtn.addEventListener("click",selectFullHd);
openOutputBtn.addEventListener("click",async()=>{
  const res=await fetch("/open-output-folder",{method:"POST"});
  if(res.ok)toast("Ausgabeordner geoeffnet","ok");
  else toast("&#10007; Ausgabeordner konnte nicht geoeffnet werden","err");
});
drop(document.getElementById("dz-c"),document.getElementById("fi-c"),document.getElementById("fc-c"),(files,fc)=>{
  const selected=Array.isArray(files)?files:[files];
  const supported=selected.filter(f=>cat(f.name)!=="?");
  if(!supported.length){toast("&#10007; Keine unterstuetzten Dateien erkannt","err");return}
  if(supported.length!==selected.length)toast("Einige Dateien wurden ignoriert","err");
  const cats=[...new Set(supported.map(f=>cat(f.name)))];
  if(cats.length>1){toast("Bitte nur eine Medienart gleichzeitig auswaehlen","err");return}
  cFiles=supported;cFmt=null;resetCategory();
  fc.innerHTML=fileSummary(cFiles);fc.style.display="block";
  document.getElementById("fmt-s").style.display="block";
  document.getElementById("video-tool").style.display=cats[0]==="video"?"block":"none";
  if(cats[0]==="video"){
    selectFullHd();
    analyzeVideos(cFiles);
  }else{
    analysisToken++;
    renderVideoReport([]);
    cMode="convert";
    fullHdBtn.classList.remove("active");
    updateConvertButton();
  }
  buildFmts(cats[0]);
}, {multiple:true});
document.querySelectorAll("#catbar .cpill").forEach(p=>p.addEventListener("click",()=>{
  document.querySelectorAll("#catbar .cpill").forEach(x=>x.classList.remove("active"));
  p.classList.add("active");aCat=p.dataset.cat;if(cFiles.length)buildFmts(sourceCat());
}));
function buildFmts(sc){
  const g=document.getElementById("fmtg");g.innerHTML="";
  let t=sc==="video"?[...VF,...AF]:sc==="audio"?AF:sc==="image"?IF:[...VF,...AF,...IF];
  if(aCat!=="all"){const m={video:VF,audio:AF,image:IF};t=t.filter(x=>(m[aCat]||[]).includes(x))}
  if(cFiles.length===1)t=t.filter(x=>x!==ext(cFiles[0].name));
  t.forEach(f=>{
    const b=document.createElement("button");b.className="fb";b.textContent=f.toUpperCase();b.dataset.f=f;
    b.addEventListener("click",()=>{document.querySelectorAll(".fb").forEach(x=>x.classList.remove("sel"));b.classList.add("sel");fullHdBtn.classList.remove("active");cMode="convert";cFmt=f;updateConvertButton()});
    g.appendChild(b);
  });
}
document.getElementById("cbtn").addEventListener("click",()=>{
  if(!cFiles.length)return;
  const fd=new FormData();cFiles.forEach(f=>fd.append("files",f));
  if(cMode==="fullhd-save"){
    runJson("pf-c","pl-c","pw-c","cbtn",data=>`&#10003; ${data.count} Datei${data.count===1?"":"en"} gespeichert<br>${esc(data.output_dir)}`,()=>fetch("/compress-videos-save",{method:"POST",body:fd}));
    return;
  }
  if(!cFmt)return;
  fd.append("target_format",cFmt);
  run("pf-c","pl-c","pw-c","cbtn","&#10003; Download startet...",()=>fetch("/convert-batch",{method:"POST",body:fd}));
});
zipBtn.addEventListener("click",()=>{
  if(!allVideos())return;
  const fd=new FormData();cFiles.forEach(f=>fd.append("files",f));
  run("pf-c","pl-c","pw-c","zipbtn","&#10003; ZIP-Download startet...",()=>fetch("/compress-videos",{method:"POST",body:fd}));
});

// POSTER
let pF=null,pImg=null,pGrid="2x2",pOr="auto",pDpi="150",pAx=0.5,pAy=0.5,pFit="contain",pBg="white",pPaper="A4";
function selOC(id,v,a){document.querySelectorAll(`#${id} .oc`).forEach(c=>c.classList.toggle("sel",c.dataset[a]===v))}
document.querySelectorAll("#gc .oc").forEach(c=>c.addEventListener("click",()=>{pGrid=c.dataset.grid;selOC("gc",pGrid,"grid");upPrev()}));
document.querySelectorAll("#oc .oc").forEach(c=>c.addEventListener("click",()=>{pOr=c.dataset.orient;selOC("oc",pOr,"orient");upPrev()}));
document.querySelectorAll("#dc .oc").forEach(c=>c.addEventListener("click",()=>{pDpi=c.dataset.dpi;selOC("dc",pDpi,"dpi")}));
document.querySelectorAll("#pc .oc").forEach(c=>c.addEventListener("click",()=>{pPaper=c.dataset.paper;selOC("pc",pPaper,"paper");upPrev()}));

const ALBL=[["Oben links","Oben","Oben rechts"],["Links","Mitte","Rechts"],["Unten links","Unten","Unten rechts"]];
document.querySelectorAll("#a9 .ac").forEach(c=>c.addEventListener("click",()=>{
  document.querySelectorAll("#a9 .ac").forEach(x=>x.classList.remove("sel"));c.classList.add("sel");
  pAx=parseFloat(c.dataset.ax);pAy=parseFloat(c.dataset.ay);
  document.getElementById("ac-cap").textContent=ALBL[Math.round(pAy*2)][Math.round(pAx*2)];upPrev();
}));
const FHINTS={contain:"Ganzes Bild sichtbar \u2014 freier Rand bleibt wei\u00df",cover:"Bild f\u00fcllt alles aus, wird ggf. beschnitten",stretch:"Bild wird auf Poster gestreckt (kann verzerren)"};
function selPP(id,v,a){document.querySelectorAll(`#${id} .pp`).forEach(p=>p.classList.toggle("sel",p.dataset[a]===v))}
document.querySelectorAll("#fit-r .pp").forEach(p=>p.addEventListener("click",()=>{pFit=p.dataset.fit;selPP("fit-r",pFit,"fit");document.getElementById("fit-h").textContent=FHINTS[pFit]||"";upPrev()}));
document.querySelectorAll("#bg-r .pp").forEach(p=>p.addEventListener("click",()=>{pBg=p.dataset.bg;selPP("bg-r",pBg,"bg");upPrev()}));

drop(document.getElementById("dz-p"),document.getElementById("fi-p"),document.getElementById("fc-p"),(f,fc)=>{
  pF=f;fc.textContent=`\uD83D\uDCCE ${f.name} (${(f.size/1024/1024).toFixed(2)}MB)`;fc.style.display="block";
  document.getElementById("pbtn").disabled=false;
  const r=new FileReader();r.onload=e=>{const i=new Image();i.onload=()=>{pImg=i;upPrev()};i.src=e.target.result};r.readAsDataURL(f);
});

function checker(ctx,x,y,w,h,s=8){
  for(let cy=0;cy<h;cy+=s)for(let cx=0;cx<w;cx+=s){
    ctx.fillStyle=((~~(cx/s)+~~(cy/s))%2===0)?"#d0d0d0":"#f8f8f8";
    ctx.fillRect(x+cx,y+cy,Math.min(s,w-cx),Math.min(s,h-cy));
  }
}
function place(iW,iH,cW,cH,fit,ax,ay){
  let dW,dH;
  if(fit==="stretch"){dW=cW;dH=cH}
  else if(fit==="cover"){const s=Math.max(cW/iW,cH/iH);dW=iW*s;dH=iH*s}
  else{const s=Math.min(cW/iW,cH/iH);dW=iW*s;dH=iH*s}
  return{dX:(cW-dW)*ax,dY:(cH-dH)*ay,dW,dH}
}

function upPrev(){
  if(!pImg)return;
  document.getElementById("prev-wrap").style.display="block";
  let[cols,rows]=pGrid.split("x").map(Number);
  if(pOr==="landscape"&&rows>cols)[cols,rows]=[rows,cols];
  if(pOr==="portrait" &&cols>rows)[cols,rows]=[rows,cols];

  // Cell = A4 aspect ratio
  const CW=70,CH=Math.round(70*297/210),GAP=4,MAR=10;
  const GW=cols*CW+(cols-1)*GAP+MAR*2, GH=rows*CH+(rows-1)*GAP+MAR*2;
  const gc=document.getElementById("canvas-grid");
  gc.width=GW;gc.height=GH;
  const gx=gc.getContext("2d");
  gx.fillStyle="#0d0d18";gx.fillRect(0,0,GW,GH);

  // Offscreen poster (no gaps — just cells packed)
  const TW=cols*CW,TH=rows*CH;
  const off=document.createElement("canvas");off.width=TW;off.height=TH;
  const ox=off.getContext("2d");
  if(pBg==="transparent")checker(ox,0,0,TW,TH,6);
  else{ox.fillStyle="#fff";ox.fillRect(0,0,TW,TH)}
  const{dX,dY,dW,dH}=place(pImg.naturalWidth,pImg.naturalHeight,TW,TH,pFit,pAx,pAy);
  ox.drawImage(pImg,dX,dY,dW,dH);

  for(let r=0;r<rows;r++){for(let c=0;c<cols;c++){
    const px=MAR+c*(CW+GAP),py=MAR+r*(CH+GAP);
    // White page bg
    gx.fillStyle="#fff";gx.fillRect(px,py,CW,CH);
    // Clip-draw the correct tile from offscreen
    gx.save();gx.beginPath();gx.rect(px,py,CW,CH);gx.clip();
    gx.drawImage(off,c*CW,r*CH,CW,CH,px,py,CW,CH);
    gx.restore();
    // Border
    gx.strokeStyle="rgba(160,100,255,.48)";gx.lineWidth=1;gx.strokeRect(px+.5,py+.5,CW-1,CH-1);
    // Number badge
    gx.fillStyle="rgba(160,100,255,.82)";
    if(gx.roundRect){gx.beginPath();gx.roundRect(px+2,py+2,15,10,2);gx.fill()}
    else{gx.fillRect(px+2,py+2,15,10)}
    gx.fillStyle="#fff";gx.font="bold 7px monospace";gx.textAlign="center";
    gx.fillText(r*cols+c+1,px+9,py+9);gx.textAlign="left";
  }}

  // Page 1 detail
  const pc=document.getElementById("canvas-page");
  const pgW=pc.width=140,pgH=pc.height=198,pgM=10;
  const px2=pc.getContext("2d");
  px2.fillStyle="#fff";px2.fillRect(0,0,pgW,pgH);
  const pW=pgW-pgM*2,pH=pgH-pgM*2;
  px2.save();px2.beginPath();px2.rect(pgM,pgM,pW,pH);px2.clip();
  if(pBg==="transparent")checker(px2,pgM,pgM,pW,pH,7);
  // Draw page 1 content: cell(0,0) from offscreen scaled to print area
  px2.drawImage(off,0,0,CW,CH,pgM,pgM,pW,pH);
  px2.restore();
  // Border + crop marks
  px2.strokeStyle="rgba(160,100,255,.38)";px2.lineWidth=1.5;px2.strokeRect(.75,.75,pgW-1.5,pgH-1.5);
  const mk=7;px2.strokeStyle="rgba(160,100,255,.5)";px2.lineWidth=1;
  [[pgM,pgM,1,0],[pgM,pgM,0,1],[pgW-pgM,pgM,-1,0],[pgW-pgM,pgM,0,1],
   [pgM,pgH-pgM,1,0],[pgM,pgH-pgM,0,-1],[pgW-pgM,pgH-pgM,-1,0],[pgW-pgM,pgH-pgM,0,-1]
  ].forEach(([x,y,dx,dy])=>{px2.beginPath();px2.moveTo(x,y);px2.lineTo(x+dx*mk,y+dy*mk);px2.stroke()});
  px2.fillStyle="rgba(160,100,255,.55)";px2.font="bold 7px monospace";px2.fillText("Seite 1",pgM,pgH-3);

  const fN={contain:"Einpassen",cover:"F\u00fcllen",stretch:"Strecken"};
  const bN={white:"Wei\u00df",transparent:"Transparent",black:"Schwarz"};
  const pSizes={A4:"A4 (21\u00d729.7cm)",A3:"A3 (29.7\u00d742cm)",A2:"A2 (42\u00d759.4cm)",A1:"A1 (59.4\u00d784.1cm)",Letter:"Letter"};
  document.getElementById("prev-info").innerHTML=
    `${cols*rows} Seiten &middot; ${cols}&times;${rows}<br>Papier: ${pSizes[pPaper]||pPaper}<br>Skalierung: ${fN[pFit]}<br>Hintergrund: ${bN[pBg]}<br>${pDpi} DPI`;
}

document.getElementById("pbtn").addEventListener("click",()=>{
  if(!pF)return;const fd=new FormData();
  fd.append("file",pF);fd.append("grid",pGrid);fd.append("orient",pOr);
  fd.append("dpi",pDpi);fd.append("fit",pFit);fd.append("align_x",pAx);fd.append("align_y",pAy);
  fd.append("bg",pBg);fd.append("paper",pPaper);
  run("pf-p","pl-p","pw-p","pbtn","&#10003; PDF heruntergeladen",()=>fetch("/poster",{method:"POST",body:fd}));
});
</script>
</body>
</html>
"""

if __name__ == "__main__":
    print("\nUniversal Converter - http://localhost:5050\n")
    app.run(host="0.0.0.0", port=5050, debug=False)
