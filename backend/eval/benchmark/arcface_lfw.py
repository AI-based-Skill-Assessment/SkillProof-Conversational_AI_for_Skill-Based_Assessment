"""
eval/benchmark/arcface_lfw.py
Server-side ArcFace (DeepFace) on LFW View-2 — the same 6000 pairs and metrics
as the face-api.js row in docs/paper/benchmark/BENCHMARK_RESULTS.md, so the two
face models can be compared directly.

Two ways of producing the ArcFace embedding are measured:
  app_pipeline  the code the server has today (app/core/face_verifier.py):
                bicubic upscale to 640x480, Haar-cascade crop, no alignment
  aligned       DeepFace's own detection + eye alignment (detector "opencv")

usage (needs deepface + tensorflow + opencv):
  python -m eval.benchmark.arcface_lfw <lfw dir> <pairs.txt> <work dir> [--limit-pairs N]
Embeddings are cached in <work dir>, so a re-run only computes missing images.
"""
import argparse
import json
import os
import sys
import time
from datetime import datetime

# TensorFlow's oneDNN kernels made one ArcFace forward pass take 40-60 s on an
# Intel i5-1235U (hybrid P/E cores) instead of ~0.3 s. Must be set before TF loads.
os.environ.setdefault("TF_ENABLE_ONEDNN_OPTS", "0")
os.environ.setdefault("TF_CPP_MIN_LOG_LEVEL", "2")

import numpy as np

from eval import metrics as M

APP_THRESHOLD = 0.40     # app accepts an ArcFace match when cosine similarity >= 0.40


def read_pairs(path):
    pairs = []
    with open(path, encoding="utf-8") as fh:
        fh.readline()                                   # "10 300"
        for line in fh:
            p = line.split()
            if len(p) == 3:
                pairs.append({"a": (p[0], int(p[1])), "b": (p[0], int(p[2])), "same": True})
            elif len(p) == 4:
                pairs.append({"a": (p[0], int(p[1])), "b": (p[2], int(p[3])), "same": False})
    return pairs


def img_path(lfw_dir, name, n):
    return os.path.join(lfw_dir, name, f"{name}_{n:04d}.jpg")


def cosine(a, b):
    a, b = np.asarray(a, float), np.asarray(b, float)
    return float(a @ b / (np.linalg.norm(a) * np.linalg.norm(b) + 1e-12))


def embedder(variant):
    import cv2
    from deepface import DeepFace
    if variant == "app_pipeline":
        from app.core.face_verifier import BackendFaceVerifier
        v = BackendFaceVerifier()

        def run(path):
            img = cv2.imread(path)
            return v.extract_arcface_embedding(v.process_low_res_pipeline(img))
        return run

    def run(path):
        res = DeepFace.represent(img_path=path, model_name="ArcFace", detector_backend="opencv",
                                 align=True, enforce_detection=False)
        return [float(x) for x in res[0]["embedding"]]
    return run


def embed_all(variant, paths, work_dir):
    cache_file = os.path.join(work_dir, f"arcface_{variant}.json")
    cache = json.load(open(cache_file)) if os.path.exists(cache_file) else {}
    todo = [p for p in paths if p not in cache]
    if todo:
        run = embedder(variant)
        t0 = time.time()
        for k, p in enumerate(todo, 1):
            try:
                cache[p] = run(p)
            except Exception as exc:      # count as "no face", like the face-api benchmark
                cache[p] = None
                print(f"  [{variant}] failed on {os.path.basename(p)}: {exc}", flush=True)
            if k % 200 == 0 or k == len(todo):
                rate = k / (time.time() - t0)
                print(f"  [{variant}] {k}/{len(todo)} images, {rate:.1f}/s, "
                      f"~{(len(todo) - k) / max(rate, 1e-9) / 60:.0f} min left", flush=True)
                json.dump(cache, open(cache_file, "w"))
    return cache


def tenfold(rows):
    accs = []
    for f in range(10):
        train = [r for r in rows if r["fold"] != f]
        test = [r for r in rows if r["fold"] == f]
        s = np.array([r["score"] for r in train]); l = np.array([r["same"] for r in train])
        best_t, best = None, -1
        for t in np.unique(s):
            acc = np.mean((s >= t) == l)
            if acc > best:
                best_t, best = t, acc
        ts = np.array([r["score"] for r in test]); tl = np.array([r["same"] for r in test])
        accs.append(float(np.mean((ts >= best_t) == tl)))
    return float(np.mean(accs)), float(np.std(accs))


def summarise(rows):
    g = [r["score"] for r in rows if r["same"]]
    i = [r["score"] for r in rows if not r["same"]]
    e, et = M.eer(g, i)
    at_app = M.rates_at(g, i, APP_THRESHOLD)
    f1 = M.threshold_at_far(g, i, 0.01)
    f01 = M.threshold_at_far(g, i, 0.001)
    acc, sd = tenfold(rows) if len({r["fold"] for r in rows}) == 10 else (float("nan"), float("nan"))
    return {"genuine": len(g), "impostor": len(i), "eer": e, "eer_threshold": et, "auc": M.auc(g, i),
            "far_app": at_app["far"], "frr_app": at_app["frr"],
            "frr_far1": f1.get("frr"), "thr_far1": f1.get("threshold"), "frr_far01": f01.get("frr"),
            "acc10": acc, "acc10_sd": sd}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("lfw_dir"); ap.add_argument("pairs"); ap.add_argument("work_dir")
    ap.add_argument("--limit-pairs", type=int, default=0, help="quick test on the first N pairs of each fold")
    ap.add_argument("--variants", default="app_pipeline,aligned")
    args = ap.parse_args(argv)
    os.makedirs(args.work_dir, exist_ok=True)

    pairs = read_pairs(args.pairs)
    for k, p in enumerate(pairs):
        p["fold"] = k // 600
    if args.limit_pairs:
        # each fold lists 300 same-person pairs then 300 different-person pairs
        pairs = [p for k, p in enumerate(pairs) if k % 300 < args.limit_pairs]
    paths = sorted({img_path(args.lfw_dir, *p[x]) for p in pairs for x in ("a", "b")})
    print(f"{len(pairs)} pairs, {len(paths)} images", flush=True)

    results = {}
    for variant in args.variants.split(","):
        emb = embed_all(variant, paths, args.work_dir)
        rows, missing = [], 0
        for p in pairs:
            a, b = emb.get(img_path(args.lfw_dir, *p["a"])), emb.get(img_path(args.lfw_dir, *p["b"]))
            if not a or not b:
                missing += 1
                continue
            rows.append({"fold": p["fold"], "same": p["same"], "score": cosine(a, b)})
        results[variant] = summarise(rows) | {"missing_pairs": missing}
        print(variant, json.dumps(results[variant], default=float), flush=True)

    json.dump({"generated": datetime.now().isoformat(timespec="seconds"), "pairs": len(pairs), "results": results},
              open(os.path.join(args.work_dir, "arcface_results.json"), "w"), indent=2, default=float)


if __name__ == "__main__":
    main()
