from decimal import Decimal, InvalidOperation
import math

from django.db import IntegrityError, transaction
from django.db.models import Sum
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from ai_options.risk import calculate_position_risk
from .models import AgentRiskSettings, PaperPosition


def risk_settings_payload(item):
    return {
        "paper_capital": float(item.paper_capital) if item.paper_capital is not None else None,
        "risk_percent": float(item.risk_percent),
        "max_daily_loss_percent": float(item.max_daily_loss_percent),
        "max_exposure_percent": float(item.max_exposure_percent),
        "max_open_positions": item.max_open_positions,
        "max_trades_per_day": item.max_trades_per_day,
        "auto_paper_enabled": item.auto_paper_enabled,
        "kill_switch_enabled": item.kill_switch_enabled,
        "ai_watchlist_monitor_enabled": item.ai_watchlist_monitor_enabled,
        "ai_watchlist_provider": item.ai_watchlist_provider,
        "ai_watchlist_interval": item.ai_watchlist_interval,
        "ai_watchlist_min_score": item.ai_watchlist_min_score,
        "updated_at": item.updated_at,
    }


def position_payload(item):
    return {
        "id": item.id, "provider": item.provider, "symbol": item.symbol,
        "side": item.side, "quantity": item.quantity,
        "entry_price": float(item.entry_price), "current_price": float(item.current_price),
        "stop_loss": float(item.stop_loss), "target_price": float(item.target_price),
        "risk_amount": float(item.risk_amount),
        "unrealized_pnl": round((float(item.current_price) - float(item.entry_price)) * item.quantity * (1 if item.side == "LONG" else -1), 2) if item.status == "OPEN" else 0,
        "realized_pnl": float(item.realized_pnl) if item.realized_pnl is not None else None,
        "status": item.status, "close_reason": item.close_reason,
        "signal_score": float(item.signal_score),
        "opened_at": item.opened_at, "closed_at": item.closed_at,
    }


def validate_risk_settings(data, existing=None):
    current = risk_settings_payload(existing) if existing else {
        "paper_capital": None, "risk_percent": 0.5,
        "max_daily_loss_percent": 2.0, "max_exposure_percent": 50.0,
        "max_open_positions": 3, "max_trades_per_day": 5,
        "auto_paper_enabled": False, "kill_switch_enabled": False,
        "ai_watchlist_monitor_enabled": False, "ai_watchlist_provider": "upstox",
        "ai_watchlist_interval": "15min", "ai_watchlist_min_score": 70,
    }
    merged = {**current, **data}
    if merged["paper_capital"] in (None, ""):
        capital = None
    else:
        capital = Decimal(str(merged["paper_capital"]))
        if not capital.is_finite() or capital <= 0 or capital > Decimal("1000000000000"):
            raise ValueError("paper_capital must be a finite amount greater than zero.")
    for key, upper in (("risk_percent", 2), ("max_daily_loss_percent", 20), ("max_exposure_percent", 100)):
        value = Decimal(str(merged[key]))
        if not value.is_finite() or value <= 0 or value > upper:
            raise ValueError(f"{key} must be greater than zero and no more than {upper}.")
        merged[key] = value
    for key, lower, upper in (("max_open_positions", 1, 20), ("max_trades_per_day", 1, 50)):
        raw = merged[key]
        if isinstance(raw, bool) or int(raw) != float(raw) or not lower <= int(raw) <= upper:
            raise ValueError(f"{key} must be a whole number between {lower} and {upper}.")
        merged[key] = int(raw)
    for key in ("auto_paper_enabled", "kill_switch_enabled", "ai_watchlist_monitor_enabled"):
        if not isinstance(merged[key], bool):
            raise ValueError(f"{key} must be true or false.")
    if merged["ai_watchlist_provider"] not in ("upstox", "yahoo"):
        raise ValueError("ai_watchlist_provider must be upstox or yahoo.")
    if merged["ai_watchlist_interval"] not in ("5min", "15min", "30min", "1h", "4h", "1day"):
        raise ValueError("Unsupported AI watchlist interval.")
    monitor_score = merged["ai_watchlist_min_score"]
    if isinstance(monitor_score, bool) or int(monitor_score) != float(monitor_score) or not 50 <= int(monitor_score) <= 95:
        raise ValueError("ai_watchlist_min_score must be a whole number between 50 and 95.")
    if merged["auto_paper_enabled"] and capital is None:
        raise ValueError("Set paper_capital before enabling automatic paper entries.")
    return {
        "paper_capital": capital,
        "risk_percent": merged["risk_percent"],
        "max_daily_loss_percent": merged["max_daily_loss_percent"],
        "max_exposure_percent": merged["max_exposure_percent"],
        "max_open_positions": merged["max_open_positions"],
        "max_trades_per_day": merged["max_trades_per_day"],
        "auto_paper_enabled": merged["auto_paper_enabled"],
        "kill_switch_enabled": merged["kill_switch_enabled"],
        "ai_watchlist_monitor_enabled": merged["ai_watchlist_monitor_enabled"],
        "ai_watchlist_provider": merged["ai_watchlist_provider"],
        "ai_watchlist_interval": merged["ai_watchlist_interval"],
        "ai_watchlist_min_score": int(monitor_score),
    }


