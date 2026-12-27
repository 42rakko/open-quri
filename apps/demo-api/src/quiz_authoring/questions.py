"""人が確認した問題のファイル。出題用と検証用で同じ形式を使う"""

from collections import Counter
from uuid import UUID

from src.quiz_authoring.candidates import QuestionSource, YesNo
from src.quiz_authoring.files import Document

# 1 回に 1 トピックから最大 4 問を出すので、これより少ないと受けられない
_MIN_QUESTIONS_PER_TOPIC = 4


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


class QuestionSet(Document):
    course_slug: str
    lecture_slug: str
    topics: tuple[QuestionTopic, ...]
    questions: tuple[Question, ...]


def topics_short_of_questions(question_set: QuestionSet) -> dict[str, int]:
    """理解度チェックを受けられる数に届かないトピックの名前と、いまの問題の数"""
    counts = Counter(q.topic_slug for q in question_set.questions)
    return {
        topic.name: counts[topic.slug]
        for topic in question_set.topics
        if counts[topic.slug] < _MIN_QUESTIONS_PER_TOPIC
    }
