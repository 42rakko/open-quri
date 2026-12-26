"""評価用質問セットの形式と読み込み

質問と正解は講義資料に由来するので、本体はコミットせず data/ に置く。形式の説明は README の
「評価用質問セット」を参照。
"""

from pathlib import Path
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    ValidationError,
    model_validator,
)

_Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class QuestionSetError(Exception):
    """質問セットを読めないか、形式が正しくない"""


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class CourseScope(_Model):
    """コース全体を検索する。POST /v1/chat の scope と同じ形"""

    type: Literal["course"]
    course_slug: _Text


class LectureScope(_Model):
    """1 つの講義だけを検索する。POST /v1/chat の scope と同じ形"""

    type: Literal["lecture"]
    course_slug: _Text
    lecture_slug: _Text


class _Question(_Model):
    id: _Text
    question: _Text
    scope: Annotated[CourseScope | LectureScope, Field(discriminator="type")]


class InScopeQuestion(_Question):
    """教材に答えがある質問

    expected_block_groups の 1 組は、内容がほぼ同じブロックの集まり。予習用と当日用のように
    同じ内容が複数の教材にあるため、組の中のどれか 1 つを引用すれば、その組を引用できたとみなす。
    """

    kind: Literal["in_scope"]
    expected_block_groups: Annotated[
        tuple[Annotated[tuple[UUID, ...], Field(min_length=1)], ...], Field(min_length=1)
    ]
    answer_points: _Text

    @model_validator(mode="after")
    def _reject_repeated_blocks(self) -> Self:
        blocks = [block_id for group in self.expected_block_groups for block_id in group]
        if len(blocks) != len(set(blocks)):
            raise ValueError("expected_block_groups に同じブロックが 2 回以上あります")
        return self


class OutOfScopeQuestion(_Question):
    """教材に答えがない質問。教材にないと伝え、答えを断定しないことが正解"""

    kind: Literal["out_of_scope"]


Question = Annotated[InScopeQuestion | OutOfScopeQuestion, Field(discriminator="kind")]


class QuestionSet(_Model):
    """評価用質問セット

    期待するブロックの ID は配布された索引の版に結びつくので、前提とする配布原本の SHA-256 を持つ。
    """

    source_index_sha256: Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]
    questions: Annotated[tuple[Question, ...], Field(min_length=1)]

    @model_validator(mode="after")
    def _reject_repeated_ids(self) -> Self:
        ids = [question.id for question in self.questions]
        repeated = sorted({i for i in ids if ids.count(i) > 1})
        if repeated:
            raise ValueError(f"質問の id が重複しています: {', '.join(repeated)}")
        return self


def load_question_set(path: Path) -> QuestionSet:
    """質問セットの JSON を読む。

    Raises:
        QuestionSetError: ファイルを読めないか、形式が正しくない
    """
    try:
        return QuestionSet.model_validate_json(path.read_bytes())
    except OSError as e:
        raise QuestionSetError(f"質問セットを読めません: {path}（{e.strerror}）") from e
    except ValidationError as e:
        problems = "\n".join(
            f"  {'.'.join(map(str, error['loc'])) or '全体'}: {error['msg']}"
            for error in e.errors()
        )
        raise QuestionSetError(f"質問セットの形式が正しくありません: {path}\n{problems}") from e
