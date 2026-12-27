"""問題づくりの失敗"""


class QuizAuthoringError(Exception):
    """ファイルや設定の誤り、または Bedrock を呼べない。直してからやり直してもらう"""
