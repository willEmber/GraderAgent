/* 教学静态特征分类器：只读取合成 CSV 数值，不处理可执行样本。 */
#include <ctype.h>
#include <errno.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#if defined(_WIN32) && !defined(RECOGNIZER_TEST)
#include <windows.h>
#endif

#define FEATURE_COUNT 5
#define MAX_SAMPLES 512
#define LINE_CAPACITY 1024
#define TRAIN_STEPS 5000
#define LEARNING_RATE 0.1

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
typedef struct { int tp, tn, fp, fn; } Metrics;

static const char *feature_names[FEATURE_COUNT] = {
    "file_size", "string_count", "entropy", "byte_00_ratio", "byte_ff_ratio"
};

static int report_error(const char *message, int row, const char *field) {
    fprintf(stderr, "ERROR row=%d field=%s: %s\n", row, field, message);
    return 1;
}

static int parse_number(const char *text, double *value) {
    char *end;
    errno = 0;
    *value = strtod(text, &end);
    if (end == text || errno == ERANGE || !isfinite(*value)) return 1;
    while (isspace((unsigned char)*end)) ++end;
    return *end != '\0';
}

static int validate_sample(const Sample *sample, int has_labels, int row) {
    for (int j = 0; j < FEATURE_COUNT; ++j) {
        if (!isfinite(sample->features[j]))
            return report_error("non-finite number", row, feature_names[j]);
    }
    if (sample->features[0] < 0)
        return report_error("must be non-negative", row, feature_names[0]);
    if (sample->features[1] < 0 || floor(sample->features[1]) != sample->features[1])
        return report_error("must be a non-negative integer", row, feature_names[1]);
    if (sample->features[2] < 0 || sample->features[2] > 8)
        return report_error("must be in [0,8]", row, feature_names[2]);
    for (int j = 3; j <= 4; ++j) {
        if (sample->features[j] < 0 || sample->features[j] > 1)
            return report_error("must be in [0,1]", row, feature_names[j]);
    }
    if (has_labels && sample->label != 0 && sample->label != 1)
        return report_error("must be 0 or 1", row, "label");
    return 0;
}

static int validate_dataset(const Dataset *data) {
    if (data->count <= 0 || data->count > MAX_SAMPLES)
        return report_error("empty dataset or invalid sample count", 0, "dataset");
    for (int i = 0; i < data->count; ++i) {
        if (validate_sample(&data->samples[i], data->has_labels, i + 2)) return 1;
    }
    return 0;
}

/* 手工分隔以保留空字段；strtok 会丢失连续逗号中的空字段。 */
static int split_fields(char *line, char **fields, int capacity) {
    int count = 1;
    fields[0] = line;
    for (char *p = line; *p; ++p) {
        if (*p == ',') {
            *p = '\0';
            if (count == capacity) return capacity + 1;
            fields[count++] = p + 1;
        }
    }
    return count;
}