def run_paper_cycle(user, scan, min_score=70):
    """Mark existing paper positions and optionally open risk-sized equity paper positions."""
    today = timezone.localdate()
    settings, _ = AgentRiskSettings.objects.get_or_create(user=user)
    closed = []
    opened = []
    skipped = []

    with transaction.atomic():
        settings = AgentRiskSettings.objects.select_for_update().get(pk=settings.pk)
        now = timezone.now()
        freshness_minutes = {"5min": 15, "15min": 35, "30min": 65, "1h": 130, "4h": 500, "1day": 2880}
        scan_interval = str(scan.get("equities", {}).get("interval") or "15min")
        max_age = freshness_minutes.get(scan_interval, 35)
        marks = {}
        for row in scan.get("equities", {}).get("results", []):
            timestamp = parse_datetime(str(row.get("last_candle_time") or ""))
            if timestamp is None:
                continue
            if timezone.is_naive(timestamp):
                timestamp = timezone.make_aware(timestamp, timezone.get_current_timezone())
            age_minutes = (now - timestamp).total_seconds() / 60
            if age_minutes < -2 or age_minutes > max_age:
                continue
            if row.get("last_price") is not None:
                marks[row["symbol"]] = row
        open_positions = list(PaperPosition.objects.select_for_update().filter(user=user, status="OPEN"))
        for position in open_positions:
            mark = marks.get(position.symbol)
            if not mark:
                continue
            try:
                price = Decimal(str(mark["last_price"]))
                if not price.is_finite() or price <= 0:
                    continue
            except (InvalidOperation, TypeError, ValueError):
                continue
            position.current_price = price
            direction = 1 if position.side == "LONG" else -1
            stop_hit = price <= position.stop_loss if direction == 1 else price >= position.stop_loss
            target_hit = price >= position.target_price if direction == 1 else price <= position.target_price
            if stop_hit or target_hit:
                position.status = "CLOSED"
                position.close_reason = "STOP_LOSS" if stop_hit else "TARGET"
                position.realized_pnl = ((price - position.entry_price) * position.quantity * direction).quantize(Decimal("0.01"))
                position.closed_at = timezone.now()
                closed.append(position.symbol)
            position.save(update_fields=["current_price", "status", "close_reason", "realized_pnl", "closed_at", "updated_at"])

        if not settings.auto_paper_enabled or settings.kill_switch_enabled:
            return {
                "mode": "PAPER_ONLY",
                "enabled": settings.auto_paper_enabled,
                "kill_switch": settings.kill_switch_enabled,
                "opened": [], "closed": closed, "skipped": ["Automatic paper execution is disabled or the kill switch is active."],
                "options_execution": "REVIEW_ONLY",
            }
        if settings.paper_capital is None:
            return {
                "mode": "PAPER_ONLY", "enabled": True, "kill_switch": False,
                "opened": [], "closed": closed,
                "skipped": ["Set paper_capital before enabling automatic paper execution."],
                "options_execution": "REVIEW_ONLY",
            }

        capital = float(settings.paper_capital)
        daily_loss_cap = capital * float(settings.max_daily_loss_percent) / 100
        exposure_cap = capital * float(settings.max_exposure_percent) / 100
        daily_realized = PaperPosition.objects.filter(
            user=user, status="CLOSED", closed_at__date=today
        ).aggregate(total=Sum("realized_pnl"))["total"] or Decimal("0")
        trades_today = PaperPosition.objects.filter(user=user, opened_at__date=today).count()
        current_open = list(PaperPosition.objects.filter(user=user, status="OPEN"))
        daily_unrealized = sum(
            (float(p.current_price) - float(p.entry_price)) * p.quantity * (1 if p.side == "LONG" else -1)
            for p in current_open
        )
        daily_pnl = float(daily_realized) + daily_unrealized
        reserved_risk = sum(float(p.risk_amount) for p in current_open)
        daily_risk_used = max(0.0, -daily_pnl) + reserved_risk
        exposure = sum(float(p.entry_price) * p.quantity for p in current_open)
        active_symbols = {p.symbol for p in current_open}
        rows = sorted(
            scan.get("equities", {}).get("results", []),
            key=lambda row: float(row.get("score") or 0),
            reverse=True,
        )
        for row in rows:
            if len(opened) + len(current_open) >= settings.max_open_positions:
                skipped.append(f"{row.get('symbol', 'Unknown')}: maximum open positions reached.")
                break
            if trades_today >= settings.max_trades_per_day:
                skipped.append("Maximum trades per day reached.")
                break
            symbol = str(row.get("symbol") or "").upper().strip()
            bias = str(row.get("bias") or "").lower()
            score = float(row.get("score") or 0)
            if not symbol or bias not in ("bullish", "bearish") or score < float(min_score):
                continue
            if symbol in active_symbols:
                skipped.append(f"{symbol}: position already open.")
                continue
            interval = str(scan.get("equities", {}).get("interval") or "15min")
            timestamp = parse_datetime(str(row.get("last_candle_time") or ""))
            if timestamp is None:
                skipped.append(f"{symbol}: provider candle timestamp missing; stale data cannot open a paper position.")
                continue
            if timezone.is_naive(timestamp):
                timestamp = timezone.make_aware(timestamp, timezone.get_current_timezone())
            age_minutes = (timezone.now() - timestamp).total_seconds() / 60
            if age_minutes < -2 or age_minutes > freshness_minutes.get(interval, 35):
                skipped.append(f"{symbol}: provider candle is stale or future-dated.")
                continue
            key = "{}:{}:{}".format(today.isoformat(), interval, symbol)
            if PaperPosition.objects.filter(user=user, idempotency_key=key).exists():
                skipped.append(f"{symbol}: already evaluated for paper entry today.")
                continue
            try:
                entry = float(row["last_price"])
                atr = float(row["atr"])
                if not math.isfinite(entry) or not math.isfinite(atr) or entry <= 0 or atr <= 0:
                    raise ValueError()
            except (KeyError, TypeError, ValueError, OverflowError):
                skipped.append(f"{symbol}: no valid provider ATR/price; no paper entry.")
                continue
            side = "LONG" if bias == "bullish" else "SHORT"
            direction = 1 if side == "LONG" else -1
            stop = entry - direction * 1.5 * atr
            target = entry + direction * 3.0 * atr
            risk = calculate_position_risk(
                capital=capital,
                risk_percent=float(settings.risk_percent),
                entry=entry,
                stop_loss=stop,
                lot_size=1,
                daily_pnl=-daily_risk_used,
                max_daily_loss=daily_loss_cap,
                exposure=exposure,
                max_exposure=exposure_cap,
                side="BUY" if side == "LONG" else "SELL",
            )
            if risk["status"] != "WITHIN_CONFIGURED_LIMITS" or risk["quantity_units"] <= 0:
                skipped.append(f"{symbol}: risk gate blocked entry ({'; '.join(risk['warnings']) or 'zero quantity'}).")
                continue
            if daily_risk_used + float(risk["max_loss_at_stop"]) > daily_loss_cap:
                skipped.append(f"{symbol}: initial stop risk would exceed the remaining daily loss budget.")
                continue
            try:
                position = PaperPosition.objects.create(
                    user=user, provider=scan["provider"], symbol=symbol, side=side,
                    quantity=risk["quantity_units"], entry_price=Decimal(str(entry)),
                    current_price=Decimal(str(entry)), stop_loss=Decimal(str(round(stop, 4))),
                    target_price=Decimal(str(round(target, 4))), risk_amount=Decimal(str(risk["max_loss_at_stop"])),
                    idempotency_key=key, signal_score=Decimal(str(round(score, 2))),
                    signal_snapshot={"bias": bias, "score": score, "atr": atr, "interval": interval},
                )
                opened.append(position.symbol)
                active_symbols.add(symbol)
                current_open.append(position)
                exposure += entry * position.quantity
                reserved_risk += float(position.risk_amount)
                daily_risk_used += float(position.risk_amount)
                trades_today += 1
            except IntegrityError:
                skipped.append(f"{symbol}: duplicate signal prevented by idempotency constraint.")

    return {
        "mode": "PAPER_ONLY",
        "enabled": True,
        "kill_switch": False,
        "opened": opened,
        "closed": closed,
        "skipped": skipped[:30],
        "risk_limits": {
            "risk_percent": float(settings.risk_percent),
            "max_daily_loss_amount": round(daily_loss_cap, 2),
            "max_exposure_amount": round(exposure_cap, 2),
            "max_open_positions": settings.max_open_positions,
            "max_trades_per_day": settings.max_trades_per_day,
        },
        "options_execution": "REVIEW_ONLY: ranked option contracts are not automatically entered because scanner rank is not a directional options signal. A validated directional options signal and contract-specific risk sizing are required.",
        "orders_submitted": 0,
    }
