# 附录A：个人AI对话记录

## 记录1：需求与方案

| 记录要素 | 学生填写 |
|---|---|
| 使用的大模型及日期 | GPT-6，修订版本未公开；2026年10月10日。 |
| 具体任务与个人目标 | 明确作业要求，先评估实施方案，再完成全部必做、自主训练、指标评价和阈值比较。 |
| 原始提示词与约束 | “帮我完成，先评估计划，不要开始实际代码执行”；后续选择“全部必做＋自主训练、指标评价和阈值比较”。完整原始消息见下文。 |
| 模型回答关键内容 | 沿用教师C语言骨架，规划CSV校验、归一化与预测、模型保存加载、自主训练与评价、阈值比较、错误诊断及报告交付。 |
| 学生处理与验证 | 我明确完成范围，并在评估计划后回复“确认”授权实施。输入数据与结果限于教学用途。 |
| 可核查证据 | AI对话记录.md。 |

### 1.1 原始对话与AI方案

会话开始时间：2026年10月10日 17:13:17（Asia/Shanghai）。

**对话1：学生原始消息**

> 帮我完成，先评估计划，不要开始实际代码执行

**对话2：AI回答（过程说明）**

> 模型名称: GPT-6（修订版本及更新日期未公开）
>
> 我先查看作业要求和现有文件，评估完成范围、实现步骤与验收方式；这一步只读取材料，不运行代码或修改文件。

**对话3：AI回答（过程说明）**

> 模型名称: GPT-6（修订版本及更新日期未公开）
>
> 目录里有任务书、实验报告模板和实验资源压缩包。我会使用 documents 技能读取两份 Word 文档，并核对压缩包中的数据和示例，确定必做内容及可选加分项。

**对话4：AI回答**

> 你希望这份作业做到哪个范围？我会据此调整计划，本轮仍只做评估。
> - 全部必做＋两个错误诊断案例（推荐）
> - 全部必做＋自主训练、指标评价和阈值比较

**对话5：学生原始消息**

> 对应问题：你希望这份作业做到哪个范围？我会据此调整计划，本轮仍只做评估。
>
> 学生回答：全部必做＋自主训练、指标评价和阈值比较

**对话6：AI回答（过程说明）**

> 模型名称: GPT-6（修订版本及更新日期未公开）
>
> 按你选的完整范围规划：全部必做，加自主训练、指标评价和阈值比较。
>
> 目前发现，教师骨架缺少模型保存、无标签 CSV 预测和训练实现，不能只补现有 TODO 就算完成。另一个重点是测试证据和 AI 错误诊断，两项合计占 40 分，需要和程序一起规划。

**对话7：AI回答**

