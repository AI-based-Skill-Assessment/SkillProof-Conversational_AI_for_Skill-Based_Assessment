"""
eval/face_rules.py
Replay recorded interview face checks through different decision rules.

Answers: "with threshold T and N-bad-checks-in-a-row, how many GENUINE
interviews get a false face-mismatch incident, and how fast is an impostor
caught?" Reads the database (biometric_probes, RESEARCH_LOGGING=true) and never
writes to it.

Run from backend/:
    python -m eval.face_rules --impostor-sessions eval_results/impostors.csv

Pilot result (Dec 2026, 14 genuine sessions / 896 checks, 1 impostor session /
85 checks): 2-in-a-row at 0.48 flagged 8/14 genuine sessions, 3-in-a-row 5/14;
both caught the impostor (3rd vs 4th check). The remaining 4 flagged sessions
(2 people) failed most checks all interview long: a face-model limitation that
no threshold or streak rule separates from the impostor.
"""
import argparse
import csv
import statistics
from collections import defaultdict

from app.repositories.biometric_repo import compute_min_face_distance
from eval.data import load_db


def incidents(dists, threshold, in_a_row):
    """(number of incidents, index of the first one) for 'in_a_row bad checks in a row'."""
    n = streak = 0
    first = None
    for i, d in enumerate(dists):
        streak = streak + 1 if d >= threshold else 0
        if streak == in_a_row:
            n += 1
            first = first or i + 1
    return n, first


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--impostor-sessions", help="CSV session_id,true_subject for deliberate impostor sessions")
    ap.add_argument("--thresholds", default="0.48,0.50,0.52")
    ap.add_argument("--in-a-row", default="2,3,4")
    args = ap.parse_args(argv)

    imp = {}
    if args.impostor_sessions:
        imp = {r["session_id"].strip(): r["true_subject"].strip()
               for r in csv.DictReader(open(args.impostor_sessions, encoding="utf-8-sig"))}
    ds = load_db(impostor_sessions=imp)

    sessions = defaultdict(list)
    for p in sorted((p for p in ds.probes if p.modality == "face" and p.session), key=lambda p: p.time):
        tpl = ds.templates.get(p.claimed, {}).get("face")
        if tpl:
            sessions[p.session].append((compute_min_face_distance(p.embedding, tpl), p.claimed != p.subject))

    genuine = {s: [d for d, _ in v] for s, v in sessions.items() if not any(a for _, a in v)}
    attack = {s: [d for d, a in v if a] for s, v in sessions.items() if any(a for _, a in v)}
    print(f"Genuine sessions: {len(genuine)} ({sum(map(len, genuine.values()))} checks); "
          f"impostor sessions: {len(attack)} ({sum(map(len, attack.values()))} checks)\n")

    print(f"| Rule | Genuine sessions flagged | False incidents | Impostor sessions caught | Caught at check # |")
    print(f"|---|---|---|---|---|")
    for t in (float(x) for x in args.thresholds.split(",")):
        for k in (int(x) for x in args.in_a_row.split(",")):
            g = [incidents(d, t, k) for d in genuine.values()]
            a = [incidents(d, t, k) for d in attack.values()]
            print(f"| distance >= {t:.2f}, {k} in a row | {sum(1 for n, _ in g if n)}/{len(g)} | {sum(n for n, _ in g)} "
                  f"| {sum(1 for n, _ in a if n)}/{len(a)} | {', '.join(str(f) for _, f in a)} |")

    print("\nPer genuine session (distance to the registered face; lower = more alike):")
    for s, d in sorted(genuine.items(), key=lambda kv: -statistics.median(kv[1])):
        print(f"  {s[:8]}  checks={len(d):3}  failing at 0.48={sum(x >= 0.48 for x in d) / len(d):6.1%}  "
              f"median={statistics.median(d):.3f}")


if __name__ == "__main__":
    main()
