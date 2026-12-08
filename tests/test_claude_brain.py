from __future__ import annotations

import json
import time
from datetime import UTC, datetime

import httpx
import pytest

from recovery_worker import providers
from recovery_worker.brain import ProviderBrain
from recovery_worker.claude_brain import (
  ClaudeContext, claude_turn_tokens, read_claude_usage, set_claude_options,
)


_MODEL = "claude-sonnet-5"
_USAGE_URL = "https://api.anthropic.com/api/oauth/usage"


@pytest.fixture
def credential(tmp_path, monkeypatch):
  claude_dir = tmp_path / "providers" / "claude"
  claude_dir.mkdir(parents=True)
  monkeypatch.setattr(providers, "CLAUDE_DIR", claude_dir)
  path = claude_dir / ".credentials.json"
  path.write_text(json.dumps({"claudeAiOauth": {
    "accessToken": "fake-access",
    "refreshToken": "fake-refresh",
    "expiresAt": int(time.time() * 1000) + 3600000,
  }}), encoding="utf-8")
  return path


def _auth(handler):
  return providers.ProviderAuth(claude_transport=httpx.MockTransport(handler))


def test_model_options_are_cli_aliases() -> None:
  brain = ProviderBrain()
  set_claude_options(brain)
  assert [entry["id"] for entry in brain.models] == ["sonnet", "opus", "haiku"]
  assert all(entry["label"] and entry["subtitle"] for entry in brain.models)
  for model in brain.models:
    assert [choice["id"] for choice in model["efforts"]] == [
      "low", "medium", "high", "xhigh", "max",
    ]
    assert model["default_effort"] == "medium"
  assert brain.options(connected=True)["default_effort"] == "medium"
  assert brain.options(connected=True)["efforts"] == brain.models[1]["efforts"]


def test_turn_tokens_use_only_root_terminal_totals_and_add_cache_input() -> None:
  result = {
    "type": "result", "subtype": "success",
    "usage": {"input_tokens": 15, "cache_read_input_tokens": 100,
              "cache_creation_input_tokens": 30, "output_tokens": 10},
    "modelUsage": {"claude-opus": {"inputTokens": 999, "outputTokens": 999}},
  }
  assert claude_turn_tokens(result) == (145, 10)
  assert claude_turn_tokens({**result, "parent_tool_use_id": "subagent"}) is None
  assert claude_turn_tokens({**result, "is_error": True}) is None
  assert claude_turn_tokens({**result, "type": "assistant"}) is None
  assert claude_turn_tokens({**result, "usage": None}) is None
  assert claude_turn_tokens({**result, "usage": {"input_tokens": 20}}) is None
  assert claude_turn_tokens({**result, "usage": {
    "input_tokens": 20, "output_tokens": 10, "cache_read_input_tokens": -1,
  }}) is None
  assert claude_turn_tokens({**result, "usage": {"input_tokens": 0, "output_tokens": 0}}) == (0, 0)


def test_allowance_reads_only_fixed_first_party_url(credential) -> None:
  def handle(request):
    assert request.method == "GET"
    assert str(request.url) == _USAGE_URL
    assert request.headers["authorization"] == "Bearer fake-access"
    assert request.headers["anthropic-beta"] == "oauth-2025-04-20"
    assert request.headers["anthropic-version"] == "2023-06-01"
    assert not request.content
    return httpx.Response(200, json={
      "five_hour": {"utilization": 0, "resets_at": "2026-12-01T10:00:00-03:00"},
      "seven_day": {"used_percentage": "72.25", "resetsAt": 1796130000000},
      "extra_usage": {"is_enabled": True, "utilization": 117, "spent_credits": 3200},
      "cedar_ember": {"eligible": True},
      "private": "do not forward",
    })

  auth = _auth(handle)
  original = credential.read_bytes()
  assert read_claude_usage(auth, auth.active_generation()) == {"windows": [
    {"label": "5-hour", "used_percent": 0, "resets_at": "2026-12-01T13:00:00+00:00"},
    {"label": "Weekly", "used_percent": 72.2,
     "resets_at": datetime.fromtimestamp(1796130000, tz=UTC).isoformat()},
    {"label": "Extra usage", "used_percent": 100, "resets_at": None},
  ]}
  assert credential.read_bytes() == original


