import os
import tempfile
import subprocess
from fastapi import HTTPException
from openai import OpenAI

MAX_BYTES = 25 * 1024 * 1024  # 25MB


def _to_wav_16k_mono(audio_bytes: bytes, filename: str) -> bytes:
    """
    어떤 포맷이든 ffmpeg로 16k mono wav(pcm)로 변환
    """
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else "webm"

    with tempfile.NamedTemporaryFile(
        suffix=f".{ext}", delete=True
    ) as fin, tempfile.NamedTemporaryFile(suffix=".wav", delete=True) as fout:
        fin.write(audio_bytes)
        fin.flush()

        cmd = [
            "ffmpeg",
            "-y",
            "-i",
            fin.name,
            "-ac",
            "1",
            "-ar",
            "16000",
            "-f",
            "wav",
            fout.name,
        ]
        try:
            subprocess.run(
                cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
            )
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"ffmpeg convert failed: {e}")

        fout.seek(0)
        return fout.read()


def transcribe_audio_bytes(
    audio_bytes: bytes, filename: str, prompt: str | None = None
) -> str:
    """
    ✅ 개선 포인트
    - 입력을 무조건 wav 16k mono로 변환 후 STT
    - language를 영어로 고정(원하면 옵션화)
    - temperature=0으로 안정적
    - prompt로 문맥 힌트 제공 가능(예: scene summary / key vocab)
    """
    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        raise HTTPException(status_code=500, detail="OPENAI_API_KEY is missing")

    if not audio_bytes:
        raise HTTPException(status_code=400, detail="Empty audio file")

    if len(audio_bytes) > MAX_BYTES:
        raise HTTPException(status_code=413, detail="Audio file too large (max 25MB)")

    client = OpenAI(api_key=api_key)

    # ✅ webm/opuss 같은 포맷 편차 제거
    wav_bytes = _to_wav_16k_mono(audio_bytes, filename=filename)

    try:
        with tempfile.NamedTemporaryFile(suffix=".wav", delete=True) as tmp:
            tmp.write(wav_bytes)
            tmp.flush()

            with open(tmp.name, "rb") as f:
                resp = client.audio.transcriptions.create(
                    model="gpt-4o-mini-transcribe",
                    file=f,
                    response_format="json",
                    language="en",
                    temperature=0,
                    prompt=prompt or "This is a spoken English conversation answer.",
                )

        text = getattr(resp, "text", None) or (
            resp.get("text") if isinstance(resp, dict) else None
        )
        if not text or not text.strip():
            raise HTTPException(
                status_code=502, detail="Transcription returned empty text"
            )

        return text.strip()

    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"STT failed: {e}")
