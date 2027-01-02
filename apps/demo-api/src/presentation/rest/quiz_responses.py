"""理解度チェックと解き直しの両方の API が返す項目の組み立て"""

from py_models import Citation, EarnedExperience
from py_models.generated.models import CitationDocumentType, SourceType

from src.application.experience import EarnedExperience as Earned
from src.application.quiz_session import SourceMaterial
from src.quiz_authoring.candidates import QuestionSource


def citation_response(source: QuestionSource, material: SourceMaterial) -> Citation:
    """教材名・ページ・抜粋は問題の記録から取り、索引が変わっても見せる根拠を変えない"""
    return Citation(
        source_type=SourceType.material,
        media_type=material.media_type,
        title=source.material_title,
        excerpt=source.content,
        material_id=material.material_id,
        document_type=CitationDocumentType.file,
        page_number=source.page_number,
    )


def earned_response(earned: Earned) -> EarnedExperience:
    return EarnedExperience(
        question_points=earned.question_points, completion_points=earned.completion_points
    )
