from datetime import datetime

import pytest

from core.lostfound.hours import IST, open_status

WEEKDAYS = {d: [["06:00", "22:00"]] for d in ("mon", "tue", "wed", "thu", "fri")}
SPLIT = {"mon": [["09:00", "13:00"], ["14:30", "18:00"]], "tue": [["09:00", "18:00"]]}


def at(day: int, hhmm: str) -> datetime:
    """2026-12-14 is a Monday; day 0 is Monday."""
    return datetime(2026, 12, 14 + day, *map(int, hhmm.split(":")), tzinfo=IST)


@pytest.mark.parametrize(
    ("hours", "now", "expected"),
    [
        (WEEKDAYS, at(0, "06:00"), "Open now"),  # opening minute counts
        (WEEKDAYS, at(0, "21:59"), "Open now"),
        (WEEKDAYS, at(0, "05:59"), "Opens at 6 am"),
        (WEEKDAYS, at(0, "22:00"), "Opens tomorrow at 6 am"),  # closing minute doesn't
        (WEEKDAYS, at(4, "23:00"), "Opens Mon at 6 am"),  # Friday night, closed all weekend
        (SPLIT, at(0, "13:30"), "Opens at 2:30 pm"),  # lunch break
        (SPLIT, at(0, "18:30"), "Opens tomorrow at 9 am"),
        ({"mon": [["00:00", "24:00"]]}, at(0, "23:59"), "Open now"),
        ({"mon": [["12:00", "13:00"]]}, at(0, "14:00"), "Opens Mon at 12 pm"),  # a week ahead
        ({}, at(0, "10:00"), "Hours not listed"),
    ],
)
def test_open_status(hours, now, expected):
    assert open_status(hours, now) == expected


def test_open_status_uses_ist_whatever_the_server_clock():
    utc_now = datetime.fromisoformat("2026-12-14T00:45:00+00:00")  # 06:15 in IST
    assert open_status(WEEKDAYS, utc_now) == "Open now"
