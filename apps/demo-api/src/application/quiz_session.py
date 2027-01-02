"""理解度チェックを受けた記録"""

from collections.abc import Collection, Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol
from uuid import UUID

from src.application.experience import AwardJudge, EarnedExperience
from src.application.quiz_selection import PastAnswer
from src.quiz_authoring.questions import Question, QuestionTopic, YesNo


@dataclass(frozen=True)
class SessionAnswer:
    """1 問への回答。question は受けた時点の問題で、あとで問題を直しても変わらない"""

    question: Question
    answer: YesNo | None
    elapsed_ms: int

    @property
    def is_skipped(self) -> bool:
        return self.answer is None

    @property
    def is_correct(self) -> bool:
        return self.answer == self.question.correct_answer


@dataclass(frozen=True)
class TopicResult:
    topic: QuestionTopic
    correct_count: int
    total_count: int


@dataclass(frozen=True)
class QuizSession:
    """1 回分の回答。topics は受けた時点の講義のトピック

    submission_id は画面が提出ごとに作る識別子で、再送を見分けるのに使う。送らない画面なら None。
    """

    session_id: UUID
    course_slug: str
    lecture_slug: str
    submission_id: UUID | None
    created_at: datetime
    topics: tuple[QuestionTopic, ...]
    answers: tuple[SessionAnswer, ...]

    @property
    def score(self) -> int:
        return sum(a.is_correct for a in self.answers)

    @property
    def total_elapsed_ms(self) -> int:
        return sum(a.elapsed_ms for a in self.answers)

    @property
    def past_answers(self) -> tuple[PastAnswer, ...]:
        return tuple(
            PastAnswer(a.question.question_id, a.answer, a.question.correct_answer, self.created_at)
            for a in self.answers
        )

    @property
    def topic_results(self) -> tuple[TopicResult, ...]:
        """出題したトピックごとの正答数。講義のトピックの順に並べる"""
        results = []
        for topic in self.topics:
            answers = [a for a in self.answers if a.question.topic_slug == topic.slug]
            if answers:
                results.append(TopicResult(topic, sum(a.is_correct for a in answers), len(answers)))
        return tuple(results)


@dataclass(frozen=True)
class SourceMaterial:
    """問題の根拠がある教材。受けた記録にない、索引から引く項目だけを持つ"""

    material_id: UUID
    media_type: str


class SourceMaterialFinder(Protocol):
    async def find_visible(self, block_ids: Collection[UUID]) -> Mapping[UUID, SourceMaterial]:
        """ブロックの ID ごとの教材を返す。今の索引にないものと、受講生に非公開のものは含めない"""
        ...


class QuizSessionRepository(Protocol):
    async def save(self, session: QuizSession, judge: AwardJudge) -> QuizSession:
        """judge で決めた獲得の記録と一緒に保存し、保存した記録を返す

        同じ提出の記録が既にあれば、保存せずそれを返す。
        """
        ...

    async def find_earned(self, session_id: UUID) -> EarnedExperience:
        """その提出で得た経験値を返す"""
        ...

    async def find_submission(
        self, course_slug: str, lecture_slug: str, submission_id: UUID
    ) -> QuizSession | None: ...

    async def find(self, session_id: UUID) -> QuizSession | None: ...

    async def list_for_lecture(
        self, course_slug: str, lecture_slug: str
    ) -> tuple[QuizSession, ...]:
        """講義の記録を新しい順に返す"""
        ...

    async def list_past_answers(
        self, course_slug: str, lecture_slug: str
    ) -> tuple[PastAnswer, ...]:
        """講義の問題への過去の回答を、解き直しも含めて古い順に返す"""
        ...
