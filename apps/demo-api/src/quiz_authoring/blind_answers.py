"""正解を見ずに問題に答える作業

確認の作業をすると正解を知ってしまい、その人の初見の回答は二度と取れなくなる。
そこで、確認の前に答えてもらい、理解度の推定の検証に使う。
"""

import random
from collections.abc import Sequence
from uuid import UUID

from src.quiz_authoring.candidates import QuestionCandidate, YesNo
from src.quiz_authoring.files import Document


class BlindAnswer(Document):
    """1 問への回答。問題文が変わったら別の問題への回答なので、答えた問題文も持つ"""

    question_id: UUID
    statement: str
    answer: YesNo


def unanswered(
    candidates: Sequence[QuestionCandidate], answers: Sequence[BlindAnswer], *, seed: int
) -> list[QuestionCandidate]:
    """まだ答えていない問題。同じ話題が続いて答えの手がかりにならないように混ぜる"""
    done = {(a.question_id, a.statement) for a in answers}
    shuffled = random.Random(seed).sample(candidates, len(candidates))
    return [c for c in shuffled if (c.question_id, c.statement) not in done]


def render_for_answer(candidate: QuestionCandidate) -> str:
    return candidate.statement
