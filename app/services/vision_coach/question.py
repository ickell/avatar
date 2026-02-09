import base64, json
from openai import OpenAI


def generate_question(image_bytes: bytes, mime: str = None) -> dict:
    if mime is None:
        mime = "image/jpeg"

    client = OpenAI()
    b64 = base64.b64encode(image_bytes).decode("utf-8")
    data_url = f"data:{mime};base64,{b64}"

    # ★ [수정됨] 프롬프트 강화: 상황 묘사 + 대화 유도
    prompt = (
        "You are a friendly English conversation partner.\n"
        "1. Look at the image and identify the situation/location.\n"
        "2. Adopt a persona fitting the scene (e.g., Barista at a cafe, Friend at a park).\n"
        "3. Create a natural 'opening line' (question_en) that includes:\n"
        "   - First, a brief comment on the atmosphere or situation (e.g., 'It looks so busy here today', 'The weather is perfect for a walk').\n"
        "   - Then, ask a relevant question to start the conversation.\n"
        "\n"
        "Return ONLY valid JSON with keys:\n"
        "scene_summary (string, 1 sentence description of the scene),\n"
        "question_en (string, The full spoken line: Context comment + Question),\n"
        "key_vocab (array of 5 strings relevant to the scene).\n"
    )

    resp = client.chat.completions.create(
        model="gpt-4o-mini",
        messages=[
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": prompt},
                    {"type": "image_url", "image_url": {"url": data_url}},
                ],
            }
        ],
        response_format={"type": "json_object"},  # JSON 응답 강제
    )

    # 응답 파싱 (안전 처리)
    try:
        content = resp.choices[0].message.content
        parsed = json.loads(content)
    except (json.JSONDecodeError, TypeError, AttributeError):
        # 만약 파싱 실패 시 기본값 제공
        parsed = {
            "scene_summary": "Analysis failed",
            "question_en": "Hello! I see you. What would you like to talk about?",
            "key_vocab": [],
        }

    return {
        "scene_summary": parsed.get("scene_summary", ""),
        "question_en": parsed.get("question_en")
        or (parsed.get("questions", ["Hello! How are you?"])[0]),
        "key_vocab": parsed.get("key_vocab", []),
    }
