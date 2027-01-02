"""経験値・レベル・制覇の条件・獲得の判定のテスト"""

from datetime import UTC, datetime, timedelta

import pytest

from src.application.experience import (
    Awards,
    CourseRecord,
    Level,
    is_completed,
    judge_awards,
    level_of,
)
from src.application.quiz_selection import PastAnswer
from src.quiz_authoring.questions import Question, QuestionSet
from tests.quiz_authoring.factories import question, question_set


@pytest.mark.parametrize(
    ("points", "expected"),
    [
        (0, Level(1, 200)),
        (190, Level(1, 10)),
        (200, Level(2, 200)),
        (900, Level(5, 100)),
        (1800, Level(10, 200)),
    ],
)
def test_200ごとにレベルが上がる(points: int, expected: Level) -> None:
    assert level_of(points) == expected


def _lecture(per_topic: int, *extra: Question) -> QuestionSet:
    questions = [
        question(first + i, slug, "yes" if i % 2 else "no")
        for first, slug in ((1, "a"), (101, "b"), (201, "c"))
        for i in range(per_topic)
    ]
    return question_set(*questions, *extra)


def _is_completed(lecture: QuestionSet, a: int, b: int, c: int) -> bool:
    """トピック a・b・c で、先頭からその数だけクリアしたとき"""
    cleared = {
        q.question_id
        for slug, count in (("a", a), ("b", b), ("c", c))
        for q in [q for q in lecture.active_questions if q.topic_slug == slug][:count]
    }
    return is_completed(lecture, cleared)


@pytest.mark.parametrize(
    ("per_topic", "cleared", "expected"),
    [
        pytest.param(4, (4, 3, 3), True, id="12問中10問"),
        pytest.param(4, (3, 3, 3), False, id="12問中9問"),
        pytest.param(5, (5, 5, 2), False, id="8割でも半分に届かないトピックがある"),
        pytest.param(10, (10, 9, 5), True, id="ちょうど8割でちょうど半分"),
        pytest.param(10, (10, 10, 4), False, id="ちょうど8割で半分未満"),
    ],
)
def test_8割以上とどのトピックも半分以上で制覇になる(
    per_topic: int, cleared: tuple[int, int, int], expected: bool
) -> None:
    assert _is_completed(_lecture(per_topic), *cleared) is expected


def test_出題中でない問題は制覇の条件に数えない() -> None:
    retired = [question(300 + i, "a", state="retired") for i in range(10)]
    assert _is_completed(_lecture(4, *retired), 4, 3, 3)


_NOW = datetime(2027, 1, 12, 3, tzinfo=UTC)
_NEVER = CourseRecord(answers={}, awarded_questions=frozenset(), completed_lectures=frozenset())


def _answer(q: Question, *, correct: bool = True, days_ago: int = 0) -> PastAnswer:
    wrong = "no" if q.correct_answer == "yes" else "yes"
    return PastAnswer(
        q.question_id,
        q.correct_answer if correct else wrong,
        q.correct_answer,
        _NOW - timedelta(days=days_ago),
    )


class TestJudgeAwards:
    def test_答えてクリアした問題だけを獲得にする(self) -> None:
        lecture = _lecture(4)
        right, wrong, *_ = lecture.questions
        answers = [_answer(right), _answer(wrong, correct=False)]
        assert judge_awards({"lec-01": lecture}, _NEVER, "lec-01", answers) == Awards(
            lecture_slug="lec-01", question_ids=(right.question_id,), completed_lectures=()
        )

    def test_獲得した問題を再びクリアしても増えない(self) -> None:
        lecture = _lecture(4)
        first = lecture.questions[0]
        record = CourseRecord(
            answers={
                "lec-01": (_answer(first, days_ago=2), _answer(first, correct=False, days_ago=1))
            },
            awarded_questions=frozenset({("lec-01", first.question_id)}),
            completed_lectures=frozenset(),
        )
        awards = judge_awards({"lec-01": lecture}, record, "lec-01", [_answer(first)])
        assert awards.question_ids == ()

    def test_間違えた日と同じ日の正解は獲得にならない(self) -> None:
        lecture = _lecture(4)
        first = lecture.questions[0]
        record = CourseRecord(
            answers={"lec-01": (_answer(first, correct=False),)},
            awarded_questions=frozenset(),
            completed_lectures=frozenset(),
        )
        awards = judge_awards({"lec-01": lecture}, record, "lec-01", [_answer(first)])
        assert awards.question_ids == ()

    def test_前の回答と合わせて条件を満たせば制覇になる(self) -> None:
        lecture = _lecture(4)
        *earlier, last = lecture.questions[:10]
        record = CourseRecord(
            answers={"lec-01": tuple(_answer(q, days_ago=1) for q in earlier)},
            awarded_questions=frozenset(("lec-01", q.question_id) for q in earlier),
            completed_lectures=frozenset(),
        )
        assert judge_awards({"lec-01": lecture}, _NEVER, "lec-01", [_answer(last)]) == Awards(
            "lec-01", (last.question_id,), ()
        )
        assert judge_awards({"lec-01": lecture}, record, "lec-01", [_answer(last)]) == Awards(
            "lec-01", (last.question_id,), ("lec-01",)
        )

    def test_答えた講義のほかに条件を満たしている講義も制覇になる(self) -> None:
        answered, other = _lecture(4), _lecture(4)
        record = CourseRecord(
            answers={"lec-02": tuple(_answer(q, days_ago=1) for q in other.questions)},
            awarded_questions=frozenset(),
            completed_lectures=frozenset(),
        )
        awards = judge_awards(
            {"lec-01": answered, "lec-02": other},
            record,
            "lec-01",
            [_answer(answered.questions[0])],
        )
        # 経験値の対象は今回答えた問題だけで、ほかの講義の過去の正解にはさかのぼって付けない
        assert awards == Awards("lec-01", (answered.questions[0].question_id,), ("lec-02",))

    def test_制覇した講義は再び獲得しない(self) -> None:
        lecture = _lecture(4)
        record = CourseRecord(
            answers={}, awarded_questions=frozenset(), completed_lectures=frozenset({"lec-01"})
        )
        answers = [_answer(q) for q in lecture.questions]
        assert judge_awards({"lec-01": lecture}, record, "lec-01", answers).completed_lectures == ()

    def test_受けられない講義は制覇にしないが問題は獲得になる(self) -> None:
        lecture = _lecture(3)
        answers = [_answer(q) for q in lecture.questions]
        awards = judge_awards({"lec-01": lecture}, _NEVER, "lec-01", answers)
        assert (len(awards.question_ids), awards.completed_lectures) == (9, ())

    def test_クリアした問題を間違えて条件を割っていれば制覇にならない(self) -> None:
        lecture = _lecture(4)
        *cleared, last = lecture.questions[:10]
        record = CourseRecord(
            answers={"lec-01": tuple(_answer(q, days_ago=1) for q in cleared)},
            awarded_questions=frozenset(),
            completed_lectures=frozenset(),
        )
        answers = [_answer(cleared[0], correct=False), _answer(last)]
        awards = judge_awards({"lec-01": lecture}, record, "lec-01", answers)
        assert awards.completed_lectures == ()
