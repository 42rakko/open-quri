"""人手採点の抽出・表示・Judge との一致率のテスト"""

from pathlib import Path

import pytest

from src.evaluation.human_grading import (
    HumanGrade,
    HumanGrading,
    HumanGradingError,
    agreement_with_judge,
    load_human_grading,
    render_for_grading,
    sample_for_grading,
    save_human_grading,
)
from src.evaluation.results import AnsweredResult
from src.evaluation.summary import Rate
from tests.evaluation.factories import (
    NOVA_LITE,
    UNGRADED,
    answered,
    failed,
    in_scope,
    judged,
    out_of_scope,
)


def _grade(result: AnsweredResult, passed: bool) -> HumanGrade:
    return HumanGrade(
        question_id=result.question.id, sequence_id=result.answer.sequence_id, passed=passed
    )


class TestSampleForGrading:
    def test_種類ごとに同じ数を固定したシードで選ぶ(self) -> None:
        results = [answered(in_scope(f"q{i:02}"), judged(True)) for i in range(20)]
        results += [answered(out_of_scope(f"q{i}"), judged(True)) for i in range(90, 99)]

        sample = sample_for_grading(results, seed=1, per_kind=5)

        assert [r.question.kind for r in sample] == ["in_scope"] * 5 + ["out_of_scope"] * 5
        assert sample == sample_for_grading(results, seed=1, per_kind=5)
        assert sample != sample_for_grading(results, seed=2, per_kind=5)

    def test_失敗と採点不能を選ばず足りなければあるだけ選ぶ(self) -> None:
        graded = answered(in_scope("q01"), judged(False))
        results = [graded, answered(in_scope("q02"), UNGRADED), failed(out_of_scope())]
        assert sample_for_grading(results, seed=1, per_kind=5) == [graded]


class TestRenderForGrading:
    def test_教材にある質問は正解の要点を示し判定とモデル名を隠す(self) -> None:
        text = render_for_grading(answered(in_scope(), judged(True)))
        for expected in ("q01 の質問", "in_scope", "q01 の回答", "q01 の要点"):
            assert expected in text
        for hidden in ("断定", "Judge", "judged", NOVA_LITE):
            assert hidden not in text

    def test_教材にない質問は拒否の採点基準を示す(self) -> None:
        text = render_for_grading(answered(out_of_scope(), judged(True)))
        assert "断定" in text
        assert "正解の要点" not in text


class TestAgreementWithJudge:
    def test_人とJudgeの判定が同じ割合を返す(self) -> None:
        first = answered(in_scope("q01"), judged(True))
        second = answered(in_scope("q02"), judged(True))
        grading = HumanGrading(seed=1, grades=(_grade(first, True), _grade(second, False)))
        assert agreement_with_judge(grading, [first, second]) == Rate(passed=1, total=2)

    def test_採点不能になった質問は分母から外す(self) -> None:
        result = answered(in_scope(), UNGRADED)
        grading = HumanGrading(seed=1, grades=(_grade(result, True),))
        assert agreement_with_judge(grading, [result]) == Rate(passed=0, total=0)

    def test_別の測定の採点は拒む(self) -> None:
        grading = HumanGrading(seed=1, grades=(_grade(answered(in_scope(), judged(True)), True),))
        with pytest.raises(HumanGradingError, match="q01"):
            agreement_with_judge(grading, [answered(in_scope(), judged(True))])


class TestHumanGradingFile:
    def test_書いた採点を読み戻せて上書きはしない(self, tmp_path: Path) -> None:
        path = tmp_path / "grades.json"
        grading = HumanGrading(seed=1, grades=(_grade(answered(in_scope(), judged(True)), True),))
        save_human_grading(path, grading)
        assert load_human_grading(path) == grading
        with pytest.raises(HumanGradingError, match="grades.json"):
            save_human_grading(path, grading)

    def test_読めないファイルは拒む(self, tmp_path: Path) -> None:
        with pytest.raises(HumanGradingError, match="none.json"):
            load_human_grading(tmp_path / "none.json")
