/*
 * 小型静态特征识别器（教学用）——完整实现
 * 《高级语言程序设计》综合实践作业
 * 作者：学生（本人实现，AI 辅助仅用于解释与审查，见报告第六节）
 *
 * 安全边界：本程序只读取 CSV 中的人工构造静态特征数值，
 *           不读取、不下载、不执行、不传播任何真实恶意代码；
 *           输出的“良性/可疑”仅为教学模型的类别预测，不构成真实安全判定。
 *
 * 编译：gcc -std=c11 -O2 -Wall -Wextra -pedantic recognizer.c -lm -o recognizer
 * 交互运行：./recognizer
 * 非交互评估：./recognizer --eval <labeled.csv> [model.txt] [out.csv]
 */
#include <ctype.h>
#include <errno.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define FEATURE_COUNT 5
#define MAX_SAMPLES 512
#define LINE_BUF 1024

#define HEADER_LABELED \
    "file_size,string_count,entropy,byte_00_ratio,byte_ff_ratio,label"
#define HEADER_UNLABELED \
    "file_size,string_count,entropy,byte_00_ratio,byte_ff_ratio"

typedef struct {
    double features[FEATURE_COUNT];
    int label;
} Sample;

typedef struct {
    Sample samples[MAX_SAMPLES];
    int count;
} Dataset;

typedef struct {
    double minv[FEATURE_COUNT];
    double maxv[FEATURE_COUNT];
    int fitted;
} FeatureScaler;

typedef struct {
    double weights[FEATURE_COUNT];
    double bias;
    int trained;
} Model;

/* 统一的错误信息缓存，便于给出清晰提示 */
static char g_err[256];
#define SET_ERR(...) snprintf(g_err, sizeof g_err, __VA_ARGS__)
static const char *last_error(void) { return g_err; }

/* ------------------------------------------------------------------ */
/* 字符串与字段工具                                                    */
/* ------------------------------------------------------------------ */

static char *rtrim(char *s) {
    size_t n = strlen(s);
    while (n > 0 && isspace((unsigned char)s[n - 1])) s[--n] = '\0';
    return s;
}

static char *ltrim(char *s) {
    while (*s && isspace((unsigned char)*s)) ++s;
    return s;
}

/* 统计一行（已去尾空白）中的字段数：逗号数 + 1 */
static int count_fields(const char *line) {
    int n = 1;
    for (const char *p = line; *p; ++p)
        if (*p == ',') ++n;
    return n;
}

/* 按逗号切分，fields 指向行内各字段的起始地址 */
static int split_fields(char *line, char *fields[], int maxf) {
    int n = 0;
    fields[n++] = line;
    for (char *p = line; *p; ++p) {
        if (*p == ',') {
            *p = '\0';
            if (n < maxf) fields[n++] = p + 1;
        }
    }
    return n; /* 返回实际字段数，可能大于 maxf */
}

/* 严格把字段解析为有限实数：允许前后空白，拒绝 nan/inf 与残余字符 */
static int parse_double_field(char *tok, double *out) {
    char *s = ltrim(tok);
    if (*s == '\0') return 0; /* 空字段 */
    errno = 0;
    char *end = NULL;
    double v = strtod(s, &end);
    if (end == s) return 0;          /* 完全没有数字 */
    while (*end && isspace((unsigned char)*end)) ++end;
    if (*end != '\0') return 0;      /* 数字后仍有残余字符，如 1.3x */
    if (!isfinite(v)) return 0;      /* nan / inf 一律拒绝 */
    *out = v;
    return 1;
}

/* 解析非负“整数型”字段（文件大小、字符串数、标签） */
static int parse_nonneg_int(char *tok, long *out) {
    double v;
    if (!parse_double_field(tok, &v)) return 0;
    if (v < 0.0) return -1;                 /* 负数 */
    if (v != floor(v)) return -2;           /* 非整数 */
    if (v > 2147483647.0) return -3;        /* 越界 */
    *out = (long)v;
    return 1;
}

