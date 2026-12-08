# GraderAgent 后端

支持教师自建文档作业、标准输入输出 C 题和 C 语言综合实践的辅助批改系统。Python 3.11+，使用 uv；当前交付 CLI、服务核心，以及本机使用的 Web 管理端（`grader serve` + `web/`）。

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
uv run grader export <batch_id> --format all --purpose official
```

`--workspace PATH` 是顶层选项。每个批次绑定一个冻结版本，重复上传按批次处理。同一包传到另一个班会得到独立提交。CLI 的 `batch create` 可以逐份接收目录、ZIP，以及该作业允许的单文档。

`batch run --offline` 保留材料索引和确定性测试。配置材料评阅的准则等待人工补分。使用 `--replay FILE.json` 可在隔离工作区回放录制响应。导出默认为草稿，带确认状态和未评项。使用 `--purpose official` 时，所选提交均须经教师确认。已确认但仍待评的提交保留暂计分，正式分字段为空。已确认的提交可以通过 `review return` 退回后重评。个人调整保留组分记录。

## 自建作业

Web 中打开「作业库」，创建作业并编辑任务书、交付物和评分准则。可添加测试用例、上传教师资产、导入任务书正文、用样例试评。发布后在作业页创建收件批次，再进入批次上传和批改。发布的新版本可用于下一批收件，也可沿用旧批次的有效提交重评。原版本及原成绩可独立查询。

CLI 使用同一套作业包格式。下面以文档题为例，`task create` 返回的 `task_id` 和 `task publish` 返回的 `id` 分别用于发布和建批次。

```bash
demo_dir=$(mktemp -d /tmp/grader-demo.XXXXXX)
uv run grader task init --template materials "$demo_dir/report-task"
# 编辑 report-task/task.yaml 的 instructions、材料与量表
uv run grader task validate "$demo_dir/report-task"
uv run grader task preview "$demo_dir/report-task" --sample /path/to/合成样例.md --offline
uv run grader --workspace "$demo_dir/state" task create --title 实验报告
uv run grader --workspace "$demo_dir/state" task publish "$demo_dir/report-task" --task <task_id>
uv run grader --workspace "$demo_dir/state" batch create --assignment <version_id> /path/to/学生报告.docx
uv run grader --workspace "$demo_dir/state" batch run <batch_id>
```

自定义档位分值、编程用例和待评分规则见[自建作业与评分标准实施方案](./自建作业与评分标准实施方案.md)。CLI 中 `grader review criterion` 按准则补分，使用提交详情的 `result_revision`。原四文件配置仍可使用 `grader assignment validate/freeze`。

## Web 管理端

```bash
cd web && npm install && npm run build && cd ..
uv run grader serve                      # 默认 127.0.0.1:8000
uv run grader --workspace PATH serve --port 8765
```

`serve` 只接受本机地址，用账号密码登录：在 `.env` 中设置 `ADMIN` 与 `PASSWORD`，缺失时拒绝启动。登录成功后换取 12 小时有效的会话令牌（只存在服务进程内存和浏览器 sessionStorage），其余 `/api/v1` 请求须带 `Authorization: Bearer`；5 分钟内连续 5 次密码错误后暂停登录。登录账号同时是写入审计的操作者。`--config` 指定校验与冻结所用的配置目录（默认 `configs/course`），`--web` 指定前端构建产物目录（默认 `web/dist`，不存在时只提供 API）。

作业库按已发布版本和批次管理教师自己的题目。批次页支持上传、重评、成绩表、排名和导出；准则、分母、班级实际人数和批改阶段来自当前版本。总览切到单个批次可查看该班均分和用例矩阵。提交详情可以打开引文、修改材料角色或选择 C 程序入口，然后重新批改。程序题、文档题和纯人工量表会显示适用的步骤。

同一人多次提交时，在上传时填入一致的学号或组号，再在提交列表选择用于出分的修订。原始身份信息仅供教师查看。发给模型的材料使用匿名编号。随时可导出草稿，正式导出要求教师确认所选成绩。服务重启保留所有批次；重启后正在运行的任务可重新发起，已完成的阶段可复用。

已有工作区可按下列顺序迁移。先停写并一致备份 SQLite 与整个工作区，在备份的副本上演练并检查历史成绩、证据和导出，然后再切换正式工作区。

```bash
uv run grader --workspace /path/to/workspace-copy migrate tasks --dry-run
uv run grader --workspace /path/to/workspace-copy migrate tasks --apply
uv run grader --workspace /path/to/workspace-copy migrate tasks --verify
```

多批次共享的旧提交在迁移后各自拥有独立记录，保留源提交关系和原冻结版本。旧 CLI 或客户端只在目标唯一时可继续使用旧 Web 上传入口。工作区为空时，服务仍会尝试启用 `--config` 指向的原课程配置。

前端开发：`uv run grader --workspace workspace/web-demo serve --port 8765` 后在 `web/` 下 `npm run dev`（`/api` 代理到 8765，可用 `GRADER_API` 改）。`uv run python scripts/seed_web_demo.py` 重建演示工作区：两份真实样例回放录制的适配计划且文档项保持未决，合成变体使用明确标注的夹具审查结论，全程不调用 LLM，其中的分数都不是真实成绩。前端不加载任何外部资源，字体随包分发。

界面文案面向教师，不出现内部术语，也不显示 Rubric 草稿、合成测试资产这两项状态；它们仍保留在配置、API 响应和导出的 `rubric_draft` 列中。“系统状态”页显示的模型名是前端固定的展示名（`web/src/lib/format.ts` 的 `MODEL_DISPLAY_NAME`），不是 `.env` 中实际调用的模型。

## 已确认的开发口径

- 无正式教师资产，`configs/course/teacher_assets/` 是本项目生成的合成开发资产，不能冒充教师金标准。参考文本模型仅用于已知格式的兼容冒烟；学生格式不兼容应转适配复核。
- 五大类权重为 25/25/20/20/10；子项按需求说明书草稿，档位为 1/.75/.4/0，概率容差 `1e-6`，配置带 `draft: true`。
- 非法行可以拒绝整文件，或跳过并明确报告；不得用于训练或评价。教师数据与提交物理隔离、只读挂载。
- 只有完成合法输入正向校准的能力才能判断学生 PASS/FAIL。适配失败为 REVIEW；构建失败后仍审查文档；任一子项未决则总分为 `null`。
- 缺少独立训练不会扣基础分；选做只单独记录。答辩和个人表现由教师填写。LLM 轨迹形成的 FAIL 强制人工复核。
- 扣分需要证据；LLM 引文须匹配指定材料和行号。“未实现”还需相关材料覆盖证明。学生日志的强度最多为 `asserted`。

Web 在同一收件批次内统计已生成评分的有效提交，包括仍待评阅的提交。
总分未确定时使用已评部分的暂计总分，并显示实际统计份数及暂计份数；尚无评分结果的作业不计入。
教师覆分优先于自动建议分，未评项目保留待评阅状态，暂计平均分不代表最终成绩。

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

当前实现串行推进批次。Docker 后端、PTY 重复输出模式检测、复杂构建的多轮分组策略、学生辅助 bug 程序独立复跑、教师名册导入与核对均为后续工作；Web 管理端尚无多教师权限、扫描件 OCR 和自动恢复后台队列；未声称完成设计方案的全部里程碑。实际部署还需补齐 cgroup 配额与保留期限配置。
