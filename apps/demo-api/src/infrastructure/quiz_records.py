"""理解度チェックと解き直しの両方のリポジトリが使う、回答と獲得の記録の読み書き

どの関数も、呼び出す側が接続のロックを持っている前提で使う。
"""

import sqlite3
from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal
from uuid import UUID

from src.application.experience import (
    POINTS_PER_COMPLETION,
    POINTS_PER_QUESTION,
    Awards,
    CourseRecord,
    EarnedExperience,
)
from src.application.quiz_selection import PastAnswer
from src.quiz_authoring.candidates import QuestionSource
from src.quiz_authoring.questions import Question


@dataclass(frozen=True)
class AwardSource:
    """獲得のもとになった提出か解き直しの行"""

    column: Literal["session_id", "review_id"]
    row_id: int


def to_text(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat(timespec="microseconds")


def question_from_row(row: sqlite3.Row) -> Question:
    """回答の行に残した、答えた時点の問題"""
    return Question(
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
    )


def load_answers(conn: sqlite3.Connection, course_slug: str) -> dict[str, tuple[PastAnswer, ...]]:
    """コースの問題への回答を、講義の slug ごとに古い順で返す"""
    rows = conn.execute(
        """
        SELECT s.lecture_slug, a.question_id, a.answer, a.correct_answer,
               s.created_at AS answered_at, s.id AS row_id, a.position
        FROM quiz_answers a
        JOIN quiz_sessions s ON s.id = a.session_id
        WHERE s.course_slug = :course
        UNION ALL
        SELECT lecture_slug, question_id, answer, correct_answer, answered_at, id, 0
        FROM quiz_reviews
        WHERE course_slug = :course
        ORDER BY answered_at, row_id, position
        """,
        {"course": course_slug},
    ).fetchall()
    answers: defaultdict[str, list[PastAnswer]] = defaultdict(list)
    for row in rows:
        answers[row["lecture_slug"]].append(
            PastAnswer(
                question_id=UUID(row["question_id"]),
                answer=row["answer"],
                correct_answer=row["correct_answer"],
                answered_at=datetime.fromisoformat(row["answered_at"]),
            )
        )
    return {lecture: tuple(past) for lecture, past in answers.items()}


def load_course_record(conn: sqlite3.Connection, course_slug: str) -> CourseRecord:
    questions = conn.execute(
        "SELECT lecture_slug, question_id FROM quiz_question_awards WHERE course_slug = ?",
        (course_slug,),
    ).fetchall()
    lectures = conn.execute(
        "SELECT lecture_slug FROM quiz_completion_awards WHERE course_slug = ?", (course_slug,)
    ).fetchall()
    return CourseRecord(
        answers=load_answers(conn, course_slug),
        awarded_questions=frozenset(
            (row["lecture_slug"], UUID(row["question_id"])) for row in questions
        ),
        completed_lectures=frozenset(row["lecture_slug"] for row in lectures),
    )


def insert_awards(
    conn: sqlite3.Connection, course_slug: str, awards: Awards, source: AwardSource
) -> None:
    conn.executemany(
        f"""
        INSERT INTO quiz_question_awards
            (course_slug, lecture_slug, question_id, points, {source.column})
        VALUES (?, ?, ?, ?, ?)
        """,
        [
            (course_slug, awards.lecture_slug, str(q), POINTS_PER_QUESTION, source.row_id)
            for q in awards.question_ids
        ],
    )
    conn.executemany(
        f"""
        INSERT INTO quiz_completion_awards (course_slug, lecture_slug, points, {source.column})
        VALUES (?, ?, ?, ?)
        """,
        [
            (course_slug, lecture, POINTS_PER_COMPLETION, source.row_id)
            for lecture in awards.completed_lectures
        ],
    )


def load_earned(conn: sqlite3.Connection, source: AwardSource) -> EarnedExperience:
    row = conn.execute(
        f"""
        SELECT
            (SELECT COALESCE(SUM(points), 0) FROM quiz_question_awards
             WHERE {source.column} = :id) AS question_points,
            (SELECT COALESCE(SUM(points), 0) FROM quiz_completion_awards
             WHERE {source.column} = :id) AS completion_points
        """,
        {"id": source.row_id},
    ).fetchone()
    return EarnedExperience(row["question_points"], row["completion_points"])
