from django.contrib.auth import get_user_model
from django.test import SimpleTestCase, TestCase
from rest_framework.test import APIClient

from .models import PortfolioSectorMapping
from .portfolio import build_broker_equity_exposure, build_cross_asset_stress_scenarios


class PortfolioSectorOverrideEngineTests(SimpleTestCase):
    def test_user_override_classifies_suffix_normalized_cash_symbol(self):
        snapshot = {
            'holdings': [{
                'instrument_token': 'NSE_EQ|UNKNOWN',
                'trading_symbol': 'UNKNOWN-EQ',
                'segment': 'NSE_EQ',
                'instrument_type': 'EQ',
                'quantity': 10,
                'last_price': 100,
            }],
            'positions': [],
        }
        result = build_broker_equity_exposure(snapshot, sector_overrides={'UNKNOWN': 'IT'})
        self.assertEqual(result['positions'][0]['sector'], 'IT')
        self.assertEqual(result['sector_breakdown'][0]['sector'], 'IT')

    def test_user_override_applies_to_derivative_sector_stress(self):
        equity = {'positions': [], 'summary': {'gross_market_value': 0}}
        derivatives = {
            'positions': [{
                'underlying_symbol': 'CUSTOMIT',
                'exposure': {'delta_notional': 10000},
            }],
            'summary': {'gross_delta_notional': 10000},
        }
        result = build_cross_asset_stress_scenarios(
            equity,
            derivatives,
            sector_overrides={'CUSTOMIT': 'IT'},
        )
        scenario = next(item for item in result['scenarios'] if item['id'] == 'it_sector_stress')
        self.assertEqual(scenario['derivatives_delta_pnl'], -800.0)


class PortfolioSectorMappingApiTests(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.user = user_model.objects.create_user(username='sector-owner', password='test-password-123')
        self.other_user = user_model.objects.create_user(username='other-owner', password='test-password-123')
        self.client = APIClient()
        self.client.force_authenticate(user=self.user)
        self.url = '/api/options/portfolio/broker/sector-mappings/'

    def test_create_and_list_mapping_is_user_scoped(self):
        response = self.client.post(self.url, {'symbol': 'tcs-eq', 'sector': 'IT'}, format='json')
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.data['symbol'], 'TCS-EQ')
        listing = self.client.get(self.url)
        self.assertEqual(listing.status_code, 200)
        self.assertEqual(listing.data['count'], 1)
        self.assertEqual(listing.data['results'][0]['sector'], 'IT')

    def test_post_updates_existing_symbol_instead_of_duplicating(self):
        first = self.client.post(self.url, {'symbol': 'INFY', 'sector': 'IT'}, format='json')
        second = self.client.post(self.url, {'symbol': 'infy', 'sector': 'Technology'}, format='json')
        self.assertEqual(first.status_code, 201)
        self.assertEqual(second.status_code, 200)
        self.assertEqual(PortfolioSectorMapping.objects.filter(user=self.user, symbol='INFY').count(), 1)
        self.assertEqual(second.data['sector'], 'Technology')

    def test_rejects_invalid_symbols_and_unclassified_sector(self):
        bad_symbol = self.client.post(self.url, {'symbol': 'NIFTY/../bad', 'sector': 'IT'}, format='json')
        bad_sector = self.client.post(self.url, {'symbol': 'TCS', 'sector': 'UNCLASSIFIED'}, format='json')
        self.assertEqual(bad_symbol.status_code, 400)
        self.assertEqual(bad_sector.status_code, 400)

    def test_mapping_cannot_be_read_or_deleted_by_another_user(self):
        item = PortfolioSectorMapping.objects.create(user=self.user, symbol='TCS', sector='IT')
        self.client.force_authenticate(user=self.other_user)
        response = self.client.delete(f'{self.url}{item.id}/')
        self.assertEqual(response.status_code, 404)
        self.assertTrue(PortfolioSectorMapping.objects.filter(id=item.id).exists())

    def test_delete_removes_mapping(self):
        item = PortfolioSectorMapping.objects.create(user=self.user, symbol='TCS', sector='IT')
        response = self.client.delete(f'{self.url}{item.id}/')
        self.assertEqual(response.status_code, 204)
        self.assertFalse(PortfolioSectorMapping.objects.filter(id=item.id).exists())
