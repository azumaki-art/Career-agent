# システムアーキテクチャ設計書（M2 成果物）

> **文書ステータス**: Draft v1.1（2026-12-15 改訂、M2 レビュー用）<br>
> **対象プロジェクト**: 個人向け AI キャリア・仕事探し支援アプリ（CareerAgent）<br>
> **関連文書**: [ProjectBackground.md](./ProjectBackground.md) / [Demand.md](./Demand.md) / [Plan.md](./Plan.md) / [AI_Workflow.md](./AI_Workflow.md)<br>
> **参考アーキテクチャ**: `hr-agent-v1`（参照専用・編集不可）

> **命名に関する注記**: ワークスペース上のアプリ用フォルダは現在 `CarrerAgent` となっていますが、API パス・モジュール名・コード内の識別子は英語の正しい綴りである **`CareerAgent` / `career-agent`** に統一することを推奨します（フォルダ名も実装着手前にリネームすると混乱を防げます）。

---

## 1. 設計目標と設計原則

### 1.1 設計目標
本設計の目標は、`Demand.md` で定義した個人の就職・転職ライフサイクルを一貫支援する **全機能領域（F-01〜F-10：MVP 優先＋Phase 2 拡張）** を、保守性・拡張性・コスト効率の高い実装可能なアプリケーションアーキテクチャへ落とし込むことである。

具体的には、以下の構成要素を組み合わせて実現する。
- **フロントエンド／バックエンド分離**（Vue 3 SPA ＋ FastAPI REST/SSE API）
- **バックエンドの明確な階層化と外部連携の抽象化**（API / Schema / Agent / Service / Integration / Model / Core）
- **単一 PostgreSQL 基盤への集約**（RDB ＋ `pgvector` ベクトル検索 ＋ LangGraph Checkpointer）
- **ハイブリッド AI オーケストレーション**（LangGraph による動的制御・状態管理 × Dify による定型ワークフロー実行 × Qwen 主系／Gemini 代替切替 × Exa 連携）

### 1.2 設計原則
1. **現実の業務価値を優先する**: 求職者の実務ニーズ（時間短縮・品質安定・情報一元化）を中心に設計し、過剰なAI演出や不要な機能追加を避ける。
2. **人による確認**　削除と上書きは対象と版を提示し、承認された変更だけを反映する。外部サイトへの応募は本人が行い、アプリでは応募状況を記録する。
3. **階層分離と疎結合**: 業務ロジックと外部AI/検索サービス（Qwen / Gemini / Dify / Exa）を分離し、モデルや検索APIを差し替えても業務コードへ波及しないようにする。
4. **追跡可能性（Traceability）**: ジョブリスト・履歴書・分析レポート・応募履歴・面接対策などの成果物をすべて構造化レコードとして永続化し、検索・比較・バージョン管理・削除を容易にする。
5. **段階的拡張性（MVP → Phase 2）**: 新しい検索ツールや外部連携は Service と `integrations` 層経由で安全に追加できる構造とする。

---

## 2. システム全体構成図

```mermaid
flowchart TB
    U["ユーザー (ブラウザ)"] --> FE["Vue 3 + Vite フロントエンド<br/>(Pinia / Vue Router / Element Plus / ECharts)"]

    FE -->|"REST (Axios / JSON)"| API["FastAPI バックエンド<br/>(/api/v1 REST & SSE)"]
    FE -->|"SSE Stream (Fetch ReadableStream)"| API

    API --> AUTH["認証・認可（公開ルートを除く）"]
    AUTH --> SVC["業務サービス層（所有者・承認・保存を検証）"]
    AUTH --> AG["LangGraph（会話・分岐・中断と再開）"]

    AG --> SVC
    AG --> SKILL["読み取りツール"]
    AG --> CKPT["PostgreSQL Checkpointer<br/>(ターン横断記憶・interrupt状態)"]

    SVC --> INT["外部連携アダプタ層 (app/integrations)"]
    SKILL --> SVC
    SVC --> RUN["実行管理・予算確認"]
    RUN --> DB

    INT --> DIFY["Dify ワークフロー<br/>(定型SOP: 履歴書生成/分析/面接/キャリア)"]
    INT --> LLM["LLM / Embedding / Rerank<br/>主系: Qwen (DashScope) / 代替: Gemini"]
    INT --> EXA["Exa Search / Contents"]

    SVC --> DB["PostgreSQL 16 (RDB + JSONB)"]
    SVC --> VEC["pgvector<br/>(個人ナレッジベース ベクトル検索)"]
    SVC --> FILE["Storage Service<br/>(uploads/ ローカル保存 → 将来S3切替可)"]
    CKPT --> DB
    VEC --> DB
```

---

## 3. フロントエンド設計

### 3.1 技術選定一覧と採用理由・代替案評価

下書きの技術スタックをベースに、`hr-agent-v1` の実績を活かしつつ、**実務上の弱点を補う3つの改善（TypeScript 推奨、SSE 向け Fetch 併用、Markdown XSS対策）**を取り入れた。

