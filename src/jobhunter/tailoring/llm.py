"""LLM chain: Groq (primary) -> Gemini (fallback). Plain httpx, no SDKs.

Keys come from env: GROQ_API_KEY, GEMINI_API_KEY. Missing key = provider skipped.
"""
from __future__ import annotations

import os
from typing import Protocol

import httpx

from jobhunter.models import LLMUnavailable


class LLM(Protocol):
    def complete(self, system: str, user: str, json_mode: bool = False) -> str: ...


class GroqLLM:
    name = "groq"
    url = "https://api.groq.com/openai/v1/chat/completions"

    def __init__(self, key: str, model: str = "openai/gpt-oss-120b"):
        self.key, self.model = key, model

    def complete(self, system: str, user: str, json_mode: bool = False) -> str:
        body: dict = {
            "model": self.model,
            "temperature": 0.2,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        }
        if json_mode:
            body["response_format"] = {"type": "json_object"}
        r = httpx.post(self.url, json=body, headers={"Authorization": f"Bearer {self.key}"}, timeout=90)
        r.raise_for_status()
        return r.json()["choices"][0]["message"]["content"]


class GeminiLLM:
    name = "gemini"

    def __init__(self, key: str, model: str = "gemini-flash-latest"):
        self.key, self.model = key, model

    def complete(self, system: str, user: str, json_mode: bool = False) -> str:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{self.model}:generateContent"
        body: dict = {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"text": user}]}],
            "generationConfig": {"temperature": 0.2},
        }
        if json_mode:
            body["generationConfig"]["responseMimeType"] = "application/json"
        r = httpx.post(url, json=body, headers={"x-goog-api-key": self.key}, timeout=90)
        r.raise_for_status()
        return r.json()["candidates"][0]["content"]["parts"][0]["text"]


class FallbackLLM:
    def __init__(self, providers: list[LLM]):
        self.providers = providers

    def complete(self, system: str, user: str, json_mode: bool = False) -> str:
        errors = []
        for p in self.providers:
            try:
                return p.complete(system, user, json_mode)
            except Exception as e:  # noqa: BLE001 - any provider error -> next provider
                errors.append(f"{getattr(p, 'name', p)}: {e}")
        raise LLMUnavailable("; ".join(errors) or "no LLM providers configured")


def default_llm() -> FallbackLLM:
    providers: list[LLM] = []
    if k := os.getenv("GROQ_API_KEY"):
        providers.append(GroqLLM(k))
    if k := os.getenv("GEMINI_API_KEY"):
        providers.append(GeminiLLM(k))
        providers.append(GeminiLLM(k, "gemini-flash-lite-latest"))
    return FallbackLLM(providers)
