"""問題をクリアしているかの判定

状態は保存せず、回答の記録と今の問題から毎回求める。記録と食い違う状態を作れないようにするため。
"""

from collections.abc import Iterable
from datetime import date, datetime
from typing import Literal

from src.application.japan_time import japan_date
from src.application.quiz_selection import PastAnswer
from src.quiz_authoring.questions import Question

# unseen: まだ答えていない
# cleared: クリア
# missed: 未クリア。前の日までに間違えたかスキップしたので、今日解き直せる
# revised: 未クリア。答えたあとで正解を訂正したので、今日解き直せる
# waiting: 未クリア。今日間違えたかスキップしたので、明日から解き直せる
ClearState = Literal["unseen", "cleared", "missed", "revised", "waiting"]


def clear_state(question: Question, history: Iterable[PastAnswer], now: datetime) -> ClearState:
    """history は古い順に渡す。ほかの問題への回答が混ざっていてもよい"""
    answers = [past for past in history if past.question_id == question.question_id]
    if not answers:
        return "unseen"
    # 訂正前の正解で採点した回答は使わない
    graded = [past for past in answers if past.correct_answer == question.correct_answer]
    if not graded:
        return "revised"
    last_missed_on: date | None = None
    is_cleared = False
    for past in graded:
        answered_on = japan_date(past.answered_at)
        if past.answer != question.correct_answer:
            last_missed_on = answered_on
            is_cleared = False
        elif last_missed_on is None or answered_on > last_missed_on:
            is_cleared = True
    if is_cleared:
        return "cleared"
    return "waiting" if last_missed_on == japan_date(now) else "missed"