/* 任意记录错误均使本次加载失败，不能留下可用于训练的半份数据。 */
static int load_dataset(const char *path, Dataset *data) {
    char line[LINE_CAPACITY];
    int row = 0, failed = 0;
    FILE *file = fopen(path, "r");
    memset(data, 0, sizeof *data);
    if (!file) return report_error("cannot open CSV file", 0, path);
    while (fgets(line, sizeof line, file)) {
        char *fields[FEATURE_COUNT + 2];
        int field_count;
        ++row;
        if (!strchr(line, '\n') && !feof(file)) {
            failed = report_error("line exceeds buffer capacity", row, "CSV");
            break;
        }
        line[strcspn(line, "\r\n")] = '\0';
        char *start = line;
        if (row == 1 && (unsigned char)start[0] == 0xEF &&
            (unsigned char)start[1] == 0xBB && (unsigned char)start[2] == 0xBF)
            start += 3;
        field_count = split_fields(start, fields, FEATURE_COUNT + 2);
        if (row == 1) {
            if (field_count != FEATURE_COUNT && field_count != FEATURE_COUNT + 1) {
                failed = report_error("invalid header column count", row, "header");
                break;
            }
            for (int j = 0; j < FEATURE_COUNT; ++j) {
                if (strcmp(fields[j], feature_names[j]) != 0) {
                    failed = report_error("invalid header name or order", row, "header");
                    break;
                }
            }
            if (failed) break;
            data->has_labels = field_count == FEATURE_COUNT + 1;
            if (data->has_labels && strcmp(fields[FEATURE_COUNT], "label") != 0) {
                failed = report_error("invalid label header", row, "header");
                break;
            }
            continue;
        }
        if (field_count != FEATURE_COUNT + data->has_labels) {
            failed = report_error("wrong column count or blank data line", row, "CSV");
            break;
        }
        if (data->count >= MAX_SAMPLES) {
            failed = report_error("capacity exceeded (MAX_SAMPLES=512)", row, "dataset");
            break;
        }
        Sample sample = {{0}, -1};
        for (int j = 0; j < FEATURE_COUNT; ++j) {
            if (parse_number(fields[j], &sample.features[j])) {
                failed = report_error("missing, invalid or non-finite number", row, feature_names[j]);
                break;
            }
        }
        if (failed) break;
        if (data->has_labels) {
            double label;
            if (parse_number(fields[FEATURE_COUNT], &label) || (label != 0 && label != 1)) {
                failed = report_error("label must be numeric 0 or 1", row, "label");
                break;
            }
            sample.label = (int)label;
        }
        if (validate_sample(&sample, data->has_labels, row)) { failed = 1; break; }
        data->samples[data->count++] = sample;
    }
    if (ferror(file)) failed = report_error("CSV read failed", row, path);
    if (fclose(file)) failed = report_error("CSV close failed", row, path);
    if (!failed && data->count == 0)
        failed = report_error("empty dataset", 0, "dataset");
    if (failed) memset(data, 0, sizeof *data);
    return failed;
}

static int fit_scaler(const Dataset *data, FeatureScaler *scaler) {
    if (validate_dataset(data) || !data->has_labels)
        return report_error("labeled training data required", 0, "scaler");
    for (int j = 0; j < FEATURE_COUNT; ++j) {
        scaler->minv[j] = scaler->maxv[j] = data->samples[0].features[j];
        for (int i = 1; i < data->count; ++i) {
            double x = data->samples[i].features[j];
            if (x < scaler->minv[j]) scaler->minv[j] = x;
            if (x > scaler->maxv[j]) scaler->maxv[j] = x;
        }
    }
    return 0;
}

static int scale_features(const FeatureScaler *scaler, const double *raw, double *scaled) {
    for (int j = 0; j < FEATURE_COUNT; ++j) {
        double range = scaler->maxv[j] - scaler->minv[j];
        if (!isfinite(range) || range < 0) return 1;
        scaled[j] = range == 0 ? 0 : (raw[j] - scaler->minv[j]) / range;
        /* 测试值可超出训练集范围，不截断，也不重新拟合 scaler。 */
        if (!isfinite(scaled[j])) return 1;
    }
    return 0;
}

static double sigmoid(double z) {
    if (z >= 0) return 1.0 / (1.0 + exp(-z));
    double e = exp(z);
    return e / (1.0 + e);
}

static double predict_probability(const Model *model, const FeatureScaler *scaler,
                                  const double raw[FEATURE_COUNT]) {
    double scaled[FEATURE_COUNT], z = model->bias;
    if (!model->trained || scale_features(scaler, raw, scaled)) return -1;
    for (int j = 0; j < FEATURE_COUNT; ++j) z += model->weights[j] * scaled[j];
    return isfinite(z) ? sigmoid(z) : -1;
}

