/* 模块测试和独立参考值核验；从项目根目录执行。 */
#define RECOGNIZER_TEST
#include "../recognizer.c"

static int passed = 0, failed = 0;
static void check(int condition, const char *name) {
    printf("%s %s\n", condition ? "PASS" : "FAIL", name);
    if (condition) ++passed; else ++failed;
}

static void write_fixture(const char *path, const char *text) {
    FILE *file = fopen(path, "w");
    if (!file || fputs(text, file) == EOF || fclose(file)) {
        fprintf(stderr, "Cannot create fixture: %s\n", path);
        exit(2);
    }
}

int main(void) {
    Dataset data = {0}, train = {0}, test = {0};
    Model model = {{0}, 0, 0}, restored = {{0}, 0, 0};
    FeatureScaler scaler = {{0}, {0}}, restored_scaler = {{0}, {0}};
    const char *files[] = {
        "T01_does_not_exist.csv", "T02_empty.csv", "T03_invalid_label.csv",
        "T04_byte00_over1.csv", "T05_byteff_negative.csv", "T06_nonnumeric.csv",
        "T07_missing_column.csv", "T08_negative_size.csv", "T09_exceeds_capacity.csv",
        "T10_bad_model.txt", "T11_nonfinite.csv", "T12_entropy_over8.csv",
        "T13_extra_column.csv", "T14_fractional_string_count.csv", "T15_missing_field.csv",
        "T16_invalid_header.csv", "T17_valid_edge.csv", "T18_non_integer_label.csv",
        "T19_blank_line.csv", "T20_extra_whitespace.csv"
    };
    for (int i = 0; i < 20; ++i) {
        char path[256], name[256];
        snprintf(path, sizeof path, "data/invalid/%s", files[i]);
        int status = i == 9 ? load_model(path, &model, &scaler) : load_dataset(path, &data);
        int accepted = i == 16 || i == 19;
        snprintf(name, sizeof name, "T%02d %s expected=%s", i + 1, files[i], accepted ? "accept" : "reject");
        check((status == 0) == accepted, name);
        if (!accepted) check(i == 9 ? !model.trained : data.count == 0,
                             i == 9 ? "failed_model_is_unavailable" : "failed_CSV_has_no_partial_data");
    }
    check(!load_dataset("data/sample.csv", &data) && data.count == 8 && data.has_labels,
          "sample_has_8_labeled_rows");
    show_summary(&data);
    check(predict_probability(&model, &scaler, data.samples[0].features) < 0,
          "reject_prediction_before_model_available");
    check(save_model("results/invalid_untrained_model.txt", &model, &scaler) != 0,
          "reject_saving_unavailable_model");
    check(!load_model("reference_model.txt", &model, &scaler), "load_reference_model");
    FILE *expected = fopen("sample_expected.csv", "r");
    if (!expected) return 2;
    char header[128];
    if (!fgets(header, sizeof header, expected)) return 2;
    double max_error = 0;
    int good = 1;
    for (int i = 0; i < data.count; ++i) {
        int index, label, predicted;
        double probability;
        if (fscanf(expected, "%d,%d,%lf,%d", &index, &label, &probability, &predicted) != 4) {
            good = 0; break;
        }
        double actual = predict_probability(&model, &scaler, data.samples[i].features);
        double error = fabs(actual - probability);
        if (error > max_error) max_error = error;
        if (index != i + 1 || label != data.samples[i].label || error > 1e-9 ||
            (actual >= 0.5) != predicted) good = 0;
    }
    fclose(expected);
    printf("REFERENCE max_probability_error=%.17g tolerance=1e-9\n", max_error);
    check(good, "all_8_reference_probabilities_and_labels_match");
    check(!save_model("models/reference_roundtrip.txt", &model, &scaler) &&
          !load_model("models/reference_roundtrip.txt", &restored, &restored_scaler),
          "save_load_reference_model");
    double max_delta = 0;
    for (int i = 0; i < data.count; ++i) {
        double before = predict_probability(&model, &scaler, data.samples[i].features);
        double after = predict_probability(&restored, &restored_scaler, data.samples[i].features);
        if (fabs(before - after) > max_delta) max_delta = fabs(before - after);
    }
    printf("ROUNDTRIP max_probability_delta=%.17g tolerance=1e-12\n", max_delta);
    check(max_delta <= 1e-12, "reference_roundtrip_prediction_consistency");
    check(memcmp(model.weights, restored.weights, sizeof model.weights) == 0 &&
          model.bias == restored.bias && memcmp(&scaler, &restored_scaler, sizeof scaler) == 0,
          "all_weights_bias_scaler_roundtrip_exactly");
    double outside[FEATURE_COUNT], scaled[FEATURE_COUNT];
    memcpy(outside, scaler.maxv, sizeof outside);
    outside[0] += 1000;
    check(!scale_features(&scaler, outside, scaled) && scaled[0] > 1,
          "do_not_clamp_above_training_range");
    memcpy(outside, scaler.minv, sizeof outside);
    outside[0] -= 1000;
    check(!scale_features(&scaler, outside, scaled) && scaled[0] < 0,
          "do_not_clamp_below_training_range");
    FeatureScaler constant = {{1, 1, 1, 1, 1}, {1, 1, 1, 1, 1}};
    check(!scale_features(&constant, outside, scaled) && scaled[0] == 0 && scaled[4] == 0,
          "constant_feature_maps_to_zero");
    check(sigmoid(-1000) == 0 && sigmoid(1000) == 1 && sigmoid(0) == 0.5,
          "sigmoid_extreme_values_are_finite");
    double number;
    check(parse_number("1abc", &number) && parse_number("inf", &number) &&
          parse_number("1e999", &number) && parse_number("", &number),
          "reject_garbage_infinity_overflow_empty_token");
    check(!parse_number(" 0.5 ", &number) && number == 0.5,
          "accept_surrounding_numeric_whitespace");
    write_fixture("results/header_only.csv",
                  "file_size,string_count,entropy,byte_00_ratio,byte_ff_ratio,label\n");
    check(load_dataset("results/header_only.csv", &data) != 0, "reject_header_only_dataset");
    write_fixture("results/negative_label.csv",
                  "file_size,string_count,entropy,byte_00_ratio,byte_ff_ratio,label\n1,1,1,0,0,-1\n");
    check(load_dataset("results/negative_label.csv", &data) != 0, "reject_negative_label");
    write_fixture("results/nonfinite_model.txt",
                  "TEACHMODEL_V1\n5\nnan 0 0 0 0\n0\n0 0 0 0 0\n1 1 1 1 1\n");
    check(load_model("results/nonfinite_model.txt", &model, &scaler) != 0 && !model.trained,
          "reject_nonfinite_model_and_clear_previous_model");
    write_fixture("results/reversed_scaler.txt",
                  "TEACHMODEL_V1\n5\n0 0 0 0 0\n0\n2 0 0 0 0\n1 1 1 1 1\n");
    check(load_model("results/reversed_scaler.txt", &model, &scaler) != 0,
          "reject_reversed_scaler_range");
    check(!load_dataset("data/predict.csv", &data) && data.count == 20 && !data.has_labels,
          "load_20_unlabeled_prediction_rows");
    check(train_model(&data, &model, &scaler) != 0 && !model.trained,
          "reject_training_without_labels");
    Metrics metrics;
    check(!load_model("reference_model.txt", &model, &scaler), "reload_reference_model");
    check(evaluate_model(&data, &model, &scaler, 0.5, &metrics) != 0,
          "reject_evaluation_without_labels");
    check(!predict_dataset(&data, &model, &scaler, 0.5), "predict_unlabeled_dataset");
    check(!load_dataset("data/train.csv", &train) && train.count == 160, "training_dataset_count");
    check(!load_dataset("data/test.csv", &test) && test.count == 60, "test_dataset_count");
    Dataset original = train;
    check(!train_model(&train, &model, &scaler), "full_batch_training_completes");
    check(memcmp(&train, &original, sizeof train) == 0, "training_preserves_raw_features");
    FeatureScaler before_evaluation = scaler;
    check(!evaluate_model(&test, &model, &scaler, 0.5, &metrics) &&
          metrics.tp + metrics.tn + metrics.fp + metrics.fn == 60,
          "held_out_test_metrics_account_for_all_60_rows");
    check(memcmp(&before_evaluation, &scaler, sizeof scaler) == 0,
          "evaluation_does_not_refit_scaler");
    check(!save_model("models/trained_roundtrip.txt", &model, &scaler) &&
          !load_model("models/trained_roundtrip.txt", &restored, &restored_scaler),
          "trained_model_roundtrip");
    max_delta = 0;
    for (int i = 0; i < test.count; ++i) {
        double delta = fabs(predict_probability(&model, &scaler, test.samples[i].features) -
                            predict_probability(&restored, &restored_scaler, test.samples[i].features));
        if (delta > max_delta) max_delta = delta;
    }
    printf("TRAINED_ROUNDTRIP max_probability_delta=%.17g\n", max_delta);
    check(max_delta <= 1e-12, "trained_model_all_60_roundtrip_predictions_match");
    Dataset tiny = {0};
    tiny.count = 2; tiny.has_labels = 1;
    tiny.samples[0] = (Sample){{100, 1, 1, 0, 0}, 0};
    tiny.samples[1] = (Sample){{100, 1, 7, 0, 0}, 1};
    check(!train_model(&tiny, &model, &scaler) &&
          predict_probability(&model, &scaler, tiny.samples[0].features) < 0.1 &&
          predict_probability(&model, &scaler, tiny.samples[1].features) > 0.9,
          "training_learns_known_two_point_problem_with_constant_features");
    printf("TEST_SUMMARY passed=%d failed=%d\n", passed, failed);
    return failed ? 1 : 0;
}
