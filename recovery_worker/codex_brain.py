"""Bounded stdio Codex App Server access using Recovery's own login only."""

from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
import stat
import tempfile
import time
from collections import deque
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path

from .brain import ProviderBrain, effort_choice
from .provider_process import terminate_process
from .protocol import ProtocolError
from .providers import CODEX_DIR, ProviderAuth, subprocess_env


_MAX_LINE = 1024 * 1024
_MAX_OUTPUT = 16 * 1024 * 1024
_MAX_QUEUED = 128
# The runner reads only completed items; streamed deltas would repeat the
# same output (and count it against _MAX_OUTPUT) before the completed item.
_UNUSED_NOTIFICATIONS = (
  "item/agentMessage/delta",
  "item/plan/delta",
  "item/commandExecution/outputDelta",
  "item/fileChange/outputDelta",
  "item/reasoning/summaryTextDelta",
  "item/reasoning/summaryPartAdded",
  "item/reasoning/textDelta",
)
# The image owns this directory, not the agent. A fresh home plus this cwd
# keeps host/user/previous-turn config, rules, and instructions out of App
# Server (which does not take exec's --ignore-user-config / --ignore-rules).
# Claude runs in the writable session workspace because `--safe-mode` turns
# off every cwd customization in one switch. App Server has no equivalent: in
# the workspace it loads what an earlier turn could plant there, namely
# AGENTS.md (project_doc_max_bytes=0 stops it), `.codex/config.toml` (and
# hooks and rules), which thread/start auto-trusts for a writable sandbox, and
# repo skills, which still reach the prompt with the first two turned off.
# Checked on Codex 0.166 and 0.173. Keep this cwd unless one switch covers all
# of these.
_WORKER_CWD = Path(__file__).resolve().parent


class CodexWire:
  def __init__(self, process: asyncio.subprocess.Process, timeout: float):
    self.process = process
    self.deadline = time.monotonic() + timeout
    self.output_size = 0
    self.sequence = 0
    self.pending = deque()

  async def send(self, data: dict) -> None:
    self.process.stdin.write((json.dumps(data, ensure_ascii=False) + "\n").encode())
    await asyncio.wait_for(self.process.stdin.drain(), self.deadline - time.monotonic())

  async def read(self) -> dict:
    while True:
      line = await asyncio.wait_for(self.process.stdout.readline(), self.deadline - time.monotonic())
      self.output_size += len(line)
      if not line or self.output_size > _MAX_OUTPUT:
        raise ProtocolError("provider_unavailable", "Codex stopped responding.", 502)
      try:
        packet = json.loads(line)
      except (ValueError, UnicodeError):
        continue
      if isinstance(packet, dict):
        return packet

  async def request(self, method: str, params: dict | None = None) -> dict:
    self.sequence += 1
    request_id = self.sequence
    packet: dict = {"id": request_id, "method": method}
    if params is not None:
      packet["params"] = params
    await self.send(packet)
    while True:
      packet = await self.read()
      # Server requests must never inherit authority from this client.
      if "method" in packet and "id" in packet:
        await self.reject_request(packet)
        continue
      if packet.get("id") != request_id:
        if len(self.pending) >= _MAX_QUEUED:
          raise ProtocolError("provider_unavailable", "Codex sent too many pending events.", 502)
        self.pending.append(packet)
        continue
      if isinstance(packet.get("result"), dict):
        return packet["result"]
      raise ProtocolError("provider_unavailable", "Codex could not complete the request.", 502)

  async def reject_request(self, packet: dict) -> None:
    await self.send({
      "id": packet["id"],
      "error": {"code": -32601, "message": "Recovery does not support this request."},
    })

  async def events(self) -> AsyncIterator[dict]:
    while True:
      packet = self.pending.popleft() if self.pending else await self.read()
      if "method" in packet and "id" in packet:
        await self.reject_request(packet)
      elif "method" in packet:
        yield packet


