"""ThinkingTagFilter（本文に混ざる思考のタグを取り除くフィルタ）のテスト"""

from quri_chat_core.infrastructure.thinking_tag_filter import ThinkingTagFilter


def _run(chunks: list[str]) -> str:
    """区切りを順に流し、最後に finish した結果をつなぐ"""
    tag_filter = ThinkingTagFilter()
    return "".join(tag_filter.feed(chunk) for chunk in chunks) + tag_filter.finish()


class TestThinkingTagFilter:
    def test_タグのない文はそのまま通す(self) -> None:
        assert _run(["正則化は", "過学習を防ぐ手法です。"]) == "正則化は過学習を防ぐ手法です。"

    def test_thinkingの区間を中身ごと取り除く(self) -> None:
        assert _run(["<thinking>検索する</thinking>正則化です。"]) == "正則化です。"

    def test_thinkingの区間が複数あってもすべて取り除く(self) -> None:
        chunks = ["<thinking>一つ目</thinking>", "<thinking>二つ目</thinking>", "答えです。"]
        assert _run(chunks) == "答えです。"

    def test_answerはタグだけを取り除き中身を残す(self) -> None:
        assert _run(["<answer>\n答えです。\n</answer>"]) == "答えです。\n"

    def test_Novaの形の応答から本文だけを取り出す(self) -> None:
        chunks = [
            "<thinking>The user asks.</thinking>\n",
            "<thinking>Found it.</thinking> \n\n<answer>\n",
            "設定は次のとおりです。\n",
            "</answer><thinking>Recorded.</thinking>",
        ]
        assert _run(chunks) == "設定は次のとおりです。\n"

    def test_タグが区切りの途中で割れて届いても取り除く(self) -> None:
        text = "<thinking>考え中</thinking><answer>答えです。</answer>"
        assert _run(list(text)) == "答えです。"

    def test_閉じタグの前でストリームが終わったら思考を本文に漏らさない(self) -> None:
        assert _run(["答えです。", "<thinking>途中で", "切れた"]) == "答えです。"

    def test_タグではない不等号は残す(self) -> None:
        assert _run(["a < b かつ ", "<b>太字</b> の話"]) == "a < b かつ <b>太字</b> の話"

    def test_タグの始まりに見えた末尾がタグでなければfinishで出す(self) -> None:
        assert _run(["x <thi"]) == "x <thi"

    def test_本文の途中の空白と改行は変えない(self) -> None:
        assert _run(["一行目\n\n", "  二行目"]) == "一行目\n\n  二行目"
