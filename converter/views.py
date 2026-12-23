import io
import json
import logging
import os
import tempfile
from pathlib import Path

from django.conf import settings
from django.core.mail import EmailMessage
from django.http import FileResponse, Http404, HttpResponse
from django.shortcuts import redirect, render

from . import services
from .forms import ContactForm
from .tools_config import TOOLS, TOOLS_BY_SLUG

logger = logging.getLogger(__name__)


def robots_txt(request):
    """Serve robots.txt for search engine indexing."""
    content = (
        "User-agent: *\n"
        "Allow: /\n"
        "Sitemap: https://www.docs-hit.com/sitemap.xml\n"
    )
    return HttpResponse(content, content_type='text/plain')


def sitemap_xml(request):
    """Serve sitemap.xml listing all tool and info pages."""
    base = 'https://www.docs-hit.com'
    urls = [f'{base}/', f'{base}/contact/'] + [f'{base}/tool/{t["slug"]}/' for t in TOOLS]
    items = ''.join(f'<url><loc>{u}</loc><changefreq>weekly</changefreq></url>' for u in urls)
    xml = f'<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{items}</urlset>'
    return HttpResponse(xml, content_type='application/xml')


def home(request):
    """Render the main tool grid."""
    categories = ['All', 'PDF', 'Document', 'Image', 'Audio & Video']
    return render(
        request,
        'converter/home.html',
        {'tools': TOOLS, 'categories': categories},
    )


def _save_uploaded_file(uploaded_file, dest_dir: str) -> str:
    safe_name = os.path.basename(uploaded_file.name)
    dest_path = os.path.join(dest_dir, safe_name)
    with open(dest_path, 'wb') as f:
        for chunk in uploaded_file.chunks():
            f.write(chunk)
    return dest_path


