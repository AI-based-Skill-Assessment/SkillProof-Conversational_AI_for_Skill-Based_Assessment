# Face models on LFW: face-api.js, ArcFace, and their fusion

Generated 2026-12-12. All numbers are **measured** with the application's own pipelines on public data; nothing was estimated.

## Data and protocol

- **LFW View-2**, the standard 6000 pairs in 10 folds (same protocol as `BENCHMARK_RESULTS.md`). 67 pairs where face-api.js found no face in one image are skipped for every model, so all rows below use the **same 5933 pairs**.
- Image A of a pair is processed with the app's enrolment settings (TinyFaceDetector 224 / 0.25), image B with its live-check settings (320 / 0.15), as in the app.
- **face-api.js**: 128-d descriptors computed in a browser (Edge, WebGL) with the app's models; score = −L2 distance. This reproduces the earlier benchmark exactly (97.08%, EER 3.57%).
- **ArcFace**: the production pipeline (`app/core/arcface.py`): face-api.js box and 5 landmarks from the browser → similarity alignment to the standard 112×112 ArcFace template → DeepFace's ArcFace weights, input scaled to [−1, 1]; score = cosine similarity.
- **Fusion**: s = w·z(face-api) + (1−w)·z(ArcFace), each z-normalised with its impostor mean/SD. Normalisation, w and the decision threshold are fitted on 9 folds and tested on the 10th.

Scripts: `eval/benchmark/arcface_lfw.py`, `eval/benchmark/arcface_browser_crops.py`, `eval/benchmark/face_fusion.py`.

## Results (5933 pairs)

| Model | 10-fold accuracy | EER | FRR @ FAR 1% | FRR @ FAR 0.1% | AUC |
|---|---|---|---|---|---|
| face-api.js (current) | 97.08% | 3.57% | 4.75% | 13.33% | 0.9890 |
| ArcFace (production alignment) | 96.51% | 4.58% | 6.30% | 13.30% | 0.9819 |
| **Fusion, w chosen on training folds** | **97.51%** | **3.33%** | **4.18%** | **7.37%** | 0.9889 |
| Fusion, w = 0.5 fixed | 97.20% | 3.54% | 4.44% | 6.40% | 0.9877 |

Weights chosen per fold: 0.7 in 7 folds, 0.8 in 3; production uses **w = 0.7**.

**Operating point used by the app** (fusion, threshold 2.8631 = FAR 0.1% target on all pairs): FAR **0.07%**, FRR **7.37%**. For comparison, the previous rule (face-api.js distance < 0.48) on the same pairs: FAR 0.00%, FRR **34.31%**.

## What did not work (also measured)

| ArcFace pipeline | 10-fold acc / EER | Why |
|---|---|---|
| Server's old pipeline (stretch to 640×480, Haar crop, no alignment) | 90.88% / 10.67% | distorted, inconsistent crops |
| DeepFace OpenCV detector + alignment, default [0,1] input | 87.32% / 18.47% | inconsistent detection/alignment |

Alignment variants on folds 1–4 (2400 pairs), EER: 5-point full 68-landmark model 4.55%; 5-point tiny model 4.63%; eyes-only 4.88–4.97%; square box crop 6.82%. Alignment precision is therefore not the bottleneck.

## Implementation checks

- Browser crop (square 1.6× box, ≤224 px, JPEG q 0.85) vs aligning on the full image: ArcFace cosine 0.985–0.993 on 60 faces; crops are 7–11 KB.
- Server time per check (decode + align + ArcFace, CPU, Intel i5-1235U): median 478 ms, p95 558 ms — **only with `TF_ENABLE_ONEDNN_OPTS=0`**; with oneDNN enabled a single forward pass took 40–60 s on this CPU.

## Limitations (state these in the paper)

- LFW photos are not webcam frames; webcam error rates can differ in both directions. The pilot study's webcam data contains only face-api.js descriptors, so the fusion has **not** yet been validated on webcam data. With `RESEARCH_LOGGING=true` the app now logs ArcFace probes (modality `face_arc`) so the next study can measure it.
- The app compares against 3 enrolment poses (best match), the benchmark against 1 image; this lowers FRR and can slightly raise FAR.
- Threshold and normalisation were fitted on LFW; the reported 10-fold numbers use held-out folds, the production threshold uses all pairs.
