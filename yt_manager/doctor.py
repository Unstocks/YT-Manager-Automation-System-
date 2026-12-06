"""
YT Manager Comprehensive System Doctor & Wiring Auditor
Verifies all tech tools, paths, OAuth scopes, SQLite integrity,
Google Drive / YouTube wiring, pipeline modules, and Windows Scheduled Task.
"""
from __future__ import annotations

import json
import shutil
import sqlite3
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional, Tuple

from .auth import DRIVE_SCOPES, YOUTUBE_SCOPES, YouTubeAuthManager
from .config import YTManagerConfig
from .detector import ClipDetector
from .drive_sync import GoogleDriveSync
from .inspector import MediaInspector
from .metadata import SEOMetadataGenerator
from .scheduler import TASK_NAME, TaskSchedulerManager
from .state import StateManager
from .transcriber import AudioTranscriber
from .transformer import MediaTransformer
from .understanding import VideoUnderstandingEngine
from .uploader import YouTubeUploader
from .verifier import VideoVerifier


@dataclass
class CheckItem:
    category: str
    name: str
    status: str  # PASS, WARN, FAIL, OFFLINE
    detail: str


@dataclass
class DoctorReport:
    items: List[CheckItem] = field(default_factory=list)

    def add(self, category: str, name: str, status: str, detail: str) -> None:
        self.items.append(CheckItem(category=category, name=name, status=status, detail=detail))

    @property
    def fail_count(self) -> int:
        return sum(1 for i in self.items if i.status == "FAIL")

    @property
    def warn_count(self) -> int:
        return sum(1 for i in self.items if i.status == "WARN")


def _probe_binary_version(cmd: List[str]) -> Tuple[bool, str]:
    try:
        res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=5)
        first_line = (res.stdout or "").strip().splitlines()[0] if (res.stdout or "").strip() else ""
        return res.returncode == 0, first_line
    except Exception as e:
        return False, str(e)


