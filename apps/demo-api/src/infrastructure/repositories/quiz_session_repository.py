"""QuizSessionRepository の SQLite 実装（単一ユーザー向け）"""

import sqlite3
from datetime import datetime
from typing import override
from uuid import UUID

from src.application.experience import AwardJudge, EarnedExperience
from src.application.quiz_selection import PastAnswer
from src.application.quiz_session import QuizSession, QuizSessionRepository, SessionAnswer
from src.infrastructure.locked_connection import LockedConnection
from src.infrastructure.quiz_records import (
    AwardSource,
    insert_awards,
    load_answers,
    load_course_record,
    load_earned,
    question_from_row,
    to_text,
)
from src.quiz_authoring.questions import QuestionTopic


class SqliteQuizSessionRepository(QuizSessionRepository):
    def __init__(self, db: LockedConnection):
        self._db = db

    @override
    async def save(self, session: QuizSession, judge: AwardJudge) -> QuizSession:
        return await self._db.run(_save, session, judge)

    @override
    async def find_earned(self, session_id: UUID) -> EarnedExperience:
        return await self._db.run(_find_earned, session_id)

    @override
    async def find_submission(
        self, course_slug: str, lecture_slug: str, submission_id: UUID
    ) -> QuizSession | None:
        return await self._db.run(_find_submission, course_slug, lecture_slug, submission_id)

    @override
    async def find(self, session_id: UUID) -> QuizSession | None:
        return await self._db.run(_find, session_id)

    @override
    async def list_for_lecture(
        self, course_slug: str, lecture_slug: str
    ) -> tuple[QuizSession, ...]:
        return await self._db.run(_list_for_lecture, course_slug, lecture_slug)

    @override
    async def list_past_answers(
        self, course_slug: str, lecture_slug: str
    ) -> tuple[PastAnswer, ...]:
        return await self._db.run(_list_past_answers, course_slug, lecture_slug)


def _save(conn: sqlite3.Connection, session: QuizSession, judge: AwardJudge) -> QuizSession:
    # 最初の送信の保存中に再送が来ても 2 つにならないように、同じロックの中で確かめて書く
    if session.submission_id is not None and (
        saved := _find_submission(
            conn, session.course_slug, session.lecture_slug, session.submission_id
        )
    ):
        return saved
    awards = judge(load_course_record(conn, session.course_slug))
    # with を抜けるときにコミットし、途中で失敗したらすべて取り消す
    with conn:
        row_id = conn.execute(
            """
            INSERT INTO quiz_sessions (
                external_id, course_slug, lecture_slug, submission_id, created_at
            )
            VALUES (?, ?, ?, ?, ?)
            RETURNING id
            """,
            (
                str(session.session_id),
                session.course_slug,
                session.lecture_slug,
                str(session.submission_id) if session.submission_id else None,
                to_text(session.created_at),
            ),
        ).fetchone()["id"]
        conn.executemany(
            """
            INSERT INTO quiz_session_topics (session_id, slug, name, position)
            VALUES (?, ?, ?, ?)
            """,
            [(row_id, t.slug, t.name, i) for i, t in enumerate(session.topics)],
        )
        conn.executemany(
            """
            INSERT INTO quiz_answers (
                session_id, question_id, position, answer, elapsed_ms, topic_slug,
                statement, correct_answer, explanation,
                source_block_id, source_material_title, source_page_number, source_content
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    row_id,
                    str(a.question.question_id),
                    i,
                    a.answer,
                    a.elapsed_ms,
                    a.question.topic_slug,
                    a.question.statement,
                    a.question.correct_answer,
                    a.question.explanation,
                    str(a.question.source.block_id),
                    a.question.source.material_title,
                    a.question.source.page_number,
                    a.question.source.content,
                )
                for i, a in enumerate(session.answers)
            ],
        )
        insert_awards(conn, session.course_slug, awards, AwardSource("session_id", row_id))
    return session


def _find_submission(
    conn: sqlite3.Connection, course_slug: str, lecture_slug: str, submission_id: UUID
) -> QuizSession | None:
    row = conn.execute(
        """
        SELECT * FROM quiz_sessions
        WHERE course_slug = ? AND lecture_slug = ? AND submission_id = ?
        """,
        (course_slug, lecture_slug, str(submission_id)),
    ).fetchone()
    return None if row is None else _session_from_row(conn, row)


def _find(conn: sqlite3.Connection, session_id: UUID) -> QuizSession | None:
    row = conn.execute(
        "SELECT * FROM quiz_sessions WHERE external_id = ?", (str(session_id),)
    ).fetchone()
    return None if row is None else _session_from_row(conn, row)


def _list_for_lecture(
    conn: sqlite3.Connection, course_slug: str, lecture_slug: str
) -> tuple[QuizSession, ...]:
    rows = conn.execute(
        """
        SELECT * FROM quiz_sessions
        WHERE course_slug = ? AND lecture_slug = ?
        ORDER BY created_at DESC, id DESC
        """,
        (course_slug, lecture_slug),
    ).fetchall()
    return tuple(_session_from_row(conn, row) for row in rows)


def _list_past_answers(
    conn: sqlite3.Connection, course_slug: str, lecture_slug: str
) -> tuple[PastAnswer, ...]:
    return load_answers(conn, course_slug).get(lecture_slug, ())


def _find_earned(conn: sqlite3.Connection, session_id: UUID) -> EarnedExperience:
    row = conn.execute(
        "SELECT id FROM quiz_sessions WHERE external_id = ?", (str(session_id),)
    ).fetchone()
    return load_earned(conn, AwardSource("session_id", row["id"]))


def _session_from_row(conn: sqlite3.Connection, row: sqlite3.Row) -> QuizSession:
    topics = conn.execute(
        "SELECT slug, name FROM quiz_session_topics WHERE session_id = ? ORDER BY position",
        (row["id"],),
    ).fetchall()
    answers = conn.execute(
        "SELECT * FROM quiz_answers WHERE session_id = ? ORDER BY position", (row["id"],)
    ).fetchall()
    return QuizSession(
        session_id=UUID(row["external_id"]),
        course_slug=row["course_slug"],
        lecture_slug=row["lecture_slug"],
        submission_id=UUID(row["submission_id"]) if row["submission_id"] else None,
        created_at=datetime.fromisoformat(row["created_at"]),
        topics=tuple(QuestionTopic(slug=t["slug"], name=t["name"]) for t in topics),
        answers=tuple(_answer_from_row(a) for a in answers),
    )


def _answer_from_row(row: sqlite3.Row) -> SessionAnswer:
    return SessionAnswer(
        question=question_from_row(row),
        answer=row["answer"],
        elapsed_ms=row["elapsed_ms"],
    )
