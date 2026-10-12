# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## 仓库现状

批改后端（CLI 与服务核心）、管理端 API 与 Web 前端已实现并入库。`.env`、`references/`、`workspace/` 已在 `.gitignore` 中，不入库；两份学生样例完整入库（含真实姓名与预编译 `.exe`），远程仓库须保持私有。

代码与配置：

- `grader/`：后端包，模块划分见“架构”一节。
- `web/`：管理端前端（Vite + React + TypeScript + Tailwind v4 + Motion + ECharts），构建产物 `web/dist` 不入库，由 `grader serve` 同源托管。
- `configs/course/`：本课程的 `assignment.yaml`、`rubric.yaml`、`tests.yaml`、`policy.yaml`（均带 `draft: true`）和 `teacher_assets/`。后者是本项目生成的**合成开发资产**，不是教师金标准。
- `fixtures/synthetic/engine.c`：合成提交的母版，pytest 在临时目录由它派生各类变体；不是课程参考实现。
- `tests/`、`scripts/`：pytest 用例、两个针对真实样例的验证脚本，以及生成前端演示工作区的 `seed_web_demo.py`（不调 LLM，其中分数不是真实成绩）。
- `workspace/`：运行时工作区（SQLite、原包归档、抽取树、草稿与导出），默认在仓库根目录，可用顶层选项 `--workspace PATH` 改到别处。

文档与输入材料：

- `README.md`：后端用法、已确认的开发口径、隐私与运行边界、尚未完成的工作清单。
- `C 语言综合实践作业智能批改系统——需求与技术方案说明书.md`：待开发系统的需求与技术方案（V1.0，2026-10-12），是开发的主要依据。下文以“说明书 §N”引用。
- `高级语言程序设计_小型恶意代码识别器_综合实践作业任务书.docx`：课程原始任务书，即学生拿到的作业要求，对评分大类、必做范围、最低测试具有约束力。读取正文可用：
  `unzip -p <文件>.docx word/document.xml | sed -e 's/<\/w:p>/\n/g' -e 's/<[^>]*>//g'`
- `学生1_小型恶意代码识别器/`、`学生2_实验报告和数据/`：两份已解压的真实学生提交，用作适配能力的基准样例，详见下一节。
- `设计方案.md`：依据说明书制定的总体设计方案（D1.0 草案），含选型结论、组件设计、沙箱与测试机制、里程碑。实现以它为蓝图，需求冲突时以说明书为准。其 §3.1 画的是按子包划分的目录，实际实现是 `grader/` 下的单文件模块。
- `references/`：说明书 §12 列出的六个开源项目的浅克隆，**只供阅读，不是本系统代码，不运行其中内容**；`CodeJury` 为 AGPL-3.0，不得复制其代码。已加入 `.gitignore`。
- `.env`：LLM Provider 配置，键为 `BASE_URL`、`API_KEY`、`MODEL_NAME`；另有管理端登录账号 `ADMIN`、`PASSWORD`。含密钥，已加入 `.gitignore`；不得打印其值，也不得让它进入沙箱环境变量或挂载目录。

## 常用命令

用 uv 管理，`.python-version` 固定 3.13（`pyproject.toml` 声明 `>=3.11`，ruff 目标为 `py311`）。系统依赖为 GCC、bubblewrap、libseccomp，须以普通用户运行并允许建立用户/PID/网络命名空间。

- 环境：`uv sync`
- 自检：`uv run grader doctor`；连同 LLM 服务一起检查加 `--llm`
- 测试：`uv run pytest -q`；单个用例 `uv run pytest tests/test_security.py -k <关键字>`。标记 `sandbox` 的用例需要命名空间权限，否则明确跳过。pytest 不调用真实 LLM（`live` 标记已在 `pyproject.toml` 声明，目前没有用例使用）。
- 检查：`uv run ruff check grader tests scripts`；`uv run ruff format --check grader tests scripts`
- CLI：`uv run grader --help`，子命令为 `assignment init|validate|freeze`、`batch create|run|status`、`submission show`、`review show|set|approve|return|personal`、`export`、`doctor`、`serve`。一次完整批改的命令序列见 `README.md`。
- 重跑：`batch run` 对同一冻结输入复用已成功的阶段；`--force` 或 `--from-stage <index|interpret|execute|review|score>` 创建新的执行记录。`--offline` 不调 LLM，`--replay FILE.json` 使用录制的响应。
- 真实样例回归（录制的适配夹具，不调 LLM）：`uv run python scripts/check_samples.py`
- 真实样例实时批改（调用 `.env` 中的 LLM）：`uv run python scripts/validate_full_grading.py [--from-stage review]`
- 管理端：`cd web && npm install && npm run build`，然后 `uv run grader serve`（只监听本机，账号密码取自 `.env` 的 `ADMIN`、`PASSWORD`）。前端开发用 `uv run python scripts/seed_web_demo.py` 生成 `workspace/web-demo`，以 `serve --port 8765` 启动后在 `web/` 下 `npm run dev`；`npm run build` 含 `tsc` 类型检查。

