"""Official Google Colab Public API (``colaboratory.googleapis.com/v1beta``) runner & CLI.

Enables running the full v2.2.0 video restoration & upscaling pipeline (and all DVD /
Source / MV / Comparison / Audio / Checkpoint tools) headlessly from Windows, macOS,
or Linux via Google's official Colab REST API + direct Jupyter runtime proxy — using
**Python standard library only** (zero third-party pip packages required).

Key capabilities:
- **Higher GPU acquisition reliability:** Uses ``POST /v1beta/runtimes`` with idempotent
  UUID4 ``requestId``, server-side ``operations:wait`` queue polling, priority GPU fallback
  ladders (e.g. ``G4,A100,L4,T4``), existing-runtime reuse, and polite backoff on
  ``FAILED_PRECONDITION`` / ``RESOURCE_EXHAUSTED``.
- **Dual storage modes:**
  1. ``drive`` (Google Drive REST API v3, zero interactive browser mount!): Transfers
     videos & resume chunks directly between Google Drive (``MyDrive/upscale``) and the
     Colab VM at datacenter speed using a short-lived access token refreshed by the local
     controller (your OAuth refresh token never leaves your PC). Checkpoints are 100%
     compatible with the browser Colab notebook.
  2. ``local`` (Direct PC <-> Runtime HTTP proxy): Streams local files via 24 MB chunked
     Jupyter Contents API uploads, syncs every completed ``chunk_XXXX.mp4`` back to your
     PC immediately via resumable HTTP Range downloads, and downloads the final output
     before tearing down the runtime.
- **Multi-hour resilience:** Launches jobs inside a dedicated busy Jupyter kernel cell
  (preventing Colab's ~90-minute idle reaper), tails logs over HTTP Range requests,
  auto-refreshes the ~1-hour ``connectionInfo.token`` via ``GET /v1beta/{runtime}``, and
  supports ``attach`` if your terminal disconnects.
- **Safe auto-disconnect:** Deletes the runtime via ``DELETE /v1beta/{runtime}`` ONLY
  after verifying final output persistence & byte size.

CLI usage:
    python -m pipeline.colab_api setup
    python -m pipeline.colab_api auth --client-secrets client_secret.json --quota-project MY_PROJECT
    python -m pipeline.colab_api specs
    python -m pipeline.colab_api acquire --gpu G4,A100,L4 --wait-minutes 15
    python -m pipeline.colab_api run --storage drive --input 1 --preset dvd_best_quality --gpu G4,A100,L4
    python -m pipeline.colab_api run --storage local --input ./clip.mkv --local-dir ./out --gpu L4,A100,G4
    python -m pipeline.colab_api stop --all
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import http.server
import io
import json
import os
import platform
import random
import re
import secrets
import shutil
import socket
import ssl
import struct
import subprocess
import sys
import tarfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import webbrowser
import zipfile
import zipimport
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Sequence

from pipeline.config import (
    AUDIO_MODE_OPTIONS,
    EXPORT_FORMAT_OPTIONS,
    FILM_GRAIN_OPTIONS,
    GPU_PROFILE_OPTIONS,
    INTERP_ENGINE_OPTIONS,
    INTERP_MULTI_OPTIONS,
    QUALITY_PRESET_OPTIONS,
    SEEDVR2_ALLOWED_MODELS,
    SEEDVR2_COLOR_CORRECTION_OPTIONS,
    TARGET_RES_OPTIONS,
    TEMPORAL_COMPRESSION_OPTIONS,
    UPSCALER_ENGINE_OPTIONS,
    VSR_MODE_OPTIONS,
    PipelineConfig,
    sanitize_filename_tag,
)
from pipeline.media_tools import VIDEO_EXTENSIONS, fmt_duration, format_bytes

# ---------------------------------------------------------------------------
# Official Google Colab Public API & Google OAuth / Drive Constants
# ---------------------------------------------------------------------------

COLAB_API_BASE = "https://colaboratory.googleapis.com"
COLAB_WEB_DOMAIN = "https://colab.research.google.com"
DRIVE_API_BASE = "https://www.googleapis.com/drive/v3"
DRIVE_UPLOAD_BASE = "https://www.googleapis.com/upload/drive/v3"
OAUTH_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
OAUTH_TOKEN_URL = "https://oauth2.googleapis.com/token"
OAUTH_TOKENINFO_URL = "https://oauth2.googleapis.com/tokeninfo"

COLAB_SCOPE = "https://www.googleapis.com/auth/colaboratory"
COLAB_READONLY_SCOPE = "https://www.googleapis.com/auth/colaboratory.readonly"
DRIVE_SCOPE = "https://www.googleapis.com/auth/drive"
EMAIL_SCOPE = "https://www.googleapis.com/auth/userinfo.email"
DEFAULT_OAUTH_SCOPES: tuple[str, ...] = (COLAB_SCOPE, DRIVE_SCOPE, EMAIL_SCOPE)

COLAB_GPU_ACCELERATORS: tuple[str, ...] = ("G4", "H100", "A100", "L4", "T4")
HIGH_MEM_ACCELERATORS: frozenset[str] = frozenset({"NONE", "T4", "A100"})
DEFAULT_GPU_FALLBACK_ORDER: tuple[str, ...] = ("G4", "A100", "L4", "H100", "T4")
BUDGET_GPU_FALLBACK_ORDER: tuple[str, ...] = ("L4", "T4", "A100", "G4")

STORAGE_MODE_OPTIONS: tuple[str, ...] = ("drive", "local")
AUTH_MODE_OPTIONS: tuple[str, ...] = ("auto", "oauth2", "adc", "env")
REMOTE_TOOL_OPTIONS: tuple[str, ...] = ("source", "mv", "dvd", "compare", "audio", "checkpoints")

# Safe upload piece sizes (Jupyter proxy cap is 50 MB per request; base64 adds ~33% overhead)
DEFAULT_JUPYTER_CHUNK_BYTES = 24 * 1024 * 1024
DEFAULT_DRIVE_CHUNK_BYTES = 16 * 1024 * 1024

# Remote VM paths (absolute without leading slash for Jupyter /api/contents/ and /files/)
REMOTE_BUNDLE_REL = "content/video_pipeline_bundle.tar.gz"
REMOTE_JOB_JSON_REL = "content/video_pipeline_job.json"
REMOTE_DRIVER_REL = "content/video_pipeline_remote_driver.py"
REMOTE_LOG_REL = "content/video_pipeline_job.log"
REMOTE_STATUS_REL = "content/video_pipeline_job_status.json"
REMOTE_DRIVE_TOKEN_REL = "content/.drive_access_token"
REMOTE_WORK_ROOT = "/content/api_work"

_WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
_SECRET_PATTERNS = (
    re.compile(r"(Bearer\s+)[A-Za-z0-9._\-+/=]+", re.IGNORECASE),
    re.compile(r"(ya29\.[A-Za-z0-9._\-]+)"),
    re.compile(r"(1//[A-Za-z0-9._\-]+)"),
    re.compile(r"(X-Colab-Runtime-Proxy-Token['\"]?\s*[:=]\s*['\"]?)[A-Za-z0-9._\-+/=]+", re.IGNORECASE),
)

# ---------------------------------------------------------------------------
# Typed Exceptions
# ---------------------------------------------------------------------------


class ColabApiError(RuntimeError):
    """Base error raised for Google Colab Public API / runtime proxy HTTP or RPC failures."""

    def __init__(
        self,
        message: str,
        *,
        http_status: int | None = None,
        grpc_code: int | None = None,
        reason: str = "",
        body: str = "",
    ) -> None:
        super().__init__(message)
        self.http_status = http_status
        self.grpc_code = grpc_code
        self.reason = reason
        self.body = body


class ColabAuthError(ColabApiError):
    """Raised on OAuth / scope / quota-project / 401 / 403 authentication errors."""


class ColabCapacityError(ColabApiError):
    """Raised when an accelerator has no live capacity (retryable via queue/fallback)."""


class ColabRateLimitError(ColabApiError):
    """Raised on HTTP 429 / gRPC RESOURCE_EXHAUSTED (code 8)."""


class ColabQuotaError(ColabApiError):
    """Raised when compute-unit quota or tier eligibility blocks allocation."""


class ColabTooManyRuntimesError(ColabApiError):
    """Raised when the account already holds the maximum concurrent runtimes."""


class ColabOperationTimeoutError(ColabApiError):
    """Raised when waiting for GPU acquisition exceeds ``wait_timeout_sec``."""


# ---------------------------------------------------------------------------
# Data Models
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class HttpResponse:
    """Minimal HTTP response abstraction for stdlib transport and offline unit tests."""

    status: int
    headers: dict[str, str]
    body: bytes

    def text(self) -> str:
        return self.body.decode("utf-8", errors="replace")

    def json(self) -> Any:
        raw = self.text().strip()
        if raw.startswith(")]}'\n"):
            raw = raw[5:]
        if not raw:
            return {}
        return json.loads(raw)


HttpTransport = Callable[[str, str, dict[str, str], bytes | None, float], HttpResponse]


@dataclass(frozen=True)
class RuntimeSpecKey:
    """Official ``RuntimeSpec.Key`` for ``colaboratory.googleapis.com/v1beta``."""

    variant: str
    accelerator: str
    shape: str

    def to_api_dict(self) -> dict[str, str]:
        return {
            "variant": self.variant,
            "accelerator": self.accelerator,
            "shape": self.shape,
        }

    @classmethod
    def from_api_dict(cls, data: dict[str, Any]) -> RuntimeSpecKey:
        return cls(
            variant=str(data.get("variant") or "VARIANT_UNSPECIFIED"),
            accelerator=str(data.get("accelerator") or "NONE").upper(),
            shape=str(data.get("shape") or "SHAPE_STANDARD"),
        )

    @property
    def label(self) -> str:
        acc = "CPU" if self.accelerator in ("", "NONE") else self.accelerator
        shape_lbl = "High-RAM" if self.shape == "SHAPE_HIGHMEM" else "Standard"
        return f"{acc} ({shape_lbl})"


@dataclass(frozen=True)
class RuntimeSpec:
    """Entry returned by ``GET /v1beta/runtimespecs``."""

    key: RuntimeSpecKey
    eligible: bool

    @classmethod
    def from_api_dict(cls, data: dict[str, Any]) -> RuntimeSpec:
        return cls(
            key=RuntimeSpecKey.from_api_dict(data.get("key") or {}),
            eligible=bool(data.get("eligible", False)),
        )


@dataclass(frozen=True)
class ConnectionInfo:
    """Short-lived authenticated Jupyter proxy credentials for a Colab runtime."""

    url: str
    token: str
    expire_time: str
    endpoint: str = ""

    @classmethod
    def from_api_dict(cls, data: dict[str, Any]) -> ConnectionInfo:
        return cls(
            url=str(data.get("url") or "").rstrip("/"),
            token=str(data.get("token") or ""),
            expire_time=str(data.get("expireTime") or data.get("expire_time") or ""),
            endpoint=str(data.get("endpoint") or ""),
        )

    def seconds_until_expiry(self, now: datetime | None = None) -> float:
        if not self.expire_time:
            return 0.0
        cur = now or datetime.now(timezone.utc)
        try:
            exp = datetime.fromisoformat(self.expire_time.replace("Z", "+00:00"))
            if exp.tzinfo is None:
                exp = exp.replace(tzinfo=timezone.utc)
            return (exp - cur).total_seconds()
        except ValueError:
            return 0.0

    def needs_refresh(self, margin_sec: float = 600.0, now: datetime | None = None) -> bool:
        if not self.token or not self.url:
            return True
        return self.seconds_until_expiry(now=now) <= margin_sec


@dataclass(frozen=True)
class ColabRuntime:
    """Managed Colab runtime resource returned by ``v1beta.runtimes``."""

    name: str
    runtime_spec: RuntimeSpecKey
    connection_info: ConnectionInfo
    version: str = ""

    @classmethod
    def from_api_dict(cls, data: dict[str, Any]) -> ColabRuntime:
        return cls(
            name=str(data.get("name") or ""),
            runtime_spec=RuntimeSpecKey.from_api_dict(data.get("runtimeSpec") or {}),
            connection_info=ConnectionInfo.from_api_dict(data.get("connectionInfo") or {}),
            version=str(data.get("version") or ""),
        )

    @property
    def runtime_id(self) -> str:
        if self.name.startswith("runtimes/"):
            return self.name[len("runtimes/") :]
        return self.name

    @property
    def endpoint_id(self) -> str:
        return self.connection_info.endpoint or self.runtime_id

    def browser_url(self) -> str:
        ep = self.endpoint_id
        if not ep:
            return f"{COLAB_WEB_DOMAIN}/"
        dbu = urllib.parse.quote(f"/tun/m/{ep}", safe="")
        # Raw fragment required by Colab frontend URL parser (do not percent-encode)
        return f"{COLAB_WEB_DOMAIN}/notebooks/empty.ipynb?dbu={dbu}#datalabBackendUrl={COLAB_WEB_DOMAIN}/tun/m/{ep}"


@dataclass(frozen=True)
class ColabOperation:
    """Long-running operation returned by ``POST /v1beta/runtimes`` and ``operations:wait``."""

    name: str
    done: bool
    response: dict[str, Any] = field(default_factory=dict)
    metadata: dict[str, Any] = field(default_factory=dict)
    error_code: int | None = None
    error_message: str = ""
    error_reason: str = ""
    error_details: tuple[dict[str, Any], ...] = ()

    @classmethod
    def from_api_dict(cls, data: dict[str, Any]) -> ColabOperation:
        err = data.get("error") or {}
        raw_details = err.get("details") or []
        details = tuple(d for d in raw_details if isinstance(d, dict))
        reason = ""
        for item in details:
            if item.get("reason"):
                reason = str(item["reason"])
                break
        return cls(
            name=str(data.get("name") or ""),
            done=bool(data.get("done", False)),
            response=dict(data.get("response") or {}),
            metadata=dict(data.get("metadata") or {}),
            error_code=int(err["code"]) if "code" in err and err["code"] is not None else None,
            error_message=str(err.get("message") or ""),
            error_reason=reason,
            error_details=details,
        )


@dataclass(frozen=True)
class GpuAcquisitionPolicy:
    """Controls priority GPU fallback ladder, server-side queue waits, and backoff."""

    gpu_ladder: tuple[str, ...] = ("auto",)
    high_mem: bool = True
    wait_timeout_sec: float = 900.0
    operation_wait_sec: float = 60.0
    initial_backoff_sec: float = 10.0
    max_backoff_sec: float = 90.0
    reuse_existing: bool = True
    runtime_version: str = ""

    def __post_init__(self) -> None:
        if not self.gpu_ladder:
            raise ValueError("gpu_ladder must contain at least one entry (e.g. 'auto', 'L4', 'G4,A100,L4').")
        if self.wait_timeout_sec <= 0:
            raise ValueError(f"wait_timeout_sec must be > 0, got {self.wait_timeout_sec}")
        if self.operation_wait_sec <= 0:
            raise ValueError(f"operation_wait_sec must be > 0, got {self.operation_wait_sec}")
        if self.initial_backoff_sec < 0 or self.max_backoff_sec < self.initial_backoff_sec:
            raise ValueError("Invalid backoff bounds.")


@dataclass
class OAuthCredentials:
    """Cross-platform Google OAuth 2.0 credentials with pure-stdlib token refresh."""

    access_token: str = ""
    refresh_token: str = ""
    client_id: str = ""
    client_secret: str = ""
    token_uri: str = OAUTH_TOKEN_URL
    expires_at: float = 0.0
    scopes: tuple[str, ...] = ()
    quota_project: str = ""
    email: str = ""
    source: str = "oauth2"
    token_path: Path | None = None

    def is_expired(self, margin_sec: float = 120.0) -> bool:
        if not self.access_token:
            return True
        if self.expires_at <= 0:
            # Static token provided directly via env var without expiry timestamp
            return False
        return time.time() >= (self.expires_at - margin_sec)

    def has_scope(self, scope: str) -> bool:
        if not self.scopes:
            return True  # unknown scopes (e.g. direct env token); let API validate
        return scope in self.scopes

    def to_storage_dict(self) -> dict[str, Any]:
        return {
            "type": "authorized_user",
            "client_id": self.client_id,
            "client_secret": self.client_secret,
            "refresh_token": self.refresh_token,
            "token_uri": self.token_uri or OAUTH_TOKEN_URL,
            "access_token": self.access_token,
            "expires_at": self.expires_at,
            "scopes": list(self.scopes),
            "quota_project_id": self.quota_project,
            "email": self.email,
        }

    @classmethod
    def from_storage_dict(
        cls,
        data: dict[str, Any],
        *,
        source: str = "oauth2",
        token_path: Path | None = None,
    ) -> OAuthCredentials:
        raw_scopes = data.get("scopes") or ()
        if isinstance(raw_scopes, str):
            scopes = tuple(s for s in raw_scopes.split() if s)
        else:
            scopes = tuple(str(s) for s in raw_scopes if s)
        return cls(
            access_token=str(data.get("access_token") or data.get("token") or ""),
            refresh_token=str(data.get("refresh_token") or ""),
            client_id=str(data.get("client_id") or ""),
            client_secret=str(data.get("client_secret") or ""),
            token_uri=str(data.get("token_uri") or OAUTH_TOKEN_URL),
            expires_at=float(data.get("expires_at") or 0.0),
            scopes=scopes,
            quota_project=str(data.get("quota_project_id") or data.get("quota_project") or ""),
            email=str(data.get("email") or ""),
            source=source,
            token_path=token_path,
        )


@dataclass
class RemoteJobRecord:
    """Persisted local metadata allowing ``attach`` after terminal disconnect or laptop sleep."""

    job_id: str
    kind: str  # "pipeline" | "tool"
    runtime_name: str
    accelerator: str
    kernel_id: str
    storage_mode: str
    work_dir: str
    local_dir: str
    download_dir: str
    auto_disconnect: bool
    remote_log_rel: str = REMOTE_LOG_REL
    remote_status_rel: str = REMOTE_STATUS_REL
    created_at_utc: str = ""
    spec_summary: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "job_id": self.job_id,
            "kind": self.kind,
            "runtime_name": self.runtime_name,
            "accelerator": self.accelerator,
            "kernel_id": self.kernel_id,
            "storage_mode": self.storage_mode,
            "work_dir": self.work_dir,
            "local_dir": self.local_dir,
            "download_dir": self.download_dir,
            "auto_disconnect": self.auto_disconnect,
            "remote_log_rel": self.remote_log_rel,
            "remote_status_rel": self.remote_status_rel,
            "created_at_utc": self.created_at_utc,
            "spec_summary": self.spec_summary,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> RemoteJobRecord:
        return cls(
            job_id=str(data["job_id"]),
            kind=str(data.get("kind") or "pipeline"),
            runtime_name=str(data["runtime_name"]),
            accelerator=str(data.get("accelerator") or ""),
            kernel_id=str(data["kernel_id"]),
            storage_mode=str(data.get("storage_mode") or "drive"),
            work_dir=str(data.get("work_dir") or "MyDrive/upscale"),
            local_dir=str(data.get("local_dir") or ""),
            download_dir=str(data.get("download_dir") or ""),
            auto_disconnect=bool(data.get("auto_disconnect", True)),
            remote_log_rel=str(data.get("remote_log_rel") or REMOTE_LOG_REL),
            remote_status_rel=str(data.get("remote_status_rel") or REMOTE_STATUS_REL),
            created_at_utc=str(data.get("created_at_utc") or ""),
            spec_summary=str(data.get("spec_summary") or ""),
        )


# ---------------------------------------------------------------------------
# Security, Paths, and Stdlib HTTP Transport
# ---------------------------------------------------------------------------


def mask_secrets(text: str) -> str:
    """Redact bearer tokens, refresh tokens, and proxy tokens before printing or logging."""
    masked = text
    for pat in _SECRET_PATTERNS:
        if pat.groups >= 1 and (
            pat.pattern.startswith("(Bearer") or pat.pattern.startswith("(X-Colab")
        ):
            masked = pat.sub(r"\1[REDACTED]", masked)
        else:
            masked = pat.sub("[REDACTED]", masked)
    return masked


def default_config_dir() -> Path:
    """Return cross-platform config directory for token & detached job state."""
    override = os.environ.get("COLAB_API_CONFIG_DIR", "").strip()
    if override:
        return Path(override).expanduser()
    if platform.system() == "Windows":
        appdata = os.environ.get("APPDATA", "").strip()
        if appdata:
            return Path(appdata) / "video_pipeline_colab_api"
        return Path.home() / "AppData" / "Roaming" / "video_pipeline_colab_api"
    xdg = os.environ.get("XDG_CONFIG_HOME", "").strip()
    if xdg:
        return Path(xdg).expanduser() / "video_pipeline_colab_api"
    return Path.home() / ".config" / "video_pipeline_colab_api"


def _write_private_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp.{os.getpid()}")
    tmp.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    if os.name != "nt":
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
    os.replace(tmp, path)
    if os.name != "nt":
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass


def default_http_transport(
    method: str,
    url: str,
    headers: dict[str, str],
    body: bytes | None,
    timeout: float,
) -> HttpResponse:
    """Pure-stdlib HTTPS request implementation using ``urllib.request``."""
    req_headers = dict(headers)
    data = body
    if method.upper() in ("POST", "PUT", "PATCH") and data is None:
        data = b""
        req_headers.setdefault("Content-Length", "0")
    req = urllib.request.Request(url=url, data=data, headers=req_headers, method=method.upper())
    ctx = ssl.create_default_context()
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
            resp_headers = {k.lower(): v for k, v in resp.headers.items()}
            return HttpResponse(status=int(resp.status), headers=resp_headers, body=resp.read())
    except urllib.error.HTTPError as exc:
        err_body = b""
        try:
            err_body = exc.read()
        except Exception:
            pass
        resp_headers = {k.lower(): v for k, v in (exc.headers.items() if exc.headers else ())}
        return HttpResponse(status=int(exc.code), headers=resp_headers, body=err_body)
    except urllib.error.URLError as exc:
        raise ColabApiError(f"Network error calling {method} {url}: {exc.reason}") from exc


# ---------------------------------------------------------------------------
# Pure-Stdlib OAuth 2.0 PKCE + ADC Credential Loader & Refresher
# ---------------------------------------------------------------------------


def parse_client_secrets_file(path: str | Path) -> tuple[str, str, str]:
    """Extract ``(client_id, client_secret, project_id)`` from a Google OAuth JSON file."""
    p = Path(path).expanduser()
    if not p.is_file():
        raise FileNotFoundError(f"OAuth client secrets file not found: {p}")
    raw = json.loads(p.read_text(encoding="utf-8"))
    block = raw.get("installed") or raw.get("web") or raw
    client_id = str(block.get("client_id") or "").strip()
    client_secret = str(block.get("client_secret") or "").strip()
    project_id = str(block.get("project_id") or "").strip()
    if not client_id:
        raise ValueError(f"Invalid OAuth client secrets file (missing 'client_id'): {p}")
    return client_id, client_secret, project_id


def _generate_pkce_pair() -> tuple[str, str]:
    verifier = base64.urlsafe_b64encode(secrets.token_bytes(32)).rstrip(b"=").decode("ascii")
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return verifier, challenge


def refresh_oauth_credentials(
    creds: OAuthCredentials,
    *,
    transport: HttpTransport = default_http_transport,
    timeout: float = 30.0,
) -> OAuthCredentials:
    """Refresh an OAuth2 access token using its ``refresh_token`` via stdlib HTTPS."""
    if not creds.refresh_token:
        if creds.access_token:
            return creds
        raise ColabAuthError(
            "No OAuth refresh_token available. Run `python -m pipeline.colab_api auth` to sign in."
        )
    if not creds.client_id:
        raise ColabAuthError(
            "OAuth token file is missing client_id. Re-run `python -m pipeline.colab_api auth`."
        )
    form: dict[str, str] = {
        "grant_type": "refresh_token",
        "refresh_token": creds.refresh_token,
        "client_id": creds.client_id,
    }
    if creds.client_secret:
        form["client_secret"] = creds.client_secret
    encoded = urllib.parse.urlencode(form).encode("utf-8")
    resp = transport(
        "POST",
        creds.token_uri or OAUTH_TOKEN_URL,
        {"Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json"},
        encoded,
        timeout,
    )
    if resp.status != 200:
        raise ColabAuthError(
            f"OAuth token refresh failed (HTTP {resp.status}): {mask_secrets(resp.text()[:400])}\n"
            "Re-authenticate with: python -m pipeline.colab_api auth",
            http_status=resp.status,
            body=mask_secrets(resp.text()),
        )
    payload = resp.json()
    new_token = str(payload.get("access_token") or "")
    if not new_token:
        raise ColabAuthError("OAuth token refresh response missing 'access_token'.")
    expires_in = float(payload.get("expires_in") or 3600)
    creds.access_token = new_token
    creds.expires_at = time.time() + expires_in
    if payload.get("scope"):
        creds.scopes = tuple(s for s in str(payload["scope"]).split() if s)
    if creds.source == "oauth2" and creds.token_path is not None:
        try:
            _write_private_json(creds.token_path, creds.to_storage_dict())
        except OSError:
            pass
    return creds


def fetch_token_info(
    access_token: str,
    *,
    transport: HttpTransport = default_http_transport,
    timeout: float = 20.0,
) -> dict[str, Any]:
    """Query Google's OAuth ``tokeninfo`` endpoint to inspect email and granted scopes."""
    url = f"{OAUTH_TOKENINFO_URL}?{urllib.parse.urlencode({'access_token': access_token})}"
    resp = transport("GET", url, {"Accept": "application/json"}, None, timeout)
    if resp.status != 200:
        raise ColabAuthError(
            f"Failed to verify token via tokeninfo (HTTP {resp.status}): {mask_secrets(resp.text()[:300])}",
            http_status=resp.status,
        )
    return dict(resp.json())


