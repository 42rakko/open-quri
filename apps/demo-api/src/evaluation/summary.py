"""測定結果の採点と集計

規則は docs/plans/p0-foundation.md の T4「採点」で、測る前に決めたもの。
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from statistics import fmean
from uuid import UUID

from src.evaluation.pricing import token_cost_usd
from src.evaluation.results import AnsweredResult, Measurement, QuestionResult


@dataclass(frozen=True)
class Rate:
    """total 件のうち passed 件"""

    passed: int
    total: int

    @property
    def value(self) -> float | None:
        """割合。対象が 0 件なら None"""
        return self.passed / self.total if self.total else None


@dataclass(frozen=True)
class Spread:
    """平均と p95。p95 は少数の値に左右されるので、件数を添える"""

    mean: float
    p95: float
    count: int


@dataclass(frozen=True)
class CitationScores:
    precision: float
    recall: float


@dataclass(frozen=True)
class Summary:
    """1 回の測定の集計。対象の質問がないか、計測できない項目は None"""

    in_scope: int
    out_of_scope: int
    failures: int
    ungraded: int
    citation_precision: float | None
    citation_recall: float | None
    accuracy: Rate
    refusal_accuracy: Rate
    ttft_s: Spread | None
    completed_s: Spread | None
    generation_cost_usd: Spread | None
    embedding_cost_usd: Spread | None
    service_cost_usd: Spread | None
    """1 質問あたりの、回答の生成と検索の埋め込みの合計。評価のための Judge は含めない"""
    judge_cost_usd: Spread | None


def citation_scores(
    expected_groups: Sequence[Sequence[UUID]], cited: frozenset[UUID]
) -> CitationScores:
    """1 問の出典の適合率と再現率。引用がなければ、どちらも 0"""
    expected = {block_id for group in expected_groups for block_id in group}
    cited_groups = sum(1 for group in expected_groups if cited.intersection(group))
    return CitationScores(
        precision=len(cited & expected) / len(cited) if cited else 0.0,
        recall=cited_groups / len(expected_groups),
    )


def summarize(measurement: Measurement) -> Summary:
    """失敗は不正解に数えて速度と費用から外し、採点不能は正答率の分母から外す"""
    results = measurement.results
    in_scope = [r for r in results if r.question.kind == "in_scope"]
    out_of_scope = [r for r in results if r.question.kind == "out_of_scope"]
    answered = [r for r in results if r.outcome == "answered"]
    citations = [_citations_of(r) for r in results if r.question.kind == "in_scope"]

    generation = [_generation_cost(r) for r in answered]
    embedding = [_embedding_cost(r, measurement.conditions.index.embedding_model) for r in answered]
    service = [
        g + e if g is not None and e is not None else None
        for g, e in zip(generation, embedding, strict=True)
    ]
    judge = [
        token_cost_usd(
            measurement.conditions.judge.model,
            input_tokens=r.judgement.input_tokens,
            output_tokens=r.judgement.output_tokens,
        )
        for r in answered
        if r.judgement.outcome == "judged"
    ]
    return Summary(
        in_scope=len(in_scope),
        out_of_scope=len(out_of_scope),
        failures=len(results) - len(answered),
        ungraded=sum(1 for r in answered if r.judgement.outcome == "ungraded"),
        citation_precision=fmean(c.precision for c in citations) if citations else None,
        citation_recall=fmean(c.recall for c in citations) if citations else None,
        accuracy=_pass_rate(in_scope),
        refusal_accuracy=_pass_rate(out_of_scope),
        ttft_s=_spread([r.answer.ttft_s for r in answered]),
        completed_s=_spread([r.answer.completed_s for r in answered]),
        generation_cost_usd=_spread(generation),
        embedding_cost_usd=_spread(embedding),
        service_cost_usd=_spread(service),
        judge_cost_usd=_spread(judge),
    )


def _citations_of(result: QuestionResult) -> CitationScores:
    if result.outcome == "failed":
        return CitationScores(precision=0.0, recall=0.0)
    return citation_scores(
        result.question.expected_block_groups, frozenset(result.answer.cited_block_ids)
    )


def _pass_rate(results: Iterable[QuestionResult]) -> Rate:
    verdicts = [
        r.outcome == "answered" and r.judgement.passed
        for r in results
        if r.outcome == "failed" or r.judgement.outcome == "judged"
    ]
    return Rate(passed=sum(verdicts), total=len(verdicts))


def _generation_cost(result: AnsweredResult) -> float | None:
    answer = result.answer
    return token_cost_usd(
        answer.model, input_tokens=answer.input_tokens, output_tokens=answer.output_tokens
    )


def _embedding_cost(result: AnsweredResult, embedding_model: str) -> float | None:
    tokens = result.answer.embedding_input_tokens
    return None if tokens is None else token_cost_usd(embedding_model, input_tokens=tokens)


def _spread(values: Sequence[float | None]) -> Spread | None:
    """1 つでも計測できない値があれば None。残りだけで平均すると、全体の値に見えてしまうため"""
    known = [value for value in values if value is not None]
    if not known or len(known) != len(values):
        return None
    rank = (95 * len(known) + 99) // 100  # 95% の切り上げ（最近順位法）
    return Spread(mean=fmean(known), p95=sorted(known)[rank - 1], count=len(known))
