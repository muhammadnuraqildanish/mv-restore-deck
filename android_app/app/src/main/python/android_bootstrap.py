"""Embedded Android CPython bootstrap for MV Restore Deck native APK.

Started inside ``StudioService`` via Chaquopy:
1. Marks the runtime as ``MV_RESTORE_ANDROID_APK=1`` and sets Android-writable
   Downloads / Staging directories.
2. Hooks ``pipeline.colab_api.register_url_opener()`` directly into Kotlin's
   ``AndroidUrlBridge.openExternalUrl()`` so Google OAuth 2.0 PKCE launches
   Android's default browser (Chrome / Custom Tabs) without Termux.
3. Launches ``pipeline.web_gui.create_studio_server()`` on ``127.0.0.1`` and
   returns the live studio URL for the native ``WebView``.
"""

from __future__ import annotations

import os
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path
from typing import Any

_SERVER_LOCK = threading.Lock()
_SERVER: ThreadingHTTPServer | None = None
_SERVER_THREAD: threading.Thread | None = None
_SERVER_URL: str = ""


def start_server(
    config_dir: str,
    staging_dir: str,
    downloads_dir: str,
    port: int = 7860,
    url_opener: Any = None,
) -> str:
    """Start (or reuse) the local MV Restore Deck studio server inside Android."""
    global _SERVER, _SERVER_THREAD, _SERVER_URL

    with _SERVER_LOCK:
        if _SERVER is not None and _SERVER_URL:
            return _SERVER_URL

        cfg_path = Path(config_dir)
        stage_path = Path(staging_dir)
        dl_path = Path(downloads_dir)
        cfg_path.mkdir(parents=True, exist_ok=True)
        stage_path.mkdir(parents=True, exist_ok=True)
        dl_path.mkdir(parents=True, exist_ok=True)

        os.environ["MV_RESTORE_ANDROID_APK"] = "1"
        os.environ["MV_RESTORE_ANDROID_DOWNLOADS_DIR"] = str(dl_path)
        os.environ["MV_RESTORE_ANDROID_STAGING_DIR"] = str(stage_path)

        from pipeline.colab_api import register_url_opener
        from pipeline.web_gui import StudioBackend, create_studio_server

        if url_opener is not None:
            def _open_via_android(url: str) -> bool:
                return bool(url_opener.openExternalUrl(str(url)))

            register_url_opener(_open_via_android)

        assets_dir = Path(__file__).resolve().parent / "web_gui"
        backend = StudioBackend(config_dir=cfg_path, staging_dir=stage_path)

        try:
            server = create_studio_server("127.0.0.1", int(port), backend=backend, assets_dir=assets_dir)
        except OSError:
            server = create_studio_server("127.0.0.1", 0, backend=backend, assets_dir=assets_dir)

        actual_port = int(server.server_address[1])
        url = f"http://127.0.0.1:{actual_port}/"

        thread = threading.Thread(
            target=server.serve_forever,
            name="mv-restore-deck-http",
            daemon=True,
        )
        thread.start()

        _SERVER = server
        _SERVER_THREAD = thread
        _SERVER_URL = url
        return url


def get_server_url() -> str:
    """Return the active loopback studio URL, or an empty string if stopped."""
    with _SERVER_LOCK:
        return _SERVER_URL


def stop_server() -> None:
    """Gracefully shut down the embedded HTTP server."""
    global _SERVER, _SERVER_THREAD, _SERVER_URL

    with _SERVER_LOCK:
        srv = _SERVER
        _SERVER = None
        _SERVER_THREAD = None
        _SERVER_URL = ""

    if srv is not None:
        try:
            srv.shutdown()
        except Exception:
            pass
        try:
            srv.server_close()
        except Exception:
            pass
