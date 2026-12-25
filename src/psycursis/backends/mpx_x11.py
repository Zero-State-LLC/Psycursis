"""Tier 2 Linux X11 Multi-Pointer X (MPX / XInput2) master pointer manager."""

from __future__ import annotations

import asyncio
import atexit
import logging
import os
import re
import shutil
import subprocess
import sys
from collections.abc import Awaitable, Callable
from typing import Any

from ..models import BackendTier

logger = logging.getLogger(__name__)

CommandRunner = Callable[[list[str]], Awaitable[tuple[int, str, str]]]


async def _default_runner(cmd: list[str]) -> tuple[int, str, str]:
    proc = await asyncio.create_subprocess_exec(
        *cmd,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    stdout, stderr = await proc.communicate()
    return (
        proc.returncode or 0,
        stdout.decode("utf-8", errors="replace"),
        stderr.decode("utf-8", errors="replace"),
    )


class LinuxMpxBackend:
    """Allocates, lists, and cleans up X11 XI2 virtual master pointers."""

    name = BackendTier.LINUX_MPX.value

    def __init__(self, runner: CommandRunner | None = None, prefix: str = "psycursis-mpx-") -> None:
        self._runner = runner or _default_runner
        self._prefix = prefix
        self._created_masters: list[str] = []
        if self._runner is _default_runner:
            atexit.register(self._atexit_cleanup)

    def _atexit_cleanup(self) -> None:
        if not self._created_masters or shutil.which("xinput") is None:
            return
        for name in list(self._created_masters):
            master_name = name if name.endswith(" pointer") else f"{name} pointer"
            try:
                subprocess.run(
                    ["xinput", "remove-master", master_name],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=2.0,
                    check=False,
                )
            except (OSError, subprocess.SubprocessError) as exc:
                logger.debug("xinput remove-master cleanup failed for %s: %s", master_name, exc)
        self._created_masters.clear()

    def is_available(self) -> bool:
        if self._runner is not _default_runner:
            return True
        return (
            sys.platform.startswith("linux")
            and bool(os.environ.get("DISPLAY"))
            and shutil.which("xinput") is not None
        )

    async def allocate_masters(self, count: int) -> list[str]:
        """Create up to `count` virtual master pointers via `xinput create-master`."""
        created: list[str] = []
        for idx in range(count):
            name = f"{self._prefix}{idx}"
            rc, _out, err = await self._runner(["xinput", "create-master", name])
            if rc != 0:
                raise RuntimeError(f"Failed to create MPX master {name!r}: {err.strip()}")
            self._created_masters.append(name)
            created.append(name)
        return created

    async def list_masters(self) -> list[dict[str, Any]]:
        """Parse `xinput list --short` and return master pointer entries."""
        rc, out, err = await self._runner(["xinput", "list", "--short"])
        if rc != 0:
            raise RuntimeError(f"xinput list failed: {err.strip()}")
        masters: list[dict[str, Any]] = []
        for line in out.splitlines():
            if "master" not in line or "pointer" not in line:
                continue
            match = re.search(r"([A-Za-z0-9_.:\- ]+?)\s+id=(\d+)", line)
            if match:
                masters.append(
                    {
                        "name": match.group(1).strip(" ⎜↳⎡⎣"),
                        "id": int(match.group(2)),
                    }
                )
        return masters

    async def cleanup_masters(self, names: list[str] | None = None) -> list[str]:
        """Remove allocated virtual master pointers via `xinput remove-master`."""
        targets = list(names) if names is not None else list(self._created_masters)
        removed: list[str] = []
        for name in targets:
            master_name = name if name.endswith(" pointer") else f"{name} pointer"
            rc, _out, _err = await self._runner(["xinput", "remove-master", master_name])
            if rc == 0:
                removed.append(name)
                if name in self._created_masters:
                    self._created_masters.remove(name)
        return removed
