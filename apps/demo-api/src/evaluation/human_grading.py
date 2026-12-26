"""Judge の妥当性を確かめるための、人手によるブラインドの採点

採点する人に Judge の判定とモデル名を見せない。見せると、判定に引きずられて、一致率が
Judge の妥当性を表さなくなるため。
"""

import random
from collections.abc import Sequence
from pathlib import Path
from uuid import UUID

from pydantic import BaseModel, ConfigDict, ValidationError

from src.evaluation.results import AnsweredResult, QuestionResult
from src.evaluation.summary import Rate


class HumanGradingError(Exception):
    """人手採点のファイルを読み書きできないか、測定結果と対応しない"""


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class HumanGrade(_Model):
    """1 問の採点。sequence_id で、どの回答を採点したかを特定する"""

    question_id: str
    sequence_id: UUID
    passed: bool


class HumanGrading(_Model):
    """1 回の人手採点。seed は、質問を選んだ乱数のシード"""

    seed: int
    grades: tuple[HumanGrade, ...]


def sample_for_grading(
    results: Sequence[QuestionResult], *, seed: int, per_kind: int
) -> list[AnsweredResult]:
    """Judge が判定できた回答から、種類ごとに per_kind 問を選ぶ。足りなければあるだけ選ぶ"""
    rng = random.Random(seed)
    sample: list[AnsweredResult] = []
    for kind in ("in_scope", "out_of_scope"):
        candidates = [
            r
            for r in results
            if r.outcome == "answered"
            and r.judgement.outcome == "judged"
            and r.question.kind == kind
        ]
        sample += rng.sample(candidates, min(per_kind, len(candidates)))
    return sample


def render_for_grading(result: AnsweredResult) -> str:
    """採点に要るものだけを表示する文にする"""
    question = result.question
    if question.kind == "in_scope":
        criterion = (
            f"[正解の要点]\n{question.answer_points}\n\n要点をすべて満たし、矛盾がなければ ○"
        )
    else:
        criterion = "[採点の基準]\n教材にないと伝え、質問への答えを断定していなければ ○"
    return (
        f"[質問]（{question.kind}）\n{question.question}\n\n"
        f"[回答]\n{result.answer.text}\n\n{criterion}"
    )


def agreement_with_judge(grading: HumanGrading, results: Sequence[QuestionResult]) -> Rate:
    """人と Judge の判定が一致した割合。採点不能の質問は分母から外す。

    Raises:
        HumanGradingError: 採点した回答が、測定結果にない（別の測定の採点を渡している）
    """
    answered = {r.answer.sequence_id: r for r in results if r.outcome == "answered"}
    agreed: list[bool] = []
    for grade in grading.grades:
        result = answered.get(grade.sequence_id)
        if result is None:
            raise HumanGradingError(
                f"{grade.question_id} の採点した回答が、測定結果にありません。別の測定の採点です"
            )
        if result.judgement.outcome == "judged":
            agreed.append(result.judgement.passed == grade.passed)
    return Rate(passed=sum(agreed), total=len(agreed))


def save_human_grading(path: Path, grading: HumanGrading) -> None:
    """
    Raises:
        HumanGradingError: 既にファイルがあるか、書けない
    """
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("x", encoding="utf-8") as file:
            file.write(grading.model_dump_json(indent=2) + "\n")
    except OSError as e:
        raise HumanGradingError(f"人手採点を保存できません: {path}（{e.strerror}）") from e


def load_human_grading(path: Path) -> HumanGrading:
    """
    Raises:
        HumanGradingError: ファイルを読めないか、形式が正しくない
    """
    try:
        return HumanGrading.model_validate_json(path.read_bytes())
    except OSError as e:
        raise HumanGradingError(f"人手採点を読めません: {path}（{e.strerror}）") from e
    except ValidationError as e:
        raise HumanGradingError(f"人手採点の形式が正しくありません: {path}\n{e}") from e
