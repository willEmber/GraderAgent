#!/usr/bin/env bash
# 自动运行 T01–T20 异常/边界测试与功能测试，输出日志到 logs/ 并汇总到 results/test_matrix.csv
# 用法：在“提交材料”目录下执行  bash tests/run_tests.sh
set -u
export PATH="/c/Users/Admin/.workbuddy/binaries/tools/w64devkit/bin:$PATH"
EXE=src/recognizer.exe
MODEL=model/reference_model.txt
INV=data/invalid
mkdir -p logs results
OUT=results/test_matrix.csv
echo "id,case,expected,actual,pass" > "$OUT"

run_validate () {  # id case file expect_kind
  local id="$1" case_name="$2" file="$3" expect="$4"
  local log="logs/${id}.log"
  "$EXE" --validate "$file" > "$log" 2>&1
  local rc=$?
  local msg; msg=$(tr -d '\r' < "$log" | tr '\n' ' ' | sed 's/  */ /g')
  local pass="是"
  if [ "$expect" = "REJECT" ]; then
    if [ $rc -eq 0 ]; then pass="否"; fi
  else
    if [ $rc -ne 0 ]; then pass="否"; fi
  fi
  printf '%s,"%s","%s","%s","%s"\n' "$id" "$case_name" "$expect" "$msg" "$pass" >> "$OUT"
  printf '%-4s %-28s rc=%d  %s\n' "$id" "$case_name" "$rc" "$msg"
}

echo "===== 一、CSV 读取与异常/边界测试 (T01–T20) ====="
run_validate T01 "文件不存在"          "$INV/T01_does_not_exist.csv" REJECT
run_validate T02 "空文件"              "$INV/T02_empty.csv" REJECT
run_validate T03 "标签2"               "$INV/T03_invalid_label.csv" REJECT
run_validate T04 "byte_00_ratio=1.3"   "$INV/T04_byte00_over1.csv" REJECT
run_validate T05 "byte_ff_ratio=-0.2"  "$INV/T05_byteff_negative.csv" REJECT
run_validate T06 "熵值abc"             "$INV/T06_nonnumeric.csv" REJECT
run_validate T07 "少一列"              "$INV/T07_missing_column.csv" REJECT
run_validate T08 "负文件大小"          "$INV/T08_negative_size.csv" REJECT
run_validate T09 "超过512条"           "$INV/T09_exceeds_capacity.csv" REJECT
run_validate T11 "nan"                 "$INV/T11_nonfinite.csv" REJECT
run_validate T12 "entropy=8.5"         "$INV/T12_entropy_over8.csv" REJECT
run_validate T13 "多一列"              "$INV/T13_extra_column.csv" REJECT
run_validate T14 "string_count=42.5"   "$INV/T14_fractional_string_count.csv" REJECT
run_validate T15 "CSV字段为空"         "$INV/T15_missing_field.csv" REJECT
run_validate T16 "表头次序不符"        "$INV/T16_invalid_header.csv" REJECT
run_validate T17 "合法边界值0/1/8"     "$INV/T17_valid_edge.csv" ACCEPT
run_validate T18 "标签0.5"             "$INV/T18_non_integer_label.csv" REJECT
run_validate T19 "空白数据行"          "$INV/T19_blank_line.csv" REJECT
run_validate T20 "数字字段前有空格"    "$INV/T20_extra_whitespace.csv" ACCEPT

# T10 损坏模型文件（用评测模式触发模型加载）
echo "----- T10 损坏模型文件 -----"
"$EXE" --eval data/sample.csv "$INV/T10_bad_model.txt" > logs/T10.log 2>&1
rc=$?; msg=$(tr -d '\r' < logs/T10.log | tr '\n' ' ' | sed 's/  */ /g')
printf '%s,"%s","%s","%s","%s"\n' T10 "损坏模型文件" "REJECT(模型不可用)" "$msg" "$([ $rc -ne 0 ] && echo 是 || echo 否)" >> "$OUT"
printf '%-4s %-28s rc=%d  %s\n' T10 "损坏模型文件" "$rc" "$msg"

echo
echo "===== 二、功能测试 ====="
echo "----- F1 sample.csv 读取与预测（对照 sample_expected.csv） -----"
"$EXE" --eval data/sample.csv "$MODEL" results/sample_predictions_actual.csv > logs/F1.log 2>&1
cat logs/F1.log

echo "----- F2 train.csv 读取与校验 -----"
"$EXE" --validate data/train.csv > logs/F2.log 2>&1; cat logs/F2.log

echo "----- F3 test.csv 评测（混淆矩阵与指标） -----"
"$EXE" --eval data/test.csv "$MODEL" results/test_predictions.csv > logs/F3.log 2>&1
cat logs/F3.log

echo "----- F4 predict.csv 批量预测 -----"
"$EXE" --predict data/predict.csv "$MODEL" results/predict_output.csv > logs/F4.log 2>&1
cat logs/F4.log

echo "----- F5 模型保存/加载一致性自检 -----"
"$EXE" --selftest data/test.csv "$MODEL" > logs/F5.log 2>&1
cat logs/F5.log

echo
echo "测试完成，汇总见 $OUT"
