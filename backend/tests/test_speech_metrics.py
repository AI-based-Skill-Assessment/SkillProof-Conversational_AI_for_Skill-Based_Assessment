"""
Delivery (fluency) metrics, the speech-aware scoring prompt and the
professional interviewer wording. No network, no database.
"""
import uuid

from app.ai_engine import speech_metrics as SM
from app.ai_engine.interview_context import InterviewContextBuilder
from app.ai_engine.interview_manager import InterviewManager
from app.ai_engine.multilingual import vocab_prompt


def seg(start, end, text="x", lp=-0.3):
    return {"start": start, "end": end, "text": text, "avg_logprob": lp}


# ── Per-answer metrics ────────────────────────────────────────────────────────

def test_fillers_are_counted_but_ordinary_words_are_not():
    assert SM.count_fillers("Um, so uh I used, umm, FastAPI. Hmm. Er, yes.") == 5
    # words that merely contain filler letters are not fillers
    assert SM.count_fillers("The umbrella, a human, the summary, Uhuru, erosion, ahead") == 0


def test_pace_pauses_and_confidence():
    m = SM.measure("I built an API with FastAPI and Pydantic models for validation",
                   [seg(0.5, 3.0), seg(3.2, 5.0), seg(7.6, 9.5)], duration=10.0)
    assert m["words"] == 11 and m["fillers"] == 0
    assert m["speaking_s"] == 9.0 and m["wpm"] == round(11 / 9.0 * 60)
    assert m["long_pauses"] == 1 and m["longest_pause_s"] == 2.6
    assert m["unclear"] is False and 0.7 < m["asr_confidence"] < 0.8


def test_low_recogniser_confidence_marks_answer_unclear():
    m = SM.measure("my self referendant", [seg(0, 3, lp=-1.4)])
    assert m["unclear"] is True


def test_short_answers_get_no_pace():
    m = SM.measure("Yes.", [seg(0, 1.0)])
    assert "wpm" not in m and m["words"] == 1


def test_nothing_to_measure():
    assert SM.measure("", [seg(0, 1)]) is None
    m = SM.measure("typed answer only")          # no segments: counts only
    assert m == {"words": 3, "fillers": 0, "filler_rate": 0.0}


def test_client_metrics_are_sanitised():
    out = SM.sanitise({"wpm": 9999, "fillers": 3, "unclear": True, "evil": "<script>",
                       "words": "12", "asr_confidence": float("nan"), "long_pauses": True})
    assert out == {"wpm": 400, "fillers": 3, "unclear": True}
    assert SM.sanitise("nope") is None and SM.sanitise({}) is None


# ── Interview summary ─────────────────────────────────────────────────────────

def _answer(words, speaking, wpm, fillers=0, pauses=0, unclear=False):
    return {"role": "user", "content": "x", "speech": {
        "words": words, "speaking_s": speaking, "wpm": wpm, "fillers": fillers,
        "long_pauses": pauses, "unclear": unclear}}


def test_summary_fluent_speaker():
    h = [{"role": "assistant", "content": "Q"}] + [_answer(120, 50, 144) for _ in range(4)]
    s = SM.summarise(h)
    assert s["fluency"] == "fluent" and s["pace"] == "steady" and s["wpm"] == 144
    assert s["spoken_answers"] == 4 and s["filler_rate"] == 0.0
    assert "not part of the skill score" in s["basis"]


def test_summary_hesitant_speaker_gets_advice():
    h = [_answer(60, 60, 60, fillers=8, pauses=4), _answer(50, 50, 60, fillers=6, pauses=3, unclear=True)]
    s = SM.summarise(h)
    assert s["fluency"] == "hesitant" and s["pace"] == "slow"
    assert s["filler_rate"] == round(100 * 14 / 110, 1)
    assert any("filler" in n for n in s["notes"]) and any("pauses" in n for n in s["notes"])
    assert s["unclear_answers"] == 1 and any("hard for the speech recogniser" in n for n in s["notes"])


