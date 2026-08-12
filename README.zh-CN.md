# RegLane

RegLane 是一个小型、确定性、离线优先的命令行工具。它对声明的仓库变更集进行分类，并
选择所需的最严格回归 lane。冻结的 v0.1 表面只负责选择 lane，不定义也不执行 lane 所代表的
检查。独立的 Runner 基础当前只支持显式检查计划的静态 dry-run，且不会创建子进程。

选择行为的权威规范见 [`docs/spec-v0.1.md`](docs/spec-v0.1.md)，目标 Runner contract 的权威规范见
[`docs/spec-v0.2-runner.md`](docs/spec-v0.2-runner.md)；本批次只实现其中的配置、规划与 dry-run
子集。

## v0.1 已实现

- 严格且可检测 YAML 重复键的配置校验
- Git 提交区间与工作树变更收集
- 显式 changed-file override 模式，可在非 Git 目录使用
- 仓库相对 POSIX 路径规范化与校验
- exact、prefix、suffix 和受支持的 POSIX glob 匹配
- 固定的 `noop < docs < syntax < focused < full` 决策顺序
- 选择失败时固定退守 `full`
- canonical JSON v1 与确定性文本输出
- `reglane --version`、`reglane validate-config`、`reglane select`

v0.1 的 selector 与 Runner 配置、检查映射严格分离：它不会加载 `reglane-run.yml`、映射检查
或执行检查。

## 已实现的 Runner dry-run 基础

Runner 策略位于独立且严格的 `reglane-run.yml`，绝不放入 `reglane.yml`。当前已实现的 Runner
路径接收显式 lane，校验完整配置，生成显式有序映射，校验仓库/cwd/PATH/可执行文件的文件系统
边界，并对观测到的静态预检结果进行 canonical 渲染。

```console
reglane run --lane focused --repo . --config reglane-run.yml --dry-run
reglane run --lane focused --repo . --config reglane-run.yml --dry-run --json
```

`--dry-run` 不会启动任何子进程：不调用 Git、shell、测试工具、可执行文件探测或 helper command。
只有全部静态预检通过时才报告 `DRY_RUN`。`noop` 永远是零检查，不需要 PATH 或可执行文件预检。

本 PR #4 的 CLI 只接受非 `noop` lane 携带 `--dry-run`；省略该参数会在加载配置或构造 Runner
RunResult 前以 CLI usage error（exit 2）拒绝。有效的 `noop` 在未指定 `--dry-run` 时返回零检查
`PASS`。两种路径都不会启动子进程。这不是 sandbox，也不表示受信任配置本身可以安全执行。配置示例见
[`examples/reglane-run.yml`](examples/reglane-run.yml)。

## 环境与安装

- Python 3.11 或更高版本
- range 和 working-tree 模式需要本地可用的 Git

从本地源码安装：

```console
python -m pip install .
reglane --version
```

v0.1 不包含包发布工作流。

## 配置

默认配置文件为 `reglane.yml`。顶层 mapping 只能且必须包含 `version` 与 `rules`。同一规则
中的不同 matcher 组采用 OR 语义。

```yaml
version: 1
rules:
  - name: docs_content
    lane: docs
    prefixes:
      - "docs/"
    patterns:
      - "*.md"
  - name: source_python
    lane: full
    prefixes:
      - "src/"
    suffixes:
      - ".py"
  - name: test_files
    lane: focused
    prefixes:
      - "tests/"
```

完整示例见 [`examples/reglane.yml`](examples/reglane.yml)。未知键、重复 mapping 键、不支持的
glob、空 matcher 列表、非法路径和非法 lane 都会被拒绝。

## 使用方式

校验配置：

```console
reglane validate-config --config examples/reglane.yml
reglane validate-config --config examples/reglane.yml --json
```

选择当前工作树的 lane。默认集合为：已暂存的 tracked 变更、未暂存的 tracked 变更，以及
未被 ignore 的 untracked 文件：

```console
reglane select --repo . --config examples/reglane.yml
reglane select --repo . --config examples/reglane.yml --json
```

只比较两个 commit tree：

```console
reglane select --repo . --base BASE_REF --head HEAD_REF --json
```

将显式路径作为完整、权威输入，不调用 Git 收集：

```console
reglane select \
  --repo . \
  --config examples/reglane.yml \
  --changed-file docs/guide.md \
  --changed-file src/reglane/selector.py \
  --json
```

`--base` 与 `--head` 必须同时提供，且不能与 `--changed-file` 组合。

## 选择语义

每个规范化路径独立匹配。所有命中规则都会贡献 lane，最终取最高值。未命中任何规则的路径
生成内建 `unknown` trigger 并选择 `full`。成功收集到空变更集时选择 `noop`。有效配置文件
自身发生变更时，内建 `config_changed` trigger 强制选择 `full`。

配置、收集、解析或路径校验失败只输出稳定错误码，并 fail-closed 到 `full`；不会返回不完整的
changed-file 数据。

Canonical JSON 由一个 UTF-8 对象和末尾一个 LF 构成，不包含时间、主机元数据、绝对路径、
环境变量、原始 Git 诊断或原始解析异常。

Runner JSON 是独立的 `kind: "run"` contract。dry-run payload 仅包含 lane、安全的检查元数据、
状态、输出元数据和稳定错误码；绝不包含 argv、配置位置、环境变量、绝对路径或子进程输出。

对于固定的已验证配置、lane 及观测到的静态预检状态，Runner JSON 的序列化是 canonical 的；它不承诺
不同主机上的语义预检结果相同，因为 PATH、cwd 解析、文件系统状态和可执行文件可用性都是主机可观察输入。

## 安全与隐私

RegLane 只读取选定的本地配置，并在 Git 模式下检查本地 Git 状态。Git 调用使用参数向量与
`shell=False`，路径输出采用 NUL 分隔，并禁用 external diff 与 text conversion helper。选择
配置以安全的纯 YAML 数据解析，不能请求命令执行。

Runner dry-run 只加载独立选定的 `reglane-run.yml`。它拒绝重复键、未知字段、alias、tag、不安全的
配置路径、cwd escape、位于仓库内的 PATH entry，以及最终落入仓库内的可执行文件目标。它为预检构造
最小私有环境，但本批次不会启动命令。

RegLane 不发起网络请求、不访问 remote、不收集遥测，也不持久化仓库数据。安全问题报告方式
见 [`SECURITY.md`](SECURITY.md)。

## 本仓库的 Dogfooding / CI 集成

本仓库的 GitHub Actions 使用 RegLane 为 pull request 选择最低 CI lane。它比较 PR 的 base 与
head commit，将 selection JSON 保存为 artifact 和 step summary，再按固定 workflow job 条件执行。
推送到 `main` 时始终运行 Windows、macOS、Linux 的完整验证矩阵。

这仅是本仓库自身的 CI 集成。它仍使用 v0.1 selector，不调用 Runner；尚未发布 reusable GitHub
Action。

## 开发

```console
python -m pip install -e ".[dev]"
python -m ruff format --check .
python -m ruff check .
python -m pytest tests/unit
python -m pytest tests/contract
python -m pytest tests/integration
python -m build
```

提交变更前请阅读 [`CONTRIBUTING.md`](CONTRIBUTING.md)。

## 本批次未实现

本 PR #4 基础不会启动、观察、超时终止或捕获子进程输出；不加入 shell 执行、网络访问、插件、远程
配置、并行执行或 CI workflow 变更。

## 许可证

RegLane 使用 [Apache License 2.0](LICENSE)。运行时第三方依赖许可证记录于
[`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md)。
