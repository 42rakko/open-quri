"""質問を 1 問ずつ測る流れと、保存済みの回答の再採点"""

from collections.abc import Callable, Iterable, Iterator
from uuid import UUID

from src.evaluation.answer_request import CompletedReply, FailedReply
from src.evaluation.answer_trace import AnswerTrace
from src.evaluation.question_set import InScopeQuestion, OutOfScopeQuestion
from src.evaluation.results import (
    Answer,
    AnsweredResult,
    FailedResult,
    Judgement,
    QuestionResult,
)

type AnyQuestion = InScopeQuestion | OutOfScopeQuestion
type JudgeAnswer = Callable[[AnyQuestion, str], Judgement]


def measure(
    questions: Iterable[AnyQuestion],
    *,
    ask: Callable[[AnyQuestion], CompletedReply | FailedReply],
    read_trace: Callable[[UUID], AnswerTrace],
    judge: JudgeAnswer,
) -> Iterator[QuestionResult]:
    """1 問ずつ、答えさせて採点する

    講座で共有する AWS アカウントに負荷をかけないよう、並列にしない。
    """
    for question in questions:
        reply = ask(question)
        if isinstance(reply, FailedReply):
            yield FailedResult(outcome="failed", question=question, reason=reply.reason)
            continue
        trace = read_trace(reply.sequence_id)
        yield AnsweredResult(
            outcome="answered",
            question=question,
            answer=Answer(
                text=reply.text,
                ttft_s=reply.ttft_s,
                completed_s=reply.completed_s,
                sequence_id=reply.sequence_id,
                model=trace.model,
                system_prompt_sha256=trace.system_prompt_sha256,
                answer_type=trace.answer_type,
                cited_block_ids=trace.cited_block_ids,
                input_tokens=trace.input_tokens,
                output_tokens=trace.output_tokens,
                embedding_input_tokens=trace.embedding_input_tokens,
            ),
            judgement=judge(question, reply.text),
        )


def rescore(
    results: Iterable[QuestionResult], *, judge: JudgeAnswer, only_ungraded: bool
) -> Iterator[QuestionResult]:
    """保存済みの回答を保ったまま、判定だけを付け直す

    only_ungraded なら、採点不能だった質問だけを採点する。
    """
    for result in results:
        if result.outcome == "failed" or (only_ungraded and result.judgement.outcome == "judged"):
            yield result
        else:
            judgement = judge(result.question, result.answer.text)
            yield result.model_copy(update={"judgement": judgement})