| 技術 | 区分 | 採用理由 | 代替案との比較・改善ポイント |
| --- | :---: | --- | --- |
| **Vue 3 + Composition API（+ TypeScript 推奨）** | 採用（改善） | `hr-agent-v1` の知見をそのまま流用でき、学習・実装コストが最小。`<script setup>` によりチャット制御・フォーム管理・SSEストリームを Composable（フック関数）として綺麗に分離・再利用できる。 | **改善提案**: 下書きでは言語指定がなかったが、**TypeScript** の採用を推奨。バックエンドの Pydantic スキーマと型（`AgentArtifact`, `Profile`, `ResumeAnalysis` 等）を一致させることで、JSON構造ズレによるバグを大幅に防げる。（React/Next.js も有力だが、SSR不要の個人向け管理アプリであり `hr-agent-v1` の資産活用が勝る） |
| **Vite** | 採用 | ES Modules ベースの超高速 HMR（ホットリロード）と軽量なビルド設定により、個人開発の試行錯誤サイクルを最速化できる。 | Vue 3 公式標準であり、Webpack 等へ戻す理由はない。 |
| **Vue Router** | 採用 | SPA 画面遷移、認証ガード（未ログイン時のログイン画面リダイレクト）、および機能間連携（例：ジョブリストから `/resumes/new?job_id=xxx` への自動引き継ぎ）に必須。 | Vue 3 公式標準。 |
| **Pinia** | 採用 | Vue 3 公式の状態管理ライブラリ。Vuex より記述がシンプルで TypeScript 推論が強力。認証トークン・ユーザープロフィール・現在のエージェント会話状態・進行中タスク通知の共有に最適。 | 小規模な画面ローカル状態は `ref/reactive` を使い、アプリ横断状態のみ Pinia に集約することで過剰設計を防ぐ。 |
| **Element Plus** | 採用 | フォーム、テーブル、ダイアログ、ドロワー、ステップ表示、ファイルアップロード、タグ等、業務アプリに必要な UI コンポーネントが網羅されており、`hr-agent-v1` のレイアウト・画面設計を参考に最速で MVP を構築できる。 | **代替案比較**: Tailwind CSS + shadcn-vue はデザイン自由度が高いが初期構築工数が増える。個人開発の MVP 優先方針では **Element Plus を主軸**とし、細かい余白・配色調整を SCSS で行う構成が最も費用対効果が高い。 |
| **Axios（REST）＋ Fetch API（SSE）** | **改善採用** | **Axios**: リクエスト/レスポンスインターセプターにより、JWT トークンの自動付与、401 再ログイン誘導、タイムアウト設定を一箇所で統一管理できるため、通常の REST CRUD API に最適。<br>**Fetch API (`ReadableStream`)**: ブラウザ環境では Axios（XHRベース）は POST リクエストの SSE ストリーミング逐次受信に向かない。**`@microsoft/fetch-event-source` または標準 `fetch` + `ReadableStream`** を使うことで、JWT ヘッダー付き POST SSE（`/agent/stream` や履歴書生成ストリーム）と中断キャンセル（`AbortController`）を安定実装できる。 | 下書きの「Axios 単体」から **REST=Axios / SSE=Fetch** の役割分担へ改善（`hr-agent-v1` 等の実装で詰まりやすいポイントを先回り解消）。 |
| **ECharts（`vue-echarts`）** | 採用 | 履歴書分析の観点別レーダーチャート（スキル一致・実績定量性・ATS網羅性等）、応募ステータス推移のファネル/棒グラフ、キャリア分析のスキルギャップ可視化を少ないコードで美しく描画できる。 | Chart.js より高機能で、ビジネスダッシュボードやレーダーチャート表現に優れる。 |
| **Marked（または markdown-it）＋ DOMPurify** | **追加採用** | エージェント応答、生成された履歴書プレビュー、分析レポート、面接想定質問は Markdown 形式で扱うため必須。さらに外部求人サイト由来のテキストや LLM 出力を HTML 描画する際の XSS を防ぐため **`DOMPurify` によるサニタイズ**を必ず噛ませる。 | 下書きになかったためセキュリティ・表示品質向上のため追加。 |
| **SCSS** | 採用 | ネスト記法・変数管理により、Element Plus の CSS 変数（テーマカラー・間隔）のカスタマイズやレスポンシブ設計を保守しやすくする。 | 既存の `hr-agent-v1` と同一で流用しやすい。 |

### 3.2 フロントエンド画面構成と状態管理方針
- **レイアウト**: サイドバーナビゲーション（ダッシュボード、AIエージェント、プロフィール、仕事探し、履歴書管理、応募管理、面接対策、キャリア分析、ナレッジベース）＋ ヘッダー（プロフィール充足率バッジ、ユーザーメニュー）。
- **APIクライアント分離**:
  - `src/utils/http.ts`: Axios インスタンス（REST JSON 通信・JWT 自動付与・共通エラーハンドリング）。
  - `src/utils/sse.ts`: `fetch` + `ReadableStream` + `AbortController` による SSE パーサ（`step`, `token`, `interrupt`, `artifact`, `done`, `error` イベントを型安全にディスパッチ）。

### 3.3 エラー処理方針
- **401 Unauthorized**: Pinia の認証状態・トークンをクリアし、現在URLをクエリに保持したままログイン画面へ誘導する。
- **403 Forbidden**: 権限不足（または他ユーザーリソースへのアクセス）を通知し、管理画面等の権限外ナビゲーションは非表示にする。
- **422 Unprocessable Entity**: FastAPI / Pydantic のフィールド別エラー詳細を解析し、フォームの該当入力欄へ直接エラー表示する。
- **413 / ファイル解析エラー**: ファイルサイズ超過（10MB超）や非対応形式・破損PDF時に、ユーザーが対処できる具体的な日本語メッセージを表示する。
- **5xx / 外部サービス失敗（LLM・Dify・Exa）**: 失敗理由を分かりやすく表示し、再試行できる場合だけボタンを表示。特に**求人URL取得失敗時は「JDテキストを手動貼り付けして続行」フォームへ即時誘導**する。
- **SSE 切断**　受信済みの下書きは未確定と表示する。実行状態を照会して保存済みの結果や確認画面を復元する（4.8節）。

---

## 4. バックエンド設計

### 4.1 技術選定一覧と採用理由・見直し判断

業務データは PostgreSQL に集約する。Agent の制御には LangGraph、定型生成には Dify、公開求人の取得には Exa を利用する。

