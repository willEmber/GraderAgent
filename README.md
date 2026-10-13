# GraderAgent 后端

按 `设计方案.md` 实现的 C 语言综合实践辅助批改后端。Python 3.11+，使用 uv；当前交付 CLI、服务核心，以及本机使用的 Web 管理端（`grader serve` + `web/`）。

已接通配置校验与冻结、目录/ZIP 安全导入、原件归档、源码与 DOCX/PDF/CSV 抽取、代号匿名化、OpenAI 兼容 LLM、结构化适配与策略校验、bubblewrap 编译和 PTY、能力校准、CORE-01–08、引文回查、确定性评分、教师复核、审计、报告与导出。SQLite 保存阶段和执行记录，同一冻结输入可复用；`--force` 或 `--from-stage` 创建新的执行记录。

## 环境

```bash
uv sync
uv run grader doctor
uv run grader doctor --llm
uv run pytest -q
uv run ruff check grader tests scripts
```

系统依赖为 GCC、bubblewrap 和 libseccomp；必须以普通用户运行，并允许建立用户、PID、网络等命名空间。执行环境禁止命名空间时，`doctor` 会报告失败，程序标记 `INFRA_ERROR`，不退回宿主直接执行。受限开发工具内可使用临时 uv 缓存：`UV_CACHE_DIR=/tmp/grader-uv-cache uv run ...`。

`.env` 使用 `BASE_URL`（通常含 `/v1`）、`API_KEY`、`MODEL_NAME`。模型名可为一个名称，或逗号分隔的候选列表；服务明确报告模型不可用或请求超时时尝试下一个已配置候选。默认温度 0，输出最多 8192 token。复杂材料的读超时为 300 秒。默认发送兼容服务的关闭思考选项，服务明确不支持时移除；可用 `LLM_DISABLE_THINKING=false` 关闭该行为。JSON Schema 不支持时回退 JSON 模式，响应始终经 Pydantic 校验。密钥不进入请求记录、报告或沙箱。

## 一次完整批改

```bash
uv run grader assignment init configs/course
uv run grader assignment validate configs/course
uv run grader assignment freeze configs/course
# 使用 freeze 输出的 assignment_id：
uv run grader batch create --assignment <assignment_id> <目录或ZIP> <另一个目录或ZIP>
uv run grader batch run <batch_id>
uv run grader batch status <batch_id>
uv run grader submission show <submission_id> --evidence --trace CORE-08
uv run grader review show <submission_id>
uv run grader review set <submission_id> TEAM_DEFENSE 4 --actor 教师代号 --reason '依据答辩与分工材料复核'
# 其他未决项也需教师填写，然后批准所有待导出提交：
uv run grader review approve <submission_id> --actor 教师代号
uv run grader export <batch_id> --format all
```

`--workspace PATH` 是顶层选项，如 `uv run grader --workspace /tmp/demo assignment init`。导入幂等，同一原包与 assignment 复用 submission。`batch create` 即使某个包非法也继续处理其他输入。

可用 `batch run --offline` 验证导入、索引和启发式构建，接口与文档判断留待复核；`--replay FILE.json` 显式使用录制的 `interpret`、`review`、`oracle` 响应。CLI 默认使用真实服务。草稿报告自动生成在 `workspace/exports/drafts/`，导出不以批准为前提（2026-10-13 用户决定，偏离说明书“导出前须经教师批准”）：`grades.csv` 的 `confirmed`、`unscored_items` 两列注明每行是否已确认、还有几项未评，未评项只计入已确定的部分。退回用 `review return ... --actor ... --reason ...`；批准后不能直接重评或改分。`review personal` 单独记录个人调整，不覆盖小组原分。

## Web 管理端

```bash
cd web && npm install && npm run build && cd ..
uv run grader serve                      # 默认 127.0.0.1:8000
uv run grader --workspace PATH serve --port 8765
```

`serve` 只接受本机地址，用账号密码登录：在 `.env` 中设置 `ADMIN` 与 `PASSWORD`，缺失时拒绝启动。登录成功后换取 12 小时有效的会话令牌（只存在服务进程内存和浏览器 sessionStorage），其余 `/api/v1` 请求须带 `Authorization: Bearer`；5 分钟内连续 5 次密码错误后暂停登录。登录账号同时是写入审计的操作者。`--config` 指定校验与冻结所用的配置目录（默认 `configs/course`），`--web` 指定前端构建产物目录（默认 `web/dist`，不存在时只提供 API）。

