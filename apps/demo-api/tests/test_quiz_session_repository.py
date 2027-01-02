"""受けた記録の保存と読み出しのテスト"""

import dataclasses
import sqlite3
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID, uuid4

import pytest

from src.application.quiz_selection import PastAnswer
from src.application.quiz_session import QuizSession, SessionAnswer
from src.infrastructure.locked_connection import LockedConnection
from src.infrastructure.quiz_db import init_quiz_db
from src.infrastructure.repositories.quiz_session_repository import SqliteQuizSessionRepository
from tests.quiz_authoring.factories import question, question_set
from tests.quiz_records import no_awards

_START = datetime(2027, 1, 1, 3, 4, 5, 678901, tzinfo=UTC)
_LECTURE = question_set(question(1, "a"), question(2, "c", "no"), question(3, "b"))


def _session(
    *, lecture_slug: str = "lec-01", hours: int = 0, submission_id: UUID | None = None
) -> QuizSession:
    answers = ("yes", "yes", None)
    return QuizSession(
        session_id=uuid4(),
        course_slug="ai",
        lecture_slug=lecture_slug,
        submission_id=submission_id,
        created_at=_START + timedelta(hours=hours),
        topics=_LECTURE.topics,
        answers=tuple(
            SessionAnswer(question=q, answer=answer, elapsed_ms=1000 * i)
            for i, (q, answer) in enumerate(zip(_LECTURE.questions, answers, strict=True))
        ),
    )


@pytest.fixture
def quiz_conn(tmp_path: Path) -> Iterator[sqlite3.Connection]:
    conn = init_quiz_db(tmp_path / "quiz.sqlite")
    yield conn
    conn.close()


@pytest.fixture
def repository(quiz_conn: sqlite3.Connection) -> SqliteQuizSessionRepository:
    return SqliteQuizSessionRepository(LockedConnection(quiz_conn))


async def test_保存した記録を問題の中身ごと読み出せる(
    repository: SqliteQuizSessionRepository,
) -> None:
    session = _session()
    await repository.save(session, no_awards)
    assert await repository.find(session.session_id) == session


async def test_ない記録はNoneになる(repository: SqliteQuizSessionRepository) -> None:
    assert await repository.find(uuid4()) is None


async def test_講義の記録だけを新しい順に返す(repository: SqliteQuizSessionRepository) -> None:
    middle, newest, oldest = _session(hours=1), _session(hours=2), _session(hours=0)
    for session in (middle, newest, oldest, _session(lecture_slug="lec-02")):
        await repository.save(session, no_awards)
    assert await repository.list_for_lecture("ai", "lec-01") == (newest, middle, oldest)


async def test_講義の過去の回答を古い順に返す(repository: SqliteQuizSessionRepository) -> None:
    newer, older = _session(hours=1), _session(hours=0)
    for session in (newer, older, _session(lecture_slug="lec-02")):
        await repository.save(session, no_awards)
    answers = await repository.list_past_answers("ai", "lec-01")
    assert answers == tuple(
        PastAnswer(a.question.question_id, a.answer, a.question.correct_answer, session.created_at)
        for session in (older, newer)
        for a in session.answers
    )


async def test_同じ提出の2回目は保存せず最初の記録を返す(
    repository: SqliteQuizSessionRepository,
) -> None:
    submission_id = uuid4()
    first = _session(submission_id=submission_id)
    assert await repository.save(first, no_awards) == first
    assert await repository.save(_session(hours=1, submission_id=submission_id), no_awards) == first
    assert await repository.list_for_lecture("ai", "lec-01") == (first,)


async def test_提出の識別子は講義ごとに見分ける(repository: SqliteQuizSessionRepository) -> None:
    submission_id = uuid4()
    first = _session(submission_id=submission_id)
    other = _session(submission_id=submission_id, lecture_slug="lec-02")
    await repository.save(first, no_awards)
    assert await repository.save(other, no_awards) == other
    assert await repository.find_submission("ai", "lec-01", submission_id) == first
    assert await repository.find_submission("ai", "lec-03", submission_id) is None


async def test_途中で保存に失敗したら何も残さない(
    repository: SqliteQuizSessionRepository,
) -> None:
    session = _session()
    broken = dataclasses.replace(session, answers=(*session.answers, session.answers[0]))
    with pytest.raises(sqlite3.IntegrityError):
        await repository.save(broken, no_awards)
    assert await repository.list_for_lecture("ai", "lec-01") == ()


async def test_開き直しても記録が残る(tmp_path: Path) -> None:
    path = tmp_path / "data" / "quiz.sqlite"
    session = _session()
    conn = init_quiz_db(path)
    await SqliteQuizSessionRepository(LockedConnection(conn)).save(session, no_awards)
    conn.close()
    reopened = init_quiz_db(path)
    assert (
        await SqliteQuizSessionRepository(LockedConnection(reopened)).find(session.session_id)
        == session
    )
    reopened.close()
