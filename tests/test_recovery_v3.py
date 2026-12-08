from __future__ import annotations

import asyncio
import base64
import json
import re
import stat
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from fastapi.testclient import TestClient

import recovery_worker.app as app_module
import recovery_worker.chat as chat_module
from recovery_worker.broker import CommandBroker, broker_request
from recovery_worker.chat import TurnCoordinator
from recovery_worker.app import create_app
from recovery_worker.config import Settings, WORKER_PROTOCOL_VERSION
from recovery_worker.control import ControlClient, ExchangeResult
from recovery_worker.pages import ASSETS
from recovery_worker.protocol import ProtocolError
from recovery_worker.sessions import COOKIE_NAME, SessionStore


ORIGIN = "https://mobius.example"
CAPABILITY = "session-" + "x" * 48


def settings(**changes) -> Settings:
  values = {
    "port": 8000,
    "build_sha": "deadbeef",
    "service_id": "svc_worker",
    "secure_cookie": True,
    "control_plane_url": ORIGIN,
    "instance_id": "mob_instance-1",
    "bootstrap_secret": "b" * 48,
  }
  values.update(changes)
  return Settings(**values)


def exchange_payload() -> dict:
  now = datetime.now(timezone.utc)
  return {
    "session_id": "rec_session",
    "launcher_url": ORIGIN,
    "session_capability": CAPABILITY,
    "expires_at": (now + timedelta(minutes=30)).isoformat(),
    "idle_expires_at": (now + timedelta(minutes=20)).isoformat(),
    "idle_timeout_seconds": 20 * 60,
  }


def exchange_result() -> ExchangeResult:
  now = datetime.now(timezone.utc)
  return ExchangeResult(
    "rec_session",
    CAPABILITY,
    now + timedelta(minutes=30),
    now + timedelta(minutes=20),
    20 * 60,
  )


def test_configuration_is_managed_only() -> None:
  settings().validate()
  with pytest.raises(RuntimeError):
    settings(control_plane_url=None).validate()
  with pytest.raises(RuntimeError):
    settings(control_plane_url="http://mobius.example").validate()
  with pytest.raises(TypeError):
    Settings(**{**settings().__dict__, "local_token": "legacy"})


def test_sse_close_waits_for_the_pending_provider_event() -> None:
  stopped = asyncio.Event()

  async def provider_events():
    try:
      yield {"type": "text", "content": "started"}
      await asyncio.Event().wait()
    finally:
      stopped.set()

  async def exercise() -> None:
    stream = app_module._sse_events(provider_events(), keepalive=0.001)
    assert await anext(stream) == 'data: {"type":"text","content":"started"}\n\n'
    assert await anext(stream) == ": keepalive\n\n"
    await stream.aclose()
    assert stopped.is_set()

  asyncio.run(exercise())


def test_exchange_returns_only_launcher_capability_and_pins_origin() -> None:
  requests = []

  def transport(request: httpx.Request) -> httpx.Response:
    requests.append(request)
    return httpx.Response(200, json=exchange_payload())

  client = ControlClient(settings(), transport=httpx.MockTransport(transport))
  result = client.exchange("one-time", "mob_instance-1")
  body = json.loads(requests[0].content)
  assert requests[0].url.path == "/recovery/exchange"
  assert requests[0].headers["user-agent"] == WORKER_PROTOCOL_VERSION
  assert body["protocol_version"] == WORKER_PROTOCOL_VERSION
  assert "target_url" not in body and "target_token" not in body
  assert result.session_capability == CAPABILITY
  result.clear()
  assert result.session_capability == ""

  wrong = exchange_payload()
  wrong["launcher_url"] = "https://attacker.example"
  client = ControlClient(
    settings(), transport=httpx.MockTransport(lambda _request: httpx.Response(200, json=wrong))
  )
  with pytest.raises(ProtocolError, match="origin"):
    client.exchange("one-time", "mob_instance-1")


