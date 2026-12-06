"""
YT Manager Google Drive API v3 Direct Sync Engine
Pure Python standard library implementation (zero third-party pip dependencies).
Features:
- Automatically locates or creates 'YT-Inbox' and 'YT-Uploaded' folders in Google Drive.
- Lists supported video clips (.mp4, .mov, .mkv, .webm, .avi, .m4v) in FIFO order.
- Streams downloads atomically into local inbox/ with SHA-256 deduplication.
- Moves verified clips from YT-Inbox to YT-Uploaded on Google Drive after YouTube upload.
"""
from __future__ import annotations

import json
import logging
import re
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional

from .auth import YouTubeAuthManager
from .config import YTManagerConfig
from .detector import SUPPORTED_EXTENSIONS, compute_sha256
from .state import StateManager

logger = logging.getLogger("YTManager.DriveSync")

DRIVE_FILES_URL = "https://www.googleapis.com/drive/v3/files"
DOWNLOAD_CHUNK_SIZE = 256 * 1024  # 256 KB chunks


@dataclass
class DriveFile:
    file_id: str
    name: str
    mime_type: str
    size: int
    created_time: str = ""
    parents: Optional[List[str]] = None


class DriveSyncPermissionError(RuntimeError):
    """Raised when Google OAuth token lacks Drive scope or Drive API is disabled."""
    pass