/* ------------------------------------------------------------------ */
/* 单个样本解析（含全部合法性检查）                                    */
/* ------------------------------------------------------------------ */

/* 返回 0 表示通过；否则返回负值并写入 g_err */
static int parse_sample(char *fields[], int expect_label, Sample *s, int lineno) {
    double raw[FEATURE_COUNT];
    const char *names[FEATURE_COUNT] = {"file_size", "string_count", "entropy",
                                        "byte_00_ratio", "byte_ff_ratio"};

    /* 1) 文件大小（非负整数） */
    long lv = 0;
    int r = parse_nonneg_int(fields[0], &lv);
    if (r == 0) { SET_ERR("第%d行 file_size 非数值: '%s'", lineno, fields[0]); return -1; }
    if (r == -1) { SET_ERR("第%d行 file_size 为负数: '%s'", lineno, fields[0]); return -1; }
    if (r == -2) { SET_ERR("第%d行 file_size 非整数: '%s'", lineno, fields[0]); return -1; }
    raw[0] = (double)lv;

    /* 2) 字符串数量（非负整数） */
    r = parse_nonneg_int(fields[1], &lv);
    if (r == 0) { SET_ERR("第%d行 string_count 非数值: '%s'", lineno, fields[1]); return -1; }
    if (r == -1) { SET_ERR("第%d行 string_count 为负数: '%s'", lineno, fields[1]); return -1; }
    if (r == -2) { SET_ERR("第%d行 string_count 非整数: '%s'", lineno, fields[1]); return -1; }
    raw[1] = (double)lv;

    /* 3) 熵值区间 [0,8] */
    if (!parse_double_field(fields[2], &raw[2])) {
        SET_ERR("第%d行 entropy 非有限数值: '%s'", lineno, fields[2]); return -1;
    }
    if (raw[2] < 0.0 || raw[2] > 8.0) {
        SET_ERR("第%d行 entropy 超出[0,8]: %g", lineno, raw[2]); return -1;
    }

    /* 4) 两个字节比例特征，下标必须为 3、4，区间 [0,1] */
    for (int j = 3; j <= 4; ++j) {
        if (!parse_double_field(fields[j], &raw[j])) {
            SET_ERR("第%d行 %s 非有限数值: '%s'", lineno, names[j], fields[j]);
            return -1;
        }
        if (raw[j] < 0.0 || raw[j] > 1.0) {
            SET_ERR("第%d行 %s 超出[0,1]: %g", lineno, names[j], raw[j]);
            return -1;
        }
    }

    /* 5) 标签（仅 0 或 1） */
    int lbl = 0;
    if (expect_label) {
        r = parse_nonneg_int(fields[5], &lv);
        if (r == 0) { SET_ERR("第%d行 label 非数值: '%s'", lineno, fields[5]); return -1; }
        if (r == -1) { SET_ERR("第%d行 label 为负数: '%s'", lineno, fields[5]); return -1; }
        if (r == -2) { SET_ERR("第%d行 label 非整数: '%s'", lineno, fields[5]); return -1; }
        if (lv != 0 && lv != 1) {
            SET_ERR("第%d行 label 只能为0或1，实际为: %ld", lineno, lv); return -1;
        }
        lbl = (int)lv;
    }

    for (int j = 0; j < FEATURE_COUNT; ++j) s->features[j] = raw[j];
    s->label = lbl;
    return 0;
}

/* ------------------------------------------------------------------ */
/* 数据读取与校验                                                      */
/* ------------------------------------------------------------------ */

