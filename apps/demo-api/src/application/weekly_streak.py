"""週の連続記録。理解度チェックか解き直しに取り組んだ週が、何週続いているか"""

from collections.abc import Iterable
from datetime import date, datetime, timedelta

from src.application.japan_time import japan_date

_WEEK = timedelta(weeks=1)


def weekly_streak(activities: Iterable[datetime], now: datetime) -> int:
    """取り組んだ日時から求める。今週まだ取り組んでいなくても、先週までの連続は途切れない"""
    active_weeks = {_monday_of(moment) for moment in activities}
    week = _monday_of(now)
    if week not in active_weeks:
        week -= _WEEK
    count = 0
    while week in active_weeks:
        count += 1
        week -= _WEEK
    return count


def _monday_of(moment: datetime) -> date:
    day = japan_date(moment)
    return day - timedelta(days=day.weekday())
