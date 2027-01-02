"""解き直しの回答と獲得の記録の保存のテスト"""

import asyncio
import sqlite3
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID, uuid4

import pytest

from src.application.experience import Awards, CourseRecord, EarnedExperience
from src.application.quiz_review import QuizReview, SavedReview
from src.application.quiz_selection import PastAnswer
from src.application.quiz_session import QuizSession, SessionAnswer
from src.infrastructure.locked_connection import LockedConnection
from src.infrastructure.quiz_db import init_quiz_db
from src.infrastructure.repositories.quiz_review_repository import SqliteQuizReviewRepository
from src.infrastructure.repositories.quiz_session_repository import SqliteQuizSessionRepository
from tests.quiz_authoring.factories import question, question_set
from tests.quiz_records import no_awards

_START = datetime(2027, 1, 12, 3, tzinfo=UTC)
_FIRST, _SECOND = question(1, "a"), question(2, "b")
_NO_RECORD = CourseRecord(answers={}, awarded_questions=frozenset(), completed_lectures=frozenset())


@pytest.fixture
def db(tmp_path: Path) -> Iterator[LockedConnection]:
    conn = init_quiz_db(tmp_path / "quiz.sqlite")
    yield LockedConnection(conn)
    conn.close()


@pytest.fixture
def sessions(db: LockedConnection) -> SqliteQuizSessionRepository:
    return SqliteQuizSessionRepository(db)


@pytest.fixture
def reviews(db: LockedConnection) -> SqliteQuizReviewRepository:
    return SqliteQuizReviewRepository(db)


def _session(*, days: int = 0, course_slug: str = "ai") -> QuizSession:
    """_FIRST を間違え、_SECOND に正解した記録"""
    return QuizSession(
        session_id=uuid4(),
        course_slug=course_slug,
        lecture_slug="lec-01",
        submission_id=None,
        created_at=_START + timedelta(days=days),
        topics=question_set().topics,
        answers=(SessionAnswer(_FIRST, "no", 1000), SessionAnswer(_SECOND, "yes", 1000)),
    )


def _review(
    *, days: int = 1, lecture_slug: str = "lec-01", submission_id: UUID | None = None
) -> QuizReview:
    return QuizReview(
        submission_id=submission_id or uuid4(),
        course_slug="ai",
        lecture_slug=lecture_slug,
        question=_FIRST,
        answer="yes",
        answered_at=_START + timedelta(days=days),
    )


def _awards(*question_ids: UUID, completed: tuple[str, ...] = ()) -> Awards:
    return Awards("lec-01", question_ids, completed)


async def test_獲得を判定するときは保存する前のコースの記録を渡す(
    sessions: SqliteQuizSessionRepository, reviews: SqliteQuizReviewRepository
) -> None:
    given: list[CourseRecord] = []

    def judge(record: CourseRecord) -> Awards:
        given.append(record)
        return _awards(_SECOND.question_id, completed=("lec-02",))

    session = _session()
    await sessions.save(_session(course_slug="other"), no_awards)
    await sessions.save(session, judge)
    await reviews.save(_review(), lambda record: given.append(record) or _awards())
    assert given == [
        _NO_RECORD,
        CourseRecord(
            answers={"lec-01": session.past_answers},
            awarded_questions=frozenset({("lec-01", _SECOND.question_id)}),
            completed_lectures=frozenset({"lec-02"}),
        ),
    ]


async def test_解き直しの回答も過去の回答に古い順で入る(
    sessions: SqliteQuizSessionRepository, reviews: SqliteQuizReviewRepository
) -> None:
    first, last = _session(), _session(days=2)
    await sessions.save(first, no_awards)
    await sessions.save(last, no_awards)
    await reviews.save(_review(days=1), no_awards)
    expected = (
        *first.past_answers,
        PastAnswer(_FIRST.question_id, "yes", "yes", _START + timedelta(days=1)),
        *last.past_answers,
    )
    assert await sessions.list_past_answers("ai", "lec-01") == expected
    assert (await reviews.load_course_record("ai")).answers == {"lec-01": expected}
    # 受けた記録には入らない
    assert await sessions.list_for_lecture("ai", "lec-01") == (last, first)


async def test_得た経験値を提出ごととコースの合計で返す(
    sessions: SqliteQuizSessionRepository, reviews: SqliteQuizReviewRepository
) -> None:
    session, later = _session(), _session(days=2)
    await sessions.save(session, lambda _: _awards(_SECOND.question_id))
    saved = await reviews.save(
        _review(), lambda _: _awards(_FIRST.question_id, completed=("lec-01",))
    )
    await sessions.save(later, no_awards)
    assert saved.earned == EarnedExperience(question_points=10, completion_points=60)
    assert await sessions.find_earned(session.session_id) == EarnedExperience(10, 0)
    assert await sessions.find_earned(later.session_id) == EarnedExperience(0, 0)
    assert await reviews.total_points("ai") == 80
    assert await reviews.total_points("other") == 0


async def test_獲得の記録に失敗したら回答も残さない(
    sessions: SqliteQuizSessionRepository, reviews: SqliteQuizReviewRepository
) -> None:
    def twice(_record: CourseRecord) -> Awards:
        return _awards(_FIRST.question_id, _FIRST.question_id)

    with pytest.raises(sqlite3.IntegrityError):
        await sessions.save(_session(), twice)
    with pytest.raises(sqlite3.IntegrityError):
        await reviews.save(_review(), twice)
    assert await reviews.load_course_record("ai") == _NO_RECORD
    assert await reviews.total_points("ai") == 0


async def test_同時に保存しても前の保存を含めた記録で判定する(
    reviews: SqliteQuizReviewRepository,
) -> None:
    class AlreadyAnsweredError(Exception):
        pass

    def once(record: CourseRecord) -> Awards:
        if record.answers:
            raise AlreadyAnsweredError
        return _awards(_FIRST.question_id)

    results = await asyncio.gather(
        *(reviews.save(_review(), once) for _ in range(5)), return_exceptions=True
    )
    assert sorted(type(r).__name__ for r in results) == [
        *["AlreadyAnsweredError"] * 4,
        "SavedReview",
    ]
    assert await reviews.total_points("ai") == 10


async def test_同じ提出を同時に送っても1つだけ保存し同じ結果を返す(
    reviews: SqliteQuizReviewRepository,
) -> None:
    review = _review(submission_id=uuid4())
    first, *others = await asyncio.gather(
        *(reviews.save(review, lambda _: _awards(_FIRST.question_id)) for _ in range(5))
    )
    assert first == SavedReview(review, EarnedExperience(10, 0))
    assert others == [first] * 4
    assert await reviews.find_submission("ai", "lec-01", review.submission_id) == first
    assert len(await reviews.list_activity_times()) == 1


async def test_解き直しの提出の識別子は講義ごとに見分ける(
    reviews: SqliteQuizReviewRepository,
) -> None:
    submission_id = uuid4()
    await reviews.save(_review(submission_id=submission_id), no_awards)
    assert await reviews.find_submission("ai", "lec-02", submission_id) is None
    await reviews.save(_review(submission_id=submission_id, lecture_slug="lec-02"), no_awards)
    assert len(await reviews.list_activity_times()) == 2


async def test_取り組んだ日時はすべてのコースの提出と解き直しを返す(
    sessions: SqliteQuizSessionRepository, reviews: SqliteQuizReviewRepository
) -> None:
    await sessions.save(_session(course_slug="other"), no_awards)
    await reviews.save(_review(days=7), no_awards)
    assert sorted(await reviews.list_activity_times()) == [_START, _START + timedelta(days=7)]
