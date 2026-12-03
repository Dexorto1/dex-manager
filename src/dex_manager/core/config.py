"""Persistent configuration, per-folder view state, and session restore."""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Literal, Optional

MIN_ICON_SIZE = 16
MAX_ICON_SIZE = 256
DEFAULT_ICON_SIZE = 32
ZOOM_STEP = 16


def compute_detail_icon_size(icon_size: int) -> int:
    """Scale Details/Compact icons cleanly from small 18px default up to large zoom."""
    return max(16, min(160, int(round(icon_size * 0.62)) - 2))


def compute_scroll_step_px(
    item_count: int,
    row_height: int,
    view_mode: str = "details",
) -> int:
    """Compute wheel/step scroll distance in pixels scaled by folder size and row height."""
    from math import log10

    count = max(0, int(item_count))
    safe_row = max(24, min(320, int(row_height)))
    if view_mode == "icons":
        base_px = max(84.0, safe_row * 0.95)
    else:
        base_px = max(78.0, safe_row * 2.8)

    if count <= 40:
        count_factor = 1.0
    else:
        count_factor = min(4.5, 1.0 + 1.35 * log10(count / 40.0))

    return max(72, min(560, int(round(base_px * count_factor))))


def get_config_dir() -> Path:
    base = Path(os.environ.get("XDG_CONFIG_HOME") or (Path.home() / ".config"))
    path = base / "dex-manager"
    path.mkdir(parents=True, exist_ok=True)
    return path


def get_data_dir() -> Path:
    base = Path(os.environ.get("XDG_DATA_HOME") or (Path.home() / ".local" / "share"))
    path = base / "dex-manager"
    path.mkdir(parents=True, exist_ok=True)
    return path


@dataclass(slots=True)
class FolderViewState:
    view_mode: str = "details"  # "icons" | "details" | "compact"
    sort_column: str = "name"   # "name" | "size" | "type" | "modified"
    sort_ascending: bool = True
    show_hidden: bool = False
    icon_size: int = 32


@dataclass(slots=True)
class AppConfig:
    theme_variant: Literal["obsidian_navy", "crisp_white_navy"] = "obsidian_navy"
    corner_radius: int = 10
    match_thunar_font: bool = True
    custom_font_family: str = "Outfit"
    custom_font_size: float = 10.0
    show_menubar: bool = True
    show_sidebar: bool = True
    sidebar_mode: str = "places"  # "places" | "tree"
    show_inspector: bool = False
    show_bottom_drawer: bool = False
    dual_pane: bool = False
    split_orientation: str = "horizontal"  # "horizontal" | "vertical"
    default_view_mode: str = "details"
    folders_first: bool = True
    single_click_open: bool = False
    confirm_trash: bool = False
    confirm_permanent_delete: bool = True
    show_hidden_default: bool = False
    show_folder_item_count: bool = False
    show_thumbnails: bool = True
    max_thumbnail_mb: int = 8
    low_ram_mode: bool = True
    date_format: str = "%Y-%m-%d %H:%M"
    icon_size: int = 32
    visible_columns: list[bool] = field(default_factory=lambda: [True, True, True, True, False, False, False])
    preferred_terminal: str = "auto"
    open_tabs_left: list[str] = field(default_factory=list)
    open_tabs_right: list[str] = field(default_factory=list)
    active_tab_left: int = 0
    active_tab_right: int = 0
    window_width: int = 1120
    window_height: int = 720
    window_maximized: bool = False
    folder_views: dict[str, dict[str, Any]] = field(default_factory=dict)

    @classmethod
    def load(cls, config_path: Optional[Path] = None) -> "AppConfig":
        path = config_path or (get_config_dir() / "settings.json")
        if not path.is_file():
            return cls()
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                return cls()
            valid_fields = {f for f in cls.__dataclass_fields__}
            filtered = {k: v for k, v in raw.items() if k in valid_fields}
            return cls(**filtered)
        except Exception:
            return cls()

    def save(self, config_path: Optional[Path] = None) -> Path:
        path = config_path or (get_config_dir() / "settings.json")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(asdict(self), indent=2), encoding="utf-8")
        return path

    def get_folder_view(self, directory: str | Path) -> FolderViewState:
        key = str(Path(directory).resolve())
        stored = self.folder_views.get(key)
        if not isinstance(stored, dict):
            return FolderViewState(
                view_mode=self.default_view_mode,
                show_hidden=self.show_hidden_default,
                icon_size=self.icon_size,
            )
        return FolderViewState(
            view_mode=stored.get("view_mode", self.default_view_mode),
            sort_column=stored.get("sort_column", "name"),
            sort_ascending=bool(stored.get("sort_ascending", True)),
            show_hidden=bool(stored.get("show_hidden", self.show_hidden_default)),
            icon_size=int(stored.get("icon_size", self.icon_size)),
        )

    def set_folder_view(self, directory: str | Path, state: FolderViewState) -> None:
        key = str(Path(directory).resolve())
        self.folder_views[key] = asdict(state)
        # Keep stored per-folder cache strictly bounded
        if len(self.folder_views) > 160:
            oldest_keys = list(self.folder_views.keys())[:-120]
            for k in oldest_keys:
                self.folder_views.pop(k, None)
