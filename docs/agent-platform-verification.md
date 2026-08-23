# Agent Platform 非機密検証証跡

## 2026-08-22 BYOC 長時間クエリ

検証用コード `20260802-BYOC` の記録を、アプリケーション契約へ反映した。短時間ゲートと 960 秒の長時間クエリで、GCS 入力、`POST /` 配送、`SUCCESS` 終端、GCS 出力の存在を確認している。入力は `{"input": {"verification_id": "...", "delay_seconds": 960}}` 形式で、プロバイダーが作成した GCS 入力を BYOC の root endpoint が受け取る。

長時間クエリで任意の追加 context が保存・再配送されることを示す証跡はない。そのため本実装の必須入力は `contract_version` と `run_id` のみとし、`context` は転送できる環境でだけ使用する任意値として扱う。`run_id` のみの要求は、Agent Platform 固有の追加 context に依存せず既存 Firestore/GCS の run を解決する。

保存する証跡は、検証日時、Agent resource、クエリ名、状態、HTTP ステータス、エラー分類に限定する。プロンプト、workspace 内容、Authorization、トークン、GCS 出力本文は保存しない。

## 2026-08-23 開発環境の実証（Gateway 無効）

対象 YAML は `release.agent-platform.dev.yaml`、`enable_gke: false`、Gateway 無効である。`terraform apply` は各回で destroy なし（最終確認 `0 added, 0 changed, 0 destroyed`）だった。

- Agent resource: `projects/776113568960/locations/us-central1/reasoningEngines/5830184045782237184`
- `verify`: `identityType=AGENT_IDENTITY`、Agent Identity の読み戻し成功、Agent の重複作成なし
- 成功 run: `cb247cc7-6949-4b43-98bf-ccc4710b994a`
- 成功 run の状態: `running → succeeded`、async query の HTTP 200、Firestore の `user`、`progress`、`agent`、`final` イベントを確認し、reconciliation 後の run は `completed`
- 再送: 同じ run ID の開始を再実行し、同じ execution resource を返すことを確認
- cancel run: `faac99cf-0ffe-403a-a7b6-0860fb5f011c` で `cancelled`、再 cancel でも `cancelled` を確認
- 再接続 run: `746894ce-a2f5-4014-8cf2-68dbb13419cf` で終端後の初回 catch-up 13 件と途中 cursor からの再接続 6 件を確認し、reconciliation 後の run は `completed`
- 失敗経路: 設定不備を含む一時 run で runtime の HTTP 500（`internal`／`agent_error`）と GCS `output_error` の安全な失敗経路を確認し、修正後は成功 run を再実行できた
- 機密値を含むプロンプト、workspace 本文、Authorization、トークン、GCS 出力本文は証跡へ保存していない

Agent Identity の custom container から Google Cloud SDK を使うため、Agent Runtime の CAA 公式 opt-out 環境変数と `pyOpenSSL` を開発用 image に含めている。本番での採用は、Gateway 有効化と合わせて別途セキュリティレビューを行う。

## 開発環境での検証手順

1. `release.agent-platform.example.yaml` を環境用ファイルへ複製し、`image` を Artifact Registry の immutable な `@sha256:<digest>` に置き換える。認証情報や API キーは YAML に追加しない。
2. `gcloud auth list` と `gcloud config set project <project-id>` で対象を確認し、必要な ADC／IAM を準備する。
3. `uv run python scripts/deploy.py validate <release.yaml>`、続いて `plan` を実行する。plan に destroy がなく、既存 Cloud Run Job の image 差し替えが意図したものでないことを確認してから apply する。
4. `uv run python scripts/deploy.py apply <release.yaml> --smoke-url <runtime-url>` を実行し、Agent resource、`identity_type=AGENT_IDENTITY`、Agent Identity の読み戻しと smoke query の安全な応答を確認する。再実行時は同じ YAML を使い、Agent の重複作成がないことを確認する。
5. Firestore の進捗・final・terminal イベント、長時間 run の状態照会、キャンセル、失敗、再接続を確認する。証跡には ID、状態、エラーコードのみを残す。

image が placeholder のまま、または plan に既存リソースの destroy が含まれる場合、CLI の preflight／plan gate で停止し apply しない。開発環境では実 Agent の作成、再送、状態照会、成功 run、cancel、再接続に必要な保存イベントの再取得まで実施済みである。Gateway 通信の許可／拒否検証は 5.5 の対象として未実施である。

## Agent Gateway 有効化時の検証

Gateway を使う場合は、YAML の `gateway.enabled`、`resource`、`policy` を同時に設定する。`plan` で Gateway 無効から有効への差分と必要 API を確認し、`apply` 後に `verify` で Agent Identity を読み戻す。許可宛先への smoke query が成功し、拒否宛先は安全なエラーと監査ログを返すことを確認する。Gateway の参照または権限が不正な場合は、直接通信へフォールバックせず apply を失敗させる。

Terraform と Python API の途中で失敗した場合は、同じ YAML で `plan` と `apply` を再実行する。read-before-write と固定リソース名により、Agent Identity、Agent、Gateway 関連付けを重複作成しない。ロールバックは対象リリースを以前の Cloud Run Jobs／Batch／GKE 設定へ戻し、Agent Platform の active run を完了またはキャンセルしてから `delete` を実行する。active run が残る間は BYOC Agent を削除しない。
