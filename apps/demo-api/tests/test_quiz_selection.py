"""理解度チェックに出す 10 問の選び方のテスト"""

import random
from collections import Counter
from collections.abc import Iterable
from datetime import UTC, datetime, timedelta

import pytest

from src.application.quiz_selection import PastAnswer, select_questions
from src.quiz_authoring.questions import Question, QuestionSet, QuestionState
from tests.quiz_authoring.factories import question, question_set

_START = datetime(2027, 1, 1, tzinfo=UTC)
_SEEDS = range(30)


def _topic(topic_slug: str, first: int, *, yes: int, no: int) -> list[Question]:
    return [question(first + i, topic_slug, "yes" if i < yes else "no") for i in range(yes + no)]


def _lecture(*, yes: int = 4, no: int = 4) -> QuestionSet:
    """1 トピックに「はい」が yes 問、「いいえ」が no 問ある講義"""
    return question_set(
        *_topic("a", 1, yes=yes, no=no),
        *_topic("b", 101, yes=yes, no=no),
        *_topic("c", 201, yes=yes, no=no),
    )


def _in_topic(questions: Iterable[Question], topic_slug: str) -> list[Question]:
    return [q for q in questions if q.topic_slug == topic_slug]


def _right(q: Question, *, day: int = 0) -> PastAnswer:
    return PastAnswer(
        q.question_id, q.correct_answer, q.correct_answer, _START + timedelta(days=day)
    )


def _wrong(q: Question, *, day: int = 0) -> PastAnswer:
    answer = "no" if q.correct_answer == "yes" else "yes"
    return PastAnswer(q.question_id, answer, q.correct_answer, _START + timedelta(days=day))


def _skipped(q: Question, *, day: int = 0) -> PastAnswer:
    return PastAnswer(q.question_id, None, q.correct_answer, _START + timedelta(days=day))


def _select(
    lecture: QuestionSet, history: Iterable[PastAnswer] = (), *, seed: int = 0
) -> list[Question]:
    return select_questions(lecture, tuple(history), random.Random(seed))


class TestTopicQuotas:
    @pytest.mark.parametrize("seed", _SEEDS)
    def test_初回は重複のない10問をトピックごとに3問か4問ずつ出す(self, seed: int) -> None:
        selected = _select(_lecture(), seed=seed)
        assert len({q.question_id for q in selected}) == 10
        assert sorted(Counter(q.topic_slug for q in selected).values()) == [3, 3, 4]

    @pytest.mark.parametrize("seed", _SEEDS)
    def test_残りの1問は初見の回答が最も少ないトピックに足す(self, seed: int) -> None:
        lecture = _lecture()
        history = [
            *map(_right, _in_topic(lecture.questions, "a")[:3]),
            *map(_wrong, _in_topic(lecture.questions, "b")[:2]),
            *map(_right, _in_topic(lecture.questions, "c")[:3]),
        ]
        assert len(_in_topic(_select(lecture, history, seed=seed), "b")) == 4

    @pytest.mark.parametrize("seed", _SEEDS)
    def test_スキップと解き直しは初見の回答に数えない(self, seed: int) -> None:
        lecture = _lecture()
        a, b, c = (_in_topic(lecture.questions, slug) for slug in ("a", "b", "c"))
        history = [
            *map(_right, a[:3]),
            *map(_right, c[:3]),
            *map(_right, b[:2]),
            _skipped(b[2]),
            _right(b[2], day=1),
            _right(b[0], day=1),
        ]
        assert len(_in_topic(_select(lecture, history, seed=seed), "b")) == 4

    @pytest.mark.parametrize(("state", "topic_with_extra"), [("retired", "b"), ("invalid", "a")])
    def test_初見の回答には出題終了の問題を数え無効の問題を数えない(
        self, state: QuestionState, topic_with_extra: str
    ) -> None:
        stopped = [question(98, "a", state=state), question(99, "a", state=state)]
        lecture = question_set(*_lecture().questions, *stopped)
        a, b, c = (_in_topic(lecture.active_questions, slug) for slug in ("a", "b", "c"))
        # stopped を数えれば a が 3 で b が最も少なく、数えなければ a が 1 で最も少ない
        history = [_right(q) for q in [*stopped, *a[:1], *b[:2], *c[:3]]]
        for seed in _SEEDS:
            selected = _select(lecture, history, seed=seed)
            assert len(_in_topic(selected, topic_with_extra)) == 4

    def test_正解を変えた問題への回答は初見の回答に数えない(self) -> None:
        lecture = _lecture()
        a, b, c = (_in_topic(lecture.questions, slug) for slug in ("a", "b", "c"))
        history = [_right(q) for q in [*a[:3], *b[:2], *c[:3]]]
        changed = [q.model_copy(update={"correct_answer": "no"}) for q in a[:2]]
        corrected = question_set(*changed, *a[2:], *b, *c)
        for seed in _SEEDS:
            assert len(_in_topic(_select(lecture, history, seed=seed), "b")) == 4
            assert len(_in_topic(_select(corrected, history, seed=seed), "a")) == 4