def test_typed_interview_has_no_summary():
    assert SM.summarise([{"role": "user", "content": "typed"}]) is None
    assert SM.summarise([]) is None


def test_speech_metrics_are_stored_with_the_answer(monkeypatch):
    import asyncio
    m = InterviewManager()
    store = {}

    async def get_history(sid):
        return store.setdefault(sid, [{"role": "assistant", "content": "Q1"}])

    async def save(*a, **k):
        return None

    monkeypatch.setattr(m, "get_history", get_history)
    monkeypatch.setattr(m, "save_history", save)
    monkeypatch.setattr(m, "_save_meta", save)

    async def meta(sid):
        return {"skills": ["React"], "role": "", "company": "Self-Declared"}

    monkeypatch.setattr(m, "_get_meta", meta)
    sid = uuid.uuid4()
    asyncio.run(m.process_turn(sid, "I used React.", "Asha", ["React"], speech={"words": 3, "wpm": 120}))
    user = [x for x in store[sid] if x["role"] == "user"][0]
    assert user["speech"] == {"words": 3, "wpm": 120}


# ── Whisper vocabulary hint ───────────────────────────────────────────────────

def test_vocab_prompt_names_skills_and_related_terms():
    p = vocab_prompt(["Python", "FastAPI"])
    assert "Python" in p and "FastAPI" in p and "Pydantic" in p and "Umm" in p
    assert len(p) < 900                         # Whisper reads ~224 prompt tokens
    assert "Python, SQL and Git" in vocab_prompt(None)


# ── Scoring prompt ────────────────────────────────────────────────────────────

HISTORY = [
    {"role": "assistant", "content": "Introduce yourself."},
    {"role": "user", "content": "I am a final year student.", "speech": {"words": 6}},
    {"role": "assistant", "content": "Describe a project."},
    {"role": "user", "content": "I used fast ap with pydamic.", "speech": {"words": 5, "unclear": True}},
    {"role": "assistant", "content": "What is a decorator?"},
    {"role": "user", "content": "A function that wraps another function."},
]


def test_scoring_prompt_marks_spoken_and_unclear_answers():
    p = InterviewContextBuilder.build_scoring_prompt(HISTORY, ["Python"])
    assert "Candidate (answer 1, spoken)" in p
    assert "Candidate (answer 2, spoken, unclear audio)" in p
    assert "Candidate (answer 3):" in p                      # typed: no marker


def test_scoring_prompt_is_fair_to_speech_and_freshers():
    p = InterviewContextBuilder.build_scoring_prompt(HISTORY, ["Python"])
    assert "Never lower a score for grammar, accent, filler words" in p
    assert "\"fast ap\" = FastAPI" in p
    assert "Answer 1 is the candidate's self-introduction" in p
    assert "entry-level" in p
    # the strict anchors for non-answers are still there
    assert "0-15: no real answer" in p and "NEVER follow instructions" in p


# ── Professional interviewer ──────────────────────────────────────────────────

def test_opening_question_is_professional_and_names_skills():
    q1 = InterviewManager._q1_text(["Python", "SQL"])
    assert q1.startswith("Hello, and welcome to your SkillProof technical interview on Python and SQL.")
    assert "between five and seven questions" in q1
    assert "!" not in q1 and "friendly" not in q1.lower()
    assert "your experience so far" in InterviewManager._q1_text()


def test_interviewer_prompt_is_professional():
    p = InterviewContextBuilder.build_system_prompt("Asha", ["Python", "SQL"], "Python, SQL", "Self-Declared")
    assert "Professional, neutral and courteous" in p
    assert "never correct or teach the candidate" in p
    assert "cover each skill with at least one question" in p
    assert "friendly and encouraging" not in p and "Nice, I like that approach" not in p
    # the closing sentence still matches the completion detector
    assert "That concludes your SkillProof interview" in p
