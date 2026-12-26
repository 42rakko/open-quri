"""測定・再採点・集計・人手採点の CLI のテスト"""

import hashlib
import json
from collections.abc import Callable, Iterator
from pathlib import Path
from uuid import uuid4

import httpx
import pytest

from scripts import grade_answers, measure_answers, rescore_answers, summarize_measurement
from src.evaluation.human_grading import load_human_grading
from src.evaluation.results import (
    Judgement,
    JudgeSettings,
    QuestionResult,
    ResultWriter,
    read_measurement,
)
from tests.evaluation.conftest import BLOCK_HIDDEN, BLOCK_PREP, SOURCE_SHA256
from tests.evaluation.factories import (
    CONDITIONS,
    JUDGE_SETTINGS,
    NOVA_LITE,
    UNGRADED,
    answered,
    in_scope,
    judged,
    out_of_scope,
)

type WriteResults = Callable[..., Path]


class _FakeJudge:
    settings: JudgeSettings = JUDGE_SETTINGS

    def judge(self, _question: object, _answer: str) -> Judgement:
        return judged(True)


def _write_question_set(path: Path, block_id: str = BLOCK_PREP) -> None:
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
    path.write_text(json.dumps({"source_index_sha256": SOURCE_SHA256, "questions": questions}))


class _MeasureEnv:
    """偽の demo-api。答えるたびに、本物と同じ項目のトレースを書く"""

    def __init__(self, tmp_path: Path, index: Path):
        self.questions = tmp_path / "questions.json"
        self.trace = tmp_path / "trace.jsonl"
        self.output = tmp_path / "results.jsonl"
        self.index = index
        self.traced_index = index
        self.asked = 0
        _write_question_set(self.questions)

    def run(self) -> int:
        return measure_answers.main(
            [
                str(self.questions),
                *("--trace", str(self.trace)),
                *("--output", str(self.output)),
                *("--index", str(self.index)),
            ]
        )

    def handle(self, _: httpx.Request) -> httpx.Response:
        self.asked += 1
        sequence_id = str(uuid4())
        trace = {
            "sequence_id": sequence_id,
            "versions": {
                "model": NOVA_LITE,
                "system_prompt_sha256": "e" * 12,
                "index": {"path": str(self.traced_index), "modified_at": None},
            },
            "answer_basis": {"declared": False},
            "citations": [{"block_id": BLOCK_PREP, "title": "資料"}],
            "usage": {"input_tokens": 10, "output_tokens": 20},
            "embedding_input_tokens": 0,
        }
        with self.trace.open("a") as file:
            file.write(json.dumps(trace) + "\n")
        events = [
            {"type": "text-delta", "id": "t", "delta": "回答"},
            {"type": "data-sequence", "data": {"sequenceId": sequence_id}},
            {"type": "finish", "reason": "stop"},
        ]
        return httpx.Response(200, text="".join(f"data: {json.dumps(e)}\n\n" for e in events))


@pytest.fixture
def env(tmp_path: Path, eval_index_path: Path, monkeypatch: pytest.MonkeyPatch) -> _MeasureEnv:
    env = _MeasureEnv(tmp_path, eval_index_path)
    monkeypatch.setattr(
        measure_answers,
        "_open_client",
        lambda url: httpx.AsyncClient(transport=httpx.MockTransport(env.handle), base_url=url),
    )
    monkeypatch.setattr(measure_answers, "create_bedrock_judge", lambda *_: _FakeJudge())
    return env


class TestMeasureAnswersScript:
    def test_全問を測り条件と一緒に保存して集計を表示する(
        self, env: _MeasureEnv, capsys: pytest.CaptureFixture[str]
    ) -> None:
        assert env.run() == 0

        measurement = read_measurement(env.output)
        assert [r.outcome for r in measurement.results] == ["answered", "answered"]
        conditions = measurement.conditions
        assert conditions.index.source_index_sha256 == SOURCE_SHA256
        assert conditions.index.embedding_model == "fake"
        assert (
            conditions.question_set_sha256 == hashlib.sha256(env.questions.read_bytes()).hexdigest()
        )
        assert len(conditions.commit.removesuffix("-dirty")) == 40
        assert "正答率" in capsys.readouterr().out

    def test_質問セットと索引が合わなければ1問も送らない(
        self, env: _MeasureEnv, capsys: pytest.CaptureFixture[str]
    ) -> None:
        _write_question_set(env.questions, BLOCK_HIDDEN)
        assert env.run() == 1
        assert BLOCK_HIDDEN in capsys.readouterr().err
        assert env.asked == 0

    def test_トレースファイルが空でなければ1問も送らない(self, env: _MeasureEnv) -> None:
        env.trace.write_text("{}\n")
        assert env.run() == 1
        assert env.asked == 0

    def test_結果のファイルが既にあれば1問も送らない(self, env: _MeasureEnv) -> None:
        env.output.write_text("元の結果")
        assert env.run() == 1
        assert env.asked == 0
        assert env.output.read_text() == "元の結果"

    def test_別の索引で答えていれば1問目で止まり結果を残さない(
        self, env: _MeasureEnv, capsys: pytest.CaptureFixture[str]
    ) -> None:
        env.traced_index = Path("/data/other.sqlite")
        assert env.run() == 1
        assert "other.sqlite" in capsys.readouterr().err
        assert env.asked == 1
        assert not env.output.exists()


