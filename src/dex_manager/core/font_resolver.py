"""Thunar-matching Linux font detection for Dex Manager.

Resolves the exact desktop UI font used by Thunar (XFCE xsettings, GTK-3.0,
GTK-4.0, GTK-2.0, GSettings, and fontconfig) across all Linux distributions,
plus the user's monospace font for terminal, permissions, and diff views.
"""

from __future__ import annotations

import os
import pwd
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Optional


@dataclass(frozen=True, slots=True)
class FontSpec:
    """Parsed desktop font specification."""

    family: str
    size: float
    weight: str = "normal"
    italic: bool = False
    source: str = "fallback"
    raw: str = ""

    @property
    def qt_weight(self) -> int:
        mapping = {
            "thin": 100,
            "extralight": 200,
            "light": 300,
            "normal": 400,
            "regular": 400,
            "medium": 500,
            "semibold": 600,
            "demibold": 600,
            "bold": 700,
            "extrabold": 800,
            "black": 900,
        }
        return mapping.get(self.weight.lower(), 400)

    def as_css_font(self, size_delta: float = 0.0) -> str:
        pts = max(7.0, self.size + size_delta)
        size_str = f"{int(pts)}" if pts.is_integer() else f"{pts:.1f}"
        return f'"{self.family}", {size_str}pt'


_WEIGHT_TOKENS = {
    "thin": "thin",
    "hairline": "thin",
    "extralight": "extralight",
    "extra-light": "extralight",
    "ultralight": "extralight",
    "light": "light",
    "book": "normal",
    "regular": "normal",
    "normal": "normal",
    "medium": "medium",
    "semibold": "semibold",
    "semi-bold": "semibold",
    "demibold": "semibold",
    "demi-bold": "semibold",
    "bold": "bold",
    "extrabold": "extrabold",
    "extra-bold": "extrabold",
    "ultrabold": "extrabold",
    "black": "black",
    "heavy": "black",
}

_STYLE_TOKENS = {"italic", "oblique"}
_IGNORE_TOKENS = {"condensed", "semi-condensed", "expanded", "roman"}


def parse_gtk_font_string(
    raw_value: str,
    *,
    source: str = "gtk",
    default_family: str = "Outfit",
    default_size: float = 10.0,
) -> FontSpec:
    """Parse a GTK/Pango font descriptor string (e.g. 'Outfit,  10' or 'Noto Sans Medium 11')."""
    cleaned = raw_value.strip().strip('"').strip("'").strip()
    if not cleaned:
        return FontSpec(
            family=default_family,
            size=default_size,
            source=source,
            raw=raw_value,
        )

    # Handle comma-separated GTK format such as "Outfit,  10" or "Inter, Medium 10"
    if "," in cleaned:
        parts = [p.strip() for p in cleaned.split(",") if p.strip()]
        family_part = parts[0] if parts else default_family
        tail = " ".join(parts[1:]) if len(parts) > 1 else ""
        tokens = tail.split()
    else:
        tokens = cleaned.split()
        family_tokens: list[str] = []
        tail_tokens: list[str] = []
        # Walk from the right consuming numeric size + known style/weight tokens
        idx = len(tokens)
        while idx > 0:
            tok = tokens[idx - 1]
            low = tok.lower()
            if re.fullmatch(r"\d+(?:\.\d+)?(?:px|pt)?", low):
                tail_tokens.insert(0, tok)
                idx -= 1
                continue
            if low in _WEIGHT_TOKENS or low in _STYLE_TOKENS or low in _IGNORE_TOKENS:
                tail_tokens.insert(0, tok)
                idx -= 1
                continue
            break
        family_tokens = tokens[:idx]
        family_part = " ".join(family_tokens) if family_tokens else cleaned
        tokens = tail_tokens

    size = default_size
    weight = "normal"
    italic = False

    for tok in tokens:
        low = tok.lower()
        num_match = re.fullmatch(r"(\d+(?:\.\d+)?)(?:px|pt)?", low)
        if num_match:
            parsed_size = float(num_match.group(1))
            if 5.0 <= parsed_size <= 72.0:
                size = parsed_size
            continue
        if low in _WEIGHT_TOKENS:
            weight = _WEIGHT_TOKENS[low]
        elif low in _STYLE_TOKENS:
            italic = True

    family = family_part.strip().rstrip(",") or default_family
    return FontSpec(
        family=family,
        size=size,
        weight=weight,
        italic=italic,
        source=source,
        raw=raw_value,
    )


def _candidate_config_dirs(extra_config_dirs: Optional[Iterable[Path]] = None) -> list[Path]:
    """Return candidate XDG config directories in lookup order."""
    dirs: list[Path] = []
    if extra_config_dirs:
        dirs.extend(Path(p) for p in extra_config_dirs)

    xdg_cfg = os.environ.get("XDG_CONFIG_HOME")
    if xdg_cfg:
        dirs.append(Path(xdg_cfg))

    home = Path.home()
    dirs.append(home / ".config")

    # Also check real passwd home when running inside a snap/container
    try:
        real_home = Path(pwd.getpwuid(os.getuid()).pw_dir)
        dirs.append(real_home / ".config")
    except Exception:
        pass

    seen: set[Path] = set()
    unique: list[Path] = []
    for d in dirs:
        if d not in seen:
            seen.add(d)
            unique.append(d)
    return unique


def _candidate_home_dirs(extra_home_dirs: Optional[Iterable[Path]] = None) -> list[Path]:
    dirs: list[Path] = []
    if extra_home_dirs:
        dirs.extend(Path(p) for p in extra_home_dirs)
    dirs.append(Path.home())
    try:
        dirs.append(Path(pwd.getpwuid(os.getuid()).pw_dir))
    except Exception:
        pass
    seen: set[Path] = set()
    unique: list[Path] = []
    for d in dirs:
        if d not in seen:
            seen.add(d)
            unique.append(d)
    return unique


