# SPDX-License-Identifier: Apache-2.0
"""Run repository Blender scripts in a separate process."""

from __future__ import annotations

import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, List, Optional, Sequence


REPO_ROOT = Path(__file__).resolve().parents[1]
BLENDER_SCRIPTS = REPO_ROOT / "blender"
DONOR_VRM_BLEND = REPO_ROOT / "assets" / "donor" / "donor-vrm.blend"


@dataclass(frozen=True)
class BlenderRunner:
    get_executable: Callable[[], str]

    def command(self, script: Path, *, factory_startup: bool = False) -> List[str]:
        cmd = [self.get_executable(), "--background"]
        if factory_startup:
            cmd.append("--factory-startup")
        return [*cmd, "--python-exit-code", "1", "--python", str(script), "--"]

    def run(
        self, script: Path, args: Sequence[str], *, factory_startup: bool = False,
        cwd: Optional[Path] = None, timeout: Optional[float] = None,
    ) -> subprocess.CompletedProcess:
        cmd = [*self.command(script, factory_startup=factory_startup), *args]
        return subprocess.run(cmd, cwd=cwd, timeout=timeout, capture_output=True, text=True, check=False)
