"""
eval/benchmark/arcface_browser_crops.py
ArcFace on LFW View-2 using the PRODUCTION pipeline (app/core/arcface.py):
face-api.js (browser) finds the face and its 5 landmarks, the server aligns
and embeds. Same pairs and protocol as the face-api.js row of
BENCHMARK_RESULTS.md: image A with the enrolment detector settings, image B
with the live-check settings.

usage:
  python -m eval.benchmark.arcface_browser_crops <lfw dir> <pairs.txt> <boxes.json> <work dir>
boxes.json: {"/data/lfw/Name/Name_0001.jpg": {"enrol": {"box", "score", "five"} | null, "probe": ...}}
(produced by running face-api.js on the images in a browser).
"""
import argparse
import json
import os
import time
from datetime import datetime

os.environ.setdefault("TF_ENABLE_ONEDNN_OPTS", "0")

import cv2  # noqa: E402
import numpy as np  # noqa: E402

from app.core import arcface  # noqa: E402
from eval import metrics as M  # noqa: E402
from eval.benchmark.arcface_lfw import cosine, read_pairs, summarise  # noqa: E402

# face-api.js on the same pairs (docs/paper/benchmark/BENCHMARK_RESULTS.md, commit 7985fe7)
FACEAPI = {"eer": 0.0357, "acc10": 0.9708, "acc10_sd": 0.0052, "frr_far1": 0.0475, "frr_far01": 0.1333,
           "auc": 0.9890, "missing_pairs": 67}


def url(name, n):
    return f"/data/lfw/{name}/{name}_{n:04d}.jpg"


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("lfw_dir"); ap.add_argument("pairs"); ap.add_argument("boxes"); ap.add_argument("work_dir")
    ap.add_argument("--only-extracted", action="store_true",
                    help="quick check: use only pairs whose images already have boxes")
    args = ap.parse_args(argv)
    os.makedirs(args.work_dir, exist_ok=True)
    boxes = json.load(open(args.boxes))
    pairs = read_pairs(args.pairs)
    for k, p in enumerate(pairs):
        p["fold"] = k // 600
    if args.only_extracted:
        pairs = [p for p in pairs if url(*p["a"]) in boxes and url(*p["b"]) in boxes]

    need = sorted({(url(*p["a"]), "enrol") for p in pairs} | {(url(*p["b"]), "probe") for p in pairs})
    cache_file = os.path.join(args.work_dir, "arcface_browser.json")
    cache = json.load(open(cache_file)) if os.path.exists(cache_file) else {}
    todo = [(u, m) for u, m in need if f"{m}|{u}" not in cache]
    print(f"{len(pairs)} pairs, {len(need)} (image, mode) crops, {len(todo)} to embed", flush=True)
    t0 = time.time()
    for k, (u, mode) in enumerate(todo, 1):
        if u not in boxes:
            continue                                    # not extracted yet: don't cache a fake "no face"
        det = boxes[u].get(mode)
        if not det:
            cache[f"{mode}|{u}"] = None                 # face-api found no face
        else:
            img = cv2.imread(os.path.join(args.lfw_dir, *u[len("/data/lfw/"):].split("/")))
            cache[f"{mode}|{u}"] = arcface.embed_aligned(arcface.align(img, det["five"]))
        if k % 250 == 0 or k == len(todo):
            rate = k / (time.time() - t0)
            print(f"  {k}/{len(todo)}, {rate:.1f}/s, ~{(len(todo) - k) / rate / 60:.0f} min left", flush=True)
            json.dump(cache, open(cache_file, "w"))

    rows, missing = [], 0
    for p in pairs:
        a, b = cache.get(f"enrol|{url(*p['a'])}"), cache.get(f"probe|{url(*p['b'])}")
        if not a or not b:
            missing += 1
            continue
        rows.append({"fold": p["fold"], "same": p["same"], "score": cosine(a, b)})
    res = summarise(rows) | {"missing_pairs": missing}
    g = [r["score"] for r in rows if r["same"]]; i = [r["score"] for r in rows if not r["same"]]
    res["operating_points"] = {f"{t:.2f}": M.rates_at(g, i, t) for t in (0.25, 0.30, 0.35, 0.40, 0.45)}
    out = {"generated": datetime.now().isoformat(timespec="seconds"), "arcface_browser": res, "faceapi_reference": FACEAPI}
    json.dump(out, open(os.path.join(args.work_dir, "arcface_browser_results.json"), "w"), indent=2, default=float)
    print(json.dumps(out, indent=2, default=float))


if __name__ == "__main__":
    main()
