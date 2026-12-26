"""集計を、docs/ にそのまま貼れる Markdown の表にする"""

from collections.abc import Callable

from src.evaluation.results import Measurement
from src.evaluation.summary import Rate, Spread, Summary, summarize

_NO_TARGET = "対象なし"
_NOT_MEASURED = "未計測"


def format_report(measurement: Measurement, *, human_agreement: Rate | None = None) -> str:
    """測定の条件と集計を表にする。教材の本文と回答は含めない"""
    conditions = measurement.conditions
    summary = summarize(measurement)
    answers = [r.answer for r in measurement.results if r.outcome == "answered"]
    rows = [
        ("測定日時", conditions.measured_at.isoformat(timespec="seconds")),
        ("回答のモデル", ", ".join(sorted({a.model for a in answers})) or _NO_TARGET),
        ("Judge のモデル", conditions.judge.model),
        ("コミット", conditions.commit),
        ("質問セットの SHA-256", conditions.question_set_sha256),
        ("索引の配布原本の SHA-256", conditions.index.source_index_sha256),
        *_summary_rows(summary),
    ]
    if human_agreement is not None:
        rows.append(("Judge と人手採点の一致率", _rate(human_agreement)))
    return "\n".join(["| 項目 | 値 |", "|---|---|", *(f"| {k} | {v} |" for k, v in rows)])


def _summary_rows(summary: Summary) -> list[tuple[str, str]]:
    return [
        (
            "質問数",
            f"{summary.in_scope + summary.out_of_scope}"
            f"（in_scope {summary.in_scope}、out_of_scope {summary.out_of_scope}）",
        ),
        ("失敗（エラー・タイムアウト）", f"{summary.failures} 件"),
        ("採点不能", f"{summary.ungraded} 件"),
        ("正答率", _rate(summary.accuracy)),
        ("回答拒否の正答率", _rate(summary.refusal_accuracy)),
        ("出典の適合率", _percent(summary.citation_precision)),
        ("出典の再現率", _percent(summary.citation_recall)),
        ("TTFT", _spread(summary.ttft_s, _seconds, missing=_NO_TARGET)),
        ("回答完了までの時間", _spread(summary.completed_s, _seconds, missing=_NO_TARGET)),
        ("費用: 1 質問あたり（Judge を除く）", _cost(summary.service_cost_usd)),
        ("費用: 回答の生成", _cost(summary.generation_cost_usd)),
        ("費用: 検索の埋め込み", _cost(summary.embedding_cost_usd)),
        ("費用: Judge", _cost(summary.judge_cost_usd)),
    ]


def _percent(value: float | None) -> str:
    return _NO_TARGET if value is None else f"{value:.1%}"


def _rate(rate: Rate) -> str:
    if rate.value is None:
        return _NO_TARGET
    return f"{rate.value:.1%}（{rate.passed}/{rate.total}）"


def _seconds(value: float) -> str:
    return f"{value:.2f} 秒"


def _dollars(value: float) -> str:
    return f"${value:.6f}"


def _cost(spread: Spread | None) -> str:
    return _spread(spread, _dollars, missing=_NOT_MEASURED)


def _spread(spread: Spread | None, show: Callable[[float], str], *, missing: str) -> str:
    if spread is None:
        return missing
    return f"平均 {show(spread.mean)}、p95 {show(spread.p95)}（{spread.count} 問）"