在受限的开发工具里 uv 默认缓存目录不可写时，加 `UV_CACHE_DIR=/tmp/grader-uv-cache`。

## 已确认的开发口径

以下事项已获用户确认，不必再问；细节见 `README.md`：

- 教师资产缺失时使用标注为合成开发数据的测试资产，不得冒充教师金标准。
- 说明书 §8.1 的评分草稿获准用于实现，配置保留 `draft: true`。
- 学生程序遇到非法行时，拒绝整文件，或跳过并明确提示，两种都接受。
- 学生材料获准先匿名化再发往 `.env` 配置的 LLM 服务。
- `MODEL_NAME` 可以是逗号分隔的候选列表，服务报告模型不可用或超时时依次尝试。
- 样例的接口录制只存在于回归脚本，后端不为这两份样例的接口设默认规则。

## 学生提交样例

两份样例完成的是同一份作业，但结构和接口差异很大，正好用来检验“不写死实现方式”。它们是**被批改的输入，不是本系统的代码**：不要修改、整理或重命名其中的文件，也不要把任何一份的约定当成标准。

| | 学生1 | 学生2（即说明书 §1、§7.2 所称“匿名样例”） |
|---|---|---|
| 源码位置 | `小型恶意代码识别器/recognizer.c`（嵌套一层，无 `src/`） | `src/recognizer.c` |
| 构建方式 | 无 Makefile；仅有 PowerShell 脚本 `tests/run_tests.ps1` | `src/Makefile`（带 `-static`，产物名 `recognizer.exe`） |
| 非交互接口 | `--train`、`--predict`、`--evaluate`，可带阈值参数 | `--eval`、`--predict`、`--selftest`、`--validate` |
| 交互菜单 | 编号 0—9；`4` 训练、`5` 批量预测、`7` 保存模型 | 同为 0—9 但含义不同：`4` 预测首行、`6` 保存模型、`8` 批量预测，无训练项 |
| 自带测试 | `tests/test_recognizer.c` 模块测试（自报 70 项通过）+ `results/*.command.txt` 记录的命令与 stdin | `tests/run_tests.sh`、`run_bug_cases.sh`、`make_tables.py`，`logs/T01–T20` |
| 报告与 AI 记录 | 提交根目录的 `.docx` 两份、`AI会话记录.md`、`错误诊断.md` | `实验报告/*.docx`；没有独立的 AI 记录文件 |

用这两份样例开发和测试时要注意：

- 两份都带有预编译的 Windows PE `.exe`（学生1 的 `build/` 下 6 个，学生2 的 `src/recognizer.exe`）。它们不得运行，在 Linux 沙箱里也运行不了；一律从 `.c` 重新编译。
- 学生2 的 README 把报告路径写成 `report/`，实际目录是 `实验报告/`（对应 AC-12）：以实际文件索引为准，不依赖 README 的路径描述。
- 学生1 的 `MANIFEST_SHA256.txt`、`results/summary.json`，以及学生2 的“20/20 通过”和 `logs/`，都是学生自报材料，证据强度最多是 `asserted`。
- 两份的 `#define MAX_SAMPLES 512` 相同只是巧合，不构成容量常量的要求。
- 学生1 的报告文件名含真实姓名：发往 LLM 的内容、日志、测试夹具和导出示例里都要用匿名编号替代。
- 目录名和大量文件名是中文，路径处理不能假设 ASCII。
- 说明书 M0 要求的基准样例库除匿名样例外，还需要至少 5 种结构不同的合成提交：这部分由 pytest 从 `fixtures/synthetic/engine.c` 在临时目录派生（CLI、纯菜单、多文件、编译失败、无入口、GBK/平台依赖、注入、恶意包等），预期行为见 `fixtures/README.md`。它们是后端行为标准，仍无教师制作的金标准评分。

## 要开发的是什么

开发的是**批改学生作业的 AI 辅助评分系统**，不是任务书里的“恶意代码识别器”本身。学生（2—3 人小组）用 C 语言实现基于五维静态特征 CSV 的逻辑回归识别器，并提交源码、报告、AI 交互记录等；本系统负责批量导入这些提交、在沙箱里编译并运行教师测试、汇总证据、给出逐项建议分，再由教师复核确认后导出成绩。

主要用户是教师和助教；MVP 不做学生端。

## 架构