@asynccontextmanager
async def open_codex(
  providers: ProviderAuth, generation: int, workspace: Path, *,
  timeout: float, broker_socket: str | None = None,
) -> AsyncIterator[CodexWire]:
  binary = shutil.which("codex")
  if not binary:
    raise ProtocolError("provider_missing", "Codex CLI is unavailable.", 503)
  with tempfile.TemporaryDirectory(prefix="codex-", dir=workspace, ignore_cleanup_errors=True) as home:
    home = Path(home)
    codex_home = home / ".codex"
    codex_home.mkdir(mode=0o700)
    env = subprocess_env()
    env.update({"HOME": str(home), "CODEX_HOME": str(codex_home)})
    if broker_socket:
      env["MOBIUS_RECOVERY_BROKER_SOCKET"] = broker_socket
    with providers.launch_guard(generation):
      # Share only the login file, never the old config tree. The pinned
      # Codex file store refreshes the inode in place, so refresh rotations
      # remain visible to the same Recovery session's next invocation.
      auth = CODEX_DIR / "auth.json"
      try:
        if not stat.S_ISREG(auth.lstat().st_mode):
          raise FileNotFoundError
        os.link(auth, codex_home / "auth.json", follow_symlinks=False)
      except FileNotFoundError as exc:
        raise ProtocolError("provider_auth_required", "Connect Codex before sending.", 401) from exc
      process = await asyncio.create_subprocess_exec(
        binary, "app-server", "--listen", "stdio://",
        "-c", 'cli_auth_credentials_store="file"',
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL, close_fds=True, env=env,
        cwd=_WORKER_CWD, start_new_session=True, limit=_MAX_LINE,
      )
    try:
      client = CodexWire(process, timeout)
      await client.request("initialize", {
        "clientInfo": {"name": "mobius_recovery", "title": "Möbius Recovery", "version": "1"},
        "capabilities": {"optOutNotificationMethods": list(_UNUSED_NOTIFICATIONS)},
      })
      await client.send({"method": "initialized"})
      yield client
    finally:
      await terminate_process(process)


def _effort_id(value: object) -> str | None:
  if isinstance(value, str) and re.fullmatch(r"[a-z][a-z0-9_-]{0,31}", value):
    return value
  return None


def codex_models(response: dict) -> list[dict]:
  result = []
  seen = set()
  entries = response.get("data")
  for entry in entries[:100] if isinstance(entries, list) else []:
    if not isinstance(entry, dict) or entry.get("hidden") is True:
      continue
    name, label = entry.get("model"), entry.get("displayName")
    if (
      isinstance(name, str) and 0 < len(name) <= 128 and name not in seen
      and isinstance(label, str) and 0 < len(label) <= 128
    ):
      options = entry.get("supportedReasoningEfforts")
      efforts: dict[str, dict[str, str]] = {}
      for option in options[:30] if isinstance(options, list) else []:
        if isinstance(option, dict) and (effort := _effort_id(option.get("reasoningEffort"))):
          efforts[effort] = effort_choice(effort)
      model = {
        "id": name, "label": label, "efforts": list(efforts.values()),
        "default_effort": _effort_id(entry.get("defaultReasoningEffort")),
      }
      description = entry.get("description")
      if isinstance(description, str) and description.strip():
        model["subtitle"] = description.strip()[:256]
      if entry.get("isDefault") is True:
        model["is_default"] = True
      result.append(model)
      seen.add(name)
  return result


def _reset_at(seconds: object) -> str | None:
  if not isinstance(seconds, (float, int)) or isinstance(seconds, bool):
    return None
  try:
    return datetime.fromtimestamp(seconds, timezone.utc).isoformat()
  except (OverflowError, OSError, ValueError):
    return None


def codex_limits(response: dict) -> dict | None:
  """The rate-limit bucket Recovery shows: Codex's own, else the default."""
  buckets = response.get("rateLimitsByLimitId")
  if not isinstance(buckets, dict):
    buckets = {}
  limits = buckets.get("codex") or response.get("rateLimits")
  return limits if isinstance(limits, dict) else None


def merge_codex_limits(current: dict | None, update: object) -> dict | None:
  """Apply an ``account/rateLimits/updated`` notification.

  It is a sparse rolling update for one bucket: merge its non-null values
  into the last read snapshot, and ignore buckets other than the shown one.
  Returns None when the update does not apply."""
  if not isinstance(update, dict):
    return None
  limit_id = update.get("limitId")
  shown_id = current.get("limitId") if current else None
  if limit_id is not None and limit_id != (shown_id or "codex"):
    return None
  merged = dict(current or {})
  merged.update({key: value for key, value in update.items() if value is not None})
  return merged


