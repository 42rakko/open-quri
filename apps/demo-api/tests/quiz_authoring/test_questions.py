"""問題のファイルの形式と、受けられる条件のテスト"""

import pytest
from pydantic import ValidationError

from src.quiz_authoring.questions import QuestionSet, QuestionState, is_takable
from tests.quiz_authoring.factories import question, question_set


def _topic_questions(topic_slug: str, first: int, *, yes: int, no: int):
    return [question(first + i, topic_slug, "yes" if i < yes else "no") for i in range(yes + no)]


def _others():
    return [*_topic_questions("b", 100, yes=2, no=2), *_topic_questions("c", 200, yes=2, no=2)]


class TestIsTakable:
    def test_どのトピックにも出題中の問題が4問ずつあれば受けられる(self) -> None:
        assert is_takable(question_set(*_topic_questions("a", 1, yes=2, no=2), *_others()))

    @pytest.mark.parametrize(
        ("yes", "no", "expected"),
        [(2, 1, False), (3, 1, False), (3, 2, True), (4, 1, False), (4, 4, True), (5, 3, False)],
    )
    def test_1トピックの問題の数と正解の偏りで決まる(
        self, yes: int, no: int, expected: bool
    ) -> None:
        questions = _topic_questions("a", 1, yes=yes, no=no)
        assert is_takable(question_set(*questions, *_others())) is expected

    @pytest.mark.parametrize("state", ["retired", "invalid"])
    def test_出題中でない問題は数えない(self, state: QuestionState) -> None:
        questions = [
            *_topic_questions("a", 1, yes=2, no=1),
            question(4, "a", "no", state=state),
        ]
        assert not is_takable(question_set(*questions, *_others()))


class TestQuestionSet:
    def test_状態を書いていない問題は出題中になる(self) -> None:
        written = question_set(question(1)).model_dump(mode="json")
        del written["questions"][0]["state"]
        assert QuestionSet.model_validate(written).questions[0].state == "active"

    def test_問題のIDの重複を拒む(self) -> None:
        with pytest.raises(ValidationError, match="問題の ID が重複"):
            question_set(question(1), question(1, "b"))

    def test_定義していないトピックの問題を拒む(self) -> None:
        with pytest.raises(ValidationError, match="トピックが定義されていません: z"):
            question_set(question(1, "z"))

    def test_トピックが3つでなければ拒む(self) -> None:
        written = question_set().model_dump(mode="json")
        with pytest.raises(ValidationError, match="topics"):
            QuestionSet.model_validate(written | {"topics": written["topics"][:2]})

    def test_トピックのslugの重複を拒む(self) -> None:
        written = question_set().model_dump(mode="json")
        topics = [written["topics"][0]] * 3
        with pytest.raises(ValidationError, match="slug が重複"):
            QuestionSet.model_validate(written | {"topics": topics})
