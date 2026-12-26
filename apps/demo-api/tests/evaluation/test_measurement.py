"""1 問ずつの測定と、保存済みの回答の再採点のテスト"""

from uuid import uuid4

from src.evaluation.answer_request import CompletedReply, FailedReply
from src.evaluation.answer_trace import AnswerTrace
from src.evaluation.measurement import measure, rescore
from src.evaluation.results import AnsweredResult, FailedResult
from tests.evaluation.factories import (
    BLOCK_A,
    NOVA_LITE,
    UNGRADED,
    answered,
    failed,
    in_scope,
    judged,
    out_of_scope,
)

_REPLY = CompletedReply(text="回答", ttft_s=1.0, completed_s=2.0, sequence_id=uuid4())
_TRACE = AnswerTrace(
    model=NOVA_LITE,
    system_prompt_sha256="e" * 12,
    answer_type=None,
    cited_block_ids=(BLOCK_A,),
    input_tokens=10,
    output_tokens=20,
    embedding_input_tokens=None,
)


class TestMeasure:
    def test_SSEとトレースと判定を1つの結果にまとめる(self) -> None:
        (result,) = measure(
            [in_scope()],
            ask=lambda _: _REPLY,
            read_trace={_REPLY.sequence_id: _TRACE}.__getitem__,
            judge=lambda _question, text: judged(text == "回答"),
        )
        assert isinstance(result, AnsweredResult)
        assert result.answer.text == "回答"
        assert result.answer.sequence_id == _REPLY.sequence_id
        assert result.answer.cited_block_ids == (BLOCK_A,)
        assert result.judgement == judged(True)

    def test_答えられなかった質問は突き合わせも採点もせず次に進む(self) -> None:
        replies = iter([FailedReply(reason="timeout"), _REPLY])
        read: list[object] = []

        def read_trace(sequence_id: object) -> AnswerTrace:
            read.append(sequence_id)
            return _TRACE

        first, second = measure(
            [in_scope(), out_of_scope()],
            ask=lambda _: next(replies),
            read_trace=read_trace,
            judge=lambda _question, _text: judged(True),
        )
        assert first == FailedResult(outcome="failed", question=in_scope(), reason="timeout")
        assert isinstance(second, AnsweredResult)
        assert read == [_REPLY.sequence_id]


class TestRescore:
    def test_回答を保ち判定だけを付け直す(self) -> None:
        before = answered(in_scope(), judged(False))
        after, still_failed = rescore(
            [before, failed(out_of_scope())],
            judge=lambda _question, _text: judged(True),
            only_ungraded=False,
        )
        assert isinstance(after, AnsweredResult)
        assert after.answer == before.answer
        assert after.judgement == judged(True)
        assert still_failed == failed(out_of_scope())

    def test_採点不能の質問だけを埋められる(self) -> None:
        results = [answered(in_scope("q01"), judged(False)), answered(in_scope("q02"), UNGRADED)]
        kept, filled = rescore(
            results, judge=lambda _question, _text: judged(True), only_ungraded=True
        )
        assert kept == results[0]
        assert isinstance(filled, AnsweredResult)
        assert filled.judgement == judged(True)