/* 读取带标签 CSV；返回 0 成功，负值失败 */
static int load_dataset(const char *path, Dataset *data, int expect_label) {
    FILE *fp = fopen(path, "r");
    if (!fp) { SET_ERR("打开文件失败：%s（文件不存在或无读取权限）", path); return -1; }

    char line[LINE_BUF];
    if (!fgets(line, sizeof line, fp)) {           /* 空文件 */
        fclose(fp);
        SET_ERR("文件为空：%s 未包含表头", path);
        return -2;
    }
    char hdr[LINE_BUF];
    snprintf(hdr, sizeof hdr, "%s", line);
    rtrim(hdr);
    const char *want = expect_label ? HEADER_LABELED : HEADER_UNLABELED;
    if (strcmp(hdr, want) != 0) {
        fclose(fp);
        SET_ERR("表头不合法：应为 '%s'，实际为 '%s'", want, hdr);
        return -3;
    }

    data->count = 0;
    int lineno = 1;
    while (fgets(line, sizeof line, fp)) {
        ++lineno;
        if (strchr(line, '\n') == NULL && !feof(fp)) {   /* 单行过长 */
            fclose(fp);
            SET_ERR("第%d行超过缓冲区长度(%d)，已拒绝", lineno, LINE_BUF);
            return -4;
        }
        char copy[LINE_BUF];
        snprintf(copy, sizeof copy, "%s", line);
        char *t = rtrim(copy);
        if (*t == '\0') {                                 /* 空白数据行 */
            fclose(fp);
            SET_ERR("第%d行为空数据行，已拒绝该文件", lineno);
            return -5;
        }
        int nf = count_fields(t);
        int expected = expect_label ? 6 : 5;
        if (nf != expected) {
            fclose(fp);
            SET_ERR("第%d行字段数=%d，应为%d（字段缺失或多余）", lineno, nf, expected);
            return -6;
        }
        if (data->count >= MAX_SAMPLES) {
            fclose(fp);
            SET_ERR("数据行数超过上限 MAX_SAMPLES=%d，已拒绝多余数据", MAX_SAMPLES);
            return -7;
        }
        char *fields[8];
        split_fields(t, fields, 8);
        if (parse_sample(fields, expect_label, &data->samples[data->count], lineno) != 0) {
            fclose(fp);
            return -8;   /* g_err 已在 parse_sample 中填写 */
        }
        ++data->count;
    }
    fclose(fp);
    if (data->count == 0) { SET_ERR("数据为空：%s 没有有效样本", path); return -9; }
    return 0;
}

/* 独立的第二遍校验：不信任读取结果，逐条复查 */
static int validate_dataset(const Dataset *data) {
    if (data->count <= 0) { SET_ERR("数据为空（count=%d），应拒绝训练", data->count); return -1; }
    if (data->count > MAX_SAMPLES) { SET_ERR("样本数 %d 超过上限 %d", data->count, MAX_SAMPLES); return -2; }
    int bad = 0;
    for (int i = 0; i < data->count; ++i) {
        const Sample *s = &data->samples[i];
        if (s->label != 0 && s->label != 1) ++bad;
        if (!isfinite(s->features[0]) || s->features[0] < 0) ++bad;
        if (!isfinite(s->features[1]) || s->features[1] < 0) ++bad;
        if (!isfinite(s->features[2]) || s->features[2] < 0 || s->features[2] > 8) ++bad;
        for (int j = 3; j <= 4; ++j)
            if (!isfinite(s->features[j]) || s->features[j] < 0 || s->features[j] > 1) ++bad;
    }
    if (bad) { SET_ERR("校验发现 %d 个非法样本", bad); return -3; }
    return 0;
}

/* ------------------------------------------------------------------ */
/* 归一化 / 预测                                                       */
/* ------------------------------------------------------------------ */

/* 只用训练集拟合 min-max；若某维 min==max 则约定归一化结果为 0 */
static void fit_scaler(const Dataset *data, FeatureScaler *scaler) {
    for (int j = 0; j < FEATURE_COUNT; ++j) {
        scaler->minv[j] = data->samples[0].features[j];
        scaler->maxv[j] = data->samples[0].features[j];
    }
    for (int i = 1; i < data->count; ++i) {
        for (int j = 0; j < FEATURE_COUNT; ++j) {
            double v = data->samples[i].features[j];
            if (v < scaler->minv[j]) scaler->minv[j] = v;
            if (v > scaler->maxv[j]) scaler->maxv[j] = v;
        }
    }
    scaler->fitted = 1;
}