| 技術 | 区分 | 採用・見直し理由 | 代替案との比較・補足 |
| --- | :---: | --- | --- |
| **Python 3.11（または 3.12）** | 採用 | LangGraph、LangChain、FastAPI、Pydantic、PDF/DOCX パーサー、AI SDK 群のエコシステムが最も充実。3.11 以降は非同期処理と実行速度が大幅に向上し、型ヒント機能も実用的。 | Node.js/TypeScript バックエンドに比べ、AI/RAG/文書解析ライブラリと `hr-agent-v1` 資産の活用面で圧倒的に優位。 |
| **FastAPI** | 採用 | `async/await` ネイティブ対応により、LLM・Dify・Exa など外部API待ち（I/Oバウンド）が多い AI アプリで高いスループットを発揮。`StreamingResponse` で SSE を簡潔に実装でき、OpenAPI（Swagger UI）が自動生成されるため検証・フロント連携が速い。 | Django は多機能だが非同期SSE・軽量API用途には重く、Flask は型検証・非同期サポートで FastAPI に劣る。 |
| **SQLAlchemy 2.0 Async ＋ `asyncpg` ＋ Alembic** | 採用（改善） | **SQLAlchemy Async**: FastAPI のイベントループをブロックせず非同期に DB 接続でき、モデル定義とクエリを型安全に保てる。<br>**Alembic（追加）**: 個人開発でも開発中にテーブル構造（プロフィール項目や応募ステータス等）が頻繁に変わるため、安全なスキーママイグレーション履歴管理に必須。 | 下書きになかった **Alembic** を追加。 |
| **Pydantic v2 / Pydantic Settings** | 採用 | API の入出力バリデーション、LLM の構造化出力（Structured Output）定義、`.env` 環境変数（Qwen/Gemini 切替、Dify URL、EXA_API_KEY 等）の型安全な読み込みを単一ライブラリで統一できる。Rust 製コアにより非常に高速。 | Python API 設計のデファクト標準。 |
| **PostgreSQL 16 ＋ `pgvector` ＋ `langgraph-checkpoint-postgres`** | 採用 | **1つのデータベースで3役を完結できる**ことが最大の理由：<br>1. **RDB + JSONB**: ユーザー、プロフィール、求人、履歴書、応募履歴の構造化＋半構造化データ保存。<br>2. **`pgvector`**: 個人ナレッジベース（F-09）のベクトル検索と、PostgreSQL 全文/テキスト検索を組み合わせたハイブリッド検索（`user_id` による厳格なアクセス分離も SQL で完結）。<br>3. **LangGraph Checkpointer**: エージェントの会話スレッド状態・`artifacts`・`interrupt` 状態を永続化。 | **代替案比較**: 専用ベクトルDB（Milvus / Qdrant / Pinecone）＋ Redis ＋ RDB を別々に立てると個人開発のインフラ保守・同期コストが激増する。個人〜中規模データ量なら PostgreSQL 一本化が最適解。 |
| **JWT ＋ OAuth2 Password Bearer ＋ `bcrypt`** | 採用 | ステートレス認証により SPA（Vue 3）との連携がシンプルで、API サーバーのスケールやローカル再起動時にも扱いやすい。全 API で `current_user.id` による所有者チェックを強制する。 | セッションCookie方式に比べ、REST/SSE API および Swagger テストでの取り回しが良い。将来的にリフレッシュトークン追加も容易。 |
| **LangGraph** | 採用 | 条件分岐、会話の継続、確認待ちと再開をグラフとして表現する。 | 意図の誤判定に備え、Service が実行前に権限と対象を検証する。 |
| **Dify ワークフロー** | 採用（併用確定） | **「定型業務ワークフロー（SOP）の実行・プロンプト運用エンジン」**として併用。履歴書生成、履歴書適合度分析、面接対策生成、キャリア分析など、入出力スキーマが定まった多段プロンプト処理を Dify 側で可視化・バージョン管理できる。これにより**バックエンドコードを再デプロイせずにプロンプトやモデルパラメータを素早く改善・比較できる**。 | 役割境界の詳細は「4.2節」に記載。Dify 障害時や軽量検証時のフォールバック口も `integrations` 層で抽象化しておく。 |
| **Qwen（主系）＋ Gemini（代替）** | 採用（確定） | **主系 Qwen（DashScope / OpenAI 互換 API）**: 日本語・英語・中国語の多言語性能とコスト効率が高く、LLM（`qwen-max` / `qwen-plus` / `qwen-turbo`）・Embedding（`text-embedding-v3` 等）・Rerank（`gte-rerank-v2`）を同一エコシステムで統一できる。`hr-agent-v1` の設定知見もそのまま活かせる。<br>**代替 Gemini（Google AI）**: 超長文コンテキスト（複数履歴書＋大量JD＋全応募履歴の一括分析）に強く、Qwen のレート制限・障害時のフェイルオーバー先として優秀。 | OpenAI 互換アダプタ層（`LLMClient`）により、環境変数だけで Qwen ⇄ Gemini を無改修切替可能にする。 |
| **Exa Search / Contents** | 採用 | 求人候補の検索と公開URLの本文取得を一つのアダプターで扱う。 | `SearchProvider` で外部仕様を隔離する。テスト時は固定データに切り替え、取得不能時には手動JD入力を案内する。 |
| **Docker / Docker Compose** | 採用 | PostgreSQL（`pgvector/pgvector:pg16`）、FastAPI、Vue 3、およびセルフホスト Dify を環境差異なくローカル／VPS で一括起動・バックアップ・再現するため。 | 個人開発でも環境構築の属人化を防ぎ、M6 本番リリースへそのまま移行できる。 |
| ~~Tencent Meeting MCP~~ | **削除（見直し）** | `hr-agent-v1` の企業HR向け面接会議発行機能の名残。個人の仕事探しアプリ（`Demand.md` F-01〜F-10）には不要なため除外。 | 将来もしカレンダー予定連携が必要になれば、その時点で Google Calendar MCP 等を検討する。 |
| ~~DashScope ASR~~ | **Phase 3 へ延期（見直し）** | 音声・動画の文字起こし機能。M1 で確定した面接対策（F-07）はテキストベースの想定質問・模擬Q&Aが対象であり、MVP〜Phase 2 では不要な複雑性・大容量メディア管理（500MBアップロード等）を生むため初期スコープから外す。 | 将来「自分の模擬面接音声を録音して評価する機能」を追加する際の拡張候補としてバックログに残す。 |

---

### 4.2 LangGraph と Dify ワークフローの役割分担（重要設計）

例えば「さっきの履歴書を短くして」と依頼された場合、LangGraph が会話から候補を絞り、曖昧なら本人に確認する。Service が本人の履歴書版を読み、Dify に必要な事実と編集指示を渡す。Service が返答を検証し、LangGraph が差分を提示して承認を待つ。承認後に Service が新しい版を保存する。