def test_command_broker_exposes_only_exec_and_hides_capability(tmp_path) -> None:
  calls = []

  class FakeControl:
    def exec(self, exchange, args):
      calls.append((exchange, args))
      return {
        "stdout_base64": base64.b64encode(b"0\n").decode(),
        "stderr_base64": "",
        "exit_code": 0,
      }

  exchange = exchange_result()
  socket_path = tmp_path / "broker" / "command.sock"
  broker = CommandBroker(FakeControl(), exchange, path=socket_path)
  broker.start()
  try:
    result = broker_request({
      "operation": "exec",
      "args": {"argv": ["/usr/bin/id", "-u"], "timeout_seconds": 10},
    }, path=socket_path)
    assert result["ok"] is True
    assert calls[0][0] is exchange
    assert stat.S_IMODE(socket_path.stat().st_mode) == 0o600
    rejected = broker_request({"operation": "health", "args": {}}, path=socket_path)
    assert rejected["ok"] is False
    selected = broker_request({
      "operation": "exec",
      "args": {"argv": ["true"], "target": "another-instance"},
    }, path=socket_path)
    assert selected["ok"] is False
  finally:
    broker.stop()
  assert not socket_path.exists()


def test_session_code_is_single_use_and_finish_closes_before_control() -> None:
  events = []

  class FakeControl:
    def exchange(self, code, instance_id):
      events.append(("exchange", code, instance_id))
      return exchange_result()

    def acknowledge(self, exchange):
      events.append(("ack", exchange.session_id))

    def finish(self, exchange):
      events.append(("finish", exchange.session_id))
      return {"status": "finished"}

  store = SessionStore(
    control=FakeControl(),
    instance_id="mob_instance-1",
    on_finish_accepted=lambda session: events.append(("quiesce", session.session_id)),
  )
  token, _session = store.start("one-time", "mob_instance-1")
  result = store.begin_finish(token)
  assert result["status"] == "finished"
  assert events[-2:] == [
    ("quiesce", "rec_session"),
    ("finish", "rec_session"),
  ]
  assert store.get(token) is None
  with pytest.raises(ProtocolError):
    store.start("one-time", "mob_instance-1")


def test_finish_can_claim_and_stop_an_active_turn() -> None:
  turns = TurnCoordinator()
  other_app_turns = TurnCoordinator()
  before = int(datetime.now(timezone.utc).timestamp() * 1000)
  assert turns.claim_turn("claude") is True
  snapshot = turns.snapshot()
  assert snapshot["active"] is True
  assert snapshot["provider"] == "claude"
  assert snapshot["started_at_ms"] >= before
  assert turns.snapshot() == snapshot
  assert other_app_turns.claim_turn("codex") is True
  other_app_turns.release_turn()
  assert other_app_turns.snapshot() == {
    "active": False, "provider": None, "started_at_ms": None,
  }
  assert turns.begin_finish() is True
  assert turns.finishing is True
  assert turns.begin_finish() is False
  turns.reset()
  assert turns.snapshot()["active"] is False
  assert turns.finishing is False
  assert turns.snapshot()["started_at_ms"] is None


def test_exec_relay_uses_capability_and_has_no_target_selector() -> None:
  seen = []

  def transport(request: httpx.Request) -> httpx.Response:
    seen.append(request)
    return httpx.Response(200, json={
      "stdout_base64": "", "stderr_base64": "", "exit_code": 0,
      "idle_expires_at": exchange_payload()["idle_expires_at"],
      "expires_at": exchange_payload()["expires_at"],
    })

  client = ControlClient(settings(), transport=httpx.MockTransport(transport))
  exchange = exchange_result()
  client.exec(exchange, {"argv": ["true"]})
  request = seen[0]
  assert request.url.path == "/internal/recovery/exec"
  assert request.headers["authorization"] == f"Bearer {CAPABILITY}"
  assert json.loads(request.content) == {"argv": ["true"]}


