"""問題づくりの CLI のテスト"""

from collections.abc import Callable, Iterable
from pathlib import Path

import pytest

from scripts import answer_questions_blind, export_questions, generate_questions, review_questions
from src.quiz_authoring.blind_answers import BlindAnswer
from src.quiz_authoring.candidates import CandidateSet, QuestionCandidate, YesNo
from src.quiz_authoring.files import append_record, create_document, load_document, load_records
from src.quiz_authoring.paths import QuizPaths
from src.quiz_authoring.question_model import StatementPair
from src.quiz_authoring.questions import QuestionSet
from src.quiz_authoring.reviews import Review
from tests.quiz_authoring.conftest import AddBlock
from tests.quiz_authoring.factories import (
    answer_to,
    block_id,
    candidate,
    candidate_set,
    lecture_topics,
    long_text,
    rejected,
    usable,
)

Keys = Callable[[Iterable[str]], None]


@pytest.fixture
def paths(tmp_path: Path) -> QuizPaths:
    return QuizPaths(tmp_path / "quiz", "lec-01")


@pytest.fixture
def press(monkeypatch: pytest.MonkeyPatch) -> Keys:
    """入力を順に返し、尽きたら Ctrl-D を押したことにする"""

    def set_keys(keys: Iterable[str]) -> None:
        remaining = iter(keys)

        def fake_input(_prompt: str = "") -> str:
            try:
                return next(remaining)
            except StopIteration:
                raise EOFError from None

        monkeypatch.setattr("builtins.input", fake_input)

    return set_keys


def _args(paths: QuizPaths) -> list[str]:
    return ["lec-01", "--data", str(paths.root)]


def _prepare(
    paths: QuizPaths, *candidates: QuestionCandidate, has_validation_set: bool = False
) -> None:
    create_document(paths.topics, lecture_topics(has_validation_set=has_validation_set))
    create_document(paths.candidates, candidate_set(*candidates))


class _FakeModel:
    def write_pair(self, material: str) -> StatementPair:
        subject = material[:2]
        return StatementPair(
            true_statement=f"{subject}は正しい",
            true_explanation="解説",
            false_statement=f"{subject}は誤り",
            false_explanation="解説",
        )

    def answer_from_material(self, statement: str, _material: str) -> YesNo:
        return "yes" if statement.endswith("正しい") else "no"

    def answer_from_knowledge(self, _statement: str) -> YesNo:
        return "yes"