@pytest.fixture
def write_results(tmp_path: Path) -> WriteResults:
    def write(*results: QuestionResult) -> Path:
        path = tmp_path / "results.jsonl"
        writer = ResultWriter(path, CONDITIONS)
        for result in results:
            writer.append(result)
        return path

    return write


class TestRescoreAnswersScript:
    @pytest.fixture(autouse=True)
    def _judge(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(rescore_answers, "create_bedrock_judge", lambda *_: _FakeJudge())

    def test_別のファイルに出力し元の結果を変えない(
        self, tmp_path: Path, write_results: WriteResults
    ) -> None:
        source = write_results(answered(in_scope(), UNGRADED))
        before = source.read_bytes()
        output = tmp_path / "rescored.jsonl"

        assert rescore_answers.main([str(source), "--output", str(output)]) == 0

        (result,) = read_measurement(output).results
        assert result.outcome == "answered"
        assert result.judgement == judged(True)
        assert source.read_bytes() == before

    def test_元の結果と同じファイルには出力しない(self, write_results: WriteResults) -> None:
        source = write_results(answered(in_scope(), UNGRADED))
        before = source.read_bytes()
        assert rescore_answers.main([str(source), "--output", str(source)]) == 1
        assert source.read_bytes() == before

    def test_Judgeの設定が違えば採点不能だけを埋めるのを拒む(
        self,
        tmp_path: Path,
        write_results: WriteResults,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        changed = JUDGE_SETTINGS.model_copy(update={"prompt_sha256": "f" * 64})
        monkeypatch.setattr(_FakeJudge, "settings", changed)
        source = write_results(answered(in_scope(), UNGRADED))
        output = tmp_path / "rescored.jsonl"

        assert rescore_answers.main([str(source), "--output", str(output), "--only-ungraded"]) == 1
        assert "Judge" in capsys.readouterr().err
        assert not output.exists()

        assert rescore_answers.main([str(source), "--output", str(output)]) == 0
        assert read_measurement(output).conditions.judge == changed


class TestGradeAndSummarizeScripts:
    def _answer_with(self, monkeypatch: pytest.MonkeyPatch, *keys: str) -> None:
        inputs: Iterator[str] = iter(keys)
        monkeypatch.setattr("builtins.input", lambda _prompt: next(inputs))

    def test_判定を見せずに採点し集計でJudgeとの一致率を示す(
        self,
        tmp_path: Path,
        write_results: WriteResults,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        results = write_results(
            answered(in_scope(), judged(True)), answered(out_of_scope(), judged(True))
        )
        grades = tmp_path / "grades.json"
        self._answer_with(monkeypatch, "?", "y", "n")

        assert grade_answers.main([str(results), "--output", str(grades), "--seed", "7"]) == 0
        shown = capsys.readouterr().out
        assert "q01 の質問" in shown
        assert NOVA_LITE not in shown
        grading = load_human_grading(grades)
        assert grading.seed == 7
        assert [g.passed for g in grading.grades] == [True, False]

        assert summarize_measurement.main([str(results), "--human", str(grades)]) == 0
        assert "| Judge と人手採点の一致率 | 50.0%（1/2） |" in capsys.readouterr().out

    def test_採点の保存先が既にあれば採点を始めない(
        self, tmp_path: Path, write_results: WriteResults, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        results = write_results(answered(in_scope(), judged(True)))
        grades = tmp_path / "grades.json"
        grades.write_text("元の採点")
        self._answer_with(monkeypatch)
        assert grade_answers.main([str(results), "--output", str(grades)]) == 1
        assert grades.read_text() == "元の採点"

    def test_計測していない費用は未計測と表示する(
        self, write_results: WriteResults, capsys: pytest.CaptureFixture[str]
    ) -> None:
        results = write_results(answered(in_scope(), judged(True), embedding_input_tokens=None))
        assert summarize_measurement.main([str(results)]) == 0
        out = capsys.readouterr().out
        assert "| 費用: 検索の埋め込み | 未計測 |" in out
        assert "| 回答拒否の正答率 | 対象なし |" in out
