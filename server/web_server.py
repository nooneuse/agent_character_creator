# SPDX-License-Identifier: Apache-2.0
"""Web Studio startup and per-server dependency assembly."""

from __future__ import annotations

import argparse
import subprocess  # Compatibility for callers patching server.web_server.subprocess.run.
import threading
from http.server import ThreadingHTTPServer
from typing import Any, Optional

from server.blender_runner import DONOR_VRM_BLEND, REPO_ROOT, BlenderRunner
from server.http_api.handler import StudioHTTPHandler
from server.project_store import ProjectStore
from server.providers.gemini_image import GeminiImageClient
from server.providers.openai_image import OpenAIImageClient
from server.providers.tokenhub import TokenHubClient
from server.providers.tripo_v3 import TripoV3Client
from server.release_service import find_blender_bin, run_release_export
from server.services.jobs import ProviderJobs
from server.settings_store import SettingsStore


DEFAULT_PROJECTS_ROOT = REPO_ROOT / "projects"


class StudioHandler(StudioHTTPHandler):
    web_root = REPO_ROOT / "web"
    donor_blend = DONOR_VRM_BLEND

    @property
    def provider_jobs(self) -> ProviderJobs:
        return ProviderJobs(self.store, self.settings_store, tokenhub=TokenHubClient, tripo=TripoV3Client)

    @property
    def image_client_factories(self):
        return {"gemini_factory": GeminiImageClient, "openai_factory": OpenAIImageClient}

    @property
    def release_export(self):
        return run_release_export


class ReusableThreadingServer(ThreadingHTTPServer):
    allow_reuse_address = True

    def __init__(
        self,
        server_address: Any,
        RequestHandlerClass: Any,
        store: ProjectStore,
        blender_bin: str,
        settings_store: Optional[SettingsStore] = None,
    ) -> None:
        self.store = store
        self.blender_bin = blender_bin
        self.blender_runner = BlenderRunner(lambda: self.blender_bin)
        self.settings_store = settings_store or SettingsStore()
        self.openai_image_submit_lock = threading.Lock()
        self.expression_publish_lock = threading.Lock()
        super().__init__(server_address, RequestHandlerClass)


def main() -> None:
    parser = argparse.ArgumentParser(description="Run Agent Character Creator local proportion studio web server")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8788)
    parser.add_argument("--projects-root", default=str(DEFAULT_PROJECTS_ROOT))
    parser.add_argument("--blender", default=None)
    args = parser.parse_args()

    store = ProjectStore(args.projects_root)
    blender_bin = find_blender_bin(args.blender)
    srv = ReusableThreadingServer((args.host, args.port), StudioHandler, store, blender_bin)
    print(f"Studio server listening on http://{args.host}:{args.port} (Blender: {blender_bin})", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()


if __name__ == "__main__":
    main()
