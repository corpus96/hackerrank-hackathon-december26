import os
from dotenv import load_dotenv
from google import genai

load_dotenv("code/.env")
client = genai.Client(api_key=os.getenv("GEMINI_API_KEY"))
models = [m for m in client.models.list()
            if "generateContent" in (m.supported_actions or [])]

for tier in ("flash", "pro"):
    print(f"\n{tier.upper()} candidates:")
    for m in models:
        if tier in (m.name or "").lower():
            print(f"- {m.name}")