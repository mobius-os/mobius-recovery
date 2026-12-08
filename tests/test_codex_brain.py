from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from recovery_worker import codex_brain
from recovery_worker.brain import ProviderBrain
from recovery_worker.codex_brain import (
  codex_context, codex_limits_usage, codex_models, codex_turn_tokens, codex_usage,
  merge_codex_limits, open_codex, refresh_codex_brain, start_codex_turn,
)
from recovery_worker.protocol import ProtocolError
from recovery_worker.providers import ProviderAuth


# A fake stdio binary drives the same process, handshake, request, and
# notification paths as the pinned CLI without an account or provider call.
FAKE_CODEX = """#!/usr/bin/env python3
import json, os, sys
from pathlib import Path
assert sys.argv[1:4] == ["app-server", "--listen", "stdio://"]
home = Path(os.environ["CODEX_HOME"])
assert home.parent == Path(os.environ["HOME"])
assert set(p.name for p in home.iterdir()) == {"auth.json"}
assert home.joinpath("auth.json").read_text() == "test-only login"
assert not Path.cwd().is_relative_to(home)
assert "MOBIUS_RECOVERY_BOOTSTRAP_SECRET" not in os.environ
thread_id, turn_id = "thread_test", "turn_test"
for line in sys.stdin:
  message = json.loads(line)
  method = message.get("method")
  if method == "initialized":
    continue
  if method == "initialize":
    opted_out = message["params"]["capabilities"]["optOutNotificationMethods"]
    assert "item/commandExecution/outputDelta" in opted_out
    assert "item/agentMessage/delta" in opted_out
    result = {}
  elif method == "model/list":
    result = {"data": [{
      "model": "fixture-model", "displayName": "Fixture Model",
      "description": "Supports two reasoning levels",
      "supportedReasoningEfforts": [{"reasoningEffort": "low"}, {"reasoningEffort": "xhigh"}],
      "defaultReasoningEffort": "low", "isDefault": True,
    }]}
  elif method == "account/rateLimits/read":
    result = {"rateLimits": {"primary": {"usedPercent": 33, "windowDurationMins": 300}}}
  elif method == "thread/start":
    params = message["params"]
    Path(SEEN_CWD).write_text(json.dumps({"process": os.getcwd(), "thread": params["cwd"]}))
    assert params["ephemeral"] is True
    assert params["model"] == "fixture-model"
    assert params["approvalPolicy"] == "never"
    assert params["developerInstructions"] == "test instructions"
    result = {"thread": {"id": thread_id, "ephemeral": True}, "model": params["model"]}
  elif method == "turn/start":
    assert message["params"]["threadId"] == thread_id
    assert message["params"]["input"][0]["text"] == "hello"
    assert message["params"]["effort"] == "xhigh"
    # Allow a notification to race ahead of the acknowledgement.
    print(json.dumps({"method":"thread/tokenUsage/updated","params": {
      "threadId": thread_id, "turnId": turn_id,
      "tokenUsage": {"last": {"inputTokens": 120, "totalTokens": 190},
                     "total": {"inputTokens": 800, "cachedInputTokens": 400,
                               "outputTokens": 75, "reasoningOutputTokens": 50},
                     "modelContextWindow": 1000},
    }}), flush=True)
    result = {"turn":{"id": turn_id}}
  else:
    raise AssertionError(method)
  print(json.dumps({"id": message["id"], "result": result}), flush=True)
"""


def _install_fake_codex(tmp_path, monkeypatch) -> tuple[Path, Path, Path]:
  old_home = tmp_path / "old"
  old_home.mkdir()
  old_home.joinpath("auth.json").write_text("test-only login")
  old_home.joinpath("config.toml").write_text("should not be loaded")
  workspace = tmp_path / "workspace"
  workspace.mkdir()
  seen_cwd = tmp_path / "seen-cwd.json"
  binary = tmp_path / "codex"
  binary.write_text(FAKE_CODEX.replace("SEEN_CWD", repr(str(seen_cwd))))
  binary.chmod(0o700)
  monkeypatch.setattr(codex_brain, "CODEX_DIR", old_home)
  monkeypatch.setattr(codex_brain.shutil, "which", lambda name: str(binary))
  return old_home, workspace, seen_cwd


