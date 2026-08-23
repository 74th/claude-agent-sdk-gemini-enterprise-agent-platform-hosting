# agent-platform-deployment Specification

## Purpose

Claude Agent SDK の REST ランタイムを Google Cloud Agent Platform Agent Hosting の BYOC エージェントとして再現可能かつ安全にデプロイする契約を定める。

## Requirements

### Requirement: BYOCエージェントをデプロイする
システムは、REST ランタイムを含むコンテナイメージ、Google Cloud のプロジェクトとリージョン、および実行サービスアカウントを指定して BYOC エージェントを作成または更新できなければならない（SHALL）。BYOC エージェントは `identity_type=AGENT_IDENTITY` で作成されなければならず（MUST）、デプロイ結果として長時間実行クエリと Agent Gateway ポリシーに使用できるエージェントリソース名および Agent Identity を返さなければならない（SHALL）。

#### Scenario: 新しいBYOCエージェントをデプロイする
- **WHEN** 利用者が有効なイメージと必要な Google Cloud 設定を指定してデプロイを実行する
- **THEN** システムは Agent Hosting に `identity_type=AGENT_IDENTITY` のエージェントを作成し、呼び出し可能なエージェントリソース名と Agent Identity を返す

#### Scenario: 同じリリースを再デプロイする
- **WHEN** 利用者が同じリリース設定でデプロイを再実行する
- **THEN** システムは利用対象を重複作成せず、既存リソースを維持または更新して有効なリソース名を返す

#### Scenario: Agent Identity以外のidentity typeを拒否する
- **WHEN** Agent Platform のリリース設定または既存エージェントが `AGENT_IDENTITY` 以外の identity type を示す
- **THEN** システムは Agent Gateway の詳細なポリシー適用に不適合な設定としてデプロイまたは更新を拒否する

### Requirement: YAMLリリース設定からデプロイを実行する
システムは `release.example.yaml` と同じ運用形式の Agent Platform 用 YAML ファイルを単一の設定入力として読み込み、スキーマバージョン、実行基盤、プロジェクト、リージョン、イメージ、サービスアカウント、Agent Identity、および任意の Agent Gateway 設定を検証できなければならない（SHALL）。Python デプロイ CLI は同じ YAML から検証、差分表示、適用、動作確認、および削除に必要な設定を取得しなければならない（SHALL）。

#### Scenario: exampleを基に設定を作成する
- **WHEN** 利用者が `release.agent-platform.example.yaml` を複製して必須項目を設定する
- **THEN** Python デプロイ CLI はそのファイルを読み込み、秘密値を要求せず Agent Platform デプロイの検証結果と適用対象を表示する

#### Scenario: 不正なYAML設定を拒否する
- **WHEN** YAML のスキーマバージョン、必須項目、identity type、型、または相互依存する設定が不正である
- **THEN** システムは外部リソースを変更する前に該当フィールドを示す設定エラーを返す

### Requirement: Terraform未対応操作をPythonで補完する
システムは Terraform で管理可能な基盤リソースと、Agent Hosting API または Agent Gateway API を直接呼び出す必要がある操作を分離しつつ、同じ YAML リリース設定から一連のデプロイとして実行しなければならない（SHALL）。Python による Agent の作成・更新、`identity_type=AGENT_IDENTITY` の設定、および Gateway 関連付けは冪等でなければならず（SHALL）、dry-run で予定される変更を外部リソースの変更なしに確認できなければならない（SHALL）。

#### Scenario: Terraform適用後にPython操作を実行する
- **WHEN** Terraform が必要 API、IAM、ネットワークその他の対応リソースを正常に適用する
- **THEN** Python デプロイ処理は同じ YAML の解決済み設定を使い、未対応の Agent 作成・更新と Gateway 設定を依存順に適用する

#### Scenario: 同じ設定を再適用する
- **WHEN** 利用者が変更のない YAML 設定でデプロイを再実行する
- **THEN** Python デプロイ処理は既存 Agent と関連付けを再利用し、Agent Identity または Agent リソースを重複作成しない

#### Scenario: dry-runで変更を確認する
- **WHEN** 利用者が有効な YAML 設定を dry-run モードで指定する
- **THEN** システムは Terraform および Python 操作の予定差分を表示し、Google Cloud リソースを作成、更新、または削除しない

### Requirement: デプロイ前に設定を検証する
システムは、必要な API、イメージ参照、実行サービスアカウント、IAM 権限、および対象リージョンをデプロイ前に検証し、満たされない条件を識別可能な設定エラーとして返さなければならない（SHALL）。

#### Scenario: 必要な権限が不足する
- **WHEN** デプロイ主体または実行サービスアカウントに必要な権限がない
- **THEN** システムは不足している前提条件を示してデプロイを中止し、利用不能なリリースを成功として記録しない

### Requirement: 秘密情報をデプロイ設定から分離する
システムは、Anthropic API キーその他の認証情報をコンテナイメージ、コマンド引数、平文の環境変数、またはリリース設定へ埋め込んではならない（MUST NOT）。実行時の資格情報は実行サービスアカウントまたは管理されたシークレット参照から解決しなければならない（SHALL）。

#### Scenario: BYOCランタイムが資格情報を取得する
- **WHEN** デプロイ済みランタイムがエージェント処理を開始する
- **THEN** ランタイムはイメージやクエリ本文に秘密情報を含めず、許可された実行時の認証経路から資格情報を取得する

### Requirement: Agent Gatewayによる外向き通信制御を構成する
リリース設定は Agent Gateway の利用有無とポリシー参照を指定できなければならず（SHALL）、有効な場合は BYOC エージェントの外向き通信を指定されたポリシーへ関連付けなければならない（SHALL）。

#### Scenario: Agent Gatewayを有効にしてデプロイする
- **WHEN** 利用者が有効な Gateway と外向き通信ポリシーを指定する
- **THEN** デプロイされた BYOC エージェントの外向き通信はその Gateway を経由し、ポリシーで許可された宛先に制限される

#### Scenario: 不正なGateway参照を指定する
- **WHEN** 存在しない、または利用権限のない Gateway を指定する
- **THEN** システムは設定エラーとしてデプロイを拒否し、通信制御のない状態へ暗黙にフォールバックしない
