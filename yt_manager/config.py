"""
YT Manager Configuration Module
Loads settings from config/settings.json, environment variables, or defaults.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List


@dataclass
class YTManagerConfig:
    # Target Channel Config
    channel_id: str = "UCT0tm0KSB2BlIjdY6uUZCeA"
    channel_url: str = "https://youtube.com/@unstocks"
    channel_name: str = "Unstocks"

    # Scheduling
    schedule_time: str = "18:00"  # 6:00 PM IST
    timezone: str = "Asia/Kolkata"
    utc_offset_hours: float = 5.5
    daily_clip_count: int = 2
    retry_interval_minutes: int = 15
    daily_cutoff_time: str = "23:59"

    # Directory Paths (Relative to YT-Manager root or absolute)
    base_dir: Path = field(default_factory=lambda: Path(__file__).resolve().parent.parent)
    inbox_dir: Path = field(init=False)
    processing_dir: Path = field(init=False)
    uploaded_dir: Path = field(init=False)
    failed_dir: Path = field(init=False)
    logs_dir: Path = field(init=False)
    reports_dir: Path = field(init=False)
    metadata_dir: Path = field(init=False)
    config_dir: Path = field(init=False)
    data_dir: Path = field(init=False)

    # API & OAuth Config
    client_secrets_path: Path = field(init=False)
    token_path: Path = field(init=False)
    drive_token_path: Path = field(init=False)
    db_path: Path = field(init=False)
    privacy_status: str = "public"  # public | unlisted | private
    upload_chunk_size: int = 1024 * 1024 * 5  # 5 MB resumable chunks
    api_request_timeout: int = 60

    # AI & Metadata Options
    default_category_id: str = "27"  # 27: Education (High-RPM Business, Strategy, Case Studies)
    default_language: str = "en"
    gemini_api_key: str = ""
    allow_deterministic_excess: bool = False  # If False, reports ambiguity when >2 clips exist
    custom_inbox_dir: str = ""  # Optional custom inbox directory (e.g. OneDrive/YT-Inbox)

    # Notification Config
    enable_toast_notifications: bool = True
    enable_console_notifications: bool = True
    webhook_url: str = ""

    # Pinterest Curation Config
    pinterest_board_url: str = ""
    max_clip_duration_seconds: float = 120.0  # < 2 minutes for YouTube Shorts/reels

    # Google Drive API Direct Sync Config
    enable_drive_sync: bool = False
    drive_inbox_folder: str = "YT-Inbox"
    drive_uploaded_folder: str = "YT-Uploaded"

    # Creator First-Comment Config
    enable_creator_comment: bool = True
    creator_comment_template: str = ""

    # High-Fidelity Anti-Copyright Media Transformer Config
    enable_video_transformer: bool = True
    transform_speed_factor: float = 1.04
    transform_crop_percent: float = 3.0
    transform_contrast: float = 1.04
    transform_brightness: float = 0.01
    transform_saturation: float = 1.06
    transform_crf: int = 17
    transform_preset: str = "fast"
    enable_audio_enhancer: bool = True

    # High-Velocity Business & Viral Hashtags for Shorts
    default_hashtags: List[str] = field(
        default_factory=lambda: [
            "shorts",
            "fyp",
            "fypage",
            "ytshorts",
            "youtube",
            "yt",
            "viral",
            "Business",
            "BrandStrategy",
            "Marketing",
            "Entrepreneurship",
            "Startups",
            "BusinessStrategy",
            "CaseStudy",
            "Money",
        ]
    )

    def __post_init__(self) -> None:
        if self.custom_inbox_dir:
            try:
                candidate = Path(self.custom_inbox_dir).expanduser().resolve()
                if candidate.exists() or candidate.is_dir():
                    self.inbox_dir = candidate
                else:
                    try:
                        candidate.mkdir(parents=True, exist_ok=True)
                        self.inbox_dir = candidate
                    except Exception:
                        self.inbox_dir = self.base_dir / "inbox"
            except Exception:
                self.inbox_dir = self.base_dir / "inbox"
        else:
            self.inbox_dir = self.base_dir / "inbox"

        self.processing_dir = self.base_dir / "processing"
        self.uploaded_dir = self.base_dir / "uploaded"
        self.failed_dir = self.base_dir / "failed"
        self.logs_dir = self.base_dir / "logs"
        self.reports_dir = self.logs_dir / "reports"
        self.metadata_dir = self.base_dir / "metadata"
        self.config_dir = self.base_dir / "config"
        self.data_dir = self.base_dir / "data"

        self.client_secrets_path = self.config_dir / "client_secrets.json"
        self.token_path = self.config_dir / "token.json"
        self.drive_token_path = self.config_dir / "drive_token.json"
        self.db_path = self.data_dir / "yt_manager.db"

        # Ensure directories exist
        for d in [
            self.inbox_dir,
            self.processing_dir,
            self.uploaded_dir,
            self.failed_dir,
            self.logs_dir,
            self.reports_dir,
            self.metadata_dir,
            self.config_dir,
            self.data_dir,
        ]:
            d.mkdir(parents=True, exist_ok=True)

    @classmethod
    def load(cls, custom_config_path: Path | None = None) -> YTManagerConfig:
        """Load configuration from settings.json or defaults."""
        default_base = Path(__file__).resolve().parent.parent
        settings_file = custom_config_path or (default_base / "config" / "settings.json")

        # Load .env file if it exists (pure standard library)
        env_file = default_base / ".env"
        if env_file.exists():
            try:
                for line in env_file.read_text(encoding="utf-8").splitlines():
                    line = line.strip()
                    if line and not line.startswith("#") and "=" in line:
                        k, v = line.split("=", 1)
                        k, v = k.strip(), v.strip().strip('"').strip("'")
                        if k and v:
                            os.environ[k] = v
            except Exception:
                pass

        loaded_data: Dict[str, Any] = {}
        if settings_file.exists():
            try:
                with open(settings_file, "r", encoding="utf-8-sig") as f:
                    loaded_data = json.load(f)
            except Exception as e:
                print(f"[Config] Warning: Failed to parse {settings_file}: {e}")

        # Environment variable overrides
        env_channel_id = os.environ.get("YT_CHANNEL_ID")
        if env_channel_id:
            loaded_data["channel_id"] = env_channel_id

        env_privacy = os.environ.get("YT_PRIVACY_STATUS")
        if env_privacy:
            loaded_data["privacy_status"] = env_privacy

        env_gemini_key = os.environ.get("GEMINI_API_KEY")
        if env_gemini_key:
            loaded_data["gemini_api_key"] = env_gemini_key

        env_inbox = os.environ.get("YT_INBOX_DIR")
        if env_inbox:
            loaded_data["custom_inbox_dir"] = env_inbox

        inbox_setting = loaded_data.get("inbox_dir") or loaded_data.get("custom_inbox_dir") or ""

        config = cls(
            channel_id=loaded_data.get("channel_id", "UCT0tm0KSB2BlIjdY6uUZCeA"),
            channel_url=loaded_data.get("channel_url", "https://youtube.com/@unstocks"),
            channel_name=loaded_data.get("channel_name", "Unstocks"),
            schedule_time=loaded_data.get("schedule_time", "18:00"),
            timezone=loaded_data.get("timezone", "Asia/Kolkata"),
            utc_offset_hours=float(loaded_data.get("utc_offset_hours", 5.5)),
            daily_clip_count=int(loaded_data.get("daily_clip_count", 2)),
            retry_interval_minutes=int(loaded_data.get("retry_interval_minutes", 15)),
            daily_cutoff_time=loaded_data.get("daily_cutoff_time", "23:59"),
            privacy_status=loaded_data.get("privacy_status", "public"),
            default_category_id=loaded_data.get("default_category_id", "27"),
            default_language=loaded_data.get("default_language", "en"),
            gemini_api_key=loaded_data.get("gemini_api_key", ""),
            allow_deterministic_excess=bool(loaded_data.get("allow_deterministic_excess", True)),
            custom_inbox_dir=str(inbox_setting),
            enable_toast_notifications=bool(loaded_data.get("enable_toast_notifications", True)),
            enable_console_notifications=bool(loaded_data.get("enable_console_notifications", True)),
            webhook_url=loaded_data.get("webhook_url", ""),
            pinterest_board_url=loaded_data.get("pinterest_board_url", ""),
            max_clip_duration_seconds=float(loaded_data.get("max_clip_duration_seconds", 120.0)),
            enable_drive_sync=bool(loaded_data.get("enable_drive_sync", False)),
            drive_inbox_folder=str(loaded_data.get("drive_inbox_folder", "YT-Inbox")),
            drive_uploaded_folder=str(loaded_data.get("drive_uploaded_folder", "YT-Uploaded")),
            enable_creator_comment=bool(loaded_data.get("enable_creator_comment", True)),
            creator_comment_template=str(loaded_data.get("creator_comment_template", "")),
            enable_video_transformer=bool(loaded_data.get("enable_video_transformer", True)),
            transform_speed_factor=float(loaded_data.get("transform_speed_factor", 1.04)),
            transform_crop_percent=float(loaded_data.get("transform_crop_percent", 3.0)),
            transform_contrast=float(loaded_data.get("transform_contrast", 1.04)),
            transform_brightness=float(loaded_data.get("transform_brightness", 0.01)),
            transform_saturation=float(loaded_data.get("transform_saturation", 1.06)),
            transform_crf=int(loaded_data.get("transform_crf", 17)),
            transform_preset=str(loaded_data.get("transform_preset", "fast")),
            enable_audio_enhancer=bool(loaded_data.get("enable_audio_enhancer", True)),
            default_hashtags=list(
                loaded_data.get(
                    "default_hashtags",
                    [
                        "Business",
                        "BrandStrategy",
                        "Marketing",
                        "Entrepreneurship",
                        "Startups",
                        "BusinessStrategy",
                        "CaseStudy",
                        "Money",
                        "Shorts",
                        "ytshorts",
                        "ShortsFeed",
                        "fyp",
                        "viral",
                    ],
                )
            ),
        )
        return config

    def save_default_settings(self) -> None:
        """Write default settings.json if it doesn't already exist."""
        settings_file = self.config_dir / "settings.json"
        if not settings_file.exists():
            payload = {
                "channel_id": self.channel_id,
                "channel_url": self.channel_url,
                "channel_name": self.channel_name,
                "schedule_time": self.schedule_time,
                "timezone": self.timezone,
                "utc_offset_hours": self.utc_offset_hours,
                "daily_clip_count": self.daily_clip_count,
                "retry_interval_minutes": self.retry_interval_minutes,
                "daily_cutoff_time": self.daily_cutoff_time,
                "privacy_status": self.privacy_status,
                "default_category_id": self.default_category_id,
                "default_language": self.default_language,
                "gemini_api_key": self.gemini_api_key,
                "allow_deterministic_excess": self.allow_deterministic_excess,
                "enable_toast_notifications": self.enable_toast_notifications,
                "enable_console_notifications": self.enable_console_notifications,
                "webhook_url": self.webhook_url,
                "pinterest_board_url": self.pinterest_board_url,
                "max_clip_duration_seconds": self.max_clip_duration_seconds,
                "enable_drive_sync": self.enable_drive_sync,
                "drive_inbox_folder": self.drive_inbox_folder,
                "drive_uploaded_folder": self.drive_uploaded_folder,
                "enable_creator_comment": self.enable_creator_comment,
                "creator_comment_template": self.creator_comment_template,
                "enable_video_transformer": self.enable_video_transformer,
                "transform_speed_factor": self.transform_speed_factor,
                "transform_crop_percent": self.transform_crop_percent,
                "transform_contrast": self.transform_contrast,
                "transform_brightness": self.transform_brightness,
                "transform_saturation": self.transform_saturation,
                "transform_crf": self.transform_crf,
                "transform_preset": self.transform_preset,
                "enable_audio_enhancer": self.enable_audio_enhancer,
                "default_hashtags": self.default_hashtags,
            }
            with open(settings_file, "w", encoding="utf-8") as f:
                json.dump(payload, f, indent=4)
