import io

from django.contrib.staticfiles import finders
from django.core import mail
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from PIL import Image
from pypdf import PdfReader, PdfWriter

from .models import ContactMessage
from .tools_config import TOOLS

GOOD = {'name': 'Asha', 'email': 'asha@example.com', 'topic': 'help', 'message': 'Hello'}


def pdf_file(pages=2):
    writer, out = PdfWriter(), io.BytesIO()
    for _ in range(pages):
        writer.add_blank_page(200, 200)
    writer.write(out)
    return SimpleUploadedFile('a.pdf', out.getvalue())


class PageTests(TestCase):
    def test_every_page_loads_with_new_brand(self):
        urls = [reverse('home'), reverse('contact'), reverse('contact_done')]
        urls += [reverse('tool', args=[t['slug']]) for t in TOOLS]
        for url in urls:
            response = self.client.get(url)
            self.assertContains(response, 'Docs Hit', msg_prefix=url)
            self.assertNotContains(response, 'AllMaker', msg_prefix=url)

    def test_static_files_exist(self):
        for name in ('site.css', 'logo-light.svg', 'mark.svg', 'favicon.svg'):
            self.assertTrue(finders.find(f'converter/{name}'), name)


class ConversionTests(TestCase):
    def post(self, slug, files, **data):
        response = self.client.post(reverse('tool', args=[slug]), {'files': files, **data})
        self.assertIn('attachment', response.get('Content-Disposition', ''), slug)
        return b''.join(response.streaming_content)

    def test_merge_pdf(self):
        self.assertEqual(len(PdfReader(io.BytesIO(self.post('merge-pdf', [pdf_file(), pdf_file()]))).pages), 4)

    def test_edit_pdf(self):
        ann = '[{"type":"text","page":0,"x":0.1,"y":0.1,"text":"Hi","color":"#000000"}]'
        data = self.post('edit-pdf', pdf_file(), annotations=ann)
        self.assertIn('Hi', PdfReader(io.BytesIO(data)).pages[0].extract_text())

    def test_other_tools(self):
        text = lambda: SimpleUploadedFile('a.txt', b'Hello')
        self.assertTrue(self.post('word-to-pdf', text()).startswith(b'%PDF'))
        for slug in ('compress-pdf', 'split-pdf', 'pdf-to-ppt', 'pdf-to-word'):
            self.assertTrue(self.post(slug, pdf_file()))
        self.assertTrue(self.post('html-to-pdf', SimpleUploadedFile('a.html', b'<p>Hi</p>')).startswith(b'%PDF'))

    def test_convert_image(self):
        out = io.BytesIO()
        Image.new('RGB', (20, 20), 'red').save(out, 'PNG')
        for slug in ('convert-image', 'compress-image', 'images-to-pdf'):
            self.assertTrue(self.post(slug, SimpleUploadedFile('a.png', out.getvalue()), target_format='jpg'))


class ContactTests(TestCase):
    def test_message_is_saved(self):
        self.assertRedirects(self.client.post(reverse('contact'), GOOD), reverse('contact_done'))
        self.assertEqual(ContactMessage.objects.get().email, 'asha@example.com')
        self.assertEqual(len(mail.outbox), 0)

    @override_settings(CONTACT_EMAIL='team@example.com')
    def test_message_is_emailed_when_address_is_set(self):
        self.client.post(reverse('contact'), GOOD)
        self.assertEqual(mail.outbox[0].to, ['team@example.com'])
        self.assertEqual(mail.outbox[0].reply_to, ['asha@example.com'])
        self.assertContains(self.client.get(reverse('contact')), 'mailto:team@example.com')

    def test_bad_email_is_rejected(self):
        response = self.client.post(reverse('contact'), {**GOOD, 'email': 'nope'})
        self.assertContains(response, 'valid email')
        self.assertFalse(ContactMessage.objects.exists())

    def test_spam_is_dropped(self):
        self.client.post(reverse('contact'), {**GOOD, 'website': 'x'})
        self.assertFalse(ContactMessage.objects.exists())
