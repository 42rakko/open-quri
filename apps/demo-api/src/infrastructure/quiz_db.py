"""quiz.sqlite - 理解度チェックを受けた記録のデータベース

会話の chat.sqlite とは変わる理由が違うので分ける。問題のファイルを直しても過去の結果が
変わらないように、受けた時点の問題文・正解・解説・根拠・トピックも保存する。
"""

import sqlite3
from pathlib import Path

# 既存の表の列や制約を変えたら増やし、_migrate に移行を足す。表を足すだけなら増やさなくてよい
_SCHEMA_VERSION = 1

_QUIZ_SCHEMA_DDL = """
CREATE TABLE IF NOT EXISTS quiz_sessions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    external_id TEXT NOT NULL UNIQUE,
    course_slug TEXT NOT NULL,
    lecture_slug TEXT NOT NULL,
    -- 画面が提出ごとに作る識別子。NULL は再送を見分けない提出で、いくつあってもよい
    submission_id TEXT,
    -- UTC の ISO 8601。桁数をそろえて書くので、文字列のまま時刻の順に並ぶ
    created_at TEXT NOT NULL,
    UNIQUE (course_slug, lecture_slug, submission_id)
);

CREATE TABLE IF NOT EXISTS quiz_session_topics (
    session_id INTEGER NOT NULL REFERENCES quiz_sessions(id),
    slug TEXT NOT NULL,
    name TEXT NOT NULL,
    position INTEGER NOT NULL,
    PRIMARY KEY (session_id, slug)
);

CREATE TABLE IF NOT EXISTS quiz_answers (
    session_id INTEGER NOT NULL REFERENCES quiz_sessions(id),
    question_id TEXT NOT NULL,
    position INTEGER NOT NULL,
    -- NULL はスキップ
    answer TEXT CHECK (answer IN ('yes', 'no')),
    elapsed_ms INTEGER NOT NULL,
    topic_slug TEXT NOT NULL,
    statement TEXT NOT NULL,
    correct_answer TEXT NOT NULL CHECK (correct_answer IN ('yes', 'no')),
    explanation TEXT NOT NULL,
    source_block_id TEXT NOT NULL,
    source_material_title TEXT NOT NULL,
    source_page_number INTEGER NOT NULL,
    source_content TEXT NOT NULL,
    PRIMARY KEY (session_id, question_id),
    FOREIGN KEY (session_id, topic_slug) REFERENCES quiz_session_topics(session_id, slug)
);
"""


def _migrate(conn: sqlite3.Connection, path: Path) -> None:
    """既存の DB を、受けた記録を残したまま今の形にする

    CREATE TABLE IF NOT EXISTS は既存の表を直さないので、足りない列はここで足す。
    """
    version = conn.execute("PRAGMA user_version").fetchone()[0]
    if version > _SCHEMA_VERSION:
        raise RuntimeError(
            f"既存の quiz.sqlite は、この demo-api より新しい版で作られています: {path}\n"
            "demo-api を更新するか、quiz.sqlite を別の場所に移してから起動し直してください。"
            "移すと、理解度チェックを受けた記録は空の状態から始まります。"
        )
    columns = {row["name"] for row in conn.execute("PRAGMA table_info(quiz_sessions)")}
    # 版番号を付ける前の DB には、submission_id があるものとないものがある
    if columns and "submission_id" not in columns:
        # 途中で止まって列だけが残ると、次の起動で制約を足せないので、まとめて確定する
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("ALTER TABLE quiz_sessions ADD COLUMN submission_id TEXT")
        conn.execute(
            """
            CREATE UNIQUE INDEX quiz_sessions_submission
            ON quiz_sessions (course_slug, lecture_slug, submission_id)
            """
        )
        conn.commit()


def init_quiz_db(path: Path) -> sqlite3.Connection:
    """quiz.sqlite を初期化して接続を返す

    Raises:
        RuntimeError: 既存の DB が、この demo-api より新しい版で作られている
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    try:
        _migrate(conn, path)
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA journal_mode = WAL")
        conn.executescript(_QUIZ_SCHEMA_DDL)
        conn.execute(f"PRAGMA user_version = {_SCHEMA_VERSION}")
        conn.commit()
    except Exception:
        conn.close()
        raise
    return conn
