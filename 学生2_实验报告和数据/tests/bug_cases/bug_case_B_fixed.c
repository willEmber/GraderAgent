/*
 * 问题B 修正版：模型持久化时一并保存/恢复训练阶段的 FeatureScaler
 * 修正点：save 写出 {w, bias, min, max}，load 全部读回；不再用错误的默认 scaler。
 * 编译：gcc -std=c11 -Wall -Wextra -pedantic bug_case_B_fixed.c -lm -o bug_case_B_fixed
 */
#include <math.h>
#include <stdio.h>
typedef struct { double w, bias; } Model;
typedef struct { double minv, maxv; } FeatureScaler;

static double predict(Model m, FeatureScaler s, double raw) {
    double norm = (s.maxv == s.minv) ? 0.0 : (raw - s.minv) / (s.maxv - s.minv);
    return 1.0 / (1.0 + exp(-(m.w * norm + m.bias)));
}

/* 修正：权重、偏置与归一化参数一起保存 */
static int save_fixed(const char *path, Model m, FeatureScaler s) {
    FILE *f = fopen(path, "w");
    if (!f) return -1;
    fprintf(f, "%.17g %.17g %.17g %.17g\n", m.w, m.bias, s.minv, s.maxv);
    return fclose(f);
}
/* 修正：一并读回 scaler */
static int load_fixed(const char *path, Model *m, FeatureScaler *s) {
    FILE *f = fopen(path, "r");
    if (!f) return -1;
    int ok = fscanf(f, "%lf %lf %lf %lf", &m->w, &m->bias, &s->minv, &s->maxv) == 4;
    fclose(f);
    return ok ? 0 : -1;
}

int main(void) {
    Model original = {2.0, -1.0}, restored = {0};
    FeatureScaler train_scaler = {50.0, 100.0}, restored_scaler = {0};
    double x = 90.0;
    double before = predict(original, train_scaler, x);
    if (save_fixed("bug_case_B_temp_model.txt", original, train_scaler) ||
        load_fixed("bug_case_B_temp_model.txt", &restored, &restored_scaler))
        return 1;
    double after = predict(restored, restored_scaler, x);
    printf("prediction_before=%.10f\nprediction_after=%.10f\n", before, after);
    printf("abs_diff=%.3e\n", fabs(before - after));
    printf("CONSISTENT=%s\n", fabs(before - after) < 1e-12 ? "true" : "false");
    remove("bug_case_B_temp_model.txt");
    return 0;
}
