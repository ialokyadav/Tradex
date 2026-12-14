import math

def _cdf(value):
    return 0.5 * (1.0 + math.erf(value / math.sqrt(2.0)))

def black_scholes_greeks(spot, strike, days, rate, volatility, option_type):
    if any(not isinstance(x, (int, float)) for x in (spot, strike, days, rate, volatility)) or spot <= 0 or strike <= 0 or days <= 0 or volatility <= 0:
        raise ValueError('Spot, strike, days and volatility must be positive numeric values.')
    t = days / 365.0
    root_t = math.sqrt(t)
    d1 = (math.log(spot / strike) + (rate + volatility * volatility / 2) * t) / (volatility * root_t)
    d2 = d1 - volatility * root_t
    pdf = math.exp(-0.5 * d1 * d1) / math.sqrt(2 * math.pi)
    call = option_type.upper() == 'CE'
    if not call and option_type.upper() != 'PE':
        raise ValueError('option_type must be CE or PE')
    delta = math.exp(-rate * t) * _cdf(d1) if call else math.exp(-rate * t) * (_cdf(d1) - 1)
    gamma = math.exp(-rate * t) * pdf / (spot * volatility * root_t)
    theta = (-(spot * pdf * volatility) / (2 * root_t) - rate * strike * math.exp(-rate * t) * (_cdf(d2) if call else _cdf(-d2))) / 365
    vega = spot * pdf * root_t / 100
    rho = strike * t * math.exp(-rate * t) * (_cdf(d2) if call else -_cdf(-d2)) / 100
    return {'delta': delta, 'gamma': gamma, 'theta_per_day': theta, 'vega_per_1pct_iv': vega, 'rho_per_1pct_rate': rho, 'model': 'Black-Scholes-Merton', 'assumptions': 'European exercise, continuous rates, constant volatility; dividends ignored.'}