> 模型名称: GPT-6（修订版本及更新日期未公开）
>
> **可以完成。建议沿用教师提供的 C 语言骨架，完成全部必做、自主训练、指标评价和阈值比较，并同步保留测试与报告证据。** 本轮仅做了只读核对，未解压、修改文件、编译或运行项目。
>
> 依据 （引用文件：高级语言程序设计_小型恶意代码识别器_综合实践作业任务书.docx），这份作业不仅检查程序功能，还要求错误修复证据、真实测试结果，以及每位成员至少三组 AI 交互记录。
>
> 现有材料足够开展，但有几个需要补齐的地方：
>
> - 教师骨架只有结构体、菜单和未实现函数，缺少训练、模型保存、无标签数据读取及完整评价功能。
> - 数据已提供：训练集 160 条、测试集 60 条、无标签预测数据 20 条、最小验证数据 8 条。
> - 本机已找到 GCC，尚未验证其编译能力；可以直接使用 GCC，计划无需安装新依赖。
> - 报告模板与资源包的测试编号不同，需要建立对应关系，避免证据引用错位。
>
> 建议按以下顺序实施：
>
> | 阶段 | 计划内容 | 验收标准 |
> |---|---|---|
> | 1. 需求与设计 | 明确输入输出、数据约束、模块接口；沿用现有结构体，增加是否含标签的标记；绘制流程图 | 每项作业要求都有对应模块和证据 |
> | 2. CSV 与校验 | 支持带标签、无标签两种格式；检查表头、字段数、数值、范围及 512 条容量限制；错误提示包含行号和字段 | 教师提供的全部异常与边界用例符合预期 |
> | 3. 预测与模型文件 | 实现 Min-Max 归一化、稳定的 Sigmoid、批量预测；兼容 `TEACHMODEL_V1`，保存权重、偏置和归一化参数 | 8 条参考预测与对照文件一致；重启加载后的概率差不超过约定容差 |
> | 4. 自主训练与评价 | 用 C 实现全批量梯度下降；记录训练参数和损失；与教师参考模型比较 | 在独立测试集上输出 Accuracy、Precision、Recall 和 TP/TN/FP/FN |
> | 5. 阈值与错误诊断 | 比较预先设定的 0.3、0.5、0.7 阈值；建议完成 A、B 两个错误案例的复现、修复和回归 | 展示误报、漏报变化，并保存修正前后证据 |
> | 6. 报告与交付 | 整理源码、编译说明、模型、测试日志、截图、流程图和 AI 记录；填写报告技术部分 | 材料完整，报告中的结果能够追溯到实际运行 |
>
> 实现上保持初学者能解释的复杂度：**以一个 C 源文件分函数组织，使用标准库，不引入机器学习框架。** 自主训练先采用固定初值和明确的训练参数，跑通后根据训练损失判断是否需要调整。
>
> 几个关键约束会直接写进实现和验收：
>
> - 归一化参数只从训练集计算，预测和测试沿用同一组参数；测试值超出训练范围时不强行截断。
> - 主评价阈值固定为 0.5，其余阈值用于比较误报与漏报，不根据测试集反复调参。
> - 保留空字段和空数据行检查，拒绝 `NaN`、无穷大及非法标签；T17 合法边界、T20 数字前空格应接受。
> - 错误案例如实标明为教师提供的故意错误示例；预测指标只说明教学数据上的表现。
>
> 报告按 （引用文件：暨南大学网络空间安全学院_小型恶意代码识别器_实验报告模板.docx） 填写。测试数据、截图和结果在实际运行后生成；成员信息、真实分工、个人经历及签名需要你补充或核实，不能代为编造。
>
> **你确认计划后，我再开始实施。** 这一暂停来自你明确要求“先评估计划，不要开始实际代码执行”；个人或小组信息可以在报告阶段补齐。

## 记录2：代码实现与理解

| 记录要素 | 学生填写 |
|---|---|
| 使用的大模型及日期 | GPT-6，修订版本未公开；2026年10月10日。 |
| 具体任务与个人目标 | 按照确认的方案完成C语言主程序，并了解核心数据结构、函数输入输出和模型处理流程。 |
| 原始提示词与约束 | 原始回复为“确认”，承接记录1已评估的实施计划。后续另询问四个核心结构体的主要定义，原文见下文。 |
| 模型回答关键内容 | 补全CSV读取与校验、Min-Max归一化、稳定Sigmoid预测、模型保存加载、全批量梯度下降训练和分类指标评价。 |
| 学生处理与验证 | 我确认实施范围、提供个人信息，并询问核心结构体和函数输入输出，要求说明简明。源码补全、编译和自动测试由AI执行；本人独立编写或检查代码的范围尚未作出具体陈述。 |
| 可核查证据 | AI对话记录.md。 |

“这个菜单能不能改成中文的”属于后续菜单调整，不作为本组主体实现的原始提示词。本组原始实施授权保留为“确认”。

### 2.1 原始实施授权与AI回复

会话开始时间：2026年10月10日 17:18:11（Asia/Shanghai）。

**对话1：学生原始消息**

> 确认

**对话2：AI回答（过程说明）**

> 模型名称: GPT-6（修订版本及更新日期未公开）
>
> 开始实施。我会按已确认的计划完成 C 程序和测试，再用实际运行结果填写报告；个人信息、分工和签名先保留待填写位置。

**对话3：AI回答（过程说明）**

> 模型名称: GPT-6（修订版本及更新日期未公开）
>
> GCC 已验证可用，开始补全数据处理、预测和训练模块。测试会特别检查空字段、`NaN`、容量越界，以及保存后重新加载的一致性。
>
> 报告的内置渲染器缺少 LibreOffice。我会继续完成程序，并检查能否使用本机已有的 Word 导出和核对报告；流程图使用 svg-tech-diagram 技能生成。

**对话4：AI回答**

> 报告按个人提交还是小组提交？请一并提供需要填入的姓名、学号、班级、学年学期、教师和小组成员信息；暂时没有的信息我会保留待填写位置。

**对话5：学生原始消息**

