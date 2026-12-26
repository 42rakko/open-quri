"""質問セットと索引の照合のテスト"""

import sqlite3
from typing import Any

import pytest

from src.evaluation.index_check import find_index_mismatches
from src.evaluation.question_set import QuestionSet
from tests.evaluation.conftest import (
    BLOCK_CLASS,
    BLOCK_CNN,
    BLOCK_HIDDEN,
    BLOCK_PREP,
    SOURCE_SHA256,
)

_COURSE = {"type": "course", "course_slug": "ai"}
_LECTURE_1 = {"type": "lecture", "course_slug": "ai", "lecture_slug": "lec-01"}
_UNKNOWN_BLOCK = "00000000-0000-4000-8000-0000000000ff"


def _question_set(
    *groups: list[str], scope: dict[str, str] = _COURSE, sha256: str = SOURCE_SHA256
) -> QuestionSet:
    question: dict[str, Any] = {
        "id": "q01",
        "kind": "in_scope",
        "question": "勾配降下法とは？",
        "scope": scope,
        "expected_block_groups": groups,
        "answer_points": "重みを更新する",
    }
    return QuestionSet.model_validate({"source_index_sha256": sha256, "questions": [question]})


class TestFindIndexMismatches:
    def test_期待するブロックがすべて検索範囲にあれば何も返さない(
        self, eval_index_conn: sqlite3.Connection
    ) -> None:
        question_set = _question_set([BLOCK_PREP, BLOCK_CLASS], scope=_LECTURE_1)

        assert find_index_mismatches(question_set, eval_index_conn) == []

    def test_違う版の配布原本から作った索引ならハッシュ値の違いだけを返す(
        self, eval_index_conn: sqlite3.Connection
    ) -> None:
        (mismatch,) = find_index_mismatches(
            _question_set([_UNKNOWN_BLOCK], sha256="b" * 64), eval_index_conn
        )

        assert "a" * 64 in mismatch
        assert "b" * 64 in mismatch

    @pytest.mark.parametrize(
        ("group", "scope", "reason"),
        [
            ([_UNKNOWN_BLOCK], _COURSE, "索引にありません"),
            ([BLOCK_HIDDEN], _COURSE, "受講生に見せない教材"),
            ([BLOCK_CNN], _LECTURE_1, "検索範囲の外"),
        ],
    )
    def test_引用できないブロックを質問と理由を示して返す(
        self,
        eval_index_conn: sqlite3.Connection,
        group: list[str],
        scope: dict[str, str],
        reason: str,
    ) -> None:
        (mismatch,) = find_index_mismatches(_question_set(group, scope=scope), eval_index_conn)

        assert "q01" in mismatch
        assert group[0] in mismatch
        assert reason in mismatch

    @pytest.mark.parametrize(
        "scope",
        [
            {"type": "course", "course_slug": "no-such"},
            {"type": "lecture", "course_slug": "ai", "lecture_slug": "no-such"},
        ],
    )
    def test_索引にない検索範囲を返す(
        self, eval_index_conn: sqlite3.Connection, scope: dict[str, str]
    ) -> None:
        (mismatch,) = find_index_mismatches(
            _question_set([BLOCK_PREP], scope=scope), eval_index_conn
        )

        assert "q01" in mismatch
        assert "no-such" in mismatch