この分担により、会話の再開や承認を Python のテストで再現しながら、生成プロンプトの変更は Dify 上で比較できる。専用画面も同じ Service と生成処理を使う。併用には通信と二重の設定管理が伴うため、Dify の各フローは一つの入出力契約に限定する。会話記憶、実行の再試行、認可、業務DBの更新はアプリ側で一元管理する。

| 責務 | 担当 | 理由 |
| --- | :---: | --- |
| 自然言語の意図分類（ルール高速経路＋制御ReAct） | **LangGraph** | DB 内の過去成果物（`artifacts`）やアプリ状態を参照した高速・確定的なルーティングが必要なため。 |
| 複数ターン状態管理・文脈参照（「さっきの履歴書」） | **LangGraph** | PostgreSQL Checkpointer によるスレッド永続化と `AgentState` 管理が必須なため。 |
| 外部検索・業務データの取得と更新 | **Service** | 画面と Agent のどちらからでも所有者・版・実行予算を検証する。Dify にDB権限や操作ツールを渡さない。 |
| 本人確認と再開 | **LangGraph / Service** | `interrupt` で会話を止め、承認された版と保存時の版が一致するか Service で検証する。 |
| 定型生成・評価 | **Dify** | 入出力を固定し、プロンプトやモデルの変更を同じ評価例で比較できる。 |

#### Dify ワークフローのマッピング案（`hr-agent-v1` の `workflow_type` 方式を踏襲・個人向けに再定義）

| `workflow_type` | ワークフロー名 | 入力（例） | 出力 | 呼び出し元機能 |
| :---: | --- | --- | --- | --- |
| `1` | **求人分析・ジョブリスト要約** | プロフィール要約、検索結果群、希望条件 | 各求人の要約・適合度・難易度・推薦理由（JSON） | F-03 仕事探し |
| `2` | **履歴書の生成・修正** | 根拠ID付きの経歴、JD、編集対象版、指示、言語 | 項目ごとの本文・根拠ID・不足事項（JSON、4.9節） | F-04 |
| `3` | **履歴書評価・添削** | 履歴書版、任意のJD版、評価モード | 観点別スコア・根拠・ギャップ・修正案（JSON）。汎用レビューではJD適合度を算出しない | F-05 |
| `4` | **面接対策・想定質問生成** | 対象JD、提出履歴書、面接フェーズ、ギャップ情報 | カテゴリ別想定質問、質問意図、STAR回答ガイド | F-07 面接対策 |
| `5` | **模擬面接回答フィードバック** | 質問、ユーザー回答、対象JD、履歴書 | 論理構成・具体性・一貫性の評価と改善回答例 | F-07 面接対策 |
| `6` | **キャリア分析レポート生成** | プロフィール、過去分析スコア傾向、応募履歴サマリ | 強み・頻出ギャップ・キャリアパス・アクションプラン | F-08 キャリア分析 |

**切替方針**　`WorkflowGateway` は業務名と `workflow_type`、公開したフローの版、入出力スキーマを対応付ける。MVP は Dify とテスト用の固定応答を実装する。`direct_llm` は同じ検証・評価を通った処理のみ明示的に選べるようにする。タイムアウトで成否不明のときは別モデルで自動再実行しない。Dify 内のモデル設定とアプリの `LLM_PROVIDER` は別管理とし、実行時の両方の版を記録する。

---

### 4.3 LLM プロバイダ切替（Qwen 主系 ⇄ Gemini 代替）と Exa 設計

1. **LLM プロバイダ抽象化（`app/integrations/llm_client.py`）**:
   - Qwen（DashScope OpenAI互換エンドポイント）と Gemini（Google AI OpenAI互換エンドポイント、または `langchain-google-genai`）を統一インターフェースで扱う。
   - 用途別にモデルを環境変数で指定可能にする：
     - `LLM_PROVIDER`: `qwen`（デフォルト） / `gemini`
     - `LLM_MODEL_MAIN`: 生成・分析用（例：`qwen-max` / `gemini-2.5-pro`）
     - `LLM_MODEL_FAST`: ルーティング・条件抽出・軽量要約用（例：`qwen-plus` または `qwen-turbo` / `gemini-2.5-flash`）
     - `EMBEDDING_MODEL`: `text-embedding-v3`（次元数を `VECTOR_DIMENSION` で管理）
     - `RERANK_MODEL`: `gte-rerank-v2`
   - **注意**: Embedding モデルを変更するとベクトル空間が変わるため、Embedding は原則 Qwen 系に固定し、代替切替（Gemini）は主に生成・分析・ルーティング LLM を対象とする（Embedding 変更時は再インデックススクリプトを実行する運用とする）。
