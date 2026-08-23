## Context

現在の制御面は `ExecutionBackend` 契約を介して Cloud Run Jobs、Google Cloud Batch、GKE Job を選択し、run 入力とイベントを Firestore、workspace を GCS に保存する。各バッチコンテナは run ID を起動引数として受け取るが、Agent Hosting の BYOC コンテナは常駐する REST サービスであり、Agent Platform の長時間実行クエリから HTTP リクエスト本文を受け取る必要がある。

`.work/test-google-cloud-agent-platform/20260801-agent-hosting` で BYOC デプロイ、`20260802-BYOC` で長時間実行クエリ、`20260822-agent-gateway` で Agent Gateway の外向き通信制御を検証済みである。本変更では検証コードを直接依存先にはせず、既存の実行・永続化境界へ移植する。

## Goals / Non-Goals

**Goals:**

- Agent Platform を既存の `ExecutionBackend` と同じ制御面から選択可能にする。
- REST 入力を小さくバージョン付きの境界にし、永続化済み run を信頼できる入力源として維持する。
- BYOC ランタイムから既存のエージェント実行、イベント保存、workspace 処理を再利用する。
- YAML リリース設定、Terraform、Python CLI でデプロイ、事前検証、動作確認、削除を再現可能にする。
- BYOC Agent を常に `identity_type=AGENT_IDENTITY` で作成し、その Identity を Agent Gateway の詳細なポリシーへ利用可能にする。
- Streamlit／Slack の実行基盤固有分岐を増やさない。

**Non-Goals:**

- Agent Platform 固有のフロントエンドやイベント形式を新設しない。
- 既存バックエンドを廃止または自動移行しない。
- 任意のユーザー指定値を REST 本文から Claude Agent SDK の設定へ透過的に渡さない。
- 初期実装で複数リージョンへの自動フェイルオーバーを提供しない。

## Decisions

### Agent PlatformをExecutionBackendアダプターとして追加する

`AgentPlatformBackend` は `start(run_id)` で長時間実行クエリを作成し、`get_state` と `cancel` で Agent Platform API を操作する。実行参照は `backend="agent_platform"`、クエリリソース名、および run ID に結び付く冪等性識別子を保持し、プロバイダー固有状態と例外は既存の共通状態・エラーへ変換する。

この方式なら制御クライアント、reconciliation、Streamlit、Slack は既存契約をそのまま利用できる。フロントエンドから Agent Platform API を直接呼ぶ案は、認証、再試行、状態永続化が重複するため採用しない。

### REST入力はバージョン付きエンベロープに限定する

初期エンベロープを `contract_version`、`run_id`、任意の `context` とする。`context` はスキーマで許可した非秘密値（初期候補はトレース相関 ID と呼び出し元表示情報）のみを受け付け、未知フィールド、サイズ超過、秘密を示すキーを拒否する。プロンプト、user ID、session ID、workspace、認証情報は REST 本文を信頼せず、run ID をキーに既存ストアから取得する。

追加情報を Agent Hosting が実際に保持・転送できるかは、検証用の契約テストを最初に実施する。転送できない場合も `run_id` だけで機能するため、追加 `context` は省略可能とする。任意 JSON を受け入れる案は契約の曖昧化と情報漏えいリスクがあるため採用しない。

### バッチ用JobRunnerとRESTアダプターを分離する

BYOC 用 ASGI アプリはヘルスチェックとクエリハンドラーを提供し、検証済み入力を既存の run 実行サービスへ渡す。Claude Agent SDK の起動、実行所有権、Firestore イベント、GCS workspace のロジックはバッチコンテナと共有し、HTTP／プロバイダー固有オブジェクトをドメイン層へ持ち込まない。

既存バッチエントリーポイントを HTTP サーバーへ変更する案は、Cloud Run Jobs、Batch、GKE のイメージ契約を壊すため採用しない。同じパッケージから別エントリーポイントまたは別イメージターゲットを生成する。

### 冪等性を制御面とランタイムの二層で保証する

制御面は保存済み実行参照を先に確認し、同一 run のクエリ重複作成を防ぐ。ランタイムは既存の run 所有権取得を再利用し、Agent Hosting の再送や並行呼び出しでも一つだけが処理を実行する。クエリ作成の応答喪失時には決定的な冪等性識別子で既存クエリを解決する。

API 呼び出しだけを一度きりと仮定する案は、ネットワーク再試行と Agent Hosting の配送特性に耐えないため採用しない。

### Agent IdentityをBYOC Agentの必須契約にする

Agent の作成・更新要求には `identity_type=AGENT_IDENTITY` を明示し、作成後に取得した Agent の identity type と Agent Identity を検証する。設定ファイルでは利用者が別の identity type を選べるようにせず、記述する場合も値を `AGENT_IDENTITY` に固定する。既存 Agent が異なる identity type の場合は暗黙に再作成せず、不適合として停止して差し替え手順を提示する。

実行サービスアカウントだけで外向き通信を識別する案は、Agent Gateway で Agent 単位の詳細なポリシーを構成しにくいため採用しない。Agent Identity は Agent 作成後の Gateway 関連付けと検証の明示的な入力にする。