static double normalize_value(double raw, double mn, double mx) {
    if (mx == mn) return 0.0;   /* 防止除零，按实验约定返回 0 */
    return (raw - mn) / (mx - mn);
}

/* 数值稳定的 sigmoid */
static double sigmoid(double z) {
    if (z >= 0.0) return 1.0 / (1.0 + exp(-z));
    double e = exp(z);
    return e / (1.0 + e);
}

/* p = sigmoid(bias + sum_j w_j * x_j)，x 为归一化后的特征 */
static double predict_probability(const Model *model, const FeatureScaler *scaler,
                                  const double raw_features[FEATURE_COUNT]) {
    double z = model->bias;
    for (int j = 0; j < FEATURE_COUNT; ++j) {
        double x = normalize_value(raw_features[j], scaler->minv[j], scaler->maxv[j]);
        z += model->weights[j] * x;
    }
    return sigmoid(z);
}

static int predict_label(double prob) { return prob >= 0.5 ? 1 : 0; }

/* ------------------------------------------------------------------ */
/* 模型保存 / 加载                                                     */
/* ------------------------------------------------------------------ */

static int save_model(const char *path, const Model *model, const FeatureScaler *scaler) {
    FILE *fp = fopen(path, "w");
    if (!fp) { SET_ERR("保存模型失败：%s", path); return -1; }
    fprintf(fp, "TEACHMODEL_V1\n%d\n", FEATURE_COUNT);
    for (int j = 0; j < FEATURE_COUNT; ++j) fprintf(fp, "%.17g ", model->weights[j]);
    fprintf(fp, "\n%.17g\n", model->bias);
    for (int j = 0; j < FEATURE_COUNT; ++j) fprintf(fp, "%.17g ", scaler->minv[j]);
    fprintf(fp, "\n");
    for (int j = 0; j < FEATURE_COUNT; ++j) fprintf(fp, "%.17g ", scaler->maxv[j]);
    fprintf(fp, "\n");
    fclose(fp);
    return 0;
}

/* 读取权重、偏置与完整 scaler；格式或数值不合法一律失败 */
static int load_model(const char *path, Model *model, FeatureScaler *scaler) {
    FILE *fp = fopen(path, "r");
    if (!fp) { SET_ERR("加载模型失败：%s（文件不存在）", path); return -1; }

    char tok[128];
    if (fscanf(fp, "%127s", tok) != 1 || strcmp(tok, "TEACHMODEL_V1") != 0) {
        fclose(fp); SET_ERR("模型文件头不是 TEACHMODEL_V1"); return -2;
    }
    if (fscanf(fp, "%127s", tok) != 1 || atoi(tok) != FEATURE_COUNT) {
        fclose(fp); SET_ERR("模型特征维度不是 %d", FEATURE_COUNT); return -3;
    }
    double w[FEATURE_COUNT], bias, mn[FEATURE_COUNT], mx[FEATURE_COUNT];
    for (int j = 0; j < FEATURE_COUNT; ++j) {
        if (fscanf(fp, "%127s", tok) != 1 || !parse_double_field(tok, &w[j])) {
            fclose(fp); SET_ERR("模型权重第%d项缺失或非法", j); return -4;
        }
    }
    if (fscanf(fp, "%127s", tok) != 1 || !parse_double_field(tok, &bias)) {
        fclose(fp); SET_ERR("模型偏置缺失或非法"); return -5;
    }
    for (int j = 0; j < FEATURE_COUNT; ++j) {
        if (fscanf(fp, "%127s", tok) != 1 || !parse_double_field(tok, &mn[j])) {
            fclose(fp); SET_ERR("归一化 min 第%d项缺失或非法", j); return -6;
        }
    }
    for (int j = 0; j < FEATURE_COUNT; ++j) {
        if (fscanf(fp, "%127s", tok) != 1 || !parse_double_field(tok, &mx[j])) {
            fclose(fp); SET_ERR("归一化 max 第%d项缺失或非法", j); return -7;
        }
        if (mx[j] < mn[j]) {
            fclose(fp); SET_ERR("归一化区间非法：min[%d]>max[%d]", j, j); return -8;
        }
    }
    fclose(fp);

    for (int j = 0; j < FEATURE_COUNT; ++j) {
        model->weights[j] = w[j];
        scaler->minv[j] = mn[j];
        scaler->maxv[j] = mx[j];
    }
    model->bias = bias;
    model->trained = 1;
    scaler->fitted = 1;
    return 0;
}

