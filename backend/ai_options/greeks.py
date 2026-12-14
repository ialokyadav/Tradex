import math


def _cdf(value):
    return 0.5 * (1.0 + math.erf(value / math.sqrt(2.0)))


def black_scholes_greeks(spot, strike, days, rate, volatility, option_type):
    numeric = {
        'spot': spot,
        'strike': strike,
        'days': days,
        'rate': rate,
        'volatility': volatility,
    }
    for name, value in numeric.items():
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)):
            raise ValueError(f'{name} must be a finite number.')

    if spot <= 0 or strike <= 0 or days <= 0 or volatility <= 0:
        raise ValueError('Spot, strike, days and volatility must be positive.')
    if days > 36500 or volatility > 5 or not -1 <= rate <= 1:
        raise ValueError('Days, volatility or risk-free rate is outside the supported model range.')

    kind = str(option_type or '').upper()
    if kind not in ('CE', 'PE'):
        raise ValueError('option_type must be CE or PE.')

    t = days / 365.0
    root_t = math.sqrt(t)
    d1 = (math.log(spot / strike) + (rate + volatility * volatility / 2) * t) / (volatility * root_t)
    d2 = d1 - volatility * root_t
    pdf = math.exp(-0.5 * d1 * d1) / math.sqrt(2 * math.pi)
    call = kind == 'CE'
    discount = math.exp(-rate * t)
    delta = discount * _cdf(d1) if call else discount * (_cdf(d1) - 1)
    theoretical_price = (
        spot * _cdf(d1) - strike * discount * _cdf(d2)
        if call
        else strike * discount * _cdf(-d2) - spot * _cdf(-d1)
    )
    gamma = discount * pdf / (spot * volatility * root_t)
    theta = (
        -(spot * pdf * volatility) / (2 * root_t)
        - rate * strike * discount * (_cdf(d2) if call else _cdf(-d2))
    ) / 365
    vega = spot * pdf * root_t / 100
    rho = strike * t * discount * (_cdf(d2) if call else -_cdf(-d2)) / 100
    return {
        'theoretical_price': max(0.0, theoretical_price),
        'delta': delta,
        'gamma': gamma,
        'theta_per_day': theta,
        'vega_per_1pct_iv': vega,
        'rho_per_1pct_rate': rho,
        'model': 'Black-Scholes-Merton',
        'assumptions': 'European exercise, continuous rates, constant volatility; dividends ignored.',
    }