页面：总览（状态、异常标记、提交 × CORE 用例矩阵、五大类得分率、近期审计）、作业管理（上传 ZIP、删除作业、整体或单份批改与五阶段实时进度、成绩表与排名、导出与下载）、复核工作台（逐项评分与改分、测试轨迹回放、证据、匿名化材料与引文定位、适配计划、阶段记录与审计）、作业配置（Rubric 结构、测试套件、策略限额、校验与冻结）、系统（环境自检、审计日志）。

成绩表与排名在批次详情页切换查看（`?view=grades`）：按总分排名，列出五个部分的得分，展开一行可看每个评分项的得分与评价（测试结果、材料评阅结论、教师评语）。含未评项的作业按已评出的分数参与排名并标“暂计”；尚未批改的显示“待定”。

API 是现有服务的薄封装，门槛与 CLI 一致：未决总分为 `null`（界面显示“未决”），自动建议分不被教师分覆盖，未决子项与未批准只作提醒，不阻止批准和导出（导出表注明是否确认与未评项数），已批准须先退回才能改分或重评。成绩表对含未评项的作业按已评分数排名并标“暂计”。界面不显示程序报错原文，统一换成平实提示，渲染出错时就地兜底而不白屏。每份作业以成员姓名标识：索引阶段从提交的报告里提取成员表（姓名、学号、分工、班级、小组编号），成绩表、复核页和导出的 `grades.csv` 都显示它，提取不到时显示上传的文件名；名单是学生自填内容，未与教师名册核对，教师可在复核页逐份更正（更正后重新批改也不会被覆盖）；`grades.csv` 按名单每个学生一行。材料正文与路径仍经匿名代号替换后展示，不暴露原始路径；不提供原包与二进制下载。界面不出现“批次”：全部作业在同一份列表里，后端以工作区中最新的一个批次作为内部容器，上传即追加到其中（没有批次时用最新冻结的作业配置新建），重复的压缩包跳过。工作区里还没有冻结过的作业配置时（例如新部署的空工作区），`grader serve` 启动时自动冻结 `--config` 指向的配置，失败只告警、不阻止启动。**`grader serve` 启动时会清除更早的批次及其提交**，用 CLI 建过多个批次的工作区不要直接拿来启动管理端。删除作业是彻底删除：数据库记录（含阶段记录、评分、改分与该提交的审计）、解压目录、运行日志、草稿报告、不再被引用的原包与抽取文本一并清除，该批次已导出的文件作废，只留一条 `submission.delete` 审计；批改中的作业不能删。LLM 调用记录按请求摘要存放，不随提交删除（内容已匿名化）。上传只接受 ZIP，大小受 `policy.max_archive_mb` 限制，导入后临时文件即删除。运行任务在后台单线程串行执行，任务状态只在进程内存中，服务重启后已完成的阶段靠缓存复用。

前端开发：`uv run grader --workspace workspace/web-demo serve --port 8765` 后在 `web/` 下 `npm run dev`（`/api` 代理到 8765，可用 `GRADER_API` 改）。`uv run python scripts/seed_web_demo.py` 重建演示工作区：两份真实样例回放录制的适配计划且文档项保持未决，合成变体使用明确标注的夹具审查结论，全程不调用 LLM，其中的分数都不是真实成绩。前端不加载任何外部资源，字体随包分发。

界面文案面向教师，不出现内部术语，也不显示 Rubric 草稿、合成测试资产这两项状态；它们仍保留在配置、API 响应和导出的 `rubric_draft` 列中。“系统状态”页显示的模型名是前端固定的展示名（`web/src/lib/format.ts` 的 `MODEL_DISPLAY_NAME`），不是 `.env` 中实际调用的模型。

## 已确认的开发口径