/* ------------------------------------------------------------------ */
/* 评估与自检（进阶任务）                                              */
/* ------------------------------------------------------------------ */

static int run_eval(const char *csv, const char *model_path, const char *out_csv) {
    Model model = {0};
    FeatureScaler scaler = {0};
    Dataset data = {0};
    if (load_model(model_path, &model, &scaler) != 0) {
        printf("模型加载失败: %s\n", last_error()); return 2;
    }
    if (load_dataset(csv, &data, 1) != 0) {
        printf("数据加载失败: %s\n", last_error()); return 3;
    }
    FILE *out = out_csv ? fopen(out_csv, "w") : NULL;
    if (out) fprintf(out, "index,true_label,probability,pred_label\n");

    int TP = 0, TN = 0, FP = 0, FN = 0;
    for (int i = 0; i < data.count; ++i) {
        double p = predict_probability(&model, &scaler, data.samples[i].features);
        int pl = predict_label(p), tl = data.samples[i].label;
        if (pl == 1 && tl == 1) ++TP;
        else if (pl == 0 && tl == 0) ++TN;
        else if (pl == 1 && tl == 0) ++FP;
        else ++FN;
        if (out) fprintf(out, "%d,%d,%.10f,%d\n", i + 1, tl, p, pl);
    }
    if (out) fclose(out);

    int n = data.count;
    double acc = (double)(TP + TN) / n;
    double prec = (TP + FP) ? (double)TP / (TP + FP) : 0.0;
    double rec = (TP + FN) ? (double)TP / (TP + FN) : 0.0;
    double spec = (TN + FP) ? (double)TN / (TN + FP) : 0.0;
    double f1 = (prec + rec) ? 2 * prec * rec / (prec + rec) : 0.0;

    printf("SAMPLES=%d\n", n);
    printf("CONFUSION TP=%d TN=%d FP=%d FN=%d\n", TP, TN, FP, FN);
    printf("METRICS accuracy=%.6f precision=%.6f recall=%.6f specificity=%.6f f1=%.6f\n",
           acc, prec, rec, spec, f1);
    return 0;
}

static int run_predict_unlabeled(const char *csv, const char *model_path, const char *out_csv) {
    Model model = {0};
    FeatureScaler scaler = {0};
    Dataset data = {0};
    if (load_model(model_path, &model, &scaler) != 0) {
        printf("模型加载失败: %s\n", last_error()); return 2;
    }
    if (load_dataset(csv, &data, 0) != 0) {
        printf("数据加载失败: %s\n", last_error()); return 3;
    }
    FILE *out = out_csv ? fopen(out_csv, "w") : stdout;
    fprintf(out, "index,probability,pred_label\n");
    int susp = 0;
    for (int i = 0; i < data.count; ++i) {
        double p = predict_probability(&model, &scaler, data.samples[i].features);
        int pl = predict_label(p);
        susp += pl;
        fprintf(out, "%d,%.10f,%d\n", i + 1, p, pl);
    }
    if (out_csv) fclose(out);
    printf("PREDICTED=%d SUSPICIOUS=%d BENIGN=%d\n", data.count, susp, data.count - susp);
    return 0;
}

