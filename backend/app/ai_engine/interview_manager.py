import json
from uuid import UUID
from typing import List, Dict, Tuple, Any, Optional
from datetime import datetime

from app.database import get_redis
from app.ai_engine.groq_client import GroqClient, GroqUnavailable
from app.ai_engine.interview_context import InterviewContextBuilder


class ScoringUnavailable(Exception):
    """AI scoring could not be completed right now; nothing should be saved."""

# Fixed question indices
_Q1_INDEX = 0   # "Tell me about yourself"
_Q2_INDEX = 1   # "What did you learn from {role} at {company}?"
_MAX_QUESTIONS = 7   # Hard ceiling (Q1 through Q7)
_MIN_QUESTIONS = 5   # Minimum before AI can close the interview


class InterviewManager:
    def __init__(self) -> None:
        self.groq = GroqClient()
        self.context_builder = InterviewContextBuilder()

    # ------------------------------------------------------------------ #
    # Redis helpers                                                         #
    # ------------------------------------------------------------------ #
    def _history_key(self, session_id: UUID) -> str:
        return f"interview:{session_id}:history"

    def _meta_key(self, session_id: UUID) -> str:
        return f"interview:{session_id}:meta"

    async def get_history(self, session_id: UUID) -> List[Dict[str, Any]]:
        """Retrieve full chat history from Redis."""
        try:
            redis = get_redis()
            data = await redis.get(self._history_key(session_id))
            return json.loads(data) if data else []
        except Exception:
            return []

    async def save_history(self, session_id: UUID, history: List[Dict[str, Any]]) -> None:
        redis = get_redis()
        await redis.setex(self._history_key(session_id), 3600, json.dumps(history))

    async def _save_meta(self, session_id: UUID, meta: Dict[str, Any]) -> None:
        try:
            redis = get_redis()
            await redis.setex(self._meta_key(session_id), 3600, json.dumps(meta))
        except Exception:
            pass

    async def _get_meta(self, session_id: UUID) -> Dict[str, Any]:
        try:
            redis = get_redis()
            data = await redis.get(self._meta_key(session_id))
            return json.loads(data) if data else {}
        except Exception:
            return {}

    # ------------------------------------------------------------------ #
    # Fixed question builders                                               #
    # ------------------------------------------------------------------ #
    @staticmethod
    def _skill_list(skills=None) -> str:
        skills = [s for s in (skills or []) if s]
        if not skills:
            return ""
        return ", ".join(skills[:-1]) + f" and {skills[-1]}" if len(skills) > 1 else skills[0]

    @classmethod
    def _q1_text(cls, skills=None) -> str:
        topic = cls._skill_list(skills)
        about = f" on {topic}" if topic else ""
        return (
            f"Hello, and welcome to your SkillProof technical interview{about}. "
            f"I will ask you between five and seven questions, and the interview takes about ten to fifteen minutes. "
            f"Please answer in your own words, and feel free to take a moment to think before you answer. "
            f"To begin, please introduce yourself briefly: your education or current role, "
            f"and your experience{(' with ' + topic) if topic else ' so far'}."
        )

    @staticmethod
    def _q2_text(role: str, company: str, skills=None) -> str:
        # Self-declared skill assessments have no real internship/company,
        # so don't ask about "your python internship at Self-Declared".
        if not company or company.strip().lower() in ("self-declared", "self declared", "the organisation"):
            skills = [s for s in (skills or []) if s]
            if skills and (role or "").strip().lower() != ", ".join(skills).lower():
                # e.g. placement drives: role "Graduate Engineer Trainee", skills [Python, SQL].
                # Ask about the skills, not "a project where you used Graduate Engineer Trainee".
                skill_list = InterviewManager._skill_list(skills)
                role_part = f" for the {role.strip()} role" if (role or "").strip() else ""
                return (
                    f"Thank you. This assessment{role_part} covers {skill_list}. "
                    f"Please describe a project or task where you used {skills[0]}: "
                    f"what problem it solved, what you built, and what your own part in it was."
                )
            skill_str = role or "the skill you are being assessed on"
            return (
                f"Thank you. This assessment is for {skill_str}. "
                f"Please describe a project or task where you used {skill_str}: "
                f"what problem it solved, what you built, and what your own part in it was."
            )
        role_str    = role    or "your internship role"
        company_str = company or "your organisation"
        return (
            f"Thank you. Please describe the work you did during your {role_str} internship at {company_str}: "
            f"the main project or tasks, the tools you used, and what you learned from them."
        )

    # ------------------------------------------------------------------ #
    # Public API                                                            #
    # ------------------------------------------------------------------ #
    async def start_interview(
        self,
        session_id: UUID,
        candidate_name: str,
        skills: List[str],
        role: str = "",
        company: str = ""
    ) -> str:
        """
        Returns Q1 ('Tell me about yourself').
        Persists meta-context (role, company, skills) for follow-up generation.
        """
        # If already started, return the first assistant message
        history = await self.get_history(session_id)
        if history:
            first_assistant = next(
                (m["content"] for m in history if m["role"] == "assistant"), None
            )
            if first_assistant:
                return first_assistant

        # Persist session context for process_turn to use later
        await self._save_meta(session_id, {
            "candidate_name": candidate_name,
            "skills": skills,
            "role": role,
            "company": company,
            "ai_question_count": 0   # counts only AI-generated follow-ups (Q3+)
        })

        q1 = self._q1_text(skills)
        history = [{"role": "assistant", "content": q1, "timestamp": datetime.utcnow().isoformat()}]
        await self.save_history(session_id, history)
        return q1

    async def process_turn(
        self,
        session_id: UUID,
        candidate_message: str,
        candidate_name: str,
        skills: List[str],
        role: str = "",
        company: str = "",
        original_text: Optional[str] = None,
        answer_language: Optional[str] = None,
        speech: Optional[Dict[str, Any]] = None,
    ) -> Tuple[str, bool]:
        """
        Drives the interview forward:
          - After Q1 answer → send hardcoded Q2
          - After Q2 answer → Groq generates Q3-Q7 dynamically
          - When total questions reach _MAX_QUESTIONS OR Groq signals done → complete
        """
        history = await self.get_history(session_id)
        meta    = await self._get_meta(session_id)

        # Use persisted context if callers omit params
        if not meta:
            await self._save_meta(session_id, {
                "candidate_name": candidate_name,
                "skills": skills,
                "role": role,
                "company": company,
                "ai_question_count": 0
            })
            meta = await self._get_meta(session_id)

        eff_role    = meta.get("role", role) or role or "Software Development"
        eff_company = meta.get("company", company) or company or "the organisation"
        eff_skills  = meta.get("skills") or skills or ["General Skills"]

        # Append candidate reply. For Tamil-English answers `content` is the
        # English translation (used for questions and scoring) and `original`
        # is what the candidate said, kept so reviewers can check the translation.
        entry = {
            "role": "user",
            "content": candidate_message,
            "timestamp": datetime.utcnow().isoformat()
        }
        if original_text and original_text != candidate_message:
            entry["original"] = original_text
            entry["language"] = answer_language or "ta-en"
        if speech:
            entry["speech"] = speech     # delivery metrics; never used for the skill score
        history.append(entry)

        # Count assistant messages already sent (= questions asked so far)
        questions_asked = sum(1 for m in history if m["role"] == "assistant")

        # ---- HARDCODED Q2 (sent after user answers Q1) ---- #
        if questions_asked == _Q2_INDEX:
            q2 = self._q2_text(eff_role, eff_company, meta.get("skills") or skills)
            history.append({"role": "assistant", "content": q2, "timestamp": datetime.utcnow().isoformat(),
                            "source": "fixed", "gen_ms": 0})
            await self.save_history(session_id, history)
            return q2, False

        # ---- HARD CEILING: max questions reached ---- #
        if questions_asked >= _MAX_QUESTIONS:
            closing = (
                "Thank you for your time. That concludes your SkillProof interview. Your responses are now being evaluated."
            )
            history.append({"role": "assistant", "content": closing, "timestamp": datetime.utcnow().isoformat(),
                            "source": "fixed", "gen_ms": 0})
            await self.save_history(session_id, history)
            return closing, True

        # ---- AI-GENERATED Q3-Q7 ---- #
        # Build messages for Groq: system prompt + full conversation so far
        system_prompt = self.context_builder.build_system_prompt(
            candidate_name=meta.get("candidate_name", candidate_name),
            skills=eff_skills,
            role=eff_role,
            company=eff_company
        )

        # Convert history to Groq message format (exclude timestamps)
        groq_messages = [{"role": "system", "content": system_prompt}]
        for h in history:
            groq_messages.append({"role": h["role"], "content": h["content"]})

        # Measured generation time for this question (evaluation: per-question latency)
        import time as _time
        _t0 = _time.perf_counter()
        # Retry through Groq's per-minute token limit instead of silently falling
        # back to a canned simulated question (happened once in the pilot study)
        ai_response = await self.groq.chat_completion(groq_messages, retries=2)
        gen_ms = round((_time.perf_counter() - _t0) * 1000)
        prompt_chars = sum(len(m["content"]) for m in groq_messages)

        # Detect if AI signalled interview completion
        completion_signals = [
            "concludes your skillproof interview",
            "that concludes",
            "interview is now complete",
            "evaluation is complete",
            "your responses are now being evaluated"
        ]
        is_complete = any(sig in ai_response.lower() for sig in completion_signals)

        # Also force complete if we've hit the minimum and AI hasn't closed yet at max
        if questions_asked + 1 >= _MAX_QUESTIONS and not is_complete:
            is_complete = True

        history.append({
            "role": "assistant", "content": ai_response, "timestamp": datetime.utcnow().isoformat(),
            "source": "simulated" if getattr(self.groq, "last_simulated", False) else "ai",
            "gen_ms": gen_ms, "prompt_chars": prompt_chars,
            "model": getattr(self.groq, "last_model", None),
        })

        # Update AI question count
        meta["ai_question_count"] = meta.get("ai_question_count", 0) + 1
        await self._save_meta(session_id, meta)
        await self.save_history(session_id, history)

        return ai_response, is_complete

    @staticmethod
    def parse_answer_feedback(raw_items: Any, history: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """
        Turn the model's answer_feedback (keyed by answer number) into entries
        holding the REAL question and answer from the transcript, so the report
        never shows text the model invented or paraphrased.
        """
        # Pair each candidate answer with the AI message that came before it
        pairs = []
        last_question = ""
        for turn in history or []:
            if turn.get("role") == "assistant":
                last_question = str(turn.get("content", ""))
            elif turn.get("role") == "user":
                pairs.append((last_question, str(turn.get("content", ""))))

        def _text(v, limit):
            return " ".join(str(v or "").split())[:limit]

        out, seen = [], set()
        for item in raw_items if isinstance(raw_items, list) else []:
            if not isinstance(item, dict):
                continue
            try:
                n = int(item.get("answer_number"))
            except (TypeError, ValueError):
                continue
            if n < 1 or n > len(pairs) or n in seen:
                continue
            seen.add(n)
            rating = str(item.get("rating", "")).lower()
            if rating not in ("strong", "partial", "weak"):
                rating = "partial"
            points = item.get("strong_answer_points") or []
            if isinstance(points, str):
                points = [points]
            question, answer = pairs[n - 1]
            out.append({
                "answer_number": n,
                "question": _text(question, 1000),
                "answer": _text(answer, 2000),
                "rating": rating,
                "feedback": _text(item.get("feedback"), 600),
                "strong_answer_points": [_text(p, 240) for p in points if str(p).strip()][:5],
            })
        out.sort(key=lambda x: x["answer_number"])
        return out

    async def evaluate_interview(
        self, 
        session_id: UUID, 
        skills: List[str], 
        history: Optional[List[Dict[str, Any]]] = None
    ) -> Dict[str, Any]:
        """Score the full transcript using Groq LLM."""
        if not history:
            history = await self.get_history(session_id)
        
        if not history:
            # Fallback to database interview session transcript if Redis was cleared
            from app.database import async_session_factory
            from app.repositories import session_repo
            try:
                async with async_session_factory() as db:
                    s_obj = await session_repo.get_session(db, session_id)
                    if s_obj and s_obj.interview and s_obj.interview.transcript:
                        history = s_obj.interview.transcript
            except Exception as db_e:
                print(f"[InterviewManager] DB transcript fallback warning: {db_e}")

        if not history:
            return {"scores": []}

        meta = await self._get_meta(session_id)
        active_skills = meta.get("skills") or skills or ["General Software Development"]

        scoring_prompt = self.context_builder.build_scoring_prompt(history, active_skills)

        scoring_messages = [
            {"role": "system", "content": "You are a database compiler. Output only valid JSON objects. No formatting blocks."},
            {"role": "user", "content": scoring_prompt}
        ]

        # Low temperature: grading should be consistent, not creative.
        # Larger token budget: per-answer feedback makes the JSON long, and a
        # truncated reply can't be parsed.
        # Retries ride out Groq's per-minute token limit. With a configured key,
        # failures raise instead of falling back to simulated scores.
        try:
            raw = await self.groq.chat_completion(
                scoring_messages, temperature=0.1, max_tokens=4000,
                retries=4, allow_simulation=not self.groq.enabled,
            )
        except GroqUnavailable as e:
            raise ScoringUnavailable(str(e)) from e

        # Robust JSON extraction from LLM response
        import re
        cleaned = raw.strip()
        match = re.search(r'\{.*\}', cleaned, re.DOTALL)
        if match:
            cleaned = match.group(0)

        try:
            parsed = json.loads(cleaned)
            raw_scores = parsed.get("scores", [])
            # Support if LLM returned a single object instead of array
            if isinstance(raw_scores, dict):
                raw_scores = [raw_scores]
            elif not isinstance(raw_scores, list) and isinstance(parsed, list):
                raw_scores = parsed

            normalized_scores = []
            for item in raw_scores:
                if not isinstance(item, dict):
                    continue
                skill_n = item.get("skill_name") or (active_skills[0] if active_skills else "General Skill")
                
                # The prompt asks for 0-100. Don't "rescale" small numbers: a
                # genuine 4/100 for a non-answer used to become 80 (4 x 20).
                def norm_score(val, default):
                    try:
                        return round(max(0.0, min(100.0, float(val))), 1)
                    except (ValueError, TypeError):
                        return default

                # Missing numbers must not be filled with generous defaults
                spec = norm_score(item.get("specificity_score"), None)
                depth = norm_score(item.get("depth_score"), None)
                cons = norm_score(item.get("consistency_score"), None)
                present = [v for v in (spec, depth, cons) if v is not None]
                llm_overall = norm_score(item.get("overall_skill_score"), None)
                if not present and llm_overall is None:
                    continue  # no usable score for this skill
                fill = round(sum(present) / len(present), 1) if present else llm_overall
                spec = fill if spec is None else spec
                depth = fill if depth is None else depth
                cons = fill if cons is None else cons
                # The overall skill score is computed by the system, not chosen by
                # the LLM: S_j = (specificity + depth + consistency) / 3. This makes
                # the published scoring equation exactly what the code does.
                overall = round((spec + depth + cons) / 3.0, 1)

                # Match the model's skill name back to the assessed skill list
                # (it sometimes adds punctuation or changes case)
                clean = str(skill_n).strip().rstrip(".:;,").strip()
                skill_n = next((s for s in active_skills if s.lower() == clean.lower()), clean or skill_n)

                v_raw = str(item.get("verdict", "")).lower()
                if "fraud" in v_raw or "fail" in v_raw:
                    verdict_str = "likely_fraudulent"
                elif "suspicious" in v_raw or "moderate" in v_raw or "unverified" in v_raw:
                    verdict_str = "suspicious"
                elif "verified" in v_raw:
                    verdict_str = "verified"
                else:
                    verdict_str = "suspicious"   # unreadable verdict: don't assume a pass

                normalized_scores.append({
                    "skill_name": skill_n,
                    "specificity_score": spec,
                    "depth_score": depth,
                    "consistency_score": cons,
                    "overall_skill_score": overall,
                    "verdict": verdict_str,
                    "llm_reasoning": item.get("llm_reasoning") or "Evaluated based on candidate verbal explanations."
                })

            parsed_strengths = parsed.get("strengths", [])
            if isinstance(parsed_strengths, str):
                parsed_strengths = [parsed_strengths]
            parsed_improvements = parsed.get("improvements", [])
            if isinstance(parsed_improvements, str):
                parsed_improvements = [parsed_improvements]

            if normalized_scores:
                res_dict = {"scores": normalized_scores}
                feedback = self.parse_answer_feedback(parsed.get("answer_feedback"), history)
                if feedback:
                    res_dict["answer_feedback"] = feedback
                if parsed_strengths:
                    res_dict["strengths"] = parsed_strengths
                if parsed_improvements:
                    res_dict["improvements"] = parsed_improvements
                if parsed.get("simulated"):
                    res_dict["simulated"] = True
                return res_dict
        except Exception as parse_err:
            print(f"[InterviewManager] LLM JSON parse warning: {parse_err}. Raw output was: {raw[:200]}")

        # Groq is configured but gave no usable scores: report that scoring is
        # unavailable rather than inventing a grade from answer length.
        if self.groq.enabled:
            raise ScoringUnavailable("The AI returned no usable scores.")

        # Offline demo mode only (no Groq key): length-based guess, clearly labelled
        user_words = " ".join([m.get("content", "") for m in history if m.get("role") == "user"]).split()
        word_count = len(user_words)
        base_score = min(88.0, max(45.0, 50.0 + (word_count * 0.8)))

        fallback_strengths = (
            [f"Demonstrated foundational terminology in {active_skills[0]}", "Engaged verbally with interviewer questions"]
            if word_count > 10 else
            ["Connected to verification environment", "Candidate microphone audio detected"]
        )
        fallback_improvements = (
            [f"Provide deeper architectural examples in {active_skills[0]}", "Articulate specific debugging or implementation steps"]
            if word_count > 10 else
            ["Provide complete verbal answers to technical questions", "Avoid non-responsive or incomplete sentence fragments"]
        )

        return {
            "scores": [
                {
                    "skill_name": skill,
                    "specificity_score": round(base_score, 1),
                    "depth_score": round(max(40.0, base_score - 4.0), 1),
                    "consistency_score": round(min(95.0, base_score + 6.0), 1),
                    "overall_skill_score": round(base_score, 1),
                    "verdict": "suspicious",
                    "llm_reasoning": (
                        f"[SIMULATED SCORE - AI evaluation unavailable; based only on answer length] "
                        f"{word_count} spoken words provided for {skill}."
                    )
                }
                for skill in active_skills
            ],
            "strengths": fallback_strengths,
            "improvements": fallback_improvements,
            "simulated": True,
        }
