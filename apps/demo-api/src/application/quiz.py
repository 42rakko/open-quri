"""理解度チェックのユースケース: 出題・採点・受けた記録の読み出し"""

import random
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID, uuid4

from src.application.catalog import CatalogService
from src.application.experience import (
    Awards,
    CourseRecord,
    EarnedExperience,
    course_question_sets,
    judge_awards,
)
from src.application.quiz_selection import QUESTIONS_PER_SESSION, select_questions
from src.application.quiz_session import (
    QuizSession,
    QuizSessionRepository,
    SessionAnswer,
    SourceMaterial,
    SourceMaterialFinder,
)
from src.quiz_authoring.questions import (
    Question,
    QuestionSet,
    QuestionTopic,
    YesNo,
    is_takable,
)

# コースと講義の slug
LectureKey = tuple[str, str]


class QuizError(Exception):
    """理解度チェックの要求に応えられない"""


class QuizNotFoundError(QuizError):
    """講義か、受けた記録がない"""


class QuizDisabledError(QuizError):
    """コースに、受けられる講義が 1 つもない"""


class QuizUnavailableError(QuizError):
    """講義に、受けられるだけの問題がない"""


class InvalidQuizAnswersError(QuizError):
    """送られた回答が、その講義の 10 問への回答になっていない"""


class QuizQuestionChangedError(QuizError):
    """受講生が見た問題文が、答えている間に変わった。問題を取り直して答え直してもらう"""


@dataclass(frozen=True)
class SelectedQuestions:
    topics: tuple[QuestionTopic, ...]
    questions: tuple[Question, ...]


@dataclass(frozen=True)
class SubmittedAnswer:
    """1 問への回答

    answer が None ならスキップ。shown_statement は受講生が見た問題文で、送らない画面なら None。
    """

    question_id: UUID
    answer: YesNo | None
    elapsed_ms: int
    shown_statement: str | None


@dataclass(frozen=True)
class QuizSummary:
    best: QuizSession
    latest: QuizSession
    attempt_count: int


