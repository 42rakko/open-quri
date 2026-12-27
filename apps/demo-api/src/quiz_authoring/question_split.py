"""確認済みの問題を、出題用と検証用に分ける

正解が偏ると、すべて「はい」と答えるだけで「理解している」になる。そこで「はい」と「いいえ」を
1 問ずつの対にして数え、どちらの組でも、トピックごとに同じ数にする。
"""

import random
from collections.abc import Sequence
from dataclasses import dataclass

from src.quiz_authoring.candidates import QuestionCandidate
from src.quiz_authoring.questions import Question, QuestionSet, QuestionTopic
from src.quiz_authoring.topics import LectureTopics

# 1 トピック 8 問。推定の判定の決まりは、この数を前提にしている
_QUIZ_PAIRS = 4
# 検証用は 1 トピック 8 問。足りなければ 6 問、それでも足りなければ作らない
_VALIDATION_PAIRS = (4, 3)

_Pair = tuple[QuestionCandidate, QuestionCandidate]


@dataclass(frozen=True)
class QuestionSplit:
    quiz: QuestionSet
    validation: QuestionSet | None


def split_questions(
    usable: Sequence[QuestionCandidate], topics: LectureTopics, *, seed: int
) -> QuestionSplit:
    rng = random.Random(seed)
    pairs = {topic.slug: _shuffled_pairs(usable, topic.slug, rng) for topic in topics.topics}
    validation_pairs = (
        _affordable_validation_pairs(min(map(len, pairs.values())))
        if topics.has_validation_set
        else 0
    )
    quiz = [p for ps in pairs.values() for p in ps[:_QUIZ_PAIRS]]
    validation = [
        p for ps in pairs.values() for p in ps[_QUIZ_PAIRS : _QUIZ_PAIRS + validation_pairs]
    ]
    return QuestionSplit(
        quiz=_question_set(topics, quiz),
        validation=_question_set(topics, validation) if validation else None,
    )


def _shuffled_pairs(
    usable: Sequence[QuestionCandidate], topic_slug: str, rng: random.Random
) -> list[_Pair]:
    in_topic = [c for c in usable if c.topic_slug == topic_slug]
    yes = [c for c in in_topic if c.correct_answer == "yes"]
    no = [c for c in in_topic if c.correct_answer == "no"]
    rng.shuffle(yes)
    rng.shuffle(no)
    # 数が違えば、多いほうの余りを使わない
    return list(zip(yes, no, strict=False))


def _affordable_validation_pairs(pairs_per_topic: int) -> int:
    return next((n for n in _VALIDATION_PAIRS if pairs_per_topic >= _QUIZ_PAIRS + n), 0)


def _question_set(topics: LectureTopics, pairs: Sequence[_Pair]) -> QuestionSet:
    return QuestionSet(
        course_slug=topics.course_slug,
        lecture_slug=topics.lecture_slug,
        topics=tuple(QuestionTopic(slug=t.slug, name=t.name) for t in topics.topics),
        questions=tuple(
            Question(
                question_id=c.question_id,
                topic_slug=c.topic_slug,
                statement=c.statement,
                correct_answer=c.correct_answer,
                explanation=c.explanation,
                source=c.source,
            )
            for pair in pairs
            for c in pair
        ),
    )
