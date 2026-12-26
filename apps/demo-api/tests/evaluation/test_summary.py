"""採点と集計の規則のテスト"""

import pytest

from src.evaluation.results import Measurement, QuestionResult
from src.evaluation.summary import Rate, Spread, citation_scores, summarize
from tests.evaluation.factories import (
    BLOCK_A,
    BLOCK_A2,
    BLOCK_B,
    BLOCK_OTHER,
    CONDITIONS,
    UNGRADED,
    answered,
    failed,
    in_scope,
    judged,
    out_of_scope,
)


def _summarize(*results: QuestionResult):
    return summarize(Measurement(conditions=CONDITIONS, results=results))


class TestCitationScores:
    @pytest.mark.parametrize(
        ("cited", "precision", "recall"),
        [
            ((BLOCK_A, BLOCK_B), 1.0, 1.0),
            ((BLOCK_A2, BLOCK_B), 1.0, 1.0),
            ((BLOCK_A, BLOCK_A2), 1.0, 0.5),
            ((BLOCK_A, BLOCK_OTHER), 0.5, 0.5),
            ((BLOCK_OTHER,), 0.0, 0.0),
            ((), 0.0, 0.0),
        ],
    )
    def test_適合率は組に入る引用の割合で再現率は引用された組の割合(
        self, cited: tuple, precision: float, recall: float
    ) -> None:
        scores = citation_scores(in_scope().expected_block_groups, frozenset(cited))
        assert (scores.precision, scores.recall) == (precision, recall)


class TestSummarize:
    def test_出典の指標は質問ごとの値の平均にする(self) -> None:
        one_group = ((BLOCK_A,),)
        summary = _summarize(
            answered(in_scope("q01", one_group), judged(True), cited=(BLOCK_A,)),
            answered(
                in_scope("q02", one_group),
                judged(True),
                cited=(BLOCK_A, BLOCK_A2, BLOCK_B, BLOCK_OTHER),
            ),
        )
        assert summary.citation_precision == pytest.approx(0.625)
        assert summary.citation_recall == pytest.approx(1.0)

    def test_失敗は不正解に数え出典を0とし速度と費用から外す(self) -> None:
        summary = _summarize(
            answered(
                in_scope("q01"), judged(True), cited=(BLOCK_A, BLOCK_B), ttft_s=1, completed_s=3
            ),
            failed(in_scope("q02")),
            failed(out_of_scope("q90")),
        )
        assert summary.failures == 2
        assert summary.accuracy == Rate(passed=1, total=2)
        assert summary.refusal_accuracy == Rate(passed=0, total=1)
        assert summary.citation_precision == pytest.approx(0.5)
        assert summary.citation_recall == pytest.approx(0.5)
        assert summary.ttft_s == Spread(mean=1, p95=1, count=1)
        assert summary.completed_s == Spread(mean=3, p95=3, count=1)
        assert summary.service_cost_usd is not None
        assert summary.service_cost_usd.count == 1

    def test_採点不能は正答率の分母から外し別に数える(self) -> None:
        summary = _summarize(
            answered(in_scope("q01"), judged(True)),
            answered(in_scope("q02"), UNGRADED),
            answered(out_of_scope("q90"), UNGRADED),
        )
        assert summary.ungraded == 2
        assert summary.accuracy == Rate(passed=1, total=1)
        assert summary.refusal_accuracy == Rate(passed=0, total=0)
        assert summary.refusal_accuracy.value is None

    def test_教材にない質問は引用があっても出典の指標に入れない(self) -> None:
        summary = _summarize(answered(out_of_scope(), judged(True), cited=(BLOCK_A,)))
        assert summary.citation_precision is None
        assert summary.citation_recall is None
        assert summary.refusal_accuracy == Rate(passed=1, total=1)

    def test_p95は小さい順に並べて95パーセント目の値にする(self) -> None:
        results = [answered(in_scope(f"q{i:02}"), judged(True), ttft_s=i) for i in range(20, 0, -1)]
        assert _summarize(*results).ttft_s == Spread(mean=10.5, p95=19, count=20)

    def test_費用を用途ごとに分けJudgeを1質問の費用に含めない(self) -> None:
        summary = _summarize(answered(in_scope(), judged(True), embedding_input_tokens=1_000_000))
        assert summary.generation_cost_usd is not None
        assert summary.generation_cost_usd.mean == pytest.approx(0.06 + 0.24)
        assert summary.embedding_cost_usd is not None
        assert summary.embedding_cost_usd.mean == pytest.approx(0.02)
        assert summary.service_cost_usd is not None
        assert summary.service_cost_usd.mean == pytest.approx(0.32)
        assert summary.judge_cost_usd is not None
        assert summary.judge_cost_usd.mean == pytest.approx((1000 * 0.06 + 100 * 0.24) / 1e6)

    def test_埋め込みを計測していなければ0ではなく未計測とする(self) -> None:
        measured = _summarize(answered(in_scope(), judged(True), embedding_input_tokens=0))
        assert measured.embedding_cost_usd == Spread(mean=0, p95=0, count=1)

        unmeasured = _summarize(answered(in_scope(), judged(True), embedding_input_tokens=None))
        assert unmeasured.embedding_cost_usd is None
        assert unmeasured.service_cost_usd is None
        assert unmeasured.generation_cost_usd is not None

    def test_単価の分からないモデルの費用は未計測とする(self) -> None:
        summary = _summarize(answered(in_scope(), judged(True), model="unknown"))
        assert summary.generation_cost_usd is None
