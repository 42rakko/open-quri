"""確認済みの問題を、出題用と検証用に分けるテスト"""

from collections import Counter

import pytest

from src.quiz_authoring.candidates import QuestionCandidate
from src.quiz_authoring.question_split import split_questions
from src.quiz_authoring.questions import QuestionSet, topics_short_of_questions
from tests.quiz_authoring.factories import candidate, lecture_topics


def _pool(**pairs: int) -> list[QuestionCandidate]:
    """トピックごとに、「はい」と「いいえ」を同じ数ずつ持つ確認済みの問題"""
    pool = []
    for topic_slug, count in pairs.items():
        for i in range(count * 2):
            number = len(pool) + 1
            pool.append(candidate(number, topic_slug, "yes" if i % 2 == 0 else "no"))
    return pool


def _counts(question_set: QuestionSet | None) -> dict[tuple[str, str], int]:
    assert question_set is not None
    return Counter((q.topic_slug, q.correct_answer) for q in question_set.questions)


def _every_topic(pairs: int) -> dict[tuple[str, str], int]:
    return {(topic, answer): pairs for topic in "abc" for answer in ("yes", "no")}


class TestSplitQuestions:
    def test_検証用を作らない講義では出題用だけにする(self) -> None:
        split = split_questions(_pool(a=4, b=4, c=4), lecture_topics(), seed=0)
        assert _counts(split.quiz) == _every_topic(4)
        assert split.validation is None

    def test_出題用は1トピック8問までにする(self) -> None:
        split = split_questions(_pool(a=6, b=6, c=6), lecture_topics(), seed=0)
        assert _counts(split.quiz) == _every_topic(4)

    def test_多いほうの正解を減らして数をそろえる(self) -> None:
        pool = [*_pool(a=2, b=2, c=2), candidate(90, "a", "yes"), candidate(91, "a", "yes")]
        split = split_questions(pool, lecture_topics(), seed=0)
        assert _counts(split.quiz) == _every_topic(2)

    @pytest.mark.parametrize(("pairs", "validation_pairs"), [(8, 4), (9, 4), (7, 3)])
    def test_検証用は足りる分だけ出題用と同じ問題を含めずに作る(
        self, pairs: int, validation_pairs: int
    ) -> None:
        split = split_questions(
            _pool(a=pairs, b=9, c=9), lecture_topics(has_validation_set=True), seed=0
        )
        assert _counts(split.quiz) == _every_topic(4)
        assert _counts(split.validation) == _every_topic(validation_pairs)
        assert split.validation is not None
        assert not {q.question_id for q in split.quiz.questions} & {
            q.question_id for q in split.validation.questions
        }

    def test_1トピックでも足りなければ検証用をやめ出題用を優先する(self) -> None:
        split = split_questions(
            _pool(a=6, b=9, c=9), lecture_topics(has_validation_set=True), seed=0
        )
        assert _counts(split.quiz) == _every_topic(4)
        assert split.validation is None

    def test_同じシードなら同じ組になる(self) -> None:
        pool, topics = _pool(a=9, b=9, c=9), lecture_topics(has_validation_set=True)
        assert split_questions(pool, topics, seed=1) == split_questions(pool, topics, seed=1)
        assert split_questions(pool, topics, seed=1) != split_questions(pool, topics, seed=2)

    def test_問題に正解と解説と根拠を引き継ぐ(self) -> None:
        split = split_questions(_pool(a=1, b=1, c=1), lecture_topics(), seed=0)
        first = split.quiz.questions[0]
        assert (first.statement, first.explanation) == ("1 の問題文", "1 の解説")
        assert first.source.content == "1 の本文"
        assert [t.name for t in split.quiz.topics] == ["a の名前", "b の名前", "c の名前"]


class TestTopicsShortOfQuestions:
    def test_4問に届かないトピックを問題の数と一緒に返す(self) -> None:
        split = split_questions(_pool(a=2, b=1), lecture_topics(), seed=0)
        assert topics_short_of_questions(split.quiz) == {"b の名前": 2, "c の名前": 0}