static int train_model(const Dataset *data, Model *model, FeatureScaler *scaler) {
    memset(model, 0, sizeof *model);
    if (fit_scaler(data, scaler)) return 1;
    printf("TRAIN count=%d steps=%d learning_rate=%.3f initial_weights=0\n",
           data->count, TRAIN_STEPS, LEARNING_RATE);
    for (int step = 0; step <= TRAIN_STEPS; ++step) {
        double gradient[FEATURE_COUNT] = {0}, gb = 0, loss = 0;
        for (int i = 0; i < data->count; ++i) {
            double x[FEATURE_COUNT], z = model->bias;
            if (scale_features(scaler, data->samples[i].features, x))
                return report_error("normalization failed", i + 2, "training");
            for (int j = 0; j < FEATURE_COUNT; ++j) z += model->weights[j] * x[j];
            if (!isfinite(z)) return report_error("training diverged", 0, "training");
            double y = data->samples[i].label, error = sigmoid(z) - y;
            /* 稳定的二元交叉熵，避免 log(0) 和 exp(z) 溢出。 */
            loss += fmax(z, 0) - z * y + log1p(exp(-fabs(z)));
            gb += error;
            for (int j = 0; j < FEATURE_COUNT; ++j) gradient[j] += error * x[j];
        }
        if (step % 1000 == 0)
            printf("LOSS step=%d value=%.12f\n", step, loss / data->count);
        if (step == TRAIN_STEPS) break;
        model->bias -= LEARNING_RATE * gb / data->count;
        for (int j = 0; j < FEATURE_COUNT; ++j)
            model->weights[j] -= LEARNING_RATE * gradient[j] / data->count;
    }
    for (int j = 0; j < FEATURE_COUNT; ++j) {
        if (!isfinite(model->weights[j])) return report_error("non-finite weight", 0, "training");
    }
    if (!isfinite(model->bias)) return report_error("non-finite bias", 0, "training");
    model->trained = 1;
    puts("TRAIN complete");
    return 0;
}

static int valid_model(const Model *model, const FeatureScaler *scaler) {
    if (!model->trained || !isfinite(model->bias)) return 0;
    Sample lo = {{0}, 0}, hi = {{0}, 0};
    for (int j = 0; j < FEATURE_COUNT; ++j) {
        if (!isfinite(model->weights[j]) || !isfinite(scaler->minv[j]) ||
            !isfinite(scaler->maxv[j]) || scaler->maxv[j] < scaler->minv[j]) return 0;
        lo.features[j] = scaler->minv[j];
        hi.features[j] = scaler->maxv[j];
    }
    return !validate_sample(&lo, 0, 0) && !validate_sample(&hi, 0, 0);
}

static int load_model(const char *path, Model *model, FeatureScaler *scaler) {
    char magic[32];
    int dimensions, failed = 0, trailing;
    Model candidate = {{0}, 0, 1};
    FeatureScaler candidate_scaler = {{0}, {0}};
    FILE *file = fopen(path, "r");
    /* 加载失败明确使模型不可用，不能继续使用旧模型冒充加载成功。 */
    memset(model, 0, sizeof *model);
    memset(scaler, 0, sizeof *scaler);
    if (!file) return report_error("cannot open model file", 0, path);
    if (fscanf(file, "%31s %d", magic, &dimensions) != 2 ||
        strcmp(magic, "TEACHMODEL_V1") || dimensions != FEATURE_COUNT) failed = 1;
    for (int j = 0; !failed && j < FEATURE_COUNT; ++j)
        if (fscanf(file, "%lf", &candidate.weights[j]) != 1) failed = 1;
    if (!failed && fscanf(file, "%lf", &candidate.bias) != 1) failed = 1;
    for (int j = 0; !failed && j < FEATURE_COUNT; ++j)
        if (fscanf(file, "%lf", &candidate_scaler.minv[j]) != 1) failed = 1;
    for (int j = 0; !failed && j < FEATURE_COUNT; ++j)
        if (fscanf(file, "%lf", &candidate_scaler.maxv[j]) != 1) failed = 1;
    if (!failed) {
        do { trailing = fgetc(file); } while (trailing != EOF && isspace((unsigned char)trailing));
        if (trailing != EOF || !valid_model(&candidate, &candidate_scaler)) failed = 1;
    }
    if (ferror(file)) failed = 1;
    if (fclose(file)) failed = 1;
    if (failed) return report_error("invalid or incomplete model", 0, path);
    *model = candidate;
    *scaler = candidate_scaler;
    return 0;
}

static int save_model(const char *path, const Model *model, const FeatureScaler *scaler) {
    if (!valid_model(model, scaler)) return report_error("model unavailable or invalid", 0, "model");
    FILE *file = fopen(path, "w");
    if (!file) return report_error("cannot write model file", 0, path);
    int failed = fprintf(file, "TEACHMODEL_V1\n%d\n", FEATURE_COUNT) < 0;
    for (int j = 0; j < FEATURE_COUNT; ++j)
        if (fprintf(file, "%.17g%c", model->weights[j], j == FEATURE_COUNT - 1 ? '\n' : ' ') < 0) failed = 1;
    if (fprintf(file, "%.17g\n", model->bias) < 0) failed = 1;
    for (int j = 0; j < FEATURE_COUNT; ++j)
        if (fprintf(file, "%.17g%c", scaler->minv[j], j == FEATURE_COUNT - 1 ? '\n' : ' ') < 0) failed = 1;
    for (int j = 0; j < FEATURE_COUNT; ++j)
        if (fprintf(file, "%.17g%c", scaler->maxv[j], j == FEATURE_COUNT - 1 ? '\n' : ' ') < 0) failed = 1;
    if (fclose(file)) failed = 1;
    return failed ? report_error("model write failed", 0, path) : 0;
}

