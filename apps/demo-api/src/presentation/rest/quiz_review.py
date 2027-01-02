"""解き直し API ルート"""

from fastapi import APIRouter, status
from py_models import QuizReviewQuestion, QuizReviewResult, SubmitQuizReviewRequest
from py_models.generated.models import CorrectAnswer, DisplayLocale, Reason

from src.presentation.rest.dependencies import QuizReviewUseCaseDep
from src.presentation.rest.quiz_responses import citation_response, earned_response

router = APIRouter(tags=["quiz"])


# 講義タイトルの言語が不明なら、null ではなく省略する
@router.get("/v1/courses/{course_slug}/quiz/review-questions", response_model_exclude_none=True)
async def list_quiz_review_questions(
    course_slug: str, reviews: QuizReviewUseCaseDep
) -> list[QuizReviewQuestion]:
    """今日解き直せる問題を取得する。正解は返さない"""
    return [
        QuizReviewQuestion(
            id=r.question.question_id,
            question_text=r.question.statement,
            locale=DisplayLocale("ja"),
            lecture_slug=r.lecture.slug,
            lecture_title=r.lecture.title,
            lecture_title_locale=r.lecture.title_locale,
            reason=Reason(r.reason),
        )
        for r in await reviews.list_reviewable(course_slug)
    ]


@router.post(
    "/v1/courses/{course_slug}/lectures/{lecture_slug}/quiz/reviews",
    status_code=status.HTTP_201_CREATED,
    # 引用の document_id は省略と null で意味が違う（null は開けない教材）ので、設定した項目だけを返す
    response_model_exclude_unset=True,
)
async def submit_quiz_review(
    course_slug: str,
    lecture_slug: str,
    request: SubmitQuizReviewRequest,
    reviews: QuizReviewUseCaseDep,
) -> QuizReviewResult:
    """未クリアの問題への回答を採点して保存し、結果を返す"""
    result = await reviews.answer(
        course_slug,
        lecture_slug,
        request.question_id,
        request.answer.value,
        request.question_text,
        request.submission_id,
    )
    question = result.review.question
    response = QuizReviewResult(
        is_correct=result.review.is_correct,
        correct_answer=CorrectAnswer(question.correct_answer),
        explanation=question.explanation,
        earned_experience=earned_response(result.earned),
    )
    if result.source_material is not None:
        response.citation = citation_response(question.source, result.source_material)
    return response
