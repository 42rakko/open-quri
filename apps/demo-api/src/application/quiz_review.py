"""解き直しのユースケース: 未クリアの問題の一覧・1 問ずつの採点・学習の進み具合"""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Literal, Protocol
from uuid import UUID

from py_models import LectureListItem

from src.application.catalog import CatalogService
from src.application.experience import (
    AwardJudge,
    Awards,
    CourseRecord,
    EarnedExperience,
    Level,
    course_question_sets,
    judge_awards,
    level_of,
)
from src.application.quiz import (
    LectureKey,
    QuizDisabledError,
    QuizError,
    QuizNotFoundError,
    QuizQuestionChangedError,
)
from src.application.quiz_clear import ClearState, clear_state
from src.application.quiz_selection import PastAnswer
from src.application.quiz_session import SourceMaterial, SourceMaterialFinder
from src.application.weekly_streak import weekly_streak
from src.quiz_authoring.questions import Question, QuestionSet, YesNo

ReviewReason = Literal["missed", "revised"]


class QuestionNotReviewableError(QuizError):
    """今日解き直せる問題ではない"""


@dataclass(frozen=True)
class QuizReview:
    """解き直しの 1 問への回答。question は答えた時点の問題で、あとで問題を直しても変わらない

    submission_id は画面が回答ごとに作る識別子で、再送を見分けるのに使う。
    """

    submission_id: UUID
    course_slug: str
    lecture_slug: str
    question: Question
    answer: YesNo
    answered_at: datetime

    @property
    def is_correct(self) -> bool:
        return self.answer == self.question.correct_answer

    @property
    def past_answer(self) -> PastAnswer:
        return PastAnswer(
            self.question.question_id, self.answer, self.question.correct_answer, self.answered_at
        )


@dataclass(frozen=True)
class SavedReview:
    """保存した回答と、それで得た経験値"""

    review: QuizReview
    earned: EarnedExperience


class QuizReviewRepository(Protocol):
    async def save(self, review: QuizReview, judge: AwardJudge) -> SavedReview:
        """judge で決めた獲得の記録と一緒に保存する

        同じ提出の回答が既にあれば、judge を呼ばず保存もせず、それを返す。
        """
        ...

    async def find_submission(
        self, course_slug: str, lecture_slug: str, submission_id: UUID
    ) -> SavedReview | None: ...

    async def load_course_record(self, course_slug: str) -> CourseRecord: ...

    async def total_points(self, course_slug: str) -> int:
        """コースで今までに得た経験値の合計"""
        ...

    async def list_activity_times(self) -> tuple[datetime, ...]:
        """すべてのコースの、理解度チェックの提出と解き直しの日時を返す"""
        ...


@dataclass(frozen=True)
class ReviewableQuestion:
    lecture: LectureListItem
    question: Question
    reason: ReviewReason


@dataclass(frozen=True)
class ReviewResult:
    review: QuizReview
    earned: EarnedExperience
    source_material: SourceMaterial | None


@dataclass(frozen=True)
class ReviewCounts:
    """未クリアの問題の数。today は今日解き直せるもの、later は明日からのもの"""

    today: int
    later: int


@dataclass(frozen=True)
class CourseProgress:
    """review_counts は、理解度チェックを使えないコースなら None"""

    course_slug: str
    points: int
    level: Level
    review_counts: ReviewCounts | None


@dataclass(frozen=True)
class LearningProgress:
    weekly_streak: int
    courses: tuple[CourseProgress, ...]