def run_oauth_pkce_login(
    *,
    client_id: str,
    client_secret: str = "",
    quota_project: str = "",
    scopes: Sequence[str] = DEFAULT_OAUTH_SCOPES,
    token_path: Path | None = None,
    open_browser: bool = True,
    manual_code_mode: bool = False,
    transport: HttpTransport = default_http_transport,
    timeout_sec: float = 300.0,
) -> OAuthCredentials:
    """Run an interactive cross-platform OAuth 2.0 PKCE Desktop login and save credentials."""
    if not client_id.strip():
        raise ValueError("client_id is required for OAuth 2.0 PKCE login.")

    verifier, challenge = _generate_pkce_pair()
    state = secrets.token_urlsafe(24)
    scope_str = " ".join(scopes)

    auth_code = ""
    redirect_uri = ""

    if manual_code_mode:
        redirect_uri = "http://127.0.0.1:8085/callback"
        params = {
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "scope": scope_str,
            "state": state,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
            "access_type": "offline",
            "prompt": "consent",
        }
        auth_url = f"{OAUTH_AUTH_URL}?{urllib.parse.urlencode(params)}"
        print("\nOpen this URL in your browser to authorize Google Colab API access:\n")
        print(f"  {auth_url}\n")
        print("After approving, your browser will redirect to http://127.0.0.1:8085/callback?code=...")
        pasted = input("Paste the full redirected URL (or the 'code' value): ").strip()
        if "code=" in pasted:
            qs = urllib.parse.parse_qs(urllib.parse.urlparse(pasted).query)
            ret_state = (qs.get("state") or [""])[0]
            if ret_state and ret_state != state:
                raise ColabAuthError("OAuth state mismatch — aborting for security.")
            auth_code = (qs.get("code") or [""])[0]
        else:
            auth_code = pasted
    else:
        captured: dict[str, str] = {}
        done_evt = threading.Event()

        class _CallbackHandler(http.server.BaseHTTPRequestHandler):
            def do_GET(self) -> None:  # noqa: N802
                parsed = urllib.parse.urlparse(self.path)
                qs = urllib.parse.parse_qs(parsed.query)
                if "error" in qs:
                    captured["error"] = (qs.get("error") or ["unknown"])[0]
                    body = b"<html><body><h2>Authorization failed.</h2><p>You can close this tab.</p></body></html>"
                elif "code" in qs:
                    captured["code"] = (qs.get("code") or [""])[0]
                    captured["state"] = (qs.get("state") or [""])[0]
                    if os.environ.get("MV_RESTORE_ANDROID_APK") == "1":
                        body = (
                            b"<!DOCTYPE html><html><head><meta charset='utf-8'>"
                            b"<meta name='viewport' content='width=device-width,initial-scale=1'>"
                            b"<title>Google Colab API Authorized</title>"
                            b"<style>body{margin:0;padding:32px 20px;background:#1c2128;color:#e6edf3;"
                            b"font-family:system-ui,-apple-system,sans-serif;text-align:center}"
                            b".card{max-width:420px;margin:40px auto;padding:24px;border-radius:12px;"
                            b"background:#252b33;border:1px solid #3c4654}"
                            b"h2{margin:0 0 12px;color:#5eead4}"
                            b"a.btn{display:inline-block;margin-top:16px;padding:12px 22px;border-radius:8px;"
                            b"background:#0ea5e9;color:#fff;text-decoration:none;font-weight:700}</style>"
                            b"</head><body><div class='card'><h2>Google Colab API Authorized!</h2>"
                            b"<p>Sign-in succeeded. Returning you to MV Restore Deck...</p>"
                            b"<a class='btn' href='mvrestoredeck://oauth-done'>Return to MV Restore Deck</a>"
                            b"</div><script>setTimeout(function(){window.location.href='mvrestoredeck://oauth-done';},350);</script>"
                            b"</body></html>"
                        )
                    else:
                        body = (
                            b"<html><body><h2>Google Colab API Authorized!</h2>"
                            b"<p>You can close this browser tab and return to MV Restore Deck.</p></body></html>"
                        )
                else:
                    self.send_response(404)
                    self.end_headers()
                    return
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                done_evt.set()

            def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
                return

        server = http.server.HTTPServer(("127.0.0.1", 0), _CallbackHandler)
        port = server.server_address[1]
        redirect_uri = f"http://127.0.0.1:{port}/callback"
        params = {
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "scope": scope_str,
            "state": state,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
            "access_type": "offline",
            "prompt": "consent",
        }
        auth_url = f"{OAUTH_AUTH_URL}?{urllib.parse.urlencode(params)}"

        srv_thread = threading.Thread(target=server.serve_forever, daemon=True)
        srv_thread.start()
        try:
            print("\nAuthorizing Google Colab API (local loopback callback)...")
            print(f"If your browser does not open automatically, visit:\n  {auth_url}\n")
            if open_browser:
                open_url_cross_platform(auth_url)
            if not done_evt.wait(timeout=timeout_sec):
                raise ColabAuthError(f"Timed out after {int(timeout_sec)}s waiting for browser OAuth callback.")
        finally:
            server.shutdown()
            server.server_close()

        if "error" in captured:
            raise ColabAuthError(f"OAuth authorization rejected: {captured['error']}")
        if captured.get("state") != state:
            raise ColabAuthError("OAuth state mismatch — aborting for security.")
        auth_code = captured.get("code", "")

    if not auth_code:
        raise ColabAuthError("No OAuth authorization code received.")

    token_form: dict[str, str] = {
        "code": auth_code,
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "grant_type": "authorization_code",
        "code_verifier": verifier,
    }
    if client_secret:
        token_form["client_secret"] = client_secret
    resp = transport(
        "POST",
        OAUTH_TOKEN_URL,
        {"Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json"},
        urllib.parse.urlencode(token_form).encode("utf-8"),
        30.0,
    )
    if resp.status != 200:
        raise ColabAuthError(
            f"Failed to exchange OAuth code for token (HTTP {resp.status}): {mask_secrets(resp.text()[:400])}",
            http_status=resp.status,
        )
    payload = resp.json()
    access_token = str(payload.get("access_token") or "")
    refresh_token = str(payload.get("refresh_token") or "")
    expires_in = float(payload.get("expires_in") or 3600)
    granted_scopes = tuple(s for s in str(payload.get("scope") or scope_str).split() if s)

    email = ""
    try:
        info = fetch_token_info(access_token, transport=transport)
        email = str(info.get("email") or "")
        if info.get("scope"):
            granted_scopes = tuple(s for s in str(info["scope"]).split() if s)
    except Exception:
        pass

    dest = token_path or (default_config_dir() / "token.json")
    creds = OAuthCredentials(
        access_token=access_token,
        refresh_token=refresh_token,
        client_id=client_id,
        client_secret=client_secret,
        token_uri=OAUTH_TOKEN_URL,
        expires_at=time.time() + expires_in,
        scopes=granted_scopes,
        quota_project=quota_project,
        email=email,
        source="oauth2",
        token_path=dest,
    )
    _write_private_json(dest, creds.to_storage_dict())
    return creds


def _find_adc_file() -> Path | None:
    env_path = os.environ.get("GOOGLE_APPLICATION_CREDENTIALS", "").strip()
    if env_path:
        p = Path(env_path).expanduser()
        if p.is_file():
            return p
    if platform.system() == "Windows":
        appdata = os.environ.get("APPDATA", "").strip()
        if appdata:
            p = Path(appdata) / "gcloud" / "application_default_credentials.json"
            if p.is_file():
                return p
    p_posix = Path.home() / ".config" / "gcloud" / "application_default_credentials.json"
    if p_posix.is_file():
        return p_posix
    return None


def _resolve_quota_project(explicit: str = "", creds: OAuthCredentials | None = None) -> str:
    for candidate in (
        explicit,
        os.environ.get("COLAB_QUOTA_PROJECT", ""),
        os.environ.get("GOOGLE_CLOUD_QUOTA_PROJECT", ""),
        creds.quota_project if creds else "",
    ):
        val = str(candidate or "").strip()
        if val:
            return val
    return ""


def load_credentials(
    *,
    auth_mode: str = "auto",
    token_path: Path | None = None,
    quota_project: str = "",
    transport: HttpTransport = default_http_transport,
    auto_refresh: bool = True,
) -> OAuthCredentials:
    """Load and refresh Google Colab API credentials from OAuth2 token, ADC, or env var."""
    if auth_mode not in AUTH_MODE_OPTIONS:
        raise ValueError(f"auth_mode must be one of {AUTH_MODE_OPTIONS}, got {auth_mode!r}")

    saved_path = token_path or (default_config_dir() / "token.json")
    creds: OAuthCredentials | None = None

    # 1. Direct env bearer token
    env_tok = os.environ.get("COLAB_API_ACCESS_TOKEN", "").strip()
    if auth_mode == "env" or (auth_mode == "auto" and env_tok):
        if not env_tok:
            raise ColabAuthError("COLAB_API_ACCESS_TOKEN environment variable is not set.")
        creds = OAuthCredentials(
            access_token=env_tok,
            quota_project=_resolve_quota_project(quota_project),
            source="env",
        )

    # 2. Saved OAuth2 PKCE token
    if creds is None and auth_mode in ("auto", "oauth2"):
        if saved_path.is_file():
            data = json.loads(saved_path.read_text(encoding="utf-8"))
            creds = OAuthCredentials.from_storage_dict(data, source="oauth2", token_path=saved_path)
        elif auth_mode == "oauth2":
            raise ColabAuthError(
                f"No saved OAuth token found at {saved_path}.\n"
                "Run: python -m pipeline.colab_api auth --client-secrets client_secret.json --quota-project YOUR_PROJECT_ID"
            )

    # 3. Google Cloud ADC (`gcloud auth application-default login --scopes=...`)
    if creds is None and auth_mode in ("auto", "adc"):
        adc_file = _find_adc_file()
        if adc_file is not None:
            data = json.loads(adc_file.read_text(encoding="utf-8"))
            if data.get("type") == "authorized_user":
                creds = OAuthCredentials.from_storage_dict(data, source="adc", token_path=adc_file)
        if creds is None and auth_mode == "adc":
            raise ColabAuthError(
                "No gcloud Application Default Credentials (ADC) found.\n"
                "Run:\n"
                "  gcloud auth application-default login \\\n"
                "    --scopes=openid,https://www.googleapis.com/auth/cloud-platform,"
                "https://www.googleapis.com/auth/userinfo.email,"
                "https://www.googleapis.com/auth/colaboratory,"
                "https://www.googleapis.com/auth/drive\n"
                "  gcloud auth application-default set-quota-project YOUR_PROJECT_ID"
            )

    # 4. Legacy google-colab-cli token fallback
    if creds is None and auth_mode == "auto":
        legacy = Path.home() / ".config" / "colab-cli" / "token.json"
        if legacy.is_file():
            data = json.loads(legacy.read_text(encoding="utf-8"))
            creds = OAuthCredentials.from_storage_dict(data, source="colab-cli", token_path=legacy)

    if creds is None:
        raise ColabAuthError(
            "No Google Colab API credentials found.\n"
            "Run `python -m pipeline.colab_api setup` for 3-step setup instructions, or sign in with:\n"
            "  python -m pipeline.colab_api auth --client-secrets client_secret.json --quota-project YOUR_PROJECT_ID"
        )

    qp = _resolve_quota_project(quota_project, creds)
    if qp:
        creds.quota_project = qp

    if auto_refresh and creds.is_expired():
        creds = refresh_oauth_credentials(creds, transport=transport)
    return creds


# ---------------------------------------------------------------------------
# Official Google Colab Public REST API Client (colaboratory.googleapis.com)
# ---------------------------------------------------------------------------


def parse_gpu_ladder(spec: str, *, preset: str = "custom") -> tuple[str, ...]:
    """Parse ``--gpu`` specification (e.g. ``'auto'``, ``'G4,A100,L4'``, ``'NONE'``)."""
    raw = str(spec or "auto").strip()
    if not raw or raw.lower() == "auto":
        return ("auto",)
    tokens: list[str] = []
    seen: set[str] = set()
    for part in raw.split(","):
        tok = part.strip().upper()
        if not tok:
            continue
        if tok in ("CPU", "NONE"):
            tok = "NONE"
        elif tok in ("A100_40GB", "A100_80GB"):
            tok = "A100"
        elif tok != "AUTO" and tok not in COLAB_GPU_ACCELERATORS:
            raise ValueError(
                f"Unknown Colab accelerator {part!r}. Supported: auto, NONE/CPU, "
                + ", ".join(COLAB_GPU_ACCELERATORS)
            )
        if tok not in seen:
            seen.add(tok)
            tokens.append(tok)
    if not tokens:
        return ("auto",)
    return tuple(tokens)


def select_candidate_specs(
    available_specs: Sequence[RuntimeSpec],
    policy: GpuAcquisitionPolicy,
    *,
    budget_order: bool = False,
) -> list[RuntimeSpecKey]:
    """Build ordered list of eligible ``RuntimeSpecKey`` candidates matching ``policy``."""
    eligible_keys = [s.key for s in available_specs if s.eligible]
    by_acc: dict[str, list[RuntimeSpecKey]] = {}
    for key in eligible_keys:
        by_acc.setdefault(key.accelerator.upper(), []).append(key)

    def _pick_shape(acc_keys: list[RuntimeSpecKey]) -> RuntimeSpecKey:
        preferred = "SHAPE_HIGHMEM" if policy.high_mem else "SHAPE_STANDARD"
        for k in acc_keys:
            if k.shape == preferred:
                return k
        for k in acc_keys:
            if k.shape == "SHAPE_STANDARD":
                return k
        return acc_keys[0]

    ladder = policy.gpu_ladder
    if ladder == ("auto",):
        order = BUDGET_GPU_FALLBACK_ORDER if budget_order else DEFAULT_GPU_FALLBACK_ORDER
    else:
        order = ladder

    chosen: list[RuntimeSpecKey] = []
    for acc in order:
        acc_up = "NONE" if acc.upper() in ("CPU", "NONE") else acc.upper()
        matches = by_acc.get(acc_up)
        if not matches:
            continue
        if acc_up == "NONE":
            cpu_matches = [k for k in matches if k.variant == "VARIANT_CPU"] or matches
            chosen.append(_pick_shape(cpu_matches))
        else:
            gpu_matches = [k for k in matches if k.variant == "VARIANT_GPU"] or matches
            chosen.append(_pick_shape(gpu_matches))
    return chosen