def test_activity_renewal_is_capability_scoped_and_updates_deadlines() -> None:
  seen = []
  now = datetime.now(timezone.utc)
  next_idle = now + timedelta(minutes=20)
  absolute = now + timedelta(minutes=30)

  def transport(request: httpx.Request) -> httpx.Response:
    seen.append(request)
    return httpx.Response(200, json={
      "session_id": "rec_session",
      "status": "active",
      "idle_expires_at": next_idle.isoformat(),
      "expires_at": absolute.isoformat(),
      "idle_timeout_seconds": 20 * 60,
    })

  client = ControlClient(settings(), transport=httpx.MockTransport(transport))
  exchange = exchange_result()
  client.activity(exchange)

  assert seen[0].url.path == "/recovery/activity"
  assert seen[0].headers["authorization"] == f"Bearer {CAPABILITY}"
  assert json.loads(seen[0].content) == {"session_id": "rec_session"}
  assert exchange.idle_expires_at == next_idle
  assert exchange.expires_at == absolute


def test_last_tab_departure_finishes_after_grace_but_reload_keeps_access(monkeypatch) -> None:

  from recovery_worker import sessions as session_module

  class Timer:
    timers = []

    def __init__(self, _delay, callback, args=()):
      self.callback = callback
      self.args = args
      self.cancelled = False
      self.timers.append(self)

    def start(self):
      pass

    def cancel(self):
      self.cancelled = True

    def fire(self):
      # A cancelled timer may already have begun invoking its callback.
      self.callback(*self.args)

  monkeypatch.setattr(session_module.threading, "Timer", Timer)
  events = []

  class FakeControl:
    def exchange(self, _code, _instance):
      return exchange_result()

    def acknowledge(self, _session):
      pass

    def finish(self, _session):
      events.append("finish")
      return {"status": "finished"}

  store = SessionStore(
    control=FakeControl(), instance_id="mob_instance-1",
    on_finish_accepted=lambda _: events.append("quiesce"),
  )
  token, recovery = store.start("one-time", "mob_instance-1")
  idle = recovery.exchange.idle_expires_at
  store.tab_presence(token, "first", present=True)
  store.tab_presence(token, "second", present=True)
  store.tab_presence(token, "first", present=False)
  assert len(Timer.timers) == 1  # Only the absolute expiry timer.
  store.tab_presence(token, "second", present=False)
  old_timer = Timer.timers[-1]
  assert old_timer.callback.__name__ == "_finish_departed"
  store.tab_presence(token, "reloaded", present=True)
  assert old_timer.cancelled
  old_timer.fire()
  assert events == []
  assert recovery.exchange.idle_expires_at == idle

  store.tab_presence(token, "reloaded", present=False)
  end_timer = Timer.timers[-1]
  store.tab_presence(token, "reloaded", present=True)  # Delayed old document.
  end_timer.fire()
  assert events == ["quiesce", "finish"]
  assert store.get(token) is None
  end_timer.fire()
  assert events == ["quiesce", "finish"]


def test_browser_tab_reports_are_authenticated_origin_scoped_and_do_not_renew_idle(
  tmp_path, monkeypatch,
) -> None:
  payload = exchange_payload()
  paths = []

  def transport(request: httpx.Request) -> httpx.Response:
    paths.append(request.url.path)
    deadlines = {key: payload[key] for key in ("idle_expires_at", "expires_at")}
    if request.url.path == "/recovery/exchange":
      return httpx.Response(200, json=payload)
    if request.url.path == "/recovery/exchange/ack":
      return httpx.Response(200, json={"status": "acknowledged", **deadlines})
    if request.url.path == "/internal/recovery/exec":
      return httpx.Response(200, json={"stdout_base64": "MAo=", "stderr_base64": "",
        "exit_code": 0, **deadlines})
    raise AssertionError(request.url.path)

  monkeypatch.setattr(app_module, "harden_process", lambda: None)
  app = create_app(
    settings(), control_transport=httpx.MockTransport(transport),
    broker_path=tmp_path / "broker" / "command.sock",
  )
  origin = {"Origin": "https://worker.example", "Sec-Fetch-Site": "same-origin"}
  tab = {"tab": "a" * 32, "present": True}
  with TestClient(app, base_url="https://worker.example") as client:
    assert client.post("/api/session/tab", headers=origin, json=tab).status_code == 401
    assert client.post(
      "/session/start", data={"code": "one-time", "instance_id": "mob_instance-1"},
      headers={"Origin": ORIGIN, "Sec-Fetch-Site": "cross-site"},
    ).status_code == 200
    before = len(paths)
    assert client.post("/api/session/tab", json=tab).status_code == 403
    assert client.post("/api/session/tab", headers=origin, json={
      **tab, "present": "true",
    }).status_code == 400
    assert client.post("/api/session/tab", headers=origin, json=tab).status_code == 204
    assert client.post("/api/session/tab", headers=origin, json={
      **tab, "present": False,
    }).status_code == 204
    assert client.post("/api/session/tab", headers=origin, json={
      **tab, "tab": "b" * 32,
    }).status_code == 204
    assert len(paths) == before


