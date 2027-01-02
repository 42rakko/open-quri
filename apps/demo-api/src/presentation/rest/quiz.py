"""理解度チェック API ルート"""

from collections.abc import Iterable, Mapping
from uuid import UUID

from fastapi import APIRouter, Request, status
from fastapi.responses import JSONResponse
from py_models import (
    Citation,
    ErrorResponse,
    QuestionTopicRef,
    QuizAnswerResult,
    QuizQuestionItem,
    QuizSessionListItem,
    QuizSessionResponse,
    QuizSummaryResponse,
    SubmitQuizRequest,
    TopicName,
    TopicScore,
)
from py_models.generated.models import (
    Answer,
    CitationDocumentType,
    CorrectAnswer,
    DisplayLocale,
    Locale,
    QuestionType,
    SourceType,
)

from src.application.quiz import (
    InvalidQuizAnswersError,
    QuizDisabledError,
    QuizError,
    QuizNotFoundError,
    QuizQuestionChangedError,
    QuizUnavailableError,
    SubmittedAnswer,
)
from src.application.quiz_session import QuizSession, SessionAnswer, SourceMaterial, TopicResult
from src.presentation.rest.dependencies import QuizUseCaseDep
from src.quiz_authoring.candidates import QuestionSource
from src.quiz_authoring.questions import QuestionTopic

router = APIRouter(tags=["quiz"])

_STATUS_CODES: dict[type[QuizError], int] = {
    QuizNotFoundError: status.HTTP_404_NOT_FOUND,
    QuizDisabledError: status.HTTP_403_FORBIDDEN,
    QuizUnavailableError: status.HTTP_422_UNPROCESSABLE_CONTENT,
    InvalidQuizAnswersError: status.HTTP_422_UNPROCESSABLE_CONTENT,
    QuizQuestionChangedError: status.HTTP_422_UNPROCESSABLE_CONTENT,
}
# 画面が同じ状態コードのほかのエラーと見分けて、専用の案内を出すもの
_ERROR_CODES: dict[type[QuizError], str] = {
    QuizDisabledError: "quiz_disabled",
    QuizQuestionChangedError: "quiz_question_changed",
}


async def quiz_error_handler(_request: Request, exc: QuizError) -> JSONResponse:
    """QuizError を契約の ErrorResponse に変換する"""
    body = ErrorResponse(detail=str(exc), error_code=_ERROR_CODES.get(type(exc)))
    return JSONResponse(
        status_code=_STATUS_CODES[type(exc)], content=body.model_dump(exclude_none=True)
    )


@router.get("/v1/courses/{course_slug}/lectures/{lecture_slug}/quiz/questions")
async def fetch_quiz_questions(
    course_slug: str, lecture_slug: str, quiz: QuizUseCaseDep
) -> list[QuizQuestionItem]:
    """出題する 10 問を取得する。正解は返さない"""
    selected = await quiz.select_questions(course_slug, lecture_slug)
    return [
        QuizQuestionItem(
            id=q.question_id,
            question_text=q.statement,
            locale=DisplayLocale("ja"),
            question_type=QuestionType.yes_no,
            topics=_topic_refs(selected.topics, q.topic_slug),
        )
        for q in selected.questions
    ]


@router.post(
    "/v1/courses/{course_slug}/lectures/{lecture_slug}/quiz/sessions",
    status_code=status.HTTP_201_CREATED,
    # 引用の document_id は省略と null で意味が違う（null は開けない教材）ので、設定した項目だけを返す
    response_model_exclude_unset=True,
)
async def submit_quiz_session(
    course_slug: str, lecture_slug: str, request: SubmitQuizRequest, quiz: QuizUseCaseDep
) -> QuizSessionResponse:
    """回答を採点して保存し、結果を返す"""
    answers = [
        SubmittedAnswer(
            question_id=a.question_id,
            answer=a.answer.value if a.answer else None,
            elapsed_ms=a.elapsed_ms,
            shown_statement=a.question_text,
        )
        for a in request.answers
    ]
    session = await quiz.submit(course_slug, lecture_slug, answers, request.submission_id)
    return _session_response(session, await quiz.find_source_materials(session))


