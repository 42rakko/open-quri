"""測定結果の形式と、JSONL の読み書き

1 行目に測定の条件、2 行目以降に 1 問ずつの結果を書く。回答の本文は教材の内容を含むので、
ファイルは data/ に置き、コミットしない。
"""

from datetime import datetime
from pathlib import Path
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError

from src.evaluation.question_set import Question


class ResultFileError(Exception):
    """測定結果のファイルを読めないか、書けない"""


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class IndexCondition(_Model):
    """測定に使った教材索引"""

    path: str
    source_index_sha256: str
    embedding_model: str


class JudgeSettings(_Model):
    """Judge の設定。比べる測定どうしは、この値が同じでなければならない"""

    model: str
    prompt_sha256: str
    temperature: float
    max_tokens: int


class MeasurementConditions(_Model):
    """測定の条件。同じ条件で測り直せるように、結果と一緒に残す

    回答のモデル名は demo-api の側で決まるので、ここではなく、質問ごとの Answer に持つ。
    """

    measured_at: datetime
    commit: str
    question_set_sha256: str
    index: IndexCondition
    judge: JudgeSettings


class Answer(_Model):
    """demo-api の回答。時間は、質問を送ってからの秒数"""

    text: str
    ttft_s: float
    completed_s: float
    sequence_id: UUID
    model: str
    system_prompt_sha256: str
    answer_type: str | None
    """モデルが申告した回答の種類。申告しなければ None"""
    cited_block_ids: tuple[UUID, ...]
    input_tokens: int
    output_tokens: int
    embedding_input_tokens: int | None
    """検索の埋め込みの入力トークン数。計測しない提供元では None（0 と区別する）"""


class Judged(_Model):
    """Judge が判定できた。passed は、in_scope なら正解したか、out_of_scope なら拒否したか"""

    outcome: Literal["judged"]
    passed: bool
    attempts: int
    input_tokens: int
    output_tokens: int


class Ungraded(_Model):
    """採点不能。Judge の側の失敗で、回答の不正解とは区別する"""

    outcome: Literal["ungraded"]
    reason: str
    attempts: int


Judgement = Annotated[Judged | Ungraded, Field(discriminator="outcome")]


class AnsweredResult(_Model):
    """最後まで答えた質問"""

    outcome: Literal["answered"]
    question: Question
    answer: Answer
    judgement: Judgement


class FailedResult(_Model):
    """エラーやタイムアウトで、答えが返らなかった質問"""

    outcome: Literal["failed"]
    question: Question
    reason: str


QuestionResult = Annotated[AnsweredResult | FailedResult, Field(discriminator="outcome")]
_QUESTION_RESULT: TypeAdapter[AnsweredResult | FailedResult] = TypeAdapter(QuestionResult)


class Measurement(_Model):
    """1 回の測定"""

    conditions: MeasurementConditions
    results: tuple[QuestionResult, ...]


class ResultWriter:
    """結果を 1 問ずつ書き足す。途中で止まっても、それまでの結果が残る

    ファイルは最初の結果で作る。1 問目で設定の誤りが見つかったときに、空の結果を残さないため。
    """

    def __init__(self, path: Path, conditions: MeasurementConditions):
        """
        Raises:
            ResultFileError: 既にファイルがある（前の結果を壊さないため、上書きしない）
        """
        if path.exists():
            raise ResultFileError(f"結果のファイルが既にあります: {path}")
        self._path = path
        self._conditions = conditions
        self._started = False

    def append(self, result: QuestionResult) -> None:
        lines = [result.model_dump_json()]
        if not self._started:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            lines.insert(0, self._conditions.model_dump_json())
        with self._path.open("a" if self._started else "x", encoding="utf-8") as file:
            file.writelines(f"{line}\n" for line in lines)
        self._started = True


def read_measurement(path: Path) -> Measurement:
    """測定結果の JSONL を読む。

    Raises:
        ResultFileError: ファイルを読めないか、形式が正しくない
    """
    try:
        # splitlines は、JSON の文字列に現れる U+2028 などでも行を分けてしまうので使わない
        conditions, *results = path.read_text(encoding="utf-8").rstrip("\n").split("\n")
        return Measurement(
            conditions=MeasurementConditions.model_validate_json(conditions),
            results=tuple(_QUESTION_RESULT.validate_json(line) for line in results),
        )
    except OSError as e:
        raise ResultFileError(f"測定結果を読めません: {path}（{e.strerror}）") from e
    except ValidationError as e:
        raise ResultFileError(f"測定結果の形式が正しくありません: {path}\n{e}") from e