static void show_summary(const Dataset *data) {
    int counts[2] = {0};
    if (validate_dataset(data)) return;
    for (int i = 0; i < data->count; ++i)
        if (data->has_labels) ++counts[data->samples[i].label];
    printf("DATASET count=%d has_labels=%d benign=%d suspicious=%d\n",
           data->count, data->has_labels, counts[0], counts[1]);
}

static int predict_dataset(const Dataset *data, const Model *model,
                           const FeatureScaler *scaler, double threshold) {
    if (validate_dataset(data)) return 1;
    if (!valid_model(model, scaler)) return report_error("model unavailable", 0, "model");
    puts("index,true_label,probability,pred_label");
    for (int i = 0; i < data->count; ++i) {
        double p = predict_probability(model, scaler, data->samples[i].features);
        if (p < 0) return report_error("non-finite prediction", i + 2, "prediction");
        printf("%d,", i + 1);
        if (data->has_labels) printf("%d,", data->samples[i].label); else printf("NA,");
        printf("%.17g,%d\n", p, p >= threshold);
    }
    return 0;
}

static int evaluate_model(const Dataset *data, const Model *model,
                          const FeatureScaler *scaler, double threshold, Metrics *metrics) {
    memset(metrics, 0, sizeof *metrics);
    if (validate_dataset(data)) return 1;
    if (!data->has_labels) return report_error("evaluation requires labels", 0, "dataset");
    if (!valid_model(model, scaler)) return report_error("model unavailable", 0, "model");
    for (int i = 0; i < data->count; ++i) {
        double p = predict_probability(model, scaler, data->samples[i].features);
        if (p < 0) return report_error("non-finite prediction", i + 2, "prediction");
        int predicted = p >= threshold, actual = data->samples[i].label;
        if (predicted && actual) ++metrics->tp;
        else if (!predicted && !actual) ++metrics->tn;
        else if (predicted) ++metrics->fp;
        else ++metrics->fn;
    }
    printf("METRICS threshold=%.2f count=%d TP=%d TN=%d FP=%d FN=%d accuracy=%.10f precision=",
           threshold, data->count, metrics->tp, metrics->tn, metrics->fp, metrics->fn,
           (double)(metrics->tp + metrics->tn) / data->count);
    if (metrics->tp + metrics->fp) printf("%.10f", (double)metrics->tp / (metrics->tp + metrics->fp));
    else printf("NA");
    printf(" recall=");
    if (metrics->tp + metrics->fn) printf("%.10f", (double)metrics->tp / (metrics->tp + metrics->fn));
    else printf("NA");
    putchar('\n');
    return 0;
}

#ifndef RECOGNIZER_TEST
static void show_notice(void) {
    puts("教学用途：仅处理合成 CSV 静态特征，不用于真实安全判断。");
    puts("标签 0 = 正常教学样本；标签 1 = 可疑教学样本。");
}

static int read_input(char *buffer, size_t size) {
    if (!fgets(buffer, (int)size, stdin)) return 1;
    if (!strchr(buffer, '\n') && !feof(stdin)) {
        int c;
        while ((c = getchar()) != '\n' && c != EOF) { }
        buffer[0] = '\0';
        (void)report_error("input line too long", 0, "input");
        return 2;
    }
    buffer[strcspn(buffer, "\r\n")] = '\0';
    return 0;
}

