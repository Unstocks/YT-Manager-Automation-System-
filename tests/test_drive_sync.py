"""
Unit tests for GoogleDriveSync (pure stdlib Google Drive API v3 client).
"""
import io
import json
import shutil
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import MagicMock, patch

from yt_manager.config import YTManagerConfig
from yt_manager.detector import compute_sha256
from yt_manager.drive_sync import DriveFile, DriveSyncPermissionError, GoogleDriveSync
from yt_manager.state import StateManager


class FakeHTTPResponse:
    def __init__(self, body: bytes):
        self._buf = io.BytesIO(body)

    def read(self, n: int = -1) -> bytes:
        return self._buf.read(n)

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        return False


class TestGoogleDriveSync(unittest.TestCase):
    def setUp(self):
        self.temp_dir = Path(tempfile.mkdtemp())
        self.config = YTManagerConfig(base_dir=self.temp_dir, enable_drive_sync=True)
        self.state = StateManager(self.config.db_path)
        self.mock_auth = MagicMock()
        self.mock_auth.get_valid_drive_access_token.return_value = "fake_access_token"
        self.sync = GoogleDriveSync(
            self.config, auth_manager=self.mock_auth, state_manager=self.state
        )

    def tearDown(self):
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    @patch("urllib.request.urlopen")
    def test_ensure_folder_creates_when_missing(self, mock_urlopen):
        mock_urlopen.side_effect = [
            FakeHTTPResponse(json.dumps({"files": []}).encode("utf-8")),
            FakeHTTPResponse(json.dumps({"id": "folder_123"}).encode("utf-8")),
        ]
        folder_id = self.sync.ensure_folder("YT-Inbox")
        self.assertEqual(folder_id, "folder_123")
        self.assertEqual(mock_urlopen.call_count, 2)

    @patch("urllib.request.urlopen")
    def test_list_inbox_videos_filters_non_videos(self, mock_urlopen):
        mock_urlopen.side_effect = [
            FakeHTTPResponse(json.dumps({"files": [{"id": "inbox_id", "name": "YT-Inbox"}]}).encode("utf-8")),
            FakeHTTPResponse(
                json.dumps({
                    "files": [
                        {"id": "v1", "name": "clip_one.mp4", "mimeType": "video/mp4", "size": "1024"},
                        {"id": "img1", "name": "notes.txt", "mimeType": "text/plain", "size": "50"},
                        {"id": "v2", "name": "clip_two.mov", "mimeType": "video/quicktime", "size": "2048"},
                    ]
                }).encode("utf-8")
            ),
        ]
        videos = self.sync.list_inbox_videos()
        self.assertEqual(len(videos), 2)
        self.assertEqual([v.file_id for v in videos], ["v1", "v2"])

    @patch("urllib.request.urlopen")
    def test_sync_inbox_downloads_and_skips_uploaded_duplicates(self, mock_urlopen):
        dup_bytes = b"duplicate-video-payload"
        new_bytes = b"brand-new-video-payload"

        # Pre-seed upload_history with dup_bytes hash
        tmp_dup = self.temp_dir / "dup.mp4"
        tmp_dup.write_bytes(dup_bytes)
        dup_hash = compute_sha256(tmp_dup)
        tmp_dup.unlink()
        self.state.record_successful_upload(dup_hash, "old.mp4", "yt_old", "https://youtu.be/yt_old")

        mock_urlopen.side_effect = [
            # 1. ensure_folder("YT-Inbox")
            FakeHTTPResponse(json.dumps({"files": [{"id": "inbox_id"}]}).encode("utf-8")),
            # 2. list_inbox_videos
            FakeHTTPResponse(json.dumps({
                "files": [
                    {"id": "drive_dup", "name": "dup_clip.mp4", "mimeType": "video/mp4", "size": str(len(dup_bytes))},
                    {"id": "drive_new", "name": "new_clip.mp4", "mimeType": "video/mp4", "size": str(len(new_bytes))},
                ]
            }).encode("utf-8")),
            # 3. download drive_dup
            FakeHTTPResponse(dup_bytes),
            # 4. move_to_uploaded(drive_dup): ensure_folder("YT-Uploaded")
            FakeHTTPResponse(json.dumps({"files": [{"id": "uploaded_id"}]}).encode("utf-8")),
            # 5. move_to_uploaded(drive_dup): GET parents
            FakeHTTPResponse(json.dumps({"parents": ["inbox_id"]}).encode("utf-8")),
            # 6. move_to_uploaded(drive_dup): PATCH parents
            FakeHTTPResponse(json.dumps({"id": "drive_dup"}).encode("utf-8")),
            # 7. download drive_new
            FakeHTTPResponse(new_bytes),
        ]

        downloaded = self.sync.sync_inbox(target_count=2)
        self.assertEqual(len(downloaded), 1)
        self.assertEqual(downloaded[0].name, "new_clip.mp4")
        self.assertEqual(downloaded[0].read_bytes(), new_bytes)

        new_hash = compute_sha256(downloaded[0])
        self.assertEqual(self.state.get_drive_file_id_by_hash(new_hash), "drive_new")
        self.assertTrue(self.state.is_drive_file_processed("drive_dup"))

    @patch("urllib.request.urlopen")
    def test_permission_error_raises_actionable_message(self, mock_urlopen):
        err_payload = json.dumps({"error": {"code": 403, "message": "ACCESS_TOKEN_SCOPE_INSUFFICIENT"}}).encode("utf-8")
        mock_urlopen.side_effect = urllib.error.HTTPError(
            url="https://www.googleapis.com/drive/v3/files",
            code=403,
            msg="Forbidden",
            hdrs={},
            fp=io.BytesIO(err_payload),
        )
        with self.assertRaises(DriveSyncPermissionError):
            self.sync.ensure_folder("YT-Inbox")


if __name__ == "__main__":
    unittest.main()
