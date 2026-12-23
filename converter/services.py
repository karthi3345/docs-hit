import base64
import io
import os
import textwrap
import zipfile
from pathlib import Path

from docx import Document
from gtts import gTTS
from PIL import Image, ImageDraw, ImageFont, ImageOps
from pptx import Presentation
from pypdf import PdfReader, PdfWriter
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas
from xhtml2pdf import pisa


def extract_text_from_file(file_path: str) -> str:
    """Extract plain text from PDF, DOCX, or TXT files."""
    ext = Path(file_path).suffix.lower()
    if ext == '.pdf':
        reader = PdfReader(file_path)
        parts = [page.extract_text() or '' for page in reader.pages]
        return '\n'.join(parts).strip()
    if ext in ('.docx',):
        doc = Document(file_path)
        return '\n'.join(p.text for p in doc.paragraphs).strip()
    if ext in ('.txt', '.md', '.csv'):
        with open(file_path, 'r', encoding='utf-8', errors='ignore') as f:
            return f.read().strip()
    raise ValueError(f'Unsupported document format: {ext}')


def compress_pdf(input_path: str, output_path: str, target_bytes: int | None = None) -> str:
    """Compress a PDF by compressing content streams, deduplicating objects, and optimizing embedded images."""
    reader = PdfReader(input_path)
    writer = PdfWriter()
    for page in reader.pages:
        writer.add_page(page)

    quality = 50 if target_bytes else 65
    for page in writer.pages:
        page.compress_content_streams()
        for img_obj in page.images:
            try:
                pil_img = img_obj.image
                if pil_img.mode in ('RGBA', 'P'):
                    pil_img = pil_img.convert('RGB')
                buf = io.BytesIO()
                pil_img.save(buf, format='JPEG', optimize=True, quality=quality)
                buf.seek(0)
                img_obj.replace(Image.open(buf))
            except Exception:
                pass

    writer.compress_identical_objects(remove_identicals=True, remove_orphans=True)
    with open(output_path, 'wb') as f:
        writer.write(f)
    return output_path


def _parse_page_range(page_range: str, total_pages: int) -> list[int]:
    """Parse 1-based page range string like '1-3,5' into 0-based indices."""
    if not page_range.strip():
        return list(range(total_pages))
    indices = []
    for part in page_range.split(','):
        part = part.strip()
        if '-' in part:
            start_s, end_s = part.split('-', 1)
            start = max(1, int(start_s.strip()))
            end = min(total_pages, int(end_s.strip()))
            indices.extend(range(start - 1, end))
        elif part.isdigit():
            idx = int(part) - 1
            if 0 <= idx < total_pages:
                indices.append(idx)
    return indices or list(range(total_pages))


