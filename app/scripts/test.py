import os
import mimetypes
from pathlib import Path
from dotenv import load_dotenv

from app.services.vision_coach.question import generate_question


def main():
    load_dotenv()  # .env에서 OPENAI_API_KEY 로드

    img_path = Path(os.environ.get("IMG", "test.jpg"))
    if not img_path.exists():
        raise FileNotFoundError(f"Image not found: {img_path}")

    mime, _ = mimetypes.guess_type(str(img_path))
    mime = mime or "image/jpeg"

    image_bytes = img_path.read_bytes()

    result = generate_question(image_bytes, mime=mime)
    print("=== RESULT ===")
    print(result)


if __name__ == "__main__":
    main()