/* 保存→重新加载→逐样本比较，验证一致性（核心比较逻辑） */
static int selftest_core(const Model *m1, const FeatureScaler *s1, const Dataset *data,
                         const char *tmp_path) {
    Model m2 = {0};
    FeatureScaler s2 = {0};
    if (save_model(tmp_path, m1, s1) != 0) { printf("模型保存失败: %s\n", last_error()); return 4; }
    if (load_model(tmp_path, &m2, &s2) != 0) { printf("模型重载失败: %s\n", last_error()); return 5; }
    double maxdiff = 0.0;
    int same = 1;
    for (int i = 0; i < data->count; ++i) {
        double p1 = predict_probability(m1, s1, data->samples[i].features);
        double p2 = predict_probability(&m2, &s2, data->samples[i].features);
        double d = fabs(p1 - p2);
        if (d > maxdiff) maxdiff = d;
        if (predict_label(p1) != predict_label(p2)) same = 0;
    }
    printf("SELFTEST samples=%d max_abs_diff=%.3e label_all_same=%s\n",
           data->count, maxdiff, same ? "yes" : "no");
    printf("CONSISTENT=%s\n", (maxdiff < 1e-12 && same) ? "true" : "false");
    return 0;
}

/* CLI 版自检：从文件加载模型与数据后调用 selftest_core */
static int run_selftest(const char *csv, const char *model_path, const char *tmp_path) {
    Model m1 = {0};
    FeatureScaler s1 = {0};
    Dataset data = {0};
    if (load_model(model_path, &m1, &s1) != 0) { printf("模型加载失败: %s\n", last_error()); return 2; }
    /* 先按带标签读，失败再按无标签读（自动兼容 test.csv / predict.csv） */
    if (load_dataset(csv, &data, 1) != 0 && load_dataset(csv, &data, 0) != 0) {
        printf("数据加载失败: %s\n", last_error()); return 3;
    }
    return selftest_core(&m1, &s1, &data, tmp_path);
}

/* ------------------------------------------------------------------ */
/* 交互菜单                                                            */
/* ------------------------------------------------------------------ */

static void show_notice(void) {
    puts("教学用途：本程序仅处理人工构造的 CSV 静态特征，");
    puts("不读取/执行真实文件，输出结果不构成真实安全判定。");
}

static void print_summary(const Dataset *d) {
    if (d->count <= 0) { puts("当前没有已加载数据。"); return; }
    printf("已加载样本数: %d\n", d->count);
    int pos = 0;
    for (int i = 0; i < d->count; ++i) pos += d->samples[i].label;
    printf("标签分布: label0=%d, label1=%d\n", d->count - pos, pos);
    double mn[FEATURE_COUNT], mx[FEATURE_COUNT];
    for (int j = 0; j < FEATURE_COUNT; ++j) {
        mn[j] = mx[j] = d->samples[0].features[j];
        for (int i = 1; i < d->count; ++i) {
            double v = d->samples[i].features[j];
            if (v < mn[j]) mn[j] = v;
            if (v > mx[j]) mx[j] = v;
        }
    }
    const char *names[FEATURE_COUNT] = {"file_size", "string_count", "entropy",
                                        "byte_00_ratio", "byte_ff_ratio"};
    puts("特征范围: 名称            最小        最大");
    for (int j = 0; j < FEATURE_COUNT; ++j)
        printf("          %-14s %-11.6g %-.6g\n", names[j], mn[j], mx[j]);
}

