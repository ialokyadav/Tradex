import csv
import io
import re
from datetime import datetime, timezone

import requests
from django.core.cache import cache

from .services import MarketDataError


NSE_API = 'https://www.nseindia.in/api'
NSE_ARCHIVE = 'https://nsearchives.nseindia.in/content/nsccl'
REQUEST_HEADERS = {
    'Accept': 'application/json, text/plain, */*',
    'Referer': 'https://www.nseindia.com/',
    'User-Agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/130 Safari/537.36',
}
SOURCE_LINKS = {
    'flows': 'https://www.nseindia.com/reports/fii-dii',
    'participant_positions': 'https://www.nseindia.com/market-data/participant-wise-open-interest',
    'deals': 'https://www.nseindia.com/companies-listing/corporate-filings-bulk-deals',
}


def _get(url, params=None):
    try:
        response = requests.get(url, params=params, headers=REQUEST_HEADERS, timeout=10)
        response.raise_for_status()
    except requests.RequestException as exc:
        raise MarketDataError('The NSE data feed is temporarily unavailable.') from exc
    return response


def _number(value):
    try:
        return float(str(value).replace(',', '').strip() or 0)
    except (TypeError, ValueError):
        return 0


def _flows():
    rows = _get(f'{NSE_API}/fiidiiTradeReact').json()
    return {
        'as_of': rows[0].get('date') if rows else None,
        'rows': [
            {
                'category': row.get('category', ''),
                'date': row.get('date'),
                'buy_value': _number(row.get('buyValue')),
                'sell_value': _number(row.get('sellValue')),
                'net_value': _number(row.get('netValue')),
            }
            for row in rows
        ],
        'source_url': SOURCE_LINKS['flows'],
    }


def _participant_positions():
    reports = _get(f'{NSE_API}/daily-reports', params={'key': 'FO'}).json()
    report = next(
        (
            item
            for item in reports.get('PreviousDay', [])
            if item.get('fileKey') == 'FO-PARTICIPANTWISE-OI'
        ),
        None,
    )
    if not report:
        raise MarketDataError('NSE has not published the latest participant-wise positions file.')
    filename = report.get('fileActlName', '')
    if not re.fullmatch(r'[A-Za-z0-9._-]+\.csv', filename):
        raise MarketDataError('NSE returned an invalid participant positions file name.')
    file_url = f'{NSE_ARCHIVE}/{filename}'
    text = _get(file_url).content.decode('utf-8-sig')
    records = list(csv.reader(io.StringIO(text)))
    if len(records) < 3:
        raise MarketDataError('NSE returned an empty participant positions file.')
    headers = [header.strip() for header in records[1]]
    rows = []
    for values in records[2:]:
        if not values or not values[0].strip():
            continue
        row = dict(zip(headers, values))
        total_long = _number(row.get('Total Long Contracts'))
        total_short = _number(row.get('Total Short Contracts'))
        rows.append({
            'participant': values[0].strip(),
            'total_long': total_long,
            'total_short': total_short,
            'net_position': total_long - total_short,
            'futures_index_long': _number(row.get('Future Index Long')),
            'futures_index_short': _number(row.get('Future Index Short')),
            'futures_stock_long': _number(row.get('Future Stock Long')),
            'futures_stock_short': _number(row.get('Future Stock Short')),
        })
    if not rows:
        raise MarketDataError('NSE returned no participant position rows.')
    return {
        'as_of': report.get('tradingDate'),
        'rows': rows,
        'source_url': file_url,
    }


def _deals():
    data = _get(
        f'{NSE_API}/snapshot-capital-market-largedeal',
        params={'index': 'equities'},
    ).json()

    def normalize(rows):
        return [
            {
                'date': row.get('date'),
                'symbol': row.get('symbol', ''),
                'company': row.get('name', ''),
                'client': row.get('clientName', ''),
                'side': row.get('buySell', ''),
                'quantity': _number(row.get('qty')),
                'price': _number(row.get('watp')),
            }
            for row in rows[:50]
        ]

    return {
        'as_of': data.get('as_on_date'),
        'bulk': normalize(data.get('BULK_DEALS_DATA', [])),
        'block': normalize(data.get('BLOCK_DEALS_DATA', [])),
        'source_url': SOURCE_LINKS['deals'],
    }


def get_institutional_activity():
    cached = cache.get('tradex_institutional_activity')
    if cached is not None:
        return cached

    result = {
        'source': 'NSE',
        'updated_at': datetime.now(timezone.utc).isoformat(),
    }
    for key, fetcher in (
        ('flows', _flows),
        ('participant_positions', _participant_positions),
        ('deals', _deals),
    ):
        try:
            result[key] = fetcher()
        except (MarketDataError, requests.RequestException, ValueError) as exc:
            result[key] = {
                'as_of': None,
                'rows': [],
                'error': str(exc),
                'source_url': SOURCE_LINKS[key],
            }
    cache.set('tradex_institutional_activity', result, timeout=60)
    return result
