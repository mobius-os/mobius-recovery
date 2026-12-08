from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone

from recovery_worker.chat import (
  MAX_TOOL_DETAIL_CHARS,
  _flush_assistant,
  _history,
  _claude_events,
  _codex_item_events,
  _record_provider_event,
  _tool_detail,
)
from recovery_worker.control import ExchangeResult
from recovery_worker.sessions import RecoverySession


def recovery_session() -> RecoverySession:
  now = datetime.now(timezone.utc)
  return RecoverySession(
    session_id="rec_test",
    exchange=ExchangeResult(
      "rec_test",
      "session-" + "x" * 48,
      now + timedelta(hours=1),
      now + timedelta(minutes=20),
      20 * 60,
    ),
  )


def test_claude_tool_input_is_emitted_only_when_complete() -> None:
  pending = {}
  started = _claude_events({
    "type": "stream_event",
    "event": {
      "type": "content_block_start",
      "index": 2,
      "content_block": {"type": "tool_use", "name": "Bash", "input": {}},
    },
  }, pending)
  delta = _claude_events({
    "type": "stream_event",
    "event": {
      "type": "content_block_delta",
      "index": 2,
      "delta": {
        "type": "input_json_delta",
        "partial_json": '{"command":"mobius-ssh -- id -u"}',
      },
    },
  }, pending)
  stopped = _claude_events({
    "type": "stream_event",
    "event": {"type": "content_block_stop", "index": 2},
  }, pending)

  assert started == []
  assert delta == []
  assert stopped == [{
    "type": "tool",
    "name": "Bash",
    "detail": "mobius-ssh -- id -u",
  }]
  assert pending == {}


def test_codex_command_event_has_a_bounded_human_readable_detail() -> None:
  events = _codex_item_events({
    "type": "commandExecution",
    "command": "mobius-ssh -- systemctl status mobius",
    "aggregatedOutput": "sensitive command output is not a tool summary",
  })

  assert events == [{
    "type": "tool",
    "name": "Command",
    "detail": "mobius-ssh -- systemctl status mobius",
  }]
  assert "sensitive command output" not in str(events)
  assert len(_tool_detail({"command": "x" * 5000})) == MAX_TOOL_DETAIL_CHARS


def test_tool_records_preserve_transcript_order_but_stay_out_of_model_history() -> None:
  session = recovery_session()
  session.add_message("user", "Check the service")
  segment: list[str] = []

  _record_provider_event(
    session, {"type": "text", "content": "I will inspect it."}, segment,
  )
  _record_provider_event(session, {
    "type": "tool",
    "name": "Bash",
    "detail": "mobius-ssh -- systemctl status mobius",
  }, segment)
  _record_provider_event(
    session, {"type": "text", "content": "The service is healthy."}, segment,
  )
  _flush_assistant(session, segment)

  messages = session.history()
  assert [(message.role, message.name) for message in messages] == [
    ("user", ""),
    ("assistant", ""),
    ("tool", "Bash"),
    ("assistant", ""),
  ]
  prompt = _history(session)
  assert "I will inspect it." in prompt
  assert "The service is healthy." in prompt
  assert "systemctl status" not in prompt