def tool_view(request, slug: str):
    """Render a specific tool page and handle file conversion/compression."""
    tool = TOOLS_BY_SLUG.get(slug)
    if not tool:
        raise Http404('Tool not found')

    if request.method == 'GET':
        if slug == 'edit-pdf':
            return render(request, 'converter/pdf_editor.html', {'tool': tool})
        return render(request, 'converter/tool.html', {'tool': tool})

    if slug == 'link-to-video':
        video_url = request.POST.get('video_url', '').strip()
        output_format = request.POST.get('output_format', 'mp4').lower()
        if not video_url or not (video_url.startswith('http://') or video_url.startswith('https://')):
            return render(
                request,
                'converter/tool.html',
                {'tool': tool, 'error': 'Please enter a valid http:// or https:// video link.'},
            )
        try:
            with tempfile.TemporaryDirectory() as tmpdir:
                out_path, out_name = services.download_video_from_url(video_url, tmpdir, output_format)
                with open(out_path, 'rb') as f:
                    buffer = io.BytesIO(f.read())
            buffer.seek(0)
            return FileResponse(buffer, as_attachment=True, filename=out_name)
        except Exception as exc:
            return render(
                request,
                'converter/tool.html',
                {'tool': tool, 'error': f'Conversion failed: {exc}'},
            )

    files = request.FILES.getlist('files')
    if not files:
        return render(
            request,
            'converter/tool.html',
            {'tool': tool, 'error': 'Please select at least one file to process.'},
        )

    try:
        target_bytes = None
        raw_size = request.POST.get('target_size', '').strip()
        if raw_size.isdigit() and int(raw_size) > 0:
            unit = request.POST.get('size_unit', 'KB').upper()
            multiplier = 1024 * 1024 if unit == 'MB' else 1024
            target_bytes = int(raw_size) * multiplier

        with tempfile.TemporaryDirectory() as tmpdir:
            saved_paths = [_save_uploaded_file(f, tmpdir) for f in files]
            first_path = saved_paths[0]
            stem = Path(first_path).stem

            if slug == 'edit-pdf':
                out_name = f'{stem}_edited.pdf'
                out_path = os.path.join(tmpdir, out_name)
                raw_anns = request.POST.get('annotations', '').strip()
                if raw_anns:
                    annotations = json.loads(raw_anns)
                    watermark_text = request.POST.get('watermark_text', '')
                    add_pagination = request.POST.get('add_pagination') == '1'
                    raw_remove = request.POST.get('remove_pages', '').strip()
                    remove_pages = json.loads(raw_remove) if raw_remove else []
                    raw_rotate = request.POST.get('rotate_pages', '').strip()
                    rotate_pages = {int(k): int(v) for k, v in json.loads(raw_rotate).items()} if raw_rotate else {}
                    services.apply_visual_pdf_edits(
                        first_path,
                        out_path,
                        tmpdir,
                        annotations,
                        watermark_text=watermark_text,
                        add_pagination=add_pagination,
                        remove_pages=remove_pages,
                        rotate_pages=rotate_pages,
                    )
                else:
                    rotate = int(request.POST.get('rotate', 0))
                    watermark_text = request.POST.get('watermark_text', '')
                    page_range = request.POST.get('page_range', '')
                    services.edit_pdf(
                        first_path,
                        out_path,
                        tmpdir,
                        rotate=rotate,
                        watermark_text=watermark_text,
                        page_range=page_range,
                    )
            elif slug == 'compress-pdf':
                out_name = f'{stem}_compressed.pdf'
                out_path = os.path.join(tmpdir, out_name)
                services.compress_pdf(first_path, out_path, target_bytes=target_bytes)
            elif slug == 'merge-pdf':
                out_name = 'merged.pdf'
                out_path = os.path.join(tmpdir, out_name)
                services.merge_pdf(saved_paths, out_path)
            elif slug == 'split-pdf':
                out_name = f'{stem}_pages.zip'
                out_path = os.path.join(tmpdir, out_name)
                services.split_pdf(first_path, out_path, tmpdir)
            elif slug == 'html-to-pdf':
                out_name = f'{stem}.pdf'
                out_path = os.path.join(tmpdir, out_name)
                services.html_to_pdf(first_path, out_path)
            elif slug == 'pdf-to-ppt':
                out_name = f'{stem}.pptx'
                out_path = os.path.join(tmpdir, out_name)
                services.pdf_to_ppt(first_path, out_path)
            elif slug == 'word-to-ppt':
                out_name = f'{stem}.pptx'
                out_path = os.path.join(tmpdir, out_name)
                services.word_to_ppt(first_path, out_path)
            elif slug == 'ppt-to-pdf':
                out_name = f'{stem}.pdf'
                out_path = os.path.join(tmpdir, out_name)
                services.ppt_to_pdf(first_path, out_path)
            elif slug == 'pdf-to-word':
                out_name = f'{stem}.docx'
                out_path = os.path.join(tmpdir, out_name)
                services.pdf_to_docx(first_path, out_path)
            elif slug == 'word-to-pdf':
                out_name = f'{stem}.pdf'
                out_path = os.path.join(tmpdir, out_name)
                services.doc_to_pdf(first_path, out_path)
            elif slug == 'doc-to-mp3':
                out_name = f'{stem}.mp3'
                out_path = os.path.join(tmpdir, out_name)
                services.doc_to_mp3(first_path, out_path)
            elif slug == 'doc-to-mp4':
                out_name = f'{stem}.mp4'
                out_path = os.path.join(tmpdir, out_name)
                services.doc_to_mp4(first_path, out_path, tmpdir)
            elif slug == 'images-to-pdf':
                out_name = 'images.pdf'
                out_path = os.path.join(tmpdir, out_name)
                services.images_to_pdf(saved_paths, out_path)
            elif slug == 'compress-image':
                ext = Path(first_path).suffix.lower() or '.jpg'
                out_name = f'{stem}_compressed{ext}'
                out_path = os.path.join(tmpdir, out_name)
                quality = int(request.POST.get('quality', 60))
                services.compress_image(first_path, out_path, quality=quality, target_bytes=target_bytes)
            elif slug == 'photo-frames':
                out_name = f'{stem}_framed.png'
                out_path = os.path.join(tmpdir, out_name)
                frame_style = request.POST.get('frame_style', 'classic')
                services.apply_photo_frame(first_path, out_path, frame_style=frame_style)
            elif slug == 'convert-image':
                target_fmt = request.POST.get('target_format', 'png').lower()
                out_name = f'{stem}.{target_fmt}'
                out_path = os.path.join(tmpdir, out_name)
                services.convert_image(first_path, out_path, target_format=target_fmt)
            elif slug == 'video-to-mp3':
                out_name = f'{stem}.mp3'
                out_path = os.path.join(tmpdir, out_name)
                services.video_to_mp3(first_path, out_path)
            elif slug == 'compress-video':
                out_name = f'{stem}_compressed.mp4'
                out_path = os.path.join(tmpdir, out_name)
                services.compress_video(first_path, out_path, target_bytes=target_bytes)
            else:
                raise Http404('Unknown tool')

            with open(out_path, 'rb') as f:
                buffer = io.BytesIO(f.read())

        buffer.seek(0)
        return FileResponse(buffer, as_attachment=True, filename=out_name)

    except Exception as exc:
        return render(
            request,
            'converter/tool.html',
            {'tool': tool, 'error': f'Conversion failed: {exc}'},
        )


def contact(request):
    """Show the Contact us form, save each message and email it to CONTACT_EMAIL if set."""
    form = ContactForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        if not form.cleaned_data['website']:  # Hidden field: only spam bots fill it in
            message = form.save()
            if settings.CONTACT_EMAIL:
                try:
                    EmailMessage(
                        subject=f'Docs Hit: {message.get_topic_display()}',
                        body=f'From: {message.name} <{message.email}>\n\n{message.message}',
                        to=[settings.CONTACT_EMAIL],
                        reply_to=[message.email],
                    ).send()
                except Exception:
                    # The message is already saved and visible in the admin.
                    logger.exception('Contact email could not be sent')
        return redirect('contact_done')
    return render(request, 'converter/contact.html', {'form': form, 'contact_email': settings.CONTACT_EMAIL})


def contact_done(request):
    return render(request, 'converter/contact.html', {'sent': True})