def apply_visual_pdf_edits(
    input_path: str,
    output_path: str,
    work_dir: str,
    annotations: list[dict],
    watermark_text: str = '',
    add_pagination: bool = False,
    remove_pages: list[int] | None = None,
    rotate_pages: dict[int, int] | None = None,
) -> str:
    """Overlay visual annotations (text, whiteout, draw), optional watermark, pagination, page removal, and rotation."""
    reader = PdfReader(input_path)
    writer = PdfWriter()
    remove_set = set(remove_pages or [])
    rotate_map = rotate_pages or {}
    kept_indices = [i for i in range(len(reader.pages)) if (i + 1) not in remove_set]
    total_pages = len(kept_indices)

    by_page: dict[int, list[dict]] = {}
    for ann in annotations:
        p = int(ann.get('page', 0))
        by_page.setdefault(p, []).append(ann)

    for out_idx, orig_idx in enumerate(kept_indices):
        page = reader.pages[orig_idx]
        page_anns = by_page.get(orig_idx, [])
        if page_anns or watermark_text.strip() or add_pagination:
            pw = float(page.mediabox.width)
            ph = float(page.mediabox.height)
            overlay_path = os.path.join(work_dir, f'overlay_{orig_idx}.pdf')
            c = canvas.Canvas(overlay_path, pagesize=(pw, ph))

            if watermark_text.strip():
                c.saveState()
                c.setFont('Helvetica-Bold', 32)
                c.setFillAlpha(0.3)
                c.translate(pw / 2, ph / 2)
                c.rotate(35)
                c.drawCentredString(0, 0, watermark_text.strip())
                c.restoreState()

            if add_pagination:
                c.saveState()
                c.setFont('Helvetica', 10)
                c.setFillColorRGB(0.25, 0.25, 0.25)
                c.drawCentredString(pw / 2, 24, f'Page {out_idx + 1} of {total_pages}')
                c.restoreState()

            for ann in page_anns:
                kind = ann.get('type')
                color_hex = ann.get('color', '#000000').lstrip('#')
                r = int(color_hex[0:2], 16) / 255.0 if len(color_hex) == 6 else 0
                g = int(color_hex[2:4], 16) / 255.0 if len(color_hex) == 6 else 0
                b = int(color_hex[4:6], 16) / 255.0 if len(color_hex) == 6 else 0

                if kind == 'text':
                    x = float(ann.get('x', 0)) * pw
                    y = (1.0 - float(ann.get('y', 0))) * ph
                    size = float(ann.get('fontSize', 16))
                    font_name = 'Helvetica-Bold' if ann.get('bold') else 'Helvetica'
                    c.setFillColorRGB(r, g, b)
                    c.setFont(font_name, size)
                    c.drawString(x, y - size, ann.get('text', ''))
                elif kind == 'whiteout':
                    x = float(ann.get('x', 0)) * pw
                    w = float(ann.get('w', 0.1)) * pw
                    h = float(ann.get('h', 0.04)) * ph
                    y = (1.0 - float(ann.get('y', 0))) * ph - h
                    bg_hex = ann.get('bgColor', '#ffffff').lstrip('#')
                    br = int(bg_hex[0:2], 16) / 255.0 if len(bg_hex) == 6 else 1.0
                    bg = int(bg_hex[2:4], 16) / 255.0 if len(bg_hex) == 6 else 1.0
                    bb = int(bg_hex[4:6], 16) / 255.0 if len(bg_hex) == 6 else 1.0
                    c.setFillColorRGB(br, bg, bb)
                    c.rect(x, y, w, h, stroke=0, fill=1)
                elif kind == 'draw':
                    pts = ann.get('points', [])
                    if len(pts) >= 2:
                        c.setStrokeColorRGB(r, g, b)
                        c.setLineWidth(float(ann.get('lineWidth', 2)))
                        p_obj = c.beginPath()
                        p_obj.moveTo(pts[0]['x'] * pw, (1.0 - pts[0]['y']) * ph)
                        for pt in pts[1:]:
                            p_obj.lineTo(pt['x'] * pw, (1.0 - pt['y']) * ph)
                        c.drawPath(p_obj, stroke=1, fill=0)
                elif kind == 'image':
                    data_url = ann.get('dataUrl', '')
                    if ',' in data_url:
                        b64_data = data_url.split(',', 1)[1]
                        img_bytes = base64.b64decode(b64_data)
                        img_tmp = os.path.join(work_dir, f'ann_img_{idx}_{len(page_anns)}.png')
                        with open(img_tmp, 'wb') as imf:
                            imf.write(img_bytes)
                        x = float(ann.get('x', 0)) * pw
                        w = float(ann.get('w', 0.2)) * pw
                        h = float(ann.get('h', 0.15)) * ph
                        y = (1.0 - float(ann.get('y', 0))) * ph - h
                        c.drawImage(img_tmp, x, y, width=w, height=h, mask='auto')

            c.save()
            overlay_page = PdfReader(overlay_path).pages[0]
            writer.add_page(page)
            writer.pages[-1].merge_page(overlay_page)
        else:
            writer.add_page(page)

        deg = rotate_map.get(orig_idx + 1, 0)
        if deg in (90, 180, 270):
            writer.pages[-1].rotate(deg)

    with open(output_path, 'wb') as f:
        writer.write(f)
    return output_path


def edit_pdf(
    input_path: str,
    output_path: str,
    work_dir: str,
    rotate: int = 0,
    watermark_text: str = '',
    page_range: str = '',
) -> str:
    """Edit a PDF: select pages, rotate pages, and/or add a text watermark."""
    reader = PdfReader(input_path)
    selected_indices = _parse_page_range(page_range, len(reader.pages))

    watermark_page = None
    if watermark_text.strip():
        wm_path = os.path.join(work_dir, 'watermark.pdf')
        c = canvas.Canvas(wm_path, pagesize=letter)
        c.setFont('Helvetica-Bold', 28)
        c.setFillAlpha(0.35)
        c.saveState()
        c.translate(300, 400)
        c.rotate(35)
        c.drawCentredString(0, 0, watermark_text.strip())
        c.restoreState()
        c.save()
        watermark_page = PdfReader(wm_path).pages[0]

    writer = PdfWriter()
    for idx in selected_indices:
        page = reader.pages[idx]
        writer.add_page(page)
        if rotate in (90, 180, 270):
            writer.pages[-1].rotate(rotate)
        if watermark_page is not None:
            writer.pages[-1].merge_page(watermark_page)

    with open(output_path, 'wb') as f:
        writer.write(f)
    return output_path