class TestPriorityInTopic:
    @pytest.mark.parametrize("seed", _SEEDS)
    def test_まだ出していない問題を先に出す(self, seed: int) -> None:
        lecture = _lecture()
        first = _select(lecture, seed=seed)
        second = _select(lecture, map(_wrong, first), seed=seed)
        assert not {q.question_id for q in first} & {q.question_id for q in second}

    @pytest.mark.parametrize("seed", _SEEDS)
    def test_出し終えたら直近に間違えたかスキップした問題を先に出す(self, seed: int) -> None:
        lecture = _lecture(yes=3, no=3)
        weak, history = [], []
        for slug in ("a", "b", "c"):
            questions = _in_topic(lecture.questions, slug)
            weak += questions[:2]
            # 前は正解でも直近が不正解なら弱い。前は不正解でも直近が正解なら弱くない
            history += [_right(questions[0]), _wrong(questions[0], day=1)]
            history += [_skipped(questions[1])]
            history += [_wrong(questions[2]), _right(questions[2], day=1)]
            history += map(_right, questions[3:])
        selected = {q.question_id for q in _select(lecture, history, seed=seed)}
        assert {q.question_id for q in weak} <= selected

    @pytest.mark.parametrize("seed", _SEEDS)
    def test_すべて正解していれば最後に答えた日が古い順に出す(self, seed: int) -> None:
        lecture = _lecture(yes=3, no=3)
        history = [
            _right(q, day=day)
            for slug in ("a", "b", "c")
            for day, q in enumerate(_in_topic(lecture.questions, slug))
        ]
        # 最初の問題を最後に解き直したので、いちばん新しい
        first_of_a = _in_topic(lecture.questions, "a")[0]
        history.append(_right(first_of_a, day=10))
        selected = _in_topic(_select(lecture, history, seed=seed), "a")
        oldest = _in_topic(lecture.questions, "a")[1 : 1 + len(selected)]
        assert {q.question_id for q in selected} == {q.question_id for q in oldest}

    def test_正解を変えた問題は今の正解で直近の回答を見る(self) -> None:
        lecture = _lecture(yes=3, no=3)
        history = [_right(q) for q in lecture.questions]
        changed = lecture.questions[0].model_copy(update={"correct_answer": "no"})
        lecture = question_set(changed, *lecture.questions[1:])
        for seed in _SEEDS:
            assert changed in _select(lecture, history, seed=seed)

    @pytest.mark.parametrize("state", ["retired", "invalid"])
    def test_出題中でない問題は出さない(self, state: QuestionState) -> None:
        stopped = question(99, "a", state=state)
        lecture = question_set(*_lecture(yes=2, no=2).questions, stopped)
        for seed in _SEEDS:
            assert stopped not in _select(lecture, seed=seed)


class TestAnswerBalance:
    @pytest.mark.parametrize("seed", _SEEDS)
    def test_初回はトピックごとに正解をできるだけ同じ数にする(self, seed: int) -> None:
        selected = _select(_lecture(), seed=seed)
        for slug in ("a", "b", "c"):
            counts = Counter(q.correct_answer for q in _in_topic(selected, slug))
            assert abs(counts["yes"] - counts["no"]) <= 1

    @pytest.mark.parametrize("seed", _SEEDS)
    def test_奇数の1問は残りが多いほうの正解から選ぶ(self, seed: int) -> None:
        lecture = _lecture()
        history = []
        for slug in ("a", "b", "c"):
            questions = _in_topic(lecture.questions, slug)
            history += map(_right, [*questions[:2], questions[4]])
        selected = _select(lecture, history, seed=seed)
        three = [s for s in ("a", "b", "c") if len(_in_topic(selected, s)) == 3]
        for slug in three:
            counts = Counter(q.correct_answer for q in _in_topic(selected, slug))
            assert counts == {"yes": 1, "no": 2}

    @pytest.mark.parametrize("seed", _SEEDS)
    def test_片方の正解しか残っていなければ残っているほうから選ぶ(self, seed: int) -> None:
        lecture = _lecture()
        shown = [q for q in lecture.questions if q.correct_answer == "yes"]
        selected = _select(lecture, map(_right, shown), seed=seed)
        assert {q.correct_answer for q in selected} == {"no"}


def test_トピックの順がわからないように並べる() -> None:
    orders = {tuple(q.topic_slug for q in _select(_lecture(), seed=seed)) for seed in _SEEDS}
    assert len(orders) > len(_SEEDS) / 2
