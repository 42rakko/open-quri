"""トピックの定義のテスト"""

from pathlib import Path

import pytest
from pydantic import ValidationError

from src.quiz_authoring.errors import QuizAuthoringError
from src.quiz_authoring.files import load_document
from src.quiz_authoring.topics import LectureTopics, PageRange
from tests.quiz_authoring.factories import WORKBOOK, lecture_topics, topic


def _with_topics(*topics: object) -> LectureTopics:
    return LectureTopics(
        course_slug="ai", lecture_slug="lec-01", has_validation_set=False, topics=topics
    )


class TestLectureTopics:
    @pytest.mark.parametrize("count", [2, 4])
    def test_トピックは3つでなければ拒む(self, count: int) -> None:
        topics = [topic(f"t{i}", i * 10 + 1, i * 10 + 10) for i in range(count)]
        with pytest.raises(ValidationError):
            _with_topics(*topics)

    def test_同じslugのトピックは拒む(self) -> None:
        with pytest.raises(ValidationError, match="slug"):
            _with_topics(topic("a", 1, 2), topic("a", 3, 4), topic("c", 5, 6))

    def test_同じページが2つのトピックに入っていれば拒む(self) -> None:
        with pytest.raises(ValidationError, match="10"):
            _with_topics(topic("a", 1, 10), topic("b", 10, 20), topic("c", 21, 30))

    def test_教材が違えば同じページ番号でもよい(self) -> None:
        _with_topics(topic("a", 1, 10), topic("b", 1, 10, WORKBOOK), topic("c", 21, 30))

    def test_終わりが始まりより前のページ範囲は拒む(self) -> None:
        with pytest.raises(ValidationError):
            PageRange(first=5, last=4)


class TestLoadDocument:
    def test_書いた定義を読み戻せる(self, tmp_path: Path) -> None:
        path = tmp_path / "topics.json"
        path.write_text(lecture_topics().model_dump_json(), encoding="utf-8")
        assert load_document(path, LectureTopics) == lecture_topics()

    @pytest.mark.parametrize("content", [None, "{", "{}"])
    def test_読めないか形式が違えばパスを示して失敗する(
        self, tmp_path: Path, content: str | None
    ) -> None:
        path = tmp_path / "topics.json"
        if content is not None:
            path.write_text(content, encoding="utf-8")
        with pytest.raises(QuizAuthoringError, match="topics.json"):
            load_document(path, LectureTopics)
