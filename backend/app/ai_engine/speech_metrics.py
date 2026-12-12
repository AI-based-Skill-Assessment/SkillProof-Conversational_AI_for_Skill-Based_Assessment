"""
Spoken-answer delivery metrics (fluency), measured from Whisper's timestamps.

Per answer:  speaking pace (words per minute), filler words ("um", "uh"),
long pauses, and how confident the speech recogniser was.
Per interview: the same, summarised for the report's "Communication" section.

These describe HOW the candidate spoke, never WHAT they know: they are shown
next to the skill scores and are never part of them. Accent, grammar and
English level are not measured. Many candidates speak English as a second
language, and a recogniser's mistakes are not the candidate's.

Thresholds (indicative, not a test):
- Pace: conversational English is roughly 120-160 wpm; under 90 wpm or over
  180 wpm is noticeably slow or fast.
- Fillers per 100 words and pauses of 2 s or more per minute are the two most
  used markers of hesitation in fluency research (speech rate, filled and
  silent pauses).
- Transcription confidence: Whisper's own decoder treats an average log
  probability below -1.0 as a failed decode; such answers are marked "unclear"
  so the grader does not read misheard words as wrong answers.
"""
from __future__ import annotations

import math
import re
from statistics import median
from typing import Any, Dict, Iterable, List, Optional

LONG_PAUSE_SECS = 2.0
UNCLEAR_LOGPROB = -1.0
MIN_SPAN_FOR_PACE = 4.0          # seconds of speech needed before a pace is meaningful

_FILLER = re.compile(r"\b(?:u+m+|u+h+m*|e+r+m+|e+r+|a+h+|h+m+|m+h*m+)\b", re.IGNORECASE)
_WORD = re.compile(r"[^\W_]+(?:['’+#.\-][^\W_]+)*", re.UNICODE)


def _get(obj: Any, key: str, default=None):
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


def count_words(text: str) -> int:
    return len(_WORD.findall(text or ""))


def count_fillers(text: str) -> int:
    return len(_FILLER.findall(text or ""))


def measure(text: str, segments: Optional[Iterable[Any]] = None,
            duration: Optional[float] = None) -> Optional[Dict[str, Any]]:
    """
    Metrics for one spoken answer. `segments` are Whisper verbose_json segments
    (start, end, avg_logprob). Returns None when there is nothing to measure.
    """
    text = (text or "").strip()
    if not text:
        return None
    segs = []
    for s in segments or []:
        try:
            start, end = float(_get(s, "start")), float(_get(s, "end"))
        except (TypeError, ValueError):
            continue
        if end > start:
            segs.append((start, end, _get(s, "avg_logprob"), str(_get(s, "text", "") or "")))
    segs.sort()

    words = count_words(text)
    fillers = count_fillers(text)
    out: Dict[str, Any] = {
        "words": words,
        "fillers": fillers,
        "filler_rate": round(100.0 * fillers / words, 1) if words else 0.0,
    }
    try:
        if duration is not None and float(duration) > 0:
            out["duration_s"] = round(float(duration), 1)
    except (TypeError, ValueError):
        pass

    if segs:
        span = segs[-1][1] - segs[0][0]
        gaps = [b[0] - a[1] for a, b in zip(segs, segs[1:])]
        long_gaps = [g for g in gaps if g >= LONG_PAUSE_SECS]
        out["speaking_s"] = round(span, 1)
        out["long_pauses"] = len(long_gaps)
        out["longest_pause_s"] = round(max(gaps), 1) if gaps else 0.0
        if span >= MIN_SPAN_FOR_PACE:
            out["wpm"] = round(words / span * 60.0)
        # Duration-weighted mean log probability of the recognised text
        weighted = [(e - s, lp) for s, e, lp, _ in segs if isinstance(lp, (int, float)) and math.isfinite(lp)]
        total = sum(w for w, _ in weighted)
        if total > 0:
            mean_lp = sum(w * lp for w, lp in weighted) / total
            out["asr_confidence"] = round(math.exp(mean_lp), 2)
            out["unclear"] = mean_lp < UNCLEAR_LOGPROB
    return out


def sanitise(raw: Any) -> Optional[Dict[str, Any]]:
    """Keep only known numeric fields from a client-supplied metrics object."""
    if not isinstance(raw, dict):
        return None
    out: Dict[str, Any] = {}
    for key, lo, hi in (("words", 0, 5000), ("fillers", 0, 5000), ("filler_rate", 0, 100),
                        ("duration_s", 0, 600), ("speaking_s", 0, 600), ("long_pauses", 0, 500),
                        ("longest_pause_s", 0, 600), ("wpm", 0, 400), ("asr_confidence", 0, 1)):
        v = raw.get(key)
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
            continue
        out[key] = max(lo, min(hi, round(float(v), 2)))
    if isinstance(raw.get("unclear"), bool):
        out["unclear"] = raw["unclear"]
    return out or None


def _pace_label(wpm: Optional[float]) -> Optional[str]:
    if wpm is None:
        return None
    if wpm < 90:
        return "slow"
    if wpm > 180:
        return "fast"
    return "steady"


def summarise(history: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """Interview-level delivery summary from the transcript's per-answer metrics."""
    answers = [m.get("speech") for m in history or []
               if m.get("role") == "user" and isinstance(m.get("speech"), dict)]
    if not answers:
        return None
    words = sum(a.get("words", 0) for a in answers)
    fillers = sum(a.get("fillers", 0) for a in answers)
    speaking = sum(a.get("speaking_s", 0) for a in answers)
    pauses = sum(a.get("long_pauses", 0) for a in answers)
    paces = [a["wpm"] for a in answers if isinstance(a.get("wpm"), (int, float))]
    unclear = sum(1 for a in answers if a.get("unclear"))

    wpm = round(median(paces)) if paces else None
    filler_rate = round(100.0 * fillers / words, 1) if words else 0.0
    pauses_per_min = round(pauses / (speaking / 60.0), 1) if speaking >= 30 else None

    hesitation = 0
    if filler_rate > 6:
        hesitation += 1
    if pauses_per_min is not None and pauses_per_min > 2:
        hesitation += 1
    if wpm is not None and wpm < 90:
        hesitation += 1
    fluency = ("fluent", "mostly fluent", "hesitant", "hesitant")[hesitation]

    notes = []
    if wpm is not None:
        notes.append({"slow": "Spoke slowly; a slightly quicker pace sounds more confident.",
                      "fast": "Spoke quickly; slowing down a little makes answers easier to follow.",
                      "steady": "Speaking pace was comfortable to follow."}[_pace_label(wpm)])
    if filler_rate > 6:
        notes.append("Frequent filler words (um, uh); a short silent pause works better than a filler.")
    if pauses_per_min is not None and pauses_per_min > 2:
        notes.append("Several long pauses mid-answer; outlining the answer first (what, how, result) helps.")
    if unclear:
        notes.append(f"{unclear} answer(s) were hard for the speech recogniser to hear; a quieter room "
                     f"or headset microphone helps.")

    return {
        "spoken_answers": len(answers),
        "words": words,
        "speaking_minutes": round(speaking / 60.0, 1),
        "wpm": wpm,
        "pace": _pace_label(wpm),
        "filler_rate": filler_rate,
        "long_pauses_per_min": pauses_per_min,
        "unclear_answers": unclear,
        "fluency": fluency,
        "notes": notes,
        "basis": "Measured from the audio timestamps. Describes delivery only and is not part of the skill score.",
    }
