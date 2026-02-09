import json
import os
import re
from typing import Any, Dict, Optional, List
from openai import OpenAI

_CODEBLOCK_RE = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE)


def _safe_json_parse(text: str) -> dict:
    if not text:
        return {"raw": text}
    cleaned = text.strip()
    cleaned = _CODEBLOCK_RE.sub("", cleaned).strip()

    if "{" in cleaned and "}" in cleaned:
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        cand = cleaned[start : end + 1]
    else:
        cand = cleaned

    try:
        return json.loads(cand)
    except Exception:
        return {"raw": text, "cleaned": cleaned}


def generate_feedback(
    question_en: str,
    user_answer_en: str,
    scene_summary: Optional[str] = None,
    key_vocab: Optional[List[str]] = None,
    pronunciation_assessment: Optional[Dict[str, Any]] = None,
    turn: int = 1,
    history: Optional[List[Dict[str, str]]] = None,  # [{"q":"...","a":"..."}]
) -> dict:
    """
    turn/history를 넣으면 followup_question이 유사하게 반복되는 문제를 크게 줄일 수 있음.
    """
    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        raise RuntimeError("OPENAI_API_KEY is missing")

    client = OpenAI(api_key=api_key)

    system_rules = (
        "You are an English conversation coach for Korean learners. "
        "Give practical, friendly feedback suitable for spoken conversation. "
        "Then generate the NEXT question.\n\n"
        "CRITICAL: The NEXT question must NOT be similar to the previous question. "
        "You must enforce variety by changing at least one axis each turn:\n"
        "- intent (describe / explain / compare / justify / speculate / propose / negotiate)\n"
        "- tense/time (past / present / future / hypothetical)\n"
        "- perspective (I / you / third person)\n"
        "- constraint (limit 1 sentence / use 2 key words / give 2 reasons / etc.)\n"
        "- topic focus (emotion / action plan / problem-solving / social norms / vocabulary)\n\n"
        "Avoid asking 'What would you do?' repeatedly. Avoid paraphrasing the same question.\n"
        "If the last question was open-ended, next should be specific. If it was specific, next should be open-ended.\n"
    )

    instruction = (
        "Return ONLY valid JSON (no markdown, no code fences).\n"
        "Schema:\n"
        "{\n"
        '  "scores": {"fluency": 1-5, "grammar": 1-5, "appropriateness": 1-5},\n'
        '  "transcript": "string (exact user transcript)",\n'
        '  "phonetics": {\n'
        '    "summary": "1-2 sentences",\n'
        '    "prosody": {"notes": ["...","..."], "focus_drills": ["...","..."]},\n'
        '    "segmental": {"notes": ["...","..."], "minimal_pairs": [{"pair":"p/b","tip":"..."}]},\n'
        '    "korean_specific_tips": ["optional tips without overclaiming"]\n'
        "  },\n"
        '  "word_choice": {\n'
        '    "issues": [{"original":"...","better":"...","why":"..."}],\n'
        '    "natural_phrases": ["...","...","..."]\n'
        "  },\n"
        '  "corrections": [{"original":"...","fixed":"...","why":"..."}],\n'
        '  "rewrites": {"polite":"...","casual":"..."},\n'
        '  "micro_lesson": "1-2 sentences",\n'
        '  "next_turn": {\n'
        '     "topic_tag": "one of: EMOTION | PLAN | COMPARISON | HYPOTHETICAL | ROLEPLAY | STORY | OPINION",\n'
        '     "intent": "one short verb phrase",\n'
        '     "difficulty": "A2|B1|B2",\n'
        '     "coach_reply":"1-2 sentences",\n'
        '     "followup_question":"one short question (max 18 words)",\n'
        '     "anti_repeat_check":"briefly explain how it differs from previous question"\n'
        "  }\n"
        "}\n"
        "Rules:\n"
        "- prosody.notes exactly 2; segmental.notes exactly 2\n"
        "- natural_phrases exactly 3\n"
        "- followup_question <= 18 words\n"
        "- If turn increases, gradually raise difficulty unless user struggles (grammar<=2).\n"
    )

    context_lines = []
    if scene_summary:
        context_lines.append(f"Scene summary: {scene_summary}")
    if key_vocab:
        context_lines.append(f"Key vocab: {key_vocab}")

    if history:
        # 최근 3턴만 넣어도 반복이 확 줄어듦
        recent = history[-3:]
        context_lines.append(f"Recent QA history (avoid repeating): {recent}")

    pa_summary = None
    pa_words = None
    if pronunciation_assessment:
        pa_summary = pronunciation_assessment.get("summary")
        raw = pronunciation_assessment.get("raw") or {}
        nbest = (raw.get("NBest") or [None])[0] or {}
        pa_words = nbest.get("Words")

    user_msg = (
        "\n".join(context_lines) + "\n\n"
        f"Turn: {turn}\n"
        f"Previous question: {question_en}\n"
        f"Transcript (user answer): {user_answer_en}\n\n"
        f"PronunciationAssessment summary: {pa_summary}\n"
        f"PronunciationAssessment words (may be null): {pa_words}\n\n"
        f"{instruction}"
    )

    resp = client.responses.create(
        model="gpt-4o-mini",
        input=[
            {
                "role": "system",
                "content": [{"type": "input_text", "text": system_rules}],
            },
            {"role": "user", "content": [{"type": "input_text", "text": user_msg}]},
        ],
        max_output_tokens=950,
    )

    parsed = _safe_json_parse(getattr(resp, "output_text", "") or "")
    if isinstance(parsed, dict) and "transcript" not in parsed:
        parsed["transcript"] = user_answer_en
    return parsed


def build_avatar_script(feedback: dict, include_next_question: bool = True) -> str:
    parts: List[str] = []

    parts.append("Nice effort. Here’s quick feedback.")

    phon = feedback.get("phonetics") or {}
    if phon.get("summary"):
        parts.append(str(phon["summary"]))

    wc = feedback.get("word_choice") or {}
    nat = wc.get("natural_phrases") or []
    if isinstance(nat, list) and len(nat) > 0:
        parts.append(f"Try this natural phrase: {nat[0]}.")

    rew = feedback.get("rewrites") or {}
    if rew.get("polite"):
        parts.append("A more natural answer could be:")
        parts.append(str(rew["polite"]))

    if include_next_question:
        nxt = (feedback.get("next_turn") or {}).get("followup_question")
        if nxt:
            parts.append("Now, next question:")
            parts.append(str(nxt))

    return " ".join(parts).strip()
