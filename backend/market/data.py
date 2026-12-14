"""Static instrument metadata only. No market prices or sample candles live here."""

STOCK_UNIVERSE = [
    {"symbol": "SBIN", "name": "State Bank of India", "sector": "PSU Banks"},
    {"symbol": "AXISBANK", "name": "Axis Bank", "sector": "Private Banks"},
    {"symbol": "TITAN", "name": "Titan Company", "sector": "Consumer"},
    {"symbol": "RELIANCE", "name": "Reliance Industries", "sector": "Energy"},
    {"symbol": "LT", "name": "Larsen & Toubro", "sector": "Industrials"},
    {"symbol": "BHARTIARTL", "name": "Bharti Airtel", "sector": "Telecom"},
    {"symbol": "INFY", "name": "Infosys", "sector": "IT"},
    {"symbol": "WIPRO", "name": "Wipro", "sector": "IT"},
    {"symbol": "HCLTECH", "name": "HCL Technologies", "sector": "IT"},
    {"symbol": "TMPV", "name": "Tata Motors Passenger Vehicles", "sector": "Auto"},
    {"symbol": "TMCV", "name": "Tata Motors Commercial Vehicles", "sector": "Auto"},
    {"symbol": "ADANIENT", "name": "Adani Enterprises", "sector": "Diversified"},
    {"symbol": "HDFCBANK", "name": "HDFC Bank", "sector": "Private Banks"},
]

INDEX_UNIVERSE = [
    {"symbol": "NIFTY 50", "label": "NSE", "yahoo_symbol": "^NSEI"},
    {"symbol": "BANK NIFTY", "label": "NSE", "yahoo_symbol": "^NSEBANK"},
    {"symbol": "SENSEX", "label": "BSE", "yahoo_symbol": "^BSESN"},
    {"symbol": "INDIA VIX", "label": "VOLATILITY", "yahoo_symbol": "^INDIAVIX"},
]