> 对应问题：报告按个人提交还是小组提交？请一并提供需要填入的姓名、学号、班级、学年学期、教师和小组成员信息；暂时没有的信息我会保留待填写位置。
>
> 学生回答：个人  陈宏毅 2025101847 2025级网络空间安全101班 2026-2027学年 第1学期 冯丙文

**对话6：AI回答（过程说明）**

> 模型名称: GPT-6（修订版本及更新日期未公开）
>
> 第一轮模块测试 70 项全部通过，覆盖了教师的 20 个验收场景、参考预测、归一化边界和模型重载。自主训练模型目前在 60 条独立测试数据上的准确率为 66.67%；这个结果会如实写入报告。
>
> 报告按个人版填写：陈宏毅，2025101847，2025级网络空间安全101班，2026—2027 学年第 1 学期，指导教师冯丙文。本机 Word 已成功导出模板，可以继续做报告排版检查。

**对话7：AI回答（过程说明）**

> 模型名称: GPT-6（修订版本及更新日期未公开）
>
> 两个错误案例都已复现并修复：比例字段索引修正后能正确拒绝异常值；补存归一化参数后，同一样本重载前后的预测差为 0，新进程加载也已核验。
>
> 默认阈值 0.5 下，教师参考模型准确率为 68.33%，自主训练模型为 66.67%。阈值比较显示，提高阈值会减少误报，同时增加漏报。现在正在整理实际输出、代码说明和个人版报告。

**对话8：AI回答（过程说明）**

> 模型名称: GPT-6（修订版本及更新日期未公开）
>
> 程序、进阶实验和两组诊断证据已完成，你提供的个人信息也已填入报告。正在逐页检查 Word 排版，调整跨页表格和少量孤立内容。
>
> 个人自评、独立复现经历和签名保留给你确认；AI 会话记录已注明实际来源，没有代写不存在的提问或操作。

**对话9：AI回答（过程说明）**

> 模型名称: GPT-6（修订版本及更新日期未公开）
>
> 个人报告已整理为 12 页，验收记录为 4 页，正在做最后的逐页检查。源码、模型、测试数据、运行日志、流程图和可执行程序均已备齐，随后会打包交付；原始任务书和模板保持不变。

**对话10：AI回答**

> 模型名称: GPT-6（修订版本及更新日期未公开）
>
> 程序及技术材料已完成：**70 项模块检查、8 组进程核验全部通过**，两个错误案例均已修复。
>
> [完整作业包](C:/Users/Sunny/下载/实验课作业/陈宏毅_实验课作业完成版.zip)包含源码、可执行程序、模型、数据、日志和报告。
>
> （引用文件：陈宏毅_实验报告.docx）
>
> （引用文件：测试与验收记录.docx）
>
> 已填入你的个人信息并逐页检查排版。提交前还需本人补齐独立复现记录、个人反思、自评和签名。

### 2.2 后续代码理解对话

会话开始时间：2026年10月10日 18:50:21（Asia/Shanghai）。

**对话1：学生原始消息**

> 单独返回以下内容给我：【粘贴Sample、Dataset、Model、FeatureScaler的主要定义；简述字段与函数输入输出（无需贴全部源码）。】

**对话2：AI回答**

