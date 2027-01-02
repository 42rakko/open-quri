# Quri Demo API

learning-app の動作確認用の簡易 API サーバ（受講者向け契約サブセット準拠・FastAPI）です。
教材の事前索引（`index.sqlite`）に対するローカル検索（キーワード + ベクトル）つきの
RAG チャットを、単体で動く形で提供します。

- 検索エンジン本体: [`packages/chat-core`](../../packages/chat-core)（`quri-chat-core`）
- 検索の実装: sqlite による `Retriever` 実装（このアプリの `src/infrastructure/retrieval/`）

## 必要なもの

- [uv](https://docs.astral.sh/uv/) 0.12.10 以降（`pnpm dev` の事前チェックは `uv run --no-build` で動かす。古い uv では
  チェックが失敗して MSW モックモードで起動するので、`uv self update` で更新する）
- 次のどちらかの API キー（チャット応答とクエリ埋め込みに使用。各自で用意）
  - OpenAI API キー（`LLM_PROVIDER=openai`。既定）
  - Gemini API キー（`LLM_PROVIDER=gemini`。[Google AI Studio](https://aistudio.google.com/apikey) の無料枠でよい。
    [Gemini（無料枠）で動かす](#gemini無料枠で動かす)を参照）

## セットアップ

```bash
cd apps/demo-api
uv sync --all-extras
```

## サーバの起動

教材索引（後述）を用意したうえで、環境変数を設定して起動します。

```bash
# .env または環境変数で設定
LLM_PROVIDER=openai                    # 既定値（openai か gemini。チャット応答とクエリ埋め込みの提供元）
OPENAI_API_KEY=sk-...                  # LLM_PROVIDER=openai のとき必須
GEMINI_API_KEY=...                     # LLM_PROVIDER=gemini のとき必須
ANSWER_AGENT_MODEL_NAME=gpt-5.6-luna   # 必須（LLM_PROVIDER のモデル名。Gemini なら例: gemini-3.5-flash-lite）
INDEX_DB_PATH=data/index.sqlite        # 既定値
CHAT_DB_PATH=data/chat.sqlite          # 既定値（gitignore 済み・使い捨て）
QUIZ_QUESTIONS_DIR=data/quiz/questions # 既定値（理解度チェックの出題用の問題の置き場所）
QUIZ_DB_PATH=data/quiz.sqlite          # 既定値（理解度チェックを受けた記録。gitignore 済み）
MATERIALS_DIR=data/materials           # 既定値（教材ファイルの静的配信元）
PUBLIC_BASE_URL=http://localhost:8001  # 既定値（教材ファイルの配信 URL に使う）
CORS_ORIGINS=http://localhost:5173     # 既定値（learning-app の dev サーバ origin。複数はカンマ区切り）
QURI_TRACE=1                           # 任意（回答までの流れを書き出す。後述「トレースを読む」）
QURI_TRACE_FILE=data/traces.jsonl      # 既定値（トレースの書き出し先）

uv run uvicorn "src.main:create_app" --factory --reload --host 127.0.0.1 --port 8001
```

- `.env.example` を `.env` に写して値を入れると、上の設定をまとめて用意できます
  （`.env.example` では `QURI_TRACE=1` にしてあります）
- 必須設定や索引が欠けている場合は、設定方法を案内するエラーで起動に失敗します
- 索引を作った埋め込みモデルが `LLM_PROVIDER` の埋め込みモデルと違う場合も、両方のモデル名を示す
  エラーで起動に失敗します（[埋め込みモデルの照合](#埋め込みモデルの照合)）
- 会話履歴は `chat.sqlite` に保存されます。壊れた場合は削除すれば空の状態で再生成されます
- バージョン分岐導入前など、現行スキーマと互換性のない `chat.sqlite` は自動移行されません。
  エラーの案内に従って旧DBを削除し、demo-apiを再起動して空のDBを再生成してください

## トレースを読む

`QURI_TRACE=1` で起動すると、質問ごとに回答までの流れ（トレース）を、demo-api のターミナルと
`QURI_TRACE_FILE`（既定 `data/traces.jsonl`）に書き出します。未設定なら何も書き出しません。

ターミナルには、1 回の質問ぶんを区切りの中にまとめて出します。

```
--- trace ---
[question]    演習用のブランチを作り直したいときのコマンドを教えてください。
[tool call]   keyword_search(query="ブランチ 作り直す lec08")
[tool return] 5件
              c51d5265 第8回_演習資料       keyword 1.00  準備：lec08 ブランチを作る …
              …
[answer basis] grounded  申告 2 / 採用 1 / 外した 1
              97d4b158-a46b-4f8e-…  検索で返っていない ID
[citations]   第8回_演習資料
[answer]      1,234字  12.3秒  入力 8,123 / 出力 912 トークン
[versions]    model=gpt-5.6-luna  prompt=3f2a9c01d4e7
--- end trace ---
```

- `[tool call]` / `[tool return]`: AI が呼んだ検索のツールと検索語、返ったチャンク（ID の先頭 8 文字・
  教材名・検索の種類・スコア・本文の先頭）
- `[answer basis]`: AI が `record_answer_basis` で申告した回答の種類（answer_type）と、根拠に申告した
  チャンクの数・引用に採った数・外した数。外した ID は全桁と理由を出します
  - `UUID として読めない ID`（`invalid_uuid`）
  - `検索で返っていない ID`（`not_returned`）: 申告の時点までに、その会話の検索で返っていない
  - `表示可（visible）でない ID`（`not_visible`）: 返ってはいるが、受講者に出さない教材
  - AI が申告せずに答えたときは `申告なし` と出し、引用も出しません
- `[versions]`: 回答に使ったモデルと、システムプロンプトの版（全文の SHA-256 の先頭 12 文字）

JSONL には同じ中身を 1 回の質問につき 1 行で書きます。ターミナルに出ない回答の本文、
チャンク本文の先頭 120 文字、スレッドとシーケンスの ID、教材索引のパスと更新日時も入ります。
`answer_basis.declared` が `false` なら、AI は申告せずに答えています。システムプロンプトの全文は、
同じハッシュで初めて出たときだけ `data/prompts/<hash>.txt` に書きます。

`embedding_input_tokens` は、検索の質問文を埋め込みに変えたときの入力トークン数の合計です。回答の生成の
トークン数（`usage`）には含みません。数えるのは `LLM_PROVIDER=bedrock` のときだけです。`0` はベクトル検索を
使わなかったこと、`null` は数えていないこと（OpenAI と Gemini）を表します。

`traces.jsonl` には質問の文面が入るため、コミットしないでください（`.gitignore` 済み）。

`jq` で分類したり数えたりできます。

```bash
# answer_type ごとの件数（申告しなかった回答は undeclared）
jq -s 'group_by(.answer_basis.answer_type // "undeclared")
  | map({answer_type: (.[0].answer_basis.answer_type // "undeclared"), count: length})' data/traces.jsonl

# 引用から外した ID がある質問の一覧
jq -c 'select((.answer_basis.rejected // []) | length > 0)
  | {ts, question, rejected: .answer_basis.rejected}' data/traces.jsonl

# システムプロンプトの版ごとの件数（変更の前後を比べる）
jq -s 'group_by(.versions.system_prompt_sha256)
  | map({prompt: .[0].versions.system_prompt_sha256, count: length})' data/traces.jsonl
```

## learning-app との接続

learning-app を**ローカル demo-api モード**（Auth0 なし・このサーバへ直接接続）で起動すると、
ブラウザから教材検索つきチャットを通しで試せます。

いちばん簡単なのはリポジトリルートの `pnpm dev` です。demo-api の前提
（`uv` / `LLM_PROVIDER` に対応する API キー / `ANSWER_AGENT_MODEL_NAME` / `data/index.sqlite`）が揃っていれば、
demo-api（`http://localhost:8001`）と learning-app（`http://localhost:5173`）を同時に起動し、
`VITE_API_BASE_URL=http://localhost:8001` を渡してローカル demo-api モードで繋ぎます
（揃っていなければ MSW モックモードにフォールバック）。手順の全体像はルートの
[`README.md`](../../README.md) を参照してください。

demo-api と learning-app を別々に起動したい場合:

```bash
# 1) このディレクトリで demo-api を起動（上記「サーバの起動」参照）
uv run uvicorn "src.main:create_app" --factory --reload --host 127.0.0.1 --port 8001

# 2) 別ターミナルで learning-app をローカル demo-api モードで起動
#    apps/learning-app/.env.local に VITE_AUTH0_* が残っていると Auth0 モードに
#    なるため、ローカル demo-api モードでは空にしておくこと。
cd ../learning-app
VITE_API_BASE_URL=http://localhost:8001 pnpm dev   # http://localhost:5173
```

接続まわりの要点:

- **CORS**: ブラウザは `http://localhost:5173` から `http://localhost:8001` へ直接アクセスします。
  demo-api は `CORS_ORIGINS`（既定 `http://localhost:5173`）の origin を許可します。learning-app を
  別ポートで動かす場合はその origin を `CORS_ORIGINS` に追加してください。
- **認証なしの単一ユーザー**: ローカル demo-api モードは Auth0 を使いません。`PUT /v1/users/me` は
  冪等な no-op で、固定の `external_id`（`00000000-0000-0000-0000-000000000001`）を含む 200 を返します。
  ユーザー設定（表示言語など）は `chat.sqlite` に単一ユーザー分だけ保存されます。
- **教材ファイルの配信**: 教材本文は `MATERIALS_DIR` から `GET /static/materials/<file>` で配信されます。
  検索対象に索引化できるのは `.txt` / `.md` のみですが、ビューア表示用のファイルとしては
  `manifest.json` の `file` に置いた任意形式が静的配信されます。
- **未提供の機能**: 以下は open-quri では提供しておらず、該当 API は未実装です。
  いずれも画面は壊れず（サイレント劣化）、それ以外の受講者向け機能は通しで動作します。
  - 講師質問インボックス（`/v1/users/me/instructor-questions`）… 未実装（`404` → インボックス空表示）
  - 推薦トピック（`/v1/users/me/recommended-topics`）… 未実装（`404` → 推薦 pill / サジェスト非表示）

## 配布された教材索引（index.sqlite）を使う

教材索引（`index.sqlite`）と教材ファイルを**配布された場合**は、自分で索引を作る必要は
ありません。配布物は `apps/demo-api/data/` にそのまま展開できる構成で配られます。索引には
チャンクの埋め込みが含まれており、**検索はこの SQLite だけで完結します**（別途ベクトル
データベースは不要です）。

1. 配布された `data/` ディレクトリを `apps/demo-api/` に展開する。既定パス
   （`INDEX_DB_PATH=data/index.sqlite` / `MATERIALS_DIR=data/materials`）に一致するため、
   パス系の環境変数を設定する必要はありません。

   ```
   apps/demo-api/data/
   ├── index.sqlite          # 教材索引（メタデータ + 本文ブロック + 埋め込み）
   └── materials/            # 教材ファイル（PDF 等。索引の materials.file_name と同名）
       └── ...
   ```

2. `LLM_PROVIDER` と、それに対応する API キー、`ANSWER_AGENT_MODEL_NAME` を設定する
   （[サーバの起動](#サーバの起動)と同じ。API キーはクエリ埋め込みとチャット応答に使われます）。
   `LLM_PROVIDER` は、**配布された索引を作ったときと同じもの**にしてください。Gemini の埋め込みで
   作られた索引なら `LLM_PROVIDER=gemini`、OpenAI の埋め込みなら `LLM_PROVIDER=openai`（既定）です。
   違うと起動時にエラーになります（[埋め込みモデルの照合](#埋め込みモデルの照合)）。
3. [サーバの起動](#サーバの起動)の手順でサーバを起動し、learning-app から接続する。

```bash
# data/ を apps/demo-api/ に展開した状態で
uv run uvicorn "src.main:create_app" --factory --reload --host 127.0.0.1 --port 8001
```

- 配布された索引は**そのまま使えます**。`build_index.py` を実行する必要はありません
  （実行すると索引が作り直されます）。
- 索引は読み取り専用です。起動時に「教材索引のスキーマバージョンが一致しません」と出た
  場合は、この demo-api のバージョンに合う `index.sqlite` を配布元から取得し直してください。
- 教材ビューアでファイルが 404 になる場合は、`MATERIALS_DIR` 内のファイル名が索引の
  `materials.file_name` と一致しているか確認してください。
- `apps/demo-api/data/` は `.gitignore` 済みです。配布された `index.sqlite` や教材ファイルを置いても
  コミットされません。

## 教材索引（index.sqlite）の作り方

教材ディレクトリを用意し、`manifest.json` で構成を記述します。
対応形式はテキスト教材（`.txt` / `.md`）のみです
（PDF / ipynb の索引化は VLM OCR に依存するため未対応）。

```
data/materials/
├── manifest.json
├── nn.txt
└── prob.txt
```

`manifest.json` の例:

```json
{
  "courses": [
    {
      "slug": "ml-basics",
      "title": "機械学習入門",
      "lectures": [
        {
          "slug": "nn",
          "title": "ニューラルネットワーク",
          "materials": [
            { "title": "NN 講義ノート", "file": "nn.txt" },
            { "title": "非公開ドラフト", "file": "draft.txt", "visible": false }
          ]
        }
      ]
    }
  ]
}
```

- `file` は教材ディレクトリからの相対パス
- `visible: false` の教材は検索（LLM への文脈提供）には使われますが、
  受講者への出典表示には出ません（matsuolab/quri と同じ可視性セマンティクス）
- `google_drive_file_id`（任意）を付けると、その教材の閲覧画面に「Colab で開く」導線が出ます
  （`https://colab.research.google.com/drive/{id}` を新規タブで開く）

索引の生成（チャンクの埋め込みの生成に、`LLM_PROVIDER` に対応する API キーが必要です）:

```bash
# OpenAI の埋め込み（text-embedding-3-large・3072 次元）で作る
OPENAI_API_KEY=sk-... uv run python scripts/build_index.py \
  --materials-dir data/materials --output data/index.sqlite

# Gemini の埋め込み（gemini-embedding-001・768 次元）で作る
LLM_PROVIDER=gemini GEMINI_API_KEY=... uv run python scripts/build_index.py \
  --materials-dir data/materials --output data/index.sqlite
```

`LLM_PROVIDER` と API キーは、サーバと同じく環境変数か `.env` から読みます。索引には使った埋め込み
モデルが記録されるので、サーバは**索引を作ったときと同じ `LLM_PROVIDER`** で起動してください。

### 埋め込みモデルの照合

ベクトル検索は、質問の埋め込みと索引のチャンクの埋め込みを比べます。違うモデルの埋め込み同士は
比べても意味がないため、サーバは起動時に、索引に記録された埋め込みモデル（名前と次元数）が
`LLM_PROVIDER` の埋め込みモデルと同じかを確かめます。

| `LLM_PROVIDER` | チャット応答 | 質問と索引の埋め込み |
|---|---|---|
| `openai`（既定） | `ANSWER_AGENT_MODEL_NAME` の OpenAI モデル | `text-embedding-3-large`（3072 次元） |
| `gemini` | `ANSWER_AGENT_MODEL_NAME` の Gemini モデル | `gemini-embedding-001`（768 次元） |

違う場合は、次のようなエラーで起動に失敗します。索引を作ったときと同じ `LLM_PROVIDER` で起動するか、
いまの `LLM_PROVIDER` で `build_index.py` を実行して索引を作り直してください。

```
教材索引の埋め込みモデルが、検索に使う埋め込みモデルと一致しません。
  索引を作ったモデル: text-embedding-3-large（3072 次元）
  検索に使うモデル:   gemini-embedding-001（768 次元）
```

## Gemini（無料枠）で動かす

OpenAI のキーがなくても、Google AI Studio の無料枠の Gemini API キーだけで動かせます。

1. [Google AI Studio](https://aistudio.google.com/apikey) で API キーを作る
2. `apps/demo-api/.env` に次を書く（`GEMINI_API_KEY` を環境変数で渡しているなら、その行は不要）

   ```bash
   LLM_PROVIDER=gemini
   GEMINI_API_KEY=...
   ANSWER_AGENT_MODEL_NAME=gemini-3.5-flash-lite
   ```

3. Gemini の埋め込みで作った索引を用意する。配布された索引を使うか、
   [教材索引の作り方](#教材索引indexsqliteの作り方)に従って `.env` を書いたこのディレクトリで作る

   ```bash
   uv run python scripts/build_index.py --materials-dir data/materials --output data/index.sqlite
   ```

4. リポジトリルートで `pnpm dev` を実行する（または[サーバの起動](#サーバの起動)の手順で起動する）

### 無料枠の上限に達したとき

無料枠には 1 分あたり・1 日あたりの上限があります。上限の値は
[Gemini API のレート制限のページ](https://ai.google.dev/gemini-api/docs/rate-limits)で確認してください。
1 つの質問で、回答のモデルを検索ツールの呼び出しと回答の生成のために複数回（最大 10 回）、
埋め込みモデルを `vector_search` の呼び出しごとに 1 回呼ぶため、続けて質問すると早く上限に達します。

上限に達したときの表示と対処:

| どこで上限に達したか | 画面の表示 | サーバのログ |
|---|---|---|
| 回答のモデル | チャットに「AIの応答を生成できませんでした。しばらくしてからもう一度お試しください。」 | `LLM API エラー: status_code=429` |
| 質問の埋め込み | エラーは出ず、教材を検索できないまま回答が返る（キーワード検索の結果だけで答えることがある） | `vector_search 例外` と `429 RESOURCE_EXHAUSTED` |

- 1 分あたりの上限なら、1 分ほど待ってから送り直してください
- 1 日あたりの上限なら、上限が戻るまで待つか、別のモデル（`ANSWER_AGENT_MODEL_NAME`）を試してください。
  上限はモデルごとに決まっています
- 大きな教材の索引を作ると、埋め込みの上限に達して `build_index.py` が途中で止まることがあります。
  時間をおいて実行し直してください（索引は毎回作り直されます）

## 教材の差し替え

1. 教材ディレクトリの `.txt` / `.md` と `manifest.json` を編集する
2. `build_index.py` を再実行する（`index.sqlite` は毎回作り直されます）

索引のスキーマは migration を持ちません。スキーマバージョンが合わない・壊れた場合は
`index.sqlite` を削除して再生成してください。

## テスト・lint

```bash
uv run pytest
uv run ruff check --fix . && uv run ruff format .
```

テストはフェイク埋め込みとフェイクの Gemini API を使うため、API キーなしで実行できます。

## 評価用質問セット

検索と回答の質を測るための、質問と正解の一覧です。講義資料に由来するため、`data/evaluation/`
（`.gitignore` 済み）に置き、コミットしないでください。

```json
{
  "source_index_sha256": "<配布された index.sqlite の SHA-256>",
  "questions": [
    {
      "id": "q01",
      "kind": "in_scope",
      "question": "勾配降下法とは何ですか？",
      "scope": {"type": "lecture", "course_slug": "<コース>", "lecture_slug": "<講義>"},
      "expected_block_groups": [["<ブロックの ID>", "<同じ内容の別のブロックの ID>"]],
      "answer_points": "損失が小さくなる向きに重みを更新する"
    },
    {
      "id": "q02",
      "kind": "out_of_scope",
      "question": "おいしいカレーの作り方は？",
      "scope": {"type": "course", "course_slug": "<コース>"}
    }
  ]
}
```

- `kind`: `in_scope` は教材に答えがある質問、`out_of_scope` は教材に答えがない質問（ないと伝えるのが正解）
- `expected_block_groups`: 引用してほしいブロックの組の一覧。同じ内容が複数の教材にあるため、
  1 組の中のどれか 1 つを引用すれば、その組を引用できたとみなします
- `answer_points`: 正解に含まれているべき要点

```bash
# 期待するブロックを探す（ほぼ同じ内容のブロックは「同じ内容」としてまとめて出る）
uv run python scripts/search_blocks.py "勾配降下法 学習率" --lecture <講義>

# 形式と、索引との組み合わせを確かめる
uv run python scripts/check_question_set.py data/evaluation/questions.json
```

## 回答を測る

評価用質問セットを起動中の demo-api に 1 問ずつ送り、速さ・費用・正しさを測ります。採点は
Bedrock のモデル（Judge）が行います。結果は回答の本文を含むので、`data/evaluation/` に置き、
コミットしないでください。

```bash
# 1. 測定ごとに新しいトレースファイルを指定して、demo-api を起動する（.env は LLM_PROVIDER=bedrock）
QURI_TRACE=1 QURI_TRACE_FILE=data/evaluation/run1.trace.jsonl AWS_PROFILE=<プロファイル> \
  uv run uvicorn "src.main:create_app" --factory --host 127.0.0.1 --port 8001

# 2. 別のターミナルで測る。終わると、集計を Markdown の表で表示する
AWS_PROFILE=<プロファイル> uv run python scripts/measure_answers.py data/evaluation/questions.json \
  --trace data/evaluation/run1.trace.jsonl --output data/evaluation/run1.jsonl

# 3. Judge の妥当性を確かめるため、10 問を人が採点し、Judge との一致率を見る
uv run python scripts/grade_answers.py data/evaluation/run1.jsonl --output data/evaluation/run1.human.json
uv run python scripts/summarize_measurement.py data/evaluation/run1.jsonl \
  --human data/evaluation/run1.human.json

# Judge を変えて採点し直す（回答は作り直さない）。--only-ungraded なら、採点不能の質問だけを埋める
AWS_PROFILE=<プロファイル> uv run python scripts/rescore_answers.py data/evaluation/run1.jsonl \
  --output data/evaluation/run1.rescored.jsonl --judge-model <モデル ID>
```

- エラーやタイムアウト（90 秒）で答えが返らなければ「失敗」とし、不正解に数えます。速さと費用の集計からは外します
- Judge が採点できなければ「採点不能」とし、正答率の分母から外します
- 測定どうしを比べるときは、質問セットの SHA-256 と Judge が同じであることを確かめてください

## 理解度チェックを出題する

`QUIZ_QUESTIONS_DIR` に講義ごとの問題ファイル（JSON）を置くと、learning-app の講義の画面から理解度チェックを
受けられます。問題は起動時に読むので、置いたり直したりしたら起動し直してください。形式が正しくないファイルが
あると、ファイル名を示すエラーで起動に失敗します。

この README とルートの README から作ったサンプルが [`samples/quiz/`](samples/quiz) にあります。試すときは、
`course_slug` と `lecture_slug` を手元の教材索引にある講義に書き換えて置いてください。

```bash
mkdir -p data/quiz/questions
cp samples/quiz/open-quri-docs.json data/quiz/questions/
```

問題ファイルの形式:

- `topics`: ちょうど 3 つ
- `questions[].question_id`: 受けた記録と照らす ID。問題文や解説を直しても変えません
- `questions[].correct_answer`: `yes` か `no`
- `questions[].source`: 根拠にした教材のブロック
- `questions[].state`: 省略すると `active`。一度出した問題は、過去の回答と照らせるように、ファイルから消さずに状態を変えます

| `state` | 意味 | 出題 |
|---|---|---|
| `active` | 出題中 | する |
| `retired` | 出題終了。過去の回答は有効 | しない |
| `invalid` | 無効。誤りが見つかったので、過去の回答も使わない | しない |

### 出題の決まり

1 回に 10 問を、3 つのトピックに 3 問ずつ割り当てます。残りの 1 問は、初めて出たときに答えた問題（スキップと、あとで正解を変えた問題を除く）が
最も少ないトピックに足します。トピックの中では、次の順に選びます。

1. まだ出していない問題。「はい」と「いいえ」をできるだけ同じ数にします
2. 直近の回答が、不正解かスキップだった問題
3. 直近の回答が正解だった問題。最後に答えた日が古い順です

2 と 3 の「直近の回答」には、次の節の解き直しも含みます。

受けた記録は `quiz.sqlite` に、そのときの問題文・正解・解説・根拠と一緒に保存します。あとで問題ファイルを直しても、
過去の結果は変わりません。結果の「根拠を見る」（`citation`）も、抜粋・ページ・教材名はこの記録から出し、教材の ID だけを
索引から引きます。根拠のブロックが今の索引にないか、教材が非公開なら、`citation` を返しません。古い形の `quiz.sqlite` は、起動時に記録を残したまま今の形に直します。

- 答えている間に問題文が変わった場合は採点せず、`error_code: quiz_question_changed` の `422` を返します。画面は、
  問題を取り直して受け直すように案内します
- 通信エラーのあとに同じ提出（`submission_id`）が再送されたら、新しい記録を作らず、保存済みの結果を返します

### 解き直しと経験値

間違えたかスキップした問題は「未クリア」になり、翌日から 1 問ずつ解き直せます。日付と週は、サーバーの時刻帯の
設定によらず日本時間で区切り、週は月曜に始まります。

| 起きたこと | 状態 |
|---|---|
| 初めての回答で正解した | クリア |
| 不正解、またはスキップした | 未クリア。翌日から解き直せる |
| 最後に間違えた日より後の日に正解した | クリア |
| クリアした問題を、あとで間違えた | 未クリアに戻る |
| 答えたあとで、問題ファイルの正解が変わった | 未クリア。その日から解き直せる |

- 状態は保存せず、回答の記録と今の問題ファイルから毎回求めます。数えるのは `active` の問題だけです
- 経験値は、問題を初めてクリアすると 10、講義を制覇すると 60 です。200 たまるごとにレベルが上がります
- 制覇の条件は、`active` の問題の 8 割以上と、どのトピックも半分以上をクリアしていることです。受けられる講義だけを判定します
- 得た経験値と制覇は、回答と同時に `quiz.sqlite` に保存します。あとで間違えても問題ファイルを直しても、減りません。
  問題ファイルを直しただけでは増えず、次の提出か解き直しのときに判定します
- 解き直しの回答は、理解度チェックの得点と受けた回数に影響しません
- 解き直しの回答には `submission_id` を必ず付けます。通信エラーのあとに同じ値で再送されたら、採点し直さず、
  保存済みの正誤・解説・経験値を返します。あとで問題ファイルを直しても同じ結果です

| API | 内容 |
|---|---|
| `GET /v1/users/me/learning-progress` | 週の連続記録と、コースごとのレベル・経験値・解き直せる問題の数 |
| `GET /v1/courses/{course_slug}/quiz/review-questions` | 今日解き直せる問題（正解は含まない） |
| `POST /v1/courses/{course_slug}/lectures/{lecture_slug}/quiz/reviews` | 解き直しの 1 問の回答を採点する。今日解き直せない問題は `422` |

### API 契約との違い

demo-api には問題を管理する画面がないため、次の点が [`packages/contracts`](../../packages/contracts) の説明と違います。

| 項目 | 契約の説明 | demo-api |
|---|---|---|
| 受けられる条件（`is_quiz_available`） | 公開済みの問題が 10 問以上 | どのトピックにも出題中の問題が 4 問以上あり、「はい」と「いいえ」が同じ数（問題の数が奇数なら差は 1 問） |
| コースの無効化（`quiz_disabled`） | 運営が決める設定値 | 受けられる講義が 1 つもないコースだけ `true` |
| 2 回目以降の出題 | 日数をあけて出し直す（間隔反復） | 日数は見ない。正解した問題は、最後に答えた日が古い順に出す |

## 理解度チェックの問題を作る

教材のブロックから「はい・いいえ」の問題の候補を作り、人が確認したものだけを出題用にします。
どのファイルも講義資料に由来するため、`data/quiz/`（`.gitignore` 済み）に置き、コミットしないでください。

まず、講義のトピックを `data/quiz/topics/<講義>.json` に書きます。索引にはトピックがないので、
教材のページ範囲で 3 つに分けます。

```json
{
  "course_slug": "<コース>",
  "lecture_slug": "<講義>",
  "has_validation_set": false,
  "topics": [
    {
      "slug": "gradient-descent",
      "name": "勾配降下法",
      "pages": [{"material_id": "<教材の ID>", "ranges": [{"first": 4, "last": 15}]}]
    }
  ]
}
```

- `topics`: ちょうど 3 つ。同じページを 2 つのトピックに入れることはできません
- `has_validation_set`: `true` にすると、理解度の推定の検証に使う問題を、出題用とは別に作ります

```bash
# 1. トピックごとに、問題の元にできるブロックの数がそろっているかを見る
uv run python scripts/generate_questions.py <講義> --count-only

# 2. 候補を作る。もう一度動かすと、まだ候補がないブロックの分だけを足す
AWS_PROFILE=<プロファイル> uv run python scripts/generate_questions.py <講義>

# 3. 正解を見ないで、すべての候補に答える（has_validation_set が true の講義だけ）
uv run python scripts/answer_questions_blind.py <講義>

# 4. 根拠と並べて、1 問ずつ「使う・使わない」を決める
uv run python scripts/review_questions.py <講義>

# 5. 出題用（questions/）と検証用（validation/）に書き出す
uv run python scripts/export_questions.py <講義>
```

- 候補は、正解を見せずに教材だけで解かせて、同じ答えになったものだけを残します。1 つのブロックからは 1 問だけです
- 3 と 4 は 1 問ごとに保存するので、Ctrl-C でやめても続きから始められます
- 書き出しでは、トピックごとに「はい」と「いいえ」を同じ数にします。出題用は 1 トピック 8 問までです
- 一度書き出した組は入れ替えません。すでにファイルがあれば、書き出しは失敗します

## 構成

```
src/infrastructure/
  index_db.py                  # index.sqlite のスキーマ・接続
  trace_log.py                 # トレースのターミナル・JSONL への書き出し（QURI_TRACE=1）
  question_files.py            # 理解度チェックの問題ファイルの読み込み
  quiz_db.py                   # quiz.sqlite（受けた記録・解き直し・獲得の記録）のスキーマ・接続
  quiz_records.py              # 理解度チェックと解き直しの保存で共通の、回答と獲得の記録の読み書き
  locked_connection.py         # 複数のリポジトリで共有する SQLite の接続
  index_builder.py             # manifest + テキスト教材 → 索引生成
  chunking.py                  # チャンク分割（matsuolab/quri の pipeline のコピー、150/20 トークン）
  embeddings.py                # Embedder Protocol と OpenAI / Gemini 実装
  llm_provider.py              # LLM_PROVIDER ごとのチャットモデルと Embedder の組み立て
  retrieval/sqlite_retriever.py  # keyword / vector の Retriever 実装
src/application/
  quiz.py                      # 理解度チェックの出題・採点・記録の読み出し
  quiz_selection.py            # 出題する 10 問の選び方
  quiz_session.py              # 受けた記録と採点
  quiz_review.py               # 解き直しの一覧・採点と、学習の進み具合
  quiz_clear.py                # 問題をクリアしているかの判定
  experience.py                # 経験値・レベル・講義の制覇の決まり
  weekly_streak.py             # 週の連続記録
  japan_time.py                # 日本時間の日付
samples/quiz/                  # 理解度チェックのサンプルの問題
scripts/build_index.py         # 索引ビルド CLI
scripts/check_settings.py      # pnpm dev の事前チェック（サーバと同じ設定の読み込みで確かめる）
src/evaluation/                # 評価用質問セット、回答の測定・採点・集計
scripts/search_blocks.py       # 質問セットの「期待するブロック」を探す CLI
scripts/check_question_set.py  # 質問セットの形式と、索引との組み合わせを確かめる CLI
scripts/measure_answers.py     # demo-api の回答を測る CLI
scripts/rescore_answers.py     # 保存済みの回答を採点し直す CLI
scripts/grade_answers.py       # 回答の一部を人が採点する CLI
scripts/summarize_measurement.py  # 測定結果を集計する CLI
src/quiz_authoring/            # 理解度チェックの問題の候補づくり・確認・書き出し
scripts/generate_questions.py  # 教材のブロックから問題の候補を作る CLI
scripts/answer_questions_blind.py  # 候補に、正解を見ないで答える CLI
scripts/review_questions.py    # 候補を人が 1 問ずつ確認する CLI
scripts/export_questions.py    # 確認済みの問題を、出題用と検証用に書き出す CLI
```

検索の挙動は matsuolab/quri の検索ツールに合わせています:

- keyword: トークン OR マッチ + ヒット数降順（ILIKE 互換の LIKE 検索）
- vector: コサイン類似度の総当たり、チャンク一致をブロック全文に展開（Small-to-Big）
- visible は検索層でフィルタしない（出典表示の境界はエンジン側）
- scope ヒット 0 件でも scope なしへのフォールバック検索はしない
