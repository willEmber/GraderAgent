#!/usr/bin/env bash
# 复现并验证 AI 错误案例 A / B 的修正效果，日志写入 logs/
set -u
# 请在“提交材料”目录下执行：bash tests/run_bug_cases.sh
export PATH="/c/Users/Admin/.workbuddy/binaries/tools/w64devkit/bin:$PATH"
mkdir -p logs
BC=tests/bug_cases

echo "===== 问题A：特征索引错位 ====="
gcc -std=c11 -Wall -Wextra -pedantic "$BC/bug_case_A_original.c" -o "$BC/bug_case_A_original.exe"
echo "--- 原始(AI候选)代码运行结果 ---"
"$BC/bug_case_A_original.exe" | tee logs/BUG_A_original.log

gcc -std=c11 -Wall -Wextra -pedantic "$BC/bug_case_A_fixed.c" -o "$BC/bug_case_A_fixed.exe"
echo "--- 修正后代码 + 回归测试 ---"
"$BC/bug_case_A_fixed.exe" | tee logs/BUG_A_fixed.log

echo
echo "===== 问题B：模型未保存归一化参数 ====="
gcc -std=c11 -Wall -Wextra -pedantic "$BC/bug_case_B_original.c" -lm -o "$BC/bug_case_B_original.exe"
echo "--- 原始(AI候选)代码运行结果 ---"
"$BC/bug_case_B_original.exe" | tee logs/BUG_B_original.log

gcc -std=c11 -Wall -Wextra -pedantic "$BC/bug_case_B_fixed.c" -lm -o "$BC/bug_case_B_fixed.exe"
echo "--- 修正后代码运行结果 ---"
"$BC/bug_case_B_fixed.exe" | tee logs/BUG_B_fixed.log

echo
echo "错误案例证据生成完成。"