def test_control_rejects_an_idle_deadline_past_the_absolute_cap() -> None:
  payload = exchange_payload()
  payload["idle_expires_at"] = (
    datetime.fromisoformat(payload["expires_at"]) + timedelta(seconds=1)
  ).isoformat()
  client = ControlClient(
    settings(),
    transport=httpx.MockTransport(
      lambda _request: httpx.Response(200, json=payload)
    ),
  )
  with pytest.raises(ProtocolError, match="deadline"):
    client.exchange("one-time", "mob_instance-1")


def test_history_and_turn_status_restore_workspace_state(
  tmp_path, monkeypatch,
) -> None:
  payload = exchange_payload()

  def transport(request: httpx.Request) -> httpx.Response:
    if request.url.path == "/recovery/exchange":
      return httpx.Response(200, json=payload)
    if request.url.path == "/recovery/exchange/ack":
      return httpx.Response(200, json={
        "status": "acknowledged",
        "idle_expires_at": payload["idle_expires_at"],
        "expires_at": payload["expires_at"],
      })
    if request.url.path == "/internal/recovery/exec":
      return httpx.Response(200, json={
        "stdout_base64": base64.b64encode(b"0\n").decode(),
        "stderr_base64": "",
        "exit_code": 0,
        "idle_expires_at": payload["idle_expires_at"],
        "expires_at": payload["expires_at"],
      })
    raise AssertionError(request.url.path)

  monkeypatch.setattr(app_module, "harden_process", lambda: None)
  app = create_app(
    settings(),
    control_transport=httpx.MockTransport(transport),
    broker_path=tmp_path / "broker" / "command.sock",
    workspace_root=tmp_path / "workspaces",
  )
  with TestClient(app, base_url="https://worker.example") as client:
    started = client.post(
      "/session/start",
      data={"code": "one-time", "instance_id": "mob_instance-1"},
      headers={"Origin": ORIGIN, "Sec-Fetch-Site": "cross-site"},
    )
    assert started.status_code == 200
    session = app.state.sessions.get(client.cookies.get(COOKIE_NAME))
    assert session is not None
    session.add_message("assistant", "Checking now.")
    session.add_tool("Bash", "mobius-ssh -- id -u")
    assert app.state.turns.claim_turn("codex") is True

    turn = client.get("/api/turn").json()
    assert turn["active"] is True
    assert turn["provider"] == "codex"
    assert isinstance(turn["started_at_ms"], int)
    assert client.get("/api/history").json()["messages"] == [
      {"role": "assistant", "content": "Checking now."},
      {
        "role": "tool",
        "content": "mobius-ssh -- id -u",
        "name": "Bash",
      },
    ]
    app.state.turns.release_turn()


