## Why

現在の長時間エージェント実行は Cloud Run Jobs、Google Cloud Batch、GKE Job を前提としており、Google Cloud Agent Platform の Agent Hosting を実行基盤として選択できない。検証済みの BYOC と長時間実行クエリを正式な実行バックエンドへ取り込み、既存の Streamlit／Slack フロントエンドから同じ会話体験で利用できるようにする。

## What Changes

- Claude Agent SDK を `identity_type=AGENT_IDENTITY` の Agent Identity を持つ Agent Hosting の BYOC エージェントとしてデプロイする構成と運用手順を追加する。
- バッチ起動用コンテナとは別に、Agent Hosting の REST ランタイム契約を実装するコンテナエントリーポイントを追加する。
- Agent Platform の長時間実行クエリを開始・照会・キャンセルし、既存の共通実行状態へ正規化するバックエンドを追加する。
- run ID と、REST リクエストで安全に受け渡せる追加コンテキストを定義し、プロンプトや秘密情報をデプロイ設定へ埋め込まない入力境界を設ける。
- 既存の共通チャットクライアントを通じ、Streamlit と Slack から Agent Hosting 上の run を開始して完了まで追跡できるようにする。
- Agent Gateway による外向き通信制御をデプロイ設定として利用可能にする。
- `release.example.yaml` と同様の YAML リリース設定を単一の入力とし、Terraform が未対応の Agent Hosting／Agent Gateway 操作を Python スクリプトで冪等に適用できる仕組みを追加する。

## Capabilities

### New Capabilities

- `agent-platform-deployment`: Claude Agent SDK の BYOC コンテナを Agent Identity 付きで Google Cloud Agent Platform Agent Hosting へデプロイし、YAML 設定からランタイムと Agent Gateway を構成する契約。
- `agent-platform-runtime`: Agent Hosting が呼び出す REST API で run 入力を受け取り、Claude Agent SDK の処理と長時間実行クエリを安全に接続する契約。

### Modified Capabilities

- `job-execution-backend`: Agent Platform の長時間実行クエリを共通バックエンドとして開始・照会・キャンセルし、状態とエラーを共通モデルへ正規化する要件を追加する。

## Impact

- 実行バックエンド選択、YAML リリース設定、Python デプロイ CLI／IaC、コンテナイメージ、実行参照の永続化が影響を受ける。
- Agent Hosting の REST ランタイム API と長時間実行クエリ API、Artifact Registry、IAM、および任意で Agent Gateway への依存が加わる。
- Streamlit／Slack は共通チャットクライアント経由のため、フロントエンド固有の実行フローを増やさず Agent Platform を選択できるようになる。
- 既存の Cloud Run Jobs、Google Cloud Batch、GKE Job バックエンドの契約と動作は維持する。
