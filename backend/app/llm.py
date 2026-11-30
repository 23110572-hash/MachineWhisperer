"""Language model client for Groq (OpenAI-compatible chat completions API).

The LLM only writes explanations, plans and replies. It never decides an actuator command. When it is
not configured or not reachable, callers fall back to the knowledge-base text.
"""
import json
import re

import httpx

from .config import settings

LANG_NAMES = {"en": "simple English", "hi": "simple Hindi (Devanagari script)", "kn": "simple Kannada (Kannada script)"}
status = {"online": False, "last_error": "" if settings.llm_enabled else "GROQ_API_KEY not set", "calls": 0,
          "model": settings.groq_model if settings.llm_enabled else None}

# GPT-OSS models on Groq reason before answering. Reasoning tokens count against the completion limit,
# so keep reasoning short, leave it out of the response and add headroom to the limit.
_REASONING = "gpt-oss" in settings.groq_model


def complete(messages, max_tokens=600, temperature=0.3):
    if not settings.llm_enabled:
        return None
    body = {"model": settings.groq_model, "messages": messages, "temperature": temperature,
            "max_completion_tokens": max_tokens}
    if _REASONING:
        body.update(reasoning_effort="low", include_reasoning=False, max_completion_tokens=max_tokens + 1200)
    try:
        resp = httpx.post(f"{settings.groq_base_url}/chat/completions", timeout=settings.llm_timeout,
                          headers={"Authorization": f"Bearer {settings.groq_api_key}",
                                   "Content-Type": "application/json"}, json=body)
        resp.raise_for_status()
        text = (resp.json()["choices"][0]["message"].get("content") or "").strip()
        text = re.sub(r"<think>.*?</think>", "", text, flags=re.S).strip()
        if not text:
            raise ValueError("empty reply")
        status.update(online=True, last_error="")
        status["calls"] += 1
        return text
    except httpx.HTTPStatusError as e:
        status.update(online=False, last_error=f"HTTP {e.response.status_code}: {e.response.text[:160]}")
    except Exception as e:  # noqa: BLE001 - offline or bad key: callers use templates
        status.update(online=False, last_error=str(e)[:200])
    return None


def complete_json(messages, max_tokens=700):
    text = complete(messages, max_tokens=max_tokens, temperature=0.2)
    if not text:
        return None
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        return None
    try:
        return json.loads(m.group(0))
    except json.JSONDecodeError:
        return None


def translate(text, lang):
    """Translate a short message for the owner. Returns the English text when offline."""
    if lang == "en" or not text:
        return text
    out = complete([{"role": "system", "content": f"Translate the user's message into {LANG_NAMES.get(lang, lang)}. "
                                                  "Keep numbers, units and machine names unchanged. Reply with the translation only."},
                    {"role": "user", "content": text}], max_tokens=400)
    return out or text