def test_chat_stream_distinguishes_busy_rejection_from_accepted_turn(
  tmp_path, monkeypatch,
) -> None:
  payload = exchange_payload()

  def transport(request: httpx.Request) -> httpx.Response:
    if request.url.path in ("/recovery/exchange", "/recovery/exchange/ack", "/recovery/activity"):
      return httpx.Response(200, json={**payload, "status": "active"})
    raise AssertionError(request.url.path)

  async def fake_provider(session, _auth, _workspaces, _turn_usage):
    assert session.history()[-1].client_id == "accepted-attempt"
    yield {"type": "text", "content": "Stub response."}

  monkeypatch.setattr(chat_module, "_spawn_codex", fake_provider)
  monkeypatch.setattr(chat_module, "terminate_descendants", lambda: None)
  monkeypatch.setattr(app_module, "harden_process", lambda: None)
  monkeypatch.setattr(app_module.RecoveryRuntime, "activate", lambda *_: None)
  monkeypatch.setattr(app_module, "_target_ready", lambda *_: {})
  app = create_app(
    settings(),
    control_transport=httpx.MockTransport(transport),
    broker_path=tmp_path / "broker" / "command.sock",
  )

  def send(client, attempt):
    response = client.post(
      "/api/chat/stream",
      json={"message": "Check the service.", "provider": "codex", "client_id": attempt},
      headers={"Origin": "https://worker.example", "Sec-Fetch-Site": "same-origin"},
    )
    assert response.status_code == 200
    return [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]

  with TestClient(app, base_url="https://worker.example") as client:
    started = client.post(
      "/session/start",
      data={"code": "one-time", "instance_id": "mob_instance-1"},
      headers={"Origin": ORIGIN, "Sec-Fetch-Site": "cross-site"},
    )
    assert started.status_code == 200
    assert app.state.turns.claim_turn("codex")
    assert [event["type"] for event in send(client, "rejected-attempt")] == ["rejected"]
    assert client.get("/api/history").json()["messages"] == []
    app.state.turns.release_turn()

    assert [event["type"] for event in send(client, "accepted-attempt")] == ["accepted", "text", "done"]
    assert client.get("/api/history").json()["messages"] == [
      {"role": "user", "content": "Check the service.", "client_id": "accepted-attempt"},
    ]


def test_failed_post_exchange_probe_keeps_a_closable_browser_session(
  tmp_path, monkeypatch,
) -> None:
  paths = []

  def transport(request: httpx.Request) -> httpx.Response:
    paths.append(request.url.path)
    if request.url.path == "/recovery/exchange":
      return httpx.Response(200, json=exchange_payload())
    if request.url.path == "/recovery/exchange/ack":
      return httpx.Response(200, json={
        "status": "acknowledged",
        "idle_expires_at": exchange_payload()["idle_expires_at"],
        "expires_at": exchange_payload()["expires_at"],
      })
    if request.url.path == "/internal/recovery/exec":
      return httpx.Response(502, json={
        "error": {"message": "Railway SSH is temporarily unavailable"},
      })
    if request.url.path == "/recovery/finish":
      assert json.loads(request.content) == {"session_id": "rec_session"}
      return httpx.Response(200, json={
        "session_id": "rec_session", "status": "finished",
      })
    raise AssertionError(request.url.path)

  monkeypatch.setattr(app_module, "harden_process", lambda: None)
  app = create_app(
    settings(),
    control_transport=httpx.MockTransport(transport),
    broker_path=tmp_path / "broker" / "command.sock",
    workspace_root=tmp_path / "workspaces",
  )
  with TestClient(app, base_url="https://worker.example") as client:
    started = client.post(
      "/session/start",
      data={"code": "one-time", "instance_id": "mob_instance-1"},
      headers={"Origin": ORIGIN, "Sec-Fetch-Site": "cross-site"},
    )
    assert started.status_code == 200
    assert "Railway SSH is temporarily unavailable" in started.text
    assert COOKIE_NAME in client.cookies

    blocked = client.get("/api/providers")
    assert blocked.status_code == 503
    assert blocked.json()["error"]["code"] == "target_unavailable"

    legacy_finish = client.post(
      "/api/finish",
      json={"outcome": "cancelled"},
      headers={
        "Origin": "https://worker.example",
        "Sec-Fetch-Site": "same-origin",
      },
    )
    assert legacy_finish.status_code == 400
    assert legacy_finish.json()["error"]["code"] == "invalid_request"

    finished = client.post(
      "/api/finish",
      json={},
      headers={
        "Origin": "https://worker.example",
        "Sec-Fetch-Site": "same-origin",
      },
    )
    assert finished.status_code == 200
    assert finished.json() == {"status": "finished"}

  assert paths[-1] == "/recovery/finish"


