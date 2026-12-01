"""Claude allowance and per-request context metadata for Recovery."""

from __future__ import annotations

import math
from datetime import UTC, datetime
from typing import TypedDict

import httpx

from .brain import ProviderBrain, effort_choice
from .protocol import ProtocolError
from .providers import ProviderAuth


# In the pinned first-party CLI (2.1.314), these aliases normally resolve to
# the 5.5 family, for which Claude Code documents the same five effort levels:
# https://code.claude.com/docs/en/model-config#adjust-effort-level
# Account restrictions and alias fallback remain with Claude. Ultracode is
# workflow orchestration, not an effort level for this Bash-only runner.
_CLAUDE_EFFORTS = ("low", "medium", "high", "xhigh", "max")
_CLAUDE_DEFAULT_EFFORT = "medium"
CLAUDE_MODELS = (
  ("sonnet", "Claude Sonnet", "Everyday coding and problem solving"),
  ("opus", "Claude Opus", "Complex reasoning and longer tasks"),
  ("haiku", "Claude Haiku", "Fast responses for simpler tasks"),
)


def set_claude_options(brain: ProviderBrain) -> None:
  brain.models = [{
    "id": model, "label": label, "subtitle": subtitle,
    "efforts": [effort_choice(effort) for effort in _CLAUDE_EFFORTS],
    "default_effort": _CLAUDE_DEFAULT_EFFORT,
  } for model, label, subtitle in CLAUDE_MODELS]
  # The documented first-party account default is Opus 5.5. Never pass an
  # override for a null selection: an account-managed default may differ.
  brain.default_model_efforts = [effort_choice(effort) for effort in _CLAUDE_EFFORTS]
  brain.default_effort = _CLAUDE_DEFAULT_EFFORT


class _Window(TypedDict):
  label: str
  used_percent: int | float
  resets_at: str | None


class _Usage(TypedDict):
  windows: list[_Window]


class _Context(TypedDict):
  used: int
  maximum: int | None
  model: str | None


def _percent(raw: object) -> int | float | None:
  if isinstance(raw, bool) or not isinstance(raw, (int, float, str)):
    return None
  try:
    value = float(raw)
  except (OverflowError, ValueError):
    return None
  if not math.isfinite(value) or value < 0:
    return None
  rounded = round(min(value, 100.0), 1)
  return int(rounded) if rounded.is_integer() else rounded


def _reset_at(raw: object) -> str | None:
  if isinstance(raw, bool):
    return None
  try:
    if isinstance(raw, str):
      stamp = datetime.fromisoformat(raw.strip())
      return (stamp if stamp.tzinfo else stamp.replace(tzinfo=UTC)).astimezone(
        UTC
      ).isoformat()
    if isinstance(raw, (int, float)):
      seconds = float(raw)
      if seconds > 10_000_000_000:
        seconds /= 1000
      return datetime.fromtimestamp(seconds, tz=UTC).isoformat()
  except (OSError, OverflowError, ValueError):
    pass
  return None


def read_claude_usage(provider_auth: ProviderAuth, generation: int) -> _Usage | None:
  """Read the Recovery account's current allowance, or None if unavailable."""
  try:
    payload = provider_auth._claude_usage_payload(generation)
  except (httpx.HTTPError, ProtocolError, OSError, ValueError, RecursionError):
    # This optional probe must not expose request headers or provider bodies.
    return None
  if not isinstance(payload, dict):
    return None
  windows: list[_Window] = []
  for field, label in (("five_hour", "5-hour"), ("seven_day", "Weekly")):
    raw = payload.get(field)
    if not isinstance(raw, dict):
      continue
    used = _percent(raw.get("utilization", raw.get("used_percentage")))
    if used is not None:
      windows.append({
        "label": label,
        "used_percent": used,
        "resets_at": _reset_at(raw.get("resets_at", raw.get("resetsAt"))),
      })
  extra = payload.get("extra_usage")
  if isinstance(extra, dict) and extra.get("is_enabled") is True:
    used = _percent(extra.get("utilization"))
    if used is not None:
      windows.append({"label": "Extra usage", "used_percent": used, "resets_at": None})
  return {"windows": windows} if windows else None


