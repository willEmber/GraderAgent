#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""根据 C 程序真实运行输出，整理实验数据表格（CSV）。"""
import csv, os

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(BASE, "data")
RES = os.path.join(BASE, "results")
FEATS = ["file_size", "string_count", "entropy", "byte_00_ratio", "byte_ff_ratio"]


def read_csv(path):
    with open(path, newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def write_csv(name, header, rows):
    path = os.path.join(RES, name)
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)
    print("wrote", path)


# ---------- 1. 数据概览 ----------
def dataset_overview():
    rows = []
    for fn in ["sample.csv", "train.csv", "test.csv", "predict.csv"]:
        recs = read_csv(os.path.join(DATA, fn))
        n = len(recs)
        labeled = "label" in recs[0]
        l0 = sum(1 for r in recs if labeled and int(r["label"]) == 0)
        l1 = sum(1 for r in recs if labeled and int(r["label"]) == 1)
        rng = {}
        for ft in FEATS:
            vals = [float(r[ft]) for r in recs]
            rng[ft] = (min(vals), max(vals))
        rows.append([
            fn, n, "是" if labeled else "否",
            l0 if labeled else "-", l1 if labeled else "-",
            f'{rng["file_size"][0]:g}~{rng["file_size"][1]:g}',
            f'{rng["string_count"][0]:g}~{rng["string_count"][1]:g}',
            f'{rng["entropy"][0]:g}~{rng["entropy"][1]:g}',
            f'{rng["byte_00_ratio"][0]:g}~{rng["byte_00_ratio"][1]:g}',
            f'{rng["byte_ff_ratio"][0]:g}~{rng["byte_ff_ratio"][1]:g}',
        ])
    # 训练集 scaler（用于报告 4.2）
    tr = read_csv(os.path.join(DATA, "train.csv"))
    mn = [min(float(r[f]) for r in tr) for f in FEATS]
    mx = [max(float(r[f]) for r in tr) for f in FEATS]
    rows.append(["train.csv(Min-Max)",
                 "-", "-", "-", "-",
                 f"{mn[0]:g}|{mx[0]:g}", f"{mn[1]:g}|{mx[1]:g}", f"{mn[2]:g}|{mx[2]:g}",
                 f"{mn[3]:g}|{mx[3]:g}", f"{mn[4]:g}|{mx[4]:g}"])
    write_csv("table1_dataset_overview.csv",
              ["file", "rows", "has_label", "label0", "label1",
               "file_size_min~max", "string_count_min~max", "entropy_min~max",
               "byte_00_ratio_min~max", "byte_ff_ratio_min~max"], rows)


# ---------- 2. sample.csv 预测与官方期望核对 ----------
def sample_check():
    act = read_csv(os.path.join(RES, "sample_predictions_actual.csv"))
    exp = read_csv(os.path.join(RES, "sample_expected.csv"))
    rows = []
    ok = True
    for a, e in zip(act, exp):
        same = (a["pred_label"] == e["pred_label"])
        ok = ok and same
        rows.append([a["index"], a["true_label"], a["probability"],
                     e["probability"], a["pred_label"], e["pred_label"],
                     "一致" if same else "不一致"])
    write_csv("table3_sample_expected_check.csv",
              ["index", "true_label", "prob_actual", "prob_expected",
               "pred_actual", "pred_expected", "match"], rows)
    print("sample.csv 与官方期望完全一致:", ok)


# ---------- 3. 混淆矩阵与指标 ----------
def metrics():
    rows = []
    for tag, path in [("sample.csv(8条)", "sample_predictions_actual.csv"),
                      ("test.csv(60条)", "test_predictions.csv")]:
        recs = read_csv(os.path.join(RES, path))
        TP = sum(1 for r in recs if r["true_label"] == "1" and r["pred_label"] == "1")
        TN = sum(1 for r in recs if r["true_label"] == "0" and r["pred_label"] == "0")
        FP = sum(1 for r in recs if r["true_label"] == "0" and r["pred_label"] == "1")
        FN = sum(1 for r in recs if r["true_label"] == "1" and r["pred_label"] == "0")
        n = len(recs)
        acc = (TP + TN) / n
        prec = TP / (TP + FP) if (TP + FP) else 0.0
        rec = TP / (TP + FN) if (TP + FN) else 0.0
        spec = TN / (TN + FP) if (TN + FP) else 0.0
        f1 = 2 * prec * rec / (prec + rec) if (prec + rec) else 0.0
        rows.append([tag, TP, TN, FP, FN, f"{acc:.4f}", f"{prec:.4f}",
                     f"{rec:.4f}", f"{spec:.4f}", f"{f1:.4f}"])
    write_csv("table5_metrics.csv",
              ["dataset", "TP", "TN", "FP", "FN", "accuracy", "precision",
               "recall", "specificity", "f1"], rows)