class SystemDoctor:
    def __init__(self, config: YTManagerConfig):
        self.config = config
        self.state = StateManager(config.db_path)

    def run_all_checks(self) -> DoctorReport:
        report = DoctorReport()
        self._check_tools(report)
        self._check_directories_and_config(report)
        self._check_database(report)
        self._check_oauth_and_cloud(report)
        self._check_pipeline_modules(report)
        self._check_scheduler(report)
        return report

    def _check_tools(self, report: DoctorReport) -> None:
        py_ver = sys.version.split()[0]
        report.add("TOOLS", "Python Runtime", "PASS", f"{py_ver} ({sys.executable})")

        # FFmpeg on PATH
        path_ffmpeg = shutil.which("ffmpeg")
        if path_ffmpeg:
            ok, ver = _probe_binary_version([path_ffmpeg, "-version"])
            report.add("TOOLS", "FFmpeg (PATH)", "PASS" if ok else "WARN", f"{ver} [{path_ffmpeg}]")
        else:
            report.add("TOOLS", "FFmpeg (PATH)", "WARN", "Not found on PATH")

        # Whisper-enabled FFmpeg used by AudioTranscriber
        transcriber = AudioTranscriber(models_dir=self.config.base_dir / "models")
        whisper_ffmpeg = transcriber._find_whisper_ffmpeg()
        ok_f, ver_f = _probe_binary_version([whisper_ffmpeg, "-version"])
        has_whisper_filter = False
        try:
            f_res = subprocess.run(
                [whisper_ffmpeg, "-hide_banner", "-filters"],
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
                timeout=5,
            )
            has_whisper_filter = " whisper " in (f_res.stdout or "")
        except Exception:
            pass

        if ok_f and has_whisper_filter:
            report.add("TOOLS", "FFmpeg Whisper Filter", "PASS", f"Enabled ({ver_f}) [{whisper_ffmpeg}]")
        else:
            report.add("TOOLS", "FFmpeg Whisper Filter", "FAIL", f"Missing whisper filter on {whisper_ffmpeg}")

        # FFprobe
        ffprobe = shutil.which("ffprobe")
        if ffprobe:
            ok_p, ver_p = _probe_binary_version([ffprobe, "-version"])
            report.add("TOOLS", "FFprobe", "PASS" if ok_p else "WARN", ver_p)
        else:
            report.add("TOOLS", "FFprobe", "FAIL", "ffprobe not found on PATH")

        # Whisper GGML model
        model_path = transcriber._find_model()
        if model_path:
            size_mb = model_path.stat().st_size / (1024 * 1024)
            report.add("TOOLS", "Whisper GGML Model", "PASS", f"{model_path.name} ({size_mb:.1f} MB)")
        else:
            report.add("TOOLS", "Whisper GGML Model", "FAIL", f"No .bin model found in {self.config.base_dir / 'models'}")

        # Optional yt-dlp
        ytdlp = shutil.which("yt-dlp") or (
            str(self.config.base_dir / "scripts" / "yt-dlp.exe")
            if (self.config.base_dir / "scripts" / "yt-dlp.exe").exists()
            else None
        )
        if ytdlp:
            ok_y, ver_y = _probe_binary_version([ytdlp, "--version"])
            report.add("TOOLS", "yt-dlp (Optional)", "PASS" if ok_y else "WARN", f"{ver_y} [{ytdlp}]")
        else:
            report.add("TOOLS", "yt-dlp (Optional)", "WARN", "Not installed (only needed for Pinterest URL harvesting)")

    def _check_directories_and_config(self, report: DoctorReport) -> None:
        settings_file = self.config.config_dir / "settings.json"
        report.add(
            "WIRING",
            "settings.json",
            "PASS" if settings_file.exists() else "WARN",
            str(settings_file),
        )
        report.add(
            "WIRING",
            "Target Channel Lock",
            "PASS" if self.config.channel_id == "UCT0tm0KSB2BlIjdY6uUZCeA" else "WARN",
            f"{self.config.channel_name} ({self.config.channel_id}) | {self.config.channel_url}",
        )

        dirs = [
            ("inbox_dir", self.config.inbox_dir),
            ("processing_dir", self.config.processing_dir),
            ("uploaded_dir", self.config.uploaded_dir),
            ("failed_dir", self.config.failed_dir),
            ("metadata_dir", self.config.metadata_dir),
            ("logs_dir", self.config.logs_dir),
            ("data_dir", self.config.data_dir),
        ]
        for label, d in dirs:
            if d.exists() and d.is_dir():
                report.add("WIRING", f"Directory ({label})", "PASS", str(d))
            else:
                report.add("WIRING", f"Directory ({label})", "FAIL", f"Missing: {d}")

        report.add(
            "WIRING",
            "Google Drive Sync Config",
            "PASS" if self.config.enable_drive_sync else "WARN",
            f"enabled={self.config.enable_drive_sync} | '{self.config.drive_inbox_folder}' -> '{self.config.drive_uploaded_folder}'",
        )

    def _check_database(self, report: DoctorReport) -> None:
        try:
            with sqlite3.connect(str(self.config.db_path)) as conn:
                integrity = conn.execute("PRAGMA integrity_check").fetchone()[0]
                counts = {}
                for tbl in ("batches", "clips", "upload_history", "drive_synced_files", "execution_logs"):
                    try:
                        counts[tbl] = conn.execute(f"SELECT COUNT(*) FROM {tbl}").fetchone()[0]
                    except sqlite3.Error:
                        counts[tbl] = -1
                pending = conn.execute(
                    "SELECT COUNT(*) FROM clips WHERE status NOT IN ('VERIFIED', 'UPLOADED', 'ARCHIVED') AND batch_id LIKE 'batch_%'"
                ).fetchone()[0]

            summary = ", ".join(f"{k}={v}" for k, v in counts.items())
            report.add(
                "DATABASE",
                "SQLite Integrity",
                "PASS" if integrity == "ok" else "FAIL",
                f"integrity={integrity} | {summary} | pending_retry={pending}",
            )
        except Exception as e:
            report.add("DATABASE", "SQLite Integrity", "FAIL", str(e))

    def _check_oauth_and_cloud(self, report: DoctorReport) -> None:
        if self.config.client_secrets_path.exists():
            report.add("CLOUD", "client_secrets.json", "PASS", str(self.config.client_secrets_path))
        else:
            report.add("CLOUD", "client_secrets.json", "FAIL", f"Missing: {self.config.client_secrets_path}")

        if not self.config.token_path.exists():
            report.add("CLOUD", "YouTube token.json", "FAIL", "Missing — run 'python -m yt_manager auth'")
        else:
            try:
                tok = json.loads(self.config.token_path.read_text(encoding="utf-8"))
                granted = set(tok.get("scope", "").split())
                missing_scopes = [s for s in YOUTUBE_SCOPES if s not in granted]
                has_refresh = bool(tok.get("refresh_token"))
                if missing_scopes:
                    report.add(
                        "CLOUD",
                        "YouTube OAuth Scopes",
                        "FAIL",
                        f"Missing scopes: {missing_scopes}. Run 'python -m yt_manager auth'",
                    )
                else:
                    report.add(
                        "CLOUD",
                        "YouTube OAuth Scopes",
                        "PASS",
                        f"All {len(YOUTUBE_SCOPES)} YouTube scopes granted | refresh_token={has_refresh}",
                    )
            except Exception as e:
                report.add("CLOUD", "YouTube OAuth Scopes", "FAIL", f"Invalid token.json: {e}")

        if self.config.enable_drive_sync:
            drive_path = getattr(self.config, "drive_token_path", self.config.config_dir / "drive_token.json")
            if not drive_path.exists():
                report.add("CLOUD", "Drive OAuth Token", "FAIL", "Missing — run 'python -m yt_manager auth --drive'")
            else:
                try:
                    dtok = json.loads(drive_path.read_text(encoding="utf-8"))
                    dgranted = set(dtok.get("scope", "").split())
                    dmissing = [s for s in DRIVE_SCOPES if s not in dgranted]
                    drefresh = bool(dtok.get("refresh_token"))
                    if dmissing:
                        report.add(
                            "CLOUD",
                            "Drive OAuth Scopes",
                            "FAIL",
                            f"Missing scopes: {dmissing}. Run 'python -m yt_manager auth --drive'",
                        )
                    else:
                        report.add(
                            "CLOUD",
                            "Drive OAuth Scopes",
                            "PASS",
                            f"Drive scope granted | refresh_token={drefresh}",
                        )
                except Exception as e:
                    report.add("CLOUD", "Drive OAuth Scopes", "FAIL", f"Invalid drive_token.json: {e}")

        # Live network checks (gracefully mark OFFLINE in sandboxed environments)
        auth = YouTubeAuthManager(self.config)
        try:
            identity = auth.verify_target_channel()
            report.add(
                "CLOUD",
                "YouTube Channel Live Check",
                "PASS",
                f"Verified: {identity.channel_title} ({identity.channel_id})",
            )
        except Exception as e:
            err_str = str(e)
            if "getaddrinfo failed" in err_str or "NameResolutionError" in err_str:
                report.add("CLOUD", "YouTube Channel Live Check", "OFFLINE", "No network in current environment")
            else:
                report.add("CLOUD", "YouTube Channel Live Check", "FAIL", err_str)

        if self.config.enable_drive_sync:
            try:
                drive = GoogleDriveSync(self.config, auth_manager=auth, state_manager=self.state)
                vids = drive.list_inbox_videos(limit=10)
                report.add(
                    "CLOUD",
                    "Google Drive Live Check",
                    "PASS",
                    f"Connected! '{self.config.drive_inbox_folder}' has {len(vids)} video(s)",
                )
            except Exception as e:
                err_str = str(e)
                if "getaddrinfo failed" in err_str or "NameResolutionError" in err_str:
                    report.add("CLOUD", "Google Drive Live Check", "OFFLINE", "No network in current environment")
                else:
                    report.add("CLOUD", "Google Drive Live Check", "FAIL", err_str)

    def _check_pipeline_modules(self, report: DoctorReport) -> None:
        try:
            ClipDetector(self.config, self.state)
            MediaTransformer(self.config)
            MediaInspector()
            VideoUnderstandingEngine(self.config.gemini_api_key)
            SEOMetadataGenerator(self.config)
            YouTubeUploader(self.config, mock_mode=True)
            VideoVerifier(self.config, mock_mode=True)
            report.add(
                "PIPELINE",
                "Core Module Wiring",
                "PASS",
                "Detector -> Transformer -> Inspector -> Transcriber/Understanding -> Metadata -> Uploader -> Verifier",
            )
        except Exception as e:
            report.add("PIPELINE", "Core Module Wiring", "FAIL", str(e))

    def _check_scheduler(self, report: DoctorReport) -> None:
        mgr = TaskSchedulerManager(self.config)
        status = mgr.check_task_status()
        if status in ("Ready", "Running"):
            detail = f"State={status} | Daily {self.config.schedule_time} {self.config.timezone}"
            try:
                ps = (
                    f"$t = Get-ScheduledTask -TaskName '{TASK_NAME}' -ErrorAction SilentlyContinue; "
                    f"if ($t) {{ $a = $t.Actions[0]; $i = Get-ScheduledTaskInfo -TaskName '{TASK_NAME}'; "
                    f"Write-Output \"$($a.Execute) $($a.Arguments) | WorkDir=$($a.WorkingDirectory) | NextRun=$($i.NextRunTime)\" }}"
                )
                res = subprocess.run(
                    ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps],
                    capture_output=True,
                    text=True,
                    timeout=5,
                )
                extra = (res.stdout or "").strip()
                if extra:
                    detail += f" | {extra}"
            except Exception:
                pass
            report.add("SCHEDULER", f"Windows Task ({TASK_NAME})", "PASS", detail)
        elif status == "NOT_REGISTERED":
            report.add(
                "SCHEDULER",
                f"Windows Task ({TASK_NAME})",
                "WARN",
                "NOT_REGISTERED in this environment (run 'python -m yt_manager schedule --install' in Windows PowerShell)",
            )
        else:
            report.add("SCHEDULER", f"Windows Task ({TASK_NAME})", "WARN", f"State={status}")


def format_doctor_report(report: DoctorReport) -> str:
    lines = [
        "=" * 72,
        "                 YT MANAGER — SYSTEM DOCTOR REPORT",
        "=" * 72,
    ]
    current_cat = None
    for item in report.items:
        if item.category != current_cat:
            current_cat = item.category
            lines.append(f"\n[{current_cat}]")
        lines.append(f"  [{item.status:<7}] {item.name:<28} : {item.detail}")

    lines.append("\n" + "=" * 72)
    lines.append(
        f"SUMMARY: {len(report.items)} checks | {report.fail_count} FAIL | {report.warn_count} WARN"
    )
    lines.append("=" * 72)
    return "\n".join(lines)
