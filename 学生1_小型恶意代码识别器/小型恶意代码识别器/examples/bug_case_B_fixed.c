/* 修复教师案例 B：模型与训练集 scaler 一起持久化。 */
#include <math.h>
#include <stdio.h>
typedef struct { double w, bias; } Model;
typedef struct { double minv, maxv; } FeatureScaler;
static double predict(Model m, FeatureScaler s, double raw) {
    double norm = s.maxv == s.minv ? 0 : (raw - s.minv) / (s.maxv - s.minv);
    return 1 / (1 + exp(-(m.w * norm + m.bias)));
}
int main(void) {
    Model original = {2, -1}, restored = {0};
    FeatureScaler train_scaler = {50, 100}, restored_scaler = {0};
    const char *path = "results/bug_case_B_fixed_model.txt";
    FILE *file = fopen(path, "w");
    if (!file) return 2;
    int failed = fprintf(file, "%.17g %.17g %.17g %.17g\n", original.w,
                         original.bias, train_scaler.minv, train_scaler.maxv) < 0;
    if (fclose(file)) failed = 1;
    if (failed) return 2;
    file = fopen(path, "r");
    if (!file) return 2;
    failed = fscanf(file, "%lf %lf %lf %lf", &restored.w, &restored.bias,
                    &restored_scaler.minv, &restored_scaler.maxv) != 4;
    if (fclose(file)) failed = 1;
    if (failed) return 2;
    double before = predict(original, train_scaler, 90), after = predict(restored, restored_scaler, 90);
    printf("prediction_before=%.10f\nprediction_after=%.10f\nabsolute_delta=%.17g\n",
           before, after, fabs(before - after));
    return fabs(before - after) <= 1e-12 ? 0 : 1;
}