def merge_pdf(input_paths: list[str], output_path: str) -> str:
    """Merge multiple PDF files into a single PDF."""
    writer = PdfWriter()
    for path in input_paths:
        reader = PdfReader(path)
        for page in reader.pages:
            writer.add_page(page)
    with open(output_path, 'wb') as f:
        writer.write(f)
    return output_path


def split_pdf(input_path: str, output_zip_path: str, work_dir: str) -> str:
    """Split a PDF into individual page PDFs packaged in a ZIP archive."""
    reader = PdfReader(input_path)
    with zipfile.ZipFile(output_zip_path, 'w', zipfile.ZIP_DEFLATED) as zf:
        for idx, page in enumerate(reader.pages, start=1):
            writer = PdfWriter()
            writer.add_page(page)
            page_path = os.path.join(work_dir, f'page_{idx}.pdf')
            with open(page_path, 'wb') as pf:
                writer.write(pf)
            zf.write(page_path, arcname=f'page_{idx}.pdf')
    return output_zip_path


def pdf_to_docx(input_path: str, output_path: str) -> str:
    """Convert a PDF file to a Word (.docx) document."""
    text = extract_text_from_file(input_path)
    doc = Document()
    if not text:
        doc.add_paragraph('(No extractable text found in PDF.)')
    else:
        for line in text.splitlines():
            doc.add_paragraph(line)
    doc.save(output_path)
    return output_path


def pdf_to_ppt(input_path: str, output_path: str) -> str:
    """Convert each page of a PDF into a PowerPoint (.pptx) slide."""
    reader = PdfReader(input_path)
    prs = Presentation()
    layout = prs.slide_layouts[1]

    for idx, page in enumerate(reader.pages, start=1):
        slide = prs.slides.add_slide(layout)
        slide.shapes.title.text = f'Page {idx}'
        body = slide.placeholders[1].text_frame
        text = (page.extract_text() or '').strip()
        body.text = text[:2000] if text else '(No extractable text on this page)'

    prs.save(output_path)
    return output_path


def word_to_ppt(input_path: str, output_path: str) -> str:
    """Convert a Word (.docx) document into PowerPoint (.pptx) slides."""
    doc = Document(input_path)
    prs = Presentation()
    layout = prs.slide_layouts[1]

    paragraphs = [p.text.strip() for p in doc.paragraphs if p.text.strip()]
    if not paragraphs:
        slide = prs.slides.add_slide(layout)
        slide.shapes.title.text = 'Document'
        slide.placeholders[1].text_frame.text = '(Empty document)'
    else:
        chunk_size = 6
        for i in range(0, len(paragraphs), chunk_size):
            chunk = paragraphs[i:i + chunk_size]
            slide = prs.slides.add_slide(layout)
            slide.shapes.title.text = chunk[0][:80]
            body = slide.placeholders[1].text_frame
            body.text = '\n'.join(chunk[1:]) if len(chunk) > 1 else chunk[0]

    prs.save(output_path)
    return output_path


def ppt_to_pdf(input_path: str, output_path: str) -> str:
    """Convert a PowerPoint (.pptx) presentation into a PDF."""
    prs = Presentation(input_path)
    c = canvas.Canvas(output_path, pagesize=letter)
    width, height = letter

    for idx, slide in enumerate(prs.slides, start=1):
        if idx > 1:
            c.showPage()
        y = height - 50
        c.setFont('Helvetica-Bold', 14)
        c.drawString(50, y, f'Slide {idx}')
        y -= 25
        c.setFont('Helvetica', 11)

        for shape in slide.shapes:
            if shape.has_text_frame:
                for para in shape.text_frame.paragraphs:
                    for line in textwrap.wrap(para.text, width=85) or ['']:
                        if y < 50:
                            c.showPage()
                            y = height - 50
                            c.setFont('Helvetica', 11)
                        c.drawString(50, y, line)
                        y -= 16

    c.save()
    return output_path


def html_to_pdf(input_path: str, output_path: str) -> str:
    """Convert an HTML file into a PDF document."""
    with open(input_path, 'r', encoding='utf-8', errors='ignore') as f:
        html_content = f.read()
    with open(output_path, 'wb') as out_f:
        status = pisa.CreatePDF(html_content, dest=out_f)
        if status.err:
            raise ValueError('Failed to convert HTML to PDF.')
    return output_path


