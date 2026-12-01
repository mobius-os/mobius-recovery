"""Terminate a provider command as a process group, including on cancellation."""

from __future__ import annotations

import asyncio
import os
import signal


def _signal_group(proc: asyncio.subprocess.Process, sig: int) -> None:
  try:
    os.killpg(proc.pid, sig)
  except (ProcessLookupError, PermissionError):
    pass


async def terminate_process(proc: asyncio.subprocess.Process) -> None:
  if proc.returncode is not None:
    return
  _signal_group(proc, signal.SIGTERM)
  try:
    await asyncio.wait_for(proc.wait(), 3)
    return
  except (asyncio.TimeoutError, asyncio.CancelledError):
    pass
  _signal_group(proc, signal.SIGKILL)
  try:
    await proc.wait()
  except asyncio.CancelledError:
    pass
