"""QuizSessionRepository の SQLite 実装（単一ユーザー向け）"""

import asyncio
import sqlite3
from collections.abc import Callable
from datetime import UTC, datetime
from threading import Lock
from typing import override
from uuid import UUID

from src.application.quiz_selection import PastAnswer
from src.application.quiz_session import QuizSession, QuizSessionRepository, SessionAnswer
from src.quiz_authoring.candidates import QuestionSource
from src.quiz_authoring.questions import Question, QuestionTopic


class SqliteQuizSessionRepository(QuizSessionRepository):
    def __init__(self, conn: sqlite3.Connection):
        self._conn = conn
        self._connection_lock = Lock()

    async def _run[*Args, Result](
        self, operation: Callable[[*Args], Result], *args: *Args
    ) -> Result:
        return await asyncio.to_thread(self._run_locked, operation, *args)

    def _run_locked[*Args, Result](
        self, operation: Callable[[*Args], Result], *args: *Args
    ) -> Result:
        with self._connection_lock:
            return operation(*args)

    @override
    async def save(self, session: QuizSession) -> QuizSession:
        return await self._run(self._save_sync, session)

    @override
    async def find_submission(
        self, course_slug: str, lecture_slug: str, submission_id: UUID
    ) -> QuizSession | None:
        return await self._run(self._find_submission_sync, course_slug, lecture_slug, submission_id)

    @override
    async def find(self, session_id: UUID) -> QuizSession | None:
        return await self._run(self._find_sync, session_id)

    @override
    async def list_for_lecture(
        self, course_slug: str, lecture_slug: str
    ) -> tuple[QuizSession, ...]:
        return await self._run(self._list_for_lecture_sync, course_slug, lecture_slug)

    @override
    async def list_past_answers(
        self, course_slug: str, lecture_slug: str
    ) -> tuple[PastAnswer, ...]:
        return await self._run(self._list_past_answers_sync, course_slug, lecture_slug)

    def _save_sync(self, session: QuizSession) -> QuizSession:
        # 最初の送信の保存中に再送が来ても 2 つにならないように、同じロックの中で確かめて書く
        if session.submission_id is not None and (
            saved := self._find_submission_sync(
                session.course_slug, session.lecture_slug, session.submission_id
            )
        ):
            return saved
        # with を抜けるときにコミットし、途中で失敗したらすべて取り消す
        with self._conn:
            row_id = self._conn.execute(
                """
                INSERT INTO quiz_sessions (
                    external_id, course_slug, lecture_slug, submission_id, created_at
                )
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    str(session.session_id),
                    session.course_slug,
                    session.lecture_slug,
                    str(session.submission_id) if session.submission_id else None,
                    _to_text(session.created_at),
                ),
            ).lastrowid
            self._conn.executemany(
                """
                INSERT INTO quiz_session_topics (session_id, slug, name, position)
                VALUES (?, ?, ?, ?)
                """,
                [(row_id, t.slug, t.name, i) for i, t in enumerate(session.topics)],
            )
            self._conn.executemany(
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

        return session

    def _find_submission_sync(
        self, course_slug: str, lecture_slug: str, submission_id: UUID
    ) -> QuizSession | None:
        row = self._conn.execute(
            """
            SELECT * FROM quiz_sessions
            WHERE course_slug = ? AND lecture_slug = ? AND submission_id = ?
            """,
            (course_slug, lecture_slug, str(submission_id)),
        ).fetchone()
        return None if row is None else self._session_from_row(row)

    def _find_sync(self, session_id: UUID) -> QuizSession | None:
        row = self._conn.execute(
            "SELECT * FROM quiz_sessions WHERE external_id = ?", (str(session_id),)
        ).fetchone()
        return None if row is None else self._session_from_row(row)

    def _list_for_lecture_sync(
        self, course_slug: str, lecture_slug: str
    ) -> tuple[QuizSession, ...]:
        rows = self._conn.execute(
            """
            SELECT * FROM quiz_sessions
            WHERE course_slug = ? AND lecture_slug = ?
            ORDER BY created_at DESC, id DESC
            """,
            (course_slug, lecture_slug),
        ).fetchall()
        return tuple(self._session_from_row(row) for row in rows)

    def _list_past_answers_sync(
        self, course_slug: str, lecture_slug: str
    ) -> tuple[PastAnswer, ...]:
        rows = self._conn.execute(
            """
            SELECT a.question_id, a.answer, a.correct_answer, s.created_at
            FROM quiz_answers a
            JOIN quiz_sessions s ON s.id = a.session_id
            WHERE s.course_slug = ? AND s.lecture_slug = ?
            ORDER BY s.created_at, s.id, a.position
            """,
            (course_slug, lecture_slug),
        ).fetchall()
        return tuple(
            PastAnswer(
                question_id=UUID(row["question_id"]),
                answer=row["answer"],
                correct_answer=row["correct_answer"],
                answered_at=datetime.fromisoformat(row["created_at"]),
            )
            for row in rows
        )

    def _session_from_row(self, row: sqlite3.Row) -> QuizSession:
        topics = self._conn.execute(
            "SELECT slug, name FROM quiz_session_topics WHERE session_id = ? ORDER BY position",
            (row["id"],),
        ).fetchall()
        answers = self._conn.execute(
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
        question=Question(
            question_id=UUID(row["question_id"]),
            topic_slug=row["topic_slug"],
            statement=row["statement"],
            correct_answer=row["correct_answer"],
            explanation=row["explanation"],
            source=QuestionSource(
                block_id=UUID(row["source_block_id"]),
                material_title=row["source_material_title"],
                page_number=row["source_page_number"],
                content=row["source_content"],
            ),
        ),
        answer=row["answer"],
        elapsed_ms=row["elapsed_ms"],
    )


def _to_text(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat(timespec="microseconds")