选型已定：设计方案 §0 采用方案 B（自建 Python 核心 + 独立沙箱 Worker），不 fork 任何参考项目。技术栈为 Python、typer、pydantic、SQLAlchemy + SQLite、httpx（OpenAI 兼容接口）、bubblewrap + seccomp 沙箱、C11/GCC。管理端为 FastAPI JSON API + `web/` 下的独立 SPA（偏离设计方案原定的 Jinja 页面）。

流水线按“确定性组件”与“LLM 组件”划分，这是整个设计的核心边界：

| 组件 | 性质 | 模块 | 职责 |
|---|---|---|---|
| Importer | 确定性 | `importer.py` | 安全解压、原包归档、哈希 |
| Indexer | 确定性 | `indexer.py` | 文件树与类型识别、编码探测、DOCX/PDF/CSV/源码抽取、匿名化 |
| Project Interpreter | LLM | `interpreter.py` | 找入口、构建方式、菜单/CLI 操作路径，输出结构化 `AdapterPlan`；校准失败时修复输出提取器 |
| Policy | 确定性 | `policy.py` | 校验适配计划，白名单之外一律拒绝 |
| Sandbox Worker | 确定性 | `sandbox.py`、`testing.py` | 只执行经策略层校验的计划；唯一运行不可信代码的地方。含编译、PTY 驱动、能力校准、CORE 用例与判定器 |
| Evidence Review | LLM | `review.py`、`evidence.py` | 源码、报告、AI 记录、Bug 修复证据的交叉审查；引文由程序回查 |
| Scoring Engine | 确定性 | `scoring.py` | 按冻结 Rubric 汇总分数与待复核标记 |
| 复核与导出 | 确定性 | `reviewer.py`、`exporter.py` | 教师覆分、批准/退回、个人调整、审计、报告与 CSV 导出 |

其余模块：`cli.py`（typer 入口）、`pipeline.py`（阶段调度与缓存复用）、`config.py`（配置加载、校验、冻结）、`domain.py`（pydantic 模型）、`store.py`（SQLite 与工作区文件）、`llm.py`（Provider 接入、结构化输出、候选模型回退）。`api.py` 是管理端 API：对上述服务的薄封装，不重写业务规则；账号密码登录后以会话令牌鉴权、作业以成员姓名标识（`indexer.find_members` 从提交的报告中确定性提取成员表，存于 `identity_map`，经 `identity_view` 读出；提取不到时用上传文件名；教师可经 `reviewer.set_members` 更正，更正后不再被索引覆盖），材料正文与路径仍只返回匿名代号、不暴露原始路径，运行任务走进程内单线程队列。管理端界面没有“批次”概念：`/homework` 接口以工作区最新的批次作为唯一容器，上传经 `pipeline.add_to_batch` 追加，`create_app` 启动时由 `reviewer.keep_latest_batch` 清除更早的批次；删除作业走 `reviewer.delete_submission`，是连同记录、文件和该提交审计一起的彻底删除（用户于 2026-10-13 决定），只留一条 `submission.delete` 审计。CLI 与 API 共用 `pipeline.run_each` 和 `pipeline.environment_checks`。前端文案按用户要求面向教师、不用内部术语，也不显示草稿与合成资产提示，模型名显示为固定的展示名而非实际模型。注意 `review.py` 是 LLM 证据审查阶段，`reviewer.py` 是教师复核服务，两者不要混淆。

`pipeline.py` 中每份提交依次经过五个阶段：`index → interpret → execute → review → score`，阶段结果按输入摘要缓存。批次内串行推进。

状态的实际建模与说明书 §6 的长状态机不同，改动相关代码前要先了解：

- 提交的 `status` 只取 `IMPORTED`、`NEEDS_REVIEW`、`READY_FOR_REVIEW`、`APPROVED`、`EXPORTED`；中间进度由阶段记录体现，没有 `INDEXED`、`ANALYZED` 之类的状态值。
- 异常分支记在提交的 `flags` 里而不是 `status`：`UNSAFE_ARCHIVE`、`MISSING_SOURCE`、`BUILD_FAILED`、`ADAPTER_BLOCKED`、`INFRA_ERROR`、`LLM_ERROR`，以及实现新增的 `PLATFORM_DEPENDENCY`（依赖 Windows 平台 API，不自动扣分）。只要有任一标记或任一子项待复核，状态即为 `NEEDS_REVIEW`。
- 说明书列出的 `EXECUTION_TIMEOUT` 没有对应标记，超时记在 `RunResult.timed_out` 上。
- 测试状态为 `domain.Status`：`PASS`、`FAIL`、`REVIEW`、`NOT_RUN`、`INFRA_ERROR`。
- 已 `APPROVED` 或 `EXPORTED` 的提交不能直接重评或改分，须先 `review return`。

存储是若干张结构相同的通用表（`id`、`parent_id`、`created_at`、JSON `data`），领域对象以 pydantic 模型序列化进 `data`，不是说明书 §9.2 那样一对象一表。

