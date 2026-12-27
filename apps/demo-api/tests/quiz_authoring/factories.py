"""問題づくりのテスト用の組み立て"""

from uuid import UUID

from src.quiz_authoring.blind_answers import BlindAnswer
from src.quiz_authoring.candidates import (
    CandidateSet,
    QuestionCandidate,
    QuestionSource,
    YesNo,
)
from src.quiz_authoring.questions import Question, QuestionSet, QuestionTopic
from src.quiz_authoring.reviews import Rejected, RejectionReason, Review, Usable
from src.quiz_authoring.source_blocks import SourceBlock, question_id_for
from src.quiz_authoring.topics import LectureTopics, PageRange, TopicPages, TopicPlan

SLIDES = UUID("10000000-0000-4000-8000-000000000001")
WORKBOOK = UUID("10000000-0000-4000-8000-000000000002")


def block_id(number: int) -> UUID:
    return UUID(int=number)


def long_text(subject: str) -> str:
    """問題を作れる長さの、subject ごとに違う本文"""
    return "".join(f"{subject}の{i}番目の性質は{subject}{i * i}である。" for i in range(30))


def topic(slug: str, first: int, last: int, material: UUID = SLIDES) -> TopicPlan:
    pages = TopicPages(material_id=material, ranges=(PageRange(first=first, last=last),))
    return TopicPlan(slug=slug, name=f"{slug} の名前", pages=(pages,))


def lecture_topics(*, has_validation_set: bool = False) -> LectureTopics:
    """1〜10、11〜20、21〜30 ページをトピック a、b、c とする講義"""
    return LectureTopics(
        course_slug="ai",
        lecture_slug="lec-01",
        has_validation_set=has_validation_set,
        topics=(topic("a", 1, 10), topic("b", 11, 20), topic("c", 21, 30)),
    )


def source(number: int, topic_slug: str = "a") -> SourceBlock:
    return SourceBlock(
        block_id=block_id(number),
        topic_slug=topic_slug,
        material_title="講義資料",
        page_number=number,
        content=f"{number} の本文",
    )


def candidate(
    number: int, topic_slug: str = "a", correct_answer: YesNo = "yes", **overrides: object
) -> QuestionCandidate:
    fields: dict[str, object] = {
        "question_id": question_id_for(block_id(number)),
        "topic_slug": topic_slug,
        "source": QuestionSource(
            block_id=block_id(number),
            material_title="講義資料",
            page_number=number,
            content=f"{number} の本文",
        ),
        "statement": f"{number} の問題文",
        "correct_answer": correct_answer,
        "explanation": f"{number} の解説",
        "closed_book_answer": "yes",
    }
    return QuestionCandidate(**(fields | overrides))


def candidate_set(*candidates: QuestionCandidate) -> CandidateSet:
    return CandidateSet(
        course_slug="ai", lecture_slug="lec-01", model="fake-model", candidates=candidates
    )


def question(
    number: int, topic_slug: str = "a", correct_answer: YesNo = "yes", **overrides: object
) -> Question:
    """確認済みの問題"""
    fields = candidate(number, topic_slug, correct_answer).model_dump(
        exclude={"closed_book_answer"}
    )
    return Question(**(fields | overrides))


def question_set(
    *questions: Question, course_slug: str = "ai", lecture_slug: str = "lec-01"
) -> QuestionSet:
    """トピック a、b、c の講義の問題"""
    return QuestionSet(
        course_slug=course_slug,
        lecture_slug=lecture_slug,
        topics=tuple(QuestionTopic(slug=s, name=f"{s} の名前") for s in ("a", "b", "c")),
        questions=questions,
    )


def answer_to(question: QuestionCandidate, answer: YesNo = "yes") -> BlindAnswer:
    return BlindAnswer(
        question_id=question.question_id, statement=question.statement, answer=answer
    )


def usable(question: QuestionCandidate) -> Review:
    return Review.of(question, Usable(kind="usable"))


def rejected(question: QuestionCandidate, reason: RejectionReason = "wrong_answer") -> Review:
    return Review.of(question, Rejected(kind="rejected", reason=reason))