class GoogleDriveSync:
    def __init__(
        self,
        config: YTManagerConfig,
        auth_manager: Optional[YouTubeAuthManager] = None,
        state_manager: Optional[StateManager] = None,
    ):
        self.config = config
        self.auth = auth_manager or YouTubeAuthManager(config)
        self.state = state_manager or StateManager(config.db_path)

    def _api_request(
        self,
        url: str,
        method: str = "GET",
        payload: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Executes an authenticated JSON request against Google Drive API v3."""
        token = self.auth.get_valid_drive_access_token()
        headers = {"Authorization": f"Bearer {token}"}
        data: Optional[bytes] = None
        if payload is not None:
            data = json.dumps(payload).encode("utf-8")
            headers["Content-Type"] = "application/json; charset=utf-8"

        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=self.config.api_request_timeout) as resp:
                raw = resp.read().decode("utf-8")
                return json.loads(raw) if raw.strip() else {}
        except urllib.error.HTTPError as e:
            err_body = e.read().decode("utf-8", errors="replace")
            if e.code == 403 and (
                "insufficientPermissions" in err_body
                or "ACCESS_TOKEN_SCOPE_INSUFFICIENT" in err_body
                or "accessNotConfigured" in err_body
            ):
                raise DriveSyncPermissionError(
                    "Google Drive API access denied or missing OAuth scope. "
                    "Ensure 'Google Drive API' is enabled in Google Cloud Console and run "
                    "'python -m yt_manager auth' to grant Drive permissions."
                ) from e
            raise RuntimeError(f"Google Drive API error (HTTP {e.code}): {err_body}") from e

    @staticmethod
    def _sanitize_filename(name: str) -> str:
        """Sanitizes a Drive filename for safe local Windows/POSIX storage."""
        cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip()
        return cleaned or "drive_clip.mp4"

    @staticmethod
    def _escape_drive_query(value: str) -> str:
        """Escapes single quotes and backslashes for Google Drive q= query strings."""
        return value.replace("\\", "\\\\").replace("'", "\\'")

    def ensure_folder(self, folder_name: str, parent_id: str = "root") -> str:
        """Finds a non-trashed folder by name under parent_id, creating it if missing."""
        escaped_name = self._escape_drive_query(folder_name)
        escaped_parent = self._escape_drive_query(parent_id)
        q = (
            f"name = '{escaped_name}' "
            f"and mimeType = 'application/vnd.google-apps.folder' "
            f"and '{escaped_parent}' in parents "
            f"and trashed = false"
        )
        params = urllib.parse.urlencode({
            "q": q,
            "fields": "files(id, name)",
            "pageSize": 5,
        })
        res = self._api_request(f"{DRIVE_FILES_URL}?{params}")
        files = res.get("files", [])
        if files:
            return files[0]["id"]

        created = self._api_request(
            DRIVE_FILES_URL,
            method="POST",
            payload={
                "name": folder_name,
                "mimeType": "application/vnd.google-apps.folder",
                "parents": [parent_id],
            },
        )
        folder_id = created.get("id")
        if not folder_id:
            raise RuntimeError(f"Failed to create Google Drive folder '{folder_name}'.")
        logger.info(f"Created Google Drive folder '{folder_name}' (ID: {folder_id})")
        return folder_id

    def list_inbox_videos(self, limit: int = 20) -> List[DriveFile]:
        """Lists video files in the configured Google Drive inbox folder (FIFO order)."""
        inbox_folder_id = self.ensure_folder(self.config.drive_inbox_folder)
        escaped_parent = self._escape_drive_query(inbox_folder_id)
        q = (
            f"'{escaped_parent}' in parents "
            f"and mimeType != 'application/vnd.google-apps.folder' "
            f"and trashed = false"
        )
        params = urllib.parse.urlencode({
            "q": q,
            "orderBy": "createdTime asc",
            "fields": "files(id, name, mimeType, size, createdTime, parents)",
            "pageSize": limit,
        })
        res = self._api_request(f"{DRIVE_FILES_URL}?{params}")
        videos: List[DriveFile] = []
        for item in res.get("files", []):
            name = item.get("name", "")
            ext = Path(name).suffix.lower()
            mime = item.get("mimeType", "")
            if ext in SUPPORTED_EXTENSIONS or mime.startswith("video/"):
                videos.append(
                    DriveFile(
                        file_id=item["id"],
                        name=name,
                        mime_type=mime,
                        size=int(item.get("size") or 0),
                        created_time=item.get("createdTime", ""),
                        parents=item.get("parents"),
                    )
                )
        return videos

    def download_file(self, drive_file: DriveFile, dest_dir: Path) -> Path:
        """Streams a Google Drive file atomically into dest_dir."""
        dest_dir.mkdir(parents=True, exist_ok=True)
        safe_name = self._sanitize_filename(drive_file.name)
        if not Path(safe_name).suffix:
            safe_name += ".mp4"

        target_path = dest_dir / safe_name
        if target_path.exists():
            stem = target_path.stem
            suffix = target_path.suffix
            target_path = dest_dir / f"{stem}_{drive_file.file_id[:6]}{suffix}"

        tmp_path = dest_dir / f".{target_path.name}.tmp"
        token = self.auth.get_valid_drive_access_token()
        url = f"{DRIVE_FILES_URL}/{urllib.parse.quote(drive_file.file_id)}?alt=media"
        req = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}"})

        try:
            with urllib.request.urlopen(req, timeout=max(self.config.api_request_timeout, 120)) as resp:
                with open(tmp_path, "wb") as f:
                    while chunk := resp.read(DOWNLOAD_CHUNK_SIZE):
                        f.write(chunk)
            tmp_path.replace(target_path)
            return target_path
        except Exception:
            if tmp_path.exists():
                try:
                    tmp_path.unlink()
                except OSError:
                    pass
            raise

    def move_to_uploaded(self, file_id: str) -> bool:
        """Moves a Google Drive file from its current parent(s) into the uploaded archive folder."""
        uploaded_folder_id = self.ensure_folder(self.config.drive_uploaded_folder)
        meta_url = f"{DRIVE_FILES_URL}/{urllib.parse.quote(file_id)}?fields=parents"
        meta = self._api_request(meta_url)
        current_parents = [p for p in meta.get("parents", []) if p != uploaded_folder_id]

        query_params: Dict[str, str] = {"addParents": uploaded_folder_id}
        if current_parents:
            query_params["removeParents"] = ",".join(current_parents)

        patch_url = f"{DRIVE_FILES_URL}/{urllib.parse.quote(file_id)}?{urllib.parse.urlencode(query_params)}"
        self._api_request(patch_url, method="PATCH", payload={})
        return True

    def sync_inbox(self, target_count: int = 2) -> List[Path]:
        """
        Downloads up to target_count unprocessed videos from Google Drive YT-Inbox
        into local config.inbox_dir, skipping duplicates already uploaded to YouTube.
        """
        if target_count <= 0:
            return []

        drive_videos = self.list_inbox_videos(limit=25)
        if not drive_videos:
            return []

        downloaded_paths: List[Path] = []
        for df in drive_videos:
            if len(downloaded_paths) >= target_count:
                break

            if self.state.is_drive_file_processed(df.file_id):
                continue

            local_path = self.download_file(df, self.config.inbox_dir)
            file_hash = compute_sha256(local_path)

            # Skip if this exact video hash was already uploaded to YouTube previously
            if self.state.is_hash_uploaded(file_hash):
                logger.info(f"Skipping duplicate Google Drive video '{df.name}' (already uploaded).")
                try:
                    local_path.unlink()
                except OSError:
                    pass
                try:
                    self.move_to_uploaded(df.file_id)
                    self.state.record_drive_sync(df.file_id, file_hash, df.name, status="ARCHIVED")
                except Exception:
                    pass
                continue

            self.state.record_drive_sync(df.file_id, file_hash, local_path.name, status="DOWNLOADED")
            downloaded_paths.append(local_path)
            logger.info(f"Synced '{df.name}' from Google Drive '{self.config.drive_inbox_folder}' -> {local_path.name}")

        return downloaded_paths