def codex_usage(response: dict) -> dict | None:
  return codex_limits_usage(codex_limits(response))


def codex_limits_usage(limits: dict | None) -> dict | None:
  if not isinstance(limits, dict):
    return None
  windows = []
  for key, fallback in (("primary", "Session"), ("secondary", "Weekly")):
    row = limits.get(key)
    if not isinstance(row, dict):
      continue
    used = row.get("usedPercent")
    if type(used) not in {int, float} or not 0 <= used < float("inf"):
      continue
    duration = row.get("windowDurationMins")
    label = {300: "5-hour limit", 10080: "Weekly limit"}.get(
      duration if type(duration) is int else None, fallback,
    )
    windows.append({"label": label, "used_percent": used, "resets_at": _reset_at(row.get("resetsAt"))})
  return {"windows": windows} if windows else None


def codex_context(params: dict, model: str | None) -> dict | None:
  usage = params.get("tokenUsage")
  if not isinstance(usage, dict):
    return None
  last = usage.get("last")
  if not isinstance(last, dict):
    return None
  used, maximum = last.get("inputTokens"), usage.get("modelContextWindow")
  if type(used) is not int or used <= 0:
    return None
  return {
    "used": used,
    "maximum": maximum if type(maximum) is int and maximum > 0 else None,
    "model": model,
  }


def codex_turn_tokens(params: dict) -> tuple[int, int] | None:
  """Use the thread total; Recovery opens a fresh ephemeral thread per turn."""
  usage = params.get("tokenUsage")
  total = usage.get("total") if isinstance(usage, dict) else None
  if not isinstance(total, dict):
    return None
  used, output = total.get("inputTokens"), total.get("outputTokens")
  if any(type(value) is not int or value < 0 for value in (used, output)):
    return None
  # Codex input already includes cache, and output already includes reasoning.
  return used, output


async def start_codex_turn(
  client: CodexWire, prompt: str, system_prompt: str, model: str | None,
  effort: str | None = None,
) -> tuple[str, str, str | None]:
  response = await client.request("thread/start", {
    "ephemeral": True, "cwd": str(_WORKER_CWD),
    # These are the previous Recovery exec runner's tool permissions; the
    # App Server cannot inherit permissions from any browser-supplied value.
    "sandbox": "danger-full-access", "approvalPolicy": "never",
    "developerInstructions": system_prompt,
    **({"model": model} if model else {}),
  })
  if response.get("instructionSources"):
    raise ProtocolError("provider_unavailable", "Unexpected local instructions in Codex Recovery.", 502)
  thread = response.get("thread")
  if not isinstance(thread, dict) or not thread.get("id") or thread.get("ephemeral") is not True:
    raise ProtocolError("provider_unavailable", "Codex did not open an ephemeral Recovery thread.", 502)
  turn = await client.request("turn/start", {
    "threadId": thread["id"], "input": [{"type": "text", "text": prompt, "text_elements": []}],
    **({"effort": effort} if effort is not None else {}),
  })
  started = turn.get("turn")
  turn_id = started.get("id") if isinstance(started, dict) else None
  if not isinstance(turn_id, str):
    raise ProtocolError("provider_unavailable", "Codex did not start the Recovery turn.", 502)
  return thread["id"], turn_id, response.get("model") or model


async def refresh_codex_brain(
  brain: ProviderBrain, providers: ProviderAuth, generation: int, workspace: Path,
) -> None:
  try:
    async with open_codex(providers, generation, workspace, timeout=5) as client:
      if not brain.models:
        response = await client.request("model/list", {"limit": 100, "includeHidden": False})
        brain.models = codex_models(response)
        default = next((model for model in brain.models if model.get("is_default")), None)
        if default is not None:
          brain.default_model_efforts = default["efforts"]
          brain.default_effort = default["default_effort"]
      brain.rate_limits = codex_limits(await client.request("account/rateLimits/read"))
      brain.usage = codex_limits_usage(brain.rate_limits)
  except (OSError, ProtocolError, TimeoutError, ValueError):
    brain.rate_limits = None
    brain.usage = None
