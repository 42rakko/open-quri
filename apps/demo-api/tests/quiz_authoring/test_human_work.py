"""正解を見ずに答える作業と、確認する作業のテスト"""

from pathlib import Path

import pytest
from pydantic import ValidationError

from src.quiz_authoring.blind_answers import render_for_answer, unanswered
from src.quiz_authoring.errors import QuizAuthoringError
from src.quiz_authoring.files import append_record, load_records
from src.quiz_authoring.reviews import (
    Rejected,
    Review,
    render_for_review,
    summarize_reviews,
    unreviewed,
    usable_candidates,
)
from tests.quiz_authoring.factories import answer_to, candidate, rejected, usable


class TestRecords:
    def test_1件ずつ書き足して読み戻せる(self, tmp_path: Path) -> None:
        path = tmp_path / "reviews" / "lec-01.jsonl"
        records = [usable(candidate(1)), rejected(candidate(2))]
        for record in records:
            append_record(path, record)
        assert load_records(path, Review) == records

    def test_まだファイルがなければ空とする(self, tmp_path: Path) -> None:
        assert load_records(tmp_path / "none.jsonl", Review) == []

    def test_壊れた行はファイルと行番号を示して失敗する(self, tmp_path: Path) -> None:
        path = tmp_path / "reviews.jsonl"
        append_record(path, usable(candidate(1)))
        with path.open("a", encoding="utf-8") as file:
            file.write("{\n")
        with pytest.raises(QuizAuthoringError, match=r"reviews\.jsonl.*2 行目"):
            load_records(path, Review)


class TestUnanswered:
    def test_答えた問題を除き途中から始めても同じ順に出す(self) -> None:
        candidates = [candidate(i) for i in range(1, 11)]
        order = unanswered(candidates, [], seed=0)
        assert sorted(c.source.page_number for c in order) == list(range(1, 11))
        assert order != candidates
        assert unanswered(candidates, [answer_to(order[0])], seed=0) == order[1:]

    def test_問題文が変わった問題はもう一度出す(self) -> None:
        old = answer_to(candidate(1, statement="前の問題文"))
        assert unanswered([candidate(1)], [old], seed=0) == [candidate(1)]


class TestRenderForAnswer:
    def test_問題文だけを見せ正解も解説も根拠も見せない(self) -> None:
        text = render_for_answer(candidate(1))
        assert "1 の問題文" in text
        for hidden in ("1 の解説", "1 の本文", "yes", "はい"):
            assert hidden not in text


class TestRenderForReview:
    def test_根拠と問題と正解と解説を並べる(self) -> None:
        text = render_for_review(candidate(7, correct_answer="no"))
        for expected in ("7 の本文", "講義資料", "p.7", "7 の問題文", "正解: いいえ", "7 の解説"):
            assert expected in text

    @pytest.mark.parametrize(
        ("closed_book_answer", "expected"),
        [("yes", "正解できた"), ("no", "正解できなかった"), (None, "答えを読めなかった")],
    )
    def test_教材なしで解けたかを見せる(
        self, closed_book_answer: str | None, expected: str
    ) -> None:
        text = render_for_review(candidate(1, closed_book_answer=closed_book_answer))
        assert f"教材なしのモデル: {expected}" in text


class TestUnreviewed:
    def test_確認した問題を除く(self) -> None:
        candidates = [candidate(i) for i in range(1, 4)]
        order = unreviewed(candidates, [], seed=0)
        assert unreviewed(candidates, [rejected(order[0])], seed=0) == order[1:]

    def test_問題文か正解が変わった問題はもう一度確認する(self) -> None:
        for old in (candidate(1, statement="前の問題文"), candidate(1, correct_answer="no")):
            assert unreviewed([candidate(1)], [usable(old)], seed=0) == [candidate(1)]


class TestUsableCandidates:
    def test_使うとした問題だけを返す(self) -> None:
        candidates = [candidate(1), candidate(2), candidate(3)]
        reviews = [usable(candidate(1)), rejected(candidate(2))]
        assert usable_candidates(candidates, reviews) == [candidate(1)]

    def test_確認したあとで変わった問題は使わない(self) -> None:
        reviews = [usable(candidate(1, statement="前の問題文"))]
        assert usable_candidates([candidate(1)], reviews) == []


class TestSummarizeReviews:
    def test_使える割合と捨てた理由と残りを示す(self) -> None:
        candidates = [
            candidate(1, "a", "yes"),
            candidate(2, "a", "no"),
            candidate(3, "b", "no"),
            candidate(4, "b", "yes"),
        ]
        reviews = [
            usable(candidates[0]),
            rejected(candidates[1], "ambiguous"),
            usable(candidates[2]),
        ]
        text = summarize_reviews(candidates, reviews)
        for expected in (
            "使える: 2/3 問（67%）",
            "未確認: 1 問",
            "あいまいで、答えが 1 つに決まらない: 1 問",
            "a: はい 1、いいえ 0",
            "b: はい 0、いいえ 1",
        ):
            assert expected in text

    def test_まだ確認していなければ割合を出さない(self) -> None:
        assert "%" not in summarize_reviews([candidate(1)], [])


def test_使わない問題には理由が要る() -> None:
    fields = rejected(candidate(1)).verdict.model_dump()
    del fields["reason"]
    with pytest.raises(ValidationError):
        Rejected.model_validate(fields)
