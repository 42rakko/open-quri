"""測定結果の JSONL の読み書きのテスト"""

from pathlib import Path

import pytest

from src.evaluation.results import ResultFileError, ResultWriter, read_measurement
from tests.evaluation.factories import (
    CONDITIONS,
    UNGRADED,
    answered,
    failed,
    in_scope,
    out_of_scope,
)


class TestResultFile:
    def test_書いた条件と結果を読み戻せる(self, tmp_path: Path) -> None:
        path = tmp_path / "results" / "run.jsonl"
        results = (answered(in_scope(), UNGRADED), failed(out_of_scope()))
        writer = ResultWriter(path, CONDITIONS)
        for result in results:
            writer.append(result)

        measurement = read_measurement(path)

        assert measurement.conditions == CONDITIONS
        assert measurement.results == results

    def test_最初の結果までファイルを作らない(self, tmp_path: Path) -> None:
        path = tmp_path / "run.jsonl"
        ResultWriter(path, CONDITIONS)
        assert not path.exists()

    def test_既にあるファイルは上書きしない(self, tmp_path: Path) -> None:
        path = tmp_path / "run.jsonl"
        path.write_text("元の結果")
        with pytest.raises(ResultFileError, match="run.jsonl"):
            ResultWriter(path, CONDITIONS)
        assert path.read_text() == "元の結果"

    @pytest.mark.parametrize("content", [None, "", "{}\n"])
    def test_読めないファイルはパスを示して拒む(self, tmp_path: Path, content: str | None) -> None:
        path = tmp_path / "run.jsonl"
        if content is not None:
            path.write_text(content)
        with pytest.raises(ResultFileError, match="run.jsonl"):
            read_measurement(path)
