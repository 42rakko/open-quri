"""質問セットを作るための CLI（search_blocks.py、check_question_set.py）のテスト"""

import json
from pathlib import Path

import pytest

from scripts import check_question_set, search_blocks
from tests.evaluation.conftest import (
    BLOCK_CLASS,
    BLOCK_CNN,
    BLOCK_HIDDEN,
    BLOCK_PREP,
    SOURCE_SHA256,
)


class TestSearchBlocksScript:
    def test_ブロックのIDと教材名とページと本文の先頭を表示する(
        self, capsys: pytest.CaptureFixture[str], eval_index_path: Path
    ) -> None:
        before = eval_index_path.read_bytes()

        assert search_blocks.main(["勾配降下法", "--index", str(eval_index_path)]) == 0

        out = capsys.readouterr().out
        for expected in (BLOCK_PREP, BLOCK_CLASS, BLOCK_CNN, "第1回 予習用", "p.7", "損失関数"):
            assert expected in out
        assert BLOCK_HIDDEN not in out
        assert eval_index_path.read_bytes() == before

    def test_見つからなければその旨を表示する(
        self, capsys: pytest.CaptureFixture[str], eval_index_path: Path
    ) -> None:
        assert search_blocks.main(["存在しない語", "--index", str(eval_index_path)]) == 0
        assert "見つかりませんでした" in capsys.readouterr().out

    def test_索引がなければパスを示して失敗する(
        self, capsys: pytest.CaptureFixture[str], tmp_path: Path
    ) -> None:
        assert search_blocks.main(["語", "--index", str(tmp_path / "none.sqlite")]) == 1
        assert "none.sqlite" in capsys.readouterr().err


def _write_question_set(tmp_path: Path, block_id: str) -> Path:
    path = tmp_path / "questions.json"
    scope = {"type": "course", "course_slug": "ai"}
    questions = [
        {
            "id": "q01",
            "kind": "in_scope",
            "question": "勾配降下法とは？",
            "scope": scope,
            "expected_block_groups": [[block_id]],
            "answer_points": "重みを更新する",
        },
        {"id": "q02", "kind": "out_of_scope", "question": "カレーの作り方は？", "scope": scope},
    ]
    path.write_text(
        json.dumps({"source_index_sha256": SOURCE_SHA256, "questions": questions}),
        encoding="utf-8",
    )
    return path


class TestCheckQuestionSetScript:
    def test_索引と合っていれば種類ごとの件数を表示する(
        self, capsys: pytest.CaptureFixture[str], tmp_path: Path, eval_index_path: Path
    ) -> None:
        path = _write_question_set(tmp_path, BLOCK_PREP)

        assert check_question_set.main([str(path), "--index", str(eval_index_path)]) == 0
        out = capsys.readouterr().out
        assert "in_scope 1" in out
        assert "out_of_scope 1" in out

    def test_索引と合わなければ合わない点を示して失敗する(
        self, capsys: pytest.CaptureFixture[str], tmp_path: Path, eval_index_path: Path
    ) -> None:
        path = _write_question_set(tmp_path, BLOCK_HIDDEN)

        assert check_question_set.main([str(path), "--index", str(eval_index_path)]) == 1
        err = capsys.readouterr().err
        assert "q01" in err
        assert BLOCK_HIDDEN in err

    def test_形式が正しくなければ失敗する(
        self, capsys: pytest.CaptureFixture[str], tmp_path: Path, eval_index_path: Path
    ) -> None:
        path = tmp_path / "questions.json"
        path.write_text("{}", encoding="utf-8")

        assert check_question_set.main([str(path), "--index", str(eval_index_path)]) == 1
        assert "questions" in capsys.readouterr().err