2. **Exa による公開求人の取得**（`app/integrations/exa_client.py`）
   - `JobSearchService` が職種・スキル・勤務地・働き方などの検索条件だけを抽出する。氏名、連絡先、履歴書全文は送らない。バックエンドだけが `EXA_API_KEY` を保持する。
   - [Search](https://exa.ai/docs/reference/search)（`POST /search`）に `query`、件数上限、`contents.highlights` を指定する。URLを正規化し、同じ求人をまとめ、出典・取得日時・掲載日（判明時）を記録する。
   - 選択した求人や直接入力された公開URLは [Contents](https://exa.ai/docs/reference/get-contents)（`POST /contents`）で本文を取得する。利用条件に従い保存可能なJDを版として固定する。募集継続を確認できない候補には「募集状況未確認」と表示する。
   - Dify の求人要約には候補IDを渡し、応答のIDを元の候補と照合する。出典URLは検索結果から表示する。ゼロ件なら条件の緩和、本文不足・認証必須・障害・予算切れなら手動JD入力を案内する。手動入力も同じ版管理を使う。

---

### 4.4 バックエンドの階層構造（改善版）

業務単位で関数やクラスをまとめ、DB操作は Service 内に置く。MVP では専用の Repository 層を追加しない。
1. **`app/agent` 層の明示的追加**: `hr-agent-v1` でも独立パッケージになっており、LangGraph のグラフ・状態・ノード・ツールを `services` と分離することで循環依存を防ぐ。
2. **`app/integrations` 層の独立分離**: Qwen/Gemini、Dify、Exa、Embedding/Rerank、ファイル保存といった「外部サービス依存」を業務サービス（`services`）から切り出すことで、API仕様変更やプロバイダ切替（Qwen⇄Gemini）時の修正範囲を最小化し、単体テスト時のモックも容易にする。

| 層 | ディレクトリ | 責務 | 依存ルール |
| --- | --- | --- | --- |
| **API層** | `app/api/v1/endpoints` | HTTPルーティング、JWT認証・認可（`deps.py`）、パラメータ受領、JSON/SSEレスポンス返却 | `schemas`, `services`, `agent` のみ呼び出す（DB直接操作禁止） |
| **Schema層** | `app/schemas` | Pydantic v2 による入出力DTO、バリデーション、SSEイベント契約定義 | 他層に依存しない純粋な型定義 |
| **Agent層** | `app/agent` | ルーティング、`subgraphs/`、再利用する `nodes/`、状態、Checkpointer、SSE変換 | 業務操作は `services`、型は `schemas`、意図判定用のモデルのみ `integrations` を利用 |
| **Service層** | `app/services` | ドメイン業務ロジック（プロフィール、仕事探し、履歴書、分析、応募管理、面接、キャリア、KB/RAG、ファイル処理） | `models`, `integrations`, `schemas`, `utils` を利用 |
| **Integration層** | `app/integrations` | 外部AI/検索/ストレージのアダプタ（`llm_client`, `dify_client`, `exa_client`, `embedding_client`, `rerank_client`, `storage_client`） | `core.config` のみ依存。外部APIの例外をアプリ標準例外へ変換 |
| **Model層** | `app/models` | SQLAlchemy Async ORM モデル定義（PostgreSQL / JSONB / pgvector） | `core.database` のみ依存 |
| **Core層** | `app/core` | `Settings`（環境変数）、Async DBセッション、JWT/セキュリティ、CORS、統一例外ハンドラ、構造化ログ | アプリ全体の基盤 |
| **Utils層** | `app/utils` | 文書解析、Markdown/PDF/DOCX出力、チャンク分割 | 外部通信を持たない |
| **検証・運用** | `backend/tests/`、`backend/evals/`、`backend/alembic/`、`backend/scripts/` | 動作テスト、AI品質比較、移行、初期化 | テストと評価の分担は6.2節 |

---

### 4.5 API モジュール一覧（F-01〜F-10 整合版）

ベースパスはすべて `/api/v1` とする。下書きにあった企業HR向けエンドポイント（採点基準プロキシ等）を整理し、`Demand.md` の全機能（F-01〜F-10）を過不足なくカバーする構成に再設計した。

| Route Prefix | モジュール | 対応機能 | 主なエンドポイント・責務 | 優先度 |
| --- | --- | :---: | --- | :---: |
| `/health` | ヘルスチェック | 共通 | DB・pgvector・Dify・LLM 設定の疎通確認 | MVP |
| `/auth` | 認証 | F-01 | 新規登録、ログイン（JWT発行）、トークン検証、現在ユーザー情報・パスワード変更 | MVP |
| `/users` | ユーザー管理（管理用） | F-01 | 管理者向けユーザー一覧・有効/無効化（個人利用時は本人Admin用） | MVP |
| `/profiles` | プロフィール管理 | F-02 | マスタープロフィール取得/更新、充足率計算、既存履歴書アップロード→自動抽出プレビュー→確定反映 | MVP |
| `/jobs` | 仕事探し・ジョブリスト | F-03 | 自然言語＋プロフィールでの求人検索（SSE）、追加条件での再検索、ジョブリストCRUD、URLからのJD取得 | MVP |
| `/resumes` | 履歴書作成・管理 | F-04 | ポジション別履歴書生成（SSE）、CRUD、バージョン履歴、自然言語修正、Markdown/PDF/DOCXエクスポート | MVP |
| `/resume-analyses` | 履歴書分析 | F-05 | 履歴書×JDの適合度分析実行（SSE/同期）、スコア履歴一覧、バージョン間比較、削除 | MVP |
| `/applications` | 応募管理 | F-06 | 応募レコードCRUD、選考ステータス更新・タイムライン記録、ダッシュボード統計集計 | MVP |
| `/interview-preps` | 面接対策 | F-07 | 想定質問・回答ガイド生成（SSE）、模擬回答の評価・フィードバック、保存/一覧/削除 | Phase 2 |
| `/career-analyses` | キャリア分析 | F-08 | プロフィール・応募/分析履歴に基づくキャリア分析実行（SSE）、時系列レポート比較、削除 | Phase 2 |
| `/knowledge-bases` | ナレッジベース管理 | F-09 | コレクションCRUD、ハイブリッド検索（テスト/直接検索） | Phase 2 |
| `/documents` | ドキュメント管理 | F-09 | ファイルアップロード、テキスト抽出、チャンク分割、Embedding保存、再インデックス、削除 | Phase 2 |
| `/knowledge-assistant` | ナレッジアシスタント | F-09 | RAG根拠付きQ&A（SSE）、対象ナレッジベース選択 | Phase 2 |
| `/conversations` | 会話履歴管理 | F-10 | 会話スレッド・メッセージ履歴の一覧、詳細取得、タイトル変更、削除 | MVP |
| `/agent` | LangGraph エージェント | F-10 | 統合対話ストリーム（`/agent/stream`）、`interrupt` からの承認・再開（`/agent/resume`）、スレッド生成物一覧（`/agent/artifacts`） | MVP〜Phase 2 |
| `/agent/runs` | 実行管理 | 共通 | 本人の状態・成果物取得、失敗時の再試行、取消（4.8節）。専用画面の長時間処理にも使用 | MVP |

---

### 4.6 サービス層・外部連携層の責務

| コンポーネント | 層 | 主な責務 |
| --- | :---: | --- |
| `AuthService` / `UserService` | Service | ユーザー認証、bcrypt ハッシュ検証、JWT 発行、ロール・権限確認 |
| `ProfileService` | Service | マスタープロフィール CRUD、完了度算出、履歴書パーサー連携による構造化抽出とマージ |
| `JobSearchService` | Service | 自然言語希望＋プロフィールからの検索クエリ設計、`ExaClient` 実行、重複排除、Dify (`type=1`) による難易度・適合度付きジョブリスト化 |
| `ResumeService` | Service | ジョブリスト／URL／JD入力からの履歴書生成（Dify `type=2`）、事実整合性チェック、バージョン管理、PDF/DOCX/MD出力 |
| `ResumeAnalysisService` | Service | 履歴書×JDの適合度評価（Dify `type=3`）、根拠・ギャップ・修正案の永続化、スコア推移比較 |
| `ApplicationService` | Service | 応募管理レコードのライフサイクル管理、ステータス変更ログ、ダッシュボード指標（応募数・通過率等）の集計 |
| `InterviewPrepService` | Service | 対象応募・JD・履歴書・KBに基づく想定質問生成（Dify `type=4`）、模擬回答評価（Dify `type=5`） |
| `CareerAnalysisService` | Service | プロフィール・応募履歴・分析スコアを横断集計し、Dify (`type=6`) によるキャリア分析レポートを生成・比較 |
| `DocumentService` / `KnowledgeBaseService` | Service | ドキュメントのアップロード検証、テキスト抽出、チャンク分割、Embedding 登録、ユーザー分離された KB 管理 |
| `RagService` | Service | クエリ拡張、pgvector ベクトル類似度＋テキスト検索のハイブリッド検索、`RerankClient` 再ランキング、根拠付き回答生成 |
| `AgentGraphService` | Agent | グラフ起動・再開・SSE変換。`RunService` を通して状態を更新 |
| `RunService` | Service | 実行の登録、重複排除、予算管理、状態遷移、承認の検証。業務 Service は保存と実行結果記録を同じトランザクションで行う |
| `IntentRouter` | Agent | ルール高速判定 → 制御ReAct → フォールバックの3段階意図分類と、指示語（「さっきの履歴書」）の対象解決 |
| `LLMClient` | Integration | Qwen（主系）／Gemini（代替）の OpenAI 互換統一クライアント、実行予算内の再試行、タイムアウト、トークン計測 |
| `DifyClient` | Integration | 同期・ストリーム応答の変換、通信エラーの分類。再試行の判断は `RunService` に返す |
| `ExaClient` | Integration | Exa API 呼び出し、クエリ制限・レート制御、結果正規化 |
| `EmbeddingClient` / `RerankClient` | Integration | Qwen Embedding / `gte-rerank-v2` の呼び出しとバッチ処理 |

---

### 4.7 Agent オーケストレーションモジュール詳細（LangGraph）

**目的**　会話から業務操作を選び、実行可能な手順と本人の確認が必要な箇所を明示する。

| 設計項目 | 構成・ファイル案 | 説明 |
| --- | --- | --- |
| フロントエンド入口 | `src/views/agent/CareerAgent.vue` | 対話UI、添付ファイル送信、処理ステップ表示、`interrupt` 確認カード、生成物カード（「専用画面で開く」導線） |
| API エンドポイント | `POST /api/v1/agent/stream`<br>`POST /api/v1/agent/resume` | SSE ストリーミング対話と、`interrupt` で一時停止したスレッドへの承認・追加入力による再開 |
| Schema | `AgentChatRequest`, `AgentResumeRequest`, `AgentStep`, `AgentArtifact`, `InterruptPayload` | API 入出力および SSE チャンクの厳格な型契約 |
| グラフ本体 | `app/agent/graph.py`<br>`app/agent/state.py`<br>`app/agent/checkpoint.py`<br>`app/agent/bridge.py` | メイングラフ構築、`AgentState`（`artifacts` 累積 reducer 含む）、PostgreSQL Checkpointer、SSEイベント変換ブリッジ |
| ノード・サブグラフ | `app/agent/nodes/`、`app/agent/subgraphs/` | 入力解決などの共通処理はノードに置く。複数段階の業務だけをサブグラフに分ける。 |
| ツール | `app/agent/tools/` | 読み取り用の照会や検索は Service を通す。汎用の Skill ディスパッチャは必要になった段階で検討する。 |

#### 意図判定と複合処理

明示された画面操作や定型句を先に判定する。曖昧な場合のみ、制御された ReAct で本人のデータを読み取る。モデルの出力は許可された意図と引数の型で検証する。対象が複数ある場合や意図が未確定の場合は質問し、推測で更新しない。

```mermaid
flowchart TD
    R["route_intent"] --> Q{"対象と手順が確定したか"}
    Q -->|未確定| I["interrupt で追加質問"]
    I -->|回答| R
    Q -->|確定| P["許可済みの手順を選択"]
    P --> G["所有者・入力・残予算を確認"]
    G --> T["次の業務を実行し変更案を作成"]
    T -->|確認が必要| H["interrupt で対象版と差分を提示"]
    H -->|承認| V["再検証して保存"]
    H -->|拒否| C["取消"]
    T -->|確認不要| V
    V --> N{"次の手順あり"}
    N -->|あり| G
    N -->|なし| E["結果を返す"]
```

| 機能 | 意図 | 入力と結果 |
| --- | --- | --- |
| F-01 | 専用画面のみ | 認証情報を Agent に渡さない |
| F-02、F-06 | `profile_update`、`application_update` | 本人のデータと変更差分を提示し、承認後に更新。外部応募は実行しない |
| F-03 | `job_search` | 条件を補足し、出典付き候補と表示順を記録 |
| F-04 | `resume_generate`、`resume_edit` | JD・プロフィール・修正元を確認し、検証済みの版を作成 |
| F-05 | `resume_analyze` | 指定した版の評価を保存 |
| F-07〜09 | `interview_prep`、`career_analyze`、`kb_qa` | Phase 2 で面接準備・キャリア分析・引用付き回答を接続 |
| F-10 | `resource_delete`、`chat` | 削除は本人の確認を必須とし、相談・照会は読み取りに限定 |

MVP の複合処理は「求人検索 → 本人が候補選択 → 履歴書生成」と「履歴書生成 → 生成した版の分析」に限定する。各手順が返したIDを次へ渡す。途中で失敗した場合、完了済みの成果物を残し、未完了の手順から再開する。未対応の組み合わせは一つずつ案内する。

#### 記憶の保存先

| 記憶 | 保存先 | 参照ルール |
| --- | --- | --- |
| 実行中の作業 | `AgentState` | `run_id`、意図、選択した版ID、残り手順、確認ID、直近の成果物参照を保持 |
| 会話 | `messages` と Checkpointer | 表示履歴は messages、グラフ再開は Checkpoint。本人の conversation_id からサーバーが thread_id を解決 |
| 長期の事実 | 業務DB | プロフィール・応募状況は毎回再取得。過去の分析や提出物は保存時の版を参照 |
| 個人資料 | `document_chunks` | Phase 2 で本人が選んだKBから必要な箇所だけを取得 |

「2番目」は直近に表示したリストの順序、「さっき」は直近の該当成果物から解決する。`artifacts` は種別・ID・版の組で重複を除き、直近20件を保持する。履歴書全文や連絡先を状態に複製しない。削除済み、候補が複数、版が変わった場合は再選択を求める。

### 4.8 実行管理と SSE 契約

#### 実行と再実行

1. チャットの1依頼または専用画面の長時間処理ごとにクライアントが `Idempotency-Key` を発行し、応答が届かない場合も同じキーを使う。サーバーは `agent_runs` に登録できた要求だけを起動する。同じ本人・キー・入力なら既存の状態と結果を返し、入力ハッシュが異なれば 409。同一スレッドでは確認待ちを含め同時に1実行とする。
2. `pending → running → completed` が通常の遷移。質問や承認時は `running → waiting_input → running`、拒否・取消は `cancelled`、障害は `failed`。待機中はDBトランザクションを閉じる。再開時は状態と試行番号の条件付き更新で実行権を一度だけ取得する。
3. 各書き込みは `(run_id, step_id)` で識別し、業務変更と完了手順・結果IDの記録を同じトランザクションで確定する。再開時は記録済みの手順を飛ばす。[LangGraph の再開仕様](https://docs.langchain.com/oss/python/langgraph/interrupts)に合わせ、確認ノードと保存ノードを分ける。
4. 接続が切れたら `GET /agent/runs/{run_id}` で状態・確認内容・保存済み成果物を取得する。ID受信前は同じキーで照会を兼ねて再送する。MVP では接続終了後の処理継続や全トークンの再配信を保証しない。実行期限を過ぎた running は照会時に保存結果を照合し、未完なら failed とする。旧試行からの遅延書き込みは拒否する。
5. `POST /agent/runs/{run_id}/retry` は再試行可能な failed のみ、`POST /agent/runs/{run_id}/cancel` は未完了時のみ受理する。試行番号を照合し、累積予算を引き継ぐ。外部処理の成否が不明なら自動再送せず、再課金の可能性を示して明示的な再試行を求める。取消で確定済みの手順は巻き戻さない。

#### SSE イベント（全ストリーム共通）

```text
id: 15
event: artifact
data: {"schema_version":"1.0","event_id":15,"run_id":"run_01","thread_id":"thread_01","timestamp":"2026-12-15T01:00:00Z","event":"artifact","data":{"type":"resume","id":"r1","version_id":"v2","title":"応募用履歴書","route_url":"/resumes/r1?version=v2"}}

```

全イベントで上記の外側のキーを共通化する。専用画面の `thread_id` は null。時刻は UTC、`event_id` は同じ run 内で再開後も単調増加し、SSE の id と一致する。クライアントは run とイベント番号で重複を除く。

| event | data の内容 | UI の動作 |
| --- | --- | --- |
| `step` | node、status、label | 業務上の進捗を表示 |
| `token` | delta | 表示用の下書きを追記 |
| `interrupt` | interrupt_id、kind、質問または対象・版・差分、期限 | 配信終了。回答は `POST /agent/resume` で同じ run を再開 |
| `artifact` | type、id、version_id、title、route_url | DB確定後にのみカードを表示 |
| `done` | status、summary、usage | 完了または取消を表示し配信終了 |
| `error` | code、message、retryable | 配信終了。再試行可否を表示 |

### 4.9 履歴書の事実確認

生成、対話修正、添削案の反映に同じ検証を適用する。Service がプロフィールと本人の資料の各項目に根拠IDを付ける。JD は募集要件の照合だけに使う。

1. Dify は項目単位で `{"text":"担当期間は2年","source_ids":["exp_03"],"missing_fields":[]}` のような構造化データを返す。
2. Service は型、根拠IDの所有者と入力範囲、会社名・在籍期間・資格・数値の一致を検証する。IDの存在だけで正しいと判定しない。根拠のない記述は除き、不足箇所は「要記入」とする。解釈が必要な表現は本人に照会する。
3. 検証中は step を送り、検証した項目を Markdown に変換して token で順次表示する。未解決の項目がある間は下書き扱いとし、確認後に版と根拠参照を保存する。PDF・DOCX も同じ確定版から作成する。

---

## 5. データ設計概要（PostgreSQL + pgvector）

詳細なカラム定義・インデックス設計は M2 の DB 設計で確定するが、アーキテクチャ上の主要エンティティとデータ分離原則を以下に定義する。

| テーブル群 | 主なテーブル | 保存形式・特徴 |
| --- | --- | --- |
| 認証・プロフィール | `users`, `profiles`, `profile_files` | `profiles` は基本項目をカラム化しつつ、職務経歴・スキル・資格配列を `JSONB` で柔軟保持 |
| 求人・応募 | `job_search_sessions`, `job_postings`, `job_snapshots`, `applications`, `application_logs` | 求人本体と取得時点のJDを分離。応募に `job_snapshot_id`、`submitted_resume_version_id`、任意の `analysis_id` を保持 |
| 履歴書・分析 | `resumes`, `resume_versions`, `resume_analyses` | 本体はタイトルと現行版を管理。各版は本文、根拠、作成日時、元版を保持。分析は `resume_version_id`、`job_snapshot_id`、評価基準の版、スコア内訳を保持 |
| 面接・キャリア | `interview_preps`, `interview_mock_answers`, `career_analyses` | 想定質問・模擬回答フィードバック・時系列キャリア分析を蓄積 |
| 個人ナレッジ（RAG） | `knowledge_bases`, `documents`, `document_chunks` | `document_chunks.embedding` に `vector(1536)`（または選択モデル次元）＋ HNSW インデックスを付与 |
| 会話・LangGraph | `conversations`, `messages`, Checkpointer 管理テーブル | 会話と再開状態を同一DB内で分離 |
| 実行 | `agent_runs` | id、user_id、thread_id（任意）、intent、idempotency_key、input_hash、status、attempt、期限、最終イベント番号、確認情報、完了手順と結果ID、使用量、error_code、開始・終了日時。UNIQUE(user_id, idempotency_key) |

**版の整合性**　履歴書は UNIQUE(resume_id, version_no)、求人は UNIQUE(job_posting_id, version_no)。編集やJD変更時は新しい行を追加し、旧版の内容は変更しない。アップロードした履歴書と手入力JDにも版を付ける。汎用レビューでは JD 参照を空にできる。応募準備中は提出版を未設定にでき、提出版を記録した後は最新版に自動追従させない。分析を紐づける際は両方の版が一致することを確認する。参照中の版は連鎖削除せず、影響する応募・分析を確認画面に示す。

> **データ分離原則**: ユーザー所有の全業務テーブルおよび `document_chunks` に `user_id`（外部キー）を持たせ、すべての検索クエリ・ベクトル検索（`WHERE user_id = :current_user_id`）・`thread_id` アクセスで所有者検証を強制する。

---

## 6. セキュリティ・観測性・デプロイ構成

### 6.1 セキュリティ対策
- **認証・認可**: bcrypt パスワードハッシュ、署名付き JWT、全エンドポイントでの所有者チェック。
- **秘匿情報管理**: APIキー（Qwen / Gemini / Dify / Exa）および `SECRET_KEY` は `.env` のみで管理し、Git コミットを禁止（`.gitignore` 厳守）。ログ出力時に秘匿ヘッダー・キーを自動マスクする。
- **ファイルと表示**　拡張子・MIME・サイズ（既定10MB）を確認し、UUID名で保存する。表示時は Markdown を HTML に変換後、DOMPurify で処理する。
- **外部入力**　求人、添付資料、RAGの引用、モデル出力は未信頼データとして指示と分離する。文書内の命令では権限・手順・送信先を変更できない。Service が意図ごとにツールと引数を許可し、本人の範囲を再検証する。[OWASP の指針](https://cheatsheetseries.owasp.org/cheatsheets/LLM_Prompt_Injection_Prevention_Cheat_Sheet.html)を参照。公開 HTTP(S) URL のみ受け付け、認証情報付きURL、内部宛先、秘密を含むクエリは拒否する。
- **承認**　画面・Agent ともに、本人、操作、対象ID、期待する版、変更内容のハッシュ、期限をサーバーで一つの確認IDに結び付ける。回答では確認IDと判断を受け取り、保存時に所有者・現行版・期限・未使用を再確認する。承認の消費と変更を同時に確定する。版違いは409で差分を再提示し、拒否・期限切れ・再送では書き込まない。
- **実行上限**　初期案は1実行あたりツール呼出し8回、実処理120秒（本人の回答待ちを除く）、推定費用50円、再試行2回。月間上限は本人あたり3,000円。設定で変更できる。外部呼出し前に最大件数・トークン数と単価から費用枠を予約し、使用量判明後に精算する。Dify 内のモデル呼出しも見積もる。残枠不足や単価不明時は有料処理を止め、理由と続行方法を返す。実請求との差額は運用時に点検する。
- **保持範囲**　通常ログに文書本文やプロンプトを含めない。会話削除時に関連する再開状態と保留中の承認も破棄する。独立して保存した成果物は別途管理する。

### 6.2 観測性・AI品質評価（Eval）
実行ごとに request_id、run_id、意図、各処理の所要時間、モデル名、プロンプト・フロー・評価基準の版、入出力トークン、Exa 件数、再試行回数、推定費用を記録する。Workflow 内訳と合計を二重計上しない。

| 検証先 | 検証内容 | 初期合格基準 |
| --- | --- | --- |
| `backend/tests/` | 固定応答で所有者、古い承認、二重送信、切断、実行上限、提出版の保持を検証 | 未承認変更・重複保存・他人のデータ参照・上限到達後の追加呼出し各0件 |
| `backend/evals/` | 期待する意図・対象ID・追加質問を付けた会話 | 意図正答率90%以上、対象解決正答率95%以上 |
| 同上 | 根拠付きの架空プロフィールとJD、情報欠落・文書内命令を含むケース | 生成した確定版に架空の経歴・資格・数値0件、構造化出力の初回スキーマ適合率99%以上 |
| 同上 | Phase 2 の資料と正解チャンク | 質問ごとの Recall@5 の平均85%以上、引用の妥当性も目視確認 |

M3 から評価データを版管理し、M4 で同一セットを変更前後に実行する。件数、分母、失敗例、費用、所要時間を併記する。実行エラーも失敗に含め、事実性は原資料と人手で照合する。評価結果は対象セットでの実測値として扱う。

### 6.3 デプロイ構成（Docker Compose）
ローカル開発から M6 パイロット運用まで、`docker-compose.yml` により以下のコンテナ群を一貫管理する。
- `db`: `pgvector/pgvector:pg16`（永続ボリューム＋定期 `pg_dump` バックアップ）
- `backend`: FastAPI（Uvicorn）＋ `uploads/` 永続ボリューム
- `frontend`: Vue 3 ビルド成果物を配信する Nginx（`/api/v1` を `backend` へリバースプロキシ、SSE 向けに `proxy_buffering off` 設定）
- `dify`（任意：セルフホスト利用時）: 別途または連携ネットワーク上の Dify Docker Compose へ接続（Dify Cloud を利用する場合は環境変数 `DIFY_BASE_URL` の切替のみで対応可能）
