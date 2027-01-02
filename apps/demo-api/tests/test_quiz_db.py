"""quiz.sqlite の初期化と移行のテスト"""

import dataclasses
import sqlite3
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import pytest

from src.application.experience import Awards, EarnedExperience
from src.application.quiz_session import QuizSession, SessionAnswer
from src.infrastructure.locked_connection import LockedConnection
from src.infrastructure.quiz_db import init_quiz_db
from src.infrastructure.repositories.quiz_session_repository import SqliteQuizSessionRepository
from tests.quiz_authoring.factories import question, question_set
from tests.quiz_records import no_awards


def _session() -> QuizSession:
    return QuizSession(
        session_id=uuid4(),
        course_slug="ai",
        lecture_slug="lec-01",
        submission_id=None,
        created_at=datetime(2027, 1, 1, tzinfo=UTC),
        topics=question_set().topics,
        answers=(SessionAnswer(question=question(1), answer="yes", elapsed_ms=1000),),
    )


async def _create_db_with(path: Path, session: QuizSession) -> None:
    conn = init_quiz_db(path)
    await SqliteQuizSessionRepository(LockedConnection(conn)).save(session, no_awards)
    conn.close()


def _remove_submission_id(path: Path) -> None:
    """submission_id を足す前の形に戻す"""
    conn = sqlite3.connect(path)
    conn.executescript(
        """
        PRAGMA legacy_alter_table = ON;
        ALTER TABLE quiz_sessions RENAME TO current_sessions;
        CREATE TABLE quiz_sessions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            external_id TEXT NOT NULL UNIQUE,
            course_slug TEXT NOT NULL,
            lecture_slug TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        INSERT INTO quiz_sessions
            SELECT id, external_id, course_slug, lecture_slug, created_at FROM current_sessions;
        DROP TABLE current_sessions;
        PRAGMA user_version = 0;
        """
    )
    conn.close()


async def test_提出の識別子がない形のDBは記録を引き継いで再送も見分けられる(
    tmp_path: Path,
) -> None:
    path = tmp_path / "quiz.sqlite"
    old = _session()
    await _create_db_with(path, old)
    _remove_submission_id(path)

    # 2 回目の起動でも、移行し終えた DB をそのまま使える
    init_quiz_db(path).close()
    conn = init_quiz_db(path)
    repository = SqliteQuizSessionRepository(LockedConnection(conn))
    assert await repository.find(old.session_id) == old

    new = dataclasses.replace(old, session_id=uuid4(), submission_id=uuid4())
    await repository.save(new, no_awards)
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            """
            INSERT INTO quiz_sessions
                (external_id, course_slug, lecture_slug, submission_id, created_at)
            VALUES ('other', 'ai', 'lec-01', ?, '')
            """,
            (str(new.submission_id),),
        )
    conn.close()


async def test_形が合っていて版番号だけがないDBは記録を引き継ぐ(tmp_path: Path) -> None:
    path = tmp_path / "quiz.sqlite"
    session = _session()
    await _create_db_with(path, session)
    raw = sqlite3.connect(path)
    schema = raw.execute("SELECT sql FROM sqlite_master ORDER BY name").fetchall()
    raw.execute("PRAGMA user_version = 0")
    raw.close()

    conn = init_quiz_db(path)
    assert (
        await SqliteQuizSessionRepository(LockedConnection(conn)).find(session.session_id)
        == session
    )
    assert conn.execute("PRAGMA user_version").fetchone()[0] == 1
    after = conn.execute("SELECT sql FROM sqlite_master ORDER BY name").fetchall()
    assert [tuple(row) for row in after] == schema
    conn.close()


async def test_知らない新しい版のDBは記録を残したまま起動時に失敗する(tmp_path: Path) -> None:
    path = tmp_path / "quiz.sqlite"
    await _create_db_with(path, _session())
    raw = sqlite3.connect(path)
    raw.execute("PRAGMA user_version = 99")
    raw.close()

    with pytest.raises(RuntimeError, match="quiz.sqlite") as error:
        init_quiz_db(path)

    assert str(path) in str(error.value)
    raw = sqlite3.connect(path)
    assert raw.execute("SELECT count(*) FROM quiz_sessions").fetchone() == (1,)
    assert raw.execute("PRAGMA user_version").fetchone() == (99,)
    raw.close()


async def test_解き直しの表がない形のDBは記録を引き継いで獲得も保存できる(tmp_path: Path) -> None:
    path = tmp_path / "quiz.sqlite"
    old = _session()
    await _create_db_with(path, old)
    with closing(sqlite3.connect(path)) as conn:
        conn.executescript(
            """
            DROP TABLE quiz_question_awards;
            DROP TABLE quiz_completion_awards;
            DROP TABLE quiz_reviews;
            """
        )

    with closing(init_quiz_db(path)) as conn:
        repository = SqliteQuizSessionRepository(LockedConnection(conn))
        new = dataclasses.replace(old, session_id=uuid4())
        await repository.save(new, lambda _: Awards("lec-01", (), ("lec-01",)))
        assert await repository.list_for_lecture("ai", "lec-01") == (new, old)
        # この機能を入れる前の提出には、さかのぼって付けない
        assert await repository.find_earned(old.session_id) == EarnedExperience(0, 0)
        assert await repository.find_earned(new.session_id) == EarnedExperience(0, 60)
