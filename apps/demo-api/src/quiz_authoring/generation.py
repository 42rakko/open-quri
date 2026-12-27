"""教材のブロックから、問題の候補を作る"""

import re
from collections import Counter
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

from src.quiz_authoring.candidates import QuestionCandidate, QuestionSource, YesNo
from src.quiz_authoring.question_model import QuestionModel
from src.quiz_authoring.source_blocks import SourceBlock, question_id_for

# 受講生が共有する AWS アカウントなので、待ち時間を短くする程度にとどめる
_CONCURRENCY = 4
# 指示で禁じても、Nova Lite はこれらの言葉を使うことがある
_REFERS_TO_LAYOUT = re.compile(r"(?<!意)図(?:では|に|の)|この図|視覚的|教材|この資料")
_AUTHORING_WORDS = re.compile(r"(?:誤りの|誤った|正しい)文(?![脈章書字])")


@dataclass(frozen=True)
class _Option:
    """問題にできる文の 1 つ"""

    answer: YesNo
    statement: str
    explanation: str


@dataclass(frozen=True)
class _Draft:
    """1 つのブロックから作った、出せる文（0〜2 つ）"""

    block: SourceBlock
    usable: tuple[_Option, ...]


@dataclass(frozen=True)
class GenerationResult:
    """新しく作った候補と、候補にならなかったブロックの数"""

    candidates: tuple[QuestionCandidate, ...]
    block_count: int
    malformed: int
    """モデルの出力が読めなかった"""
    rejected: int
    """正しい文も誤りの文も、ふるいを通らなかった"""


def generate_candidates(
    blocks: Sequence[SourceBlock],
    *,
    model: QuestionModel,
    existing: Sequence[QuestionCandidate],
) -> GenerationResult:
    """まだ候補がないブロックから、1 問ずつ候補を作る

    正しい文と誤りの文の両方を残すと、一方の解説がもう一方の答えを教えてしまうので、
    「はい」と「いいえ」の数がトピックごとにそろうように、片方だけを残す。
    """
    done = {candidate.source.block_id for candidate in existing}
    remaining = [block for block in blocks if block.block_id not in done]
    with ThreadPoolExecutor(_CONCURRENCY) as executor:
        written = list(executor.map(lambda block: _write(block, model), remaining))
    drafts = [draft for draft in written if draft is not None and draft.usable]
    malformed = written.count(None)

    counts = Counter((c.topic_slug, c.correct_answer) for c in existing)
    # 片方しか残らなかったブロックを先に数え、両方残ったブロックで偏りをならす
    chosen: dict[SourceBlock, _Option] = {}
    for draft in sorted(drafts, key=lambda d: len(d.usable)):
        slug = draft.block.topic_slug
        option = min(draft.usable, key=lambda o: counts[slug, o.answer])
        counts[slug, option.answer] += 1
        chosen[draft.block] = option
    with ThreadPoolExecutor(_CONCURRENCY) as executor:
        candidates = tuple(
            executor.map(lambda d: _candidate(d.block, chosen[d.block], model), drafts)
        )
    return GenerationResult(
        candidates=candidates,
        block_count=len(remaining),
        malformed=malformed,
        rejected=len(remaining) - malformed - len(drafts),
    )


def _write(block: SourceBlock, model: QuestionModel) -> _Draft | None:
    pair = model.write_pair(block.content)
    if pair is None:
        return None
    options = (
        _Option("yes", pair.true_statement, _reader_facing(pair.true_explanation)),
        _Option("no", pair.false_statement, _reader_facing(pair.false_explanation)),
    )
    return _Draft(block, tuple(o for o in options if _is_usable(o, block, model)))


def _reader_facing(explanation: str) -> str:
    """「誤りの文は〜」のような、問題を作る側の言葉がある文を解説から除く"""
    sentences = re.findall(r"[^。]+。?", explanation)
    return "".join(s for s in sentences if not _AUTHORING_WORDS.search(s)).strip()


def _is_usable(option: _Option, block: SourceBlock, model: QuestionModel) -> bool:
    """文だけで意味が通じ、正解を見せずに教材だけで解かせても同じ答えになるか"""
    return (
        option.explanation != ""
        and not _REFERS_TO_LAYOUT.search(option.statement)
        and model.answer_from_material(option.statement, block.content) == option.answer
    )


def _candidate(block: SourceBlock, option: _Option, model: QuestionModel) -> QuestionCandidate:
    return QuestionCandidate(
        question_id=question_id_for(block.block_id),
        topic_slug=block.topic_slug,
        source=QuestionSource(
            block_id=block.block_id,
            material_title=block.material_title,
            page_number=block.page_number,
            content=block.content,
        ),
        statement=option.statement,
        correct_answer=option.answer,
        explanation=option.explanation,
        closed_book_answer=model.answer_from_knowledge(option.statement),
    )
