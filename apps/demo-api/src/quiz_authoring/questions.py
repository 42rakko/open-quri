"""人が確認した問題のファイル。出題用と検証用で同じ形式を使う"""

from collections import Counter
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import Field, model_validator

from src.quiz_authoring.candidates import QuestionSource, YesNo
from src.quiz_authoring.files import Document

# 1 回に 1 トピックから最大 4 問を出すので、これより少ないと受けられない
_MIN_QUESTIONS_PER_TOPIC = 4
# 「はい」と「いいえ」は同じ数にする。問題の数が奇数のときだけ 1 問の差が残る
_MAX_ANSWER_DIFFERENCE = 1
_TOPICS_PER_LECTURE = 3

# 出題中・出題終了・無効。一度出した問題は、過去の回答と照らせるように、ファイルから消さず状態を変える。
# 出題終了は、もう出さないが過去の回答は使い続ける。無効は、誤りが見つかったので過去の回答も使わない
QuestionState = Literal["active", "retired", "invalid"]


class QuestionTopic(Document):
    slug: str
    name: str


class Question(Document):
    question_id: UUID
    topic_slug: str
    statement: str
    correct_answer: YesNo
    explanation: str
    source: QuestionSource
    state: QuestionState = "active"


class QuestionSet(Document):
    course_slug: str
    lecture_slug: str
    topics: Annotated[
        tuple[QuestionTopic, ...],
        Field(min_length=_TOPICS_PER_LECTURE, max_length=_TOPICS_PER_LECTURE),
    ]
    questions: tuple[Question, ...]

    @model_validator(mode="after")
    def _reject_inconsistent_references(self) -> Self:
        topic_slugs = {topic.slug for topic in self.topics}
        if len(topic_slugs) != len(self.topics):
            raise ValueError("トピックの slug が重複しています")
        if len({q.question_id for q in self.questions}) != len(self.questions):
            raise ValueError("問題の ID が重複しています")
        if unknown := {q.topic_slug for q in self.questions} - topic_slugs:
            raise ValueError(f"トピックが定義されていません: {'、'.join(sorted(unknown))}")
        return self

    @property
    def active_questions(self) -> tuple[Question, ...]:
        """出題中の問題"""
        return tuple(q for q in self.questions if q.state == "active")


def topics_short_of_questions(question_set: QuestionSet) -> dict[str, int]:
    """理解度チェックを受けられる数に届かないトピックの名前と、いまの出題中の問題の数"""
    counts = Counter(q.topic_slug for q in question_set.active_questions)
    return {
        topic.name: counts[topic.slug]
        for topic in question_set.topics
        if counts[topic.slug] < _MIN_QUESTIONS_PER_TOPIC
    }


def is_takable(question_set: QuestionSet) -> bool:
    """理解度チェックを受けられるだけの問題があり、どのトピックでも正解が偏っていないか"""
    if topics_short_of_questions(question_set):
        return False
    counts = Counter((q.topic_slug, q.correct_answer) for q in question_set.active_questions)
    return all(
        abs(counts[topic.slug, "yes"] - counts[topic.slug, "no"]) <= _MAX_ANSWER_DIFFERENCE
        for topic in question_set.topics
    )
