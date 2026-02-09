from dotenv import load_dotenv
import os
import requests
from pathlib import Path

env_path = Path(".") / ".env"
load_dotenv(dotenv_path=env_path)

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse

from app.router import vision_coach_router

app = FastAPI()

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # 운영에선 도메인 제한 권장
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(
    vision_coach_router.router, prefix="/api/vision-coach", tags=["Vision Coach"]
)


# --------------------------
# Speech Token
# --------------------------
@app.get("/api/get-speech-token")
async def get_speech_token():
    speech_key = os.getenv("AZURE_SPEECH_KEY")
    speech_region = os.getenv("AZURE_SPEECH_REGION")

    if not speech_key or not speech_region:
        raise HTTPException(status_code=500, detail="Azure credentials missing in .env")

    fetch_token_url = (
        f"https://{speech_region}.api.cognitive.microsoft.com/sts/v1.0/issueToken"
    )
    headers = {"Ocp-Apim-Subscription-Key": speech_key}

    try:
        response = requests.post(fetch_token_url, headers=headers, timeout=10)
        if response.status_code != 200:
            print(f"Azure Token Error: {response.text}")
            raise HTTPException(
                status_code=response.status_code,
                detail="Failed to fetch token from Azure",
            )
        return {"token": str(response.text), "region": speech_region}
    except Exception as e:
        print(f"Token Fetch Error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


# --------------------------
# Avatar ICE (TURN/STUN)
# --------------------------
@app.get("/api/get-avatar-ice")
async def get_avatar_ice():
    speech_key = os.getenv("AZURE_SPEECH_KEY")
    speech_region = os.getenv("AZURE_SPEECH_REGION")

    if not speech_key or not speech_region:
        raise HTTPException(status_code=500, detail="Azure credentials missing in .env")

    url = f"https://{speech_region}.tts.speech.microsoft.com/cognitiveservices/avatar/relay/token/v1"
    headers = {"Ocp-Apim-Subscription-Key": speech_key}

    try:
        resp = requests.get(url, headers=headers, timeout=10)
        if resp.status_code != 200:
            print("Azure ICE Error:", resp.text)
            raise HTTPException(
                status_code=resp.status_code, detail="Failed to fetch Avatar ICE config"
            )
        return resp.json()  # 보통 { Urls, Username, Password }
    except Exception as e:
        print("ICE Fetch Error:", e)
        raise HTTPException(status_code=500, detail=str(e))


# --------------------------
# Static + Root
# --------------------------
if os.path.exists("static"):
    app.mount("/ui", StaticFiles(directory="static"), name="static")


@app.get("/")
async def read_index():
    if os.path.exists("static/index.html"):
        return FileResponse("static/index.html")
    return {"message": "Vision Coach Server Running"}


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=8000)
