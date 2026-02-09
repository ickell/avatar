import base64
import json
import os
import subprocess
import tempfile
from typing import Any, Dict, Optional

import requests
from fastapi import HTTPException


def _to_wav_16k_mono(audio_bytes: bytes, filename: str) -> bytes:
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else "webm"

    with tempfile.NamedTemporaryFile(
        suffix=f".{ext}", delete=True
    ) as fin, tempfile.NamedTemporaryFile(suffix=".wav", delete=True) as fout:
        fin.write(audio_bytes)
        fin.flush()

        # ffmpeg: input -> 16k, mono, wav pcm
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


def assess_pronunciation_from_bytes(
    audio_bytes: bytes,
    filename: str,
    reference_text: str,
    language: str = "en-US",
) -> Dict[str, Any]:
    """
    Azure Speech REST(Short audio) + Pronunciation-Assessment header
    반환: Azure detailed JSON을 그대로 + 우리가 쓰기 쉽게 정리한 summary
    """
    speech_key = os.getenv("AZURE_SPEECH_KEY")
    speech_region = os.getenv("AZURE_SPEECH_REGION")
    if not speech_key or not speech_region:
        raise HTTPException(status_code=500, detail="AZURE_SPEECH_KEY/REGION missing")

    wav_bytes = _to_wav_16k_mono(audio_bytes, filename=filename)

    # Short audio STT endpoint (conversation) + detailed
    url = (
        f"https://{speech_region}.stt.speech.microsoft.com"
        f"/speech/recognition/conversation/cognitiveservices/v1"
        f"?language={language}&format=detailed"
    )

    # Pronunciation assessment parameters (Base64 JSON)
    params = {
        "ReferenceText": reference_text,
        "GradingSystem": "HundredMark",
        "Granularity": "Phoneme",  # Word/Phoneme 중 상세 원하면 Phoneme
        "Dimension": "Comprehensive",  # accuracy/fluency/completeness/prosody 등
        "EnableMiscue": True,
        "EnableProsodyAssessment": True,
    }
    pa_header = base64.b64encode(json.dumps(params).encode("utf-8")).decode("utf-8")

    headers = {
        "Ocp-Apim-Subscription-Key": speech_key,
        "Content-Type": "audio/wav; codecs=audio/pcm; samplerate=16000",
        "Pronunciation-Assessment": pa_header,
        "Accept": "application/json",
    }

    try:
        resp = requests.post(url, headers=headers, data=wav_bytes, timeout=20)
        if resp.status_code != 200:
            raise HTTPException(
                status_code=resp.status_code, detail=f"Azure PA failed: {resp.text}"
            )

        data = resp.json()

        # 간단 summary 추출(있으면)
        summary = {}
        try:
            nbest = (data.get("NBest") or [None])[0] or {}
            pa = nbest.get("PronunciationAssessment") or {}
            summary = {
                "accuracyScore": pa.get("AccuracyScore"),
                "fluencyScore": pa.get("FluencyScore"),
                "completenessScore": pa.get("CompletenessScore"),
                "pronScore": pa.get("PronScore"),
                "prosodyScore": pa.get("ProsodyScore"),
                "wordsCount": len(nbest.get("Words") or []),
            }
        except Exception:
            summary = {}

        return {
            "raw": data,
            "summary": summary,
            "reference_text": reference_text,
        }

    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Azure PA error: {e}")