def doc_to_pdf(input_path: str, output_path: str) -> str:
    """Convert a DOCX or TXT file to PDF."""
    text = extract_text_from_file(input_path)
    c = canvas.Canvas(output_path, pagesize=letter)
    width, height = letter
    y = height - 50
    margin = 50
    max_chars = 90

    for paragraph in (text.splitlines() or ['']):
        wrapped = textwrap.wrap(paragraph, width=max_chars) or ['']
        for line in wrapped:
            if y < 50:
                c.showPage()
                y = height - 50
            c.drawString(margin, y, line)
            y -= 15
    c.save()
    return output_path


def doc_to_mp3(input_path: str, output_path: str, lang: str = 'en') -> str:
    """Convert a PDF, DOCX, or TXT document to spoken MP3 audio."""
    text = extract_text_from_file(input_path)
    if not text:
        raise ValueError('No readable text found in the uploaded document.')
    # Cap text length so online TTS completes in a few seconds
    tts_text = text[:2000]
    tts = gTTS(text=tts_text, lang=lang, slow=False)
    tts.save(output_path)
    return output_path


def doc_to_mp4(input_path: str, output_path: str, work_dir: str, lang: str = 'en') -> str:
    """Convert a PDF, DOCX, or TXT document to an MP4 video with narration."""
    from moviepy.editor import AudioFileClip, ImageClip

    text = extract_text_from_file(input_path)
    if not text:
        raise ValueError('No readable text found in the uploaded document.')

    audio_path = os.path.join(work_dir, 'narration.mp3')
    doc_to_mp3(input_path, audio_path, lang=lang)

    # Create a clean 1280x720 slide image with the document preview
    img_path = os.path.join(work_dir, 'slide.png')
    img = Image.new('RGB', (1280, 720), color=(24, 24, 36))
    draw = ImageDraw.Draw(img)
    font = ImageFont.load_default()

    preview_lines = []
    for raw_line in text[:800].splitlines():
        preview_lines.extend(textwrap.wrap(raw_line, width=75) or [''])
        if len(preview_lines) >= 18:
            break

    y_pos = 80
    draw.text((80, 35), 'Docs Hit Document-to-Video', fill=(255, 200, 0), font=font)
    for line in preview_lines[:18]:
        draw.text((80, y_pos), line, fill=(240, 240, 245), font=font)
        y_pos += 30
    img.save(img_path)

    audio_clip = AudioFileClip(audio_path)
    video_clip = ImageClip(img_path).set_duration(audio_clip.duration).set_audio(audio_clip)
    video_clip.write_videofile(output_path, fps=1, codec='libx264', audio_codec='aac', preset='ultrafast', logger=None)
    audio_clip.close()
    video_clip.close()
    return output_path


def images_to_pdf(input_paths: list[str], output_path: str) -> str:
    """Convert one or more images into a single PDF."""
    pil_images = []
    for path in input_paths:
        img = Image.open(path).convert('RGB')
        pil_images.append(img)
    if not pil_images:
        raise ValueError('No images provided.')
    first, rest = pil_images[0], pil_images[1:]
    first.save(output_path, save_all=True, append_images=rest)
    return output_path


def compress_image(input_path: str, output_path: str, quality: int = 60, target_bytes: int | None = None) -> str:
    """Compress an image, optionally targeting a maximum file size in bytes."""
    img = Image.open(input_path)
    ext = Path(output_path).suffix.lower()
    fmt = 'JPEG' if ext in ('.jpg', '.jpeg') else ('WEBP' if ext == '.webp' else 'PNG')

    if fmt == 'JPEG':
        img = img.convert('RGB')

    if target_bytes is None:
        if fmt in ('JPEG', 'WEBP'):
            img.save(output_path, format=fmt, optimize=True, quality=quality)
        else:
            img.save(output_path, format=fmt, optimize=True)
        return output_path

    # Iteratively reduce quality, then dimensions if needed, to meet target_bytes
    current_img = img
    for scale in (1.0, 0.85, 0.7, 0.5, 0.35):
        if scale < 1.0:
            new_size = (max(1, int(img.width * scale)), max(1, int(img.height * scale)))
            current_img = img.resize(new_size, Image.Resampling.LANCZOS)

        if fmt in ('JPEG', 'WEBP'):
            for q in range(85, 10, -10):
                current_img.save(output_path, format=fmt, optimize=True, quality=q)
                if os.path.getsize(output_path) <= target_bytes:
                    return output_path
        else:
            current_img.save(output_path, format=fmt, optimize=True)
            if os.path.getsize(output_path) <= target_bytes:
                return output_path

    return output_path


