import 'dart:io';
import 'dart:typed_data';

import 'package:archive/archive.dart';
import 'package:flutter/services.dart' show AssetBundle, rootBundle;

import '../constants/pipeline_constants.dart';

/// Bundles all 12 intact `pipeline/*.py` Python modules into an in-memory
/// `.tar.gz` archive (`pipeline/<module>.py`, mode 0644, uid/gid 0) directly
/// in pure Dart, plus generates the exact remote execution driver script.
class PayloadBundler {
  const PayloadBundler();

  /// Build `.tar.gz` bytes from Flutter [AssetBundle] (production runtime).
  Future<Uint8List> buildFromAssets({AssetBundle? bundle}) async {
    final loader = bundle ?? rootBundle;
    final entries = <String, Uint8List>{};
    for (final assetPath in bundledPipelineFiles) {
      final data = await loader.load(assetPath);
      entries[assetPath] = data.buffer.asUint8List(
        data.offsetInBytes,
        data.lengthInBytes,
      );
    }
    return buildFromMap(entries);
  }

  /// Build `.tar.gz` bytes from a filesystem directory containing `pipeline/*.py`.
  Future<Uint8List> buildFromDirectory(Directory pipelineDir) async {
    final entries = <String, Uint8List>{};
    for (final relPath in bundledPipelineFiles) {
      final fileName = relPath.split('/').last;
      final file = File('${pipelineDir.path}${Platform.pathSeparator}$fileName');
      if (!file.existsSync()) {
        throw FileSystemException(
          'Missing required pipeline payload module: $relPath',
          file.path,
        );
      }
      entries[relPath] = await file.readAsBytes();
    }
    return buildFromMap(entries);
  }

  /// Pack sorted `(arcname -> rawBytes)` entries into an in-memory `.tar.gz`.
  Uint8List buildFromMap(Map<String, Uint8List> files) {
    if (files.isEmpty) {
      throw ArgumentError('Cannot build empty pipeline tarball.');
    }
    final archive = Archive();
    final sortedKeys = files.keys.toList()..sort();
    for (final name in sortedKeys) {
      final bytes = files[name]!;
      final file = ArchiveFile(name, bytes.length, bytes)
        ..mode = 420 // 0o644
        ..ownerId = 0
        ..groupId = 0;
      archive.addFile(file);
    }
    final tarBytes = TarEncoder().encode(archive);
    final gzBytes = GZipEncoder().encode(tarBytes);
    return Uint8List.fromList(gzBytes);
  }

  /// Self-contained Python remote driver executed inside the Colab GPU/CPU kernel.
  /// Mirrors `generate_remote_driver_script()` in `pipeline/colab_api.py` verbatim
  /// so checkpoints, Drive sync, and notebook resume remain 100% compatible.
  String generateRemoteDriverScript() => _remoteDriverPython;
}

const String _remoteDriverPython = r'''#!/usr/bin/env python3
"""Remote Colab API execution driver for MV Restore Deck v3.0.0 (pipeline v2.2.x payload)."""

from __future__ import annotations

import json
import os
import shutil
import sys
import tarfile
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
            params["auto_disconnect"] = False

            session = configure_pipeline(**params)

            if drive_client is not None:
                all_sessions = list(session.batch_sessions) if session.batch_sessions else [session]
                for sub in all_sessions:
                    n_dl = _sync_drive_resume_chunks_down(
                        drive_client, drive_work_folder_id, sub.run_id, sub.chunks_dir
                    )
                    if n_dl:
                        print(f"[Drive API] Pulled {n_dl} existing resume checkpoint file(s) for {sub.run_id}")

            install_models(session)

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
                            children = drive_client.list_folder(str(picked_dvd["id"]))
                            nested_vts = next(
                                (
                                    c for c in children
                                    if c.get("mimeType") == "application/vnd.google-apps.folder"
                                    and str(c.get("name") or "").upper() == "VIDEO_TS"
                                ),
                                None,
                            )
                            if nested_vts is not None:
                                sub_dir = vts_dir / "VIDEO_TS"
                                sub_dir.mkdir(parents=True, exist_ok=True)
                                for child in drive_client.list_folder(str(nested_vts["id"])):
                                    if child.get("mimeType") == "application/vnd.google-apps.folder":
                                        continue
                                    drive_client.download_file(
                                        str(child["id"]),
                                        sub_dir / str(child["name"]),
                                        expected_size=int(child.get("size") or 0) or None,
                                    )
                                tparams["source_path"] = str(sub_dir)
                            else:
                                for child in children:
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
        try:
            DRIVE_TOKEN_PATH.unlink(missing_ok=True)
        except OSError:
            pass
        sys.stdout, sys.stderr = orig_out, orig_err
        log_fh.close()


if __name__ == "__main__":
    raise SystemExit(main())
''';
