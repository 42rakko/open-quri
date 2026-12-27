"""出題用の問題ファイルの読み込みのテスト"""

from pathlib import Path

import pytest

from src.infrastructure.question_files import load_question_sets
from src.quiz_authoring.errors import QuizAuthoringError
from src.quiz_authoring.files import create_document
from tests.quiz_authoring.factories import question, question_set


def test_置いてあるすべての講義の問題を読む(tmp_path: Path) -> None:
    first = question_set(question(1), lecture_slug="lec-01")
    second = question_set(question(2), lecture_slug="lec-02")
    create_document(tmp_path / "1.json", first)
    create_document(tmp_path / "2.json", second)
    assert load_question_sets(tmp_path) == {("ai", "lec-01"): first, ("ai", "lec-02"): second}


def test_置き場所がなければ問題はない(tmp_path: Path) -> None:
    assert load_question_sets(tmp_path / "missing") == {}


def test_形式が違うファイルは名前を示して失敗する(tmp_path: Path) -> None:
    (tmp_path / "broken.json").write_text("{}", encoding="utf-8")
    with pytest.raises(QuizAuthoringError, match="broken.json"):
        load_question_sets(tmp_path)


def test_同じ講義のファイルが2つあれば失敗する(tmp_path: Path) -> None:
    create_document(tmp_path / "1.json", question_set(question(1)))
    create_document(tmp_path / "2.json", question_set(question(2)))
    with pytest.raises(QuizAuthoringError, match="ai/lec-01.*2.json"):
        load_question_sets(tmp_path)
