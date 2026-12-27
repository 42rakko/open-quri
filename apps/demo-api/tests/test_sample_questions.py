"""公開用のサンプルの問題のテスト"""

from pathlib import Path

from src.infrastructure.question_files import load_question_sets
from src.quiz_authoring.questions import is_takable

_SAMPLES = Path(__file__).resolve().parent.parent / "samples" / "quiz"


def test_サンプルの問題で理解度チェックを受けられる() -> None:
    [question_set] = load_question_sets(_SAMPLES).values()
    assert is_takable(question_set)
