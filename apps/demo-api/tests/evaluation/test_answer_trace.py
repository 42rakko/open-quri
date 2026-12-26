"""トレースとの突き合わせと、設定ミスの検出のテスト"""

import json
from pathlib import Path
from uuid import UUID

import pytest

from src.evaluation.answer_trace import ensure_unused_trace_file, read_answer_trace
from src.evaluation.errors import MeasurementSetupError
from tests.evaluation.factories import BLOCK_A, NOVA_LITE

_SEQUENCE_ID = UUID("20000000-0000-4000-8000-000000000001")
_OTHER_ID = UUID("20000000-0000-4000-8000-000000000002")


def _line(sequence_id: UUID, index_path: str, **overrides: object) -> str:
    return json.dumps(
        {
            "sequence_id": str(sequence_id),
            "versions": {
                "model": NOVA_LITE,
                "system_prompt_sha256": "e" * 12,
                "index": {"path": index_path, "modified_at": None},
            },
            "answer_basis": {"declared": True, "answer_type": "grounded"},
            "citations": [{"block_id": str(BLOCK_A), "title": "資料"}],
            "usage": {"input_tokens": 10, "output_tokens": 20},
            "embedding_input_tokens": 0,
            **overrides,
        }
    )


class TestEnsureUnusedTraceFile:
    def test_未作成か空なら通る(self, tmp_path: Path) -> None:
        empty = tmp_path / "empty.jsonl"
        empty.touch()
        ensure_unused_trace_file(empty)
        ensure_unused_trace_file(tmp_path / "none.jsonl")

    def test_前の測定の行が残っていれば拒む(self, tmp_path: Path) -> None:
        path = tmp_path / "traces.jsonl"
        path.write_text("{}\n")
        with pytest.raises(MeasurementSetupError, match="traces.jsonl"):
            ensure_unused_trace_file(path)


class TestReadAnswerTrace:
    def test_同じsequence_idの行を読む(self, tmp_path: Path) -> None:
        index = tmp_path / "index.sqlite"
        path = tmp_path / "traces.jsonl"
        other = _line(_OTHER_ID, str(index), usage={"input_tokens": 99, "output_tokens": 99})
        path.write_text(f"{other}\n{_line(_SEQUENCE_ID, str(index))}\n")

        trace = read_answer_trace(path, _SEQUENCE_ID, index)

        assert trace.model == NOVA_LITE
        assert trace.cited_block_ids == (BLOCK_A,)
        assert trace.answer_type == "grounded"
        assert (trace.input_tokens, trace.output_tokens) == (10, 20)
        assert trace.embedding_input_tokens == 0

    def test_根拠の申告と埋め込みの計測がなければNoneにする(self, tmp_path: Path) -> None:
        index = tmp_path / "index.sqlite"
        path = tmp_path / "traces.jsonl"
        path.write_text(
            _line(
                _SEQUENCE_ID,
                str(index),
                answer_basis={"declared": False},
                embedding_input_tokens=None,
            )
        )
        trace = read_answer_trace(path, _SEQUENCE_ID, index)
        assert trace.answer_type is None
        assert trace.embedding_input_tokens is None

    @pytest.mark.parametrize("content", [None, _line(_OTHER_ID, "/data/index.sqlite") + "\n"])
    def test_行が見つからなければ設定の誤りとする(
        self, tmp_path: Path, content: str | None
    ) -> None:
        path = tmp_path / "traces.jsonl"
        if content is not None:
            path.write_text(content)
        with pytest.raises(MeasurementSetupError, match="QURI_TRACE"):
            read_answer_trace(path, _SEQUENCE_ID, Path("/data/index.sqlite"))

    def test_別の索引で答えていれば設定の誤りとする(self, tmp_path: Path) -> None:
        path = tmp_path / "traces.jsonl"
        path.write_text(_line(_SEQUENCE_ID, "/data/other.sqlite"))
        with pytest.raises(MeasurementSetupError, match="other.sqlite"):
            read_answer_trace(path, _SEQUENCE_ID, Path("/data/index.sqlite"))

    def test_索引は相対パスでも絶対パスにそろえて比べる(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.chdir(tmp_path)
        path = tmp_path / "traces.jsonl"
        path.write_text(_line(_SEQUENCE_ID, "data/index.sqlite"))
        read_answer_trace(path, _SEQUENCE_ID, tmp_path / "data" / "index.sqlite")
