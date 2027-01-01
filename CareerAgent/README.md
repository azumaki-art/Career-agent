# CareerAgent 開発環境

M3-1 のユーザー登録、ログイン、JWT 発行と検証、本人情報の取得、パスワード変更、表示名の更新、全端末ログアウトまでを対象とする。

## 登録処理を読む

1. `backend/app/schemas/user.py` で入力と公開項目を確認する。
2. `backend/app/services/user_service.py` の `register_user` で、事前検索、ハッシュ化、INSERT、公開項目への変換を追う。呼び出すたびに未使用のセッションを渡す。
3. `backend/app/api/auth.py` で重複エラーを HTTP 409 に変換する。
4. `backend/tests/test_registration.py` で、保存途中の失敗や制約違反を試す。

## ログインの認証判定を読む

1. `backend/app/schemas/user.py` の `UserLogin` はメールアドレスとパスワードを受け取る。`UserCreate` はこのクラスを継承して表示名を追加する。
2. `backend/app/services/user_service.py` の `authenticate_user` は、登録済みのハッシュ値または `None` を検証関数に渡す。認証情報が正しいときだけアカウントの状態を判定する。
3. `backend/tests/test_authentication.py` で、有効・無効・未登録・DB 障害の各ケースを確認できる。
4. `backend/app/services/token_service.py` の `build_access_claims` に発行時刻と有効期間を渡す。署名するのはユーザー ID、発行時刻、有効期限、認証情報の版番号（`ver`）の4項目。既定の有効期間は30分。
5. `backend/tests/test_tokens.py` と `backend/tests/test_login_api.py` で、時刻の固定、署名の検証、ログイン成功時と失敗時の応答を確認できる。
6. `backend/app/api/deps.py` の `get_current_user` が Bearer トークンを受け取り、`resolve_current_user` に渡す。認証に失敗した場合は 401 に統一し、DB 障害はサーバー側で扱う。
7. `GET /api/v1/auth/me` はリクエストごとに新しいセッションで本人の状態を確認する。登録後にユーザーを無効化・削除すると、有効期限内のトークンも拒否される。

## 本人の表示名を変更する

ログイン時の Bearer トークンを付けて `PATCH /api/v1/auth/me` に `{"display_name": "  山田 太郎  "}` を送信する。本人の ID は認証処理で取得する。入力可能な項目は `display_name` だけで、ID や権限など別の項目があると 422 を返す。

登録・更新ともに前後の空白を除き、名前の途中の空白を保つ。正規化後の名前は 1〜100 文字とし、PostgreSQL が保存できない NUL 文字を拒否する。成功時は 200 と本人の公開情報が返る。同じ表示名を再送した場合は保存を省く。更新前と同じ JWT で `GET /api/v1/auth/me` を呼び出し、変更後の表示名を確認できる。

## パスワード変更と再ログイン

認証済みの `POST /api/v1/auth/password` に `current_password` と `new_password` を JSON で渡す。成功時は本文なしの 204。現在のパスワードが間違っている場合や、同じ値への変更は 400。変更に成功したら全端末で再ログインする。

`0002_token_version` で既存ユーザーの `users.token_version` を 1 に初期化する。移行前の JWT には `ver` がないため、更新時にも再ログインが必要。パスワード変更時はハッシュと版番号を一緒に更新し、変更前の JWT は次の認証で 401 になる。保存が失敗すると両方とも元に戻る。

## 全端末からログアウトする

ログイン時の Bearer トークンを付けて `POST /api/v1/auth/logout-all` を呼ぶ。リクエスト本文は不要。成功時は本文なしの 204。本人の `token_version` が 1 つ進み、PC やスマートフォンに残った旧 JWT は次の認証で 401 になる。クライアント側でも保存した JWT を破棄する。パスワードは変わらないので、そのまま再ログインできる。

同じ版で認証した 2 件のログアウトが競合すると、一方だけが成功する。遅れた処理はロールバックして 401 を返す。最新の版で再試行すると、先にログアウトした人が再ログインして取得した JWT まで失効させてしまう。

## テスト

PowerShell で WorkResearch の直下から実行する。既存の仮想環境を使う場合は作成を省略できる。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r CareerAgent/backend/requirements-test.txt
Set-Location CareerAgent/backend
..\..\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

通常のテストではインメモリ SQLite を使用し、PostgreSQL の制約違反は例外を再現して検証する。

## Docker Desktop で PostgreSQL の同時登録を検証する

Windows の Docker Desktop で Linux コンテナを起動し、WorkResearch 直下の PowerShell で次を実行する。事前にテスト用依存関係をインストールしておく。

```powershell
.\.venv\Scripts\python.exe .\CareerAgent\backend\check_postgres.py
```

このコマンドはローカルの `desktop-linux` に新しい `careeragent-check-*` コンテナを1つ作り、`pgvector/pgvector:pg16` を使う。DB の保存先は一時メモリ領域で、既存のボリュームと開発用の `.env` は使わない。ホスト側の接続先は `127.0.0.1` の自動割り当てポートに限定し、ホストの 5432 番には接続しない。

Alembic の適用後、同じメールアドレスの登録を2件同時に進める。事前検索の完了を両方で待ち合わせ、201 と 409 が1件ずつ、保存件数が1件になることを確認する。続いてログイン、本人情報の取得、表示名の再送、パスワード変更を確認する。全端末ログアウトは同じ版で認証した 2 件を競合させ、204 と 401 が 1 件ずつ返ることを確かめる。旧 JWT の拒否、再ログイン、無効化後の 401 も検証する。

終了時に今回作ったコンテナだけを停止し、Docker が自動削除する。最後に `PASS CareerAgent PostgreSQL check` が出れば成功。結果は `CareerAgent/postgres-check.log` に残る。

通常の Compose 環境でも DB のポートはホストに公開しない。バックエンドは `careeragent_default` 内の `db:5432` へ接続し、DB は専用ボリューム `careeragent_career_data` を使う。

## Docker Compose で API を起動する

Docker Desktop の Linux エンジンを起動し、CareerAgent ディレクトリで作業する。
初回だけ以下のコマンドでローカル専用の `.env` を作成する。DB パスワードと JWT の署名鍵を別々に生成する。既存ファイルは上書きしない。

```powershell
python -c "import secrets; from pathlib import Path; f=Path('.env').open('x', encoding='utf-8'); f.write('POSTGRES_PASSWORD='+secrets.token_hex(32)+'\nSECRET_KEY='+secrets.token_hex(32)+'\n'); f.close()"
```

既存の環境に移行する場合は、DB パスワードを保持し、未設定の `SECRET_KEY` に独立した32バイト以上の乱数を16進文字列で設定する。`.env` は Git 管理対象外。署名鍵の変更後は再ログインが必要。

```powershell
docker compose up --build
```

起動時に Alembic が pgvector と users テーブルを準備する。
http://127.0.0.1:8000/docs の `POST /api/v1/auth/register` で架空のメールアドレス、パスワード、表示名を入力する。初回は 201、同じメールアドレスでの再登録は 409 を期待する。
次に `POST /api/v1/auth/login` のフォームで、`username` に登録メールアドレス、`password` に登録パスワードを入力する。成功時は 200 と `access_token`、`token_type` が返る。未登録・パスワード不一致・無効アカウントには同じ 401 が返る。トークンをログや公開記事に貼らない。
開発中はメールアドレス全体を小文字に統一する。パスワードは空文字と UTF-8 で 72 バイトを超える値を拒否する。強度の要件は未確定。

終了時は `docker compose down` を実行する。データは名前付きボリュームに残る。
