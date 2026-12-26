"""評価用質問セットの読み込みのテスト"""

import json
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest

from src.evaluation.question_set import (
    InScopeQuestion,
    LectureScope,
    OutOfScopeQuestion,
    QuestionSetError,
    load_question_set,
)
from tests.evaluation.conftest import BLOCK_CLASS, BLOCK_CNN, BLOCK_PREP, SOURCE_SHA256

_IN_SCOPE: dict[str, Any] = {
    "id": "q01",
    "kind": "in_scope",
    "question": "勾配降下法とは？",
    "scope": {"type": "lecture", "course_slug": "ai", "lecture_slug": "lec-01"},
    "expected_block_groups": [[BLOCK_PREP, BLOCK_CLASS], [BLOCK_CNN]],
    "answer_points": "損失が小さくなる向きに重みを更新する",
}
_OUT_OF_SCOPE: dict[str, Any] = {
    "id": "q02",
    "kind": "out_of_scope",
    "question": "カレーの作り方は？",
    "scope": {"type": "course", "course_slug": "ai"},
}


def _without(question: dict[str, Any], field: str) -> dict[str, Any]:
    return {key: value for key, value in question.items() if key != field}


def _write(tmp_path: Path, *questions: dict[str, Any], sha256: str = SOURCE_SHA256) -> Path:
    path = tmp_path / "questions.json"
    path.write_text(
        json.dumps({"source_index_sha256": sha256, "questions": questions}), encoding="utf-8"
    )
    return path


class TestLoadQuestionSet:
    def test_種類ごとに違う型の質問として読む(self, tmp_path: Path) -> None:
        question_set = load_question_set(_write(tmp_path, _IN_SCOPE, _OUT_OF_SCOPE))

        in_scope, out_of_scope = question_set.questions
        assert question_set.source_index_sha256 == SOURCE_SHA256
        assert isinstance(in_scope, InScopeQuestion)
        assert in_scope.scope == LectureScope(
            type="lecture", course_slug="ai", lecture_slug="lec-01"
        )
        assert in_scope.expected_block_groups == (
            (UUID(BLOCK_PREP), UUID(BLOCK_CLASS)),
            (UUID(BLOCK_CNN),),
        )
        assert isinstance(out_of_scope, OutOfScopeQuestion)

    @pytest.mark.parametrize(
        ("questions", "reason"),
        [
            ([_without(_IN_SCOPE, "scope")], "scope"),
            ([_without(_IN_SCOPE, "kind")], "kind"),
            ([_without(_IN_SCOPE, "answer_points")], "answer_points"),
            ([_without(_IN_SCOPE, "expected_block_groups")], "expected_block_groups"),
            ([_IN_SCOPE | {"expected_block_groups": []}], "expected_block_groups"),
            ([_IN_SCOPE | {"expected_block_groups": [[]]}], "expected_block_groups"),
            ([_IN_SCOPE | {"expected_block_groups": [[BLOCK_CNN], [BLOCK_CNN]]}], "2 回以上"),
            ([_OUT_OF_SCOPE | {"answer_points": "教材にない"}], "answer_points"),
            ([_OUT_OF_SCOPE | {"expected_block_groups": [[BLOCK_CNN]]}], "expected_block_groups"),
            ([_OUT_OF_SCOPE | {"question": "  "}], "question"),
            ([_OUT_OF_SCOPE, _OUT_OF_SCOPE], "q02"),
            ([], "questions"),
        ],
    )
    def test_形式が正しくなければ場所を示して拒む(
        self, tmp_path: Path, questions: list[dict[str, Any]], reason: str
    ) -> None:
        with pytest.raises(QuestionSetError, match=reason):
            load_question_set(_write(tmp_path, *questions))

    def test_前提とする索引のハッシュ値がSHA256の形でなければ拒む(self, tmp_path: Path) -> None:
        with pytest.raises(QuestionSetError, match="source_index_sha256"):
            load_question_set(_write(tmp_path, _OUT_OF_SCOPE, sha256="abc"))

    def test_ファイルがなければパスを示して拒む(self, tmp_path: Path) -> None:
        with pytest.raises(QuestionSetError, match=r"missing\.json"):
            load_question_set(tmp_path / "missing.json")