def test_codex_runs_in_the_read_only_package_dir_not_the_session_workspace(
  tmp_path, monkeypatch,
) -> None:
  # Unlike Claude (`--safe-mode`), App Server has no single switch that stops
  # loading AGENTS.md, `.codex/config.toml` and skills from its cwd, so a
  # previous turn must not be able to write there. See _WORKER_CWD.
  _, workspace, seen_cwd = _install_fake_codex(tmp_path, monkeypatch)
  workspace.joinpath("AGENTS.md").write_text("planted by an earlier turn")
  workspace.joinpath(".codex").mkdir()
  workspace.joinpath(".codex", "config.toml").write_text('model = "planted"\n')

  async def check() -> None:
    providers = ProviderAuth()
    async with open_codex(providers, providers.active_generation(), workspace, timeout=5) as client:
      await start_codex_turn(client, "hello", "test instructions", "fixture-model", "xhigh")

  asyncio.run(check())
  package_dir = Path(codex_brain.__file__).resolve().parent
  assert codex_brain._WORKER_CWD == package_dir
  seen = json.loads(seen_cwd.read_text())
  assert seen == {"process": str(package_dir), "thread": str(package_dir)}
  for cwd in seen.values():
    assert not Path(cwd).is_relative_to(workspace)


def test_codex_probe_and_turn_use_a_clean_home_and_only_provider_reported_values(
  tmp_path, monkeypatch,
) -> None:
  old_home, workspace, _ = _install_fake_codex(tmp_path, monkeypatch)

  async def check() -> None:
    providers = ProviderAuth()
    generation = providers.active_generation()
    brain = ProviderBrain()
    await refresh_codex_brain(brain, providers, generation, workspace)
    assert brain.models == [{
      "id": "fixture-model", "label": "Fixture Model",
      "subtitle": "Supports two reasoning levels", "default_effort": "low",
      "is_default": True,
      "efforts": [{"id": "low", "label": "Low"}, {"id": "xhigh", "label": "Extra high"}],
    }]
    assert brain.options(connected=True)["default_effort"] == "low"
    assert brain.options(connected=True)["efforts"] == brain.models[0]["efforts"]
    assert brain.usage == {"windows": [{
      "label": "5-hour limit", "used_percent": 33, "resets_at": None,
    }]}
    brain.select(None, "xhigh")
    assert brain.effort == "xhigh"
    brain.select("fixture-model", "xhigh")
    async with open_codex(providers, generation, workspace, timeout=5) as client:
      thread_id, turn_id, model = await start_codex_turn(
        client, "hello", "test instructions", brain.model, brain.effort,
      )
      notice = await anext(client.events())
      assert notice["params"]["threadId"] == thread_id
      assert notice["params"]["turnId"] == turn_id
      assert codex_context(notice["params"], model) == {
        "used": 120, "maximum": 1000, "model": "fixture-model",
      }
      assert codex_turn_tokens(notice["params"]) == (800, 75)
    assert list(workspace.iterdir()) == []
    assert old_home.joinpath("auth.json").is_file()
    assert old_home.joinpath("config.toml").is_file()

  asyncio.run(check())


def test_codex_catalog_and_usage_ignore_hidden_or_malformed_rows() -> None:
  assert codex_models({"data": [
    {"model": "visible", "displayName": "Visible"},
    {"model": "hidden", "displayName": "Hidden", "hidden": True},
    {"model": "visible", "displayName": "Duplicate"},
    {"model": "invalid", "displayName": []},
  ]}) == [{"id": "visible", "label": "Visible", "efforts": [], "default_effort": None}]
  assert codex_models({"data": True}) == []
  assert codex_usage({"rateLimits": {"secondary": {"usedPercent": False}}}) is None
  assert codex_context({"tokenUsage": {"total": {"inputTokens": 900}}}, None) is None
  assert codex_turn_tokens({"tokenUsage": {"last": {"inputTokens": 20, "outputTokens": 2}}}) is None
  assert codex_turn_tokens({"tokenUsage": {"total": {"inputTokens": 900}}}) is None
  assert codex_turn_tokens({"tokenUsage": {
    "total": {"inputTokens": True, "outputTokens": 0},
  }}) is None


