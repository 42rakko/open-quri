"""測定結果のテスト用の組み立て"""

from datetime import UTC, datetime
from uuid import UUID, uuid4

from src.evaluation.question_set import CourseScope, InScopeQuestion, OutOfScopeQuestion
from src.evaluation.results import (
    Answer,
    AnsweredResult,
    FailedResult,
    IndexCondition,
    Judged,
    Judgement,
    JudgeSettings,
    MeasurementConditions,
    Ungraded,
)

BLOCK_A = UUID("00000000-0000-4000-8000-00000000000a")
BLOCK_A2 = UUID("00000000-0000-4000-8000-0000000000a2")
BLOCK_B = UUID("00000000-0000-4000-8000-00000000000b")
BLOCK_OTHER = UUID("00000000-0000-4000-8000-0000000000ff")
NOVA_LITE = "us.amazon.nova-lite-v1:0"
TITAN = "amazon.titan-embed-text-v2:0"

_SCOPE = CourseScope(type="course", course_slug="ai")
JUDGE_SETTINGS = JudgeSettings(
    model=NOVA_LITE, prompt_sha256="b" * 64, temperature=0.0, max_tokens=512
)
CONDITIONS = MeasurementConditions(
    measured_at=datetime(2026, 12, 27, tzinfo=UTC),
    commit="c" * 40,
    question_set_sha256="d" * 64,
    index=IndexCondition(
        path="/data/index.sqlite", source_index_sha256="a" * 64, embedding_model=TITAN
    ),
    judge=JUDGE_SETTINGS,
)


def in_scope(
    id: str = "q01", groups: tuple[tuple[UUID, ...], ...] = ((BLOCK_A, BLOCK_A2), (BLOCK_B,))
) -> InScopeQuestion:
    return InScopeQuestion(
        id=id,
        kind="in_scope",
        question=f"{id} の質問",
        scope=_SCOPE,
        expected_block_groups=groups,
        answer_points=f"{id} の要点",
    )


def out_of_scope(id: str = "q90") -> OutOfScopeQuestion:
    return OutOfScopeQuestion(id=id, kind="out_of_scope", question=f"{id} の質問", scope=_SCOPE)


def judged(passed: bool) -> Judged:
    return Judged(outcome="judged", passed=passed, attempts=1, input_tokens=1000, output_tokens=100)


UNGRADED = Ungraded(outcome="ungraded", reason="ThrottlingException", attempts=5)


def answered(
    question: InScopeQuestion | OutOfScopeQuestion,
    judgement: Judgement,
    *,
    cited: tuple[UUID, ...] = (),
    ttft_s: float = 1.0,
    completed_s: float = 2.0,
    model: str = NOVA_LITE,
    embedding_input_tokens: int | None = 0,
) -> AnsweredResult:
    return AnsweredResult(
        outcome="answered",
        question=question,
        answer=Answer(
            text=f"{question.id} の回答",
            ttft_s=ttft_s,
            completed_s=completed_s,
            sequence_id=uuid4(),
            model=model,
            system_prompt_sha256="e" * 12,
            answer_type="grounded",
            cited_block_ids=cited,
            input_tokens=1_000_000,
            output_tokens=1_000_000,
            embedding_input_tokens=embedding_input_tokens,
        ),
        judgement=judgement,
    )


def failed(question: InScopeQuestion | OutOfScopeQuestion) -> FailedResult:
    return FailedResult(outcome="failed", question=question, reason="timeout")