@pytest.mark.parametrize("extra", [
  {"is_enabled": False, "utilization": 5},
  {"is_enabled": 1, "utilization": 5},
  {"is_enabled": True},
])
def test_disabled_and_unknown_extra_usage_is_not_a_window(credential, extra) -> None:
  auth = _auth(lambda _: httpx.Response(200, json={
    "five_hour": {"utilization": True},
    "seven_day": {"utilization": 8, "resets_at": "invalid"},
    "extra_usage": extra,
  }))
  assert read_claude_usage(auth, auth.active_generation()) == {
    "windows": [{"label": "Weekly", "used_percent": 8, "resets_at": None}],
  }


@pytest.mark.parametrize(("status", "body"), [
  (302, b""),
  (401, b'{"detail":"sensitive provider message"}'),
  (429, b""),
  (200, b"broken json"),
  (200, b"[]"),
  (200, b'{"five_hour":{"utilization":-1},"seven_day":{"utilization":"inf"}}'),
  (200, b" " * (providers._MAX_PROVIDER_RESPONSE_BYTES + 1)),
])
def test_unavailable_never_redirects_or_changes_login(credential, status, body) -> None:
  seen = []

  def handle(request):
    seen.append(str(request.url))
    return httpx.Response(status, content=body, headers={"location": "https://other.invalid"})

  auth = _auth(handle)
  original = credential.read_bytes()
  assert read_claude_usage(auth, auth.active_generation()) is None
  assert seen == [_USAGE_URL]
  assert credential.read_bytes() == original


def test_allowance_transport_error_is_unavailable(credential) -> None:
  def handle(request):
    raise httpx.ReadTimeout("fake network timeout", request=request)

  auth = _auth(handle)
  assert read_claude_usage(auth, auth.active_generation()) is None


def test_allowance_uses_existing_refresh_lifecycle(credential) -> None:
  state = json.loads(credential.read_text(encoding="utf-8"))
  state["claudeAiOauth"]["expiresAt"] = 0
  credential.write_text(json.dumps(state), encoding="utf-8")
  seen = []

  def handle(request):
    seen.append((request.method, str(request.url)))
    if request.method == "POST":
      assert json.loads(request.content)["refresh_token"] == "fake-refresh"
      return httpx.Response(200, json={
        "access_token": "rotated-access", "refresh_token": "rotated-refresh",
        "expires_in": 3600,
      })
    assert request.headers["authorization"] == "Bearer rotated-access"
    return httpx.Response(200, json={"five_hour": {"utilization": 6}})

  auth = _auth(handle)
  assert read_claude_usage(auth, auth.active_generation()) == {
    "windows": [{"label": "5-hour", "used_percent": 6, "resets_at": None}],
  }
  assert seen == [
    ("POST", "https://platform.claude.com/v1/oauth/token"),
    ("GET", _USAGE_URL),
  ]
  assert json.loads(credential.read_text())["claudeAiOauth"]["refreshToken"] == "rotated-refresh"


def test_allowance_discarded_if_session_changes_during_read(credential) -> None:
  seen = []

  def handle(request):
    seen.append(str(request.url))
    auth.enable()
    return httpx.Response(200, json={"five_hour": {"utilization": 18}})

  auth = _auth(handle)
  generation = auth.active_generation()
  assert read_claude_usage(auth, generation) is None
  assert read_claude_usage(auth, generation) is None
  assert seen == [_USAGE_URL]


def test_no_allowance_request_when_not_authenticated(credential) -> None:
  credential.unlink()
  auth = _auth(lambda _: pytest.fail("unexpected provider request"))
  assert read_claude_usage(auth, auth.active_generation()) is None


