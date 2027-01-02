"""週の連続記録のテスト。週は日本時間の月曜に始まる"""

from datetime import UTC, datetime

import pytest

from src.application.weekly_streak import weekly_streak

# 2027-01-11 は月曜
_MONDAY = datetime(2027, 1, 11, 3, tzinfo=UTC)
_LAST_SUNDAY = datetime(2027, 1, 10, 3, tzinfo=UTC)
_TWO_WEEKS_AGO = datetime(2026, 12, 30, 3, tzinfo=UTC)


@pytest.mark.parametrize(
    ("activities", "expected"),
    [
        pytest.param([], 0, id="まだ何もしていない"),
        pytest.param([_MONDAY], 1, id="今週だけ"),
        pytest.param([_MONDAY, _MONDAY], 1, id="同じ週に何回しても1"),
        pytest.param([_LAST_SUNDAY, _MONDAY], 2, id="日曜と月曜は別の週"),
        pytest.param([_TWO_WEEKS_AGO, _LAST_SUNDAY], 2, id="今週がまだでも途切れない"),
        pytest.param([_TWO_WEEKS_AGO, _MONDAY], 1, id="1週あくと数え直す"),
        pytest.param([_TWO_WEEKS_AGO], 0, id="先週も何もしていなければ途切れる"),
    ],
)
def test_取り組んだ週の連続を数える(activities: list[datetime], expected: int) -> None:
    assert weekly_streak(activities, _MONDAY) == expected


def test_週の境目は日本時間の月曜0時() -> None:
    before = datetime(2027, 1, 10, 14, 59, tzinfo=UTC)
    after = datetime(2027, 1, 10, 15, tzinfo=UTC)
    assert weekly_streak([before, after], after) == 2
