# Agent Platform 契約

このリポジトリの Agent Platform 経路は、プロバイダーが保持する本文を最小化するため、バージョン付きの次の envelope だけを受け取る。

```json
{
  "contract_version": "1",
  "run_id": "00000000-0000-4000-8000-000000000001",
  "context": {"trace_id": "trace-1", "caller": "streamlit"}
}
```

`context` は任意で、`trace_id` と `caller` の文字列だけを許可する。上限は 4 フィールド、1 フィールド 512 文字、JSON 表現 4096 bytes である。秘密を示すキー、未知フィールド、型不一致は実行前に拒否する。プロンプト、user ID、session ID、workspace、資格情報は本文へ入れず、BYOC ランタイムが `run_id` から Firestore と GCS を参照する。

検証用コードで確認した長時間クエリの入力は `{"input": <envelope>, "output_gcs_uri": "gs://..."}` であり、状態は `QUEUED`／`RUNNING`／`SUCCEEDED`／`FAILED`／`CANCELLED` として観測される。fixture は `tests/fixtures/agent_platform/` に保存している。実環境の BYOC 検証では追加 context が保持・転送されることを前提にせず、`run_id` のみの envelope を必須の動作経路とする。

検証時の証跡には、リソース名、状態、イベント名、HTTP ステータス、エラー分類だけを保存する。入力本文、出力本文、Authorization ヘッダー、GCS オブジェクト内容は保存しない。
