"""本文に混ざる思考のタグを、ストリームのまま取り除くフィルタ

Amazon Nova（Bedrock）は、ツールを使う応答で、本文の中に英語の思考を `<thinking>…</thinking>` で
書き、本文を `<answer>…</answer>` で囲んで返す。そのまま流すと、受講生に思考が見え、保存した
会話にも残る。pydantic-ai の thinking_tags は Bedrock のモデルでは使われないため、ここで取り除く。

タグはトークン単位の区切りにまたがって届くので、タグの始まりに見える末尾は保留し、次の区切りで
判定する。
"""

_THINKING_OPEN = "<thinking>"
_THINKING_CLOSE = "</thinking>"
# 中身は残してタグだけを取り除くもの。対になっていない </thinking> もここで消す
_REMOVED_TAGS = (_THINKING_CLOSE, "<answer>", "</answer>")
_ALL_TAGS = (_THINKING_OPEN, *_REMOVED_TAGS)


def _partial_tag_suffix(text: str, tags: tuple[str, ...]) -> str:
    """text の末尾のうち、どれかのタグの始まりと一致する最長の部分を返す（なければ空文字）"""
    longest = max(len(tag) for tag in tags) - 1
    for size in range(min(len(text), longest), 0, -1):
        suffix = text[-size:]
        if any(tag.startswith(suffix) for tag in tags):
            return suffix
    return ""


class ThinkingTagFilter:
    """`<thinking>` の区間を中身ごと、`<answer>` のタグをタグだけ取り除く。

    取り除いたタグの直後の空白は詰める（`</thinking>` の後の改行などが本文の頭に残らないように）。
    ストリームが `</thinking>` の前で終わった場合は、保留分を捨てる。思考を本文に漏らさないことを
    優先する。
    """

    def __init__(self) -> None:
        self._in_thinking = False
        self._pending = ""
        self._skip_whitespace = False

    def feed(self, chunk: str) -> str:
        """区切りを 1 つ受け取り、受講生に見せてよい部分を返す"""
        text = self._pending + chunk
        self._pending = ""
        output: list[str] = []
        while text:
            if self._in_thinking:
                end = text.find(_THINKING_CLOSE)
                if end == -1:
                    self._pending = _partial_tag_suffix(text, (_THINKING_CLOSE,))
                    break
                text = text[end + len(_THINKING_CLOSE) :]
                self._in_thinking = False
                self._skip_whitespace = True
                continue
            if self._skip_whitespace:
                text = text.lstrip()
                if not text:
                    break
                self._skip_whitespace = False
            start = text.find("<")
            if start == -1:
                output.append(text)
                break
            output.append(text[:start])
            text = text[start:]
            if text.startswith(_THINKING_OPEN):
                text = text[len(_THINKING_OPEN) :]
                self._in_thinking = True
                continue
            tag = next((t for t in _REMOVED_TAGS if text.startswith(t)), None)
            if tag is not None:
                text = text[len(tag) :]
                self._skip_whitespace = True
                continue
            if any(t.startswith(text) for t in _ALL_TAGS):
                # タグの途中で区切れた。次の区切りで判定する
                self._pending = text
                break
            output.append("<")
            text = text[1:]
        return "".join(output)

    def finish(self) -> str:
        """ストリームの終わりに、保留していた部分のうち見せてよいものを返す"""
        pending, self._pending = self._pending, ""
        if self._in_thinking:
            return ""
        return pending