> 模型名称: GPT-6（修订版本及更新日期未公开）
>
> ```c
> #define FEATURE_COUNT 5
> #define MAX_SAMPLES 512
>
> typedef struct {
>     double features[FEATURE_COUNT];
>     int label;
> } Sample;
>
> typedef struct {
>     Sample samples[MAX_SAMPLES];
>     int count;
>     int has_labels;
> } Dataset;
>
> typedef struct {
>     double weights[FEATURE_COUNT];
>     double bias;
>     int trained;
> } Model;
>
> typedef struct {
>     double minv[FEATURE_COUNT];
>     double maxv[FEATURE_COUNT];
> } FeatureScaler;
> ```
>
> `Sample` 保存单条样本。`features[0]` 至 `features[4]` 依次对应文件大小、字符串数量、信息熵、0x00 字节比例和 0xFF 字节比例。`label` 为教学类别标签：0 表示良性，1 表示可疑；无标签预测样本设为 −1，不参与训练或评价。
>
> `Dataset` 保存整个数据集。`samples` 最多容纳 512 条样本，`count` 表示有效样本数量，`has_labels` 标记是否包含标签，用于区分训练、评价与无标签预测数据。
>
> `Model` 保存逻辑回归模型。`weights` 是五个特征对应的权重，`bias` 是偏置，`trained` 标记模型是否已成功训练或加载；模型不可用时禁止预测。
>
> `FeatureScaler` 保存训练集各特征的最小值和最大值，用于 Min-Max 归一化。预测时沿用同一组参数，并随模型一起保存和加载。某维最小值等于最大值时，该维归一化结果为 0。
>
> 主要函数的输入输出如下：
>
> | 函数 | 输入 | 输出及作用 |
> |---|---|---|
> | `load_dataset` | CSV 文件路径、数据集指针 | 读取并校验样本，填充 `Dataset`；失败时清空本次数据集 |
> | `validate_dataset` | 数据集指针 | 检查样本数量、字段范围和标签是否合法 |
> | `fit_scaler` | 带标签训练集、归一化参数指针 | 计算五维特征的最小值和最大值 |
> | `scale_features` | 归一化参数、原始特征数组、输出数组 | 将原始特征转换为归一化特征 |
> | `train_model` | 训练集、模型指针、归一化参数指针 | 拟合归一化参数，并通过梯度下降学习权重和偏置 |
> | `predict_probability` | 模型、归一化参数、原始特征数组 | 返回范围为 `[0,1]` 的预测概率；失败返回 −1 |
> | `predict_dataset` | 数据集、模型、归一化参数、分类阈值 | 输出每条样本的预测概率和教学类别 |
> | `evaluate_model` | 带标签测试集、模型、归一化参数、阈值、指标指针 | 统计混淆矩阵，并输出准确率、精确率和召回率 |
> | `save_model` | 文件路径、模型、归一化参数 | 将权重、偏置及五维归一化参数保存到文件 |
> | `load_model` | 文件路径、模型指针、归一化参数指针 | 校验模型文件，恢复完整模型及归一化参数 |
>
> 除 `predict_probability` 外，上述函数均以返回值 **0 表示成功、1 表示失败**。

会话开始时间：2026年10月10日 18:51:41（Asia/Shanghai）。

**对话1：学生原始消息**

> 太长了，简要说明即可

**对话2：AI回答**

> 模型名称: GPT-6（修订版本及更新日期未公开）
>
> - **Sample**：单个样本，`features[5]` 保存五项特征，`label` 保存类别。
> - **Dataset**：样本集合，`samples` 保存样本，`count` 表示数量，`has_labels` 表示是否含标签。
> - **Model**：分类模型，`weights[5]` 和 `bias` 保存参数，`trained` 表示模型是否可用。
> - **FeatureScaler**：归一化参数，`minv[5]` 和 `maxv[5]` 保存训练集各特征的最小值、最大值。
>
> 主要函数：加载函数将 CSV 转为 Dataset；训练函数输入 Dataset，输出 Model 和 FeatureScaler；预测函数输入特征、模型及归一化参数，输出概率；评价函数输入带标签数据，输出分类指标；保存和加载函数负责读写模型参数及归一化参数。

### 2.3 核心代码摘录与实现核对

以下为整理时提交版本 `recognizer.c` 的主要结构体定义，省略其他源码。菜单中文化属于后续修订，四个结构体及分类功能沿用主体实现。

```c
#define FEATURE_COUNT 5
#define MAX_SAMPLES 512
typedef struct { double features[FEATURE_COUNT]; int label; } Sample;
typedef struct {
    Sample samples[MAX_SAMPLES];
    int count;
    int has_labels; /* 无标签数据可预测，不能训练或计算分类指标。 */
} Dataset;
typedef struct {
    double minv[FEATURE_COUNT];
    double maxv[FEATURE_COUNT];
} FeatureScaler;
typedef struct {
    double weights[FEATURE_COUNT];
    double bias;
    int trained;
} Model;
```

`Sample.features` 按文件大小、字符串数、熵、00字节比例、FF字节比例保存五项特征；`label` 保存类别，无标签预测数据内部记为-1。`Dataset` 保存最多512条样本、实际数量及标签标记。`Model` 保存五个权重、偏置和可用状态。`FeatureScaler` 保存训练集各特征的最小值和最大值，预测时使用同一组参数。

