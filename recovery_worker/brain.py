"""Model choices and provider measurements for one temporary Recovery chat."""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field

from .protocol import ProtocolError


PROVIDERS = frozenset({"claude", "codex"})
USAGE_REFRESH_SECONDS = 30


def effort_choice(effort: str) -> dict[str, str]:
  return {"id": effort, "label": "Extra high" if effort == "xhigh" else effort.capitalize()}


@dataclass
class ProviderBrain:
  model: str | None = None
  effort: str | None = None
  models: list[dict] = field(default_factory=list)
  default_effort: str | None = None
  default_model_efforts: list[dict[str, str]] = field(default_factory=list)
  usage: dict | None = None
  # Codex only: the raw rate-limit snapshot that rolling updates merge into.
  rate_limits: dict | None = None
  context: dict | None = None
  checked_at: float | None = None

  def needs_usage(self) -> bool:
    return self.checked_at is None or (
      time.monotonic() - self.checked_at >= USAGE_REFRESH_SECONDS
    )

  def select(
    self, model: str | None, effort: str | None, *, keep_if_supported: bool = False,
  ) -> None:
    options = self.default_model_efforts
    if model is not None:
      entry = next((entry for entry in self.models if entry["id"] == model), None)
      if entry is None:
        raise ProtocolError("invalid_model", "This model is not in the Recovery picker.", 400)
      options = entry.get("efforts", [])
    if effort is not None and not any(choice["id"] == effort for choice in options):
      if not keep_if_supported:
        raise ProtocolError("invalid_effort", "This model does not offer that effort.", 400)
      effort = None
    if self.model != model:
      self.context = None
    self.model = model
    self.effort = effort

  def options(self, *, connected: bool) -> dict:
    return {
      "connected": connected,
      "models": self.models if connected else [],
      "selected_model": self.model if connected else None,
      "selected_effort": self.effort if connected else None,
      "default_effort": self.default_effort if connected else None,
      "efforts": self.default_model_efforts if connected else [],
      "usage": self.usage if connected else None,
      "context": self.context if connected else None,
    }


@dataclass
class ChatUsage:
  input_tokens: int = 0
  output_tokens: int = 0
  reported_turns: int = 0
  total_turns: int = 0

  def report(self, tokens: tuple[int, int]) -> None:
    self.input_tokens += tokens[0]
    self.output_tokens += tokens[1]
    self.reported_turns += 1

  def snapshot(self) -> dict[str, int]:
    return {
      "input_tokens": self.input_tokens,
      "output_tokens": self.output_tokens,
      "reported_turns": self.reported_turns,
      "total_turns": self.total_turns,
    }


@dataclass
class Brain:
  claude: ProviderBrain = field(default_factory=ProviderBrain)
  codex: ProviderBrain = field(default_factory=ProviderBrain)
  # Usage belongs to the chat, not a particular provider login or model.
  chat_usage: ChatUsage = field(default_factory=ChatUsage)
  # Do not let a second Codex subprocess concurrently read or refresh the
  # same ephemeral login. Let a turn wait for an in-flight metadata read,
  # but do not queue new probes behind an active turn.
  codex_gate: asyncio.Lock = field(default_factory=asyncio.Lock)

  def for_provider(self, provider: str) -> ProviderBrain:
    if provider == "claude":
      return self.claude
    if provider == "codex":
      return self.codex
    raise ValueError(f"Unknown Recovery provider: {provider}")
