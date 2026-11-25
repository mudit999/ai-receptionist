"""Send one tiny request to each LLM in .env (Groq, and the backup if set).

Used by scripts/start.sh before starting the server; can also be run alone:
    uv run python scripts/check_llms.py

Uses the same client code as real calls (same timeout), so "OK" means calls
will work. About 20 tokens per LLM. Keys are never printed.

Exit code: 0 = main LLM works; 1 = only the backup works (calls still run);
2 = nothing works (every call would hear the failure message).
"""
from __future__ import annotations

import asyncio
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.brain.llm import OpenAICompatibleModel  # noqa: E402
from app.config import settings  # noqa: E402

PING = [{"role": "user", "content": "Reply with just: OK"}]


def _reason(e: Exception) -> str:
    """One readable line: status code and the useful part of the message."""
    status = getattr(e, "status_code", None)
    text = str(e)
    if "try again in" in text:
        text = "rate limit, " + text[text.index("try again in"):].split(".")[0] + "s"
    elif status == 401:
        text = "invalid API key"
    elif status == 404:
        text = "model not found (check the model name)"
    else:
        text = text.split(" - ")[0][:120]
    return f"{status} {text}" if status else f"{type(e).__name__}: {text}"


async def check(label: str, base_url: str, key: str, model: str) -> bool:
    if not key or not model:
        print(f"  – {label}: not set")
        return False
    t0 = time.perf_counter()
    try:
        out = ""
        async for ev in OpenAICompatibleModel(base_url, key, model, wait_on_rate_limit=False).stream(PING, []):
            out += ev.text
        print(f"  ✓ {label} ({model}): OK, {time.perf_counter() - t0:.1f} s")
        return True
    except Exception as e:  # noqa: BLE001 - any failure is reported, not raised
        print(f"  ✗ {label} ({model}): {_reason(e)}")
        return False


async def main() -> int:
    s = settings
    main_ok = await check("Main LLM", s.llm_base_url, s.llm_api_key, s.llm_model)
    has_backup = bool(s.fallback_llm_api_key and s.fallback_llm_model)
    backup_ok = (await check("Backup LLM", s.fallback_llm_base_url, s.fallback_llm_api_key, s.fallback_llm_model)
                 if has_backup else False)
    if not has_backup:
        print("  – Backup LLM: none set (FALLBACK_LLM_API_KEY / FALLBACK_LLM_MODEL)")
    if main_ok:
        return 0
    return 1 if backup_ok else 2


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
