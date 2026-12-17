import { test, expect } from '@playwright/test';

const stocks = [
  { symbol: 'SBIN', name: 'State Bank of India', price: 700, change: 1.2, sector: 'PSU Banks', high: 710, low: 690, volume: '1.2M', strength: 78, side: 'bullish', signal: 'Momentum' },
  { symbol: 'RELIANCE', name: 'Reliance Industries', price: 1450, change: 0.8, sector: 'Energy', high: 1465, low: 1430, volume: '2.1M', strength: 72, side: 'bullish', signal: 'Trend' },
  { symbol: 'INFY', name: 'Infosys', price: 1800, change: -0.4, sector: 'IT', high: 1820, low: 1780, volume: '900K', strength: 54, side: 'bearish', signal: 'Pullback' },
  { symbol: 'HDFCBANK', name: 'HDFC Bank', price: 1650, change: 0.3, sector: 'Private Banks', high: 1665, low: 1635, volume: '1.5M', strength: 65, side: 'bullish', signal: 'Range' },
];

function makeCandles() {
  const now = Date.now();
  return Array.from({ length: 28 }, (_, index) => {
    const close = 690 + index * 0.65;
    return {
      time: new Date(now - (27 - index) * 15 * 60 * 1000).toISOString(),
      open: close - 0.4,
      high: close + 1.1,
      low: close - 1.2,
      close,
      volume: 25000 + index * 300,
    };
  });
}

async function mockTradeXApi(page, { overviewStatus = 200 } = {}) {
  await page.route('**/api/**', async route => {
    const url = new URL(route.request().url());
    const path = url.pathname;

    if (path === '/api/market/overview/') {
      if (overviewStatus !== 200) {
        return route.fulfill({
          status: overviewStatus,
          contentType: 'application/json',
          body: JSON.stringify({ detail: 'Upstox access token is unavailable.' }),
        });
      }
      return route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          source: url.searchParams.get('provider') || 'upstox',
          updated_at: new Date().toISOString(),
          stocks,
          indices: [],
          sectors: [],
        }),
      });
    }

    if (path.startsWith('/api/market/candles/')) {
      const adjusted = url.searchParams.get('adjustment') === 'adjusted';
      return route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          symbol: path.split('/').filter(Boolean).at(-1),
          source: url.searchParams.get('provider') || 'upstox',
          interval: url.searchParams.get('interval') || '15min',
          candles: makeCandles(),
          adjustment_policy: {
            mode: adjusted ? 'UPSTOX_SPLIT_BONUS_DIVIDEND_ADJUSTED' : 'RAW_PROVIDER_OHLC',
            applied_events: [],
            skipped_events: [],
            note: adjusted ? 'Mocked adjusted provider response.' : 'Mocked raw provider response.',
          },
        }),
      });
    }

    if (path.startsWith('/api/market/corporate-actions/')) {
      return route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          symbol: 'SBIN',
          source: url.searchParams.get('provider') || 'upstox',
          isin: 'INE062A01020',
          count: 1,
          events: [{
            event_type: 'DIVIDEND',
            name: 'Cash dividend',
            date: '2026-12-16',
            amount: 5,
            ratio: null,
            details: [{ name: 'Dividend type', value: 'Final' }],
          }],
          disclaimer: 'Mocked corporate-action response.',
        }),
      });
    }

    if (path === '/api/market/stream/status/' || path === '/api/market/provider-health/') {
      return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ status: 'STOPPED', provider: 'upstox' }) });
    }

    return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({}) });
  });
}

async function openDashboard(page) {
  await page.goto('/');
  await page.getByRole('button', { name: /open dashboard/i }).first().click();
  await expect(page.getByRole('button', { name: 'Overview' })).toBeVisible();
}

test('provider outage is shown without sample or fabricated prices', async ({ page }) => {
  await mockTradeXApi(page, { overviewStatus: 503 });
  await openDashboard(page);

  await expect(page.getByText('PROVIDER UNAVAILABLE', { exact: true })).toBeVisible();
  await expect(page.getByText('No market data available', { exact: true })).toBeVisible();
  await expect(page.getByText(/TradeX will not show sample or fabricated market prices/i)).toBeVisible();
});

test('corporate actions workspace renders provider events and source metadata', async ({ page }) => {
  await mockTradeXApi(page);
  await openDashboard(page);
  await page.getByRole('button', { name: 'Corporate Actions' }).click();

  await expect(page.getByRole('heading', { name: 'Corporate actions timeline' })).toBeVisible();
  await expect(page.getByText('INE062A01020')).toBeVisible();
  await expect(page.locator('.corporate-action-row')).toHaveCount(1);
  await expect(page.getByText('Cash dividend')).toBeVisible();
  await expect(page.getByText('₹5 / share')).toBeVisible();
});

test('four-chart workspace links intervals and saves per-symbol chart templates', async ({ page }) => {
  const candleIntervals = [];
  page.on('request', request => {
    try {
      const url = new URL(request.url());
      if (url.pathname.startsWith('/api/market/candles/')) {
        candleIntervals.push(url.searchParams.get('interval'));
      }
    } catch { /* Ignore non-URL requests. */ }
  });

  await mockTradeXApi(page);
  await openDashboard(page);
  await page.getByRole('button', { name: 'Multi-chart workspace' }).click();

  await expect(page.getByRole('heading', { name: 'Four-chart comparison' })).toBeVisible();
  await expect(page.locator('.multichart-card')).toHaveCount(4);
  await page.getByLabel('Link timeframes across all charts').check();
  await page.locator('.multichart-link-controls .time-btn').filter({ hasText: '1H' }).click();
  await expect.poll(() => candleIntervals.filter(interval => interval === '1h').length).toBeGreaterThanOrEqual(4);

  const firstTemplate = page.locator('.chart-template-settings').first();
  await firstTemplate.locator('summary').click();
  const adjustment = page.getByLabel('Historical price adjustment').first();
  await adjustment.selectOption('adjusted');
  await expect(page.locator('.chart-adjustment-notice').first()).toBeVisible();

  await firstTemplate.getByLabel('Chart template name').fill('E2E Adjusted Setup');
  await firstTemplate.getByRole('button', { name: 'Save', exact: true }).click();
  const saved = await page.evaluate(() => JSON.parse(localStorage.getItem('tradex_chart_templates_SBIN') || '[]'));
  expect(saved).toHaveLength(1);
  expect(saved[0].name).toBe('E2E Adjusted Setup');
  expect(saved[0].adjustmentMode).toBe('adjusted');

  await adjustment.selectOption('raw');
  await firstTemplate.getByLabel('Saved chart templates').selectOption('e2e-adjusted-setup');
  await firstTemplate.getByRole('button', { name: 'Apply', exact: true }).click();
  await expect(adjustment).toHaveValue('adjusted');
});
