"""
eval/benchmark/face_fusion.py
face-api.js vs ArcFace vs both combined, on the SAME LFW View-2 pairs.

Inputs (both produced from the app's own pipelines):
  faceapi.json   {"/data/lfw/..jpg": {"enrol": {"descriptor": [128]}, "probe": {...}}}   (browser)
  arcface.json   {"enrol|/data/lfw/..jpg": [512], "probe|...": [512]}                    (arcface_browser_crops.py cache)
Pair protocol as before: image A with enrolment settings, image B with live-check settings.

Scores: face-api = -L2 distance, ArcFace = cosine. Fusion = w*z(face-api) + (1-w)*z(ArcFace),
each z-normalised with the impostor mean/SD. To avoid optimism, the z-norm statistics,
the weight w and the decision threshold are fitted on 9 folds and tested on the 10th.

usage: python -m eval.benchmark.face_fusion <pairs.txt> <faceapi.json> <arcface.json> <out.json>
"""
import json
import sys

import numpy as np

from eval import metrics as M
from eval.benchmark.arcface_lfw import cosine, read_pairs

WEIGHTS = [round(0.1 * k, 1) for k in range(11)]


def url(name, n):
    return f"/data/lfw/{name}/{name}_{n:04d}.jpg"


def load_rows(pairs_file, faceapi_file, arcface_file):
    fa = json.load(open(faceapi_file))
    arc = json.load(open(arcface_file))
    rows, missing = [], 0
    for k, p in enumerate(read_pairs(pairs_file)):
        a, b = url(*p["a"]), url(*p["b"])
        fa_a = ((fa.get(a) or {}).get("enrol") or {}).get("descriptor")
        fa_b = ((fa.get(b) or {}).get("probe") or {}).get("descriptor")
        ar_a, ar_b = arc.get(f"enrol|{a}"), arc.get(f"probe|{b}")
        if not (fa_a and fa_b and ar_a and ar_b):
            missing += 1
            continue
        rows.append({
            "fold": k // 600, "same": p["same"],
            "faceapi": -float(np.linalg.norm(np.asarray(fa_a) - np.asarray(fa_b))),
            "arcface": cosine(ar_a, ar_b),
        })
    return rows, missing


def znorm(train, key):
    imp = np.array([r[key] for r in train if not r["same"]])
    return float(imp.mean()), float(imp.std() or 1.0)


def fused(rows, w, zf, za):
    return [w * (r["faceapi"] - zf[0]) / zf[1] + (1 - w) * (r["arcface"] - za[0]) / za[1] for r in rows]


def best_threshold(scores, labels):
    best_t, best = None, -1
    for t in np.unique(scores):
        acc = np.mean((scores >= t) == labels)
        if acc > best:
            best_t, best = t, acc
    return best_t


def tenfold(rows, scorer):
    """scorer(train_rows) -> function(rows) -> scores. Returns (mean acc, sd, chosen params per fold)."""
    accs, params = [], []
    for f in range(10):
        train = [r for r in rows if r["fold"] != f]
        test = [r for r in rows if r["fold"] == f]
        score_fn, info = scorer(train)
        t = best_threshold(np.array(score_fn(train)), np.array([r["same"] for r in train]))
        accs.append(float(np.mean((np.array(score_fn(test)) >= t) == np.array([r["same"] for r in test]))))
        params.append(info)
    return float(np.mean(accs)), float(np.std(accs)), params


def single(key):
    return lambda train: (lambda rs: [r[key] for r in rs], key)


def fusion_scorer(train):
    zf, za = znorm(train, "faceapi"), znorm(train, "arcface")
    labels = [r["same"] for r in train]
    best_w, best_e = None, 2.0
    for w in WEIGHTS:
        s = fused(train, w, zf, za)
        e, _ = M.eer([x for x, l in zip(s, labels) if l], [x for x, l in zip(s, labels) if not l])
        if e < best_e:
            best_w, best_e = w, e
    return (lambda rs: fused(rs, best_w, zf, za)), best_w


def pooled(rows, scores):
    g = [s for s, r in zip(scores, rows) if r["same"]]
    i = [s for s, r in zip(scores, rows) if not r["same"]]
    e, _ = M.eer(g, i)
    return {"eer": e, "auc": M.auc(g, i),
            "frr_far1": M.threshold_at_far(g, i, 0.01)["frr"],
            "frr_far01": M.threshold_at_far(g, i, 0.001)["frr"]}


def main(argv=None):
    pairs_file, faceapi_file, arcface_file, out_file = (argv or sys.argv[1:])[:4]
    rows, missing = load_rows(pairs_file, faceapi_file, arcface_file)
    print(f"{len(rows)} pairs with both models ({missing} skipped: a face was not found)")

    res = {}
    for name, scorer, scores in [
        ("face-api.js", single("faceapi"), [r["faceapi"] for r in rows]),
        ("ArcFace", single("arcface"), [r["arcface"] for r in rows]),
    ]:
        acc, sd, _ = tenfold(rows, scorer)
        res[name] = pooled(rows, scores) | {"acc10": acc, "acc10_sd": sd}

    acc, sd, ws = tenfold(rows, fusion_scorer)
    zf, za = znorm(rows, "faceapi"), znorm(rows, "arcface")
    w_all = max(set(ws), key=ws.count)
    res["Fusion (w chosen on training folds)"] = pooled(rows, fused(rows, w_all, zf, za)) | {
        "acc10": acc, "acc10_sd": sd, "weights_per_fold": ws, "w": w_all}
    res["Fusion (w = 0.5, fixed)"] = pooled(rows, fused(rows, 0.5, zf, za)) | {
        "acc10": tenfold(rows, lambda tr: ((lambda rs, a=znorm(tr, "faceapi"), b=znorm(tr, "arcface"): fused(rs, 0.5, a, b)), 0.5))[0]}

    print(f"{'model':38} {'10-fold acc':>12} {'EER':>7} {'FRR@FAR1%':>10} {'FRR@FAR0.1%':>12} {'AUC':>7}")
    for k, v in res.items():
        print(f"{k:38} {v['acc10']:12.2%} {v['eer']:7.2%} {v['frr_far1']:10.2%} {v['frr_far01']:12.2%} {v['auc']:7.4f}")
    json.dump({"pairs": len(rows), "skipped": missing, "results": res, "znorm_all": {"faceapi": zf, "arcface": za}},
              open(out_file, "w"), indent=2, default=float)


if __name__ == "__main__":
    main()
