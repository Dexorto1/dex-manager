"""Cross-distro storage mount, unmounted partition/USB discovery, capacity & udisks2 mount helper."""

from __future__ import annotations

import getpass
import json
import os
import re
import shutil
import subprocess
import urllib.parse
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

VIRTUAL_FS_TYPES = {
    "proc",
    "sysfs",
    "devtmpfs",
    "devpts",
    "tmpfs",
    "cgroup",
    "cgroup2",
    "pstore",
    "efivarfs",
    "bpf",
    "securityfs",
    "debugfs",
    "tracefs",
    "configfs",
    "fusectl",
    "hugetlbfs",
    "mqueue",
    "ramfs",
    "autofs",
    "overlay",
    "squashfs",
    "nsfs",
    "rpc_pipefs",
    "binfmt_misc",
    "fuse.portal",
    "fuse.gvfsd-fuse",
}

_NON_MOUNTABLE_FSTYPES = {
    "swap",
    "linux_raid_member",
    "LVM2_member",
    "BitLocker",
    "zfs_member",
}


@dataclass(frozen=True, slots=True)
class MountDevice:
    device: str
    mountpoint: Path
    fstype: str
    label: str
    total_bytes: int
    used_bytes: int
    free_bytes: int
    usage_percent: float
    is_removable: bool
    is_mounted: bool = True


def _as_bool(val: Any) -> bool:
    if isinstance(val, bool):
        return val
    if isinstance(val, (int, float)):
        return val != 0
    return str(val).strip().lower() in ("1", "true", "yes")


def _as_int(val: Any) -> int:
    try:
        return int(val)
    except (TypeError, ValueError):
        return 0


def _unescape_mount_path(raw: str) -> str:
    return (
        raw.replace("\\040", " ")
        .replace("\\011", "\t")
        .replace("\\012", "\n")
        .replace("\\134", "\\")
    )


def _statvfs_metrics(mnt: Path) -> tuple[int, int, int, float]:
    try:
        st = os.statvfs(mnt)
        total = st.f_blocks * st.f_frsize
        free = st.f_bavail * st.f_frsize
        used = max(0, total - (st.f_bfree * st.f_frsize))
        pct = (used / total * 100.0) if total > 0 else 0.0
        return total, used, free, round(pct, 1)
    except OSError:
        return 0, 0, 0, 0.0


