"""Reusable Groq chat-completion client."""

import logging
import os

from groq import APIError, Groq


DEFAULT_GROQ_MODEL = "llama-3.3-70b-versatile"
logger = logging.getLogger(__name__)


class GroqClientError(RuntimeError):
    """Base error for Groq client failures."""


class MissingGroqAPIKeyError(GroqClientError):
    """Raised when the Groq API key is not configured."""


class GroqAPIError(GroqClientError):
    """Raised when a Groq API request fails."""


class GroqClient:
    """Small wrapper that retains one SDK client for repeated completions."""

    def __init__(
        self,
        api_key: str | None = None,
        model: str | None = None,
        timeout: float = 30.0,
        temperature: float = 0.2,
    ) -> None:
        resolved_api_key = (
            api_key if api_key is not None else os.getenv("GROQ_API_KEY")
        )
        if not resolved_api_key or not resolved_api_key.strip():
            raise MissingGroqAPIKeyError(
                "GROQ_API_KEY is required to use Groq."
            )

        self.model = model or os.getenv("GROQ_MODEL") or DEFAULT_GROQ_MODEL
        self.temperature = temperature
        self._client = Groq(api_key=resolved_api_key, timeout=timeout)

    def generate_chat_completion(
        self,
        messages: list[dict[str, str]],
    ) -> str:
        """Return the assistant text from a Groq chat completion."""
        try:
            response = self._client.chat.completions.create(
                model=self.model,
                messages=messages,
                temperature=self.temperature,
            )
        except APIError as error:
            status_code = getattr(error, "status_code", None)
            if not isinstance(status_code, int) or isinstance(status_code, bool):
                status_code = "unavailable"
            logger.error(
                "Groq API request failed (type=%s, status_code=%s)",
                type(error).__name__,
                status_code,
            )
            raise GroqAPIError(
                "Groq chat completion request failed."
            ) from None

        if not response.choices or response.choices[0].message.content is None:
            raise GroqClientError("Groq returned an empty chat completion.")
        return response.choices[0].message.content
