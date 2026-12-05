from datetime import datetime

from app.core.time import IST
from app.live.login_reminder import SLOTS, slot_due


def test_login_reminder_slots_are_fixed_and_not_before_time():
    day = IST.localize(datetime(2026, 12, 7, 8, 44))
    assert slot_due(day, "08:45") is False
    day = IST.localize(datetime(2026, 12, 7, 8, 45))
    assert slot_due(day, "08:45") is True
    assert SLOTS == ("08:45", "09:10", "09:30")