@router.get("/v1/courses/{course_slug}/lectures/{lecture_slug}/quiz/my-sessions")
async def list_my_quiz_sessions(
    course_slug: str, lecture_slug: str, quiz: QuizUseCaseDep
) -> list[QuizSessionListItem]:
    """受けた記録の一覧を新しい順に取得する"""
    return [
        QuizSessionListItem(
            session_id=s.session_id,
            score=s.score,
            total_questions=len(s.answers),
            created_at=s.created_at,
        )
        for s in await quiz.list_sessions(course_slug, lecture_slug)
    ]


@router.get("/v1/quiz/my-sessions/{session_id}", response_model_exclude_unset=True)
async def get_my_quiz_session_result(session_id: UUID, quiz: QuizUseCaseDep) -> QuizSessionResponse:
    """受けた記録の結果を取得する"""
    session = await quiz.get_session(session_id)
    return _session_response(session, await quiz.find_source_materials(session))


@router.get("/v1/courses/{course_slug}/lectures/{lecture_slug}/quiz/summary")
async def get_quiz_summary(
    course_slug: str, lecture_slug: str, quiz: QuizUseCaseDep
) -> QuizSummaryResponse:
    """講義の成績のまとめを取得する"""
    summary = await quiz.summarize(course_slug, lecture_slug)
    if summary is None:
        return QuizSummaryResponse(attempt_count=0, topic_scores=[])
    return QuizSummaryResponse(
        best_score=summary.best.score,
        best_total_questions=len(summary.best.answers),
        latest_score=summary.latest.score,
        latest_total_questions=len(summary.latest.answers),
        attempt_count=summary.attempt_count,
        topic_scores=_topic_scores(summary.best.topic_results),
    )


def _session_response(
    session: QuizSession, source_materials: Mapping[UUID, SourceMaterial]
) -> QuizSessionResponse:
    return QuizSessionResponse(
        session_id=session.session_id,
        score=session.score,
        total_questions=len(session.answers),
        total_elapsed_ms=session.total_elapsed_ms,
        answers=[
            _answer_result(a, session.topics, source_materials.get(a.question.source.block_id))
            for a in session.answers
        ],
        topic_scores=_topic_scores(session.topic_results),
    )


def _answer_result(
    answer: SessionAnswer, topics: Iterable[QuestionTopic], material: SourceMaterial | None
) -> QuizAnswerResult:
    question = answer.question
    result = QuizAnswerResult(
        question_id=question.question_id,
        question_text=question.statement,
        locale=DisplayLocale("ja"),
        question_type=QuestionType.yes_no,
        is_skipped=answer.is_skipped,
        is_correct=answer.is_correct,
        answer=Answer(answer.answer) if answer.answer else None,
        correct_answer=CorrectAnswer(question.correct_answer),
        elapsed_ms=answer.elapsed_ms,
        topics=_topic_refs(topics, question.topic_slug),
        explanation=question.explanation,
    )
    if material is not None:
        result.citation = _citation(question.source, material)
    return result


def _citation(source: QuestionSource, material: SourceMaterial) -> Citation:
    """教材名・ページ・抜粋は受けた時点の記録から取り、索引が変わっても見せる根拠を変えない"""
    return Citation(
        source_type=SourceType.material,
        media_type=material.media_type,
        title=source.material_title,
        excerpt=source.content,
        material_id=material.material_id,
        document_type=CitationDocumentType.file,
        page_number=source.page_number,
    )


def _topic_scores(results: Iterable[TopicResult]) -> list[TopicScore]:
    return [
        TopicScore(
            topic_slug=r.topic.slug,
            names=_topic_names(r.topic),
            correct_count=r.correct_count,
            total_count=r.total_count,
        )
        for r in results
    ]


def _topic_refs(topics: Iterable[QuestionTopic], slug: str) -> list[QuestionTopicRef]:
    return [QuestionTopicRef(slug=t.slug, names=_topic_names(t)) for t in topics if t.slug == slug]


def _topic_names(topic: QuestionTopic) -> list[TopicName]:
    # 問題のファイルは日本語だけなので、言語を持たせていない
    return [TopicName(locale=Locale.ja, name=topic.name)]
