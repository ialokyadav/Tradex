import math

def calculate_position_risk(capital, risk_percent, entry, stop_loss, lot_size=1, daily_pnl=0, max_daily_loss=None, exposure=0, max_exposure=None):
    values = [capital, risk_percent, entry, stop_loss, lot_size]
    if any(not isinstance(v, (int, float)) for v in values) or capital <= 0 or not 0 < risk_percent <= 100 or entry <= 0 or stop_loss <= 0 or entry == stop_loss or lot_size <= 0:
        raise ValueError('Capital, entry, stop and lot size must be positive; risk_percent must be in (0, 100].')
    budget = capital * risk_percent / 100
    per_unit = abs(entry-stop_loss)
    raw_units = math.floor(budget/per_unit)
    quantity = math.floor(raw_units/lot_size)*lot_size
    warnings = []
    if max_daily_loss is not None and daily_pnl <= -abs(float(max_daily_loss)):
        warnings.append('Configured maximum daily loss has been reached; do not add risk.')
        quantity = 0
    if max_exposure is not None and exposure >= float(max_exposure):
        warnings.append('Configured maximum portfolio exposure has been reached.')
        quantity = 0
    if quantity == 0 and not warnings:
        warnings.append('Risk budget is too small for one complete lot.')
    return {'risk_budget':round(budget,2),'risk_per_unit':round(per_unit,2),'quantity_units':quantity,'lot_size':int(lot_size),'lots':quantity//int(lot_size),'max_loss_at_stop':round(quantity*per_unit,2),'max_profit_targets':[round(quantity*(entry-stop_loss)*r,2) for r in (1,2,3)],'warnings':warnings,'status':'BLOCKED' if warnings else 'WITHIN_CONFIGURED_LIMITS'}
