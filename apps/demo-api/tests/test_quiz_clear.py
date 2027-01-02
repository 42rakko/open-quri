"""クリアの判定のテスト（ゲーミフィケーションの計画書 G-1 の表）"""

from datetime import UTC, datetime, timedelta

import pytest

from src.application.quiz_clear import ClearState, clear_state
from src.application.quiz_selection import PastAnswer
from src.quiz_authoring.candidates import YesNo
from tests.quiz_authoring.factories import question

_QUESTION = question(1, correct_answer="yes")
# 日本時間の 2027-01-12 12:00
_NOON = datetime(2027, 1, 12, 3, tzinfo=UTC)


def _at(day: int, answer: YesNo | None, *, key: YesNo = "yes", hours: float = 0) -> PastAnswer:
    """_NOON から day 日後の回答。key は答えた時点の正解"""
    return PastAnswer(_QUESTION.question_id, answer, key, _NOON + timedelta(days=day, hours=hours))


@pytest.mark.parametrize(
    ("history", "day", "expected"),
    [
        pytest.param([], 0, "unseen", id="まだ出していない"),
        pytest.param([_at(0, "yes")], 0, "cleared", id="初見で正解"),
        pytest.param([_at(0, "no")], 0, "waiting", id="間違えた日は解き直せない"),
        pytest.param([_at(0, None)], 0, "waiting", id="スキップした日は解き直せない"),
        pytest.param([_at(0, "no")], 1, "missed", id="間違えた翌日から解き直せる"),
        pytest.param([_at(0, None)], 1, "missed", id="スキップした翌日から解き直せる"),
        pytest.param(
            [_at(0, "no"), _at(0, "yes", hours=1)], 0, "waiting", id="同じ日の正解ではクリアしない"
        ),
        pytest.param(
            [_at(0, "no"), _at(0, "yes", hours=1)], 1, "missed", id="同じ日に正解しても翌日に残る"
        ),
        pytest.param([_at(0, "no"), _at(1, "yes")], 1, "cleared", id="後の日の正解でクリア"),
        pytest.param([_at(0, "yes"), _at(1, "no")], 1, "waiting", id="クリア後の間違いで戻る"),
        pytest.param(
            [_at(0, "no"), _at(1, "yes"), _at(2, "no")], 3, "missed", id="最後の間違いから数え直す"
        ),
        pytest.param([_at(0, "yes", key="no")], 0, "revised", id="不正解だった問題の訂正"),
        pytest.param([_at(0, "no", key="no")], 0, "revised", id="正解だった問題の訂正"),
        pytest.param(
            [_at(0, "no", key="no"), _at(0, "yes", hours=1)],
            0,
            "cleared",
            id="訂正後はその日の正解",
        ),
        pytest.param(
            [_at(0, "no", key="no"), _at(0, "no", hours=1)], 0, "waiting", id="訂正後の間違いは翌日"
        ),
        pytest.param(
            [_at(0, "yes"), _at(1, "yes", key="no")], 1, "cleared", id="元に戻すと前の回答を使う"
        ),
    ],
)
def test_回答の記録と今の正解から状態を決める(
    history: list[PastAnswer], day: int, expected: ClearState
) -> None:
    now = _NOON + timedelta(days=day, hours=2)
    assert clear_state(_QUESTION, history, now) == expected


def test_日付は日本時間で区切る() -> None:
    # 日本時間の 23:59 に間違えた。UTC ではどちらも 1/12
    missed = PastAnswer(
        _QUESTION.question_id, "no", "yes", datetime(2027, 1, 12, 14, 59, tzinfo=UTC)
    )
    assert clear_state(_QUESTION, [missed], datetime(2027, 1, 12, 14, 59, 59, tzinfo=UTC)) == (
        "waiting"
    )
    assert clear_state(_QUESTION, [missed], datetime(2027, 1, 12, 15, tzinfo=UTC)) == "missed"