| 函数 | 主要输入 | 主要输出 |
|---|---|---|
| load_dataset | CSV路径 | 校验后的Dataset或错误信息 |
| fit_scaler | 带标签的训练Dataset | 每个特征的最小值、最大值 |
| scale_features | 原始特征及FeatureScaler | 五维归一化特征 |
| train_model | 训练Dataset | Model、FeatureScaler及训练损失日志 |
| predict_probability | Model、FeatureScaler及单个样本特征 | 可疑概率；失败返回-1 |
| evaluate_model | 带标签测试数据、模型、归一化参数及阈值 | TP、TN、FP、FN、准确率、精确率及召回率 |
| save_model / load_model | 文件路径及模型、归一化参数 | 保存文件或恢复参数，并返回操作状态 |

AI实际使用的编译命令：

```powershell
gcc -std=c11 -O2 -Wall -Wextra -Werror -pedantic recognizer.c -lm -o build/recognizer.exe
gcc -std=c11 -O2 -Wall -Wextra -Werror -pedantic tests/test_recognizer.c -lm -o build/test_recognizer.exe
```

主体训练参数：160条训练数据、全零初值、学习率0.1、5000次全批量更新。60条独立测试数据不参与训练或归一化参数拟合，默认阈值0.5；0.3和0.7用于比较误报、漏报。

当前源码SHA256：`b17b4ca4afd67beac6c049270e6d5c8a732f1b86060d850706ba16b3f5ad312b`。首次主体版本源码SHA256：`9b330fd84257b4f076d5fe9ae680fcd4de6e13fda6fc70e39062c2fc8667d1b6`。下文训练和评价结果来自首次完成版本；中文菜单版本已重新通过70项模块检查，命令行预测结果与此前输出逐字符一致。

**主体训练真实日志**

来源：`results/training.stdout.txt`，由 AI 工具运行生成。

```text
DATASET count=160 has_labels=1 benign=90 suspicious=70
TRAIN count=160 steps=5000 learning_rate=0.100 initial_weights=0
LOSS step=0 value=0.693147180560
LOSS step=1000 value=0.591618504275
LOSS step=2000 value=0.567882596416
LOSS step=3000 value=0.559502441630
LOSS step=4000 value=0.555977946684
LOSS step=5000 value=0.554354486981
TRAIN complete
MODEL saved=models/trained_model.txt
```

**8条参考样本真实预测结果**

来源：`results/reference_sample.stdout.txt`，由 AI 工具运行生成。

```text
index,true_label,probability,pred_label
1,0,0.074281255378700825,0
2,0,0.13497504091789092,0
3,0,0.33199283088985093,0
4,1,0.7005168970401201,1
5,1,0.78624524738780988,1
6,1,0.60814213689720042,1
7,0,0.17235316121723895,0
8,1,0.82806144962889361,1
```

**独立测试集的实际评价结果（AI执行）**

以下数据取自`results/summary.json`，测试集均为60条教学合成数据，不能据此判断真实恶意程序检测能力。

| 模型 | 阈值 | TP | TN | FP | FN | Accuracy | Precision | Recall |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 教师参考模型 | 0.3 | 20 | 19 | 18 | 3 | 65.00% | 52.63% | 86.96% |
| 教师参考模型 | 0.5 | 12 | 29 | 8 | 11 | 68.33% | 60.00% | 52.17% |
| 教师参考模型 | 0.7 | 4 | 36 | 1 | 19 | 66.67% | 80.00% | 17.39% |
| 自主训练模型 | 0.3 | 17 | 20 | 17 | 6 | 61.67% | 50.00% | 73.91% |
| 自主训练模型 | 0.5 | 12 | 28 | 9 | 11 | 66.67% | 57.14% | 52.17% |
| 自主训练模型 | 0.7 | 6 | 35 | 2 | 17 | 68.33% | 75.00% | 26.09% |

## 记录3：调试与测试验证

| 记录要素 | 学生填写 |
|---|---|
| 使用的大模型及日期 | GPT-6，修订版本未公开；2026年10月10日。 |
| 具体任务与个人目标 | 排查读取CSV时无法打开文件的问题，完成数据读取和分类预测的个人复现。 |
| 原始提示词与约束 | 原始报错全文见下文；实际输入路径为data/sample.csv，不改写成成功日志。 |
| 模型回答关键内容 | 确认文件存在，提出工作目录可能不正确；建议先进入项目根目录再启动程序，使用相对路径读取CSV。 |
| 学生处理与验证 | 我实际输入文件路径并反馈了报错。调整启动目录后的成功结果待本人复现并补充；下文补充实验和自动测试由AI执行。 |
| 可核查证据 | AI对话记录.md。 |

