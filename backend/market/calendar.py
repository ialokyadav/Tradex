"""Official NSE cash-equity and equity-derivatives holiday calendar.

Entries are transcribed from NSE circulars for calendar year 2026.
Do not extrapolate holiday dates into years not published by the exchange.
"""
from datetime import date, datetime, time
from zoneinfo import ZoneInfo


NSE_HOLIDAYS = {
    2026: [
        {"date": "2026-01-26", "name": "Republic Day", "segments": ["EQUITY", "F&O"]},
        {"date": "2026-03-03", "name": "Holi", "segments": ["EQUITY", "F&O"]},
        {"date": "2026-03-26", "name": "Shri Ram Navami", "segments": ["EQUITY", "F&O"]},
        {"date": "2026-03-31", "name": "Shri Mahavir Jayanti", "segments": ["EQUITY", "F&O"]},
        {"date": "2026-04-03", "name": "Good Friday", "segments": ["EQUITY", "F&O"]},
        {"date": "2026-04-14", "name": "Dr. Baba Saheb Ambedkar Jayanti", "segments": ["EQUITY", "F&O"]},
        {"date": "2026-05-01", "name": "Maharashtra Day", "segments": ["EQUITY", "F&O"]},
        {"date": "2026-05-28", "name": "Bakri Id", "segments": ["EQUITY", "F&O"]},
        {"date": "2026-06-26", "name": "Muharram", "segments": ["EQUITY", "F&O"]},
        {"date": "2026-09-14", "name": "Ganesh Chaturthi", "segments": ["EQUITY", "F&O"]},
        {"date": "2026-10-02", "name": "Mahatma Gandhi Jayanti", "segments": ["EQUITY", "F&O"]},
        {"date": "2026-10-20", "name": "Dussehra", "segments": ["EQUITY", "F&O"]},
        {"date": "2026-11-10", "name": "Diwali-Balipratipada", "segments": ["EQUITY", "F&O"]},
        {"date": "2026-11-24", "name": "Prakash Gurpurb Sri Guru Nanak Dev", "segments": ["EQUITY", "F&O"]},
        {"date": "2026-12-25", "name": "Christmas", "segments": ["EQUITY", "F&O"]},
    ]
}

SPECIAL_SESSIONS = {
    2026: [
        {
            "date": "2026-11-08",
            "name": "Diwali Laxmi Pujan – Muhurat Trading",
            "segments": ["EQUITY", "F&O"],
            "status": "SPECIAL_SESSION",
            "timings": None,
            "note": "NSE announced a Muhurat Trading session; timings must be taken from the separate exchange timing circular.",
        }
    ]
}


def market_calendar(year=None, today=None):
    today = today or date.today()
    year = int(year or today.year)
    if year not in NSE_HOLIDAYS:
        return {
            "year": year,
            "status": "NOT_PUBLISHED_IN_THIS_DATASET",
            "available_years": sorted(NSE_HOLIDAYS),
            "holidays": [],
            "special_sessions": [],
            "detail": "TradeX does not invent future exchange holidays. Load the official NSE circular for this year before using a calendar.",
        }

    holidays = []
    for item in NSE_HOLIDAYS[year]:
        parsed = date.fromisoformat(item["date"])
        holidays.append({
            **item,
            "weekday": parsed.strftime("%A"),
            "status": "PAST" if parsed < today else "UPCOMING" if parsed > today else "TODAY",
        })

    special = []
    for item in SPECIAL_SESSIONS.get(year, []):
        parsed = date.fromisoformat(item["date"])
        special.append({
            **item,
            "weekday": parsed.strftime("%A"),
            "status": item["status"],
        })

    return {
        "year": year,
        "status": "AVAILABLE",
        "timezone": "Asia/Kolkata",
        "market_hours": {"regular_session": "09:15-15:30", "timezone": "Asia/Kolkata"},
        "holidays": holidays,
        "special_sessions": special,
        "source": {
            "exchange": "National Stock Exchange of India",
            "equity_circular": "NSE/CMTR/71775 dated 2025-12-12",
            "fo_circular": "NSE/FAOP/71777 dated 2025-12-12",
            "url": "https://www.nseindia.com/resources/exchange-communication-holidays",
        },
        "disclaimer": "Exchange may revise holidays, announce additional closures or publish special-session timings separately. Verify with the latest NSE circular before planning trades.",
    }


def nse_session_status(moment=None, year=None):
    """Calendar-based session estimate; not a live exchange status feed."""
    moment = moment or datetime.now(ZoneInfo("Asia/Kolkata"))
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=ZoneInfo("Asia/Kolkata"))
    local = moment.astimezone(ZoneInfo("Asia/Kolkata"))
    calendar = market_calendar(year or local.year, local.date())
    if calendar["status"] != "AVAILABLE":
        return {
            "status": "CALENDAR_UNAVAILABLE",
            "date": local.date().isoformat(),
            "calendar_status": calendar["status"],
            "detail": calendar["detail"],
        }

    today = local.date().isoformat()
    holiday = next((item for item in calendar["holidays"] if item["date"] == today), None)
    special = next((item for item in calendar["special_sessions"] if item["date"] == today), None)
    if special:
        session = "SPECIAL_SESSION"
    elif holiday or local.weekday() >= 5:
        session = "CLOSED"
    else:
        now_time = local.time().replace(tzinfo=None)
        session = "OPEN" if time(9, 15) <= now_time <= time(15, 30) else "PRE_OPEN" if now_time < time(9, 15) else "CLOSED"

    return {
        "date": today,
        "time": local.isoformat(),
        "timezone": "Asia/Kolkata",
        "status": session,
        "holiday": holiday,
        "special_session": special,
        "hours": "09:15-15:30",
        "source": calendar["source"],
        "note": "Estimated from the published calendar and local clock; this is not an exchange-supplied live market-status API.",
    }
