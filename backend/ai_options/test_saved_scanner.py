from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.test import APIClient

from .models import SavedOptionsScan


class SavedOptionsScanAPITests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username='scanner-owner', password='test-pass')
        self.other = get_user_model().objects.create_user(username='scanner-other', password='test-pass')
        self.client = APIClient()
        self.client.force_authenticate(self.user)
        self.url = '/api/options/scanner/saved/'

    def test_requires_authentication(self):
        self.client.force_authenticate(None)
        self.assertEqual(self.client.get(self.url).status_code, 401)

    def test_create_and_update_saved_scan_for_owner(self):
        payload = {
            'name': 'Morning momentum',
            'provider': 'upstox',
            'expiry': '2026-12-31',
            'filters': {
                'scan_type': 'call_momentum',
                'min_oi': 1000,
                'min_volume': 500,
                'max_spread_percent': 2.5,
                'max_quote_age_seconds': 30,
                'limit': 25,
                'max_atm_distance_percent': 0.75,
                'activity_weight': 0,
                'iv_bonus': 7,
            },
        }
        created = self.client.post(self.url, payload, format='json')
        self.assertEqual(created.status_code, 201)
        self.assertEqual(created.data['filters']['scan_type'], 'call_momentum')
        self.assertEqual(created.data['filters']['max_atm_distance_percent'], 0.75)
        self.assertEqual(created.data['filters']['activity_weight'], 0)
        payload['filters']['min_volume'] = 900
        updated = self.client.post(self.url, payload, format='json')
        self.assertEqual(updated.status_code, 200)
        self.assertEqual(SavedOptionsScan.objects.filter(user=self.user, name='Morning momentum').count(), 1)
        self.assertEqual(updated.data['filters']['min_volume'], 900)

    def test_invalid_filters_are_rejected(self):
        response = self.client.post(self.url, {
            'name': 'Bad config',
            'provider': 'upstox',
            'filters': {'scan_type': 'invented'},
        }, format='json')
        self.assertEqual(response.status_code, 400)

    def test_users_cannot_read_or_delete_another_users_scan(self):
        scan = SavedOptionsScan.objects.create(
            user=self.other,
            name='Private scan',
            provider='upstox',
            filters={'scan_type': 'all'},
        )
        self.assertEqual(self.client.get(self.url).data, [])
        response = self.client.delete(f'{self.url}{scan.id}/')
        self.assertEqual(response.status_code, 404)
        self.assertTrue(SavedOptionsScan.objects.filter(pk=scan.pk).exists())

    def test_owner_can_delete_saved_scan(self):
        scan = SavedOptionsScan.objects.create(
            user=self.user,
            name='Temporary',
            provider='upstox',
            filters={'scan_type': 'all'},
        )
        response = self.client.delete(f'{self.url}{scan.id}/')
        self.assertEqual(response.status_code, 204)
        self.assertFalse(SavedOptionsScan.objects.filter(pk=scan.pk).exists())
