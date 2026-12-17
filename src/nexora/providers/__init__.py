from __future__ import annotations

from ..config import Settings
from .base import Observation, Provider, Turn


def make_provider(settings: Settings, system_prompt: str, client=None) -> Provider:
    common = dict(
        model=settings.effective_model,
        system_prompt=system_prompt,
        tool_mode=settings.tool_mode,
        keep_screenshots=settings.keep_screenshots,
        temperature=settings.temperature,
        api_key=settings.api_key(),
        base_url=settings.effective_base_url,
        client=client,
    )
    if not common["model"]:
        raise ValueError("No model set. Use --model or set 'model' in config.toml.")
    kind = settings.kind
    if kind == "openai_responses":
        from .openai_responses import OpenAIResponsesProvider

        return OpenAIResponsesProvider(**common)
    if kind == "openai_chat":
        from .openai_chat import OpenAIChatProvider

        return OpenAIChatProvider(**common)
    if kind == "anthropic":
        from .anthropic_provider import AnthropicProvider

        return AnthropicProvider(**common)
    raise ValueError(f"unknown provider kind {kind!r}")


__all__ = ["make_provider", "Observation", "Provider", "Turn"]
