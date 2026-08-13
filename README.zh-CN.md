# RegLane

RegLane 是一个小型、确定性、离线优先的命令行工具。它对声明的仓库变更集进行分类，并
选择所需的最严格回归 lane。冻结的 v0.1 表面只负责选择 lane，不定义也不执行 lane 所代表的
检查。独立的 Runner 可执行显式、受信任的检查计划，也可在不创建子进程的情况下进行预检。

选择行为的权威规范见 [`docs/spec-v0.1.md`](docs/spec-v0.1.md)，目标 Runner contract 的权威规范见
[`docs/spec-v0.2-runner.md`](docs/spec-v0.2-runner.md)。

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

## 已实现的 Runner v0.2

Runner 策略位于独立且严格的 `reglane-run.yml`，绝不放入 `reglane.yml`。Runner 接收显式 lane，
校验完整配置，生成显式有序映射，并在启动任何检查前预检所有仓库/cwd/PATH/可执行文件边界。

```console
reglane run --lane focused --repo . --config reglane-run.yml
reglane run --lane focused --repo . --config reglane-run.yml --json
reglane run --lane focused --repo . --config reglane-run.yml --dry-run
reglane run --lane focused --repo . --config reglane-run.yml --dry-run --json
```

execute 模式按声明顺序依次执行全部 required check；普通非零退出或已完成终止的 timeout 不阻止
后续检查。每个检查均使用 literal argv、`shell=False`、预检得到的精确 native executable、执行前
重新校验的 cwd、DEVNULL stdin、关闭的无关 descriptor/handle，以及构造出的最小子进程环境。

stdout 与 stderr 以 opaque bytes 并发 drain。每个 stream 在内存中最多保留 65,536 bytes，只报告
元数据，超过上限后仍持续 drain，并遵守 direct child reap 后 1 秒 EOF 上限。每个检查都有有限
timeout（默认 900 秒，可配置 1 至 3,600 秒）。子进程输出正文绝不打印或序列化。

`--dry-run` 不会启动任何子进程：不调用 Git、shell、测试工具、可执行文件探测或 helper command。
只有全部静态预检通过时才报告 `DRY_RUN`。`noop` 永远是零检查，不需要 PATH 或可执行文件预检。

Runner 配置等同于命令执行授权，必须与调用权限级别相匹配地受信任。Runner 不是 sandbox，不能
把仓库代码变成安全代码。有效的 `noop` execute 调用返回零检查 `PASS`。配置示例见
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

Runner JSON 是独立的 `kind: "run"` contract。payload 仅包含 lane、安全的检查元数据、状态、
有界输出元数据和稳定错误码；绝不包含 argv、配置位置、环境变量、绝对路径或子进程输出。

Runner JSON 的序列化与字段顺序是 canonical 的；真实执行状态和输出元数据依赖进程与主机，不承诺
不同执行之间 byte-identical。

## 安全与隐私

RegLane 只读取选定的本地配置，并在 Git 模式下检查本地 Git 状态。Git 调用使用参数向量与
`shell=False`，路径输出采用 NUL 分隔，并禁用 external diff 与 text conversion helper。选择
配置以安全的纯 YAML 数据解析，不能请求命令执行。

Runner 只加载独立选定的 `reglane-run.yml`。它拒绝重复键、未知字段、alias、tag、不安全的配置路径、
cwd escape、位于仓库内的 PATH entry，以及最终落入仓库内的可执行文件目标。它不任意继承父环境、
不调用 shell、不解码子进程输出，也不声称 Windows 上具备完整 process-tree supervision。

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

## 明确不在范围内

Runner v0.2 不加入 shell command string、网络访问、插件、远程配置、环境 overlay、secrets manager、
重试、并行/DAG 执行、容器编排、sandbox、raw-output artifact 或 CI workflow adoption。

## 许可证

RegLane 使用 [Apache License 2.0](LICENSE)。运行时第三方依赖许可证记录于
[`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md)。
