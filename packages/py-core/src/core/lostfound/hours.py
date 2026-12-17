""" "Open now" or the next opening time, from a counter's weekly hours in IST (section 5.4).

Hours look like {"mon": [["06:00", "22:00"]], ...}, intervals in order, "24:00" for midnight.
"""

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")
DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")


def _clock(hhmm: str) -> str:
    hour, minute = map(int, hhmm.split(":"))
    suffix = "am" if hour % 24 < 12 else "pm"
    hour = hour % 12 or 12
    return f"{hour}:{minute:02d} {suffix}" if minute else f"{hour} {suffix}"


def open_status(hours: dict[str, list[list[str]]], now: datetime) -> str:
    """ "Open now", "Opens at 9 am", "Opens tomorrow at 6 am" or "Opens Mon at 6 am".
    apps/web/src/lib/strings/hi.ts translates these words: change both together."""
    now = now.astimezone(IST)
    time_now = now.strftime("%H:%M")
    for offset in range(8):  # today, the next six days, and today next week
        day = now + timedelta(days=offset)
        for start, end in hours.get(DAYS[day.weekday()], []):
            if offset == 0 and start <= time_now < end:
                return "Open now"
            if offset > 0 or time_now < start:
                when = ("", " tomorrow")[offset] if offset < 2 else f" {day:%a}"
                return f"Opens{when} at {_clock(start)}"
    return "Hours not listed"