def _classify_operation_error(op: ColabOperation) -> ColabApiError:
    """Translate a failed ``Operation.error`` into a typed ``ColabApiError`` subclass."""
    code = op.error_code
    reason = (op.error_reason or "").upper()
    msg = op.error_message or f"Operation failed (code={code})"
    low = f"{reason} {msg}".lower()

    if code == 8 or "rate_limit" in low or "resource_exhausted" in low:
        return ColabRateLimitError(msg, grpc_code=code, reason=op.error_reason)

    if code == 9 or "failed_precondition" in low:
        if any(k in low for k in ("too many", "too_many", "max_runtimes", "active runtime", "concurrency")):
            return ColabTooManyRuntimesError(msg, grpc_code=code, reason=op.error_reason)
        if any(k in low for k in ("quota", "usage limit", "usage_limit", "compute unit", "subscription", "not eligible", "ineligible")):
            return ColabQuotaError(msg, grpc_code=code, reason=op.error_reason)
        # Default FAILED_PRECONDITION on create_runtime = temporary accelerator capacity shortage
        return ColabCapacityError(msg, grpc_code=code, reason=op.error_reason)

    if code in (7, 16):
        return ColabAuthError(msg, grpc_code=code, reason=op.error_reason)

    return ColabApiError(msg, grpc_code=code, reason=op.error_reason)


class ColabApiClient:
    """Official ``colaboratory.googleapis.com/v1beta`` REST API client."""

    def __init__(
        self,
        creds: OAuthCredentials,
        *,
        api_base: str = COLAB_API_BASE,
        transport: HttpTransport = default_http_transport,
        sleep_fn: Callable[[float], None] = time.sleep,
        monotonic_fn: Callable[[], float] = time.monotonic,
    ) -> None:
        self.creds = creds
        self.api_base = api_base.rstrip("/")
        self.transport = transport
        self.sleep_fn = sleep_fn
        self.monotonic_fn = monotonic_fn

    def ensure_access_token(self) -> str:
        if self.creds.is_expired():
            refresh_oauth_credentials(self.creds, transport=self.transport)
        return self.creds.access_token

    def _headers(self, *, content_type: str | None = None) -> dict[str, str]:
        h = {
            "Authorization": f"Bearer {self.ensure_access_token()}",
            "Accept": "application/json",
        }
        if self.creds.quota_project:
            h["x-goog-user-project"] = self.creds.quota_project
        if content_type:
            h["Content-Type"] = content_type
        return h

    def _request_json(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, str] | None = None,
        json_body: dict[str, Any] | None = None,
        timeout: float = 90.0,
    ) -> dict[str, Any]:
        url = f"{self.api_base}{path}"
        if params:
            url = f"{url}?{urllib.parse.urlencode(params)}"
        body = json.dumps(json_body).encode("utf-8") if json_body is not None else None
        headers = self._headers(content_type="application/json" if body is not None else None)
        resp = self.transport(method, url, headers, body, timeout)

        # Retry once on 401 if we have a refresh token
        if resp.status == 401 and self.creds.refresh_token:
            refresh_oauth_credentials(self.creds, transport=self.transport)
            headers = self._headers(content_type="application/json" if body is not None else None)
            resp = self.transport(method, url, headers, body, timeout)

        if 200 <= resp.status < 300:
            parsed = resp.json()
            return parsed if isinstance(parsed, dict) else {"data": parsed}

        raw_text = mask_secrets(resp.text())
        err_msg = raw_text[:500]
        grpc_code: int | None = None
        reason = ""
        try:
            err_json = resp.json()
            if isinstance(err_json, dict) and isinstance(err_json.get("error"), dict):
                ej = err_json["error"]
                err_msg = str(ej.get("message") or err_msg)
                if ej.get("code") is not None:
                    grpc_code = int(ej["code"])
                for d in ej.get("details") or []:
                    if isinstance(d, dict) and d.get("reason"):
                        reason = str(d["reason"])
                        break
        except Exception:
            pass

        if resp.status in (401, 403):
            hints: list[str] = []
            low = f"{reason} {err_msg}".lower()
            if "service_disabled" in low or "has not been used" in low or "not enabled" in low:
                hints.append(
                    "Enable the Colab API in your Google Cloud project: "
                    "`gcloud services enable colaboratory.googleapis.com --project YOUR_PROJECT_ID`"
                )
            if "user_project" in low or "quota" in low or not self.creds.quota_project:
                hints.append("Pass `--quota-project YOUR_GCP_PROJECT_ID` (or set `COLAB_QUOTA_PROJECT`).")
            if "scope" in low or "insufficient" in low:
                hints.append(f"Ensure your OAuth token includes scope `{COLAB_SCOPE}`.")
            hint_str = ("\n  Hint: " + "\n  Hint: ".join(hints)) if hints else ""
            raise ColabAuthError(
                f"Colab API auth/permission error (HTTP {resp.status}): {err_msg}{hint_str}",
                http_status=resp.status,
                grpc_code=grpc_code,
                reason=reason,
                body=raw_text,
            )

        if resp.status == 429:
            raise ColabRateLimitError(
                f"Colab API rate limited (HTTP 429): {err_msg}",
                http_status=429,
                grpc_code=8,
                reason=reason or "RESOURCE_EXHAUSTED",
                body=raw_text,
            )

        if resp.status == 503:
            raise ColabCapacityError(
                f"Colab API temporarily unavailable (HTTP 503): {err_msg}. "
                "If this is your first API run on this Google account, open "
                "https://colab.research.google.com/ once in a browser to accept Colab Terms of Service.",
                http_status=503,
                reason=reason or "SERVICE_UNAVAILABLE",
                body=raw_text,
            )

        if resp.status == 504:
            raise ColabApiError(
                f"Colab API gateway timeout (HTTP 504 / DEADLINE_EXCEEDED): {err_msg}",
                http_status=504,
                grpc_code=4,
                reason=reason or "DEADLINE_EXCEEDED",
                body=raw_text,
            )

        if resp.status in (400, 412):
            op_err = _classify_operation_error(
                ColabOperation(
                    name="",
                    done=True,
                    error_code=9 if resp.status == 412 else grpc_code,
                    error_message=err_msg,
                    error_reason=reason,
                )
            )
            op_err.http_status = resp.status
            op_err.body = raw_text
            raise op_err

        raise ColabApiError(
            f"Colab API error {method} {path} (HTTP {resp.status}): {err_msg}",
            http_status=resp.status,
            grpc_code=grpc_code,
            reason=reason,
            body=raw_text,
        )

    def get_subscription(self) -> dict[str, Any]:
        return self._request_json("GET", "/v1beta/subscription")

    def list_runtime_specs(self) -> list[RuntimeSpec]:
        data = self._request_json("GET", "/v1beta/runtimespecs")
        return [RuntimeSpec.from_api_dict(s) for s in (data.get("runtimeSpecs") or [])]

    def list_runtimes(self) -> list[ColabRuntime]:
        data = self._request_json("GET", "/v1beta/runtimes")
        return [ColabRuntime.from_api_dict(r) for r in (data.get("runtimes") or [])]

    def get_runtime(self, runtime_name: str) -> ColabRuntime:
        norm = runtime_name if runtime_name.startswith("runtimes/") else f"runtimes/{runtime_name}"
        data = self._request_json("GET", f"/v1beta/{norm}")
        return ColabRuntime.from_api_dict(data)

    def create_runtime_operation(
        self,
        spec_key: RuntimeSpecKey,
        *,
        request_id: str | None = None,
        runtime_id: str | None = None,
        version: str = "",
        timeout: float = 120.0,
    ) -> ColabOperation:
        params: dict[str, str] = {"requestId": request_id or str(uuid.uuid4())}
        if runtime_id:
            params["runtimeId"] = runtime_id
        payload: dict[str, Any] = {"runtimeSpec": spec_key.to_api_dict()}
        if version:
            payload["version"] = version
        data = self._request_json("POST", "/v1beta/runtimes", params=params, json_body=payload, timeout=timeout)
        return ColabOperation.from_api_dict(data)

    def get_operation(self, op_name: str, *, timeout: float = 60.0) -> ColabOperation:
        clean = op_name.lstrip("/")
        data = self._request_json("GET", f"/v1beta/{clean}", timeout=timeout)
        return ColabOperation.from_api_dict(data)

    def wait_operation(self, op_name: str, *, timeout_sec: float = 60.0) -> ColabOperation:
        clean = op_name.lstrip("/")
        wait_s = max(1, int(round(timeout_sec)))
        try:
            data = self._request_json(
                "GET",
                f"/v1beta/{clean}:wait",
                params={"timeout": f"{wait_s}s"},
                timeout=float(wait_s) + 30.0,
            )
            return ColabOperation.from_api_dict(data)
        except ColabApiError as exc:
            # Graceful fallback if backend returns UNIMPLEMENTED (501 / code 12) for :wait
            if exc.http_status in (404, 501) or exc.grpc_code == 12:
                return self.get_operation(clean)
            raise

    def delete_runtime(self, runtime_name: str) -> dict[str, Any]:
        norm = runtime_name if runtime_name.startswith("runtimes/") else f"runtimes/{runtime_name}"
        return self._request_json("DELETE", f"/v1beta/{norm}", timeout=60.0)

    def acquire_runtime(
        self,
        policy: GpuAcquisitionPolicy,
        *,
        budget_order: bool = False,
        on_event: Callable[[str], None] | None = None,
    ) -> ColabRuntime:
        """Acquire a Colab runtime using reuse, server-side ``operations:wait`` queuing,
        idempotent ``requestId`` recovery, priority GPU fallback ladder, and polite backoff.
        """

        def _emit(msg: str) -> None:
            if on_event is not None:
                on_event(msg)

        # 1. Check active runtimes first when reuse is enabled
        if policy.reuse_existing:
            active = self.list_runtimes()
            if active:
                wanted_accs: tuple[str, ...]
                if policy.gpu_ladder == ("auto",):
                    wanted_accs = BUDGET_GPU_FALLBACK_ORDER if budget_order else DEFAULT_GPU_FALLBACK_ORDER
                else:
                    wanted_accs = tuple(
                        "NONE" if a.upper() in ("CPU", "NONE") else a.upper() for a in policy.gpu_ladder
                    )
                for target_acc in wanted_accs:
                    for rt in active:
                        if rt.runtime_spec.accelerator.upper() == target_acc:
                            _emit(
                                f"[Reuse] Reusing active runtime {rt.name} "
                                f"({rt.runtime_spec.label}) — refreshing proxy token..."
                            )
                            return self.get_runtime(rt.name)

        # 2. Discover account-eligible runtime specs so we never send invalid shapes
        specs = self.list_runtime_specs()
        candidates = select_candidate_specs(specs, policy, budget_order=budget_order)
        if not candidates:
            eligible_desc = ", ".join(s.key.label for s in specs if s.eligible) or "(none)"
            raise ColabQuotaError(
                f"No eligible Colab runtime specs match requested GPU ladder {list(policy.gpu_ladder)}.\n"
                f"Your account is currently eligible for: {eligible_desc}\n"
                "Tip: Run `python -m pipeline.colab_api specs` to inspect eligible GPUs for your plan."
            )

        _emit(
            "[Acquire] Priority ladder: "
            + " -> ".join(c.label for c in candidates)
            + f" (max wait: {fmt_duration(policy.wait_timeout_sec)})"
        )

        deadline = self.monotonic_fn() + policy.wait_timeout_sec
        backoff = max(1.0, policy.initial_backoff_sec)
        round_num = 0
        last_error: Exception | None = None

        while self.monotonic_fn() < deadline:
            round_num += 1
            quota_failures_this_round = 0

            for spec in candidates:
                remaining = deadline - self.monotonic_fn()
                if remaining <= 0:
                    break

                req_id = str(uuid.uuid4())
                _emit(f"[Round {round_num}] Requesting {spec.label} (requestId={req_id[:8]}...)...")

                try:
                    op = self._create_and_wait_single(
                        spec,
                        request_id=req_id,
                        version=policy.runtime_version,
                        op_wait_sec=min(policy.operation_wait_sec, max(5.0, remaining)),
                        deadline=deadline,
                        on_event=_emit,
                    )
                    if op.error_code is not None and op.error_code != 0:
                        raise _classify_operation_error(op)
                    if not op.done:
                        raise ColabOperationTimeoutError(
                            f"Operation {op.name} for {spec.label} did not finish before timeout. "
                            "Check `python -m pipeline.colab_api runtimes` in case allocation completed."
                        )

                    rt_dict = op.response or {}
                    if not rt_dict.get("name"):
                        raise ColabApiError(f"Runtime operation completed without runtime payload: {op.name}")
                    rt = ColabRuntime.from_api_dict(rt_dict)
                    if not rt.connection_info.url or not rt.connection_info.token:
                        rt = self.get_runtime(rt.name)
                    _emit(f"[Ready] Acquired {rt.name} ({rt.runtime_spec.label})")
                    return rt

                except ColabTooManyRuntimesError as exc:
                    active = []
                    try:
                        active = self.list_runtimes()
                    except Exception:
                        pass
                    active_str = ", ".join(f"{r.name} ({r.runtime_spec.label})" for r in active) or "(none listed)"
                    raise ColabTooManyRuntimesError(
                        f"{exc}\nActive runtimes on your account: {active_str}\n"
                        "Stop unused runtimes with: python -m pipeline.colab_api stop --all\n"
                        "Or reuse one with: --runtime <runtimes/...>",
                        http_status=exc.http_status,
                        grpc_code=exc.grpc_code,
                        reason=exc.reason,
                    ) from exc

                except ColabQuotaError as exc:
                    quota_failures_this_round += 1
                    last_error = exc
                    _emit(f"  [Quota/Tier] {spec.label} refused: {exc}")
                    continue

                except ColabRateLimitError as exc:
                    last_error = exc
                    wait_s = min(policy.max_backoff_sec, max(15.0, backoff * 2.0))
                    wait_s = min(wait_s, max(0.0, deadline - self.monotonic_fn()))
                    _emit(f"  [Rate Limit] {exc} — backing off {wait_s:.0f}s...")
                    if wait_s > 0:
                        self.sleep_fn(wait_s)
                    backoff = min(policy.max_backoff_sec, max(15.0, backoff * 2.0))
                    continue

                except ColabCapacityError as exc:
                    last_error = exc
                    _emit(f"  [Busy/No Capacity] {spec.label}: {exc}")
                    continue

            if quota_failures_this_round >= len(candidates):
                raise ColabQuotaError(
                    f"All requested runtime specs were refused due to account quota/eligibility: {last_error}"
                )

            remaining = deadline - self.monotonic_fn()
            if remaining <= 0:
                break
            jitter = backoff * random.uniform(0.85, 1.15)
            sleep_for = min(remaining, jitter)
            _emit(
                f"[Queue Wait] No GPU free in round {round_num}; retrying in {sleep_for:.1f}s "
                f"({fmt_duration(remaining)} left)..."
            )
            self.sleep_fn(sleep_for)
            backoff = min(policy.max_backoff_sec, backoff * 1.5)

        raise ColabOperationTimeoutError(
            f"Timed out after {fmt_duration(policy.wait_timeout_sec)} waiting for a GPU from ladder "
            f"{[c.label for c in candidates]}. Last error: {last_error}"
        )

    def _create_and_wait_single(
        self,
        spec: RuntimeSpecKey,
        *,
        request_id: str,
        version: str,
        op_wait_sec: float,
        deadline: float,
        on_event: Callable[[str], None],
    ) -> ColabOperation:
        # Idempotent create: on DEADLINE_EXCEEDED (504 / code 4), repeat identical requestId!
        op: ColabOperation | None = None
        for attempt in range(3):
            try:
                op = self.create_runtime_operation(
                    spec,
                    request_id=request_id,
                    version=version,
                    timeout=min(120.0, max(15.0, op_wait_sec + 15.0)),
                )
                break
            except ColabApiError as exc:
                is_deadline = exc.http_status == 504 or exc.grpc_code == 4 or "deadline_exceeded" in str(exc).lower()
                if is_deadline and attempt < 2 and self.monotonic_fn() < deadline:
                    on_event(
                        f"  [Reattach] create_runtime timed out; repeating identical requestId={request_id[:8]}..."
                    )
                    continue
                raise

        assert op is not None
        # Keep waiting on the long-running Operation (server-side allocator queue)
        while not op.done and self.monotonic_fn() < deadline:
            rem = deadline - self.monotonic_fn()
            step_wait = min(op_wait_sec, max(2.0, rem))
            on_event(f"  [Waiting] {spec.label} operation {op.name} queued (waiting up to {int(step_wait)}s)...")
            op = self.wait_operation(op.name, timeout_sec=step_wait)
            if not op.done and self.monotonic_fn() < deadline:
                # Brief guard pause if server returned immediately from best-effort :wait
                self.sleep_fn(min(3.0, max(0.0, deadline - self.monotonic_fn())))
        return op


# ---------------------------------------------------------------------------
# Pure-Stdlib RFC 6455 TLS WebSocket Client (Zero External Dependencies)
# ---------------------------------------------------------------------------


