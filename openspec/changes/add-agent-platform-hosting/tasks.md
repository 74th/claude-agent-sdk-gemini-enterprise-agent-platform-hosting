## 1. 外部契約の確定

- [x] 1.1 検証コードから Agent Hosting の REST リクエスト／レスポンスと長時間実行クエリ API の fixture を抽出し、機密値を除いた契約資料を追加して fixture テストで読み込めることを確認する
- [x] 1.2 `contract_version`、`run_id`、任意の許可済み `context` からなる入力モデルと上限を定義し、正常値、未知フィールド、型不一致、サイズ超過、秘密情報を意図するキーの単体テストを通す
- [x] 1.3 実環境の BYOC クエリで追加 `context` の転送可否を検証し、確認結果と採用する許可フィールドを証跡へ記録して `run_id` のみの要求でも完了することを確認する

## 2. BYOC RESTランタイム

- [x] 2.1 Agent Hosting 互換のクエリエンドポイントとヘルスチェックを持つ ASGI エントリーポイントを追加し、成功、不正 JSON、未対応バージョン、必須項目欠落の HTTP 契約テストを通す
- [x] 2.2 REST アダプターから run ID で既存の Firestore run と GCS workspace を取得して共有実行サービスへ渡し、リクエスト値で保存済みプロンプト、所有者、セッションを上書きできない統合テストを通す
- [x] 2.3 既存の実行所有権とイベント保存を BYOC 経路でも再利用し、重複呼び出しで処理が一度だけ実行され、本文・進捗・成功／失敗終端が確定順に保存されるテストを通す
- [x] 2.4 入力エラー、一時的ストア障害、回復不能なエージェント障害を区別する安全な応答とログを実装し、プロンプト、workspace 内容、資格情報が応答・ログに出ないテストを通す
- [x] 2.5 BYOC 用コンテナターゲットと起動設定を追加し、ローカルでイメージをビルドしてヘルスチェックと fixture クエリへ応答することを確認する

## 3. Agent Platform実行バックエンド

- [x] 3.1 長時間実行クエリ API のクライアント境界と `AgentPlatformBackend` の開始処理を追加し、run ID による決定的な冪等性と最小入力エンベロープを fixture 単体テストで確認する
- [x] 3.2 Agent Platform の待機中、実行中、成功、失敗、キャンセルを共通状態へ正規化し、一時障害、認可エラー、クエリ消失を区別する状態照会テストを通す
- [x] 3.3 active クエリのキャンセル、終端済みクエリの再キャンセル、および重複開始を冪等に処理し、バックエンド契約テストを通す
- [x] 3.4 実行バックエンド factory と reconciliation へ `agent_platform` を登録し、保存済み実行参照が再起動後も元のバックエンドで照会・キャンセルされる統合テストを通す

## 4. YAMLリリース設定とデプロイ

- [x] 4.1 `release.agent-platform.example.yaml` と型付き設定モデルを追加し、共通設定、Agent Platform 設定、固定値 `identity_type: AGENT_IDENTITY`、任意の Gateway 設定を読み込めることを example 読み込みテストで確認する
- [x] 4.2 YAML ローダーへスキーマバージョン、必須値、enable flag、未知フィールド、相互依存、秘密値、`AGENT_IDENTITY` 以外の identity type の拒否を追加し、設定境界テストを通す
- [x] 4.3 ルート Terraform へ必要 API、IAM、Artifact Registry、ネットワークなど対応リソースと Python 処理向け出力を統合し、Gateway 無効／有効の両構成で `terraform validate` と plan fixture テストを通す
- [x] 4.4 YAML を単一入力とする Python デプロイ CLI に `validate`、`plan`、`apply`、`verify`、`delete` を追加し、dry-run では Terraform と API の予定差分だけが表示され外部変更がないことをテストする
- [x] 4.5 Python API アダプターで BYOC Agent を `identity_type=AGENT_IDENTITY` として作成・更新し、作成後に identity type と Agent Identity を読み戻すモック契約テストを通す
- [x] 4.6 Agent Identity を使った Gateway と外向き通信ポリシーの関連付けを Python API アダプターへ追加し、不正・権限のない参照を拒否して直接通信へフォールバックしないテストを通す
- [x] 4.7 Terraform 適用後に Python API 操作を依存順で実行し、途中失敗から同じ YAML で再実行しても Agent Identity、Agent、Gateway 関連付けを重複作成しない統合テストを通す
- [x] 4.8 イメージ build/push、デプロイ前検証、smoke query、削除を Python CLI の共通設定へ接続し、設定不一致時に安全に停止するモック契約テストを通す

## 5. フロントエンド統合と運用検証

- [x] 5.1 共通チャットクライアントから Agent Platform リリースを選択し、run 開始、イベント購読、キャンセルがプロバイダー固有型なしで動く統合テストを通す
- [x] 5.2 Streamlit から長時間 run を開始して進捗と終端結果を表示する end-to-end テストを追加し、既存 Cloud Run／Batch／GKE のフロントエンド回帰テストも通す
- [x] 5.3 Slack から長時間 run を開始し、接続処理終了後も保存イベントを追跡して終端通知できる end-to-end テストを追加して通す
- [x] 5.4 開発環境で YAML から Agent をデプロイし、`identity_type=AGENT_IDENTITY` と Agent Identity を読み戻したうえで、再送、長時間実行、状態照会、キャンセル、失敗、再接続を検証し、機密値なしの証跡へ記録する
- [ ] 5.5 Agent Gateway 有効環境で Agent Identity 単位の許可宛先への通信成功と拒否宛先への通信失敗・監査ログを確認し、YAML 設定例、検証手順、部分適用からの再実行、ロールバック手順を運用文書へ追記する
- [x] 5.6 全単体・統合テスト、静的解析、`openspec validate add-agent-platform-hosting --strict` を実行し、すべて成功することを確認する