### YAML設定をデプロイの単一入力にする

既存の `release.example.yaml` と同じ読み込み・検証の考え方を拡張し、利用者が複製可能な `release.agent-platform.example.yaml` を提供する。設定には `schema_version`、`execution_platform: agent-platform`、共通の project／region／image／ストア設定と、`agent_platform` セクションを含める。後者は Agent 名、サービスアカウント、固定の `identity_type: AGENT_IDENTITY`、任意の Gateway とポリシー参照を保持する。秘密値は引き続き禁止する。

Python 側は型付き設定モデルで未知フィールドを拒否し、相互依存条件を外部 API 呼び出し前に検証する。Terraform と個別スクリプトに別々の設定を渡す案は、値のずれと再現不能を招くため採用しない。

### TerraformとPythonオーケストレーターを役割分担させる

Terraform は対応している必要 API、IAM、Artifact Registry、ネットワークなどの宣言的リソースを管理する。Python オーケストレーターは同じ YAML を読み込み、Terraform の出力を受けて、現時点で Terraform プロバイダーが扱えない Agent Hosting Agent の作成・更新、`identity_type=AGENT_IDENTITY`、Agent Gateway 関連付けを API で適用する。API 操作は read-before-write と安定したリソース名で冪等にし、作成後の読み戻しで設定一致を検証する。

CLI は少なくとも `validate`、`plan`（dry-run）、`apply`、`verify`、`delete` の操作を一つの入口から提供する。`plan` は Terraform plan と Python API 操作の予定差分をまとめ、変更を行わない。`apply` は事前検証、Terraform、Python API 操作、読み戻し検証の順に fail-fast で実行する。Terraform の対応範囲が広がった場合も YAML 契約とCLI入口は維持し、内部の実行担当だけを段階的に移せるようにする。

検証ディレクトリの Terraform をそのままコピーするのではなく、現在のルート構成と命名、変数、enable flag に統合する。

### 完了判定はポーリングと既存イベントを併用する

制御側の reconciliation は長時間実行クエリをポーリングして外部終端を検知する。一方、利用者向け本文と進捗は BYOC ランタイムが既存イベントストアへ書き込み、共通チャットクライアントが配信する。API の一時障害では run を終端させず、クエリ消失、認可、処理失敗は異なる安全なエラーコードへ写像する。

Agent Platform の最終レスポンスだけをフロントエンドへ返す案は、長時間処理中の進捗と再接続性を失うため採用しない。

## Risks / Trade-offs

- [Agent Hosting API／REST 契約がプレビュー中に変わる] → プロバイダー処理をアダプターへ隔離し、契約バージョン検証と fixture ベースのテストを用意する。
- [追加コンテキストが Agent Hosting 経由で保持されない] → run ID のみを必須とし、実環境契約テストで対応フィールドを確定する。
- [クエリ作成成功後の応答喪失で重複実行する] → 決定的な冪等性識別子、保存済み実行参照、ランタイム所有権の三段階で重複を抑止する。
- [HTTP タイムアウトとエージェント処理時間が一致しない] → 同期リクエストではなく Agent Platform の長時間実行クエリだけを公開経路に使用する。
- [Gateway 誤設定で必要な API まで遮断する] → デプロイ前検証と smoke query で Firestore、GCS、Claude API への必要経路を確認し、Gateway 有効時は暗黙の直接通信へフォールバックしない。
- [TerraformとPythonの途中で処理が失敗し部分適用になる] → YAML を単一入力にし、各操作を冪等化して再実行可能にし、適用済み段階と復旧方法を明示する。
- [既存Agentのidentity typeが要件と異なる] → apply 前の読み戻しで検知して停止し、暗黙の破壊的再作成を行わない。
- [プロバイダーが別途保持するリクエスト本文に機密情報が残る] → 本文を run ID と限定的な非秘密コンテキストだけにする。

## Migration Plan

1. REST エンベロープと Agent Platform API の fixture／実環境契約テストを追加し、追加コンテキストの転送可否を確定する。
2. BYOC REST ランタイムと `AgentPlatformBackend` を追加し、既存バックエンドを既定値のまま単体・統合テストする。
3. `release.agent-platform.example.yaml`、型付き設定ローダー、Terraform、および単一の Python デプロイ CLI を追加する。
4. Python CLI で Agent を `identity_type=AGENT_IDENTITY` として作成し、Agent Identity の読み戻しと Gateway 関連付けを検証する。
5. 開発環境へ Gateway なしでデプロイし、長時間 run、状態照会、再送、キャンセル、Streamlit／Slack の end-to-end を確認する。
6. Agent Gateway を有効化して Agent Identity 単位の許可・拒否通信とログを確認した後、対象リリースで `execution_platform` を切り替える。

ロールバックは対象リリースを以前の Cloud Run Jobs、Batch、または GKE 設定へ戻す。Agent Platform の active run は完了またはキャンセルまで旧設定と並存させ、実行参照の backend 値に従って元のバックエンドで追跡する。BYOC リソースは active run がなくなった後に削除する。
