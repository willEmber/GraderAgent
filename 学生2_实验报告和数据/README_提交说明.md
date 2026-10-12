# 提交材料说明

《高级语言程序设计》综合实践作业 —— 大模型辅助开发基于静态特征的小型恶意代码识别器

## 一、目录结构

| 目录 / 文件 | 内容 |
|-------------|------|
| `report/小型恶意代码识别器_实验报告.docx` | **实验报告正文**（严格按《学生实验报告模板》结构：封面信息表、小组成员信息、诚信与安全承诺，正文一~九章 + 附录 A，含全部 22 张表格、1 张流程图与 1 张运行截图） |
| `src/recognizer.c` | 完整 C 语言源代码（约 480 行，模块化实现） |
| `src/Makefile` | 编译脚本 |
| `src/recognizer.exe` | 已编译的可执行程序（Windows 64 位） |
| `model/reference_model.txt` | 教师提供的参考模型（TEACHMODEL_V1 格式） |
| `data/` | 教师发放的教学数据（sample / train / test / predict） |
| `data/invalid/` | T01–T20 异常与边界测试用例（共 19 个文件 + 说明） |
| `results/` | 实验数据表（CSV）与运行产物 |
| `logs/` | 全部运行日志（菜单演示、功能测试、20 个异常用例、错误案例复现） |
| `tests/` | 测试脚本、数据表生成脚本、错误案例原始/修正代码 |

## 二、编译与运行

```bash
cd src
gcc -std=c11 -O2 -Wall -Wextra -pedantic recognizer.c -lm -static -o recognizer.exe
# 交互模式
./recognizer.exe
# 非交互评估模式
./recognizer.exe --eval   ../data/test.csv    ../model/reference_model.txt ../results/test_predictions.csv
./recognizer.exe --predict ../data/predict.csv ../model/reference_model.txt ../results/predict_output.csv
./recognizer.exe --selftest ../data/test.csv  ../model/reference_model.txt
./recognizer.exe --validate ../data/invalid/T17_valid_edge.csv
```

一键复跑全部测试（请在“提交材料”目录下执行）：

```bash
bash tests/run_tests.sh        # T01–T20 + 功能测试 F1–F5
bash tests/run_bug_cases.sh    # AI 错误案例 A / B 复现与修正验证
python tests/make_tables.py    # 重新生成结果数据表
```

## 三、实验数据表清单（results/）

| 文件 | 内容 | 对应报告位置 |
|------|------|--------------|
| `table1_dataset_overview.csv` | 数据集条数、标签分布、各特征 min~max、训练集 scaler | 3.2 字段表、4.1 |
| `table2_test_results.csv` | T01–T20 异常/边界测试结果 | 第五章 测试表（表 5-1） |
| `table3_sample_expected_check.csv` | sample.csv 实测与官方期望逐条核对 | 5.1 典型测试分析 |
| `table4_consistency.csv` | 模型保存/加载一致性核对 | 4.4 一致性表 |
| `table5_metrics.csv` | 准确率 / 精确率 / 召回率 / 特异度 / F1 与混淆矩阵 | 5.2 分类模型结果说明 |
| `table6_misclassified.csv` | 19 条误分类样本明细（8 FP + 11 FN） | 5.2 结果分析 |
| `test_predictions.csv` | test.csv 逐条预测概率与类别（C 程序输出） | — |
| `predict_output.csv` | predict.csv 20 条新样本预测（C 程序输出） | — |
| `sample_predictions_actual.csv` | sample.csv 预测结果（C 程序输出） | 5.1 预测核对 |
| `test_matrix.csv` | 测试矩阵原始汇总（脚本生成） | 第五章 测试表 |
| `saved_model.txt` | 程序保存的模型文件（与参考模型数值一致） | 4.4 一致性表 |

## 四、核心结果速览

- 异常 / 边界用例：**20 / 20 全部通过**，无崩溃、无误接收；
- sample.csv 预测与教师期望：**逐字节一致**（8/8）；
- 模型保存后重载，test.csv 全量预测最大绝对偏差：**0.000e+00**（CONSISTENT=true）；
- 独立测试集 test.csv（60 条）：准确率 **0.6833**、精确率 0.6000、召回率 0.5217、F1 0.5581，混淆矩阵 TP=12 / TN=29 / FP=8 / FN=11；
- 编译条件 `-std=c11 -O2 -Wall -Wextra -pedantic`：**零警告**。

## 五、AI 候选代码错误诊断（两项均完成）

| 问题 | 现象 | 根因 | 修正与回归 |
|------|------|------|------------|
| A 特征索引错位 | `buggy_result=0`，byte_ff_ratio=1.3 被错误放行 | 用 features[2]（entropy）代替 features[4]（byte_ff_ratio）做区间校验 | 改为 features[3]、features[4]；6 个回归用例 ALL_PASS=true |
| B 未保存归一化参数 | 同一输入预测由 0.6456563062 变为 1.0000000000 | 模型文件只存 w/bias，未存 scaler min/max | 一并保存/读取 {w, bias, min, max}；差值 0.000e+00，CONSISTENT=true |

## 六、安全声明

本次实验仅使用教师提供的人工构造静态特征 CSV，**不下载、不运行、不传播任何真实恶意代码**；程序输出的“良性 / 可疑”仅为教学模型对构造数据的类别预测，不构成真实软件的安全判定。