static int interactive_menu(const char *default_model) {
    Dataset data = {0};
    FeatureScaler scaler = {0};
    Model model = {0};
    char input[128], path[256];
    show_notice();
    for (;;) {
        puts("\n1 读取带标签CSV | 2 校验数据 | 3 加载参考模型 | 4 预测首行"
             " | 5 安全提示 | 6 保存模型 | 7 用当前数据拟合scaler"
             " | 8 批量预测(无标签CSV) | 9 保存/加载一致性自检 | 0 退出");
        printf("请选择: ");
        if (!fgets(input, sizeof input, stdin)) break;
        int action = atoi(input);
        if (action == 0) break;
        if (action == 1 || action == 3 || action == 6 || action == 8) {
            printf("路径%s: ", action == 3 ? "(回车用默认参考模型)" : "");
            if (!fgets(path, sizeof path, stdin)) break;
            path[strcspn(path, "\r\n")] = '\0';
        }
        switch (action) {
        case 1:
            if (load_dataset(path, &data, 1) == 0) { puts("读取成功。"); print_summary(&data); }
            else printf("读取失败: %s\n", last_error());
            break;
        case 2:
            if (validate_dataset(&data) == 0) printf("校验通过：%d 条样本全部合法。\n", data.count);
            else printf("校验失败: %s\n", last_error());
            break;
        case 3: {
            const char *mp = path[0] ? path : default_model;
            if (load_model(mp, &model, &scaler) == 0) puts("模型加载成功（含归一化参数）。");
            else printf("模型加载失败: %s\n", last_error());
            break;
        }
        case 4:
            if (data.count <= 0 || !model.trained) {
                puts("请先加载数据与模型，再执行预测。");
            } else {
                double p = predict_probability(&model, &scaler, data.samples[0].features);
                printf("概率=%.10f 类别=%d(%s) 真实标签=%d\n", p, predict_label(p),
                       predict_label(p) ? "可疑" : "良性", data.samples[0].label);
            }
            break;
        case 5: show_notice(); break;
        case 6:
            if (!model.trained) { puts("没有可保存的模型，请先加载或训练。"); break; }
            if (save_model(path, &model, &scaler) == 0) printf("模型已保存到 %s\n", path);
            else printf("保存失败: %s\n", last_error());
            break;
        case 7:
            if (data.count <= 0) { puts("请先加载数据。"); break; }
            fit_scaler(&data, &scaler);
            printf("已在当前 %d 条数据上拟合归一化参数（min/max）。\n", data.count);
            break;
        case 8: {
            if (!model.trained) { puts("请先加载模型。"); break; }
            run_predict_unlabeled(path, default_model, NULL);
            break;
        }
        case 9:
            if (data.count <= 0 || !model.trained) {
                puts("请先加载数据与模型，再执行一致性自检。");
            } else {
                selftest_core(&model, &scaler, &data, "results/_tmp_selftest_model.txt");
            }
            break;
        default: puts("未知菜单选项。"); break;
        }
    }
    return 0;
}

/* ------------------------------------------------------------------ */
/* 入口                                                               */
/* ------------------------------------------------------------------ */

int main(int argc, char **argv) {
    const char *default_model = "model/reference_model.txt";
    if (argc >= 3 && strcmp(argv[1], "--eval") == 0) {
        const char *mp = argc >= 4 ? argv[3] : default_model;
        const char *op = argc >= 5 ? argv[4] : NULL;
        return run_eval(argv[2], mp, op);
    }
    if (argc >= 3 && strcmp(argv[1], "--predict") == 0) {
        const char *mp = argc >= 4 ? argv[3] : default_model;
        const char *op = argc >= 5 ? argv[4] : NULL;
        return run_predict_unlabeled(argv[2], mp, op);
    }
    if (argc >= 3 && strcmp(argv[1], "--selftest") == 0) {
        const char *mp = argc >= 4 ? argv[3] : default_model;
        return run_selftest(argv[2], mp, "results/_tmp_selftest_model.txt");
    }
    if (argc >= 3 && strcmp(argv[1], "--validate") == 0) {
        Dataset d = {0};
        int rc = load_dataset(argv[2], &d, 1);
        if (rc != 0) { printf("REJECT: %s\n", last_error()); return 1; }
        if (validate_dataset(&d) != 0) { printf("REJECT: %s\n", last_error()); return 1; }
        printf("ACCEPT: %d samples valid\n", d.count);
        return 0;
    }
    return interactive_menu(default_model);
}