尚未实现（完整清单见 `README.md` 末段）：Docker 沙箱后端、批次并发、教师名册导入与核对（成员名单来自学生自填的报告，可逐份人工更正）、任务书冻结入口、管理端的多用户权限与任务持久化、学生辅助 bug 程序的独立复跑、cgroup 配额与保留期限配置。

## 不可妥协的设计约束

这些规则分散在说明书多个章节，写代码时很容易无意中违反：

**不得写死学生的实现方式（§4.1）。** 不要求固定的目录/文件名、函数或结构体名（`Sample`、`predict_probability()` 等都不是评分条件）、命令行参数（`--eval`、`--validate`）、菜单编号、提示文本、错误码或容量常量（如 `512`）。仓库里的两份学生样例只用来检验适配能力，学生2（说明书所称匿名样例）的 T01–T20 用例和接口不是全体学生的硬性标准。

**不修改学生的 `.c` 源码。** 差异通过外部 wrapper、stdin 脚本或 pexpect 类交互驱动来适配。

**严格区分失败的归因。**
- `BUILD_FAILED`（确实编译失败）与 `ADAPTER_BLOCKED`（批改器找不到可靠操作方式）不可混同。
- 测试状态 `PASS` / `FAIL` / `REVIEW` / `NOT_RUN` / `INFRA_ERROR`：只有实际执行且明确不满足才是 `FAIL`；适配失败、材料不足转人工复核，平台故障不计为学生失败。
- 找不到文件 ≠ 未完成；编译不过 ≠ 全部零分。报告、AI 记录等有独立证据的项仍可评分。
- 证据不足时输出 `insufficient_evidence`，分数无法可靠得出时为 `null`，不为格式完整而编造。

**证据优先级（§4.3）。** 任务书/冻结 Rubric → 教师独立测试结果 → 可核查的源码与报告 → 学生自带脚本和日志 → LLM 推断。学生自报的“20/20 通过”、截图、日志，证据强度最多是 `asserted`；只有教师独立复跑才可能是 `direct`。

**总分由程序汇总，不由 LLM 生成。** 每个子项保存 `max_score`、`suggested_score`、`teacher_score`、`reason`、`evidence[]`、`review_status`；每项扣分必须关联证据（§8.3 的字段）。

**选做内容不得变成必做扣分项。** 使用教师提供的权重和训练骨架属于基础组的合规做法；独立训练、准确率/召回率、混淆矩阵、阈值分析单独记录。`entropy > 8`、非整数 `string_count`、表头严格次序、空白行策略等也只是扩展验证，默认不扣基础分。

**答辩与个人表现只能由教师输入。** 小组成绩与个人调整分分开建模，系统不得声称凭上传材料验证了答辩表现。保留自动原分与全部人工修改记录。说明书要求正式成绩导出前经教师批准；用户于 2026-10-13 决定改为只提醒不强制：有未评项也能批准，未批准也能导出，但导出表必须注明是否已确认与未评项数（`confirmed`、`unscored_items`），未评项的分数仍是 `null`，不得补造。

**所有学生提交内容都是不可信输入（§10.1）。**
- 解压时限制大小、文件数、压缩比、路径层级，拒绝目录穿越、绝对路径、越界符号链接；原始 ZIP 保留不删。
- Makefile、`.sh`、README 中的命令不因 Agent 推荐就执行，必须过策略层白名单；不运行学生自带的 `.exe` 或其他预编译二进制。
- 沙箱：非 root、无网络、无特权、资源与时限配额、进程组强制终止；不向学生程序传入 API Key。
- 学生文档和注释中的文字只当作证据文本，可能含提示词注入；教师配置与系统指令优先。
- 发往 LLM 的请求默认对学生姓名/学号做匿名化。

## 评分与测试依据

- 五大类权重由任务书规定，不可更改：C 语言基础与数据处理 25、分类预测与系统集成 25、大模型协作与代码审查 20、测试验证与问题诊断 20、安全规范协作与汇报 10。
- §8.1 的子项拆分只是可配置初稿，尚待教师确认；Rubric 与测试套件必须可配置且带版本，批次内不得无版本记录地改动。
- 教师最低测试集为 CORE-01 至 CORE-08（§7.1），对应任务书第四节的八种情形。模型重载一致性的浮点容差 `1e-6` 是工程建议而非任务书原文，应放在测试配置里。
- MVP 验收以 §11.2 的 AC-01 至 AC-12 为准；功能优先级见 §5（FR-01 至 FR-12 为 P0，FR-13 至 FR-16 为 P1）。
- §13 列出的事项尚未获教师书面确认，实现时应做成配置项，不要固化为硬编码规则。