### 3.1 学生原始报错与AI答复

会话开始时间：2026年10月10日 19:50:32（Asia/Shanghai）。

**对话1：学生原始消息**

> 请输入文件路径：data/sample.csv
> ERROR row=0 field=data/sample.csv: cannot open CSV file

**对话2：AI回答（过程说明）**

> 模型名称: GPT-6（修订版本及更新日期未公开）
>
> 这个报错通常是程序启动时的目录不对。我先确认文件位置，再给你可直接输入的路径。

**对话3：AI回答**

> 模型名称: GPT-6（修订版本及更新日期未公开）
>
> 文件存在，通常是**启动目录不对**：`data/sample.csv` 是相对路径。
>
> 先输入 `0` 退出程序，然后在 PowerShell 执行：
>
> ```powershell
> cd 'C:\Users\Sunny\下载\实验课作业\小型恶意代码识别器_完成版'
> .\build\recognizer.exe
> ```
>
> 再依次输入，每行按回车：
>
> ```text
> 1
> data/sample.csv
> ```
>
> 成功后会显示“CSV 读取成功。”和 `DATASET count=8`，此时即可截图。

### 3.2 路径问题的补充验证（AI执行）

整理本记录时，AI确认项目中的`data/sample.csv`存在，文件大小275字节，并使用同一份可执行程序、同样的菜单输入测试了两个工作目录。该实验验证相对路径受启动目录影响；学生报错时的实际工作目录没有被记录，因此不把这一推断写成已确认的个人根因。

两个测试均依次输入：

```text
1
data/sample.csv
0
```

从`build`目录启动时，程序按该目录查找`data/sample.csv`，出现如下实际错误：

工作目录：`C:\Users\Sunny\下载\实验课作业\小型恶意代码识别器_完成版\build`。

```text
ERROR row=0 field=data/sample.csv: cannot open CSV file
```

从项目根目录启动时，实际输出如下；这是AI工具环境验证，不作为学生已成功复现的声明：

工作目录：`C:\Users\Sunny\下载\实验课作业\小型恶意代码识别器_完成版`。

```text
教学用途：仅处理合成 CSV 静态特征，不用于真实安全判断。
标签 0 = 正常教学样本；标签 1 = 可疑教学样本。

========== 小型恶意代码识别器 ==========
1 读取 CSV       | 2 校验并显示摘要 | 3 加载模型
4 训练模型       | 5 批量分类预测   | 6 评价模型
7 保存模型       | 8 设置分类阈值   | 9 使用说明
0 退出程序
请选择菜单编号：请输入文件路径：CSV 读取成功。
DATASET count=8 has_labels=1 benign=4 suspicious=4

========== 小型恶意代码识别器 ==========
1 读取 CSV       | 2 校验并显示摘要 | 3 加载模型
4 训练模型       | 5 批量分类预测   | 6 评价模型
7 保存模型       | 8 设置分类阈值   | 9 使用说明
0 退出程序
请选择菜单编号：
```

交互菜单在读取失败后继续运行，用户选择0退出，因此两次进程退出码均为0；读取是否成功应根据错误或成功提示判断，不能只看退出码。

### 3.3 自动测试证据（AI执行）

菜单中文化后重新编译并运行已有模块测试，70项通过、0项失败。测试涵盖异常CSV、合法边界、参考预测、模型保存重载、常量特征、归一化范围、无标签数据、训练和独立测试评价。以下嵌入实际日志，核查本记录时无需另外打开日志文件。

**70项模块检查标准输出**

来源：`results/chinese_menu.module_tests.stdout.txt`，由 AI 工具运行生成。

