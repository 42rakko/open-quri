"""問題の候補。生成しただけで人が確認していないので、受講生には出さない"""

from typing import Literal, Self
from uuid import UUID

from pydantic import model_validator

from src.quiz_authoring.files import Document

# 契約（QuizAnswerInput.answer）の値にそろえる
YesNo = Literal["yes", "no"]


class QuestionSource(Document):
    """根拠のブロック。索引を引かなくても確認できるように、本文も持つ"""

    block_id: UUID
    material_title: str
    page_number: int
    content: str


class QuestionCandidate(Document):
    """問題の候補

    closed_book_answer は、教材を見せずにモデルが答えた結果。形式が違って読めなければ None。
    """

    question_id: UUID
    topic_slug: str
    source: QuestionSource
    statement: str
    correct_answer: YesNo
    explanation: str
    closed_book_answer: YesNo | None


class CandidateSet(Document):
    course_slug: str
    lecture_slug: str
    model: str
    candidates: tuple[QuestionCandidate, ...]

    @model_validator(mode="after")
    def _reject_repeated_ids(self) -> Self:
        if len({c.question_id for c in self.candidates}) != len(self.candidates):
            raise ValueError("問題の ID が重複しています")
        return self