class MinimalWebSocket:
    """Compact RFC 6455 client WebSocket over stdlib ``socket`` + ``ssl``."""

    def __init__(
        self,
        url: str,
        *,
        headers: dict[str, str] | None = None,
        timeout: float = 30.0,
    ) -> None:
        self.url = url
        self.headers = dict(headers or {})
        self.timeout = timeout
        self._sock: socket.socket | None = None
        self._buf = bytearray()
        self._closed = False

    def connect(self) -> None:
        parsed = urllib.parse.urlparse(self.url)
        scheme = parsed.scheme.lower()
        if scheme not in ("ws", "wss"):
            raise ValueError(f"Unsupported WebSocket scheme: {scheme!r}")
        host = parsed.hostname
        if not host:
            raise ValueError(f"Invalid WebSocket URL: {self.url!r}")
        port = parsed.port or (443 if scheme == "wss" else 80)
        path = parsed.path or "/"
        if parsed.query:
            path = f"{path}?{parsed.query}"

        raw_sock = socket.create_connection((host, port), timeout=self.timeout)
        if scheme == "wss":
            ctx = ssl.create_default_context()
            sock: socket.socket = ctx.wrap_socket(raw_sock, server_hostname=host)
        else:
            sock = raw_sock
        sock.settimeout(self.timeout)
        self._sock = sock

        ws_key = base64.b64encode(os.urandom(16)).decode("ascii")
        host_header = host if (port in (80, 443)) else f"{host}:{port}"
        origin_scheme = "https" if scheme == "wss" else "http"
        req_lines = [
            f"GET {path} HTTP/1.1",
            f"Host: {host_header}",
            "Upgrade: websocket",
            "Connection: Upgrade",
            f"Sec-WebSocket-Key: {ws_key}",
            "Sec-WebSocket-Version: 13",
            f"Origin: {origin_scheme}://{host_header}",
        ]
        for k, v in self.headers.items():
            req_lines.append(f"{k}: {v}")
        req_lines.append("")
        req_lines.append("")
        sock.sendall("\r\n".join(req_lines).encode("utf-8"))

        # Read HTTP handshake response up to \r\n\r\n
        header_buf = bytearray()
        while b"\r\n\r\n" not in header_buf:
            chunk = sock.recv(4096)
            if not chunk:
                self.close()
                raise ColabApiError("WebSocket connection closed during HTTP upgrade handshake.")
            header_buf.extend(chunk)
            if len(header_buf) > 65536:
                self.close()
                raise ColabApiError("WebSocket handshake response headers too large.")

        sep_idx = header_buf.index(b"\r\n\r\n")
        raw_head = bytes(header_buf[:sep_idx]).decode("utf-8", errors="replace")
        # Preserve any WebSocket frame bytes that arrived in the same TCP packet
        self._buf.extend(header_buf[sep_idx + 4 :])

        lines = raw_head.split("\r\n")
        status_line = lines[0] if lines else ""
        parts = status_line.split(" ", 2)
        status_code = int(parts[1]) if len(parts) >= 2 and parts[1].isdigit() else 0
        if status_code != 101:
            self.close()
            raise ColabApiError(
                f"WebSocket upgrade rejected (HTTP {status_code}): {status_line}",
                http_status=status_code,
            )

        resp_headers: dict[str, str] = {}
        for line in lines[1:]:
            if ":" in line:
                k, v = line.split(":", 1)
                resp_headers[k.strip().lower()] = v.strip()
        expected_accept = base64.b64encode(
            hashlib.sha1((ws_key + _WS_GUID).encode("ascii")).digest()
        ).decode("ascii")
        actual_accept = resp_headers.get("sec-websocket-accept", "")
        if actual_accept != expected_accept:
            self.close()
            raise ColabApiError("WebSocket Sec-WebSocket-Accept verification failed.")

    def _read_exact(self, n: int) -> bytes:
        assert self._sock is not None
        while len(self._buf) < n:
            chunk = self._sock.recv(max(4096, n - len(self._buf)))
            if not chunk:
                raise EOFError("WebSocket peer closed connection.")
            self._buf.extend(chunk)
        out = bytes(self._buf[:n])
        del self._buf[:n]
        return out

    def _send_frame(self, opcode: int, payload: bytes) -> None:
        assert self._sock is not None
        header = bytearray()
        header.append(0x80 | (opcode & 0x0F))
        length = len(payload)
        if length < 126:
            header.append(0x80 | length)
        elif length < 65536:
            header.append(0x80 | 126)
            header.extend(struct.pack("!H", length))
        else:
            header.append(0x80 | 127)
            header.extend(struct.pack("!Q", length))
        mask_key = os.urandom(4)
        header.extend(mask_key)
        masked = bytes(b ^ mask_key[i & 3] for i, b in enumerate(payload))
        self._sock.sendall(bytes(header) + masked)

    def send_text(self, text: str) -> None:
        self._send_frame(0x1, text.encode("utf-8"))

    def recv_text(self, *, timeout: float | None = None) -> str | None:
        """Receive one complete text message (handling fragmentation & PING/PONG)."""
        assert self._sock is not None
        if timeout is not None:
            self._sock.settimeout(timeout)

        fragments: list[bytes] = []
        expecting_cont = False

        while True:
            b1, b2 = self._read_exact(2)
            fin = bool(b1 & 0x80)
            opcode = b1 & 0x0F
            masked = bool(b2 & 0x80)
            length = b2 & 0x7F
            if length == 126:
                (length,) = struct.unpack("!H", self._read_exact(2))
            elif length == 127:
                (length,) = struct.unpack("!Q", self._read_exact(8))
            mask_key = self._read_exact(4) if masked else b""
            payload = self._read_exact(length) if length else b""
            if masked:
                payload = bytes(b ^ mask_key[i & 3] for i, b in enumerate(payload))

            if opcode == 0x9:  # PING
                self._send_frame(0xA, payload)
                continue
            if opcode == 0xA:  # PONG
                continue
            if opcode == 0x8:  # CLOSE
                try:
                    self._send_frame(0x8, b"")
                except Exception:
                    pass
                self.close()
                return None

            if opcode == 0x1:  # TEXT
                fragments = [payload]
                expecting_cont = not fin
            elif opcode == 0x0 and expecting_cont:  # CONTINUATION
                fragments.append(payload)
                if fin:
                    expecting_cont = False
            elif opcode == 0x2:  # BINARY (ignore unexpected binary frames)
                continue

            if fin and fragments and not expecting_cont:
                return b"".join(fragments).decode("utf-8", errors="replace")

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        if self._sock is not None:
            try:
                self._sock.close()
            except OSError:
                pass
            self._sock = None


# ---------------------------------------------------------------------------
# Direct Jupyter Runtime Proxy Client (HTTP Contents/Files + Kernel WebSocket)
# ---------------------------------------------------------------------------


def _normalize_remote_rel_path(remote_path: str) -> str:
    return remote_path.replace("\\", "/").lstrip("/")


def _encode_path_segments(rel_path: str) -> str:
    return "/".join(urllib.parse.quote(seg, safe="") for seg in rel_path.split("/") if seg)


class JupyterRuntimeClient:
    """Talks directly to a Colab runtime's Jupyter server with automatic proxy-token refresh."""

    def __init__(
        self,
        api: ColabApiClient,
        runtime: ColabRuntime,
        *,
        transport: HttpTransport | None = None,
        ws_factory: Callable[..., MinimalWebSocket] = MinimalWebSocket,
    ) -> None:
        self.api = api
        self.runtime = runtime
        self.transport = transport or api.transport
        self.ws_factory = ws_factory

    def ensure_fresh_connection(self, *, force: bool = False) -> ConnectionInfo:
        if force or self.runtime.connection_info.needs_refresh(margin_sec=600.0):
            self.runtime = self.api.get_runtime(self.runtime.name)
        return self.runtime.connection_info

    def _proxy_request(
        self,
        method: str,
        endpoint_path: str,
        *,
        headers: dict[str, str] | None = None,
        body: bytes | None = None,
        timeout: float = 120.0,
        retry_on_expired: bool = True,
    ) -> HttpResponse:
        conn = self.ensure_fresh_connection(force=False)
        req_headers = dict(headers or {})
        req_headers["X-Colab-Runtime-Proxy-Token"] = conn.token
        url = f"{conn.url}{endpoint_path}"
        resp = self.transport(method, url, req_headers, body, timeout)
        if retry_on_expired and resp.status in (401, 403, 404):
            # Official Colab API docs: an expired proxy token returns HTTP 404/401
            conn = self.ensure_fresh_connection(force=True)
            req_headers["X-Colab-Runtime-Proxy-Token"] = conn.token
            url = f"{conn.url}{endpoint_path}"
            resp = self.transport(method, url, req_headers, body, timeout)
        return resp

    # --- File System (Jupyter Contents API + /files/ Range downloads) ---

    def ensure_remote_dir(self, remote_dir: str) -> None:
        """Create parent directories one level at a time via Jupyter Contents API."""
        rel = _normalize_remote_rel_path(remote_dir)
        parts = [p for p in rel.split("/") if p]
        built = ""
        for part in parts:
            built = f"{built}/{part}" if built else part
            # Skip root '/content' which always exists on Colab VMs
            if built == "content":
                continue
            enc = _encode_path_segments(built)
            resp = self._proxy_request(
                "PUT",
                f"/api/contents/{enc}",
                headers={"Content-Type": "application/json", "Accept": "application/json"},
                body=json.dumps({"type": "directory"}).encode("utf-8"),
                timeout=30.0,
            )
            if resp.status not in (200, 201, 409):
                raise ColabApiError(
                    f"Failed to create remote directory '/{built}' (HTTP {resp.status}): {resp.text()[:200]}",
                    http_status=resp.status,
                )

    def stat_remote_file(self, remote_path: str) -> dict[str, Any] | None:
        rel = _normalize_remote_rel_path(remote_path)
        enc = _encode_path_segments(rel)
        resp = self._proxy_request(
            "GET",
            f"/api/contents/{enc}?content=0",
            headers={"Accept": "application/json"},
            timeout=30.0,
            retry_on_expired=False,
        )
        if resp.status == 404:
            # Refresh token once in case 404 was due to expired proxy token
            if self.runtime.connection_info.needs_refresh(margin_sec=600.0):
                self.ensure_fresh_connection(force=True)
                resp = self._proxy_request(
                    "GET",
                    f"/api/contents/{enc}?content=0",
                    headers={"Accept": "application/json"},
                    timeout=30.0,
                    retry_on_expired=False,
                )
            if resp.status == 404:
                return None
        if 200 <= resp.status < 300:
            data = resp.json()
            return data if isinstance(data, dict) else None
        return None

    def delete_remote_file(self, remote_path: str) -> None:
        rel = _normalize_remote_rel_path(remote_path)
        enc = _encode_path_segments(rel)
        self._proxy_request("DELETE", f"/api/contents/{enc}", timeout=30.0, retry_on_expired=False)

    def upload_text(self, text: str, remote_path: str) -> None:
        rel = _normalize_remote_rel_path(remote_path)
        parent = rel.rsplit("/", 1)[0] if "/" in rel else ""
        if parent:
            self.ensure_remote_dir(parent)
        enc = _encode_path_segments(rel)
        payload = json.dumps({"type": "file", "format": "text", "content": text}).encode("utf-8")
        resp = self._proxy_request(
            "PUT",
            f"/api/contents/{enc}",
            headers={"Content-Type": "application/json", "Accept": "application/json"},
            body=payload,
            timeout=60.0,
        )
        if resp.status not in (200, 201):
            raise ColabApiError(
                f"Failed to upload text to '/{rel}' (HTTP {resp.status}): {resp.text()[:300]}",
                http_status=resp.status,
            )

    def upload_bytes(
        self,
        data: bytes,
        remote_path: str,
        *,
        chunk_bytes: int = DEFAULT_JUPYTER_CHUNK_BYTES,
    ) -> None:
        rel = _normalize_remote_rel_path(remote_path)
        parent = rel.rsplit("/", 1)[0] if "/" in rel else ""
        if parent:
            self.ensure_remote_dir(parent)
        enc = _encode_path_segments(rel)
        total = len(data)
        if total <= chunk_bytes:
            payload = json.dumps(
                {
                    "type": "file",
                    "format": "base64",
                    "content": base64.b64encode(data).decode("ascii"),
                }
            ).encode("utf-8")
            resp = self._proxy_request(
                "PUT",
                f"/api/contents/{enc}",
                headers={"Content-Type": "application/json", "Accept": "application/json"},
                body=payload,
                timeout=180.0,
            )
            if resp.status not in (200, 201):
                raise ColabApiError(
                    f"Failed to upload '/{rel}' (HTTP {resp.status}): {resp.text()[:300]}",
                    http_status=resp.status,
                )
            return

        # Multi-chunk Jupyter Contents API upload (chunk=1, 2, ..., -1 on final piece)
        offset = 0
        chunk_idx = 0
        while offset < total:
            piece = data[offset : offset + chunk_bytes]
            offset += len(piece)
            chunk_idx += 1
            chunk_num = -1 if offset >= total else chunk_idx
            payload = json.dumps(
                {
                    "type": "file",
                    "format": "base64",
                    "content": base64.b64encode(piece).decode("ascii"),
                    "chunk": chunk_num,
                }
            ).encode("utf-8")
            resp = self._proxy_request(
                "PUT",
                f"/api/contents/{enc}",
                headers={"Content-Type": "application/json", "Accept": "application/json"},
                body=payload,
                timeout=240.0,
            )
            if resp.status not in (200, 201):
                raise ColabApiError(
                    f"Chunked upload failed for '/{rel}' at piece {chunk_idx} (HTTP {resp.status}): {resp.text()[:300]}",
                    http_status=resp.status,
                )

    def upload_file(
        self,
        local_path: str | Path,
        remote_path: str,
        *,
        chunk_bytes: int = DEFAULT_JUPYTER_CHUNK_BYTES,
        progress_cb: Callable[[int, int], None] | None = None,
    ) -> int:
        """Stream a local file of any size to the Colab VM using chunked Contents API."""
        src = Path(local_path)
        if not src.is_file():
            raise FileNotFoundError(f"Local file not found for upload: {src}")
        total = src.stat().st_size
        rel = _normalize_remote_rel_path(remote_path)
        parent = rel.rsplit("/", 1)[0] if "/" in rel else ""
        if parent:
            self.ensure_remote_dir(parent)
        enc = _encode_path_segments(rel)

        if total <= chunk_bytes:
            self.upload_bytes(src.read_bytes(), rel, chunk_bytes=chunk_bytes)
            if progress_cb is not None:
                progress_cb(total, total)
            return total

        sent = 0
        chunk_idx = 0
        with src.open("rb") as fh:
            while True:
                piece = fh.read(chunk_bytes)
                if not piece:
                    break
                sent += len(piece)
                chunk_idx += 1
                chunk_num = -1 if sent >= total else chunk_idx
                payload = json.dumps(
                    {
                        "type": "file",
                        "format": "base64",
                        "content": base64.b64encode(piece).decode("ascii"),
                        "chunk": chunk_num,
                    }
                ).encode("utf-8")
                resp = self._proxy_request(
                    "PUT",
                    f"/api/contents/{enc}",
                    headers={"Content-Type": "application/json", "Accept": "application/json"},
                    body=payload,
                    timeout=300.0,
                )
                if resp.status not in (200, 201):
                    raise ColabApiError(
                        f"Chunked file upload failed for '{src.name}' piece {chunk_idx} "
                        f"(HTTP {resp.status}): {resp.text()[:300]}",
                        http_status=resp.status,
                    )
                if progress_cb is not None:
                    progress_cb(sent, total)
        return total

    def read_remote_bytes(self, remote_path: str, *, start_byte: int = 0) -> tuple[bytes, int]:
        """Fetch bytes from ``/files/{path}`` starting at ``start_byte`` (for log tailing)."""
        rel = _normalize_remote_rel_path(remote_path)
        enc = _encode_path_segments(rel)
        headers: dict[str, str] = {}
        if start_byte > 0:
            headers["Range"] = f"bytes={start_byte}-"
        resp = self._proxy_request(
            "GET",
            f"/files/{enc}",
            headers=headers,
            timeout=60.0,
            retry_on_expired=False,
        )
        if resp.status == 416:
            return b"", start_byte
        if resp.status == 404:
            if self.runtime.connection_info.needs_refresh(margin_sec=600.0):
                self.ensure_fresh_connection(force=True)
                resp = self._proxy_request(
                    "GET",
                    f"/files/{enc}",
                    headers=headers,
                    timeout=60.0,
                    retry_on_expired=False,
                )
            if resp.status in (404, 416):
                return b"", start_byte
        if resp.status == 206:
            return resp.body, start_byte + len(resp.body)
        if resp.status == 200:
            if start_byte > 0 and len(resp.body) >= start_byte:
                slice_data = resp.body[start_byte:]
                return slice_data, len(resp.body)
            return resp.body, len(resp.body)
        raise ColabApiError(
            f"Failed reading remote '/{rel}' (HTTP {resp.status}): {resp.text()[:200]}",
            http_status=resp.status,
        )

    def download_file(
        self,
        remote_path: str,
        local_path: str | Path,
        *,
        chunk_bytes: int = 32 * 1024 * 1024,
        resume: bool = True,
        expected_size: int | None = None,
        progress_cb: Callable[[int, int | None], None] | None = None,
    ) -> Path:
        """Atomically download a remote file via resumable HTTP ``Range`` requests."""
        rel = _normalize_remote_rel_path(remote_path)
        enc = _encode_path_segments(rel)
        dst = Path(local_path)
        dst.parent.mkdir(parents=True, exist_ok=True)
        part = dst.with_name(dst.name + ".part")

        if expected_size is None:
            meta = self.stat_remote_file(rel)
            if meta and isinstance(meta.get("size"), int) and meta["size"] >= 0:
                expected_size = int(meta["size"])

        offset = part.stat().st_size if (resume and part.is_file()) else 0
        if expected_size is not None and offset > expected_size:
            offset = 0
            part.unlink(missing_ok=True)

        mode = "ab" if offset > 0 else "wb"
        with part.open(mode) as fh:
            while True:
                if expected_size is not None and offset >= expected_size:
                    break
                end_byte = offset + chunk_bytes - 1
                if expected_size is not None:
                    end_byte = min(end_byte, expected_size - 1)
                headers = {"Range": f"bytes={offset}-{end_byte}"}
                resp = self._proxy_request("GET", f"/files/{enc}", headers=headers, timeout=180.0)
                if resp.status == 416:
                    break
                if resp.status not in (200, 206):
                    raise ColabApiError(
                        f"Download failed for '/{rel}' at offset {offset} (HTTP {resp.status}): {resp.text()[:200]}",
                        http_status=resp.status,
                    )
                if resp.status == 200:
                    # Server ignored Range and returned the full body
                    fh.seek(0)
                    fh.truncate(0)
                    fh.write(resp.body)
                    offset = len(resp.body)
                    if progress_cb is not None:
                        progress_cb(offset, expected_size or offset)
                    break

                if not resp.body:
                    break
                fh.write(resp.body)
                offset += len(resp.body)
                # Parse Content-Range: bytes START-END/TOTAL
                cr = resp.headers.get("content-range", "")
                if "/" in cr:
                    total_str = cr.rsplit("/", 1)[-1].strip()
                    if total_str.isdigit():
                        expected_size = int(total_str)
                if progress_cb is not None:
                    progress_cb(offset, expected_size)
                if expected_size is not None and offset >= expected_size:
                    break
                if len(resp.body) < chunk_bytes:
                    break

        actual = part.stat().st_size
        if expected_size is not None and actual != expected_size:
            raise ColabApiError(
                f"Downloaded file size mismatch for '/{rel}': got {actual} bytes, expected {expected_size} bytes."
            )
        os.replace(part, dst)
        return dst

    # --- Jupyter Kernel Lifecycle & Execution ---

    def create_kernel(self, name: str = "python3") -> str:
        resp = self._proxy_request(
            "POST",
            "/api/kernels",
            headers={"Content-Type": "application/json", "Accept": "application/json"},
            body=json.dumps({"name": name}).encode("utf-8"),
            timeout=60.0,
        )
        if resp.status not in (200, 201):
            raise ColabApiError(
                f"Failed to start Jupyter kernel (HTTP {resp.status}): {resp.text()[:300]}",
                http_status=resp.status,
            )
        kernel_id = str((resp.json() or {}).get("id") or "")
        if not kernel_id:
            raise ColabApiError("Jupyter /api/kernels returned empty kernel ID.")
        return kernel_id

    def get_kernel(self, kernel_id: str) -> dict[str, Any] | None:
        resp = self._proxy_request(
            "GET",
            f"/api/kernels/{urllib.parse.quote(kernel_id, safe='')}",
            headers={"Accept": "application/json"},
            timeout=30.0,
        )
        if resp.status == 404:
            return None
        if 200 <= resp.status < 300:
            data = resp.json()
            return data if isinstance(data, dict) else None
        raise ColabApiError(f"Failed inspecting kernel {kernel_id} (HTTP {resp.status})", http_status=resp.status)

    def interrupt_kernel(self, kernel_id: str) -> None:
        self._proxy_request(
            "POST",
            f"/api/kernels/{urllib.parse.quote(kernel_id, safe='')}/interrupt",
            timeout=30.0,
        )

    def delete_kernel(self, kernel_id: str) -> None:
        self._proxy_request(
            "DELETE",
            f"/api/kernels/{urllib.parse.quote(kernel_id, safe='')}",
            timeout=30.0,
            retry_on_expired=False,
        )

    def _build_kernel_ws_url(self, kernel_id: str, session_id: str) -> tuple[str, dict[str, str]]:
        conn = self.ensure_fresh_connection(force=False)
        parsed = urllib.parse.urlparse(conn.url)
        ws_scheme = "wss" if parsed.scheme.lower() == "https" else "ws"
        base = f"{ws_scheme}://{parsed.netloc}{parsed.path.rstrip('/')}"
        ws_url = f"{base}/api/kernels/{urllib.parse.quote(kernel_id, safe='')}/channels?session_id={session_id}"
        headers = {"X-Colab-Runtime-Proxy-Token": conn.token}
        return ws_url, headers

    @staticmethod
    def _build_execute_request(code: str, session_id: str) -> tuple[str, str]:
        msg_id = str(uuid.uuid4())
        msg = {
            "header": {
                "msg_id": msg_id,
                "username": "colab_api",
                "session": session_id,
                "date": datetime.now(timezone.utc).isoformat(),
                "msg_type": "execute_request",
                "version": "5.3",
            },
            "parent_header": {},
            "metadata": {},
            "content": {
                "code": code,
                "silent": False,
                "store_history": False,
                "user_expressions": {},
                "allow_stdin": False,
                "stop_on_error": True,
            },
            "buffers": [],
            "channel": "shell",
        }
        return msg_id, json.dumps(msg)

    def execute_code(
        self,
        kernel_id: str,
        code: str,
        *,
        stream_cb: Callable[[str, str], None] | None = None,
        timeout_sec: float = 600.0,
    ) -> dict[str, Any]:
        """Execute Python code synchronously on a Jupyter kernel over WebSocket."""
        session_id = str(uuid.uuid4())
        ws_url, headers = self._build_kernel_ws_url(kernel_id, session_id)
        ws = self.ws_factory(ws_url, headers=headers, timeout=30.0)
        ws.connect()

        stdout_chunks: list[str] = []
        stderr_chunks: list[str] = []
        error_info: dict[str, Any] | None = None
        result_text: str | None = None
        got_reply = False
        got_idle = False
        deadline = time.monotonic() + timeout_sec

        try:
            msg_id, frame = self._build_execute_request(code, session_id)
            ws.send_text(frame)

            while not (got_reply and got_idle):
                rem = deadline - time.monotonic()
                if rem <= 0:
                    raise TimeoutError(f"Kernel execution timed out after {timeout_sec:.0f}s.")
                try:
                    raw = ws.recv_text(timeout=min(15.0, rem))
                except socket.timeout:
                    continue
                if raw is None:
                    break
                msg = json.loads(raw)
                parent_id = (msg.get("parent_header") or {}).get("msg_id")
                if parent_id != msg_id:
                    continue
                mtype = msg.get("msg_type") or ""
                content = msg.get("content") or {}

                if mtype == "stream":
                    sname = str(content.get("name") or "stdout")
                    stext = str(content.get("text") or "")
                    if sname == "stderr":
                        stderr_chunks.append(stext)
                    else:
                        stdout_chunks.append(stext)
                    if stream_cb is not None:
                        stream_cb(sname, stext)
                elif mtype == "execute_result":
                    data = content.get("data") or {}
                    if "text/plain" in data:
                        result_text = str(data["text/plain"])
                elif mtype == "error":
                    error_info = {
                        "ename": str(content.get("ename") or "Error"),
                        "evalue": str(content.get("evalue") or ""),
                        "traceback": list(content.get("traceback") or []),
                    }
                elif mtype == "execute_reply":
                    got_reply = True
                    if content.get("status") == "error" and error_info is None:
                        error_info = {
                            "ename": str(content.get("ename") or "Error"),
                            "evalue": str(content.get("evalue") or ""),
                            "traceback": list(content.get("traceback") or []),
                        }
                elif mtype == "status" and content.get("execution_state") == "idle":
                    got_idle = True
        finally:
            ws.close()

        return {
            "ok": error_info is None,
            "stdout": "".join(stdout_chunks),
            "stderr": "".join(stderr_chunks),
            "result": result_text,
            "error": error_info,
        }

    def launch_detached_cell(
        self,
        kernel_id: str,
        code: str,
        *,
        confirm_busy_timeout: float = 30.0,
    ) -> str:
        """Submit long-running code into a busy Jupyter cell and close the WebSocket once started.

        Keeping the code running inside the Jupyter cell ensures Colab sees the kernel as
        ``busy`` (preventing idle teardown), while closing the WebSocket avoids breaking
        when the ~1-hour ``connectionInfo.token`` rotates.
        """
        session_id = str(uuid.uuid4())
        ws_url, headers = self._build_kernel_ws_url(kernel_id, session_id)
        ws = self.ws_factory(ws_url, headers=headers, timeout=30.0)
        ws.connect()
        try:
            msg_id, frame = self._build_execute_request(code, session_id)
            ws.send_text(frame)
            deadline = time.monotonic() + confirm_busy_timeout
            while time.monotonic() < deadline:
                try:
                    raw = ws.recv_text(timeout=min(5.0, max(0.5, deadline - time.monotonic())))
                except socket.timeout:
                    break
                if raw is None:
                    break
                msg = json.loads(raw)
                if (msg.get("parent_header") or {}).get("msg_id") != msg_id:
                    continue
                if msg.get("msg_type") == "status" and (msg.get("content") or {}).get("execution_state") in ("busy", "idle"):
                    break
                if msg.get("msg_type") == "error":
                    c = msg.get("content") or {}
                    raise ColabApiError(f"Remote job failed on launch: {c.get('ename')}: {c.get('evalue')}")
            return msg_id
        finally:
            ws.close()


