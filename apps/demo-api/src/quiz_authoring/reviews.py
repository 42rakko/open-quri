"""問題の候補を、人が 1 問ずつ確認する作業"""

import random
from collections import Counter
from collections.abc import Sequence
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import Field

from src.quiz_authoring.candidates import QuestionCandidate, YesNo
from src.quiz_authoring.files import Document

RejectionReason = Literal["wrong_answer", "ambiguous", "not_self_contained", "trivial", "other"]
REJECTION_REASONS: dict[RejectionReason, str] = {
    "wrong_answer": "正解か解説が誤っている",
    "ambiguous": "あいまいで、答えが 1 つに決まらない",
    "not_self_contained": "問題文だけでは意味が通じない",
    "trivial": "学ぶ内容ではない、または細かすぎる",
    "other": "その他",
}
_ANSWER_LABELS: dict[YesNo, str] = {"yes": "はい", "no": "いいえ"}


class Usable(Document):
    kind: Literal["usable"]


class Rejected(Document):
    kind: Literal["rejected"]
    reason: RejectionReason


class Review(Document):
    """1 問の確認。確認したときの問題文と正解も持ち、あとで変わった問題には当てはめない"""

    question_id: UUID
    statement: str
    correct_answer: YesNo
    verdict: Annotated[Usable | Rejected, Field(discriminator="kind")]

    @classmethod
    def of(cls, candidate: QuestionCandidate, verdict: Usable | Rejected) -> Self:
        return cls(
            question_id=candidate.question_id,
            statement=candidate.statement,
            correct_answer=candidate.correct_answer,
            verdict=verdict,
        )


def unreviewed(
    candidates: Sequence[QuestionCandidate], reviews: Sequence[Review], *, seed: int
) -> list[QuestionCandidate]:
    """まだ確認していない問題。途中までの使える割合が全体の目安になるように混ぜる"""
    shuffled = random.Random(seed).sample(candidates, len(candidates))
    return [c for c, verdict in _with_verdicts(shuffled, reviews) if verdict is None]


def usable_candidates(
    candidates: Sequence[QuestionCandidate], reviews: Sequence[Review]
) -> list[QuestionCandidate]:
    return [
        c
        for c, verdict in _with_verdicts(candidates, reviews)
        if verdict is not None and verdict.kind == "usable"
    ]


def render_for_review(candidate: QuestionCandidate) -> str:
    match candidate.closed_book_answer:
        case None:
            closed_book = "答えを読めなかった"
        case candidate.correct_answer:
            closed_book = "正解できた"
        case _:
            closed_book = "正解できなかった"
    source = candidate.source
    return (
        f"[根拠] {source.material_title} p.{source.page_number}\n{source.content}\n\n"
        f"[問題]（トピック: {candidate.topic_slug}）\n{candidate.statement}\n\n"
        f"正解: {_ANSWER_LABELS[candidate.correct_answer]}\n"
        f"解説: {candidate.explanation}\n"
        f"教材なしのモデル: {closed_book}"
    )


def summarize_reviews(candidates: Sequence[QuestionCandidate], reviews: Sequence[Review]) -> str:
    """使える割合、捨てた理由、トピックごとの使える問題の数"""
    judged = [(c, verdict) for c, verdict in _with_verdicts(candidates, reviews) if verdict]
    usable = [c for c, verdict in judged if verdict.kind == "usable"]
    reasons = Counter(verdict.reason for _, verdict in judged if verdict.kind == "rejected")
    counts = Counter((c.topic_slug, c.correct_answer) for c in usable)

    rate = f"（{len(usable) / len(judged):.0%}）" if judged else ""
    lines = [
        f"使える: {len(usable)}/{len(judged)} 問{rate}",
        f"未確認: {len(candidates) - len(judged)} 問",
        *(["使わない理由:"] if reasons else []),
        *(f"  {REJECTION_REASONS[reason]}: {n} 問" for reason, n in reasons.most_common()),
        "トピックごとの使える問題:",
        *(
            f"  {slug}: はい {counts[slug, 'yes']}、いいえ {counts[slug, 'no']}"
            for slug in dict.fromkeys(c.topic_slug for c in candidates)
        ),
    ]
    return "\n".join(lines)


def _with_verdicts(
    candidates: Sequence[QuestionCandidate], reviews: Sequence[Review]
) -> list[tuple[QuestionCandidate, Usable | Rejected | None]]:
    verdicts = {(r.question_id, r.statement, r.correct_answer): r.verdict for r in reviews}
    return [(c, verdicts.get((c.question_id, c.statement, c.correct_answer))) for c in candidates]