def test_effort_reaches_both_providers_and_chat_totals_are_separate_from_context(
  tmp_path, monkeypatch,
) -> None:
  import asyncio

  from recovery_worker import chat
  from recovery_worker.claude_brain import set_claude_options
  from recovery_worker.codex_brain import codex_models
  from recovery_worker.providers import ProviderAuth
  from recovery_worker.workspace import SessionWorkspaces

  binary = tmp_path / "claude"
  binary.write_text('''#!/usr/bin/env python3
import json, sys
assert sys.argv[sys.argv.index("--model") + 1] == "opus"
assert sys.argv[sys.argv.index("--effort") + 1] == "high"
assert "--no-session-persistence" in sys.argv
assert "Test Recovery context" in sys.stdin.read()
for data in (
    {"type":"stream_event","event":{"type":"message_start","message":{
        "id":"msg-fixture","model":"claude-opus","usage":{
            "input_tokens":120,"cache_read_input_tokens":30}}}},
    {"type":"stream_event","event":{"type":"content_block_delta","index":0,
        "delta":{"type":"text_delta","text":"Fixture reply"}}},
    {"type":"result","subtype":"success",
        "usage":{"input_tokens":500,"cache_read_input_tokens":250,
                 "cache_creation_input_tokens":20,"output_tokens":25},
        "modelUsage":{"claude-opus":{"contextWindow":1000}}},
):
  print(json.dumps(data), flush=True)
''')
  binary.chmod(0o700)
  monkeypatch.setattr(chat.shutil, "which", lambda _name: str(binary))
  monkeypatch.setattr(chat, "terminate_descendants", lambda: None)

  session = recovery_session()
  workspaces = SessionWorkspaces(tmp_path / "work")
  session.workspace = workspaces.create()
  providers = ProviderAuth()
  session.provider_generation = providers.active_generation()
  monkeypatch.setattr(providers, "ensure_claude", lambda _generation: None)
  set_claude_options(session.brain.claude)
  session.brain.claude.select("opus", "high")
  session.brain.codex.models = codex_models({"data": [{
    "model": "fixture-model", "displayName": "Fixture Model",
    "supportedReasoningEfforts": [{"reasoningEffort": "xhigh"}],
  }]})
  session.brain.codex.select("fixture-model", "xhigh")
  session.brain.codex.rate_limits = {
    "limitId": "codex",
    "primary": {"usedPercent": 62, "windowDurationMins": 300},
    "secondary": {"usedPercent": 40, "windowDurationMins": 10080},
  }

  turn_status = "completed"
  turn_count = 0

  class Wire:
    async def request(self, method, params):
      if method == "thread/start":
        assert params["ephemeral"] is True and params["model"] == "fixture-model"
        return {"thread": {"ephemeral": True, "id": f"thread-{turn_count}"}}
      assert method == "turn/start"
      assert params["threadId"] == f"thread-{turn_count}"
      assert params["effort"] == "xhigh"
      return {"turn": {"id": "turn"}}

    async def events(self):
      thread_id = f"thread-{turn_count}"
      # Sparse rolling limit updates: one for the shown bucket, one for another.
      yield {"method": "account/rateLimits/updated", "params": {"rateLimits": {
        "limitId": "codex", "primary": None,
        "secondary": {"usedPercent": 41, "windowDurationMins": 10080},
      }}}
      yield {"method": "account/rateLimits/updated", "params": {"rateLimits": {
        "limitId": "other", "primary": {"usedPercent": 3, "windowDurationMins": 300},
      }}}
      for thread, turn, input_total, output_total, last_input in (
        (thread_id, "turn", 100, 10, 100),
        (thread_id, "turn", 400, 40, 90),
        ("not-ours", "turn", 999, 999, 999),
        (thread_id, "not-ours", 999, 999, 999),
      ):
        yield {"method": "thread/tokenUsage/updated", "params": {
          "threadId": thread, "turnId": turn,
          "tokenUsage": {
            "last": {"inputTokens": last_input},
            "total": {"inputTokens": input_total, "outputTokens": output_total},
            "modelContextWindow": 1000,
          },
        }}
      yield {"method": "turn/completed", "params": {
        "threadId": thread_id, "turn": {"id": "turn", "status": turn_status},
      }}

  @asynccontextmanager
  async def open_fake_codex(*args, **kwargs):
    nonlocal turn_count
    turn_count += 1
    yield Wire()

  monkeypatch.setattr(chat, "open_codex", open_fake_codex)
  turns = chat.TurnCoordinator()

  async def events(provider, message="Test Recovery context"):
    return [event async for event in chat.stream_turn(
      message, provider, session, providers, workspaces, turns,
    )]

  assert asyncio.run(events("claude")) == [
    {"type": "accepted"},
    {"type": "context", "used": 150, "maximum": None, "model": "claude-opus"},
    {"type": "text", "content": "Fixture reply"},
    {"type": "context", "used": 150, "maximum": 1000, "model": "claude-opus"},
    {"type": "done"},
  ]
  assert session.brain.claude.context == {"used": 150, "maximum": 1000, "model": "claude-opus"}
  assert session.history()[-1].content == "Fixture reply"
  assert session.brain.chat_usage.snapshot() == {
    "input_tokens": 770, "output_tokens": 25, "reported_turns": 1, "total_turns": 1,
  }

  assert asyncio.run(events("codex")) == [
    {"type": "accepted"},
    {"type": "context", "used": 100, "maximum": 1000, "model": "fixture-model"},
    {"type": "context", "used": 90, "maximum": 1000, "model": "fixture-model"},
    {"type": "done"},
  ]
  assert session.brain.codex.usage == {"windows": [
    {"label": "5-hour limit", "used_percent": 62, "resets_at": None},
    {"label": "Weekly limit", "used_percent": 41, "resets_at": None},
  ]}
  # Failed turns with only intermediate snapshots and rejected requests
  # contribute no tokens; only the accepted turn changes coverage.
  turn_status = "failed"
  assert asyncio.run(events("codex"))[-2]["type"] == "error"
  assert asyncio.run(events("codex", " ")) == [
    {"type": "rejected", "message": "Message must be 1–32,000 characters."},
  ]
  assert session.brain.chat_usage.snapshot() == {
    "input_tokens": 1170, "output_tokens": 65, "reported_turns": 2, "total_turns": 3,
  }
