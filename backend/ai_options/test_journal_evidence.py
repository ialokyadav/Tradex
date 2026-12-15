import tempfile
from io import BytesIO
from pathlib import Path

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from PIL import Image
from rest_framework.test import APIClient

from ai_options.models import OptionTrade, OptionTradeEvidence


def png_upload(name='chart.png', color='blue'):
    buffer = BytesIO()
    Image.new('RGB', (32, 32), color=color).save(buffer, format='PNG')
    return SimpleUploadedFile(name, buffer.getvalue(), content_type='image/png')


class OptionTradeEvidenceApiTests(TestCase):
    def setUp(self):
        self.media = tempfile.TemporaryDirectory()
        self.addCleanup(self.media.cleanup)
        self.settings_override = override_settings(MEDIA_ROOT=self.media.name)
        self.settings_override.enable()
        self.addCleanup(self.settings_override.disable)
        self.owner = get_user_model().objects.create_user(username='trade-evidence-owner', password='test-password')
        self.other = get_user_model().objects.create_user(username='trade-evidence-other', password='test-password')
        self.trade = OptionTrade.objects.create(
            user=self.owner, underlying='NIFTY', expiry='2027-01-28',
            strike=25000, option_type='CE', side='BUY', quantity=25,
            entry_premium=100,
        )
        self.client = APIClient()
        self.client.force_authenticate(self.owner)

    def test_owner_can_upload_list_preview_and_delete_private_evidence(self):
        response = self.client.post(
            f'/api/options/journal/{self.trade.id}/evidence/',
            {'file': png_upload(), 'caption': 'Entry chart'},
            format='multipart',
        )
        self.assertEqual(response.status_code, 201)
        evidence_id = response.data['id']
        item = OptionTradeEvidence.objects.get(id=evidence_id)
        stored_path = Path(item.file.path)
        self.assertTrue(stored_path.exists())
        listing = self.client.get(f'/api/options/journal/{self.trade.id}/evidence/')
        self.assertEqual(listing.status_code, 200)
        self.assertEqual(listing.data['count'], 1)
        preview = self.client.get(f'/api/options/journal/evidence/{evidence_id}/')
        self.assertEqual(preview.status_code, 200)
        self.assertEqual(preview['Cache-Control'], 'private, no-store')
        self.assertEqual(preview['X-Content-Type-Options'], 'nosniff')
        self.assertEqual(preview['Content-Security-Policy'], "default-src 'none'; sandbox")
        deleted = self.client.delete(f'/api/options/journal/evidence/{evidence_id}/')
        self.assertEqual(deleted.status_code, 204)
        self.assertFalse(stored_path.exists())

    def test_other_user_cannot_list_upload_or_read_trade_evidence(self):
        upload = self.client.post(
            f'/api/options/journal/{self.trade.id}/evidence/',
            {'file': png_upload()},
            format='multipart',
        )
        evidence_id = upload.data['id']
        self.client.force_authenticate(self.other)
        self.assertEqual(self.client.get(f'/api/options/journal/{self.trade.id}/evidence/').status_code, 404)
        self.assertEqual(self.client.post(
            f'/api/options/journal/{self.trade.id}/evidence/',
            {'file': png_upload('other.png')}, format='multipart',
        ).status_code, 404)
        self.assertEqual(self.client.get(f'/api/options/journal/evidence/{evidence_id}/').status_code, 404)
        self.assertEqual(self.client.delete(f'/api/options/journal/evidence/{evidence_id}/').status_code, 404)

    def test_rejects_non_image_and_enforces_five_attachment_limit(self):
        bad = SimpleUploadedFile('fake.png', b'not an image', content_type='image/png')
        response = self.client.post(
            f'/api/options/journal/{self.trade.id}/evidence/',
            {'file': bad}, format='multipart',
        )
        self.assertEqual(response.status_code, 400)
        for index in range(5):
            result = self.client.post(
                f'/api/options/journal/{self.trade.id}/evidence/',
                {'file': png_upload(f'chart-{index}.png')}, format='multipart',
            )
            self.assertEqual(result.status_code, 201)
        sixth = self.client.post(
            f'/api/options/journal/{self.trade.id}/evidence/',
            {'file': png_upload('sixth.png')}, format='multipart',
        )
        self.assertEqual(sixth.status_code, 400)

    def test_deleting_parent_trade_cleans_up_evidence_file(self):
        response = self.client.post(
            f'/api/options/journal/{self.trade.id}/evidence/',
            {'file': png_upload()}, format='multipart',
        )
        item = OptionTradeEvidence.objects.get(id=response.data['id'])
        stored_path = Path(item.file.path)
        self.trade.delete()
        self.assertFalse(stored_path.exists())

    def test_journal_serializer_includes_evidence_metadata_only(self):
        self.client.post(
            f'/api/options/journal/{self.trade.id}/evidence/',
            {'file': png_upload()}, format='multipart',
        )
        response = self.client.get('/api/options/journal/')
        self.assertEqual(response.status_code, 200)
        evidence = response.data['trades'][0]['evidence']
        self.assertEqual(len(evidence), 1)
        self.assertNotIn('file', evidence[0])
        self.assertNotIn('url', evidence[0])