def test_unexpected_post_exchange_failure_keeps_an_authenticated_page(
  tmp_path, monkeypatch,
) -> None:
  def fail_activate(_session) -> None:
    raise RuntimeError("internal detail")

  def transport(request: httpx.Request) -> httpx.Response:
    if request.url.path == "/recovery/exchange":
      return httpx.Response(200, json=exchange_payload())
    if request.url.path == "/recovery/exchange/ack":
      return httpx.Response(200, json={
        "status": "acknowledged",
        "idle_expires_at": exchange_payload()["idle_expires_at"],
        "expires_at": exchange_payload()["expires_at"],
      })
    raise AssertionError(request.url.path)

  monkeypatch.setattr(app_module, "harden_process", lambda: None)
  app = create_app(
    settings(),
    control_transport=httpx.MockTransport(transport),
    broker_path=tmp_path / "broker" / "command.sock",
    workspace_root=tmp_path / "workspaces",
  )
  monkeypatch.setattr(app.state.runtime, "activate", fail_activate)
  with TestClient(app, base_url="https://worker.example") as client:
    started = client.post(
      "/session/start",
      data={"code": "one-time", "instance_id": "mob_instance-1"},
      headers={"Origin": ORIGIN, "Sec-Fetch-Site": "cross-site"},
    )

  assert started.status_code == 200
  assert COOKIE_NAME in started.cookies
  assert "could not prepare the target connection" in started.text
  assert "internal detail" not in started.text


def test_brand_assets_are_a_fixed_same_origin_set(monkeypatch, tmp_path) -> None:
  monkeypatch.setattr(app_module, "harden_process", lambda: None)
  app = create_app(
    settings(),
    control_transport=httpx.MockTransport(lambda request: httpx.Response(404)),
    broker_path=tmp_path / "broker" / "command.sock",
    workspace_root=tmp_path / "workspaces",
  )
  with TestClient(app, base_url="https://worker.example") as client:
    page = client.get("/")
    policy = page.headers["Content-Security-Policy"]
    assert "default-src 'none'" in policy
    assert "font-src 'self'; img-src 'self'" in policy
    referenced = set(re.findall(r"""(?:url\(|src=|href=)['"](/assets/[^'"]+)['"]""", page.text))
    assert referenced and referenced <= {f"/assets/{name}" for name in ASSETS}
    assert "https://" not in page.text.replace(ORIGIN, "")

    for name, (content, media_type) in ASSETS.items():
      served = client.get(f"/assets/{name}")
      assert served.status_code == 200
      assert served.headers["content-type"].startswith(media_type)
      assert served.headers["X-Content-Type-Options"] == "nosniff"
      assert served.content == content

    for name in ("app.py", "LICENSE-Inter.txt", "..%2Fapp.py"):
      assert client.get(f"/assets/{name}").status_code == 404


