"""問題の候補づくりのテスト。モデルは偽物を使う"""

from collections import Counter

import pytest
from pydantic import ValidationError

from src.quiz_authoring.candidates import YesNo
from src.quiz_authoring.generation import generate_candidates
from src.quiz_authoring.question_model import StatementPair
from src.quiz_authoring.source_blocks import question_id_for
from tests.quiz_authoring.factories import block_id, candidate, candidate_set, source


class _FakeModel:
    """N の本文から「N は正しい」「N は誤り」を作り、指定した文にだけ間違って答える"""

    def __init__(self, *, misjudged: set[str] = frozenset(), broken: set[int] = frozenset()):
        self._misjudged = misjudged
        self._broken = broken
        self.closed_book: list[str] = []

    def write_pair(self, material: str) -> StatementPair | None:
        number = material.split()[0]
        if int(number) in self._broken:
            return None
        return StatementPair(
            true_statement=f"{number} は正しい",
            true_explanation=f"{number} の解説（はい）",
            false_statement=f"{number} は誤り",
            false_explanation=f"{number} の解説（いいえ）",
        )

    def answer_from_material(self, statement: str, material: str) -> YesNo | None:
        assert material.split()[0] == statement.split()[0]
        truth: YesNo = "yes" if statement.endswith("正しい") else "no"
        return None if statement in self._misjudged else truth

    def answer_from_knowledge(self, statement: str) -> YesNo | None:
        self.closed_book.append(statement)
        return "yes"


def _generate(model: _FakeModel, *blocks, existing=()):
    return generate_candidates(blocks, model=model, existing=existing)


class TestGenerateCandidates:
    def test_ブロックごとに1問だけを残し根拠と解説を持たせる(self) -> None:
        result = _generate(_FakeModel(), source(1), source(2))

        assert [c.question_id for c in result.candidates] == [
            question_id_for(block_id(1)),
            question_id_for(block_id(2)),
        ]
        first = result.candidates[0]
        assert first.source.block_id == block_id(1)
        assert first.source.content == "1 の本文"
        assert (first.statement, first.correct_answer, first.explanation) == (
            "1 は正しい",
            "yes",
            "1 の解説（はい）",
        )

    def test_トピックごとにはいといいえの数をそろえる(self) -> None:
        blocks = [source(i, "a") for i in range(1, 5)] + [source(i, "b") for i in range(5, 11)]
        result = _generate(_FakeModel(), *blocks)
        assert Counter((c.topic_slug, c.correct_answer) for c in result.candidates) == {
            ("a", "yes"): 2,
            ("a", "no"): 2,
            ("b", "yes"): 3,
            ("b", "no"): 3,
        }

    def test_片方しか残らないブロックに合わせてほかのブロックの正解を選ぶ(self) -> None:
        model = _FakeModel(misjudged={"3 は誤り", "4 は誤り"})
        result = _generate(model, *[source(i) for i in range(1, 5)])
        answers = {c.source.page_number: c.correct_answer for c in result.candidates}
        assert answers == {1: "no", 2: "no", 3: "yes", 4: "yes"}

    def test_正解を見せずに解かせた結果と食い違う文を捨てて数える(self) -> None:
        model = _FakeModel(misjudged={"1 は正しい", "1 は誤り", "2 は正しい"}, broken={3})
        result = _generate(model, source(1), source(2), source(3))
        assert [c.statement for c in result.candidates] == ["2 は誤り"]
        assert (result.block_count, result.malformed, result.rejected) == (3, 1, 1)

    def test_すでに候補があるブロックは飛ばし偏りにはその候補も数える(self) -> None:
        existing = (candidate(1, correct_answer="yes"),)
        result = _generate(_FakeModel(), source(1), source(2), existing=existing)
        assert [(c.source.page_number, c.correct_answer) for c in result.candidates] == [(2, "no")]
        assert result.block_count == 1

    def test_教材なしの答えは残した問題だけに聞いて記録する(self) -> None:
        model = _FakeModel()
        result = _generate(model, source(1), source(2))
        assert sorted(model.closed_book) == sorted(c.statement for c in result.candidates)
        assert {c.closed_book_answer for c in result.candidates} == {"yes"}


class _PairModel(_FakeModel):
    """決めた対をそのまま返し、どちらの文も食い違わせない"""

    def __init__(self, pair: StatementPair):
        super().__init__()
        self._pair = pair

    def write_pair(self, _material: str) -> StatementPair:
        return self._pair

    def answer_from_material(self, statement: str, _material: str) -> YesNo:
        return "yes" if statement == self._pair.true_statement else "no"


def _pair(**overrides: str) -> StatementPair:
    fields = {
        "true_statement": "κ は偶然の一致を差し引く。",
        "true_explanation": "正しい文脈で測るため。",
        "false_statement": "κ は偶然の一致を加える。",
        "false_explanation": "正しくは差し引く。",
    }
    return StatementPair(**(fields | overrides))


class TestWordingOfCandidates:
    @pytest.mark.parametrize(
        "statement",
        ["この図では κ を差し引く。", "κ が多いことが視覚的に示されている。", "表が教材にある。"],
    )
    def test_教材の図や紙面を知らないと答えられない文を捨てる(self, statement: str) -> None:
        result = _generate(_PairModel(_pair(true_statement=statement)), source(1))
        assert [c.correct_answer for c in result.candidates] == ["no"]

    def test_意図や文脈のような語では除かない(self) -> None:
        pair = _pair(true_statement="評価者の意図の違いを確かめる。")
        result = _generate(_PairModel(pair), source(1))
        assert [c.correct_answer for c in result.candidates] == ["yes"]
        assert result.candidates[0].explanation == "正しい文脈で測るため。"

    def test_解説から問題を作る側の言葉がある文だけを除く(self) -> None:
        pair = _pair(
            true_statement="この図は κ。",
            false_explanation="正しくは差し引く。誤りの文は逆である。",
        )
        result = _generate(_PairModel(pair), source(1))
        assert result.candidates[0].explanation == "正しくは差し引く。"

    def test_除くと解説が空になる文は捨てる(self) -> None:
        pair = _pair(true_statement="この図は κ。", false_explanation="誤りの文は逆である。")
        result = _generate(_PairModel(pair), source(1))
        assert (result.candidates, result.rejected) == ((), 1)


class TestCandidateSet:
    def test_同じ問題が2つあれば拒む(self) -> None:
        with pytest.raises(ValidationError, match="重複"):
            candidate_set(candidate(1), candidate(1))
