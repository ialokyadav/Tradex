import math


def calculate_position_risk(
    capital,
    risk_percent,
    entry,
    stop_loss,
    lot_size=1,
    daily_pnl=0,
    max_daily_loss=None,
    exposure=0,
    max_exposure=None,
    side='BUY',
):
    numeric = {
        'capital': capital,
        'risk_percent': risk_percent,
        'entry': entry,
        'stop_loss': stop_loss,
        'lot_size': lot_size,
        'daily_pnl': daily_pnl,
        'exposure': exposure,
    }
    for name, value in numeric.items():
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)):
            raise ValueError(f'{name} must be a finite number.')

    if max_daily_loss is not None:
        if isinstance(max_daily_loss, bool) or not isinstance(max_daily_loss, (int, float)) or not math.isfinite(float(max_daily_loss)) or max_daily_loss < 0:
            raise ValueError('max_daily_loss must be a finite non-negative number.')
    if max_exposure is not None:
        if isinstance(max_exposure, bool) or not isinstance(max_exposure, (int, float)) or not math.isfinite(float(max_exposure)) or max_exposure < 0:
            raise ValueError('max_exposure must be a finite non-negative number.')

    if (
        capital <= 0
        or not 0 < risk_percent <= 100
        or entry <= 0
        or stop_loss <= 0
        or entry == stop_loss
        or lot_size <= 0
        or int(lot_size) != lot_size
    ):
        raise ValueError('Capital, entry, stop and integer lot size must be positive; risk_percent must be in (0, 100].')

    side = str(side).upper()
    if side not in ('BUY', 'SELL'):
        raise ValueError('side must be BUY or SELL.')
    # A BUY/long position has its stop below entry; a SELL/short position has its stop above entry.
    if side == 'BUY' and stop_loss >= entry:
        raise ValueError('For BUY risk sizing, stop_loss must be below entry.')
    if side == 'SELL' and stop_loss <= entry:
        raise ValueError('For SELL risk sizing, stop_loss must be above entry.')

    budget = capital * risk_percent / 100
    per_unit = abs(entry - stop_loss)
    raw_units = math.floor(budget / per_unit)
    quantity = math.floor(raw_units / lot_size) * int(lot_size)
    warnings = []

    if max_daily_loss is not None and daily_pnl <= -abs(float(max_daily_loss)):
        warnings.append('Configured maximum daily loss has been reached; do not add risk.')
        quantity = 0
    if max_exposure is not None and exposure >= float(max_exposure):
        warnings.append('Configured maximum portfolio exposure has been reached.')
        quantity = 0
    if quantity == 0 and not warnings:
        warnings.append('Risk budget is too small for one complete lot.')

    direction = 1 if side == 'BUY' else -1
    return {
        'risk_budget': round(budget, 2),
        'risk_per_unit': round(per_unit, 2),
        'quantity_units': quantity,
        'lot_size': int(lot_size),
        'lots': quantity // int(lot_size),
        'max_loss_at_stop': round(quantity * per_unit, 2),
        'max_profit_targets': [
            round(quantity * per_unit * direction * multiple, 2)
            for multiple in (1, 2, 3)
        ],
        'side': side,
        'warnings': warnings,
        'status': 'BLOCKED' if warnings else 'WITHIN_CONFIGURED_LIMITS',
    }
