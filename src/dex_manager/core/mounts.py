"""Cross-distro storage mount, disk capacity, and udisksctl mount/unmount helper."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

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


def _unescape_mount_path(raw: str) -> str:
    return (
        raw.replace("\\040", " ")
        .replace("\\011", "\t")
        .replace("\\012", "\n")
        .replace("\\134", "\\")
    )


def list_mounted_devices(proc_mounts_path: Optional[Path] = None) -> list[MountDevice]:
    """Read /proc/mounts and enrich with statvfs disk capacity and removable status."""
    mounts_file = proc_mounts_path or Path("/proc/mounts")
    if not mounts_file.is_file():
        return []

    removable_devs: set[str] = set()
    labels_by_dev: dict[str, str] = {}
    if shutil.which("lsblk") and proc_mounts_path is None:
        try:
            proc = subprocess.run(
                ["lsblk", "-J", "-o", "NAME,PATH,LABEL,RM,MOUNTPOINT"],
                capture_output=True,
                text=True,
                timeout=1.5,
                check=False,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                data = json.loads(proc.stdout)
                stack = list(data.get("blockdevices", []))
                while stack:
                    node = stack.pop(0)
                    dpath = node.get("path") or ""
                    if node.get("rm"):
                        removable_devs.add(dpath)
                    if node.get("label"):
                        labels_by_dev[dpath] = str(node["label"])
                    stack.extend(node.get("children", []) or [])
        except Exception:
            pass

    devices: list[MountDevice] = []
    seen_mounts: set[Path] = set()

    for line in mounts_file.read_text(encoding="utf-8", errors="ignore").splitlines():
        parts = line.split()
        if len(parts) < 3:
            continue
        dev, mnt_raw, fstype = parts[0], parts[1], parts[2]
        if fstype in VIRTUAL_FS_TYPES:
            continue
        if dev.startswith("/dev/loop"):
            continue
        if mnt_raw.startswith(("/snap/", "/sys/", "/proc/", "/dev/", "/run/snapd")):
            continue
        if not (dev.startswith("/dev/") or ":" in dev or dev.startswith("//")):
            continue

        mnt = Path(_unescape_mount_path(mnt_raw))
        if mnt in seen_mounts:
            continue
        seen_mounts.add(mnt)

        total = used = free = 0
        pct = 0.0
        try:
            st = os.statvfs(mnt)
            total = st.f_blocks * st.f_frsize
            free = st.f_bavail * st.f_frsize
            used = max(0, total - (st.f_bfree * st.f_frsize))
            pct = (used / total * 100.0) if total > 0 else 0.0
        except OSError:
            pass

        label = labels_by_dev.get(dev) or ("Root (/)" if str(mnt) == "/" else mnt.name or dev)
        is_rm = dev in removable_devs or str(mnt).startswith(("/media/", "/run/media/", "/mnt/"))
        devices.append(
            MountDevice(
                device=dev,
                mountpoint=mnt,
                fstype=fstype,
                label=label,
                total_bytes=total,
                used_bytes=used,
                free_bytes=free,
                usage_percent=round(pct, 1),
                is_removable=is_rm,
                is_mounted=True,
            )
        )

    devices.sort(key=lambda d: (0 if str(d.mountpoint) == "/" else 1, not d.is_removable, d.label.lower()))
    return devices


def get_filesystem_space(path: Path) -> tuple[int, int, float]:
    """Return (free_bytes, total_bytes, usage_percent) for the filesystem containing path."""
    probe = Path(path)
    while not probe.exists() and probe.parent != probe:
        probe = probe.parent
    try:
        st = os.statvfs(probe)
        total = st.f_blocks * st.f_frsize
        free = st.f_bavail * st.f_frsize
        used = max(0, total - (st.f_bfree * st.f_frsize))
        pct = (used / total * 100.0) if total > 0 else 0.0
        return free, total, round(pct, 1)
    except OSError:
        return 0, 0, 0.0


def unmount_device(device: MountDevice) -> tuple[bool, str]:
    """Attempt user-space unmount via udisksctl, gio, or umount."""
    if shutil.which("udisksctl") and device.device.startswith("/dev/"):
        proc = subprocess.run(
            ["udisksctl", "unmount", "-b", device.device],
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
        base_dev = device.device.rstrip("0123456789")
        subprocess.run(["udisksctl", "power-off", "-b", base_dev], capture_output=True, text=True, check=False)
    return True, f"Safely ejected {device.label}"
