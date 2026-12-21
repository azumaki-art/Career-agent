# CareerAgent 開発環境

M3-1 のユーザー登録 API とログインの認証判定までを対象とする。JWT 発行とログイン API は未実装。

## 登録処理を読む

1. `backend/app/schemas/user.py` で入力と公開項目を確認する。
2. `backend/app/services/user_service.py` の `register_user` で、事前検索、ハッシュ化、INSERT、公開項目への変換を追う。呼び出すたびに未使用のセッションを渡す。
3. `backend/app/api/auth.py` で重複エラーを HTTP 409 に変換する。
4. `backend/tests/test_registration.py` で、保存途中の失敗や制約違反を試す。

## ログインの認証判定を読む

1. `backend/app/schemas/user.py` の `UserLogin` はメールアドレスとパスワードを受け取る。`UserCreate` はこのクラスを継承して表示名を追加する。
2. `backend/app/services/user_service.py` の `authenticate_user` は、登録済みのハッシュ値または `None` を検証関数に渡す。認証情報が正しいときだけアカウントの状態を判定する。
3. `backend/tests/test_authentication.py` で、有効・無効・未登録・DB 障害の各ケースを確認できる。
4. 次の練習は `backend/exercises/task_003.py`。認証済みのユーザーから JWT に入れる項目を組み立てる。署名と API への接続は後続の作業で行う。

## テスト

PowerShell で WorkResearch の直下から実行する。既存の仮想環境を使う場合は作成を省略できる。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r CareerAgent/backend/requirements-test.txt
Set-Location CareerAgent/backend
..\..\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

テストではインメモリ SQLite を使う。PostgreSQL の制約名の判定は例外を再現して検証する。実際の同時登録は別途 PostgreSQL で確認する。

## Docker Compose で API を起動する

Docker Desktop の Linux エンジンを起動し、CareerAgent ディレクトリで作業する。
初回は `.env.example` を `.env` にコピーし、ローカル開発専用のランダムな値を `POSTGRES_PASSWORD` に設定する。既存の設定ファイルは保持する。

```powershell
docker compose up --build
```

起動時に Alembic が pgvector と users テーブルを準備する。
http://127.0.0.1:8000/docs の `POST /api/v1/auth/register` で架空のメールアドレス、パスワード、表示名を入力する。初回は 201、同じメールアドレスでの再登録は 409 を期待する。
開発中はメールアドレス全体を小文字に統一する。パスワードは空文字と UTF-8 で 72 バイトを超える値を拒否する。強度の要件は未確定。

終了時は `docker compose down` を実行する。データは名前付きボリュームに残る。
