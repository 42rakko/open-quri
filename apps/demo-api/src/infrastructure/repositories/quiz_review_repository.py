"""QuizReviewRepository の SQLite 実装（単一ユーザー向け）"""

import sqlite3
from datetime import datetime
from typing import override
from uuid import UUID

from src.application.experience import AwardJudge, CourseRecord
from src.application.quiz_review import QuizReview, QuizReviewRepository, SavedReview
from src.infrastructure.locked_connection import LockedConnection
from src.infrastructure.quiz_records import (
    AwardSource,
    insert_awards,
    load_course_record,
    load_earned,
    question_from_row,
    to_text,
)


class SqliteQuizReviewRepository(QuizReviewRepository):
    def __init__(self, db: LockedConnection):
        self._db = db

    @override
    async def save(self, review: QuizReview, judge: AwardJudge) -> SavedReview:
        return await self._db.run(_save, review, judge)

    @override
    async def find_submission(
        self, course_slug: str, lecture_slug: str, submission_id: UUID
    ) -> SavedReview | None:
        return await self._db.run(_find_submission, course_slug, lecture_slug, submission_id)

    @override
    async def load_course_record(self, course_slug: str) -> CourseRecord:
        return await self._db.run(load_course_record, course_slug)

    @override
    async def total_points(self, course_slug: str) -> int:
        return await self._db.run(_total_points, course_slug)

    @override
    async def list_activity_times(self) -> tuple[datetime, ...]:
        return await self._db.run(_list_activity_times)


def _save(conn: sqlite3.Connection, review: QuizReview, judge: AwardJudge) -> SavedReview:
    # 最初の送信の保存中に再送が来ても 2 つにならないように、同じロックの中で確かめて書く
    if saved := _find_submission(
        conn, review.course_slug, review.lecture_slug, review.submission_id
    ):
        return saved
    awards = judge(load_course_record(conn, review.course_slug))
    question = review.question
    # with を抜けるときにコミットし、途中で失敗したらすべて取り消す
    with conn:
        row_id = conn.execute(
            """
            INSERT INTO quiz_reviews (
                course_slug, lecture_slug, submission_id, question_id, answer, answered_at,
                topic_slug, statement, correct_answer, explanation,
                source_block_id, source_material_title, source_page_number, source_content
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            RETURNING id
            """,
            (
                review.course_slug,
                review.lecture_slug,
                str(review.submission_id),
                str(question.question_id),
                review.answer,
                to_text(review.answered_at),
                question.topic_slug,
                question.statement,
                question.correct_answer,
                question.explanation,
                str(question.source.block_id),
                question.source.material_title,
                question.source.page_number,
                question.source.content,
            ),
        ).fetchone()["id"]
        source = AwardSource("review_id", row_id)
        insert_awards(conn, review.course_slug, awards, source)
    return SavedReview(review, load_earned(conn, source))


def _find_submission(
    conn: sqlite3.Connection, course_slug: str, lecture_slug: str, submission_id: UUID
) -> SavedReview | None:
    row = conn.execute(
        """
        SELECT * FROM quiz_reviews
        WHERE course_slug = ? AND lecture_slug = ? AND submission_id = ?
        """,
        (course_slug, lecture_slug, str(submission_id)),
    ).fetchone()
    if row is None:
        return None
    review = QuizReview(
        submission_id=UUID(row["submission_id"]),
        course_slug=row["course_slug"],
        lecture_slug=row["lecture_slug"],
        question=question_from_row(row),
        answer=row["answer"],
        answered_at=datetime.fromisoformat(row["answered_at"]),
    )
    return SavedReview(review, load_earned(conn, AwardSource("review_id", row["id"])))


def _total_points(conn: sqlite3.Connection, course_slug: str) -> int:
    return conn.execute(
        """
        SELECT COALESCE(SUM(points), 0) AS total FROM (
            SELECT points FROM quiz_question_awards WHERE course_slug = :course
            UNION ALL
            SELECT points FROM quiz_completion_awards WHERE course_slug = :course
        )
        """,
        {"course": course_slug},
    ).fetchone()["total"]


def _list_activity_times(conn: sqlite3.Connection) -> tuple[datetime, ...]:
    rows = conn.execute(
        """
        SELECT created_at AS moment FROM quiz_sessions
        UNION ALL
        SELECT answered_at FROM quiz_reviews
        """
    ).fetchall()
    return tuple(datetime.fromisoformat(row["moment"]) for row in rows)
