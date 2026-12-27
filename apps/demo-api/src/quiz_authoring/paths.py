"""問題づくりのファイルの置き場所

どれも講義資料に由来するので、コミットしない data/ に置く。出題するサーバーが、確認していない
候補や検証用の問題を読むことがないように、種類ごとに別のファイルにする。
"""

from dataclasses import dataclass
from pathlib import Path

DEFAULT_ROOT = Path("data/quiz")


@dataclass(frozen=True)
class QuizPaths:
    root: Path
    lecture_slug: str

    @property
    def topics(self) -> Path:
        return self.root / "topics" / f"{self.lecture_slug}.json"

    @property
    def candidates(self) -> Path:
        return self.root / "candidates" / f"{self.lecture_slug}.json"

    @property
    def blind_answers(self) -> Path:
        return self.root / "blind-answers" / f"{self.lecture_slug}.jsonl"

    @property
    def reviews(self) -> Path:
        return self.root / "reviews" / f"{self.lecture_slug}.jsonl"

    @property
    def questions(self) -> Path:
        return self.root / "questions" / f"{self.lecture_slug}.json"

    @property
    def validation(self) -> Path:
        return self.root / "validation" / f"{self.lecture_slug}.json"