def apply_photo_frame(input_path: str, output_path: str, frame_style: str = 'classic') -> str:
    """Add a decorative photo frame around an image."""
    img = Image.open(input_path).convert('RGB')
    border_px = max(24, int(min(img.width, img.height) * 0.06))

    if frame_style == 'polaroid':
        framed = ImageOps.expand(img, border=(border_px, border_px, border_px, border_px * 3), fill=(250, 250, 248))
        framed = ImageOps.expand(framed, border=2, fill=(210, 210, 215))
    elif frame_style == 'gold':
        framed = ImageOps.expand(img, border=6, fill=(255, 255, 255))
        framed = ImageOps.expand(framed, border=border_px, fill=(212, 175, 55))
    elif frame_style == 'yellow':
        framed = ImageOps.expand(img, border=6, fill=(255, 255, 255))
        framed = ImageOps.expand(framed, border=border_px, fill=(255, 200, 0))
    else:  # classic black
        framed = ImageOps.expand(img, border=6, fill=(255, 255, 255))
        framed = ImageOps.expand(framed, border=border_px, fill=(30, 30, 36))

    framed.save(output_path, format='PNG')
    return output_path


def convert_image(input_path: str, output_path: str, target_format: str) -> str:
    """Convert an image to another format (PNG, JPG, WEBP, BMP)."""
    img = Image.open(input_path)
    fmt = target_format.upper()
    if fmt == 'JPG':
        fmt = 'JPEG'
    if fmt == 'JPEG':
        img = img.convert('RGB')
    img.save(output_path, format=fmt)
    return output_path


def video_to_mp3(input_path: str, output_path: str) -> str:
    """Extract audio from a video file into MP3."""
    from moviepy.editor import VideoFileClip

    clip = VideoFileClip(input_path)
    if clip.audio is None:
        clip.close()
        raise ValueError('The uploaded video has no audio track.')
    clip.audio.write_audiofile(output_path, bitrate='128k', logger=None)
    clip.close()
    return output_path


def compress_video(input_path: str, output_path: str, target_bytes: int | None = None) -> str:
    """Compress a video file, optionally targeting a maximum file size in bytes."""
    from moviepy.editor import VideoFileClip

    clip = VideoFileClip(input_path)
    bitrate = '500k'
    if target_bytes and clip.duration and clip.duration > 0:
        # Reserve ~64kbps for audio, compute video bitrate in kbps
        total_kbps = int((target_bytes * 8) / clip.duration / 1000)
        video_kbps = max(100, total_kbps - 64)
        bitrate = f'{video_kbps}k'

    clip.write_videofile(
        output_path,
        codec='libx264',
        audio_codec='aac',
        bitrate=bitrate,
        logger=None,
    )
    clip.close()
    return output_path


def download_video_from_url(url: str, output_dir: str, format_choice: str = 'mp4') -> tuple[str, str]:
    """Download a video URL (YouTube or any yt-dlp-supported site) as MP4 or MP3."""
    import glob
    import re
    import yt_dlp

    fmt = format_choice.lower().strip()
    if fmt not in ('mp4', 'mp3'):
        fmt = 'mp4'

    out_tmpl = os.path.join(output_dir, '%(title).80s.%(ext)s')
    if fmt == 'mp3':
        ydl_opts = {
            'format': 'bestaudio/best',
            'outtmpl': out_tmpl,
            'noplaylist': True,
            'quiet': True,
            'no_warnings': True,
            'postprocessors': [{
                'key': 'FFmpegExtractAudio',
                'preferredcodec': 'mp3',
                'preferredquality': '192',
            }],
        }
    else:
        ydl_opts = {
            'format': 'bestvideo[ext=mp4]+bestaudio[ext=m4a]/best[ext=mp4]/best',
            'merge_output_format': 'mp4',
            'outtmpl': out_tmpl,
            'noplaylist': True,
            'quiet': True,
            'no_warnings': True,
        }

    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(url, download=True)
        raw_title = (info or {}).get('title') or 'video'

    matches = glob.glob(os.path.join(output_dir, f'*.{fmt}'))
    if not matches:
        matches = glob.glob(os.path.join(output_dir, '*'))
    if not matches:
        raise ValueError('Could not download media from the provided link.')

    out_path = matches[0]
    safe_title = re.sub(r'[\\/*?:"<>|]+', '_', raw_title).strip(' .') or 'video'
    out_name = f'{safe_title}.{fmt}'
    return out_path, out_name
