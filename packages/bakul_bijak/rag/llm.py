"""Bounded local Ollama chat adapter for Ask Bakul grounded methodology generation."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol

import httpx

from bakul_bijak.rag.retrieval import DEFAULT_OLLAMA_ORIGIN, validate_loopback_origin

DEFAULT_CHAT_MODEL = "qwen3:1.7b"


class OllamaUnavailableError(RuntimeError):
    """Raised when the local Ollama server is unreachable, times out, or returns invalid output."""


@dataclass(frozen=True)
class ChatGeneration:
    """Single bounded completion returned by the local chat model."""

    content: str
    model: str
    thinking: str | None = None
    prompt_eval_count: int | None = None
    eval_count: int | None = None


class ChatModelClient(Protocol):
    """Protocol for bounded grounded chat generation backends."""

    model: str

    def generate(self, messages: list[dict[str, str]]) -> ChatGeneration:
        """Generate a bounded reply from chat messages."""

    def is_reachable(self) -> bool:
        """Return True if the local model runtime is reachable."""


class OllamaChatClient:
    """Strict loopback Ollama /api/chat client with bounded tokens and timeouts."""

    def __init__(
        self,
        *,
        origin: str = DEFAULT_OLLAMA_ORIGIN,
        model: str = DEFAULT_CHAT_MODEL,
        think: bool = True,
        temperature: float = 0.15,
        num_ctx: int = 3072,
        num_predict: int | None = None,
        connect_timeout: float = 3.0,
        read_timeout: float = 25.0,
        client: httpx.Client | None = None,
    ) -> None:
        self.origin = validate_loopback_origin(origin)
        self.model = model
        self.think = think
        self.temperature = temperature
        self.num_ctx = num_ctx
        # Qwen3 thinking tokens share num_predict; give think=True headroom so answers never clip.
        self.num_predict = num_predict if num_predict is not None else (512 if think else 320)
        self.timeout = httpx.Timeout(
            connect=connect_timeout,
            read=read_timeout,
            write=5.0,
            pool=5.0,
        )
        self._client = client

    def is_reachable(self) -> bool:
        """Lightweight check against /api/tags with a 2-second timeout."""
        url = f"{self.origin}/api/tags"
        try:
            if self._client is not None:
                resp = self._client.get(url, timeout=2.0)
            else:
                with httpx.Client(timeout=2.0) as client:
                    resp = client.get(url)
            return resp.status_code == 200
        except httpx.HTTPError:
            return False

    def generate(self, messages: list[dict[str, str]]) -> ChatGeneration:
        if not messages:
            raise ValueError("messages must be non-empty")

        payload: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "stream": False,
            "think": self.think,
            "options": {
                "temperature": self.temperature,
                "num_ctx": self.num_ctx,
                "num_predict": self.num_predict,
            },
        }
        url = f"{self.origin}/api/chat"

        try:
            if self._client is not None:
                response = self._client.post(url, json=payload, timeout=self.timeout)
            else:
                with httpx.Client(timeout=self.timeout) as client:
                    response = client.post(url, json=payload)
            response.raise_for_status()
            data = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise OllamaUnavailableError(f"Local Ollama chat request failed: {exc}") from exc

        message = data.get("message")
        if not isinstance(message, dict) or not isinstance(message.get("content"), str):
            raise OllamaUnavailableError("Malformed response from Ollama /api/chat")

        content = message["content"].strip()
        if not content:
            raise OllamaUnavailableError("Empty content returned by Ollama /api/chat")

        thinking = message.get("thinking")
        return ChatGeneration(
            content=content,
            model=str(data.get("model") or self.model),
            thinking=thinking if isinstance(thinking, str) else None,
            prompt_eval_count=data.get("prompt_eval_count"),
            eval_count=data.get("eval_count"),
        )
