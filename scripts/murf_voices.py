"""List Murf voices for a locale so you can pick MURF_VOICE_ID.

    uv run python scripts/murf_voices.py            # hi-IN and en-IN
    uv run python scripts/murf_voices.py en-US
"""
import os
import sys

import httpx
from dotenv import load_dotenv

load_dotenv()
key = os.environ.get("MURF_API_KEY") or sys.exit("Set MURF_API_KEY in .env")
locales = sys.argv[1:] or ["hi-IN", "en-IN"]

r = httpx.get("https://api.murf.ai/v1/speech/voices", params={"model": "FALCON"},
              headers={"api-key": key}, timeout=20)
r.raise_for_status()
for v in r.json():
    langs = {v.get("locale")} | set((v.get("supportedLocales") or {}).keys())
    if langs & set(locales):
        print(f"{v.get('voiceId'):<28} {v.get('displayName', ''):<24} {v.get('gender', ''):<8} "
              f"locale={v.get('locale')}  styles={', '.join(v.get('availableStyles') or [])[:60]}")