static int run_cli(int argc, char **argv) {
    Dataset data = {0};
    Model model = {{0}, 0, 0};
    FeatureScaler scaler = {{0}, {0}};
    Metrics metrics;
    double threshold = 0.5;
    if (argc == 4 && !strcmp(argv[1], "--train")) {
        if (load_dataset(argv[2], &data)) return 2;
        show_summary(&data);
        if (train_model(&data, &model, &scaler) || save_model(argv[3], &model, &scaler)) return 2;
        printf("MODEL saved=%s\n", argv[3]);
        return 0;
    }
    if ((argc == 4 || argc == 5) &&
        (!strcmp(argv[1], "--predict") || !strcmp(argv[1], "--evaluate"))) {
        if (argc == 5 && (parse_number(argv[4], &threshold) || threshold < 0 || threshold > 1))
            return report_error("threshold must be in [0,1]", 0, "threshold") + 1;
        if (load_model(argv[2], &model, &scaler) || load_dataset(argv[3], &data)) return 2;
        return (!strcmp(argv[1], "--predict") ?
                predict_dataset(&data, &model, &scaler, threshold) :
                evaluate_model(&data, &model, &scaler, threshold, &metrics)) ? 2 : 0;
    }
    fprintf(stderr, "Usage: recognizer --train CSV MODEL\n"
                    "       recognizer --predict MODEL CSV [THRESHOLD]\n"
                    "       recognizer --evaluate MODEL CSV [THRESHOLD]\n");
    return 2;
}

int main(int argc, char **argv) {
    if (argc > 1) return run_cli(argc, argv);
#ifdef _WIN32
    DWORD console_mode;
    UINT previous_output_cp = 0;
    /* 仅调整实际控制台的显示编码，退出时恢复；文件输出仍为 UTF-8。 */
    if (GetConsoleMode(GetStdHandle(STD_OUTPUT_HANDLE), &console_mode)) {
        previous_output_cp = GetConsoleOutputCP();
        if (!SetConsoleOutputCP(CP_UTF8))
            return report_error("cannot enable UTF-8 console output", 0, "console");
    }
#endif
    Dataset data = {0};
    Model model = {{0}, 0, 0};
    FeatureScaler scaler = {{0}, {0}};
    char input[512];
    double threshold = 0.5;
    show_notice();
    for (;;) {
        puts("\n========== 小型恶意代码识别器 =========="
             "\n1 读取 CSV       | 2 校验并显示摘要 | 3 加载模型"
             "\n4 训练模型       | 5 批量分类预测   | 6 评价模型"
             "\n7 保存模型       | 8 设置分类阈值   | 9 使用说明"
             "\n0 退出程序");
        printf("请选择菜单编号：");
        fflush(stdout);
        int read_status = read_input(input, sizeof input);
        if (read_status == 1) break;
        if (read_status) continue;
        double selection;
        if (parse_number(input, &selection) || selection < 0 || selection > 9 || floor(selection) != selection) {
            puts("菜单编号无效，请输入 0 到 9 的整数。");
            continue;
        }
        int action = (int)selection;
        if (action == 0) break;
        if (action == 1 || action == 3 || action == 7 || action == 8) {
            printf(action == 8 ? "请输入分类阈值（0 到 1）：" : "请输入文件路径：");
            fflush(stdout);
            read_status = read_input(input, sizeof input);
            if (read_status == 1) break;
            if (read_status) continue;
        }
        switch (action) {
        case 1:
            if (!load_dataset(input, &data)) {
                puts("CSV 读取成功。");
                show_summary(&data);
            }
            break;
        case 2: show_summary(&data); break;
        case 3: if (!load_model(input, &model, &scaler)) puts("模型加载成功。"); break;
        case 4: (void)train_model(&data, &model, &scaler); break;
        case 5:
            puts("分类结果：probability 为可疑概率，pred_label 为预测类别。");
            (void)predict_dataset(&data, &model, &scaler, threshold);
            break;
        case 6: {
            Metrics metrics;
            (void)evaluate_model(&data, &model, &scaler, threshold, &metrics);
            break;
        }
        case 7: if (!save_model(input, &model, &scaler)) puts("模型保存成功。"); break;
        case 8: {
            double value;
            if (parse_number(input, &value) || value < 0 || value > 1)
                (void)report_error("threshold must be in [0,1]", 0, "threshold");
            else { threshold = value; printf("当前分类阈值：%.6f\n", threshold); }
            break;
        }
        case 9: show_notice(); break;
        default: break;
        }
    }
#ifdef _WIN32
    fflush(stdout);
    if (previous_output_cp && !SetConsoleOutputCP(previous_output_cp))
        return report_error("cannot restore console output encoding", 0, "console");
#endif
    return 0;
}
#endif