```text
PASS T01 T01_does_not_exist.csv expected=reject
PASS failed_CSV_has_no_partial_data
PASS T02 T02_empty.csv expected=reject
PASS failed_CSV_has_no_partial_data
PASS T03 T03_invalid_label.csv expected=reject
PASS failed_CSV_has_no_partial_data
PASS T04 T04_byte00_over1.csv expected=reject
PASS failed_CSV_has_no_partial_data
PASS T05 T05_byteff_negative.csv expected=reject
PASS failed_CSV_has_no_partial_data
PASS T06 T06_nonnumeric.csv expected=reject
PASS failed_CSV_has_no_partial_data
PASS T07 T07_missing_column.csv expected=reject
PASS failed_CSV_has_no_partial_data
PASS T08 T08_negative_size.csv expected=reject
PASS failed_CSV_has_no_partial_data
PASS T09 T09_exceeds_capacity.csv expected=reject
PASS failed_CSV_has_no_partial_data
PASS T10 T10_bad_model.txt expected=reject
PASS failed_model_is_unavailable
PASS T11 T11_nonfinite.csv expected=reject
PASS failed_CSV_has_no_partial_data
PASS T12 T12_entropy_over8.csv expected=reject
PASS failed_CSV_has_no_partial_data
PASS T13 T13_extra_column.csv expected=reject
PASS failed_CSV_has_no_partial_data
PASS T14 T14_fractional_string_count.csv expected=reject
PASS failed_CSV_has_no_partial_data
PASS T15 T15_missing_field.csv expected=reject
PASS failed_CSV_has_no_partial_data
PASS T16 T16_invalid_header.csv expected=reject
PASS failed_CSV_has_no_partial_data
PASS T17 T17_valid_edge.csv expected=accept
PASS T18 T18_non_integer_label.csv expected=reject
PASS failed_CSV_has_no_partial_data
PASS T19 T19_blank_line.csv expected=reject
PASS failed_CSV_has_no_partial_data
PASS T20 T20_extra_whitespace.csv expected=accept
PASS sample_has_8_labeled_rows
DATASET count=8 has_labels=1 benign=4 suspicious=4
PASS reject_prediction_before_model_available
PASS reject_saving_unavailable_model
PASS load_reference_model
REFERENCE max_probability_error=4.0120129440879282e-11 tolerance=1e-9
PASS all_8_reference_probabilities_and_labels_match
PASS save_load_reference_model
ROUNDTRIP max_probability_delta=0 tolerance=1e-12
PASS reference_roundtrip_prediction_consistency
PASS all_weights_bias_scaler_roundtrip_exactly
PASS do_not_clamp_above_training_range
PASS do_not_clamp_below_training_range
PASS constant_feature_maps_to_zero
PASS sigmoid_extreme_values_are_finite
PASS reject_garbage_infinity_overflow_empty_token
PASS accept_surrounding_numeric_whitespace
PASS reject_header_only_dataset
PASS reject_negative_label
PASS reject_nonfinite_model_and_clear_previous_model
PASS reject_reversed_scaler_range
PASS load_20_unlabeled_prediction_rows
PASS reject_training_without_labels
PASS reload_reference_model
PASS reject_evaluation_without_labels
index,true_label,probability,pred_label
1,NA,0.21706232346180665,0
2,NA,0.57672885354555892,1
3,NA,0.30149013093747401,0
4,NA,0.89772272076154136,1
5,NA,0.44014039623365647,0
6,NA,0.29890550680037742,0
7,NA,0.4778282161250621,0
8,NA,0.42482549349289128,0
9,NA,0.72569766450519446,1
10,NA,0.48996860391826691,0
11,NA,0.66756048458888295,1
12,NA,0.2469347931090401,0
13,NA,0.13278636726568266,0
14,NA,0.35124128541930555,0
15,NA,0.36632197466745708,0
16,NA,0.30998016933254707,0
17,NA,0.63191303669225074,1
18,NA,0.25586786269525985,0
19,NA,0.15124638830945575,0
20,NA,0.37975735893629758,0
PASS predict_unlabeled_dataset
PASS training_dataset_count
PASS test_dataset_count
TRAIN count=160 steps=5000 learning_rate=0.100 initial_weights=0
LOSS step=0 value=0.693147180560
LOSS step=1000 value=0.591618504275
LOSS step=2000 value=0.567882596416
LOSS step=3000 value=0.559502441630
LOSS step=4000 value=0.555977946684
LOSS step=5000 value=0.554354486981
TRAIN complete
PASS full_batch_training_completes
PASS training_preserves_raw_features
METRICS threshold=0.50 count=60 TP=12 TN=28 FP=9 FN=11 accuracy=0.6666666667 precision=0.5714285714 recall=0.5217391304
PASS held_out_test_metrics_account_for_all_60_rows
PASS evaluation_does_not_refit_scaler
PASS trained_model_roundtrip
TRAINED_ROUNDTRIP max_probability_delta=0
PASS trained_model_all_60_roundtrip_predictions_match
TRAIN count=2 steps=5000 learning_rate=0.100 initial_weights=0
LOSS step=0 value=0.693147180560
LOSS step=1000 value=0.053857626581
LOSS step=2000 value=0.026440231055
LOSS step=3000 value=0.017425468197
LOSS step=4000 value=0.012973332143
LOSS step=5000 value=0.010325798952
TRAIN complete
PASS training_learns_known_two_point_problem_with_constant_features
TEST_SUMMARY passed=70 failed=0
```