# ---------------------------------------------------------------------------
# Pure-Stdlib Google Drive REST API v3 Client (No Interactive Browser Mount!)
# ---------------------------------------------------------------------------


def normalize_drive_folder_path(work_dir: str) -> list[str]:
    """Convert ``/content/drive/MyDrive/upscale`` or ``MyDrive/upscale`` into Drive path segments."""
    raw = str(work_dir or "").replace("\\", "/").strip().strip("/")
    for prefix in (
        "content/drive/MyDrive/",
        "content/drive/My Drive/",
        "drive/MyDrive/",
        "drive/My Drive/",
        "MyDrive/",
        "My Drive/",
    ):
        if raw.lower().startswith(prefix.lower()):
            raw = raw[len(prefix) :]
            break
    if raw.lower() in ("", "content/drive/mydrive", "mydrive", "my drive"):
        return []
    return [seg for seg in raw.split("/") if seg and seg != "."]


def _escape_drive_q(value: str) -> str:
    return value.replace("\\", "\\\\").replace("'", "\\'")


class DriveRestClient:
    """Minimal Google Drive REST API v3 client using pure stdlib (works locally AND inside Colab VMs)."""

    def __init__(
        self,
        token_provider: Callable[[], str],
        *,
        quota_project: str = "",
        transport: HttpTransport = default_http_transport,
        api_base: str = DRIVE_API_BASE,
        upload_base: str = DRIVE_UPLOAD_BASE,
    ) -> None:
        self.token_provider = token_provider
        self.quota_project = quota_project
        self.transport = transport
        self.api_base = api_base.rstrip("/")
        self.upload_base = upload_base.rstrip("/")

    def _headers(self, extra: dict[str, str] | None = None) -> dict[str, str]:
        h = {"Authorization": f"Bearer {self.token_provider()}"}
        if self.quota_project:
            h["x-goog-user-project"] = self.quota_project
        if extra:
            h.update(extra)
        return h

    def _req(
        self,
        method: str,
        url: str,
        *,
        headers: dict[str, str] | None = None,
        body: bytes | None = None,
        timeout: float = 120.0,
    ) -> HttpResponse:
        resp = self.transport(method, url, self._headers(headers), body, timeout)
        if resp.status == 401:
            # Re-fetch token (e.g. refreshed file or refreshed OAuth credential) and retry once
            resp = self.transport(method, url, self._headers(headers), body, timeout)
        return resp

    def find_child(self, parent_id: str, name: str, *, mime_type: str | None = None) -> dict[str, Any] | None:
        clauses = [
            f"'{_escape_drive_q(parent_id)}' in parents",
            f"name = '{_escape_drive_q(name)}'",
            "trashed = false",
        ]
        if mime_type:
            clauses.append(f"mimeType = '{_escape_drive_q(mime_type)}'")
        params = {
            "q": " and ".join(clauses),
            "fields": "files(id,name,mimeType,size,modifiedTime)",
            "pageSize": "10",
            "orderBy": "modifiedTime desc",
        }
        url = f"{self.api_base}/files?{urllib.parse.urlencode(params)}"
        resp = self._req("GET", url, headers={"Accept": "application/json"}, timeout=60.0)
        if resp.status != 200:
            raise ColabApiError(
                f"Google Drive query failed (HTTP {resp.status}): {mask_secrets(resp.text()[:300])}",
                http_status=resp.status,
            )
        files = (resp.json() or {}).get("files") or []
        return files[0] if files else None

    def ensure_folder_path(self, work_dir: str, *, create: bool = True) -> str:
        """Resolve a ``MyDrive/...`` path into a Drive folder ID (creating segments when ``create=True``)."""
        segments = normalize_drive_folder_path(work_dir)
        parent_id = "root"
        for seg in segments:
            found = self.find_child(parent_id, seg, mime_type="application/vnd.google-apps.folder")
            if found:
                parent_id = str(found["id"])
                continue
            if not create:
                raise FileNotFoundError(f"Google Drive folder not found: '{seg}' inside '{work_dir}'")
            payload = json.dumps(
                {
                    "name": seg,
                    "mimeType": "application/vnd.google-apps.folder",
                    "parents": [parent_id],
                }
            ).encode("utf-8")
            resp = self._req(
                "POST",
                f"{self.api_base}/files?fields=id,name",
                headers={"Content-Type": "application/json", "Accept": "application/json"},
                body=payload,
                timeout=60.0,
            )
            if resp.status not in (200, 201):
                raise ColabApiError(
                    f"Failed creating Drive folder '{seg}' (HTTP {resp.status}): {mask_secrets(resp.text()[:300])}",
                    http_status=resp.status,
                )
            parent_id = str((resp.json() or {})["id"])
        return parent_id

    def list_folder(self, folder_id: str) -> list[dict[str, Any]]:
        results: list[dict[str, Any]] = []
        page_token = ""
        while True:
            params: dict[str, str] = {
                "q": f"'{_escape_drive_q(folder_id)}' in parents and trashed = false",
                "fields": "nextPageToken,files(id,name,mimeType,size,modifiedTime)",
                "pageSize": "200",
                "orderBy": "name",
            }
            if page_token:
                params["pageToken"] = page_token
            url = f"{self.api_base}/files?{urllib.parse.urlencode(params)}"
            resp = self._req("GET", url, headers={"Accept": "application/json"}, timeout=60.0)
            if resp.status != 200:
                raise ColabApiError(
                    f"Google Drive list failed (HTTP {resp.status}): {mask_secrets(resp.text()[:300])}",
                    http_status=resp.status,
                )
            data = resp.json() or {}
            results.extend(data.get("files") or [])
            page_token = str(data.get("nextPageToken") or "")
            if not page_token:
                break
        return results

    def list_media_files(self, work_dir: str) -> list[dict[str, Any]]:
        """List non-empty video files in a Drive folder sorted identically to ``config.list_media_files``."""
        folder_id = self.ensure_folder_path(work_dir, create=False)
        entries = self.list_folder(folder_id)
        media: list[dict[str, Any]] = []
        for entry in entries:
            if entry.get("mimeType") == "application/vnd.google-apps.folder":
                continue
            name = str(entry.get("name") or "")
            if not name or name.startswith(".") or name.endswith(".part"):
                continue
            if Path(name).suffix.lower() not in VIDEO_EXTENSIONS:
                continue
            size = int(entry.get("size") or 0)
            if size <= 0:
                continue
            media.append(entry)
        media.sort(key=lambda e: str(e.get("name") or "").lower())
        return media

    def download_file(
        self,
        file_id: str,
        local_path: str | Path,
        *,
        expected_size: int | None = None,
        chunk_bytes: int = DEFAULT_DRIVE_CHUNK_BYTES,
    ) -> Path:
        """Download a Google Drive file atomically via Range requests."""
        dst = Path(local_path)
        dst.parent.mkdir(parents=True, exist_ok=True)
        part = dst.with_name(dst.name + ".part")
        url = f"{self.api_base}/files/{urllib.parse.quote(file_id, safe='')}?alt=media"

        offset = 0
        with part.open("wb") as fh:
            while True:
                if expected_size is not None and offset >= expected_size:
                    break
                end_byte = offset + chunk_bytes - 1
                if expected_size is not None:
                    end_byte = min(end_byte, expected_size - 1)
                headers = {"Range": f"bytes={offset}-{end_byte}"} if expected_size else {}
                resp = self._req("GET", url, headers=headers, timeout=300.0)
                if resp.status == 416:
                    break
                if resp.status not in (200, 206):
                    raise ColabApiError(
                        f"Drive download failed for file {file_id} (HTTP {resp.status}): {mask_secrets(resp.text()[:250])}",
                        http_status=resp.status,
                    )
                if resp.status == 200:
                    fh.seek(0)
                    fh.truncate(0)
                    fh.write(resp.body)
                    offset = len(resp.body)
                    break
                if not resp.body:
                    break
                fh.write(resp.body)
                offset += len(resp.body)
                cr = resp.headers.get("content-range", "")
                if "/" in cr:
                    total_s = cr.rsplit("/", 1)[-1].strip()
                    if total_s.isdigit():
                        expected_size = int(total_s)
                if expected_size is not None and offset >= expected_size:
                    break

        actual = part.stat().st_size
        if expected_size is not None and actual != expected_size:
            raise ColabApiError(
                f"Drive download size mismatch for {dst.name}: got {actual}, expected {expected_size}"
            )
        os.replace(part, dst)
        return dst

    def upload_file_resumable(
        self,
        local_path: str | Path,
        parent_folder_id: str,
        filename: str | None = None,
        *,
        chunk_bytes: int = DEFAULT_DRIVE_CHUNK_BYTES,
    ) -> dict[str, Any]:
        """Upload (or update in place) a file to Google Drive with resumable chunking & size check."""
        src = Path(local_path)
        if not src.is_file():
            raise FileNotFoundError(f"File not found for Drive upload: {src}")
        name = filename or src.name
        total = src.stat().st_size

        existing = self.find_child(parent_folder_id, name)
        if existing:
            init_method = "PATCH"
            init_url = f"{self.upload_base}/files/{urllib.parse.quote(str(existing['id']), safe='')}?uploadType=resumable&fields=id,name,size"
            meta = {"name": name}
        else:
            init_method = "POST"
            init_url = f"{self.upload_base}/files?uploadType=resumable&fields=id,name,size"
            meta = {"name": name, "parents": [parent_folder_id]}

        init_resp = self._req(
            init_method,
            init_url,
            headers={
                "Content-Type": "application/json; charset=UTF-8",
                "X-Upload-Content-Length": str(total),
            },
            body=json.dumps(meta).encode("utf-8"),
            timeout=60.0,
        )
        if init_resp.status not in (200, 201):
            raise ColabApiError(
                f"Drive resumable upload init failed for '{name}' (HTTP {init_resp.status}): "
                f"{mask_secrets(init_resp.text()[:300])}",
                http_status=init_resp.status,
            )
        upload_url = init_resp.headers.get("location", "")
        if not upload_url:
            raise ColabApiError(f"Drive resumable upload init returned no Location header for '{name}'.")

        if total == 0:
            fin = self._req("PUT", upload_url, headers={"Content-Length": "0"}, body=b"", timeout=60.0)
            if fin.status not in (200, 201):
                raise ColabApiError(f"Drive empty upload failed (HTTP {fin.status})", http_status=fin.status)
            return dict(fin.json() or {})

        # Resumable upload requires chunk sizes to be multiples of 256 KiB (except final chunk)
        aligned_chunk = max(256 * 1024, (chunk_bytes // (256 * 1024)) * (256 * 1024))
        offset = 0
        final_meta: dict[str, Any] = {}
        with src.open("rb") as fh:
            while offset < total:
                piece = fh.read(aligned_chunk)
                if not piece:
                    break
                end = offset + len(piece) - 1
                cr = f"bytes {offset}-{end}/{total}"
                resp = self._req(
                    "PUT",
                    upload_url,
                    headers={"Content-Range": cr, "Content-Length": str(len(piece))},
                    body=piece,
                    timeout=300.0,
                )
                if resp.status == 308:
                    offset += len(piece)
                    continue
                if resp.status in (200, 201):
                    final_meta = dict(resp.json() or {})
                    offset += len(piece)
                    break
                raise ColabApiError(
                    f"Drive upload failed for '{name}' at {cr} (HTTP {resp.status}): {mask_secrets(resp.text()[:300])}",
                    http_status=resp.status,
                )

        remote_size = int(final_meta.get("size") or 0)
        if remote_size != total:
            raise ColabApiError(
                f"Drive upload verification failed for '{name}': remote size {remote_size} != local size {total}"
            )
        return final_meta


# ---------------------------------------------------------------------------
# Cross-Platform Browser Opener, Packaging & Remote Execution Driver Generator
# ---------------------------------------------------------------------------


_CUSTOM_URL_OPENER: Callable[[str], bool] | None = None


def register_url_opener(opener: Callable[[str], bool] | None) -> None:
    """Register a custom URL opener callback (used by the native Android APK Intent bridge)."""
    global _CUSTOM_URL_OPENER
    _CUSTOM_URL_OPENER = opener


def open_url_cross_platform(url: str) -> bool:
    """Open ``url`` in the user's browser across Android APK, Windows, macOS, Linux, WSL, and Termux."""
    if _CUSTOM_URL_OPENER is not None:
        try:
            if _CUSTOM_URL_OPENER(url):
                return True
        except Exception:
            pass

    is_android = bool(
        os.environ.get("MV_RESTORE_ANDROID_APK") == "1"
        or os.environ.get("ANDROID_ROOT")
        or os.environ.get("ANDROID_DATA")
        or os.environ.get("TERMUX_VERSION")
        or Path("/system/build.prop").is_file()
    )
    if is_android:
        for cmd in (
            ["termux-open-url", url],
            ["am", "start", "-a", "android.intent.action.VIEW", "-d", url],
        ):
            if shutil.which(cmd[0]):
                try:
                    subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                    return True
                except OSError:
                    pass
    if os.environ.get("WSL_DISTRO_NAME"):
        for cmd in (
            ["wslview", url],
            ["cmd.exe", "/c", "start", "", url],
        ):
            if shutil.which(cmd[0]):
                try:
                    subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                    return True
                except OSError:
                    pass
    try:
        return bool(webbrowser.open(url))
    except Exception:
        return False


def build_pipeline_tarball(pipeline_dir: str | Path | None = None) -> bytes:
    """Pack all ``pipeline/*.py`` modules cleanly into an in-memory ``.tar.gz`` archive.

    Works seamlessly whether running from a source checkout, a standalone ``.pyz`` zipapp
    executable, or a PyInstaller-frozen native executable (``sys._MEIPASS``).
    """
    entries: list[tuple[str, bytes]] = []

    if pipeline_dir is not None:
        pkg_dir = Path(pipeline_dir)
        for path in sorted(p for p in pkg_dir.glob("*.py") if p.is_file()):
            entries.append((f"pipeline/{path.name}", path.read_bytes()))
    else:
        candidates: list[Path] = [Path(__file__).resolve().parent]
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            candidates.append(Path(meipass) / "pipeline")
        for cand in candidates:
            if cand.is_dir():
                found = sorted(p for p in cand.glob("*.py") if p.is_file())
                if found:
                    entries = [(f"pipeline/{p.name}", p.read_bytes()) for p in found]
                    break

        if not entries:
            loader = globals().get("__loader__")
            archive_path: str | None = None
            if isinstance(loader, zipimport.zipimporter):
                archive_path = loader.archive
            elif hasattr(loader, "archive") and isinstance(getattr(loader, "archive"), str):
                archive_path = str(getattr(loader, "archive"))
            if archive_path and Path(archive_path).is_file():
                with zipfile.ZipFile(archive_path, "r") as zf:
                    names = sorted(
                        n
                        for n in zf.namelist()
                        if n.startswith("pipeline/") and n.endswith(".py") and n.count("/") == 1
                    )
                    for name in names:
                        entries.append((name, zf.read(name)))

    if not entries:
        raise FileNotFoundError(
            f"No pipeline/*.py files found (pipeline_dir={pipeline_dir!r}, __file__={__file__!r})"
        )

    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        for arcname, raw in entries:
            info = tarfile.TarInfo(name=arcname)
            info.size = len(raw)
            info.mode = 0o644
            info.uid = 0
            info.gid = 0
            info.uname = ""
            info.gname = ""
            tf.addfile(info, io.BytesIO(raw))
    return buf.getvalue()


def generate_remote_driver_script() -> str:
    """Generate the self-contained Python driver executed inside the remote Colab GPU kernel."""
    return r'''#!/usr/bin/env python3
"""Remote Colab API execution driver for Video Restoration Pipeline v2.2.0."""

from __future__ import annotations

import io
import json
import os
import shutil
import sys
import tarfile
import time
import traceback
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

CONTENT_ROOT = Path("/content")
PACKAGE_ROOT = CONTENT_ROOT / "video_pipeline"
BUNDLE_PATH = CONTENT_ROOT / "video_pipeline_bundle.tar.gz"
JOB_JSON_PATH = CONTENT_ROOT / "video_pipeline_job.json"
LOG_PATH = CONTENT_ROOT / "video_pipeline_job.log"
STATUS_PATH = CONTENT_ROOT / "video_pipeline_job_status.json"
DRIVE_TOKEN_PATH = CONTENT_ROOT / ".drive_access_token"
WORK_ROOT = CONTENT_ROOT / "api_work"


class _TeeStream:
    def __init__(self, orig: Any, log_fh: Any) -> None:
        self._orig = orig
        self._log = log_fh

    def write(self, s: str) -> int:
        if not s:
            return 0
        try:
            self._orig.write(s)
            self._orig.flush()
        except Exception:
            pass
        self._log.write(s)
        self._log.flush()
        return len(s)

    def flush(self) -> None:
        try:
            self._orig.flush()
        except Exception:
            pass
        self._log.flush()


def _write_status(state: dict[str, Any]) -> None:
    state["updated_at_utc"] = datetime.now(timezone.utc).isoformat()
    tmp = STATUS_PATH.with_name(STATUS_PATH.name + ".tmp")
    tmp.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, STATUS_PATH)


def _unpack_bundle() -> None:
    if PACKAGE_ROOT.exists():
        shutil.rmtree(PACKAGE_ROOT)
    PACKAGE_ROOT.mkdir(parents=True, exist_ok=True)
    with tarfile.open(BUNDLE_PATH, mode="r:gz") as tf:
        for member in tf.getmembers():
            if not member.name.startswith("pipeline/") or ".." in member.name:
                continue
            tf.extract(member, path=PACKAGE_ROOT)
    if str(PACKAGE_ROOT) not in sys.path:
        sys.path.insert(0, str(PACKAGE_ROOT))


def _read_drive_token() -> str:
    if not DRIVE_TOKEN_PATH.is_file():
        raise RuntimeError("Missing /content/.drive_access_token for Drive API sync.")
    return DRIVE_TOKEN_PATH.read_text(encoding="utf-8").strip()


def _select_drive_inputs(drive_client: Any, work_dir: str, input_spec: str) -> list[dict[str, Any]]:
    media = drive_client.list_media_files(work_dir)
    if not media:
        raise FileNotFoundError(f"No video files found in Google Drive folder: {work_dir}")
    raw = str(input_spec or "").strip()
    low = raw.lower()
    if low == "batch_all":
        return media
    if low == "auto_latest_prepped":
        cands = [m for m in media if Path(m["name"]).stem.lower().endswith("_prepped")]
        if not cands:
            raise FileNotFoundError(f"No '*_prepped.*' video found in Drive folder {work_dir}")
        cands.sort(key=lambda m: str(m.get("modifiedTime") or ""), reverse=True)
        return [cands[0]]
    if low == "auto_latest_output":
        cands = [
            m for m in media
            if any(t in Path(m["name"]).stem.lower() for t in ("_h265_10bit", "_h264_compat", "_prores_422_hq"))
        ]
        if not cands:
            raise FileNotFoundError(f"No final output video found in Drive folder {work_dir}")
        cands.sort(key=lambda m: str(m.get("modifiedTime") or ""), reverse=True)
        return [cands[0]]
    if low == "auto_latest_cleaned":
        cands = [
            m for m in media
            if Path(m["name"]).stem.lower().endswith(("_cleaned", "_trimmed", "_prepped"))
        ]
        if not cands:
            raise FileNotFoundError(f"No '*_cleaned/_trimmed/_prepped.*' video found in Drive folder {work_dir}")
        cands.sort(key=lambda m: str(m.get("modifiedTime") or ""), reverse=True)
        return [cands[0]]

    tokens = [raw]
    if "," in raw and not any(m["name"] == raw for m in media):
        tokens = [t.strip() for t in raw.split(",") if t.strip()]

    chosen: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for tok in tokens:
        idx_s = tok[1:].strip() if tok.startswith("#") else tok
        match = None
        if idx_s.isdigit():
            idx = int(idx_s)
            if 1 <= idx <= len(media):
                match = media[idx - 1]
        if match is None:
            for m in media:
                if m["name"].lower() == tok.lower() or Path(m["name"]).stem.lower() == tok.lower():
                    match = m
                    break
        if match is None:
            avail = ", ".join(f"[{i}] {m['name']}" for i, m in enumerate(media, 1))
            raise FileNotFoundError(f"Input {tok!r} not found in Google Drive '{work_dir}'. Available: {avail}")
        if match["id"] not in seen_ids:
            seen_ids.add(match["id"])
            chosen.append(match)
    return chosen


def _sync_drive_resume_chunks_down(
    drive_client: Any,
    work_folder_id: str,
    run_id: str,
    local_chunks_dir: Path,
) -> int:
    chunks_root_meta = drive_client.find_child(
        work_folder_id, "chunks", mime_type="application/vnd.google-apps.folder"
    )
    if not chunks_root_meta:
        return 0
    run_dir_meta = drive_client.find_child(
        str(chunks_root_meta["id"]), run_id, mime_type="application/vnd.google-apps.folder"
    )
    if not run_dir_meta:
        return 0
    local_chunks_dir.mkdir(parents=True, exist_ok=True)
    downloaded = 0
    for entry in drive_client.list_folder(str(run_dir_meta["id"])):
        name = str(entry.get("name") or "")
        if name == "manifest.json" or (name.startswith("chunk_") and name.endswith(".mp4")):
            dst = local_chunks_dir / name
            exp_size = int(entry.get("size") or 0)
            if dst.is_file() and exp_size > 0 and dst.stat().st_size == exp_size:
                continue
            drive_client.download_file(str(entry["id"]), dst, expected_size=exp_size or None)
            downloaded += 1
    return downloaded


def main() -> int:
    log_fh = LOG_PATH.open("w", encoding="utf-8", buffering=1)
    orig_out, orig_err = sys.stdout, sys.stderr
    sys.stdout = _TeeStream(orig_out, log_fh)  # type: ignore[assignment]
    sys.stderr = _TeeStream(orig_err, log_fh)  # type: ignore[assignment]

    status: dict[str, Any] = {
        "state": "running",
        "started_at_utc": datetime.now(timezone.utc).isoformat(),
        "completed_chunks": [],
        "outputs": [],
        "drive_verified_outputs": [],
        "error": "",
    }
    _write_status(status)

    try:
        _unpack_bundle()
        job = json.loads(JOB_JSON_PATH.read_text(encoding="utf-8"))
        storage_mode = str(job.get("storage_mode") or "drive")
        kind = str(job.get("kind") or "pipeline")
        quota_project = str(job.get("quota_project") or "")
        drive_work_dir = str(job.get("drive_work_dir") or "MyDrive/upscale")

        from pipeline.colab_api import DriveRestClient
        from pipeline.runner import (
            configure_pipeline,
            init_workspace,
            install_models,
            list_or_clean_checkpoints,
            run_audio_tool,
            run_comparison_tool,
            run_dvd_tool,
            run_mv_cleanup_tool,
            run_pipeline,
            run_source_toolbox,
        )

        WORK_ROOT.mkdir(parents=True, exist_ok=True)
        drive_client: DriveRestClient | None = None
        drive_work_folder_id = ""
        if storage_mode == "drive":
            drive_client = DriveRestClient(_read_drive_token, quota_project=quota_project)
            drive_work_folder_id = drive_client.ensure_folder_path(drive_work_dir, create=True)
            print(f"[Drive API] Connected to '{drive_work_dir}' (folder_id={drive_work_folder_id})")

        init_workspace(
            work_dir=WORK_ROOT,
            gpu_profile=str(job.get("gpu_profile") or "auto"),
            mount_drive=False,
        )

        if kind == "pipeline":
            params = dict(job.get("pipeline_params") or {})
            input_spec = str(params.get("input_video") or "1")

            if drive_client is not None:
                selected = _select_drive_inputs(drive_client, drive_work_dir, input_spec)
                downloaded_names: list[str] = []
                for item in selected:
                    dst = WORK_ROOT / str(item["name"])
                    exp_sz = int(item.get("size") or 0)
                    if not (dst.is_file() and exp_sz > 0 and dst.stat().st_size == exp_sz):
                        print(f"[Drive API] Downloading input '{item['name']}' ({exp_sz:,} bytes)...")
                        drive_client.download_file(str(item["id"]), dst, expected_size=exp_sz or None)
                    downloaded_names.append(dst.name)
                params["input_video"] = ",".join(downloaded_names)

            params["work_dir"] = str(WORK_ROOT)
            params["auto_disconnect"] = False  # Handled safely by local controller after verification

            session = configure_pipeline(**params)

            # Pull existing resume chunks from Google Drive before running
            if drive_client is not None:
                all_sessions = list(session.batch_sessions) if session.batch_sessions else [session]
                for sub in all_sessions:
                    n_dl = _sync_drive_resume_chunks_down(
                        drive_client, drive_work_folder_id, sub.run_id, sub.chunks_dir
                    )
                    if n_dl:
                        print(f"[Drive API] Pulled {n_dl} existing resume checkpoint file(s) for {sub.run_id}")

            install_models(session)

            # Per-chunk & final-output sync hooks
            drive_chunk_folder_cache: dict[str, str] = {}

            def _get_drive_run_folder(run_id: str) -> str:
                assert drive_client is not None
                if run_id not in drive_chunk_folder_cache:
                    drive_chunk_folder_cache[run_id] = drive_client.ensure_folder_path(
                        f"{drive_work_dir}/chunks/{run_id}", create=True
                    )
                return drive_chunk_folder_cache[run_id]

            def _on_chunk_saved(chunk_path: Path, idx: int, total: int, run_id: str) -> None:
                rel_chunk = str(chunk_path).lstrip("/")
                entry = {
                    "run_id": run_id,
                    "chunk_idx": idx,
                    "total_chunks": total,
                    "remote_path": rel_chunk,
                    "filename": chunk_path.name,
                    "size_bytes": chunk_path.stat().st_size,
                    "manifest_remote_path": str(chunk_path.parent / "manifest.json").lstrip("/"),
                }
                if drive_client is not None:
                    folder_id = _get_drive_run_folder(run_id)
                    print(f"[Drive API] Uploading verified chunk {chunk_path.name} -> {drive_work_dir}/chunks/{run_id}/ ...")
                    drive_client.upload_file_resumable(chunk_path, folder_id, chunk_path.name)
                    manifest_p = chunk_path.parent / "manifest.json"
                    if manifest_p.is_file():
                        drive_client.upload_file_resumable(manifest_p, folder_id, "manifest.json")
                    entry["drive_uploaded"] = True
                status["completed_chunks"].append(entry)
                _write_status(status)

            def _on_output_saved(final_path: Path, run_id: str) -> None:
                out_size = final_path.stat().st_size
                out_entry: dict[str, Any] = {
                    "run_id": run_id,
                    "remote_path": str(final_path).lstrip("/"),
                    "filename": final_path.name,
                    "size_bytes": out_size,
                }
                if drive_client is not None:
                    print(f"[Drive API] Uploading final output {final_path.name} ({out_size:,} bytes) -> {drive_work_dir}/ ...")
                    meta = drive_client.upload_file_resumable(final_path, drive_work_folder_id, final_path.name)
                    out_entry["drive_file_id"] = str(meta.get("id") or "")
                    out_entry["drive_verified"] = True
                    status["drive_verified_outputs"].append(out_entry)
                    print(f"[Drive API] Verified on Google Drive: {final_path.name} (id={out_entry['drive_file_id']})")
                status["outputs"].append(out_entry)
                _write_status(status)

            run_pipeline(
                session,
                allow_auto_install=False,
                on_chunk_saved=_on_chunk_saved,
                on_output_saved=_on_output_saved,
            )

        elif kind == "tool":
            tool_name = str(job.get("tool_name") or "")
            tparams = dict(job.get("tool_params") or {})

            # Pull required input files from Google Drive if in drive mode
            if drive_client is not None and tool_name in ("source", "mv", "compare", "audio", "dvd"):
                if tool_name == "dvd":
                    src_spec = str(tparams.get("source_path") or "auto_find_dvd").strip()
                    entries = drive_client.list_folder(drive_work_folder_id)
                    picked_dvd = None
                    if not src_spec or src_spec.lower() == "auto_find_dvd":
                        for ent in entries:
                            ename = str(ent.get("name") or "")
                            if ename.upper() == "VIDEO_TS" and ent.get("mimeType") == "application/vnd.google-apps.folder":
                                picked_dvd = ent
                                break
                            if ename.lower().endswith((".iso", ".img")):
                                picked_dvd = ent
                                break
                    else:
                        for ent in entries:
                            if str(ent.get("name") or "").lower() == src_spec.lower():
                                picked_dvd = ent
                                break
                    if picked_dvd is not None:
                        if picked_dvd.get("mimeType") == "application/vnd.google-apps.folder":
                            vts_dir = WORK_ROOT / str(picked_dvd["name"])
                            vts_dir.mkdir(parents=True, exist_ok=True)
                            for child in drive_client.list_folder(str(picked_dvd["id"])):
                                if child.get("mimeType") == "application/vnd.google-apps.folder":
                                    continue
                                drive_client.download_file(
                                    str(child["id"]),
                                    vts_dir / str(child["name"]),
                                    expected_size=int(child.get("size") or 0) or None,
                                )
                            tparams["source_path"] = str(vts_dir)
                        else:
                            dst = WORK_ROOT / str(picked_dvd["name"])
                            drive_client.download_file(
                                str(picked_dvd["id"]),
                                dst,
                                expected_size=int(picked_dvd.get("size") or 0) or None,
                            )
                            tparams["source_path"] = dst.name
                else:
                    for key in ("input_video", "before_video", "after_video", "external_audio"):
                        val = str(tparams.get(key) or "").strip()
                        if not val:
                            continue
                        if key == "external_audio":
                            found = drive_client.find_child(drive_work_folder_id, val)
                            if found:
                                dst = WORK_ROOT / str(found["name"])
                                drive_client.download_file(
                                    str(found["id"]),
                                    dst,
                                    expected_size=int(found.get("size") or 0) or None,
                                )
                                tparams[key] = dst.name
                            continue
                        picked = _select_drive_inputs(drive_client, drive_work_dir, val)[0]
                        dst = WORK_ROOT / str(picked["name"])
                        exp_sz = int(picked.get("size") or 0)
                        if not (dst.is_file() and exp_sz > 0 and dst.stat().st_size == exp_sz):
                            drive_client.download_file(str(picked["id"]), dst, expected_size=exp_sz or None)
                        tparams[key] = dst.name

            before_files = {p.resolve() for p in WORK_ROOT.rglob("*") if p.is_file()}

            if tool_name == "source":
                run_source_toolbox(WORK_ROOT, **tparams)
            elif tool_name == "mv":
                run_mv_cleanup_tool(WORK_ROOT, **tparams)
            elif tool_name == "dvd":
                run_dvd_tool(WORK_ROOT, **tparams)
            elif tool_name == "compare":
                tparams.setdefault("display_inline", False)
                run_comparison_tool(WORK_ROOT, **tparams)
            elif tool_name == "audio":
                run_audio_tool(WORK_ROOT, **tparams)
            elif tool_name == "checkpoints":
                list_or_clean_checkpoints(WORK_ROOT, **tparams)
            else:
                raise ValueError(f"Unsupported remote tool: {tool_name!r}")

            after_files = sorted(
                p for p in WORK_ROOT.rglob("*") if p.is_file() and p.resolve() not in before_files
            )
            for out_p in after_files:
                rel_sub = out_p.relative_to(WORK_ROOT).as_posix()
                out_entry = {
                    "run_id": f"tool_{tool_name}",
                    "remote_path": str(out_p).lstrip("/"),
                    "rel_path": rel_sub,
                    "filename": out_p.name,
                    "size_bytes": out_p.stat().st_size,
                }
                if drive_client is not None:
                    sub_dir = out_p.parent.relative_to(WORK_ROOT).as_posix()
                    target_drive_dir = drive_work_dir if sub_dir in ("", ".") else f"{drive_work_dir}/{sub_dir}"
                    fid = drive_client.ensure_folder_path(target_drive_dir, create=True)
                    meta = drive_client.upload_file_resumable(out_p, fid, out_p.name)
                    out_entry["drive_file_id"] = str(meta.get("id") or "")
                    out_entry["drive_verified"] = True
                    status["drive_verified_outputs"].append(out_entry)
                status["outputs"].append(out_entry)
            _write_status(status)
        else:
            raise ValueError(f"Unknown remote job kind: {kind!r}")

        status["state"] = "succeeded"
        status["finished_at_utc"] = datetime.now(timezone.utc).isoformat()
        _write_status(status)
        print("\n[REMOTE DRIVER] Job completed successfully.")
        return 0

    except Exception as exc:
        tb = traceback.format_exc()
        print(f"\n[REMOTE DRIVER ERROR] {exc}\n{tb}")
        status["state"] = "failed"
        status["error"] = f"{type(exc).__name__}: {exc}"
        status["traceback"] = tb[-4000:]
        status["finished_at_utc"] = datetime.now(timezone.utc).isoformat()
        _write_status(status)
        return 1
    finally:
        # Always wipe short-lived Drive access token file on exit
        try:
            DRIVE_TOKEN_PATH.unlink(missing_ok=True)
        except OSError:
            pass
        sys.stdout, sys.stderr = orig_out, orig_err
        log_fh.close()


if __name__ == "__main__":
    raise SystemExit(main())
'''


# ---------------------------------------------------------------------------
# High-Level Local Orchestrator (Launch, Monitor, Sync, Attach, Safe Teardown)
# ---------------------------------------------------------------------------


def _jobs_dir(config_dir: Path | None = None) -> Path:
    d = (config_dir or default_config_dir()) / "jobs"
    d.mkdir(parents=True, exist_ok=True)
    return d


def save_job_record(record: RemoteJobRecord, *, config_dir: Path | None = None) -> Path:
    path = _jobs_dir(config_dir) / f"{sanitize_filename_tag(record.job_id)}.json"
    _write_private_json(path, record.to_dict())
    return path


def load_job_record(job_id: str, *, config_dir: Path | None = None) -> RemoteJobRecord:
    jdir = _jobs_dir(config_dir)
    if job_id == "latest":
        candidates = sorted(jdir.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
        if not candidates:
            raise FileNotFoundError(f"No saved Colab API jobs found in {jdir}")
        path = candidates[0]
    else:
        path = jdir / f"{sanitize_filename_tag(job_id)}.json"
        if not path.is_file():
            raise FileNotFoundError(f"Colab API job record not found: {path}")
    return RemoteJobRecord.from_dict(json.loads(path.read_text(encoding="utf-8")))


def _push_drive_access_token(proxy: JupyterRuntimeClient, api: ColabApiClient) -> float:
    """Push ONLY a short-lived OAuth access token to ``/content/.drive_access_token`` (mode 0600)."""
    token = api.ensure_access_token()
    proxy.upload_text(token, REMOTE_DRIVE_TOKEN_REL)
    return time.monotonic()


def launch_remote_job(
    api: ColabApiClient,
    runtime: ColabRuntime,
    job_payload: dict[str, Any],
    *,
    storage_mode: str = "drive",
    local_input_files: Sequence[Path] = (),
    local_dir: Path | None = None,
    download_dir: Path | None = None,
    auto_disconnect: bool = True,
    pipeline_dir: Path | None = None,
    config_dir: Path | None = None,
    proxy: JupyterRuntimeClient | None = None,
) -> tuple[RemoteJobRecord, JupyterRuntimeClient]:
    """Upload code/inputs, push short-lived token (if Drive mode), and launch detached remote driver."""
    rt_proxy = proxy or JupyterRuntimeClient(api, runtime)

    print("[Upload] Bundling pipeline/*.py modules...")
    tar_bytes = build_pipeline_tarball(pipeline_dir)
    rt_proxy.upload_bytes(tar_bytes, REMOTE_BUNDLE_REL)

    if storage_mode == "local":
        rt_proxy.ensure_remote_dir(REMOTE_WORK_ROOT.lstrip("/"))
        for src in local_input_files:
            remote_dst = f"{REMOTE_WORK_ROOT.lstrip('/')}/{src.name}"
            size = src.stat().st_size
            print(f"[Upload] Uploading local file '{src.name}' ({format_bytes(size)}) -> /{remote_dst} ...")
            rt_proxy.upload_file(src, remote_dst)

        # Upload any existing local chunk checkpoints so interrupted runs resume cleanly
        if local_dir is not None:
            chunks_root = local_dir / "chunks"
            if chunks_root.is_dir():
                for run_dir in sorted(chunks_root.iterdir()):
                    if not run_dir.is_dir():
                        continue
                    for ck in sorted(run_dir.iterdir()):
                        if ck.is_file() and (
                            ck.name == "manifest.json" or (ck.name.startswith("chunk_") and ck.name.endswith(".mp4"))
                        ):
                            rem_ck = f"{REMOTE_WORK_ROOT.lstrip('/')}/chunks/{run_dir.name}/{ck.name}"
                            print(f"[Resume Upload] Syncing local checkpoint {run_dir.name}/{ck.name}...")
                            rt_proxy.upload_file(ck, rem_ck)

    if storage_mode == "drive":
        _push_drive_access_token(rt_proxy, api)

    rt_proxy.upload_text(json.dumps(job_payload, indent=2), REMOTE_JOB_JSON_REL)
    rt_proxy.upload_text(generate_remote_driver_script(), REMOTE_DRIVER_REL)

    kernel_id = rt_proxy.create_kernel("python3")
    launch_code = (
        "import os, runpy\n"
        f"if os.path.exists('/{REMOTE_DRIVE_TOKEN_REL}'):\n"
        f"    try: os.chmod('/{REMOTE_DRIVE_TOKEN_REL}', 0o600)\n"
        "    except OSError: pass\n"
        f"runpy.run_path('/{REMOTE_DRIVER_REL}', run_name='__main__')\n"
    )
    rt_proxy.launch_detached_cell(kernel_id, launch_code)

    job_id = f"{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}"
    record = RemoteJobRecord(
        job_id=job_id,
        kind=str(job_payload.get("kind") or "pipeline"),
        runtime_name=runtime.name,
        accelerator=runtime.runtime_spec.accelerator,
        kernel_id=kernel_id,
        storage_mode=storage_mode,
        work_dir=str(job_payload.get("drive_work_dir") or "MyDrive/upscale"),
        local_dir=str(local_dir or ""),
        download_dir=str(download_dir or ""),
        auto_disconnect=auto_disconnect,
        created_at_utc=datetime.now(timezone.utc).isoformat(),
        spec_summary=runtime.runtime_spec.label,
    )
    save_job_record(record, config_dir=config_dir)
    print(f"[Launched] Job ID: {record.job_id} | Runtime: {runtime.name} ({runtime.runtime_spec.label})")
    print(f"[Tip] If disconnected, re-attach anytime with: python -m pipeline.colab_api attach {record.job_id}")
    return record, rt_proxy


def monitor_remote_job(
    api: ColabApiClient,
    record: RemoteJobRecord,
    *,
    proxy: JupyterRuntimeClient | None = None,
    poll_interval_sec: float = 5.0,
    drive_token_refresh_sec: float = 2400.0,
    stream_output: bool = True,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> dict[str, Any]:
    """Tail remote logs, rotate short-lived tokens, sync checkpoints/outputs, and safely teardown."""
    if proxy is None:
        rt = api.get_runtime(record.runtime_name)
        rt_proxy = JupyterRuntimeClient(api, rt)
    else:
        rt_proxy = proxy

    log_offset = 0
    synced_chunks: set[str] = set()
    downloaded_outputs: list[Path] = []
    last_drive_push = time.monotonic()
    last_status: dict[str, Any] = {}
    local_root = Path(record.local_dir).expanduser() if record.local_dir else None
    dl_root = Path(record.download_dir).expanduser() if record.download_dir else local_root

    def _sync_local_chunks(status_obj: dict[str, Any]) -> None:
        if record.storage_mode != "local" or local_root is None:
            return
        for ck in status_obj.get("completed_chunks") or []:
            rem_path = str(ck.get("remote_path") or "")
            run_id = str(ck.get("run_id") or "run")
            fname = str(ck.get("filename") or Path(rem_path).name)
            if not rem_path or rem_path in synced_chunks:
                continue
            dst = local_root / "chunks" / run_id / fname
            exp_sz = int(ck.get("size_bytes") or 0) or None
            print(f"\n[Local Checkpoint Sync] Downloading {run_id}/{fname}...")
            rt_proxy.download_file(rem_path, dst, expected_size=exp_sz)
            manifest_rem = str(ck.get("manifest_remote_path") or "")
            if manifest_rem:
                try:
                    rt_proxy.download_file(manifest_rem, local_root / "chunks" / run_id / "manifest.json", resume=False)
                except Exception:
                    pass
            synced_chunks.add(rem_path)

    try:
        while True:
            # 1. Refresh Colab runtime proxy token proactively before 1-hour expiry
            rt_proxy.ensure_fresh_connection(force=False)

            # 2. Refresh short-lived Drive access token every ~40 min during long Drive-mode runs
            if record.storage_mode == "drive" and (time.monotonic() - last_drive_push) >= drive_token_refresh_sec:
                try:
                    last_drive_push = _push_drive_access_token(rt_proxy, api)
                except Exception as exc:
                    print(f"\n[Warning] Failed refreshing remote Drive token: {exc}")

            # 3. Tail new bytes of remote job log
            try:
                new_bytes, log_offset = rt_proxy.read_remote_bytes(record.remote_log_rel, start_byte=log_offset)
                if new_bytes and stream_output:
                    sys.stdout.write(new_bytes.decode("utf-8", errors="replace"))
                    sys.stdout.flush()
            except ColabApiError:
                pass

            # 4. Read remote structured job status JSON
            try:
                st_bytes, _ = rt_proxy.read_remote_bytes(record.remote_status_rel, start_byte=0)
                if st_bytes:
                    last_status = json.loads(st_bytes.decode("utf-8", errors="replace"))
            except Exception:
                pass

            _sync_local_chunks(last_status)

            state = str(last_status.get("state") or "")
            if state in ("succeeded", "failed"):
                # Drain any trailing log bytes
                try:
                    tail, log_offset = rt_proxy.read_remote_bytes(record.remote_log_rel, start_byte=log_offset)
                    if tail and stream_output:
                        sys.stdout.write(tail.decode("utf-8", errors="replace"))
                        sys.stdout.flush()
                except Exception:
                    pass
                break

            # Detect unexpected kernel death / runtime disappearance
            kinfo = rt_proxy.get_kernel(record.kernel_id)
            if kinfo is None:
                raise ColabApiError(
                    f"Remote kernel {record.kernel_id} disappeared before job finished (runtime may have been reclaimed)."
                )
            if kinfo.get("execution_state") == "idle" and state == "running":
                # Re-read status once more to avoid race right as driver exits
                sleep_fn(1.0)
                st_bytes, _ = rt_proxy.read_remote_bytes(record.remote_status_rel, start_byte=0)
                if st_bytes:
                    last_status = json.loads(st_bytes.decode("utf-8", errors="replace"))
                    if last_status.get("state") in ("succeeded", "failed"):
                        break
                raise ColabApiError(
                    "Remote kernel returned to idle while job status was still 'running'. "
                    "Inspect the log above for OOM / SIGKILL."
                )

            sleep_fn(poll_interval_sec)

        # Finalize downloads / verification
        final_state = str(last_status.get("state") or "failed")
        outputs_verified = False

        if final_state == "succeeded":
            _sync_local_chunks(last_status)
            outputs = list(last_status.get("outputs") or [])
            local_ok = True
            if record.storage_mode == "local" or dl_root is not None:
                target_dir = dl_root or Path.cwd()
                target_dir.mkdir(parents=True, exist_ok=True)
                for out in outputs:
                    rem = str(out.get("remote_path") or "")
                    rel_sub = str(out.get("rel_path") or out.get("filename") or Path(rem).name)
                    exp_sz = int(out.get("size_bytes") or 0) or None
                    dst = target_dir / rel_sub
                    print(f"[Download] Pulling verified output '{rel_sub}' -> {dst} ...")
                    rt_proxy.download_file(rem, dst, expected_size=exp_sz)
                    downloaded_outputs.append(dst)
                local_ok = len(downloaded_outputs) >= len(outputs) and (
                    all(p.is_file() and p.stat().st_size > 0 for p in downloaded_outputs)
                )
            drive_ok_flag = True
            if record.storage_mode == "drive":
                drive_ok = list(last_status.get("drive_verified_outputs") or [])
                drive_ok_flag = len(drive_ok) >= len(outputs) and all(
                    bool(o.get("drive_verified")) for o in drive_ok
                )
            outputs_verified = True if not outputs else (local_ok and drive_ok_flag)

        # Wipe remote short-lived Drive token file
        if record.storage_mode == "drive":
            try:
                rt_proxy.delete_remote_file(REMOTE_DRIVE_TOKEN_REL)
            except Exception:
                pass

        # Safe AUTO_DISCONNECT: delete runtime ONLY after verifying final output persistence
        disconnected = False
        if record.auto_disconnect and final_state == "succeeded" and outputs_verified:
            print(f"\n[AUTO_DISCONNECT] Output verified. Deleting runtime {record.runtime_name}...")
            api.delete_runtime(record.runtime_name)
            disconnected = True
            print(f"[OK] Runtime {record.runtime_name} deleted (compute-unit billing stopped).")
        elif record.auto_disconnect and final_state == "succeeded" and not outputs_verified:
            print(
                f"\n[AUTO_DISCONNECT ABORTED] Could not verify final output persistence! "
                f"Keeping runtime {record.runtime_name} alive so you can recover files."
            )
        elif not record.auto_disconnect:
            print(
                f"\n[Note] --keep-runtime active — runtime {record.runtime_name} is still running.\n"
                f"       Stop it when done to save compute units: python -m pipeline.colab_api stop --runtime {record.runtime_name}"
            )

        return {
            "job_id": record.job_id,
            "state": final_state,
            "status": last_status,
            "downloaded_outputs": [str(p) for p in downloaded_outputs],
            "outputs_verified": outputs_verified,
            "disconnected": disconnected,
        }

    except KeyboardInterrupt:
        print(
            f"\n[Detached] Local monitor interrupted — your remote job is STILL RUNNING on {record.runtime_name}.\n"
            f"  Re-attach: python -m pipeline.colab_api attach {record.job_id}\n"
            f"  Stop VM  : python -m pipeline.colab_api stop --runtime {record.runtime_name}"
        )
        raise


# ---------------------------------------------------------------------------
# Formatting Helpers & Guided Setup Wizard
# ---------------------------------------------------------------------------


def format_setup_guide() -> str:
    return "\n".join(
        [
            "=" * 72,
            "GOOGLE COLAB PUBLIC API — 3-STEP SETUP (WINDOWS / MACOS / LINUX)",
            "=" * 72,
            "1. Enable the official Colab API (and Drive API if using --storage drive)",
            "   in a free Google Cloud project (https://console.cloud.google.com/):",
            "     gcloud services enable colaboratory.googleapis.com drive.googleapis.com --project YOUR_PROJECT_ID",
            "   (Or enable 'Colaboratory API' and 'Google Drive API' in Cloud Console -> APIs & Services.)",
            "",
            "2. First-time account check (prevents HTTP 503):",
            "   Open https://colab.research.google.com/ once in your browser with the same",
            "   Google account so Colab Terms of Service are accepted.",
            "",
            "3. Authenticate (pick EITHER Option A or Option B):",
            "   Option A — Built-in PKCE OAuth2 (Recommended, works on Windows with ZERO gcloud):",
            "     a) Cloud Console -> APIs & Services -> Credentials -> Create Credentials ->",
            "        OAuth client ID -> Desktop app -> Download JSON (client_secret.json).",
            "        (Under OAuth consent screen, add yourself as a Test User or publish.)",
            "     b) Run:",
            "        python -m pipeline.colab_api auth --client-secrets client_secret.json --quota-project YOUR_PROJECT_ID",
            "",
            "   Option B — Reuse gcloud Application Default Credentials (ADC):",
            "     gcloud auth application-default login \\",
            "       --scopes=openid,https://www.googleapis.com/auth/cloud-platform,"
            "https://www.googleapis.com/auth/userinfo.email,"
            "https://www.googleapis.com/auth/colaboratory,"
            "https://www.googleapis.com/auth/drive",
            "     gcloud auth application-default set-quota-project YOUR_PROJECT_ID",
            "",
            "4. Verify eligible GPUs & start restoring:",
            "   python -m pipeline.colab_api specs",
            "   python -m pipeline.colab_api run --storage drive --input 1 --preset dvd_best_quality --gpu G4,A100,L4",
            "=" * 72,
        ]
    )


def format_specs_table(subscription: dict[str, Any], specs: Sequence[RuntimeSpec]) -> str:
    tier = (
        subscription.get("subscriptionTier")
        or subscription.get("tier")
        or subscription.get("subscriptionState")
        or "UNKNOWN"
    )
    lines = [
        "=" * 72,
        f"COLAB ACCOUNT & ELIGIBLE RUNTIME SPECS  (Tier: {tier})",
        "=" * 72,
        f"{'Variant':<14} {'Accelerator':<14} {'Shape':<16} {'Eligible':<10}",
        "-" * 72,
    ]
    for s in specs:
        var = s.key.variant.replace("VARIANT_", "")
        shp = "High-RAM" if s.key.shape == "SHAPE_HIGHMEM" else "Standard"
        elig = "YES" if s.eligible else "no"
        lines.append(f"{var:<14} {s.key.accelerator:<14} {shp:<16} {elig:<10}")
    lines.append("=" * 72)
    return "\n".join(lines)


def format_runtimes_table(runtimes: Sequence[ColabRuntime]) -> str:
    if not runtimes:
        return "No active Colab runtimes assigned to your account."
    lines = [
        "=" * 72,
        f"ACTIVE COLAB RUNTIMES ({len(runtimes)})",
        "=" * 72,
    ]
    for rt in runtimes:
        ttl_m = max(0, int(rt.connection_info.seconds_until_expiry() // 60))
        lines.append(f"  Name       : {rt.name}")
        lines.append(f"  Hardware   : {rt.runtime_spec.label} ({rt.runtime_spec.variant})")
        lines.append(f"  Token TTL  : ~{ttl_m} min (auto-refreshed via runtimes.get)")
        lines.append(f"  Browser URL: {rt.browser_url()}")
        lines.append("-" * 72)
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# CLI Argument Parser & Command Dispatch
# ---------------------------------------------------------------------------


def _build_cli_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m pipeline.colab_api",
        description=(
            "Official Google Colab Public API runner for Video Restoration Pipeline v2.2.0 "
            "(Windows / macOS / Linux, pure Python stdlib, GPU queue + fallback ladder, Drive & Local modes)."
        ),
    )
    parser.add_argument("--auth", choices=AUTH_MODE_OPTIONS, default="auto", help="Credential source (default: auto)")
    parser.add_argument("--quota-project", default="", help="GCP Quota Project ID (x-goog-user-project header)")
    parser.add_argument("--token-file", default="", help="Custom OAuth token JSON path")
    parser.add_argument("--config-dir", default="", help="Custom config/job state directory")

    # Also accept the global auth/project options AFTER any subcommand (without clobbering pre-subcommand values)
    common_sub = argparse.ArgumentParser(add_help=False)
    common_sub.add_argument("--auth", choices=AUTH_MODE_OPTIONS, default=argparse.SUPPRESS, help="Credential source (default: auto)")
    common_sub.add_argument("--quota-project", default=argparse.SUPPRESS, help="GCP Quota Project ID (x-goog-user-project header)")
    common_sub.add_argument("--token-file", default=argparse.SUPPRESS, help="Custom OAuth token JSON path")
    common_sub.add_argument("--config-dir", default=argparse.SUPPRESS, help="Custom config/job state directory")

    sub = parser.add_subparsers(dest="command", required=True)

    # 1. setup
    sub.add_parser("setup", parents=[common_sub], help="Print 3-step Colab API setup guide and test current credentials")

    # 2. auth
    p_auth = sub.add_parser("auth", parents=[common_sub], help="Sign in via OAuth 2.0 PKCE Desktop flow or verify ADC")
    p_auth.add_argument("--client-secrets", default="", help="Path to Google Cloud Desktop OAuth client_secret.json")
    p_auth.add_argument("--client-id", default="", help="OAuth 2.0 Client ID (if not passing --client-secrets)")
    p_auth.add_argument("--client-secret", default="", help="OAuth 2.0 Client Secret")
    p_auth.add_argument("--no-browser", action="store_true", help="Print auth URL and paste redirected code manually")
    p_auth.add_argument("--no-drive-scope", action="store_true", help="Request Colab scope only (skip Google Drive API scope)")

    # 3. specs
    sub.add_parser("specs", parents=[common_sub], help="Display Colab subscription tier and eligible GPU/CPU/TPU specs")

    # 4. runtimes
    sub.add_parser("runtimes", parents=[common_sub], help="List active Colab runtimes assigned to your account")

    # 5. acquire
    p_acq = sub.add_parser("acquire", parents=[common_sub], help="Acquire (or reuse) a GPU runtime using queue + fallback ladder")
    p_acq.add_argument("--gpu", default="auto", help="GPU priority ladder, e.g. 'auto', 'G4,A100,L4', 'L4', or 'NONE' (CPU)")
    p_acq.add_argument("--wait-minutes", type=float, default=15.0, help="Max minutes to queue/retry for a GPU (default: 15)")
    p_acq.add_argument("--standard-mem", action="store_true", help="Prefer Standard RAM instead of High-RAM where applicable")
    p_acq.add_argument("--no-reuse", action="store_true", help="Always allocate a fresh runtime instead of reusing an active one")
    p_acq.add_argument("--runtime-version", default="", help="Optional Colab runtime image version")

    # 6. stop
    p_stop = sub.add_parser("stop", parents=[common_sub], help="Delete one or all active Colab runtimes to stop compute-unit billing")
    p_stop.add_argument("--runtime", default="", help="Runtime resource name (e.g. runtimes/abc123)")
    p_stop.add_argument("--all", action="store_true", help="Delete ALL active runtimes on your account")

    # 7. drive-ls
    p_dls = sub.add_parser("drive-ls", parents=[common_sub], help="List videos in Google Drive work folder (zero GPU needed)")
    p_dls.add_argument("--work-dir", default="MyDrive/upscale", help="Google Drive folder path (default: MyDrive/upscale)")

    # 8. run (full v2.2.0 restoration & upscaling pipeline)
    p_run = sub.add_parser("run", parents=[common_sub], help="Run the full v2.2.0 restoration & upscaling pipeline via Colab API")
    p_run.add_argument("--input", required=True, help="Video filename, local path, Drive index ('1'), batch ('1,2' / 'batch_all'), or 'auto_latest_prepped'")
    p_run.add_argument("--storage", choices=STORAGE_MODE_OPTIONS, default="drive", help="Storage mode: 'drive' (Drive API) or 'local' (PC upload/download)")
    p_run.add_argument("--work-dir", default="MyDrive/upscale", help="Google Drive work folder for --storage drive")
    p_run.add_argument("--local-dir", default="./colab_api_output", help="Local checkpoint & output directory for --storage local")
    p_run.add_argument("--download-dir", default="", help="Optional local folder to ALSO download final output in --storage drive")
    p_run.add_argument("--gpu", default="auto", help="GPU ladder: 'auto', 'G4,A100,L4', 'L4,T4', etc.")
    p_run.add_argument("--wait-minutes", type=float, default=20.0, help="Max minutes to queue/retry for a GPU (default: 20)")
    p_run.add_argument("--runtime", default="", help="Attach directly to an existing runtime (e.g. runtimes/...)")
    p_run.add_argument("--no-reuse", action="store_true", help="Do not reuse an existing active runtime")
    p_run.add_argument("--standard-mem", action="store_true", help="Prefer Standard RAM instead of High-RAM")
    p_run.add_argument("--keep-runtime", action="store_true", help="Keep GPU runtime alive after verified completion (disables auto-disconnect)")
    p_run.add_argument("--dry-run", action="store_true", help="Validate config and print execution plan without calling Colab API")
    # PipelineConfig options (exact parity with Notebook Cell 5 / Stage 0)
    p_run.add_argument("--preset", choices=QUALITY_PRESET_OPTIONS, default="custom")
    p_run.add_argument("--target-res", choices=TARGET_RES_OPTIONS, default="auto_4K")
    p_run.add_argument("--upscaler", choices=UPSCALER_ENGINE_OPTIONS, default="flashvsr_plus")
    p_run.add_argument("--vsr-mode", choices=VSR_MODE_OPTIONS, default="turbo")
    p_run.add_argument("--temporal-compression", type=int, choices=TEMPORAL_COMPRESSION_OPTIONS, default=4)
    p_run.add_argument("--seedvr2-model", choices=SEEDVR2_ALLOWED_MODELS, default="seedvr2_ema_7b_sharp_fp8_e4m3fn_mixed_block35_fp16.safetensors")
    p_run.add_argument("--seedvr2-color-correction", choices=SEEDVR2_COLOR_CORRECTION_OPTIONS, default="lab")
    p_run.add_argument("--interp-engine", choices=INTERP_ENGINE_OPTIONS, default="gimm_vfi")
    p_run.add_argument("--interp-multi", type=int, choices=INTERP_MULTI_OPTIONS, default=2)
    p_run.add_argument("--export-format", choices=EXPORT_FORMAT_OPTIONS, default="h265_10bit")
    p_run.add_argument("--audio-mode", choices=AUDIO_MODE_OPTIONS, default="copy_original")
    p_run.add_argument("--film-grain", choices=FILM_GRAIN_OPTIONS, default="none")
    p_run.add_argument("--normalize-lufs", default="off", help="Optional EBU R128 loudness target: off, -14, -16, -23")
    p_run.add_argument("--chunk-seconds", type=int, default=30)
    p_run.add_argument("--test-seconds", type=int, default=0)
    p_run.add_argument("--test-start-time", default="0")
    p_run.add_argument("--use-deinterlace", action="store_true")
    p_run.add_argument("--gpu-profile", choices=GPU_PROFILE_OPTIONS, default="auto")

    # 9. tool (remote DVD / Source / MV / Comparison / Audio / Checkpoints)
    p_tool = sub.add_parser("tool", parents=[common_sub], help="Run a v2.2.0 restoration/diagnostic tool remotely (defaults to cheap CPU High-RAM)")
    p_tool.add_argument("tool_name", choices=REMOTE_TOOL_OPTIONS, help="Toolbox module to execute")
    p_tool.add_argument("--storage", choices=STORAGE_MODE_OPTIONS, default="drive")
    p_tool.add_argument("--work-dir", default="MyDrive/upscale")
    p_tool.add_argument("--local-dir", default="./colab_api_output")
    p_tool.add_argument("--download-dir", default="")
    p_tool.add_argument("--gpu", default="NONE", help="Accelerator for tool (default: NONE = cheap CPU High-RAM)")
    p_tool.add_argument("--wait-minutes", type=float, default=10.0)
    p_tool.add_argument("--runtime", default="", help="Reuse an existing runtime instead of allocating")
    p_tool.add_argument("--keep-runtime", action="store_true")
    p_tool.add_argument("--input", default="", help="Primary video / DVD path or Drive index")
    p_tool.add_argument("--action", default="", help="Tool action (e.g. inspect_only, auto_fix_all, apply_cleanup, list)")
    p_tool.add_argument("--params-json", default="{}", help="Additional keyword arguments as JSON object")
    p_tool.add_argument("--dry-run", action="store_true")

    # 10. attach
    p_att = sub.add_parser("attach", parents=[common_sub], help="Re-attach to an already-running detached Colab API job")
    p_att.add_argument("job_id", nargs="?", default="latest", help="Job ID (or 'latest')")
    p_att.add_argument("--poll-seconds", type=float, default=5.0)

    return parser


def _cmd_setup(args: argparse.Namespace) -> int:
    print(format_setup_guide())
    print("\nChecking current local credential status...")
    try:
        creds = load_credentials(
            auth_mode=args.auth,
            token_path=Path(args.token_file).expanduser() if args.token_file else None,
            quota_project=args.quota_project,
            auto_refresh=True,
        )
        print(f"[OK] Loaded credentials ({creds.source}) | email={creds.email or '(unknown)'}")
        print(f"     Quota project : {creds.quota_project or '(NOT SET — pass --quota-project or COLAB_QUOTA_PROJECT)'}")
        print(f"     Colab scope   : {'OK' if creds.has_scope(COLAB_SCOPE) else 'MISSING'}")
        print(f"     Drive scope   : {'OK' if creds.has_scope(DRIVE_SCOPE) else 'not granted (local mode still works)'}")
        api = ColabApiClient(creds)
        sub = api.get_subscription()
        specs = api.list_runtime_specs()
        print("\n" + format_specs_table(sub, specs))
        return 0
    except Exception as exc:
        print(f"[Not Ready Yet] {exc}")
        return 0


def _cmd_auth(args: argparse.Namespace) -> int:
    if args.auth == "adc":
        creds = load_credentials(auth_mode="adc", quota_project=args.quota_project, auto_refresh=True)
        print(f"[OK] Verified gcloud ADC credentials (quota_project={creds.quota_project or '(unset)'}).")
        return 0

    cid = str(args.client_id or "").strip()
    csec = str(args.client_secret or "").strip()
    qproj = str(args.quota_project or "").strip()
    if args.client_secrets:
        cid, csec, file_proj = parse_client_secrets_file(args.client_secrets)
        if not qproj and file_proj:
            qproj = file_proj
    if not cid:
        raise ValueError("Provide --client-secrets client_secret.json (or --client-id / --client-secret).")

    scopes = (COLAB_SCOPE, EMAIL_SCOPE) if args.no_drive_scope else DEFAULT_OAUTH_SCOPES
    token_path = Path(args.token_file).expanduser() if args.token_file else None
    creds = run_oauth_pkce_login(
        client_id=cid,
        client_secret=csec,
        quota_project=qproj,
        scopes=scopes,
        token_path=token_path,
        open_browser=not args.no_browser,
        manual_code_mode=args.no_browser,
    )
    print(f"[OK] Authenticated as {creds.email or '(account verified)'} -> saved token to {creds.token_path}")
    if creds.quota_project:
        print(f"     Quota project: {creds.quota_project}")
    else:
        print("     [Reminder] Set COLAB_QUOTA_PROJECT=<your-gcp-project-id> or pass --quota-project.")
    return 0


def _make_client(args: argparse.Namespace) -> ColabApiClient:
    creds = load_credentials(
        auth_mode=args.auth,
        token_path=Path(args.token_file).expanduser() if args.token_file else None,
        quota_project=args.quota_project,
        auto_refresh=True,
    )
    return ColabApiClient(creds)


def _cmd_specs(args: argparse.Namespace) -> int:
    api = _make_client(args)
    sub = api.get_subscription()
    specs = api.list_runtime_specs()
    print(format_specs_table(sub, specs))
    return 0


def _cmd_runtimes(args: argparse.Namespace) -> int:
    api = _make_client(args)
    runtimes = api.list_runtimes()
    print(format_runtimes_table(runtimes))
    return 0


def _cmd_acquire(args: argparse.Namespace) -> int:
    api = _make_client(args)
    policy = GpuAcquisitionPolicy(
        gpu_ladder=parse_gpu_ladder(args.gpu),
        high_mem=not args.standard_mem,
        wait_timeout_sec=max(10.0, float(args.wait_minutes) * 60.0),
        reuse_existing=not args.no_reuse,
        runtime_version=str(args.runtime_version or ""),
    )
    rt = api.acquire_runtime(policy, on_event=print)
    print("\n" + format_runtimes_table([rt]))
    print(f"Reuse this runtime with: --runtime {rt.name}")
    print(f"Stop when finished with: python -m pipeline.colab_api stop --runtime {rt.name}")
    return 0


def _cmd_stop(args: argparse.Namespace) -> int:
    api = _make_client(args)
    if args.all:
        runtimes = api.list_runtimes()
        if not runtimes:
            print("No active Colab runtimes to stop.")
            return 0
        for rt in runtimes:
            api.delete_runtime(rt.name)
            print(f"[Stopped] {rt.name} ({rt.runtime_spec.label})")
        return 0
    if not args.runtime:
        raise ValueError("Specify --runtime runtimes/<id> or --all.")
    api.delete_runtime(args.runtime)
    print(f"[Stopped] {args.runtime}")
    return 0


def _cmd_drive_ls(args: argparse.Namespace) -> int:
    api = _make_client(args)
    if not api.creds.has_scope(DRIVE_SCOPE):
        raise ColabAuthError(
            f"Current credentials do not include Google Drive scope ({DRIVE_SCOPE}). "
            "Re-authenticate without --no-drive-scope."
        )
    drive = DriveRestClient(api.ensure_access_token, quota_project=api.creds.quota_project)
    files = drive.list_media_files(args.work_dir)
    if not files:
        print(f"No video files found in Google Drive folder: {args.work_dir}")
        return 0
    print(f"Available videos in Google Drive '{args.work_dir}' (pass filename OR index e.g. --input 1):")
    for idx, f in enumerate(files, start=1):
        sz = format_bytes(int(f.get("size") or 0))
        name = str(f.get("name") or "")
        tag = " [PREPPED]" if Path(name).stem.lower().endswith("_prepped") else ""
        print(f"  [{idx}] {name}  ({sz}){tag}")
    return 0


def _build_pipeline_job_payload(args: argparse.Namespace, quota_project: str) -> tuple[dict[str, Any], list[Path]]:
    # Validate all PipelineConfig parameters locally BEFORE spending any GPU time!
    cfg = PipelineConfig(
        work_dir=REMOTE_WORK_ROOT,
        input_video=str(args.input),
        quality_preset=args.preset,
        target_res=args.target_res,
        upscaler_engine=args.upscaler,
        vsr_mode=args.vsr_mode,
        temporal_compression=int(args.temporal_compression),
        seedvr2_model=args.seedvr2_model,
        seedvr2_color_correction=args.seedvr2_color_correction,
        interp_engine=args.interp_engine,
        interp_multi=int(args.interp_multi),
        export_format=args.export_format,
        audio_mode=args.audio_mode,
        film_grain=args.film_grain,
        use_deinterlace=bool(args.use_deinterlace),
        chunk_seconds=int(args.chunk_seconds),
        test_seconds=int(args.test_seconds),
        test_start_time=str(args.test_start_time),
        gpu_profile=args.gpu_profile,
        auto_disconnect=False,
    ).with_preset_applied()

    local_files: list[Path] = []
    remote_input_spec = str(args.input)
    if args.storage == "local":
        raw_parts = [p.strip() for p in str(args.input).split(",") if p.strip()]
        if len(raw_parts) == 1 and Path(args.input).expanduser().is_file():
            raw_parts = [str(args.input)]
        for part in raw_parts:
            p = Path(part).expanduser()
            if not p.is_file():
                raise FileNotFoundError(f"Local input file not found: {p}")
            local_files.append(p)
        remote_input_spec = ",".join(p.name for p in local_files)

    payload: dict[str, Any] = {
        "kind": "pipeline",
        "storage_mode": args.storage,
        "drive_work_dir": str(args.work_dir),
        "quota_project": quota_project,
        "gpu_profile": cfg.gpu_profile,
        "pipeline_params": {
            "input_video": remote_input_spec,
            "quality_preset": "custom",  # Already resolved locally above
            "target_res": cfg.target_res,
            "upscaler_engine": cfg.upscaler_engine,
            "vsr_mode": cfg.vsr_mode,
            "temporal_compression": cfg.temporal_compression,
            "seedvr2_model": cfg.seedvr2_model,
            "seedvr2_color_correction": cfg.seedvr2_color_correction,
            "interp_engine": cfg.interp_engine,
            "interp_multi": cfg.interp_multi,
            "export_format": cfg.export_format,
            "audio_mode": cfg.audio_mode,
            "film_grain": cfg.film_grain,
            "normalize_lufs": str(args.normalize_lufs),
            "use_deinterlace": cfg.use_deinterlace,
            "chunk_seconds": cfg.chunk_seconds,
            "test_seconds": cfg.test_seconds,
            "test_start_time": cfg.test_start_time,
            "gpu_profile": cfg.gpu_profile,
            "auto_disconnect": False,
        },
    }
    return payload, local_files


def _cmd_run(args: argparse.Namespace) -> int:
    gpu_ladder = parse_gpu_ladder(args.gpu, preset=args.preset)
    payload, local_files = _build_pipeline_job_payload(args, quota_project=args.quota_project)
    budget_order = args.preset == "1080p_balanced"

    if args.dry_run:
        print("=" * 72)
        print("COLAB API DRY-RUN PLAN (no GPU allocated)")
        print("=" * 72)
        print(f"Storage Mode    : {args.storage}")
        print(f"GPU Ladder      : {list(gpu_ladder)} (wait={args.wait_minutes}m, reuse={not args.no_reuse})")
        print(f"Auto-Disconnect : {not args.keep_runtime}")
        print("Resolved Params :")
        print(json.dumps(payload["pipeline_params"], indent=2))
        return 0

    api = _make_client(args)
    payload["quota_project"] = api.creds.quota_project
    if args.storage == "drive" and not api.creds.has_scope(DRIVE_SCOPE):
        raise ColabAuthError(
            f"--storage drive requires Google Drive scope ({DRIVE_SCOPE}). "
            "Re-authenticate without --no-drive-scope, or use --storage local."
        )

    if args.runtime:
        runtime = api.get_runtime(args.runtime)
    else:
        policy = GpuAcquisitionPolicy(
            gpu_ladder=gpu_ladder,
            high_mem=not args.standard_mem,
            wait_timeout_sec=max(10.0, float(args.wait_minutes) * 60.0),
            reuse_existing=not args.no_reuse,
        )
        runtime = api.acquire_runtime(policy, budget_order=budget_order, on_event=print)

    cfg_dir = Path(args.config_dir).expanduser() if args.config_dir else None
    local_dir = Path(args.local_dir).expanduser() if args.storage == "local" else None
    dl_dir = Path(args.download_dir).expanduser() if args.download_dir else None

    record, rt_proxy = launch_remote_job(
        api,
        runtime,
        payload,
        storage_mode=args.storage,
        local_input_files=local_files,
        local_dir=local_dir,
        download_dir=dl_dir,
        auto_disconnect=not args.keep_runtime,
        config_dir=cfg_dir,
    )
    res = monitor_remote_job(api, record, proxy=rt_proxy)
    return 0 if res["state"] == "succeeded" else 1


def _cmd_tool(args: argparse.Namespace) -> int:
    gpu_ladder = parse_gpu_ladder(args.gpu)
    extra = json.loads(args.params_json or "{}")
    if not isinstance(extra, dict):
        raise ValueError("--params-json must decode to a JSON object.")

    tparams = dict(extra)
    local_files: list[Path] = []
    if args.input:
        key = "before_video" if args.tool_name == "compare" else ("source_path" if args.tool_name == "dvd" else "input_video")
        if args.storage == "local" and Path(args.input).expanduser().is_file():
            p = Path(args.input).expanduser()
            local_files.append(p)
            tparams.setdefault(key, p.name)
        else:
            tparams.setdefault(key, args.input)
    if args.storage == "local":
        for sec_key in ("after_video", "external_audio"):
            raw_sec = str(tparams.get(sec_key) or "").strip()
            if raw_sec and Path(raw_sec).expanduser().is_file():
                sp = Path(raw_sec).expanduser()
                if sp not in local_files:
                    local_files.append(sp)
                tparams[sec_key] = sp.name
    if args.action:
        tparams.setdefault("action", args.action)

    payload: dict[str, Any] = {
        "kind": "tool",
        "tool_name": args.tool_name,
        "tool_params": tparams,
        "storage_mode": args.storage,
        "drive_work_dir": str(args.work_dir),
        "quota_project": str(args.quota_project or ""),
    }

    if args.dry_run:
        print("=" * 72)
        print(f"COLAB API TOOL DRY-RUN PLAN ({args.tool_name})")
        print("=" * 72)
        print(f"Accelerator     : {list(gpu_ladder)}")
        print(f"Storage Mode    : {args.storage}")
        print(json.dumps(payload, indent=2))
        return 0

    api = _make_client(args)
    payload["quota_project"] = api.creds.quota_project
    if args.runtime:
        runtime = api.get_runtime(args.runtime)
    else:
        policy = GpuAcquisitionPolicy(
            gpu_ladder=gpu_ladder,
            high_mem=True,
            wait_timeout_sec=max(10.0, float(args.wait_minutes) * 60.0),
            reuse_existing=True,
        )
        runtime = api.acquire_runtime(policy, on_event=print)

    cfg_dir = Path(args.config_dir).expanduser() if args.config_dir else None
    local_dir = Path(args.local_dir).expanduser() if args.storage == "local" else None
    dl_dir = Path(args.download_dir).expanduser() if args.download_dir else None

    record, rt_proxy = launch_remote_job(
        api,
        runtime,
        payload,
        storage_mode=args.storage,
        local_input_files=local_files,
        local_dir=local_dir,
        download_dir=dl_dir,
        auto_disconnect=not args.keep_runtime,
        config_dir=cfg_dir,
    )
    res = monitor_remote_job(api, record, proxy=rt_proxy)
    return 0 if res["state"] == "succeeded" else 1


def _cmd_attach(args: argparse.Namespace) -> int:
    api = _make_client(args)
    cfg_dir = Path(args.config_dir).expanduser() if args.config_dir else None
    record = load_job_record(args.job_id, config_dir=cfg_dir)
    print(f"[Attach] Re-attaching to job {record.job_id} on {record.runtime_name} ({record.spec_summary})...")
    res = monitor_remote_job(api, record, poll_interval_sec=max(1.0, float(args.poll_seconds)))
    return 0 if res["state"] == "succeeded" else 1


def main(argv: Sequence[str] | None = None) -> int:
    parser = _build_cli_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    dispatch = {
        "setup": _cmd_setup,
        "auth": _cmd_auth,
        "specs": _cmd_specs,
        "runtimes": _cmd_runtimes,
        "acquire": _cmd_acquire,
        "stop": _cmd_stop,
        "drive-ls": _cmd_drive_ls,
        "run": _cmd_run,
        "tool": _cmd_tool,
        "attach": _cmd_attach,
    }
    try:
        return dispatch[args.command](args)
    except KeyboardInterrupt:
        return 130
    except Exception as exc:
        print(f"[ERROR] {mask_secrets(str(exc))}", file=sys.stderr)
        return 1


__all__ = [
    "COLAB_API_BASE",
    "COLAB_WEB_DOMAIN",
    "DRIVE_API_BASE",
    "DRIVE_UPLOAD_BASE",
    "COLAB_SCOPE",
    "COLAB_READONLY_SCOPE",
    "DRIVE_SCOPE",
    "EMAIL_SCOPE",
    "DEFAULT_OAUTH_SCOPES",
    "COLAB_GPU_ACCELERATORS",
    "HIGH_MEM_ACCELERATORS",
    "DEFAULT_GPU_FALLBACK_ORDER",
    "BUDGET_GPU_FALLBACK_ORDER",
    "STORAGE_MODE_OPTIONS",
    "AUTH_MODE_OPTIONS",
    "REMOTE_TOOL_OPTIONS",
    "ColabApiError",
    "ColabAuthError",
    "ColabCapacityError",
    "ColabRateLimitError",
    "ColabQuotaError",
    "ColabTooManyRuntimesError",
    "ColabOperationTimeoutError",
    "HttpResponse",
    "RuntimeSpecKey",
    "RuntimeSpec",
    "ConnectionInfo",
    "ColabRuntime",
    "ColabOperation",
    "GpuAcquisitionPolicy",
    "OAuthCredentials",
    "RemoteJobRecord",
    "mask_secrets",
    "default_config_dir",
    "default_http_transport",
    "parse_client_secrets_file",
    "refresh_oauth_credentials",
    "fetch_token_info",
    "run_oauth_pkce_login",
    "load_credentials",
    "parse_gpu_ladder",
    "select_candidate_specs",
    "ColabApiClient",
    "MinimalWebSocket",
    "JupyterRuntimeClient",
    "normalize_drive_folder_path",
    "DriveRestClient",
    "register_url_opener",
    "open_url_cross_platform",
    "build_pipeline_tarball",
    "generate_remote_driver_script",
    "save_job_record",
    "load_job_record",
    "launch_remote_job",
    "monitor_remote_job",
    "format_setup_guide",
    "format_specs_table",
    "format_runtimes_table",
    "_build_cli_parser",
    "main",
]


if __name__ == "__main__":
    raise SystemExit(main())