- 无正式教师资产，`configs/course/teacher_assets/` 是本项目生成的合成开发资产，不能冒充教师金标准。参考文本模型仅用于已知格式的兼容冒烟；学生格式不兼容应转适配复核。
- 五大类权重为 25/25/20/20/10；子项按需求说明书草稿，档位为 1/.75/.4/0，概率容差 `1e-6`，配置带 `draft: true`。
- 非法行可以拒绝整文件，或跳过并明确报告；不得用于训练或评价。教师数据与提交物理隔离、只读挂载。
- 只有完成合法输入正向校准的能力才能判断学生 PASS/FAIL。适配失败为 REVIEW；构建失败后仍审查文档；任一子项未决则总分为 `null`。
- 缺少独立训练不会扣基础分；选做只单独记录。答辩和个人表现由教师填写。LLM 轨迹形成的 FAIL 强制人工复核。
- 扣分需要证据；LLM 引文须匹配指定材料和行号。“未实现”还需相关材料覆盖证明。学生日志的强度最多为 `asserted`。

## 可重复的真实样例验证

```bash
uv run python scripts/check_samples.py
```

脚本保留两份原样例不变，在独立的 `workspace/sample-regression/` 中重编并运行。它使用明确标注的样例适配录制夹具，分别验证不同 CLI 参数顺序、不同菜单、预测输出位置及 8 项核心用例；不生成伪造的 LLM 文档评分。样例接口只存在于该回归脚本，后端没有针对这些接口的默认规则。实时 LLM 对任意提交的适配质量需要另行验证，未通过校准的入口会留待复核。

## 完整实时批改验证

```bash
uv run python scripts/validate_full_grading.py
# 在相同工作区继续，或从指定阶段重跑：
uv run python scripts/validate_full_grading.py --from-stage review
```

默认在独立的 `workspace/full-validation/` 中使用实时 LLM 批改两份真实样例，不使用录制适配计划。脚本核对原始文件哈希、执行核心测试、回查评分引文、生成草稿，并验证成功阶段的缓存复用。汇总位于 `validation-summary.json`；答辩项仍由教师填写，总分允许为 `null`，自动检查是否齐备单独记录。

实时验证中补充了教师 CSV 的格式契约和准确源码修订反馈；校准失败时先尝试聚焦修复输出提取器，仅在独立重跑增加校准能力后采纳。正则按多行处理并统一 CLI/PTY 换行。文档审查按材料角色与至多四条准则分组，仍覆盖全部相关文本；只有引文在原文中唯一匹配时才校正行号，并在理由或审计中记录。轨迹判定使用明确通过条件，答辩不混入材料评分。

复核、批准和 Markdown/HTML/JSON/CSV 导出在 `review-simulation-TEST_ONLY/` 数据库副本中演练。该副本的未决项使用明确标注的测试占位值，复核者为 `TEST_ONLY_SIMULATED_REVIEWER`，仅用于检查审批门槛、审计与导出，不能作为学生正式成绩；原批次保持待复核。

## 隐私与运行边界

原包、原始路径和身份映射留在权限为 0700 的本地工作区，原包与抽取树为只读。发给 LLM 的文件名用 `A0001.c` 等代号，姓名、学号、邮箱及 DOCX 作者替换为小组代号。抽取文本、运行轨迹和草稿使用代号。当前无名册，属于启发式匿名化；支持在索引服务调用中传入名册，尚未接入 CLI 名册管理，导出表中的姓名学号取自学生报告，尚未与教师名册核对。

Makefile、脚本和预编译 PE/ELF 不执行；编译始终只用白名单结构化 GCC 参数。沙箱不挂载仓库、宿主 home 或 `.env`，清空环境，无网络，启用 seccomp、CPU/内存/文件/输出限额和进程组墙钟终止。运行阶段禁止创建子进程和线程；编译阶段允许 GCC 子进程。Windows 兼容只尝试空头文件，实际平台 API 无法解决时转 `PLATFORM_DEPENDENCY`，不自动扣学生分。

当前实现串行推进批次。Docker 后端、PTY 重复输出模式检测、复杂构建的多轮分组策略、学生辅助 bug 程序独立复跑、教师名册导入与核对、任务书冻结入口均为后续工作；Web 管理端尚无多用户账号与权限、目录导入（仅 ZIP 上传）和任务持久化；未声称完成设计方案的全部里程碑。实际部署还需补齐 cgroup 配额与保留期限配置。
