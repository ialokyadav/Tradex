import math
import statistics
from datetime import date

def expiry_analytics(chain, daily_candles):
    expiry = date.fromisoformat(chain['expiry'])
    days = max((expiry-date.today()).days, 0)
    atm = min(chain.get('chain', []), key=lambda row:abs(row['strike']-chain['spot'])) if chain.get('chain') else {}
    call_iv = (atm.get('call') or {}).get('iv')
    put_iv = (atm.get('put') or {}).get('iv')
    available_ivs = [v for v in (call_iv, put_iv) if isinstance(v, (int,float)) and v > 0]
    iv = sum(available_ivs)/len(available_ivs) if available_ivs else None
    if iv is not None and iv > 1:
        iv /= 100
    expected_move = chain['spot']*iv*math.sqrt(days/365) if iv is not None else None
    closes = [float(row['close']) for row in daily_candles if float(row.get('close') or 0)>0]
    returns = [math.log(closes[i]/closes[i-1]) for i in range(1,len(closes))]
    historical_vol = statistics.stdev(returns)*math.sqrt(252) if len(returns)>1 else None
    return {'underlying':'NIFTY','expiry':chain['expiry'],'days_to_expiry':days,'atm_iv_annualized':iv,'expected_move_points':round(expected_move,2) if expected_move is not None else None,'historical_volatility_annualized':historical_vol,'iv_rank':None,'iv_percentile':None,'iv_rank_status':'UNAVAILABLE_WITHOUT_HISTORICAL_IV_SERIES','method':'Expected move = spot × ATM IV × sqrt(days/365); historical volatility uses daily log returns annualized by sqrt(252).'}