class QuizReviewUseCase:
    def __init__(
        self,
        question_sets: Mapping[LectureKey, QuestionSet],
        reviews: QuizReviewRepository,
        catalog: CatalogService,
        source_materials: SourceMaterialFinder,
        clock: Callable[[], datetime],
    ):
        self._question_sets = question_sets
        self._reviews = reviews
        self._catalog = catalog
        self._source_materials = source_materials
        self._clock = clock

    async def list_reviewable(self, course_slug: str) -> tuple[ReviewableQuestion, ...]:
        """今日解き直せる問題を、講義の順に返す

        Raises:
            QuizNotFoundError: コースがない
            QuizDisabledError: コースで理解度チェックを使えない
        """
        await self._require_enabled(course_slug)
        return tuple(
            ReviewableQuestion(lecture, question, state)
            for lecture, question, state in await self._question_states(course_slug, self._clock())
            if state == "missed" or state == "revised"
        )

    async def answer(
        self,
        course_slug: str,
        lecture_slug: str,
        question_id: UUID,
        answer: YesNo,
        shown_statement: str,
        submission_id: UUID,
    ) -> ReviewResult:
        """未クリアの問題への回答を採点して保存する。保存済みの提出の再送なら、その結果を返す

        Raises:
            QuizNotFoundError: 講義がない
            QuizDisabledError: コースで理解度チェックを使えない
            QuestionNotReviewableError: 今日解き直せる問題ではない
            QuizQuestionChangedError: 受講生が見た問題文が、今の問題文と違う
        """
        if await self._catalog.get_lecture(course_slug, lecture_slug) is None:
            raise QuizNotFoundError(f"Lecture not found: {course_slug}/{lecture_slug}")
        # 保存したあとは解き直せない問題になるので、再送かどうかを先に確かめる
        if saved := await self._reviews.find_submission(course_slug, lecture_slug, submission_id):
            return await self._result(saved)
        await self._require_enabled(course_slug)
        question_sets = course_question_sets(self._question_sets, course_slug)
        question_set = question_sets.get(lecture_slug)
        active = question_set.active_questions if question_set else ()
        question = next((q for q in active if q.question_id == question_id), None)
        if question is None:
            raise QuestionNotReviewableError("この講義で出題していない問題です")
        if shown_statement != question.statement:
            raise QuizQuestionChangedError("答えている間に問題文が変わりました")
        review = QuizReview(
            submission_id=submission_id,
            course_slug=course_slug,
            lecture_slug=lecture_slug,
            question=question,
            answer=answer,
            answered_at=self._clock(),
        )

        def judge(record: CourseRecord) -> Awards:
            # 続けて 2 回送られても 1 回だけ受け付けるように、保存の直前の記録で確かめる
            history = record.answers.get(lecture_slug, ())
            if clear_state(question, history, review.answered_at) not in ("missed", "revised"):
                raise QuestionNotReviewableError("今日解き直せる問題ではありません")
            return judge_awards(question_sets, record, lecture_slug, [review.past_answer])

        return await self._result(await self._reviews.save(review, judge))

    async def get_progress(self) -> LearningProgress:
        now = self._clock()
        courses = []
        for course in await self._catalog.get_courses():
            points = await self._reviews.total_points(course.slug)
            detail = await self._catalog.get_course(course.slug)
            is_disabled = detail is None or detail.quiz_disabled
            counts = None if is_disabled else await self._count(course.slug, now)
            courses.append(CourseProgress(course.slug, points, level_of(points), counts))
        return LearningProgress(
            weekly_streak=weekly_streak(await self._reviews.list_activity_times(), now),
            courses=tuple(courses),
        )

    async def _result(self, saved: SavedReview) -> ReviewResult:
        block_id = saved.review.question.source.block_id
        materials = await self._source_materials.find_visible({block_id})
        return ReviewResult(saved.review, saved.earned, materials.get(block_id))

    async def _count(self, course_slug: str, now: datetime) -> ReviewCounts:
        states = [state for _, _, state in await self._question_states(course_slug, now)]
        return ReviewCounts(
            today=states.count("missed") + states.count("revised"), later=states.count("waiting")
        )

    async def _question_states(
        self, course_slug: str, now: datetime
    ) -> list[tuple[LectureListItem, Question, ClearState]]:
        """コースの出題中の問題と今の状態。講義が受けられなくなっていても含める"""
        question_sets = course_question_sets(self._question_sets, course_slug)
        record = await self._reviews.load_course_record(course_slug)
        return [
            (lecture, question, clear_state(question, record.answers.get(lecture.slug, ()), now))
            for lecture in await self._catalog.get_lectures(course_slug) or ()
            if lecture.slug in question_sets
            for question in question_sets[lecture.slug].active_questions
        ]

    async def _require_enabled(self, course_slug: str) -> None:
        course = await self._catalog.get_course(course_slug)
        if course is None:
            raise QuizNotFoundError(f"Course not found: {course_slug}")
        if course.quiz_disabled:
            raise QuizDisabledError(f"このコースでは理解度チェックを使えません: {course_slug}")