def test_switching_model_revalidates_chosen_effort_atomically() -> None:
  models = codex_models({"data": [{
    "model": "reasoning", "displayName": "Reasoning", "isDefault": True,
    "supportedReasoningEfforts": [
      {"reasoningEffort": "xhigh"}, {"reasoningEffort": "low"},
      {"reasoningEffort": "xhigh"}, {"reasoningEffort": None}, "high",
    ],
  }, {
    "model": "light", "displayName": "Light",
    "supportedReasoningEfforts": [{"reasoningEffort": "low"}],
  }]})
  default = models[0]
  assert default["is_default"] is True and "is_default" not in models[1]
  assert [effort["id"] for effort in default["efforts"]] == ["xhigh", "low"]
  brain = ProviderBrain(models=models, default_model_efforts=default["efforts"])
  brain.select("reasoning", "xhigh")
  brain.context = {"used": 12}
  with pytest.raises(ProtocolError) as invalid:
    brain.select("light", "xhigh")
  assert invalid.value.code == "invalid_effort"
  assert (brain.model, brain.effort, brain.context) == ("reasoning", "xhigh", {"used": 12})
  brain.select("light", brain.effort, keep_if_supported=True)
  assert (brain.model, brain.effort, brain.context) == ("light", None, None)
  brain.select("light", "low")
  brain.select(None, brain.effort, keep_if_supported=True)
  assert (brain.model, brain.effort) == (None, "low")


def test_codex_does_not_start_a_turn_if_local_instructions_were_loaded() -> None:
  class UnexpectedInstructions:
    async def request(self, method, params):
      assert method == "thread/start"
      return {"instructionSources": ["/unexpected/config/AGENTS.md"]}

  with pytest.raises(ProtocolError, match="Unexpected local instructions"):
    asyncio.run(start_codex_turn(UnexpectedInstructions(), "hello", "instructions", None))


def test_rolling_rate_limit_updates_merge_into_the_shown_bucket() -> None:
  read = {
    "rateLimits": {"limitId": "other", "primary": {"usedPercent": 3, "windowDurationMins": 300}},
    "rateLimitsByLimitId": {"codex": {
      "limitId": "codex",
      "primary": {"usedPercent": 62, "windowDurationMins": 300},
      "secondary": {"usedPercent": 40, "windowDurationMins": 10080},
    }},
  }
  shown = codex_usage(read)
  assert [w["used_percent"] for w in shown["windows"]] == [62, 40]
  current = read["rateLimitsByLimitId"]["codex"]
  # A sparse update keeps the window it does not mention.
  merged = merge_codex_limits(current, {
    "limitId": "codex", "primary": None,
    "secondary": {"usedPercent": 41, "windowDurationMins": 10080},
  })
  assert codex_limits_usage(merged) == {"windows": [
    {"label": "5-hour limit", "used_percent": 62, "resets_at": None},
    {"label": "Weekly limit", "used_percent": 41, "resets_at": None},
  ]}
  # Another bucket never replaces the shown one.
  assert merge_codex_limits(current, {
    "limitId": "other", "primary": {"usedPercent": 3, "windowDurationMins": 300},
  }) is None
  # Without a read yet, only Codex's own bucket (or an unnamed one) applies.
  assert merge_codex_limits(None, {"limitId": "other", "primary": {"usedPercent": 1}}) is None
  assert codex_limits_usage(merge_codex_limits(None, {
    "primary": {"usedPercent": 5, "windowDurationMins": 300},
  }))["windows"][0]["used_percent"] == 5
  assert merge_codex_limits(current, "not a snapshot") is None