_INPUT_FIELDS = ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")


def claude_turn_tokens(event: dict) -> tuple[int, int] | None:
  """Read the root terminal aggregate, with all reported cache input included."""
  if (
    event.get("type") != "result" or event.get("parent_tool_use_id") is not None
    or event.get("is_error") or event.get("subtype") not in (None, "success")
  ):
    return None
  usage = event.get("usage")
  if not isinstance(usage, dict):
    return None
  uncached, output = usage.get("input_tokens"), usage.get("output_tokens")
  if any(type(value) is not int or value < 0 for value in (uncached, output)):
    return None
  total_input = uncached
  for field in _INPUT_FIELDS[1:]:
    value = usage.get(field)
    if value is not None:
      if type(value) is not int or value < 0:
        return None
      total_input += value
  return total_input, output


def _input_counts(usage: object) -> dict[str, int]:
  if not isinstance(usage, dict):
    return {}
  return {
    key: value
    for key in _INPUT_FIELDS
    if type(value := usage.get(key)) is int and value >= 0
  }


def _model_id(raw: object) -> str | None:
  return raw if isinstance(raw, str) and raw.strip() else None


def _context_maximum(model: str | None, totals: object) -> int | None:
  if model is None or not isinstance(totals, dict):
    return None
  candidates: set[int] = set()
  for name, details in totals.items():
    if not isinstance(name, str) or not isinstance(details, dict):
      continue
    maximum = details.get("contextWindow")
    if type(maximum) is not int or maximum <= 0:
      continue
    if name == model:
      return maximum
    if name.removesuffix("[1m]") == model or details.get("canonicalModel") == model:
      candidates.add(maximum)
  return next(iter(candidates)) if len(candidates) == 1 else None


class ClaudeContext:
  """Follow the latest root model request, not the turn's sum over requests."""

  def __init__(self) -> None:
    self._reading: _Context | None = None
    self._stream_usage: dict[str, int] | None = None
    self._stream_model: str | None = None
    self._stream_id: str | None = None

  def _publish(self, reading: _Context) -> _Context | None:
    if reading == self._reading:
      return None
    self._reading = reading
    return reading.copy()

  def _request(self, usage: dict[str, int], model: str | None) -> _Context | None:
    if not usage or model == "<synthetic>":
      return None
    return self._publish({"used": sum(usage.values()), "maximum": None, "model": model})

  def observe(self, event: dict) -> _Context | None:
    """Consume one stream-json envelope and return a changed context reading."""
    if event.get("parent_tool_use_id") is not None:
      return None
    kind = event.get("type")
    if kind == "assistant":
      message = event.get("message")
      if event.get("error") or event.get("is_meta") or not isinstance(message, dict):
        return None
      usage = _input_counts(message.get("usage"))
      model = _model_id(message.get("model"))
      if (
        self._stream_usage is not None and self._stream_id is not None
        and message.get("id") == self._stream_id and model != "<synthetic>"
      ):
        self._stream_usage.update(usage)
        self._stream_model = model or self._stream_model
        return self._request(self._stream_usage, self._stream_model)
      return self._request(usage, model)
    if kind == "stream_event":
      inner = event.get("event")
      if not isinstance(inner, dict):
        return None
      if inner.get("type") == "message_start":
        message = inner.get("message")
        self._stream_usage = None
        if not isinstance(message, dict):
          return None
        self._stream_model = _model_id(message.get("model"))
        self._stream_id = _model_id(message.get("id"))
        self._stream_usage = _input_counts(message.get("usage"))
        return self._request(self._stream_usage, self._stream_model)
      if inner.get("type") == "message_delta" and self._stream_usage is not None:
        # Usage in these deltas is for this request, not an increment.
        updated = _input_counts(inner.get("usage"))
        if updated:
          self._stream_usage.update(updated)
          return self._request(self._stream_usage, self._stream_model)
      if inner.get("type") == "message_stop":
        self._stream_usage = None
    if kind == "result" and self._reading is not None:
      maximum = _context_maximum(self._reading["model"], event.get("modelUsage"))
      if maximum is not None:
        # Only the ceiling comes from the result. All its tokens are totals.
        return self._publish({**self._reading, "maximum": maximum})
    return None