标准错误中的报错对应测试刻意构造的非法输入，属于预期结果；最终检查统计为`TEST_SUMMARY passed=70 failed=0`。

**异常输入校验的标准错误**

来源：`results/chinese_menu.module_tests.stderr.txt`，由 AI 工具运行生成。

```text
ERROR row=0 field=data/invalid/T01_does_not_exist.csv: cannot open CSV file
ERROR row=0 field=dataset: empty dataset
ERROR row=2 field=label: label must be numeric 0 or 1
ERROR row=2 field=byte_00_ratio: must be in [0,1]
ERROR row=2 field=byte_ff_ratio: must be in [0,1]
ERROR row=2 field=entropy: missing, invalid or non-finite number
ERROR row=2 field=CSV: wrong column count or blank data line
ERROR row=2 field=file_size: must be non-negative
ERROR row=514 field=dataset: capacity exceeded (MAX_SAMPLES=512)
ERROR row=0 field=data/invalid/T10_bad_model.txt: invalid or incomplete model
ERROR row=2 field=entropy: missing, invalid or non-finite number
ERROR row=2 field=entropy: must be in [0,8]
ERROR row=2 field=CSV: wrong column count or blank data line
ERROR row=2 field=string_count: must be a non-negative integer
ERROR row=2 field=byte_00_ratio: missing, invalid or non-finite number
ERROR row=1 field=header: invalid header name or order
ERROR row=2 field=label: label must be numeric 0 or 1
ERROR row=3 field=CSV: wrong column count or blank data line
ERROR row=0 field=model: model unavailable or invalid
ERROR row=0 field=dataset: empty dataset
ERROR row=2 field=label: label must be numeric 0 or 1
ERROR row=0 field=results/nonfinite_model.txt: invalid or incomplete model
ERROR row=0 field=results/reversed_scaler.txt: invalid or incomplete model
ERROR row=0 field=scaler: labeled training data required
ERROR row=0 field=dataset: evaluation requires labels
```

**首次主体实现的其他验证结果（AI执行）**

- 8组进程场景核验通过，包含菜单、新进程加载和错误命令行输入。
- 8条参考样本最大概率误差为4.012012944087928e-11，小于1e-9容差。
- 模型保存重载前后的预测概率差为0。
- 教师提供的两个故意错误案例均完成复现和修正，来源明确为教学示例。

两个教学错误的实际运行输出：

`bug_case_A`：

```text
buggy_result=0; correct_result=3 (invalid byte_ff_ratio)
Task: inspect features[3]/[4], fix the check, rerun tests.
```

`bug_case_A_fixed`：

```text
fixed_invalid_result=3; expected=3
fixed_valid_result=0; expected=0
```

`bug_case_B`：

```text
prediction_before=0.6456563062
prediction_after=1.0000000000
Task: save + restore training scaler along with weights and bias.
```

`bug_case_B_fixed`：

```text
prediction_before=0.6456563062
prediction_after=0.6456563062
absolute_delta=0
```

## 个人贡献与待补充的个人验证

本次会话能够确认的个人操作：提出先评估的要求；确定全部必做和扩展范围；回复“确认”；提供个人信息；询问核心结构体及函数输入输出并要求简化；提出中文菜单需求；实际输入CSV路径并反馈无法打开文件的报错。

主程序实现、编译、自动测试和本文件中的补充路径实验由AI工具完成。个人对源代码的检查、成功读取后的截图、预测复现结果及独立修改内容，由本人按实际情况补充。

| 待补项目 | 本人实际填写 |
|---|---|
| 调整启动目录后是否成功读取8条样本 | 待本人验证填写 |
| 是否成功加载模型并输出分类结果 | 待本人验证填写 |
| 本人检查或独立修改的代码及理由 | 待本人填写 |
| 本人运行截图或实际输出 | 待本人补充 |

本文件为三组真实AI交互的证据整理。个人学习反思、人工检查声明和签名应在本人完成相应操作后填写。
