"""質問セットと、測定に使う索引の照合

合わない索引で測ると、正しい引用まで不正解になり、しかも測定は最後まで動いてしまう。
"""

import sqlite3

from src.evaluation.question_set import (
    CourseScope,
    InScopeQuestion,
    LectureScope,
    OutOfScopeQuestion,
    QuestionSet,
)
from src.infrastructure.index_db import get_index_meta


def find_index_mismatches(question_set: QuestionSet, conn: sqlite3.Connection) -> list[str]:
    """質問セットと索引の合わない点を、直す人が読む文で返す。合っていれば空

    索引の版が違えばブロックの ID も変わりうるので、版の違いがあればそれだけを返す。
    """
    found = get_index_meta(conn, "source_index_sha256")
    if found != question_set.source_index_sha256:
        return [
            "索引の元になった配布原本が、質問セットの前提と違います"
            f"（索引: {found or '記録なし'}、質問セット: {question_set.source_index_sha256}）"
        ]
    return [
        f"{question.id}: {problem}"
        for question in question_set.questions
        for problem in _question_problems(question, conn)
    ]


def _question_problems(
    question: InScopeQuestion | OutOfScopeQuestion, conn: sqlite3.Connection
) -> list[str]:
    scope = question.scope
    if not _scope_exists(scope, conn):
        slug = scope.course_slug if scope.type == "course" else scope.lecture_slug
        return [f"検索範囲が索引にありません（{slug}）"]
    if question.kind == "out_of_scope":
        return []
    return [
        f"ブロック {block_id} は{problem}"
        for group in question.expected_block_groups
        for block_id in group
        if (problem := _block_problem(str(block_id), scope, conn)) is not None
    ]


def _scope_exists(scope: CourseScope | LectureScope, conn: sqlite3.Connection) -> bool:
    if scope.type == "course":
        sql, params = "SELECT 1 FROM courses WHERE slug = ?", (scope.course_slug,)
    else:
        sql = "SELECT 1 FROM lectures WHERE course_slug = ? AND slug = ?"
        params = (scope.course_slug, scope.lecture_slug)
    return conn.execute(sql, params).fetchone() is not None


def _block_problem(
    block_id: str, scope: CourseScope | LectureScope, conn: sqlite3.Connection
) -> str | None:
    row = conn.execute(
        "SELECT m.visible, m.course_slug, m.lecture_slug FROM blocks b "
        "INNER JOIN materials m ON m.id = b.material_id WHERE b.id = ?",
        (block_id,),
    ).fetchone()
    if row is None:
        return "索引にありません"
    if not row["visible"]:
        return "受講生に見せない教材のもので、引用されません"
    outside_lecture = scope.type == "lecture" and row["lecture_slug"] != scope.lecture_slug
    if row["course_slug"] != scope.course_slug or outside_lecture:
        return "検索範囲の外にあります"
    return None
