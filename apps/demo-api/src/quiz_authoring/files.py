"""問題づくりのファイルの読み書き"""

from pathlib import Path

from pydantic import BaseModel, ConfigDict, ValidationError

from src.quiz_authoring.errors import QuizAuthoringError


class Document(BaseModel):
    """問題づくりのファイルに書くもの"""

    model_config = ConfigDict(extra="forbid", frozen=True)


def load_document[T: Document](path: Path, model: type[T]) -> T:
    """
    Raises:
        QuizAuthoringError: ファイルを読めないか、形式が正しくない
    """
    try:
        return model.model_validate_json(path.read_bytes())
    except OSError as e:
        raise QuizAuthoringError(f"ファイルを読めません: {path}（{e.strerror}）") from e
    except ValidationError as e:
        raise QuizAuthoringError(f"ファイルの形式が正しくありません: {path}\n{e}") from e


def create_document(path: Path, document: Document) -> None:
    """
    Raises:
        QuizAuthoringError: 既にファイルがあるか、書けない
    """
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("x", encoding="utf-8") as file:
            file.write(document.model_dump_json(indent=2) + "\n")
    except OSError as e:
        raise QuizAuthoringError(f"ファイルを作れません: {path}（{e.strerror}）") from e


def replace_document(path: Path, document: Document) -> None:
    """途中で失敗しても元のファイルが壊れないように、別名で書いてから置き換える

    Raises:
        QuizAuthoringError: 書けない
    """
    temporary = path.with_suffix(".tmp")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary.write_text(document.model_dump_json(indent=2) + "\n", encoding="utf-8")
        temporary.replace(path)
    except OSError as e:
        raise QuizAuthoringError(f"ファイルに書けません: {path}（{e.strerror}）") from e


def append_record(path: Path, record: Document) -> None:
    """JSONL に 1 件を書き足す。人の作業を、途中でやめても失わないため

    Raises:
        QuizAuthoringError: 書けない
    """
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as file:
            file.write(record.model_dump_json() + "\n")
    except OSError as e:
        raise QuizAuthoringError(f"ファイルに書けません: {path}（{e.strerror}）") from e


def load_records[T: Document](path: Path, model: type[T]) -> list[T]:
    """JSONL を読む。まだファイルがなければ、作業を始めていないので空とする

    Raises:
        QuizAuthoringError: ファイルを読めないか、形式が正しくない
    """
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return []
    except OSError as e:
        raise QuizAuthoringError(f"ファイルを読めません: {path}（{e.strerror}）") from e
    records = []
    for number, line in enumerate(lines, start=1):
        try:
            records.append(model.model_validate_json(line))
        except ValidationError as e:
            raise QuizAuthoringError(
                f"ファイルの形式が正しくありません: {path} の {number} 行目\n{e}"
            ) from e
    return records