def test_brain_reads_do_not_renew_a_session_and_only_the_owner_can_set_choices(
  tmp_path, monkeypatch,
) -> None:
  payload = exchange_payload()
  paths = []

  def transport(request: httpx.Request) -> httpx.Response:
    paths.append(request.url.path)
    if request.url.path == "/recovery/exchange":
      return httpx.Response(200, json=payload)
    if request.url.path == "/recovery/exchange/ack":
      return httpx.Response(200, json={"status": "acknowledged",
        "idle_expires_at": payload["idle_expires_at"],
        "expires_at": payload["expires_at"]})
    if request.url.path == "/internal/recovery/exec":
      return httpx.Response(200, json={"stdout_base64": "MAo=", "stderr_base64": "",
        "exit_code": 0, "idle_expires_at": payload["idle_expires_at"],
        "expires_at": payload["expires_at"]})
    raise AssertionError(request.url.path)

  usage_reads = []
  usage = {"windows": [{"label": "Weekly", "used_percent": 23, "resets_at": None}]}
  def read(_auth, generation):
    usage_reads.append(generation)
    return usage

  monkeypatch.setattr(app_module, "harden_process", lambda: None)
  monkeypatch.setattr(app_module, "read_claude_usage", read)
  app = create_app(
    settings(), control_transport=httpx.MockTransport(transport),
    broker_path=tmp_path / "broker" / "command.sock",
  )
  monkeypatch.setattr(app.state.providers, "status", lambda: {"claude": True, "codex": False})
  with TestClient(app, base_url="https://worker.example") as client:
    assert client.get("/api/brain/claude").status_code == 401
    assert client.get("/api/brain-usage").status_code == 401
    assert client.post(
      "/session/start", data={"code": "one-time", "instance_id": "mob_instance-1"},
      headers={"Origin": ORIGIN, "Sec-Fetch-Site": "cross-site"},
    ).status_code == 200
    before = len(paths)
    brain = client.get("/api/brain/claude").json()
    assert brain["usage"] == usage and brain["context"] is None
    assert any(model["id"] == "opus" for model in brain["models"])
    assert brain["selected_effort"] is None and brain["default_effort"] == "medium"
    assert client.get("/api/brain/codex").json() == {
      "connected": False, "models": [], "selected_model": None,
      "selected_effort": None, "default_effort": None, "efforts": [],
      "usage": None, "context": None,
    }
    empty_usage = {"input_tokens": 0, "output_tokens": 0, "reported_turns": 0, "total_turns": 0}
    assert client.get("/api/brain-usage").json() == empty_usage
    assert client.put("/api/brain/claude", json={"model": "opus"}).status_code == 403
    same_origin = {"Origin": "https://worker.example", "Sec-Fetch-Site": "same-origin"}
    invalid = client.put("/api/brain/claude", headers=same_origin, json={"model": "not-in-picker"})
    assert invalid.status_code == 400
    pick = client.put("/api/brain/claude", headers=same_origin, json={"model": "opus"})
    assert pick.json() == {"selected_model": "opus", "selected_effort": None}
    assert client.put("/api/brain/claude", headers=same_origin, json={"effort": "xhigh"}).json() == {
      "selected_model": "opus", "selected_effort": "xhigh",
    }
    invalid_effort = client.put("/api/brain/claude", headers=same_origin, json={
      "model": "sonnet", "effort": "ultracode",
    })
    assert invalid_effort.status_code == 400
    assert invalid_effort.json()["error"]["code"] == "invalid_effort"
    assert client.put("/api/brain/codex", headers=same_origin, json={"effort": "low"}).status_code == 401

    session = app.state.sessions.get(client.cookies.get(COOKIE_NAME))
    session.brain.claude.context = {"used": 123, "maximum": 1000, "model": "claude-opus"}
    selected = client.get("/api/brain/claude").json()
    assert selected["context"]["used"] == 123
    assert (selected["selected_model"], selected["selected_effort"]) == ("opus", "xhigh")
    assert app.state.turns.claim_turn("claude")
    blocked = client.put("/api/brain/claude", headers=same_origin, json={"effort": None})
    assert blocked.status_code == 409
    app.state.turns.release_turn()
    assert client.put("/api/brain/claude", headers=same_origin, json={"model": None}).json() == {
      "selected_model": None, "selected_effort": "xhigh",
    }
    assert client.put("/api/brain/claude", headers=same_origin, json={"effort": None}).json() == {
      "selected_model": None, "selected_effort": None,
    }
    assert client.get("/api/brain/claude").json()["context"] is None
    session.brain.chat_usage.total_turns = 2
    session.brain.chat_usage.report((129, 9))
    assert client.get("/api/brain-usage").json() == {
      "input_tokens": 129, "output_tokens": 9, "reported_turns": 1, "total_turns": 2,
    }
    assert len(usage_reads) == 1
    assert len(paths) == before

    old_token = client.cookies.get(COOKIE_NAME)
    payload["session_id"] = "rec_replacement"
    assert client.post(
      "/session/start", data={"code": "new-handoff", "instance_id": "mob_instance-1"},
      headers={"Origin": ORIGIN, "Sec-Fetch-Site": "cross-site"},
    ).status_code == 200
    assert client.get("/api/brain-usage").json() == empty_usage
    assert app.state.sessions.get(old_token) is None
