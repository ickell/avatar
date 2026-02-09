from fastapi import APIRouter, UploadFile, File, Form, HTTPException
from uuid import uuid4

from app.services.vision_coach.question import generate_question
from app.services.vision_coach.feedback import generate_feedback, build_avatar_script
from app.services.vision_coach.transcribe import transcribe_audio_bytes
from app.services.vision_coach.pronunciation_assessment import (
    assess_pronunciation_from_bytes,
)

router = APIRouter()
SESSION_STORE: dict[str, dict] = {}


@router.post("/question")
async def vc_question(image: UploadFile = File(...)):
    img_bytes = await image.read()
    mime = image.content_type or "image/jpeg"

    result = generate_question(img_bytes, mime=mime)
    question_text = result.get("question_en")
    if not question_text:
        raise HTTPException(500, "LLM did not return a question")

    session_id = str(uuid4())
    SESSION_STORE[session_id] = {
        "question_en": question_text,
        "scene_summary": result.get("scene_summary"),
        "key_vocab": result.get("key_vocab") or [],
        "turn": 1,
        "history": [],  # [{"q":"...","a":"..."}]
    }

    return {
        "session_id": session_id,
        "question_en": question_text,
        "scene_summary": result.get("scene_summary"),
        "key_vocab": result.get("key_vocab") or [],
        "turn": 1,
    }


@router.post("/feedback")
async def vc_feedback(session_id: str = Form(...), audio: UploadFile = File(...)):
    session = SESSION_STORE.get(session_id)
    if not session:
        raise HTTPException(status_code=400, detail="invalid session_id")

    audio_bytes = await audio.read()
    filename = audio.filename or "answer.webm"

    # 1) STT
    user_answer_en = transcribe_audio_bytes(audio_bytes, filename=filename)

    # 2) Pronunciation
    pron = assess_pronunciation_from_bytes(
        audio_bytes=audio_bytes,
        filename=filename,
        reference_text=user_answer_en,
        language="en-US",
    )

    # ✅ history에 저장(반복 방지에 매우 중요)
    session["history"].append({"q": session["question_en"], "a": user_answer_en})

    # 3) feedback + next question (turn/history 반영)
    feedback_result = generate_feedback(
        question_en=session["question_en"],
        user_answer_en=user_answer_en,
        scene_summary=session.get("scene_summary"),
        key_vocab=session.get("key_vocab") or [],
        pronunciation_assessment=pron,
        turn=int(session.get("turn", 1)),
        history=session.get("history", []),
    )

    next_q = (feedback_result.get("next_turn") or {}).get("followup_question")
    if not next_q:
        next_q = session["question_en"]

    session["question_en"] = next_q
    session["turn"] = int(session.get("turn", 1)) + 1

    feedback_script = build_avatar_script(feedback_result, include_next_question=True)

    return {
        "turn": session["turn"],
        "transcript": user_answer_en,
        "pronunciation_assessment": pron,
        "feedback": feedback_result,
        "feedback_script": feedback_script,
        "next_question": next_q,
    }