class TestGenerateQuestions:
    @pytest.fixture(autouse=True)
    def _fake_model(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(
            generate_questions, "create_bedrock_question_model", lambda *_: _FakeModel()
        )

    def _run(self, paths: QuizPaths, index_path: Path, *extra: str) -> int:
        return generate_questions.main([*_args(paths), "--index", str(index_path), *extra])

    def test_候補を保存しもう一度動かすと増えたブロックの分だけ足す(
        self,
        paths: QuizPaths,
        index_path: Path,
        add_block: AddBlock,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        create_document(paths.topics, lecture_topics())
        add_block(block_id(1), long_text("勾配"), page=1)
        assert self._run(paths, index_path) == 0
        first = load_document(paths.candidates, CandidateSet)
        assert [c.source.block_id for c in first.candidates] == [block_id(1)]
        assert "教材なしの正答率: 1/1（100%）" in capsys.readouterr().out

        add_block(block_id(2), long_text("畳込"), page=2)
        assert self._run(paths, index_path) == 0
        second = load_document(paths.candidates, CandidateSet)
        assert second.candidates[0] == first.candidates[0]
        assert [c.source.block_id for c in second.candidates] == [block_id(1), block_id(2)]

    def test_数えるだけならモデルを呼ばず保存もしない(
        self,
        paths: QuizPaths,
        index_path: Path,
        add_block: AddBlock,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        monkeypatch.setattr(generate_questions, "create_bedrock_question_model", None)
        create_document(paths.topics, lecture_topics())
        add_block(block_id(1), long_text("勾配"), page=1)
        assert self._run(paths, index_path, "--count-only") == 0
        assert "a の名前: 1" in capsys.readouterr().out
        assert not paths.candidates.exists()

    def test_別のモデルで作った候補には足さない(
        self, paths: QuizPaths, index_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        _prepare(paths, candidate(1))
        assert self._run(paths, index_path, "--model", "other") == 1
        assert "fake-model" in capsys.readouterr().err

    def test_トピックの定義がなければパスを示して失敗する(
        self, paths: QuizPaths, index_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        assert self._run(paths, index_path) == 1
        assert str(paths.topics) in capsys.readouterr().err


class TestAnswerQuestionsBlind:
    def test_途中でやめても答えた分は残り続きから始められる(
        self, paths: QuizPaths, press: Keys, capsys: pytest.CaptureFixture[str]
    ) -> None:
        _prepare(paths, candidate(1), candidate(2), candidate(3))
        press(["y", "x", "n"])
        assert answer_questions_blind.main(_args(paths)) == 0
        assert [a.answer for a in load_records(paths.blind_answers, BlindAnswer)] == ["yes", "no"]

        press(["y"])
        assert answer_questions_blind.main(_args(paths)) == 0
        answers = load_records(paths.blind_answers, BlindAnswer)
        assert len({a.question_id for a in answers}) == 3
        assert "解説" not in capsys.readouterr().out


class TestReviewQuestions:
    def test_使うか使わない理由を記録し途中からも始められる(
        self, paths: QuizPaths, press: Keys, capsys: pytest.CaptureFixture[str]
    ) -> None:
        _prepare(paths, candidate(1), candidate(2), candidate(3))
        press(["y", "2"])
        assert review_questions.main(_args(paths)) == 0
        first, second = load_records(paths.reviews, Review)
        assert first.verdict.kind == "usable"
        assert second.verdict.kind == "rejected"
        assert second.verdict.reason == "ambiguous"
        assert "使える: 1/2 問（50%）" in capsys.readouterr().out

        press(["y"])
        assert review_questions.main(_args(paths)) == 0
        assert len({r.question_id for r in load_records(paths.reviews, Review)}) == 3

    def test_1つ前に戻ってやり直すとあとの確認を使う(
        self, paths: QuizPaths, press: Keys, capsys: pytest.CaptureFixture[str]
    ) -> None:
        _prepare(paths, candidate(1), candidate(2))
        press(["b", "1", "b", "y", "y"])
        assert review_questions.main(_args(paths)) == 0
        assert "使える: 2/2 問（100%）" in capsys.readouterr().out

    def test_検証用を作る講義では全問に答えるまで確認を始めない(
        self, paths: QuizPaths, press: Keys, capsys: pytest.CaptureFixture[str]
    ) -> None:
        _prepare(paths, candidate(1), candidate(2), has_validation_set=True)
        append_record(paths.blind_answers, answer_to(candidate(1)))
        press(["y"])
        assert review_questions.main(_args(paths)) == 1
        captured = capsys.readouterr()
        assert "あと 1 問" in captured.err
        assert "正解" not in captured.out

        append_record(paths.blind_answers, answer_to(candidate(2)))
        assert review_questions.main(_args(paths)) == 0


class TestExportQuestions:
    def _reviewed(self, paths: QuizPaths, pairs: int, *, has_validation_set: bool) -> None:
        candidates = [
            candidate(n, slug, "yes" if n % 2 else "no")
            for t, slug in enumerate("abc")
            for n in range(t * pairs * 2 + 1, (t + 1) * pairs * 2 + 1)
        ]
        _prepare(paths, *candidates, has_validation_set=has_validation_set)
        for c in candidates:
            append_record(paths.reviews, usable(c))

    def test_出題用と検証用を書き出しトピックごとの内訳を表示する(
        self, paths: QuizPaths, capsys: pytest.CaptureFixture[str]
    ) -> None:
        self._reviewed(paths, 8, has_validation_set=True)
        assert export_questions.main(_args(paths)) == 0
        assert len(load_document(paths.questions, QuestionSet).questions) == 24
        assert len(load_document(paths.validation, QuestionSet).questions) == 24
        assert "a の名前: はい 4、いいえ 4" in capsys.readouterr().out

    def test_検証用が足りなければ書き出さずに知らせる(
        self, paths: QuizPaths, capsys: pytest.CaptureFixture[str]
    ) -> None:
        self._reviewed(paths, 4, has_validation_set=True)
        assert export_questions.main(_args(paths)) == 0
        assert not paths.validation.exists()
        assert "検証用は作りません" in capsys.readouterr().out

    def test_受けられる数に届かないトピックを知らせる(
        self, paths: QuizPaths, capsys: pytest.CaptureFixture[str]
    ) -> None:
        self._reviewed(paths, 1, has_validation_set=False)
        assert export_questions.main(_args(paths)) == 0
        assert "a の名前は 2 問" in capsys.readouterr().out

    @pytest.mark.parametrize("existing", ["questions", "validation"])
    def test_一度分けた組は作り直さない(
        self, paths: QuizPaths, existing: str, capsys: pytest.CaptureFixture[str]
    ) -> None:
        self._reviewed(paths, 8, has_validation_set=True)
        assert export_questions.main(_args(paths)) == 0
        getattr(paths, "questions" if existing == "validation" else "validation").unlink()
        before = getattr(paths, existing).read_bytes()

        assert export_questions.main(_args(paths)) == 1
        assert getattr(paths, existing).read_bytes() == before
        assert "既に" in capsys.readouterr().err

    def test_確認していない問題が残っていれば書き出さない(
        self, paths: QuizPaths, capsys: pytest.CaptureFixture[str]
    ) -> None:
        _prepare(paths, candidate(1), candidate(2))
        append_record(paths.reviews, rejected(candidate(1)))
        assert export_questions.main(_args(paths)) == 1
        assert "あと 1 問" in capsys.readouterr().err
        assert not paths.questions.exists()
