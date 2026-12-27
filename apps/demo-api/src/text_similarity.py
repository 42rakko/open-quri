"""教材のブロックの内容が、ほぼ同じかどうかの判定

予習用と当日用のように、少しだけ違う同じ内容が複数の教材にある。
"""

import re

_NGRAM_CHARS = 5
_NEAR_DUPLICATE_SIMILARITY = 0.8

Ngrams = frozenset[str]


def ngrams(text: str) -> Ngrams:
    """空白と記号の違いを除いて、連続する 5 文字の集まりにする"""
    letters = re.sub(r"\W+", "", text)
    last_start = max(len(letters) - _NGRAM_CHARS, 0)
    return frozenset(letters[i : i + _NGRAM_CHARS] for i in range(last_start + 1))


def are_near_duplicates(a: Ngrams, b: Ngrams) -> bool:
    return len(a & b) / len(a | b) >= _NEAR_DUPLICATE_SIMILARITY