def _query_lsblk_json() -> Optional[dict[str, Any]]:
    if not shutil.which("lsblk"):
        return None
    col_sets = (
        "NAME,KNAME,PATH,LABEL,PARTLABEL,FSTYPE,SIZE,RM,HOTPLUG,TYPE,MOUNTPOINT,TRAN,MOUNTPOINTS",
        "NAME,KNAME,LABEL,FSTYPE,SIZE,RM,HOTPLUG,TYPE,MOUNTPOINT,TRAN",
        "NAME,KNAME,LABEL,RM,TYPE,MOUNTPOINT",
    )
    for cols in col_sets:
        try:
            proc = subprocess.run(
                ["lsblk", "-J", "-b", "-o", cols],
                capture_output=True,
                text=True,
                timeout=2.0,
                check=False,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                data = json.loads(proc.stdout)
                if isinstance(data, dict):
                    return data
        except Exception:
            continue
    return None


def _lsblk_dev_path(node: dict[str, Any]) -> str:
    path_val = node.get("path")
    if isinstance(path_val, str) and path_val.strip():
        return path_val.strip()
    kname = str(node.get("kname") or "").strip()
    name = str(node.get("name") or "").strip()
    ntype = str(node.get("type") or "").strip().lower()
    if ntype in ("crypt", "lvm") and name:
        return f"/dev/mapper/{name}"
    target = kname or name
    return f"/dev/{target}" if target and not target.startswith("/dev/") else target


def _lsblk_mountpoint(node: dict[str, Any]) -> Optional[Path]:
    mps = node.get("mountpoints")
    if isinstance(mps, list):
        valid = [str(m) for m in mps if m and not str(m).startswith(("/snap/", "/var/snap/"))]
        if valid:
            return Path(valid[0])
    mp = node.get("mountpoint")
    if isinstance(mp, str) and mp.strip():
        return Path(mp.strip())
    return None


def _is_efi_or_boot(label: str, partlabel: str, fstype: str, size_bytes: int, mnt: Optional[Path], is_rm: bool) -> bool:
    if mnt is not None and str(mnt) in ("/boot", "/boot/efi", "/efi"):
        return True
    if not is_rm and fstype.lower() == "vfat":
        low_pl = partlabel.lower()
        low_lbl = label.lower()
        if "efi system" in low_pl or low_lbl in ("efi", "esp") or (mnt is None and 0 < size_bytes <= 1024 * 1024 * 1024 and "efi" in low_pl):
            return True
    return False


def _extract_lsblk_entries(data: dict[str, Any]) -> list[dict[str, Any]]:
    """Flatten lsblk tree into partition / standalone disk metadata records."""
    records: list[dict[str, Any]] = []

    def _walk(node: dict[str, Any], parent_rm_usb: bool) -> None:
        ntype = str(node.get("type") or "").strip().lower()
        name = str(node.get("name") or "").strip()
        if ntype in ("loop", "zram", "ram") or name.startswith("loop"):
            return

        tran = str(node.get("tran") or "").strip().lower()
        node_rm_usb = (
            parent_rm_usb
            or _as_bool(node.get("rm"))
            or _as_bool(node.get("hotplug"))
            or tran in ("usb", "mmc")
            or name.startswith("mmcblk")
        )
        children = node.get("children") or []
        fstype = str(node.get("fstype") or "").strip()

        include_self = False
        if ntype in ("part", "crypt", "lvm", "dm"):
            include_self = True
        elif ntype == "disk" and not children and (fstype or node_rm_usb):
            # Handles superfloppy USB pendrives formatted directly without a partition table
            include_self = True
        elif ntype == "rom" and fstype:
            include_self = True

        if include_self and fstype not in _NON_MOUNTABLE_FSTYPES:
            dev_path = _lsblk_dev_path(node)
            mnt = _lsblk_mountpoint(node)
            label = str(node.get("label") or "").strip()
            partlabel = str(node.get("partlabel") or "").strip()
            size_bytes = _as_int(node.get("size"))
            # Skip unformatted tiny metadata partitions unless already mounted
            if not (mnt is None and not fstype and size_bytes < 16 * 1024 * 1024):
                if not _is_efi_or_boot(label, partlabel, fstype, size_bytes, mnt, node_rm_usb):
                    records.append(
                        {
                            "device": dev_path,
                            "realpath": os.path.realpath(dev_path) if dev_path.startswith("/dev/") else dev_path,
                            "mountpoint": mnt,
                            "fstype": fstype or "unknown",
                            "label": label or partlabel,
                            "size_bytes": size_bytes,
                            "is_removable": node_rm_usb,
                        }
                    )

        for child in children:
            if isinstance(child, dict):
                _walk(child, node_rm_usb)

    for top in data.get("blockdevices", []) or []:
        if isinstance(top, dict):
            _walk(top, False)
    return records


def _parse_gio_volumes() -> list[MountDevice]:
    """Query D-Bus GVFS/UDisks2 volumes via `gio mount -li` as cross-env fallback."""
    if not shutil.which("gio"):
        return []
    try:
        proc = subprocess.run(
            ["gio", "mount", "-li"],
            capture_output=True,
            text=True,
            timeout=2.0,
            check=False,
        )
        if proc.returncode != 0 or not proc.stdout.strip():
            return []
    except Exception:
        return []

    found: list[MountDevice] = []
    cur_label = ""
    cur_dev = ""
    cur_mnt: Optional[Path] = None
    cur_can_mount = False

    def _flush() -> None:
        nonlocal cur_label, cur_dev, cur_mnt, cur_can_mount
        if cur_dev.startswith("/dev/") and (cur_mnt is not None or cur_can_mount):
            mnt = cur_mnt or Path("")
            is_mnt = cur_mnt is not None
            total, used, free, pct = _statvfs_metrics(mnt) if is_mnt else (0, 0, 0, 0.0)
            is_rm = is_mnt and str(mnt).startswith(("/media/", "/run/media/", "/mnt/"))
            found.append(
                MountDevice(
                    device=cur_dev,
                    mountpoint=mnt,
                    fstype="drive",
                    label=cur_label or Path(cur_dev).name,
                    total_bytes=total,
                    used_bytes=used,
                    free_bytes=free,
                    usage_percent=pct,
                    is_removable=is_rm or cur_can_mount,
                    is_mounted=is_mnt,
                )
            )
        cur_label = ""
        cur_dev = ""
        cur_mnt = None
        cur_can_mount = False

    for raw_line in proc.stdout.splitlines():
        line = raw_line.strip()
        m_vol = re.match(r"^Volume\(\d+\):\s*(.+)$", line)
        m_mnt = re.match(r"^Mount\(\d+\):\s*(.+?)\s*->\s*(file://\S+)", line)
        if m_vol:
            _flush()
            cur_label = m_vol.group(1).strip()
        elif line.startswith("unix-device:"):
            val = line.split(":", 1)[1].strip().strip("'\"")
            if val:
                cur_dev = val
        elif "can_mount=" in line:
            cur_can_mount = "can_mount=1" in line
        elif m_mnt:
            lbl_part, uri = m_mnt.group(1).strip(), m_mnt.group(2).strip()
            parsed = urllib.parse.urlparse(uri)
            if parsed.scheme == "file":
                local_p = Path(urllib.parse.unquote(parsed.path))
                if not cur_label:
                    cur_label = lbl_part
                if cur_dev:
                    cur_mnt = local_p
                else:
                    total, used, free, pct = _statvfs_metrics(local_p)
                    found.append(
                        MountDevice(
                            device=str(local_p),
                            mountpoint=local_p,
                            fstype="mount",
                            label=lbl_part or local_p.name,
                            total_bytes=total,
                            used_bytes=used,
                            free_bytes=free,
                            usage_percent=pct,
                            is_removable=str(local_p).startswith(("/media/", "/run/media/", "/mnt/")),
                            is_mounted=True,
                        )
                    )
    _flush()
    return found


def list_mounted_devices(
    proc_mounts_path: Optional[Path] = None,
    *,
    include_unmounted: bool = True,
    lsblk_data: Optional[dict[str, Any]] = None,
) -> list[MountDevice]:
    """List mounted filesystems plus unmounted PC partitions and USB pendrives."""
    mounts_file = proc_mounts_path
    if mounts_file is None:
        for cand in (Path("/proc/mounts"), Path("/etc/mtab")):
            if cand.is_file() and os.access(cand, os.R_OK):
                mounts_file = cand
                break

    if lsblk_data is None and proc_mounts_path is None:
        lsblk_data = _query_lsblk_json()

    lsblk_records = _extract_lsblk_entries(lsblk_data) if isinstance(lsblk_data, dict) else []
    by_dev: dict[str, dict[str, Any]] = {}
    by_realpath: dict[str, dict[str, Any]] = {}
    for rec in lsblk_records:
        by_dev[rec["device"]] = rec
        by_realpath[rec["realpath"]] = rec

    devices: list[MountDevice] = []
    seen_mounts: set[Path] = set()
    seen_devs: set[str] = set()

    if mounts_file is not None and mounts_file.is_file():
        for line in mounts_file.read_text(encoding="utf-8", errors="ignore").splitlines():
            parts = line.split()
            if len(parts) < 3:
                continue
            dev, mnt_raw, fstype = parts[0], parts[1], parts[2]
            if fstype in VIRTUAL_FS_TYPES:
                continue
            if dev.startswith("/dev/loop"):
                continue
            if mnt_raw.startswith(("/snap/", "/var/snap/", "/sys/", "/proc/", "/dev/", "/run/snapd", "/boot/efi")):
                continue
            if not (dev.startswith("/dev/") or ":" in dev or dev.startswith("//")):
                continue

            mnt = Path(_unescape_mount_path(mnt_raw))
            if mnt in seen_mounts:
                continue
            seen_mounts.add(mnt)

            real_dev = os.path.realpath(dev) if dev.startswith("/dev/") else dev
            seen_devs.add(dev)
            seen_devs.add(real_dev)

            meta = by_dev.get(dev) or by_realpath.get(real_dev)
            total, used, free, pct = _statvfs_metrics(mnt)
            if total == 0 and meta:
                total = meta["size_bytes"]

            meta_label = (meta or {}).get("label") or ""
            label = meta_label or ("Root (/)" if str(mnt) == "/" else mnt.name or dev)
            is_rm = bool((meta or {}).get("is_removable")) or str(mnt).startswith(
                ("/media/", "/run/media/", "/mnt/")
            )
            devices.append(
                MountDevice(
                    device=(meta or {}).get("device") or dev,
                    mountpoint=mnt,
                    fstype=fstype,
                    label=label,
                    total_bytes=total,
                    used_bytes=used,
                    free_bytes=free,
                    usage_percent=pct,
                    is_removable=is_rm,
                    is_mounted=True,
                )
            )

    # Also incorporate mounted and unmounted partitions/pendrives reported by lsblk
    if proc_mounts_path is None or lsblk_data is not None:
        for rec in lsblk_records:
            dev_path = rec["device"]
            real_dev = rec["realpath"]
            if dev_path in seen_devs or real_dev in seen_devs:
                continue
            mnt = rec["mountpoint"]
            if mnt is not None and mnt not in seen_mounts:
                if str(mnt).startswith(("/snap/", "/var/snap/", "/sys/", "/proc/", "/dev/", "/run/snapd", "/boot/efi")):
                    continue
                seen_mounts.add(mnt)
                seen_devs.add(dev_path)
                seen_devs.add(real_dev)
                total, used, free, pct = _statvfs_metrics(mnt)
                if total == 0:
                    total = rec["size_bytes"]
                label = rec["label"] or ("Root (/)" if str(mnt) == "/" else mnt.name or Path(dev_path).name)
                devices.append(
                    MountDevice(
                        device=dev_path,
                        mountpoint=mnt,
                        fstype=rec["fstype"],
                        label=label,
                        total_bytes=total,
                        used_bytes=used,
                        free_bytes=free,
                        usage_percent=pct,
                        is_removable=rec["is_removable"] or str(mnt).startswith(("/media/", "/run/media/", "/mnt/")),
                        is_mounted=True,
                    )
                )
            elif include_unmounted and mnt is None and rec["fstype"] not in ("", "unknown"):
                seen_devs.add(dev_path)
                seen_devs.add(real_dev)
                label = rec["label"] or f"{Path(dev_path).name} ({rec['fstype']})"
                devices.append(
                    MountDevice(
                        device=dev_path,
                        mountpoint=Path(""),
                        fstype=rec["fstype"],
                        label=label,
                        total_bytes=rec["size_bytes"],
                        used_bytes=0,
                        free_bytes=0,
                        usage_percent=0.0,
                        is_removable=rec["is_removable"],
                        is_mounted=False,
                    )
                )

    # Fallback: D-Bus GVFS/UDisks2 volumes (catches drives when /proc/mounts or lsblk are restricted)
    if proc_mounts_path is None and lsblk_data is None and not lsblk_records:
        for gdev in _parse_gio_volumes():
            if gdev.device not in seen_devs and (not gdev.is_mounted or gdev.mountpoint not in seen_mounts):
                if gdev.is_mounted or include_unmounted:
                    devices.append(gdev)
                    seen_devs.add(gdev.device)
                    if gdev.is_mounted:
                        seen_mounts.add(gdev.mountpoint)

    # Fallback: directly scan /media/$USER and /run/media/$USER for active removable mount dirs
    if proc_mounts_path is None:
        try:
            user = getpass.getuser()
            for base in (Path("/media") / user, Path("/run/media") / user, Path("/media")):
                if base.is_dir():
                    for child in sorted(base.iterdir()):
                        if child.is_dir() and os.path.ismount(child) and child not in seen_mounts:
                            seen_mounts.add(child)
                            total, used, free, pct = _statvfs_metrics(child)
                            devices.append(
                                MountDevice(
                                    device=str(child),
                                    mountpoint=child,
                                    fstype="removable",
                                    label=child.name,
                                    total_bytes=total,
                                    used_bytes=used,
                                    free_bytes=free,
                                    usage_percent=pct,
                                    is_removable=True,
                                    is_mounted=True,
                                )
                            )
        except OSError:
            pass

    devices.sort(
        key=lambda d: (
            0 if d.is_mounted and str(d.mountpoint) == "/" else (1 if d.is_mounted else 2),
            not d.is_removable,
            d.label.lower(),
        )
    )
    return devices


def get_filesystem_space(path: Path) -> tuple[int, int, float]:
    """Return (free_bytes, total_bytes, usage_percent) for the filesystem containing path."""
    probe = Path(path)
    while not probe.exists() and probe.parent != probe:
        probe = probe.parent
    _, _, free, pct = _statvfs_metrics(probe)
    try:
        st = os.statvfs(probe)
        total = st.f_blocks * st.f_frsize
    except OSError:
        total = 0
    return free, total, pct


def parse_udisks_mount_output(output: str) -> Optional[Path]:
    """Extract target mountpoint Path from `udisksctl mount` output."""
    m = re.search(r"\bat\s+(.+?)\.?\s*$", output.strip())
    if m:
        p = Path(m.group(1).strip())
        if p.is_absolute():
            return p
    return None


def _lookup_mountpoint_for_device(dev_path: str) -> Optional[Path]:
    target_real = os.path.realpath(dev_path) if dev_path.startswith("/dev/") else dev_path
    for d in list_mounted_devices(include_unmounted=False):
        d_real = os.path.realpath(d.device) if d.device.startswith("/dev/") else d.device
        if d.is_mounted and (d.device == dev_path or d_real == target_real) and str(d.mountpoint):
            return d.mountpoint
    return None


def mount_device(device: MountDevice) -> tuple[bool, Optional[Path], str]:
    """Mount an unmounted pendrive or disk partition via udisksctl or gio."""
    if device.is_mounted and str(device.mountpoint) and device.mountpoint.is_dir():
        return True, device.mountpoint, f"{device.label} is already mounted."

    err_msg = ""
    if shutil.which("udisksctl") and device.device.startswith("/dev/"):
        proc = subprocess.run(
            ["udisksctl", "mount", "-b", device.device, "--no-user-interaction"],
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode == 0:
            mnt = parse_udisks_mount_output(proc.stdout) or _lookup_mountpoint_for_device(device.device)
            if mnt is not None:
                return True, mnt, proc.stdout.strip() or f"Mounted {device.label}"
        err_msg = proc.stderr.strip() or proc.stdout.strip()

    if shutil.which("gio") and device.device.startswith("/dev/"):
        proc = subprocess.run(
            ["gio", "mount", "-d", device.device],
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode == 0:
            mnt = _lookup_mountpoint_for_device(device.device)
            if mnt is not None:
                return True, mnt, f"Mounted {device.label}"
        err_msg = err_msg or proc.stderr.strip() or proc.stdout.strip()

    return False, None, err_msg or f"Could not mount {device.device} (udisksctl/gio required)."


def unmount_device(device: MountDevice) -> tuple[bool, str]:
    """Attempt user-space unmount via udisksctl, gio, or umount."""
    if shutil.which("udisksctl") and device.device.startswith("/dev/"):
        proc = subprocess.run(
            ["udisksctl", "unmount", "-b", device.device, "--no-user-interaction"],
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode == 0:
            return True, proc.stdout.strip() or f"Unmounted {device.label}"
    if shutil.which("gio"):
        proc = subprocess.run(
            ["gio", "mount", "-u", str(device.mountpoint)],
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode == 0:
            return True, f"Unmounted {device.label}"
    if shutil.which("umount"):
        proc = subprocess.run(
            ["umount", str(device.mountpoint)],
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode == 0:
            return True, f"Unmounted {device.label}"
        return False, proc.stderr.strip() or "Unmount failed"
    return False, "No unmount utility available (udisksctl / gio / umount)"


def eject_device(device: MountDevice) -> tuple[bool, str]:
    ok, msg = unmount_device(device)
    if not ok:
        return ok, msg
    if shutil.which("udisksctl") and device.device.startswith("/dev/"):
        base_dev = re.sub(r"(\d+)p\d+$", r"\1", device.device)
        if base_dev == device.device:
            base_dev = re.sub(r"([a-z])\d+$", r"\1", device.device)
        subprocess.run(
            ["udisksctl", "power-off", "-b", base_dev, "--no-user-interaction"],
            capture_output=True,
            text=True,
            check=False,
        )
    return True, f"Safely ejected {device.label}"