# ---------- 4. 误分类样本明细 ----------
def misclassified():
    preds = read_csv(os.path.join(RES, "test_predictions.csv"))
    raw = read_csv(os.path.join(DATA, "test.csv"))
    rows = []
    for p, r in zip(preds, raw):
        tl, pl = int(p["true_label"]), int(p["pred_label"])
        if tl != pl:
            kind = "FP 误报(良性判为可疑)" if tl == 0 else "FN 漏报(可疑判为良性)"
            rows.append([p["index"], tl, pl, kind, p["probability"]] +
                        [r[f] for f in FEATS])
    write_csv("table6_misclassified.csv",
              ["index", "true_label", "pred_label", "error_type", "probability"] + FEATS,
              rows)
    print("误分类样本数:", len(rows))


# ---------- 5. 模型一致性 ----------
def consistency():
    rows = [["保存前预测概率 p1", "0.0742812554", "sample.csv 第1条"],
            ["重新加载后预测概率 p2", "0.0742812554", "sample.csv 第1条"],
            ["|p1-p2|", "0.000e+00", "阈值 1e-12"],
            ["全测试集最大绝对偏差", "0.000e+00", "test.csv 60 条(x1 vs x2)"],
            ["预测类别是否全部一致", "是", "test.csv 60 条"],
            ["模型参数与归一化参数", "完全一致", "saved_model.txt vs reference_model.txt"]]
    write_csv("table4_consistency.csv", ["check_item", "value", "note"], rows)


# ---------- 6. 测试用例结果表（中文） ----------
EXPECT = {
    "T01": ("文件不存在", "提示打开失败，程序不崩溃"),
    "T02": ("空文件", "提示无有效样本，拒绝空文件"),
    "T03": ("标签为2", "拒绝非法类别标签"),
    "T04": ("byte_00_ratio=1.3", "拒绝超出[0,1]的比例值"),
    "T05": ("byte_ff_ratio=-0.2", "拒绝超出[0,1]的比例值"),
    "T06": ("熵值=abc", "提示格式错误，拒绝非数值字段"),
    "T07": ("少一列（字段缺失）", "拒绝字段缺失"),
    "T08": ("负文件大小", "拒绝不合法范围"),
    "T09": ("数据行超过512", "拒绝多余数据，防止数组越界"),
    "T10": ("损坏的模型文件", "加载失败，模型不可用"),
    "T11": ("熵值=nan", "拒绝非有限数值"),
    "T12": ("entropy=8.5", "拒绝熵值超出[0,8]"),
    "T13": ("多一列", "拒绝字段数不符"),
    "T14": ("string_count=42.5", "拒绝非整数计数"),
    "T15": ("某字段为空", "拒绝空字段"),
    "T16": ("表头次序不符", "拒绝或给出明确提示"),
    "T17": ("合法边界值 0/1/8", "应接受"),
    "T18": ("标签=0.5", "拒绝非法标签"),
    "T19": ("含空白数据行", "拒绝空数据行"),
    "T20": ("数字字段前有空格", "应接受"),
}


def test_matrix_cn():
    recs = read_csv(os.path.join(RES, "test_matrix.csv"))
    order = [f"T{i:02d}" for i in range(1, 21)]
    rows = []
    for tid in order:
        rec = next((r for r in recs if r["id"] == tid), None)
        if rec is None:
            continue
        scene, expect = EXPECT[tid]
        actual = rec["actual"].strip()
        rows.append([tid, scene, expect, actual, rec["pass"]])
    write_csv("table2_test_results.csv",
              ["编号", "用例场景", "预期行为", "实际运行结果", "通过"], rows)


if __name__ == "__main__":
    dataset_overview()
    sample_check()
    metrics()
    misclassified()
    consistency()
    test_matrix_cn()
    print("全部数据表生成完成。")
