/*
 * 问题A 修正版：特征索引错误修复 + 回归测试
 * 修正点：比例特征应校验 features[3]=byte_00_ratio 与 features[4]=byte_ff_ratio，
 *         原 AI 候选代码误用了 features[2]（entropy）与 features[3]（byte_00_ratio）。
 * 编译：gcc -std=c11 -Wall -Wextra -pedantic bug_case_A_fixed.c -o bug_case_A_fixed
 */
#include <stdio.h>
typedef struct { double features[5]; int label; } Sample;
/* features[0]file_size [1]string_count [2]entropy [3]byte_00_ratio [4]byte_ff_ratio */

/* 修正后的校验：索引 3、4 为比例特征，区间 [0,1]；label 仅 0/1 */
int validate_fixed(const Sample *s) {
    if (s->label != 0 && s->label != 1) return 2;
    if (s->features[3] < 0 || s->features[3] > 1 ||
        s->features[4] < 0 || s->features[4] > 1) return 3;
    return 0;
}

int main(void) {
    /* 回归用例：前两条来自题目，其后为补充边界 */
    Sample cases[] = {
        {{8192, 42, 0.5, 0.2, 1.3}, 1},   /* byte_ff_ratio=1.3 越界 -> 3 */
        {{8192, 42, 3.8, 0.05, 0.02}, 0}, /* 合法 -> 0 */
        {{8192, 42, 3.8, 1.3, 0.02}, 0},  /* byte_00_ratio=1.3 越界 -> 3 */
        {{8192, 42, 3.8, 0.05, -0.2}, 0}, /* byte_ff_ratio=-0.2 越界 -> 3 */
        {{8192, 42, 8.0, 0.0, 1.0}, 1},   /* 比例取端点合法 -> 0 */
        {{8192, 42, 3.8, 0.05, 0.02}, 2}, /* 非法标签 -> 2 */
    };
    int expect[] = {3, 0, 3, 3, 0, 2};
    int n = (int)(sizeof(cases) / sizeof(cases[0]));
    int all_pass = 1;
    printf("index,expected,actual,pass\n");
    for (int i = 0; i < n; ++i) {
        int got = validate_fixed(&cases[i]);
        int ok = (got == expect[i]);
        if (!ok) all_pass = 0;
        printf("%d,%d,%d,%s\n", i + 1, expect[i], got, ok ? "PASS" : "FAIL");
    }
    printf("ALL_PASS=%s\n", all_pass ? "true" : "false");
    return all_pass ? 0 : 1;
}