def _stream(kind, **fields):
  return {"type": "stream_event", "parent_tool_use_id": None, "event": {"type": kind, **fields}}


def _assistant(usage, *, model=_MODEL, **envelope):
  return {
    "type": "assistant",
    "parent_tool_use_id": None,
    "message": {"id": "msg_1", "model": model, "usage": usage},
    **envelope,
  }


def _reading(used, maximum=None, model=_MODEL):
  return {"used": used, "maximum": maximum, "model": model}


def test_context_tracks_latest_call_and_matches_result_ceiling() -> None:
  ctx = ClaudeContext()
  usage = {
    "input_tokens": 15, "cache_read_input_tokens": 321,
    "cache_creation_input_tokens": 12, "output_tokens": 47,
  }
  assert ctx.observe(_stream("message_start", message={
    "id": "msg_1", "model": _MODEL, "usage": usage,
  })) == _reading(348)
  assert ctx.observe(_assistant(usage)) is None
  assert ctx.observe(_stream("message_delta", usage={"output_tokens": 500})) is None
  assert ctx.observe(_stream("message_delta", usage={"input_tokens": 17})) == _reading(350)
  assert ctx.observe(_stream("message_stop")) is None
  assert ctx.observe(_stream("message_start", message={
    "id": "msg_2", "model": _MODEL, "usage": {"input_tokens": 75},
  })) == _reading(75)  # Compaction can make the latest call smaller.
  assert ctx.observe({
    "type": "result",
    "usage": {"input_tokens": 50000, "cache_read_input_tokens": 40000},
    "modelUsage": {
      _MODEL: {"inputTokens": 45000, "contextWindow": 200000},
      "claude-opus-5": {"inputTokens": 5000, "contextWindow": 1000000},
    },
  }) == _reading(75, 200000)


def test_context_can_use_assistant_without_partial_frames() -> None:
  ctx = ClaudeContext()
  assert ctx.observe(_assistant({"input_tokens": 0, "cache_read_input_tokens": 67})) == _reading(67)
  assert ctx.observe({
    "type": "result", "modelUsage": {
      "sonnet": {"contextWindow": 1000000, "canonicalModel": _MODEL},
    },
  }) == _reading(67, 1000000)


def test_context_ignores_subagents_malformed_and_synthetic_frames() -> None:
  ctx = ClaudeContext()
  assert ctx.observe(_assistant({"input_tokens": 12})) == _reading(12)
  assert ctx.observe(_assistant({"input_tokens": 99}, parent_tool_use_id="subagent")) is None
  assert ctx.observe({
    **_stream("message_start", message={"usage": {"input_tokens": 99}}),
    "parent_tool_use_id": "subagent",
  }) is None
  assert ctx.observe(_assistant({"input_tokens": 0}, error="rate_limit")) is None
  assert ctx.observe(_assistant({"input_tokens": 0}, model="<synthetic>")) is None
  assert ctx.observe(_assistant({"input_tokens": 0}, is_meta=True)) is None
  assert ctx.observe(_assistant({
    "input_tokens": True, "cache_read_input_tokens": -8, "cache_creation_input_tokens": "9",
  })) is None
  assert ctx.observe(_assistant({"output_tokens": 5})) is None
  assert ctx.observe({"type": "assistant", "message": ["invalid"]}) is None
  assert ctx.observe({"type": "stream_event", "event": ["invalid"]}) is None
  assert ctx.observe({"type": "result", "modelUsage": {
    "claude-opus-5": {"contextWindow": 1000000},
  }}) is None
  assert ctx.observe({"type": "result", "modelUsage": {
    _MODEL: {"contextWindow": 200000},
  }}) == _reading(12, 200000)


def test_result_never_creates_context_from_aggregate_only() -> None:
  assert ClaudeContext().observe({
    "type": "result",
    "usage": {"input_tokens": 42, "cache_read_input_tokens": 45},
    "modelUsage": {_MODEL: {"inputTokens": 42, "contextWindow": 200000}},
  }) is None
