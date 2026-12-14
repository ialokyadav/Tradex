from datetime import datetime, timezone

DEMO_STOCKS = [
    {'symbol': 'SBIN', 'name': 'State Bank of India', 'price': 842.35, 'change': 2.84, 'strength': 94, 'side': 'bullish', 'sector': 'PSU Banks', 'volume': '2.4M', 'signal': 'Strong demand', 'high': 848.60, 'low': 832.90},
    {'symbol': 'AXISBANK', 'name': 'Axis Bank', 'price': 1188.25, 'change': 2.31, 'strength': 91, 'side': 'bullish', 'sector': 'Private Banks', 'volume': '1.8M', 'signal': 'Bullish impulse', 'high': 1196.40, 'low': 1171.20},
    {'symbol': 'TITAN', 'name': 'Titan Company', 'price': 3568.70, 'change': 2.06, 'strength': 87, 'side': 'bullish', 'sector': 'Consumer', 'volume': '614K', 'signal': 'Demand retest', 'high': 3581.00, 'low': 3515.30},
    {'symbol': 'RELIANCE', 'name': 'Reliance Industries', 'price': 1298.40, 'change': 1.72, 'strength': 84, 'side': 'bullish', 'sector': 'Energy', 'volume': '1.6M', 'signal': 'Liquidity sweep', 'high': 1306.80, 'low': 1278.50},
    {'symbol': 'LT', 'name': 'Larsen & Toubro', 'price': 3642.10, 'change': 1.44, 'strength': 80, 'side': 'bullish', 'sector': 'Industrials', 'volume': '408K', 'signal': 'Higher lows', 'high': 3660.00, 'low': 3599.20},
    {'symbol': 'BHARTIARTL', 'name': 'Bharti Airtel', 'price': 1642.80, 'change': 1.12, 'strength': 77, 'side': 'bullish', 'sector': 'Telecom', 'volume': '532K', 'signal': 'Trend continuation', 'high': 1654.20, 'low': 1620.00},
    {'symbol': 'INFY', 'name': 'Infosys', 'price': 1842.60, 'change': -2.47, 'strength': 93, 'side': 'bearish', 'sector': 'IT', 'volume': '1.9M', 'signal': 'Supply rejection', 'high': 1888.00, 'low': 1829.50},
    {'symbol': 'WIPRO', 'name': 'Wipro', 'price': 286.45, 'change': -1.88, 'strength': 89, 'side': 'bearish', 'sector': 'IT', 'volume': '1.3M', 'signal': 'Lower highs', 'high': 293.60, 'low': 284.80},
    {'symbol': 'HCLTECH', 'name': 'HCL Technologies', 'price': 1688.20, 'change': -1.64, 'strength': 85, 'side': 'bearish', 'sector': 'IT', 'volume': '728K', 'signal': 'Bearish impulse', 'high': 1719.00, 'low': 1679.40},
    {'symbol': 'TATAMOTORS', 'name': 'Tata Motors', 'price': 728.15, 'change': -1.21, 'strength': 82, 'side': 'bearish', 'sector': 'Auto', 'volume': '2.1M', 'signal': 'Weak retest', 'high': 741.20, 'low': 724.60},
    {'symbol': 'ADANIENT', 'name': 'Adani Enterprises', 'price': 2482.90, 'change': -0.96, 'strength': 76, 'side': 'bearish', 'sector': 'Diversified', 'volume': '391K', 'signal': 'Liquidity below', 'high': 2529.00, 'low': 2474.20},
    {'symbol': 'HDFCBANK', 'name': 'HDFC Bank', 'price': 1768.50, 'change': 0.18, 'strength': 54, 'side': 'neutral', 'sector': 'Private Banks', 'volume': '1.1M', 'signal': 'Consolidating', 'high': 1782.00, 'low': 1756.10},
]

DEMO_INDICES = [
    {'symbol': 'NIFTY 50', 'value': 24718.45, 'change': 0.68, 'label': 'NSE'},
    {'symbol': 'BANK NIFTY', 'value': 56240.80, 'change': 0.42, 'label': 'NSE'},
    {'symbol': 'SENSEX', 'value': 81284.60, 'change': 0.73, 'label': 'BSE'},
    {'symbol': 'INDIA VIX', 'value': 14.28, 'change': -3.12, 'label': 'VOLATILITY'},
]

DEMO_SECTORS = [
    {'name': 'PSU Banks', 'change': 2.14, 'strength': 92, 'leaders': 'SBIN · BANKBARODA'},
    {'name': 'Auto', 'change': 1.48, 'strength': 82, 'leaders': 'M&M · MARUTI'},
    {'name': 'Energy', 'change': 1.12, 'strength': 78, 'leaders': 'RELIANCE · ONGC'},
    {'name': 'Industrials', 'change': 0.84, 'strength': 73, 'leaders': 'LT · BEL'},
    {'name': 'Private Banks', 'change': 0.56, 'strength': 66, 'leaders': 'AXISBANK · HDFCBANK'},
    {'name': 'FMCG', 'change': 0.18, 'strength': 52, 'leaders': 'ITC · HINDUNILVR'},
    {'name': 'IT', 'change': -1.82, 'strength': 18, 'leaders': 'INFY · WIPRO'},
    {'name': 'Metals', 'change': -0.64, 'strength': 35, 'leaders': 'TATASTEEL · HINDALCO'},
]

def demo_overview():
    return {
        'source': 'demo',
        'updated_at': datetime.now(timezone.utc).isoformat(),
        'indices': DEMO_INDICES,
        'stocks': DEMO_STOCKS,
        'sectors': DEMO_SECTORS,
        'disclaimer': 'Illustrative demo data. Not live market prices or trading signals.',
    }
