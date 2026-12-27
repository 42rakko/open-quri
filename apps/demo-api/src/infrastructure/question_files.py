"""出題用の問題ファイル（講義ごとの JSON）の読み込み"""

from pathlib import Path

from src.application.quiz import LectureKey
from src.quiz_authoring.errors import QuizAuthoringError
from src.quiz_authoring.files import load_document
from src.quiz_authoring.questions import QuestionSet


def load_question_sets(directory: Path) -> dict[LectureKey, QuestionSet]:
    """directory の直下にある問題を、講義ごとに返す。directory がなければ空を返す

    Raises:
        QuizAuthoringError: 形式が正しくないファイルか、同じ講義の 2 つ目のファイルがある
    """
    question_sets: dict[LectureKey, QuestionSet] = {}
    for path in sorted(directory.glob("*.json")):
        question_set = load_document(path, QuestionSet)
        key = (question_set.course_slug, question_set.lecture_slug)
        if key in question_sets:
            raise QuizAuthoringError(f"{'/'.join(key)} の問題のファイルが 2 つあります: {path}")
        question_sets[key] = question_set
    return question_sets
