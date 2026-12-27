"""理解度チェックに出す 10 問の選び方

どのトピックにも 3 問か 4 問を割り当て、その枠の中では、まだ出していない問題、直近に間違えたか
スキップした問題、直近に正解した問題の順に選ぶ。
"""

import random
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from src.quiz_authoring.questions import Question, QuestionSet, YesNo

QUESTIONS_PER_SESSION = 10


@dataclass(frozen=True)
class PastAnswer:
    """1 つの問題への過去の回答

    answer が None ならスキップ。correct_answer は答えた時点の正解で、今の正解とは違うことがある。
    """

    question_id: UUID
    answer: YesNo | None
    correct_answer: YesNo
    answered_at: datetime


def select_questions(
    question_set: QuestionSet, history: Sequence[PastAnswer], rng: random.Random
) -> list[Question]:
    """受けられる講義（is_takable）の問題から 10 問を選ぶ。history は古い順に渡す"""
    first = {past.question_id: past for past in reversed(history)}
    latest = {past.question_id: past for past in history}
    quotas = _topic_quotas(question_set, first, rng)
    selected = [
        question
        for topic_slug, quota in quotas.items()
        for question in _select_in_topic(
            [q for q in question_set.active_questions if q.topic_slug == topic_slug],
            quota,
            latest,
            rng,
        )
    ]
    rng.shuffle(selected)
    return selected


def _topic_quotas(
    question_set: QuestionSet, first: dict[UUID, PastAnswer], rng: random.Random
) -> dict[str, int]:
    """トピックごとの問題の数。割り切れない分は、初見の回答が少ないトピックから足す"""
    first_answers = Counter(
        q.topic_slug
        for q in question_set.questions
        if q.state != "invalid" and _is_usable_first_answer(q, first.get(q.question_id))
    )
    slugs = [topic.slug for topic in question_set.topics]
    rng.shuffle(slugs)
    slugs.sort(key=lambda slug: first_answers[slug])
    quota, extra = divmod(QUESTIONS_PER_SESSION, len(slugs))
    return {slug: quota + (i < extra) for i, slug in enumerate(slugs)}


def _is_usable_first_answer(question: Question, first: PastAnswer | None) -> bool:
    """理解度の推定に使える初見の回答か。スキップと、あとで正解を変えた問題への回答は使わない"""
    return (
        first is not None
        and first.answer is not None
        and first.correct_answer == question.correct_answer
    )


def _select_in_topic(
    questions: Iterable[Question],
    quota: int,
    latest: dict[UUID, PastAnswer],
    rng: random.Random,
) -> list[Question]:
    unseen: list[Question] = []
    weak: list[Question] = []
    correct: list[Question] = []
    for question in questions:
        past = latest.get(question.question_id)
        if past is None:
            unseen.append(question)
        elif past.answer != question.correct_answer:
            weak.append(question)
        else:
            correct.append(question)
    # 同じ順位の中では、いつも同じ問題に偏らないように無作為に選ぶ
    for group in (unseen, weak, correct):
        rng.shuffle(group)
    correct.sort(key=lambda q: latest[q.question_id].answered_at)
    selected = _balance_answers(unseen, quota)
    return selected + [*weak, *correct][: quota - len(selected)]


def _balance_answers(questions: Sequence[Question], count: int) -> list[Question]:
    """「はい」と「いいえ」ができるだけ同じ数になるように、最大 count 問を選ぶ

    正解が片方に偏ると、同じ答えを続けるだけで「理解している」になるため。
    """
    yes = [q for q in questions if q.correct_answer == "yes"]
    no = [q for q in questions if q.correct_answer == "no"]
    # 残りが多いほうから 1 問ずつ交互に取る。多いほうを先にすると、次に受けるときも数がそろいやすい
    major, minor = (yes, no) if len(yes) > len(no) else (no, yes)
    if len(yes) == len(no) and questions and questions[0].correct_answer == "yes":
        major, minor = yes, no
    paired = [q for pair in zip(major, minor, strict=False) for q in pair]
    return [*paired, *major[len(minor) :]][:count]