def _run_quiet(cmd: list[str], timeout: float = 1.5) -> Optional[str]:
    if not shutil.which(cmd[0]):
        return None
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        if proc.returncode == 0:
            out = proc.stdout.strip()
            if out:
                return out
    except Exception:
        pass
    return None


def _read_xfconf_xml(config_dir: Path) -> Optional[str]:
    xml_path = config_dir / "xfce4" / "xfconf" / "xfce-perchannel-xml" / "xsettings.xml"
    try:
        if not xml_path.is_file():
            return None
        import xml.etree.ElementTree as ET

        tree = ET.parse(xml_path)
        for prop in tree.findall(".//property[@name='FontName']"):
            val = prop.attrib.get("value", "").strip()
            if val:
                return val
    except Exception:
        return None
    return None


def _read_gtk_ini(ini_path: Path, key: str = "gtk-font-name") -> Optional[str]:
    try:
        if not ini_path.is_file():
            return None
        import configparser

        parser = configparser.ConfigParser(interpolation=None)
        parser.read(ini_path, encoding="utf-8")
        if parser.has_option("Settings", key):
            val = parser.get("Settings", key).strip()
            if val:
                return val
    except Exception:
        return None
    return None


def _read_gtkrc2(rc_path: Path, key: str = "gtk-font-name") -> Optional[str]:
    try:
        if not rc_path.is_file():
            return None
        text = rc_path.read_text(encoding="utf-8", errors="ignore")
        pattern = re.compile(rf'^\s*{re.escape(key)}\s*=\s*"([^"]+)"', re.MULTILINE)
        match = pattern.search(text)
        if match:
            return match.group(1).strip()
    except Exception:
        return None
    return None


def detect_thunar_font(
    *,
    config_dirs: Optional[Iterable[Path]] = None,
    home_dirs: Optional[Iterable[Path]] = None,
    skip_external_commands: bool = False,
) -> FontSpec:
    """Detect the exact UI font used by Thunar on this Linux system."""
    # 1. Live XFCE xsettings daemon (exact runtime source for Thunar)
    if not skip_external_commands:
        xf_out = _run_quiet(["xfconf-query", "-c", "xsettings", "-p", "/Gtk/FontName"])
        if xf_out:
            return parse_gtk_font_string(xf_out, source="xfconf-query")

    cfg_dirs = _candidate_config_dirs(config_dirs)
    hm_dirs = _candidate_home_dirs(home_dirs)

    # 2. XFCE xsettings.xml
    for cfg in cfg_dirs:
        val = _read_xfconf_xml(cfg)
        if val:
            return parse_gtk_font_string(val, source=f"xfce-xml:{cfg}")

    # 3. GTK 3.0 settings.ini (Thunar 4.x uses GTK3)
    for cfg in cfg_dirs:
        val = _read_gtk_ini(cfg / "gtk-3.0" / "settings.ini", "gtk-font-name")
        if val:
            return parse_gtk_font_string(val, source=f"gtk-3.0:{cfg}")

    # 4. GTK 4.0 settings.ini
    for cfg in cfg_dirs:
        val = _read_gtk_ini(cfg / "gtk-4.0" / "settings.ini", "gtk-font-name")
        if val:
            return parse_gtk_font_string(val, source=f"gtk-4.0:{cfg}")

    # 5. Legacy GTK 2.0 .gtkrc-2.0
    for hm in hm_dirs:
        val = _read_gtkrc2(hm / ".gtkrc-2.0", "gtk-font-name")
        if val:
            return parse_gtk_font_string(val, source=f"gtkrc-2.0:{hm}")

    # 6. GNOME / Cinnamon / MATE GSettings
    if not skip_external_commands:
        for schema in (
            "org.gnome.desktop.interface",
            "org.cinnamon.desktop.interface",
            "org.mate.interface",
        ):
            gs_out = _run_quiet(["gsettings", "get", schema, "font-name"])
            if gs_out:
                return parse_gtk_font_string(gs_out, source=f"gsettings:{schema}")

        # 7. Fontconfig fallback
        fc_out = _run_quiet(["fc-match", "sans", "--format=%{family}"])
        if fc_out:
            return parse_gtk_font_string(f"{fc_out} 10", source="fc-match")

    # 8. Deterministic Linux default matching desktop expectations
    return FontSpec(family="Outfit", size=10.0, weight="normal", source="fallback", raw="Outfit 10")


def detect_monospace_font(skip_external_commands: bool = False) -> FontSpec:
    """Detect the desktop monospace font for terminal, permissions, and diff views."""
    if not skip_external_commands:
        for schema in ("org.gnome.desktop.interface", "org.cinnamon.desktop.interface"):
            gs_out = _run_quiet(["gsettings", "get", schema, "monospace-font-name"])
            if gs_out:
                return parse_gtk_font_string(
                    gs_out,
                    source=f"gsettings:{schema}",
                    default_family="DejaVu Sans Mono",
                    default_size=10.0,
                )
        fc_out = _run_quiet(["fc-match", "monospace", "--format=%{family}"])
        if fc_out:
            return parse_gtk_font_string(
                f"{fc_out} 10",
                source="fc-match",
                default_family="DejaVu Sans Mono",
                default_size=10.0,
            )

    return FontSpec(
        family="DejaVu Sans Mono",
        size=10.0,
        weight="normal",
        source="fallback",
        raw="DejaVu Sans Mono 10",
    )