class QuizUseCase:
    def __init__(
        self,
        question_sets: Mapping[LectureKey, QuestionSet],
        sessions: QuizSessionRepository,
        catalog: CatalogService,
        source_materials: SourceMaterialFinder,
        rng: random.Random,
        clock: Callable[[], datetime],
    ):
        self._question_sets = question_sets
        self._sessions = sessions
        self._catalog = catalog
        self._source_materials = source_materials
        self._rng = rng
        self._clock = clock

    async def select_questions(self, course_slug: str, lecture_slug: str) -> SelectedQuestions:
        """
        Raises:
            QuizNotFoundError: 講義がない
            QuizDisabledError: コースで理解度チェックを使えない
            QuizUnavailableError: 講義の問題が足りない
        """
        await self._require_lecture(course_slug, lecture_slug)
        question_set = await self._require_takable(course_slug, lecture_slug)
        history = await self._sessions.list_past_answers(course_slug, lecture_slug)
        questions = select_questions(question_set, history, self._rng)
        return SelectedQuestions(question_set.topics, tuple(questions))

    async def submit(
        self,
        course_slug: str,
        lecture_slug: str,
        answers: Sequence[SubmittedAnswer],
        submission_id: UUID | None,
    ) -> QuizSession:
        """回答を採点し、受けた記録として保存する。保存済みの提出の再送なら、その記録を返す

        Raises:
            QuizNotFoundError: 講義がない
            QuizDisabledError: コースで理解度チェックを使えない
            QuizUnavailableError: 講義の問題が足りない
            InvalidQuizAnswersError: 10 問でないか、重複か、出題中でない問題がある
            QuizQuestionChangedError: 受講生が見た問題文が、今の問題文と違う
        """
        await self._require_lecture(course_slug, lecture_slug)
        # 保存したあとで問題が変わっても再送に応えられるように、問題を調べる前に確かめる
        if submission_id is not None and (
            saved := await self._sessions.find_submission(course_slug, lecture_slug, submission_id)
        ):
            return saved
        question_set = await self._require_takable(course_slug, lecture_slug)
        if len(answers) != QUESTIONS_PER_SESSION:
            raise InvalidQuizAnswersError(
                f"回答は {QUESTIONS_PER_SESSION} 問必要です（{len(answers)} 問）"
            )
        if len({a.question_id for a in answers}) != len(answers):
            raise InvalidQuizAnswersError("同じ問題への回答が 2 つ以上あります")
        active = {q.question_id: q for q in question_set.active_questions}
        if not all(a.question_id in active for a in answers):
            raise InvalidQuizAnswersError("この講義で出題していない問題への回答があります")
        if any(a.shown_statement not in (None, active[a.question_id].statement) for a in answers):
            raise QuizQuestionChangedError("答えている間に問題文が変わりました")
        session = QuizSession(
            session_id=uuid4(),
            course_slug=course_slug,
            lecture_slug=lecture_slug,
            submission_id=submission_id,
            created_at=self._clock(),
            topics=question_set.topics,
            answers=tuple(
                SessionAnswer(active[a.question_id], a.answer, a.elapsed_ms) for a in answers
            ),
        )

        def judge(record: CourseRecord) -> Awards:
            question_sets = course_question_sets(self._question_sets, course_slug)
            return judge_awards(question_sets, record, lecture_slug, session.past_answers)

        return await self._sessions.save(session, judge)

    async def find_earned(self, session: QuizSession) -> EarnedExperience:
        """その提出で得た経験値。あとで問題や記録が変わっても、受けたときの値を返す"""
        return await self._sessions.find_earned(session.session_id)

    async def list_sessions(self, course_slug: str, lecture_slug: str) -> tuple[QuizSession, ...]:
        """受けた記録を新しい順に返す

        Raises:
            QuizNotFoundError: 講義がない
        """
        await self._require_lecture(course_slug, lecture_slug)
        return await self._sessions.list_for_lecture(course_slug, lecture_slug)

    async def get_session(self, session_id: UUID) -> QuizSession:
        """
        Raises:
            QuizNotFoundError: 記録がない
        """
        session = await self._sessions.find(session_id)
        if session is None:
            raise QuizNotFoundError(f"Session not found: {session_id}")
        return session

    async def find_source_materials(self, session: QuizSession) -> Mapping[UUID, SourceMaterial]:
        """記録にある根拠のブロックの ID ごとに、受講生が開ける教材を返す"""
        return await self._source_materials.find_visible(
            {a.question.source.block_id for a in session.answers}
        )

    async def summarize(self, course_slug: str, lecture_slug: str) -> QuizSummary | None:
        """講義の成績のまとめ。まだ受けていなければ None

        Raises:
            QuizNotFoundError: 講義がない
        """
        sessions = await self.list_sessions(course_slug, lecture_slug)
        if not sessions:
            return None
        # 同じ点なら新しいほうを最高点の回とする（sessions は新しい順）
        best = max(sessions, key=lambda s: s.score)
        return QuizSummary(best=best, latest=sessions[0], attempt_count=len(sessions))

    async def _require_lecture(self, course_slug: str, lecture_slug: str) -> None:
        if await self._catalog.get_lecture(course_slug, lecture_slug) is None:
            raise QuizNotFoundError(f"Lecture not found: {course_slug}/{lecture_slug}")

    async def _require_takable(self, course_slug: str, lecture_slug: str) -> QuestionSet:
        course = await self._catalog.get_course(course_slug)
        if course is None or course.quiz_disabled:
            raise QuizDisabledError(f"このコースでは理解度チェックを使えません: {course_slug}")
        question_set = self._question_sets.get((course_slug, lecture_slug))
        if question_set is None or not is_takable(question_set):
            raise QuizUnavailableError(
                f"理解度チェックの問題が足りません: {course_slug}/{lecture_slug}"
            )
        return question_set
