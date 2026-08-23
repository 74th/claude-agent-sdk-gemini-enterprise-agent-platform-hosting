## ADDED Requirements

### Requirement: Agent Platformでrunを実行する
Agent Platform バックエンドは 1 run を Agent Hosting の一意な長時間実行クエリとして開始し、リクエスト本文へ run ID と許可された必要最小限の非秘密コンテキストだけを渡さなければならない（SHALL）。プロンプト、認証情報、または workspace 内容をクエリ本文へ埋め込んではならず（MUST NOT）、BYOC ランタイムは既存の Firestore と GCS から run と workspace を取得しなければならない（SHALL）。

#### Scenario: 長時間実行クエリを開始する
- **WHEN** 有効な run の開始を Agent Platform バックエンドへ要求する
- **THEN** バックエンドは設定済み BYOC エージェントへ長時間実行クエリを作成し、クエリのリソース名を実行参照として返す

#### Scenario: BYOCランタイムへ入力を渡す
- **WHEN** Agent Hosting が作成されたクエリで BYOC ランタイムを呼び出す
- **THEN** リクエストは run ID と許可済みコンテキストだけを含み、ランタイムは run ID を使って保存済み入力と workspace を取得する

### Requirement: Agent Platformクエリの状態を共通状態へ正規化する
Agent Platform バックエンドは長時間実行クエリの待機中、実行中、成功、失敗、キャンセル状態を共通契約の `pending`、`running`、`succeeded`、`failed`、`cancelled` のいずれかへ正規化しなければならない（SHALL）。状態取得の一時的失敗、権限不足、およびクエリ消失を区別しなければならない（SHALL）。

#### Scenario: 長時間実行クエリの状態を照会する
- **WHEN** 制御側が保存済みの Agent Platform 実行参照を照会する
- **THEN** バックエンドは Agent Platform 固有状態を共通状態へ変換し、プロバイダー SDK オブジェクトを公開しない

#### Scenario: 長時間実行クエリが見つからない
- **WHEN** 永続化済みの実行参照を照会したが対象クエリが存在しない
- **THEN** バックエンドは実行消失として識別可能なエラーを返し、run を成功扱いにしない

#### Scenario: Agent Platform APIが一時的に利用できない
- **WHEN** 状態照会が一時的なネットワーク、quota、またはサービス利用不能エラーになる
- **THEN** バックエンドは再試行可能なエラーを返し、制御側は run の終端状態を変更しない

#### Scenario: Agent Platform APIへの権限が不足する
- **WHEN** クエリの作成、照会、またはキャンセルが認可エラーになる
- **THEN** バックエンドは権限不足として識別可能なエラーを返し、一時エラーとして無期限に再試行しない

### Requirement: Agent Platformクエリを冪等に開始・キャンセルする
Agent Platform バックエンドは同じ run ID への開始要求が再送されても重複クエリによるエージェント処理を発生させてはならず（MUST NOT）、active なクエリのキャンセルと終端済みクエリへの再キャンセルを共通契約に従って処理しなければならない（SHALL）。

#### Scenario: 同じrunの開始を再送する
- **WHEN** 既に Agent Platform 実行参照を持つ run ID への開始要求が再送される
- **THEN** システムは既存の実行参照を返し、新しいクエリでエージェント処理を開始しない

#### Scenario: 実行中のクエリをキャンセルする
- **WHEN** active な Agent Platform クエリのキャンセルを要求する
- **THEN** バックエンドは対象クエリへキャンセルを要求し、停止確認後に共通状態 `cancelled` を返す

#### Scenario: 終端済みクエリを再キャンセルする
- **WHEN** 成功、失敗、またはキャンセル済みのクエリへキャンセルを再送する
- **THEN** バックエンドは元の終端結果を変更せず、冪等に現在状態を返す

### Requirement: 共通チャットクライアントからAgent Platformを利用する
システムは Agent Platform を選択したリリースでも既存の共通チャットクライアントによる run の開始、イベント購読、およびキャンセルを提供し、フロントエンドに Agent Platform 固有 API の利用を要求してはならない（MUST NOT）。

#### Scenario: StreamlitからAgent Platformのrunを開始する
- **WHEN** Streamlit が Agent Platform を使用するリリースを選んでプロンプトを送信する
- **THEN** 共通チャットクライアントは Agent Platform クエリを開始し、セッション ID と run ID を返してイベントを完了まで配信する

#### Scenario: SlackからAgent Platformのrunを開始する
- **WHEN** Slack フロントエンドが Agent Platform を使用するリリースへメッセージを送信する
- **THEN** 共通チャットクライアントは接続時間に依存せず長時間実行を開始し、保存されたイベントを Slack へ継続して配信できる
