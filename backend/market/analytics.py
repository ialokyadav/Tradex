def detect_order_blocks(candles):
    """Simple educational heuristic: last opposite candle before a strong 2-bar impulse.

    This is not a claim about institutional orders and is not a trading signal.
    """
    if len(candles) < 4:
        return []
    results = []
    for i in range(1, len(candles) - 2):
        candle = candles[i]
        next_two = candles[i + 1:i + 3]
        if not next_two:
            continue
        base = max(float(candle['close']), 1e-9)
        bullish_impulse = float(next_two[-1]['close']) / base - 1
        bearish_impulse = float(next_two[-1]['close']) / base - 1
        # A down candle followed by a net upward impulse is a candidate demand zone.
        if float(candle['close']) < float(candle['open']) and bullish_impulse > 0.006:
            results.append({'side': 'bullish', 'low': float(candle['low']), 'high': float(candle['open']), 'index': i, 'strength': min(99, round(55 + bullish_impulse * 1500))})
        # An up candle followed by a net downward impulse is a candidate supply zone.
        if float(candle['close']) > float(candle['open']) and bearish_impulse < -0.006:
            results.append({'side': 'bearish', 'low': float(candle['open']), 'high': float(candle['high']), 'index': i, 'strength': min(99, round(55 + abs(bearish_impulse) * 1500))})
    return sorted(results, key=lambda z: z['strength'], reverse=True)[:8]
