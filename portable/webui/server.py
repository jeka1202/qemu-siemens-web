from __future__ import annotations
# SGOLD_LIVE_DEBUGGER_IMPORT_BEGIN
try:
    from live_debugger.integrated import handle_get as _live_debugger_handle_get, handle_post as _live_debugger_handle_post
except ImportError:
    from webui.live_debugger.integrated import handle_get as _live_debugger_handle_get, handle_post as _live_debugger_handle_post
# SGOLD_LIVE_DEBUGGER_IMPORT_END


import argparse
import json
import mimetypes
import os
import re
import shutil
import socket
import struct
import subprocess
import sys
import threading
import time
import traceback
import urllib.parse
import webbrowser
import uuid
from native_runtime import detect_board, build_command
from gsm_trace import GSMTapRecorder
from legacy_proxy import start_embedded_proxy, proxy_origin_ready
import zlib
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

try:
    import tomllib
except ImportError as exc:  # Python < 3.11
    raise SystemExit("Python 3.11+ is required for this control panel") from exc

from vkp import VKPError, analyze_patch, apply_patch, inspect_patch_state, read_patch
from storage import PhoneProfiles, list_dir as host_list_dir, safe_volume_path
from siemens_obex import SerialBridge, SiemensObexFTP, ObexError, available_serial_ports

from kibab_repo import (
    BASE as KIBAB_BASE,
    detect_target as kibab_detect_target,
    download_patch as kibab_download_patch,
    get_catalog as kibab_get_catalog,
    get_detail as kibab_get_detail,
    get_local_patch as kibab_get_local_patch,
    get_phone_index as kibab_get_phone_index,
)


WEBUI_DIR = Path(__file__).resolve().parent
ROOT = WEBUI_DIR.parent
WORK = ROOT / "work"
STATIC = WEBUI_DIR / "static"
RUNTIME = WEBUI_DIR / "runtime"
PATCHES = WEBUI_DIR / "patches"
PATCHED = WEBUI_DIR / "patched"
UPLOADS = WEBUI_DIR / "uploads"
BACKUPS = WEBUI_DIR / "backups"
REPOSITORY = WEBUI_DIR / "repository"
KIBAB_REPO = REPOSITORY / "kibab"
KIBAB_PATCHES = KIBAB_REPO / "patches"
KIBAB_CACHE = KIBAB_REPO / "cache"
PHONES = WEBUI_DIR / "phones"
FILE_STAGING = WEBUI_DIR / "file_staging"
TRANSPARENT_RUNTIME = os.environ.get("SIEMENS_QEMU_TRANSPARENT") == "1"
QEMU_RUNTIME = WORK / ("pmb887x-emu-bin-http-proxy" if TRANSPARENT_RUNTIME else ("pmb887x-emu-bin-sndcp" if os.environ.get("SIEMENS_QEMU_SNDCP") == "1" else "pmb887x-emu-bin"))
QEMU_EXE = QEMU_RUNTIME / "pmb887x-emu.exe"
ORIGINALS = WEBUI_DIR / "originals"
BOARDS_DIR = QEMU_RUNTIME / "boards"
QMP_HOST = "127.0.0.1"
QMP_PORT = 4556
SERIAL_HOST = "127.0.0.1"
SERIAL_PORT = 4557

for d in (RUNTIME, ORIGINALS, PATCHES, PATCHED, UPLOADS, BACKUPS, KIBAB_PATCHES, KIBAB_CACHE, PHONES, FILE_STAGING):
    d.mkdir(parents=True, exist_ok=True)

PROFILE_MANAGER = PhoneProfiles(PHONES)
SERIAL_BRIDGE = SerialBridge(SERIAL_HOST, SERIAL_PORT, RUNTIME / "serial.log")
PHONE_OBEX = SiemensObexFTP(SERIAL_BRIDGE)
from live_debugger.integrated import configure_shared_transport, STATE as LIVE_STATE
configure_shared_transport(SERIAL_BRIDGE, PHONE_OBEX)


PHONE_TO_QCODE = {
    "up": "up", "down": "down", "left": "left", "right": "right", "center": "ret",
    "left_soft": "f1", "right_soft": "f2", "send": "f3", "end": "f4", "clear": "backspace",
    "music": "f5", "play": "f6", "ptt": "f7", "camera": "f8", "browser": "f9",
    "vol_up": "kp_add", "vol_down": "kp_subtract",
    "0": "0", "1": "1", "2": "2", "3": "3", "4": "4", "5": "5",
    "6": "6", "7": "7", "8": "8", "9": "9",
    "star": "kp_multiply", "hash": "kp_divide",
}

# R65/CX70 hardware routes the red ON/OFF key through the PMIC rather than
# the normal keypad matrix. The currently bundled QEMU d1094xx model has no
# ON input yet. Until that low-level model is rebuilt, use the working VOLUME_DOWN key
# as a navigation-compatible Back/Cancel fallback only on boards that do not
# expose END_CALL. On CX70 FW56 this electrical key pattern is already
# interpreted by the firmware as Back/Cancel. This is intentionally board-aware: once a board exposes a
# real END_CALL binding the fallback disables itself automatically.
RED_KEY_FALLBACK_KEY = "vol_down"
RED_KEY_FALLBACK_QCODE = PHONE_TO_QCODE[RED_KEY_FALLBACK_KEY]

BOARD_KEY_TO_PHONE = {
    "NAV_UP": "up", "NAV_DOWN": "down", "NAV_LEFT": "left", "NAV_RIGHT": "right", "NAV_CENTER": "center",
    "SOFT_LEFT": "left_soft", "SOFT_RIGHT": "right_soft", "SEND": "send", "END_CALL": "end", "CLEAR": "clear",
    "MUSIC": "music", "PLAY_PAUSE": "play", "PTT": "ptt", "CAMERA": "camera", "BROWSER": "browser",
    "VOLUME_UP": "vol_up", "VOLUME_DOWN": "vol_down",
    "STAR": "star", "HASH": "hash",
    **{f"NUM{i}": str(i) for i in range(10)},
}


def safe_resolve(base: Path, rel_or_name: str, suffixes: tuple[str, ...] | None = None) -> Path:
    candidate = (ROOT / rel_or_name).resolve() if not Path(rel_or_name).is_absolute() else Path(rel_or_name).resolve()
    allowed = [WORK.resolve(), PATCHED.resolve(), UPLOADS.resolve(), PATCHES.resolve(), KIBAB_PATCHES.resolve(), PHONES.resolve(), FILE_STAGING.resolve()]
    if not any(candidate == p or p in candidate.parents for p in allowed):
        raise ValueError("Path is outside allowed project directories")
    if suffixes and candidate.suffix.lower() not in suffixes:
        raise ValueError(f"Unsupported file type: {candidate.suffix}")
    return candidate


def relpath(path: Path) -> str:
    try:
        return path.resolve().relative_to(ROOT.resolve()).as_posix()
    except ValueError:
        return str(path)


def sanitize_filename(name: str, default: str) -> str:
    name = Path(name).name.strip().replace("\x00", "")
    name = re.sub(r"[^A-Za-z0-9А-Яа-яЁё._()\-+ ]+", "_", name)
    return name[:180] or default


def list_fullflashes() -> list[dict]:
    candidates: list[Path] = []
    # The new Patch Manager modifies one selected FullFlash in place.
    # Do NOT expose legacy webui/patched/*.bin outputs in selectors: they were
    # created by the old copy-per-patch workflow and only clutter the UI.
    for directory in (WORK, UPLOADS):
        if directory.exists():
            candidates.extend(directory.glob("*.bin"))
    seen = set()
    out = []
    for p in candidates:
        rp = p.resolve()
        if rp in seen or not p.is_file():
            continue
        seen.add(rp)
        size = p.stat().st_size
        # Exclude tiny Papua/utility blobs from the fullflash selector.
        if size < 4 * 1024 * 1024:
            continue
        out.append({
            "id": relpath(p),
            "name": p.name,
            "size": size,
            "size_mib": round(size / (1024 * 1024), 2),
            "modified": p.stat().st_mtime,
        })
    return sorted(out, key=lambda x: ("nosim" not in x["name"].lower(), x["name"].lower()))


def _patch_title(path: Path) -> str:
    try:
        raw = path.read_bytes()[:8192]
        text = None
        for enc in ("utf-8-sig", "cp1251", "latin-1"):
            try:
                text = raw.decode(enc)
                break
            except UnicodeDecodeError:
                pass
        if text:
            for line in text.splitlines():
                line = line.strip()
                if line.startswith(";"):
                    title = line.lstrip(";").strip()
                    if title and not title.lower().startswith(("generated by", "original:", "modified:", "original sha", "modified sha")):
                        return title[:160]
                elif line and not line.startswith(("#", "+")) and ":" in line:
                    break
    except Exception:
        pass
    return path.stem


def list_patches() -> list[dict]:
    candidates = []
    for directory in (PATCHES, KIBAB_PATCHES, WORK):
        if directory.exists():
            candidates.extend(directory.rglob("*.vkp"))
    seen = set()
    out = []
    for p in candidates:
        rp = p.resolve()
        if rp in seen:
            continue
        seen.add(rp)
        item = {"id": relpath(p), "name": p.name, "title": _patch_title(p), "size": p.stat().st_size,
                "origin": "local", "remote_id": None, "official_url": None}
        if KIBAB_PATCHES.resolve() in rp.parents:
            m = re.match(r"Kibab_(\d+)_", p.name, re.I)
            if m:
                remote_id = m.group(1)
                meta_path = KIBAB_PATCHES / f"{remote_id}.json"
                try:
                    meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.is_file() else {}
                except Exception:
                    meta = {}
                item.update({
                    "origin": "kibab",
                    "remote_id": remote_id,
                    "title": meta.get("title") or item["title"],
                    "official_url": meta.get("official_url") or f"{KIBAB_BASE}/patches/details.php5?id={remote_id}",
                })
        out.append(item)
    return sorted(out, key=lambda x: (x.get("origin") != "kibab", x["title"].lower(), x["name"].lower()))


def patch_states(source: Path) -> list[dict]:
    result = []
    for item in list_patches():
        patch = safe_resolve(ROOT, item["id"], (".vkp",))
        try:
            state = inspect_patch_state(source, patch)
            result.append({**item, **state, "error": None})
        except Exception as exc:
            result.append({**item, "state": "error", "error": str(exc), "write_count": 0,
                           "total_patch_bytes": 0, "conflicts": []})
    return result


def _kibab_enrich_patch(item: dict, source: Path | None) -> dict:
    remote_id = str(item.get("id", ""))
    local, meta = kibab_get_local_patch(KIBAB_REPO, remote_id)
    out = dict(item)
    out.update({
        "storage": "local" if local else "cloud",
        "local": bool(local),
        "local_path": relpath(local) if local else None,
        "state": "cloud" if not local else "error",
        "state_error": None,
    })
    if local is not None:
        try:
            if source is not None and source.is_file():
                out.update(inspect_patch_state(source, local))
            else:
                read_patch(local)
                out["state"] = "local"
        except Exception as exc:
            out["state"] = "error"
            out["state_error"] = str(exc)
    if meta:
        out["downloaded_at"] = meta.get("downloaded_at")
    return out


def kibab_catalog(source: Path, board_name: str = "", *, model: str = "", sw: str = "",
                  category: str = "", force: bool = False) -> dict:
    phone_index = kibab_get_phone_index(KIBAB_CACHE, force=force)
    entries = phone_index.get("entries", [])
    profile = PROFILE_MANAGER.from_working_path(source)
    detect_name = profile.get("source_name", source.name) if profile else source.name
    target = kibab_detect_target(detect_name, board_name, entries, model_override=model, sw_override=sw)
    response = {
        "source": relpath(source),
        "source_name": source.name,
        "target": target,
        "phone_index_source": phone_index.get("source", ""),
        "phone_index_stale": bool(phone_index.get("cache_stale")),
        "warning": phone_index.get("warning", ""),
        "categories": [],
        "patches": [],
        "reported_count": 0,
        "official_url": target.get("entry", {}).get("official_url") if target.get("entry") else None,
    }
    if not target.get("resolved"):
        return response

    cat = kibab_get_catalog(KIBAB_CACHE, target["entry"], category=category, force=force)
    response.update({
        "categories": cat.get("categories", []),
        "patches": [_kibab_enrich_patch(x, source) for x in cat.get("patches", [])],
        "reported_count": cat.get("reported_count") or len(cat.get("patches", [])),
        "official_url": cat.get("source_url") or target["entry"].get("official_url"),
        "catalog_stale": bool(cat.get("cache_stale")),
        "catalog_source": cat.get("source", ""),
    })
    return response


def kibab_detail(patch_id: str, source: Path | None = None, *, force: bool = False) -> dict:
    detail = kibab_get_detail(KIBAB_CACHE, patch_id, force=force)
    local, meta = kibab_get_local_patch(KIBAB_REPO, str(patch_id))
    detail = dict(detail)
    detail.update({
        "storage": "local" if local else "cloud",
        "local": bool(local),
        "local_path": relpath(local) if local else None,
        "state": "cloud" if not local else "local",
        "state_error": None,
    })
    if local and source and source.is_file():
        try:
            detail.update(inspect_patch_state(source, local))
        except Exception as exc:
            detail["state"] = "error"
            detail["state_error"] = str(exc)
    if meta:
        detail["downloaded_at"] = meta.get("downloaded_at")
    return detail


def _backup_before_patch(source: Path, patch: Path, action: str) -> tuple[Path, Path]:
    """Keep exactly one hidden safety backup; it never appears in FF lists."""
    BACKUPS.mkdir(parents=True, exist_ok=True)
    backup = BACKUPS / "last_before_patch.bin"
    meta = BACKUPS / "last_before_patch.json"
    tmp = BACKUPS / ".last_before_patch.bin.tmp"
    shutil.copyfile(source, tmp)
    os.replace(tmp, backup)
    meta.write_text(json.dumps({
        "source": relpath(source),
        "patch": relpath(patch),
        "action": action,
        "created_at": time.time(),
        "size": source.stat().st_size,
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    return backup, meta


def _inplace_patch(source: Path, patch: Path, *, reverse: bool) -> dict:
    # apply_patch already verifies all expected bytes before writing anything.
    tmp_out = source.with_name(f".{source.name}.webui_patch_tmp.bin")
    try:
        report = apply_patch(source, patch, tmp_out, reverse=reverse)
        os.replace(tmp_out, source)
    finally:
        tmp_out.unlink(missing_ok=True)
    report["destination"] = str(source)
    report["destination_sha256"] = report.get("destination_sha256") or ""
    return report


def _load_toml_merged(path: Path, seen: set[Path] | None = None) -> dict:
    seen = set() if seen is None else set(seen)
    path = path.resolve()
    if path in seen:
        raise ValueError(f"Circular board include: {path}")
    if not path.is_relative_to(BOARDS_DIR.resolve()):
        raise ValueError("Board include outside installed board directory")
    seen.add(path)
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    board = data.get("board", {})
    base = {}
    parent = board.get("extends")
    if parent:
        base = deep_merge(base, _load_toml_merged(path.parent / parent, seen))
    for mixin in board.get("mixins", []):
        base = deep_merge(base, _load_toml_merged(path.parent / mixin, seen))
    return deep_merge(base, data)


def deep_merge(base: dict, override: dict) -> dict:
    out = dict(base)
    for k, v in override.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = deep_merge(out[k], v)
        else:
            out[k] = v
    return out


def _board_mentions_mmc(value) -> bool:
    if isinstance(value, dict):
        for k, v in value.items():
            if "MMC" in str(k).upper() or "SD_CARD" in str(k).upper() or _board_mentions_mmc(v):
                return True
    elif isinstance(value, (list, tuple)):
        return any(_board_mentions_mmc(x) for x in value)
    elif isinstance(value, str):
        u = value.upper()
        return "MMC" in u or "MMCI" in u or "SD_CARD" in u
    return False


def board_info(path: Path) -> dict:
    merged = _load_toml_merged(path)
    board = merged.get("board", {})
    keyboard = merged.get("keyboard", {})
    available = []
    raw = {}
    for name, value in keyboard.items():
        if name == "gpio" or not isinstance(value, list):
            continue
        phone = BOARD_KEY_TO_PHONE.get(name)
        if phone:
            available.append(phone)
            raw[name] = value

    peripheral_keys = {}
    peripherals = merged.get("peripheral", {})
    if isinstance(peripherals, dict):
        for dev_name, dev_cfg in peripherals.items():
            if not isinstance(dev_cfg, dict):
                continue
            key_cfg = dev_cfg.get("key")
            if isinstance(key_cfg, str):
                phone=BOARD_KEY_TO_PHONE.get(key_cfg)
                if phone:
                    available.append(phone)
                    peripheral_keys[dev_name]=key_cfg
            elif isinstance(key_cfg, dict):
                for pin_name, key_name in key_cfg.items():
                    phone=BOARD_KEY_TO_PHONE.get(key_name) if isinstance(key_name,str) else None
                    if phone:
                        available.append(phone)
                        peripheral_keys[f"{dev_name}:{pin_name}"]=key_name
            key_matrix=dev_cfg.get("keys", {})
            if isinstance(key_matrix,dict):
                for key_name, positions in key_matrix.items():
                    phone=BOARD_KEY_TO_PHONE.get(key_name)
                    if phone and isinstance(positions,list):
                        available.append(phone)
                        raw[key_name]=positions

    has_end = "end" in available
    end_mode = "native" if has_end else "unmapped"
    return {
        "vendor": board.get("vendor", ""),
        "model": board.get("model", path.stem),
        "available_phone_keys": sorted(set(available)),
        "raw_keyboard": raw,
        "peripheral_keys": peripheral_keys,
        "has_end_call": has_end,
        "end_mode": end_mode,
        "end_fallback_key": None,
        "supports_mmc": _board_mentions_mmc(merged),
        "warning": "" if has_end else "END_CALL is not declared by this board; F4 is sent without remapping.",

    }


def list_boards() -> list[dict]:
    out = [{"id":"auto","model":"Auto detect","vendor":"","available_phone_keys":[]}]
    if not BOARDS_DIR.exists():
        return out
    for p in sorted(BOARDS_DIR.glob("*.toml")):
        try:
            info = board_info(p)
        except Exception as exc:
            info = {"vendor": "", "model": p.stem, "available_phone_keys": [], "warning": str(exc)}
        out.append({"id": p.name, "path": relpath(p), **info})
    return out


class QMPClient:
    def __init__(self, host: str, port: int):
        self.host = host
        self.port = port
        self.sock: socket.socket | None = None
        self.file = None
        self.lock = threading.RLock()
        self.seq = 0

    def close(self):
        with self.lock:
            try:
                if self.file:
                    self.file.close()
            except Exception:
                pass
            try:
                if self.sock:
                    self.sock.close()
            except Exception:
                pass
            self.file = None
            self.sock = None

    def connect(self, timeout: float = 1.0):
        with self.lock:
            self.close()
            s = socket.create_connection((self.host, self.port), timeout=timeout)
            s.settimeout(5.0)
            self.sock = s
            self.file = s.makefile("rwb", buffering=0)
            greeting = self._read_obj()
            if "QMP" not in greeting:
                raise RuntimeError(f"Invalid QMP greeting: {greeting}")
            self._command_locked("qmp_capabilities", {})

    def _read_obj(self) -> dict:
        if not self.file:
            raise RuntimeError("QMP is not connected")
        while True:
            line = self.file.readline()
            if not line:
                raise ConnectionError("QMP connection closed")
            line = line.strip()
            if not line:
                continue
            return json.loads(line.decode("utf-8"))

    def _command_locked(self, execute: str, arguments: dict | None = None) -> dict:
        if not self.file:
            raise RuntimeError("QMP is not connected")
        self.seq += 1
        req_id = self.seq
        payload = {"execute": execute, "id": req_id}
        if arguments:
            payload["arguments"] = arguments
        self.file.write((json.dumps(payload, separators=(",", ":")) + "\n").encode("utf-8"))
        while True:
            msg = self._read_obj()
            # QMP events can arrive while waiting for a command response.
            if msg.get("id") != req_id:
                continue
            if "error" in msg:
                err = msg["error"]
                raise RuntimeError(err.get("desc") or str(err))
            return msg.get("return", {})

    def command(self, execute: str, arguments: dict | None = None) -> dict:
        with self.lock:
            try:
                return self._command_locked(execute, arguments)
            except (OSError, ConnectionError, BrokenPipeError):
                self.close()
                raise


class EmulatorManager:
    def __init__(self):
        self.lock = threading.RLock()
        self.proc: subprocess.Popen | None = None
        self.qmp = QMPClient(QMP_HOST, QMP_PORT)
        self.config: dict = {}
        self.log_handle = None
        self.started_at = 0.0
        self.last_error = ""
        self.last_key = None
        self.screen_lock = threading.Lock()
        self.screen_png = RUNTIME / "screen.png"
        self.screen_ppm = RUNTIME / "screen.ppm"
        self.last_screen_at = 0.0
        self.gsm_tap = GSMTapRecorder()

    def _alive(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def status(self) -> dict:
        with self.lock:
            running = self._alive()
            if self.proc is not None and not running:
                rc = self.proc.poll()
            else:
                rc = None
            return {
                "running": running,
                "pid": self.proc.pid if running and self.proc else None,
                "returncode": rc,
                "started_at": self.started_at or None,
                "uptime": round(time.time() - self.started_at, 1) if running else 0,
                "config": self.config,
                "last_error": self.last_error,
                "last_key": self.last_key,
                "qmp": f"{QMP_HOST}:{QMP_PORT}",
                "serial_bridge": SERIAL_BRIDGE.status(),
                "obex": PHONE_OBEX.status(),
            }

    def start(self, cfg: dict) -> dict:
        with self.lock:
            if self._alive():
                raise RuntimeError("QEMU is already running")
            if not QEMU_EXE.exists():
                raise FileNotFoundError(f"QEMU not found: {QEMU_EXE}")
            transparent_proxy=bool(cfg.get("transparent_proxy",False))
            if transparent_proxy and not TRANSPARENT_RUNTIME:
                raise RuntimeError("Transparent HTTP requires RESTART-TRANSPARENT.cmd")
            if transparent_proxy and not bool(cfg.get("gsm",True)):
                raise RuntimeError("Transparent HTTP requires GSM/GPRS")
            if transparent_proxy and not proxy_origin_ready():
                raise RuntimeError("Updated local HTTP proxy is not ready; restart using RESTART-TRANSPARENT.cmd")


            source_flash = safe_resolve(ROOT, str(cfg.get("flash", "")), (".bin",))
            if not source_flash.is_file():
                raise FileNotFoundError(f"Fullflash not found: {source_flash}")

            board_name = Path(str(cfg.get("board", "auto"))).name
            if board_name == "auto":
                board_name = detect_board(QEMU_EXE, source_flash, BOARDS_DIR)
            board = (BOARDS_DIR / board_name).resolve()
            if board.parent != BOARDS_DIR.resolve() or not board.is_file():
                raise FileNotFoundError(f"Board not found: {board_name}")
            binfo = board_info(board)

            persistent = bool(cfg.get("persistent", True))
            direct_writable = bool(cfg.get("writable", False))
            profile = None
            flash = source_flash
            writable = direct_writable
            if persistent:
                profile = PROFILE_MANAGER.ensure(source_flash, board_name, binfo.get("model", ""))
                flash = Path(profile["phone"]).resolve()
                writable = True

            mmc_enabled = bool(cfg.get("mmc_enabled", False))
            if mmc_enabled and not profile:
                profile = PROFILE_MANAGER.ensure(source_flash, board_name, binfo.get("model", ""))
            if mmc_enabled and not binfo.get("supports_mmc", False):
                raise ValueError("The selected board has no MMC/SD signals in its board definition")

            sim = str(cfg.get("sim", "virtual"))
            if sim not in {"none", "virtual"}:
                raise ValueError("SIM must be 'none' or 'virtual'")
            startup = str(cfg.get("startup", "ONLINE")).upper()
            if startup not in {"ONLINE", "OFFLINE", "PTEST"}:
                raise ValueError("Unsupported startup scenario")
            timing = str(cfg.get("timing", "precise"))
            if timing not in {"precise", "fast"}:
                raise ValueError("Unsupported timing mode")
            operator = re.sub(r"\D", "", str(cfg.get("operator", "00101")))[:12] or "00101"
            otp0 = re.sub(r"[^0-9A-Fa-f]", "", str(cfg.get("otp0", ""))).upper()
            otp1 = re.sub(r"[^0-9A-Fa-f]", "", str(cfg.get("otp1", ""))).upper()
            if len(otp0) % 2 or len(otp1) % 2:
                raise ValueError("OTP values must contain an even number of hex digits")

            headless = bool(cfg.get("headless", False))
            serial_backend = str(cfg.get("serial_backend", "webui_tcp"))
            if serial_backend not in {"webui_tcp", "virtual_com"}:
                raise ValueError("Unsupported USART0 backend")
            serial_qemu_device = str(cfg.get("serial_qemu_device", "COM8")).strip().upper()
            serial_webui_device = str(cfg.get("serial_webui_device", "COM9")).strip().upper()
            serial_baudrate = int(cfg.get("serial_baudrate", 115200))
            if serial_baudrate <= 0:
                raise ValueError("Serial baudrate must be positive")
            if serial_backend == "virtual_com":
                if not serial_qemu_device or not serial_webui_device:
                    raise ValueError("Both QEMU and WebUI COM ports are required")
                if serial_qemu_device == serial_webui_device:
                    raise ValueError("QEMU and WebUI must use different ends of a virtual COM pair")
                detected = {str(p.get("device", "")).upper() for p in available_serial_ports()}
                missing = [p for p in (serial_qemu_device, serial_webui_device) if p not in detected]
                if missing:
                    known = ", ".join(sorted(detected)) or "none"
                    raise RuntimeError(
                        f"Virtual COM port(s) not found: {', '.join(missing)}. "
                        f"Create a null-modem pair {serial_qemu_device} <-> {serial_webui_device}; detected: {known}"
                    )

            env = os.environ.copy()
            # The new launcher owns the hardware configuration; never inherit old PMB887X settings.
            env = {k:v for k,v in env.items() if not k.startswith("PMB887X_")}
            env.pop("SIEMENS_TRANSPARENT_HTTP",None)
            if transparent_proxy:
                env["SIEMENS_TRANSPARENT_HTTP"]="1"

            mmc_dir = Path(profile["mmc_dir"]).resolve() if mmc_enabled and profile else None
            if mmc_dir is not None:
                mmc_dir.mkdir(parents=True, exist_ok=True)
            packet_trace=(RUNTIME / "gsm-trace.pcap") if bool(cfg.get("packet_trace",False)) and bool(cfg.get("gsm",True)) else None
            args = build_command(QEMU_EXE,flash,board,
                writable=writable,sim=sim,startup=startup,operator=operator,
                serial_backend=serial_backend,serial_device=serial_qemu_device,
                serial_host=SERIAL_HOST,serial_port=SERIAL_PORT,qmp_host=QMP_HOST,qmp_port=QMP_PORT,
                headless=headless,mmc_dir=mmc_dir,otp0=otp0,otp1=otp1,gsm=bool(cfg.get("gsm",True)),packet_trace=packet_trace)

            for p in (RUNTIME / "qemu.log", RUNTIME / "serial.log", self.screen_png, self.screen_ppm):
                try:
                    p.unlink(missing_ok=True)
                except Exception:
                    pass

            self.gsm_tap.stop()
            if packet_trace is not None:
                self.gsm_tap.start(RUNTIME / "gsm-signaling.pcap")
            PHONE_OBEX.reset_session()
            if serial_backend == "virtual_com":
                SERIAL_BRIDGE.start(backend="serial", device=serial_webui_device, baudrate=serial_baudrate)
            else:
                SERIAL_BRIDGE.start(backend="tcp")
            self.log_handle = (RUNTIME / "qemu.log").open("ab", buffering=0)
            creationflags = 0
            if os.name == "nt" and headless:
                creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)

            self.proc = subprocess.Popen(
                args,
                cwd=ROOT,
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=self.log_handle,
                stderr=subprocess.STDOUT,
                creationflags=creationflags,
            )
            self.started_at = time.time()
            self.last_error = ""
            self.config = {
                "flash": relpath(flash), "source_flash": relpath(source_flash),
                "board": board_name, "sim": sim, "startup": startup,
                "timing": timing, "operator": operator, "otp0": otp0, "otp1": otp1,
                "headless": headless, "writable": writable, "persistent": persistent,
                "packet_trace": bool(packet_trace),
                "transparent_proxy": transparent_proxy,
                "profile_id": profile.get("id") if profile else None,
                "profile": profile, "mmc_enabled": mmc_enabled,
                "serial_backend": serial_backend,
                "serial_qemu_device": serial_qemu_device,
                "serial_webui_device": serial_webui_device,
                "serial_baudrate": serial_baudrate,
                "board_info": binfo,
                "command": args,
            }

        deadline = time.time() + 35.0
        last_exc = None
        while time.time() < deadline:
            if self.proc and self.proc.poll() is not None:
                SERIAL_BRIDGE.stop()
                PHONE_OBEX.reset_session()
                self.gsm_tap.stop()
                raise RuntimeError(f"QEMU exited during startup with code {self.proc.returncode}. Check webui/runtime/qemu.log")
            try:
                self.qmp.connect(timeout=0.75)
                return self.status()
            except Exception as exc:
                last_exc = exc
                time.sleep(0.2)
        self.last_error = f"QMP did not become ready: {last_exc}"
        raise RuntimeError(self.last_error)

    def stop(self) -> dict:
        with self.lock:
            if not self._alive():
                self.gsm_tap.stop()
                self.qmp.close()
                PHONE_OBEX.reset_session()
                SERIAL_BRIDGE.stop()
                return self.status()
            try:
                self.qmp.command("quit")
            except Exception:
                try:
                    self.proc.terminate()
                except Exception:
                    pass
            proc = self.proc
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=3)
        with self.lock:
            self.gsm_tap.stop()
            self.qmp.close()
            PHONE_OBEX.reset_session()
            SERIAL_BRIDGE.stop()
            if self.log_handle:
                try: self.log_handle.close()
                except Exception: pass
                self.log_handle = None
            return self.status()

    def control(self, command: str) -> dict:
        if not self._alive():
            raise RuntimeError("QEMU is not running")
        mapping = {"reset": "system_reset", "pause": "stop", "resume": "cont"}
        if command not in mapping:
            raise ValueError("Unknown control command")
        self.qmp.command(mapping[command])
        return self.status()

    def key(self, key: str, down: bool) -> dict:
        if not self._alive():
            raise RuntimeError("QEMU is not running")

        requested_qcode = PHONE_TO_QCODE.get(key)
        if not requested_qcode:
            raise ValueError(f"Unknown phone key: {key}")

        qcode = requested_qcode
        effective_key = key
        fallback = None

        # The current QEMU boards bind END_CALL directly to native F4.
        # Never silently translate it to another physical key.
        event = {
            "events": [{
                "type": "key",
                "data": {"down": bool(down), "key": {"type": "qcode", "data": qcode}},
            }]
        }
        self.qmp.command("input-send-event", event)
        self.last_key = {
            "key": key,
            "requested_qcode": requested_qcode,
            "effective_key": effective_key,
            "qcode": qcode,
            "fallback": fallback,
            "down": bool(down),
            "at": time.time(),
        }
        return self.last_key

    def capture_screen(self, min_interval: float = 0.075) -> bytes:
        if not self._alive():
            raise RuntimeError("QEMU is not running")
        with self.screen_lock:
            now = time.time()
            if self.screen_png.exists() and now - self.last_screen_at < min_interval:
                return self.screen_png.read_bytes()

            # PPM is always available in QEMU; PNG screendump depends on how QEMU
            # was compiled. Converting the tiny 132x176/240x320 frame here keeps
            # the control panel independent of libpng in the emulator build.
            qemu_rel = relpath(self.screen_ppm)
            self.qmp.command("screendump", {"filename": qemu_rel, "format": "ppm"})
            if not self.screen_ppm.exists():
                raise RuntimeError("QEMU reported screendump success but no PPM file appeared")
            png = ppm_to_png(self.screen_ppm.read_bytes())
            self.screen_png.write_bytes(png)
            self.last_screen_at = now
            return png


EMULATOR = EmulatorManager()


def ppm_to_png(data: bytes) -> bytes:
    if not data.startswith(b"P6"):
        raise ValueError("Unsupported screendump: expected binary PPM (P6)")
    pos = 2

    def token() -> bytes:
        nonlocal pos
        while pos < len(data):
            if data[pos:pos+1] == b"#":
                end = data.find(b"\n", pos)
                pos = len(data) if end < 0 else end + 1
            elif data[pos] in b" \t\r\n":
                pos += 1
            else:
                break
        start = pos
        while pos < len(data) and data[pos] not in b" \t\r\n#":
            pos += 1
        return data[start:pos]

    width = int(token())
    height = int(token())
    maxval = int(token())
    if maxval != 255:
        raise ValueError(f"Unsupported PPM maxval: {maxval}")
    # The maxval token is followed by one whitespace delimiter. Do not skip
    # arbitrary whitespace bytes here: the first RGB pixel may itself begin
    # with 0x20/0x0A and is binary data. Accept CRLF as one delimiter.
    if pos >= len(data) or data[pos] not in b" \t\r\n":
        raise ValueError("Invalid PPM header delimiter")
    if data[pos:pos + 2] == b"\r\n":
        pos += 2
    else:
        pos += 1
    pixels = data[pos:pos + width * height * 3]
    if len(pixels) != width * height * 3:
        raise ValueError("Truncated PPM screendump")

    raw = b"".join(b"\x00" + pixels[y * width * 3:(y + 1) * width * 3] for y in range(height))

    def chunk(kind: bytes, payload: bytes) -> bytes:
        return struct.pack(">I", len(payload)) + kind + payload + struct.pack(">I", zlib.crc32(kind + payload) & 0xFFFFFFFF)

    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(raw, 6))
        + chunk(b"IEND", b"")
    )


def tail_text(path: Path, lines: int = 250) -> str:
    if not path.exists():
        return ""
    # Logs are small in normal use. Read a bounded tail for robustness.
    with path.open("rb") as f:
        try:
            f.seek(-min(path.stat().st_size, 512 * 1024), os.SEEK_END)
        except OSError:
            pass
        raw = f.read()
    text = raw.decode("utf-8", errors="replace")
    return "\n".join(text.splitlines()[-lines:])


def default_config() -> dict:
    flashes = list_fullflashes()
    flash_id = ""
    for preferred in ("CX70_FW56_recalc_nosim.bin", "CX70_FW56_recalc.bin"):
        match = next((f for f in flashes if f["name"] == preferred), None)
        if match:
            flash_id = match["id"]
            break
    if not flash_id and flashes:
        flash_id = flashes[0]["id"]
    return {
        "flash": flash_id,
        "board": "auto",
        "sim": "virtual",
        "startup": "ONLINE",
        "timing": "precise",
        "operator": "00101",
        "otp0": "",
        "otp1": "",
        "headless": True,
        "persistent": True,
        "writable": False,
        "mmc_enabled": False,
        "serial_backend": "webui_tcp",
        "serial_qemu_device": "COM8",
        "serial_webui_device": "COM9",
        "serial_baudrate": 115200,
    }



def current_profile() -> dict | None:
    cfg = EMULATOR.config if isinstance(EMULATOR.config, dict) else {}
    pid = cfg.get("profile_id")
    if pid:
        p = PROFILE_MANAGER.read_profile(str(pid))
        if p:
            return p
    flash = cfg.get("flash")
    if flash:
        try:
            return PROFILE_MANAGER.from_working_path(safe_resolve(ROOT, str(flash), (".bin",)))
        except Exception:
            pass
    return None


def resolve_profile_from_request(body: dict, create: bool = False) -> dict:
    pid = str(body.get("profile_id") or "").strip()
    if pid:
        p = PROFILE_MANAGER.read_profile(pid)
        if not p:
            raise FileNotFoundError(f"Profile not found: {pid}")
        return p
    active = current_profile()
    if active:
        return active
    source_id = str(body.get("source") or body.get("flash") or "").strip()
    board_name = Path(str(body.get("board") or "auto")).name
    if not source_id:
        raise ValueError("No active phone profile. Select a FullFlash first.")
    source = safe_resolve(ROOT, source_id, (".bin",))
    if not source.is_file():
        raise FileNotFoundError(source)
    if not create:
        # Return an existing profile for this source if present.
        src = str(source.resolve())
        for item in PROFILE_MANAGER.list_profiles():
            if str(Path(item.get("source", "")).resolve()) == src:
                return item
        raise FileNotFoundError("No working profile exists for the selected FullFlash")
    if board_name == "auto":
        board_name = detect_board(QEMU_EXE, source, BOARDS_DIR)
    board = (BOARDS_DIR / board_name).resolve()
    binfo = board_info(board) if board.is_file() else {"model": Path(board_name).stem}
    return PROFILE_MANAGER.ensure(source, board_name, binfo.get("model", ""))


def host_volume(profile: dict, volume: str) -> Path:
    if volume == "mmc":
        base = Path(profile["mmc_dir"])
    elif volume == "staging":
        base = FILE_STAGING
    else:
        raise ValueError("Unknown host volume")
    base.mkdir(parents=True, exist_ok=True)
    return base


PHONE_DRIVE_SPECS = [
    {"id": "0", "label": "Drive 0", "name": "Data", "candidates": ["0:", "Drive 0", "Data"]},
    {"id": "1", "label": "Drive 1", "name": "Cache", "candidates": ["1:", "Drive 1", "Cache"]},
    {"id": "2", "label": "Drive 2", "name": "Config", "candidates": ["2:", "Drive 2", "Config"]},
]


def _clean_phone_rel(rel: str) -> str:
    rel = str(rel or "").replace("\\", "/").strip("/")
    parts = []
    for part in rel.split("/") if rel else []:
        if part in ("", "."):
            continue
        if part == "..":
            if parts:
                parts.pop()
            continue
        parts.append(part)
    return "/".join(parts)


def _livefs_ready() -> bool:
    # Availability means QEMU is physically attached to the shared USART0 bridge.
    # The Native CGSN session itself is entered lazily on the first operation.
    return bool(getattr(SERIAL_BRIDGE, "connected", False)
                and EMULATOR.config.get("board") == "siemens-cx70.toml"
                and not PHONE_OBEX.connected
                and PHONE_OBEX.mode in {"disconnected", "at", "idle"})


FFS_TRANSLATOR = ROOT / "FS-TRANSLATOR"
FFS_MIRROR = FFS_TRANSLATOR / "drive"


def _mirror_ready() -> bool:
    return all((FFS_MIRROR / drive).is_dir() for drive in ("0", "1", "2"))


def _mirror_path(drive: str, rel: str = "") -> Path:
    if drive not in {"0", "1", "2"}:
        raise ValueError(f"Unknown mirror drive: {drive}")
    return safe_volume_path(FFS_MIRROR / drive, _clean_phone_rel(rel))


def refresh_ffs_mirror() -> dict:
    script = FFS_TRANSLATOR / "ffs_drive.py"
    if not script.is_file():
        raise FileNotFoundError(script)
    proc = subprocess.run(
        [sys.executable, str(script), "refresh", "--letter", "S"],
        cwd=FFS_TRANSLATOR,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
    )
    if proc.returncode:
        raise RuntimeError((proc.stdout + "\n" + proc.stderr)[-8000:])
    manifest = FFS_MIRROR / "manifest.json"
    return json.loads(manifest.read_text(encoding="utf-8"))


def _livefs_path(drive: str, rel: str = "") -> str:
    drive = str(drive or "").strip()
    if drive not in {"0", "1", "2"}:
        raise ValueError(f"LiveFS supports Siemens drives 0/1/2, got {drive!r}")
    rel = _clean_phone_rel(rel)
    root = f"{drive}:\\"
    return root + rel.replace("/", "\\") if rel else root


def _livefs_ensure():
    if not _livefs_ready():
        raise RuntimeError("Native FS requires CX70 FW56 and USART0 in AT mode")
    with LIVE_STATE.session():
        if not LIVE_STATE.at.native_session_active:
            LIVE_STATE.connect()
    return LIVE_STATE.fs


def _livefs_items(drive: str, rel: str) -> list[dict]:
    fs = _livefs_ensure()
    out = []
    for ent in fs.list_dir(_livefs_path(drive, rel)):
        item = ent.as_dict()
        item["type"] = "dir" if ent.is_dir else "file"
        out.append(item)
    return out


def _livefs_rename_target(drive: str, rel: str, new_name: str) -> tuple[str, str]:
    rel = _clean_phone_rel(rel)
    if not rel:
        raise ValueError("Cannot rename drive root")
    parts = rel.split("/")
    parts[-1] = sanitize_filename(new_name, parts[-1])
    return _livefs_path(drive, rel), _livefs_path(drive, "/".join(parts))


def phone_drive_catalog(profile: dict | None = None) -> list[dict]:
    # Native LiveFS is preferred for the internal Siemens drives whenever the
    # running QEMU is attached to USART0. OBEX remains available as fallback.
    mirror = _mirror_ready()
    native = _livefs_ready() and not mirror
    root_items = []
    root_error = ""
    if not native and PHONE_OBEX.connected:
        try:
            root_items = PHONE_OBEX.list("/")
        except Exception as exc:
            root_error = str(exc)
    folders = {str(x.get("name", "")).casefold(): str(x.get("name", "")) for x in root_items if x.get("type") == "dir"}
    out = []
    for spec in PHONE_DRIVE_SPECS:
        if mirror:
            out.append({
                "id": spec["id"], "label": spec["label"], "name": spec["name"],
                "remote": spec["id"], "available": True,
                "transport": "flash-mirror", "error": "",
            })
            continue
        if native:
            out.append({
                "id": spec["id"], "label": spec["label"], "name": spec["name"],
                "remote": f"{spec['id']}:", "available": True,
                "transport": "livefs", "error": "",
            })
            continue
        remote = None
        for candidate in spec["candidates"]:
            hit = folders.get(candidate.casefold())
            if hit:
                remote = hit
                break
        out.append({
            "id": spec["id"],
            "label": spec["label"],
            "name": spec["name"],
            "remote": remote or spec["name"],
            "available": bool(PHONE_OBEX.connected and remote),
            "transport": "obex",
            "error": "" if remote else (root_error or ("Диск не виден по OBEX" if PHONE_OBEX.connected else "Запусти QEMU: LiveFS подключится к USART0 автоматически")),
        })
    mirror_mmc = (FFS_MIRROR / "MMC").is_dir()
    out.append({
        "id": "mmc", "label": "MMC", "name": "Карта памяти", "remote": "",
        "available": bool(profile or mirror_mmc), "transport": "local-mmc" if profile else "flash-mirror",
        "error": "" if (profile or mirror_mmc) else "Сначала создай рабочий профиль",
    })
    return out


def phone_remote_path(drive: str, rel: str, profile: dict | None = None) -> tuple[str, Path | str]:
    rel = _clean_phone_rel(rel)
    if drive == "mmc":
        if not profile and (FFS_MIRROR / "MMC").is_dir():
            return "mirror", safe_volume_path(FFS_MIRROR / "MMC", rel)
        if not profile:
            raise FileNotFoundError("No active phone profile")
        base = Path(profile["mmc_dir"])
        base.mkdir(parents=True, exist_ok=True)
        return "local", safe_volume_path(base, rel)
    if drive in {"0", "1", "2"} and _mirror_ready():
        return "mirror", _mirror_path(drive, rel)
    item = next((x for x in phone_drive_catalog(profile) if x["id"] == drive), None)
    if not item:
        raise ValueError(f"Unknown phone drive: {drive}")
    if not item["available"]:
        raise ObexError(f"{item['label']} / {item['name']} недоступен: {item['error']}")
    remote = "/" + str(item["remote"]).strip("/")
    if rel:
        remote += "/" + rel
    return "obex", remote


def pc_roots() -> dict:
    roots = []
    if os.name == "nt":
        for letter in "ABCDEFGHIJKLMNOPQRSTUVWXYZ":
            root = Path(f"{letter}:\\")
            try:
                if root.exists():
                    roots.append({"id": letter, "label": f"{letter}:\\", "path": str(root)})
            except OSError:
                pass
    else:
        roots.append({"id": "root", "label": "/", "path": "/"})
    home = str(Path.home())
    return {"roots": roots, "home": home}


def pc_resolve(raw: str) -> Path:
    raw = str(raw or "").strip()
    p = Path(raw).expanduser() if raw else Path.home()
    if not p.is_absolute():
        p = Path.home() / p
    return p.resolve(strict=False)


def pc_list_dir(raw: str) -> tuple[Path, list[dict]]:
    base = pc_resolve(raw)
    if not base.exists():
        raise FileNotFoundError(base)
    if not base.is_dir():
        raise NotADirectoryError(base)
    items = []
    for child in base.iterdir():
        try:
            st = child.stat()
        except OSError:
            continue
        items.append({
            "name": child.name,
            "type": "dir" if child.is_dir() else "file",
            "size": 0 if child.is_dir() else st.st_size,
            "modified": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(st.st_mtime)),
        })
    items.sort(key=lambda x: (x["type"] != "dir", x["name"].casefold()))
    return base, items


def file_manager_status() -> dict:
    p = current_profile()
    cfg = EMULATOR.config if isinstance(EMULATOR.config, dict) else {}
    binfo = cfg.get("board_info") or {}
    return {
        "ok": True,
        "profile": p,
        "running": EMULATOR._alive(),
        "source_flash": cfg.get("source_flash"),
        "working_flash": cfg.get("flash"),
        "persistent": bool(cfg.get("persistent")),
        "mmc_enabled": bool(cfg.get("mmc_enabled")),
        "mmc_supported": bool(binfo.get("supports_mmc")),
        "livefs": {"available": _livefs_ready(), "connected": bool(LIVE_STATE.at.native_session_active)},
        "flash_mirror": {"available": _mirror_ready(), "path": str(FFS_MIRROR)},
        "serial": SERIAL_BRIDGE.status(),
        "obex": PHONE_OBEX.status(),
    }


def gprs_diagnostics(attach=False):
    """User-initiated diagnostics and optional auto network selection."""
    if not EMULATOR._alive():
        raise RuntimeError("Start the virtual phone first")
    with PHONE_OBEX.lock:
        if PHONE_OBEX.connected or PHONE_OBEX.mode not in {"disconnected","at","idle"}:
            raise RuntimeError("Disconnect OBEX before using modem diagnostics")
        if not SERIAL_BRIDGE.connected:
            raise RuntimeError("USART is not connected")
        results = {}
        def run(command, timeout=5.0):
            try:
                response=PHONE_OBEX._at(command,timeout=timeout)
                lines=[line.strip() for line in re.split(r"[\r\n]+",response)
                       if re.match(r"^(?:OK|ERROR|\+CME ERROR|\+C(?:REG|GREG|GATT|OPS|GACT|GPADDR|GDCONT):)",line.strip())]
                results[command]=lines or ["No recognized response"]
            except Exception as exc:
                results[command]=["ERROR: "+str(exc)[:220]]
            return " ".join(results[command])
        def registered(answer):
            return bool(re.search(r"\+CREG:\s*(?:\d+\s*,\s*)?[15](?:\s*,|\s|$)",answer))
        def attached(answer):
            return bool(re.search(r"\+CGATT:\s*1(?:\s|$)",answer))
        initial=run("AT")
        if "OK" not in initial:
            return results
        reg=run("AT+CREG?")
        if attach:
            if not registered(reg):
                run("AT+COPS=0",timeout=10.0)
                # Firmware may need a short period to search and register.
                for _ in range(4):
                    time.sleep(2)
                    reg=run("AT+CREG?")
                    if registered(reg):
                        break
            if registered(reg):
                if not attached(run("AT+CGATT?")):
                    run("AT+CGATT=1",timeout=10.0)
            else:
                results["AUTO"]=["GSM registration not ready; select 00101 or retry after network search."]
        run("AT+COPS?")
        run("AT+CGREG?")
        run("AT+CGATT?")
        # A registered/attached handset does not necessarily have an active PDP context.
        run("AT+CGDCONT?")
        run("AT+CGACT?")
        run("AT+CGPADDR=1")
        return results

def gprs_pdp_test():
    """Only use a previously undefined context; clean it up after the probe."""
    if not EMULATOR._alive():
        raise RuntimeError("Start the virtual phone first")
    with PHONE_OBEX.lock:
        if PHONE_OBEX.connected or PHONE_OBEX.mode not in {"disconnected","at","idle"}:
            raise RuntimeError("Disconnect OBEX before using modem diagnostics")
        if not SERIAL_BRIDGE.connected:
            raise RuntimeError("USART is not connected")
        results={}
        def run(cmd,timeout=6.0,label=None):
            try:
                response=PHONE_OBEX._at(cmd,timeout=timeout)
                lines=[s.strip() for s in re.split(r"[\r\n]+", response)
                       if re.match(r"^(?:OK|ERROR|\+CME ERROR|\+C(?:REG|GREG|GATT|GACT|GPADDR|GDCONT):)",s.strip())]
                lines=lines or ["No recognized response"]
            except Exception as exc:
                lines=["ERROR: "+str(exc)[:220]]
            results[label or cmd]=lines
            return lines
        def has_ok(lines):
            return "OK" in lines and not any("ERROR" in s for s in lines)
        reg=run("AT+CGREG?")
        att=run("AT+CGATT?")
        if not (any(re.match(r"\+CGREG:\s*\d+\s*,\s*[15](?:\s|,|$)",s) for s in reg)
                and any(re.match(r"\+CGATT:\s*1(?:\s|$)",s) for s in att)):
            results["PDP TEST"]=["GPRS is not registered/attached; run auto-connect and wait."]
            return results
        definitions=run("AT+CGDCONT?")
        active=run("AT+CGACT?")
        if not (has_ok(definitions) and has_ok(active)):
            results["PDP TEST"]=["Unable to read contexts safely; no changes made."]
            return results
        if any(re.match(r"\+CGDCONT:\s*1(?:,|\s|$)",s) for s in definitions) or any(re.match(r"\+CGACT:\s*\d+\s*,\s*1(?:\s|,|$)",s) for s in active):
            results["PDP TEST"]=["Context 1 already defined or a session active; no changes made."]
            return results
        define='AT+CGDCONT=1,"IP","internet"'
        activation_attempted=False
        # Context 1 is confirmed unused; cleanup covers an ambiguous modem timeout too.
        try:
            if has_ok(run(define,timeout=8)):
                activation_attempted=True
                run("AT+CGACT=1,1",timeout=12)
                run("AT+CGACT?",label="AT+CGACT? [after activation]")
                run("AT+CGPADDR=1",label="AT+CGPADDR=1 [test]")
        finally:
            if activation_attempted:
                run("AT+CGACT=0,1",timeout=8,label="AT+CGACT=0,1 [cleanup]")
            run("AT+CGDCONT=1",timeout=6,label="AT+CGDCONT=1 [cleanup]")
        return results

class Handler(BaseHTTPRequestHandler):
    server_version = "SGoldControl/0.1"

    def log_message(self, fmt, *args):
        sys.stdout.write("[%s] %s\n" % (self.log_date_time_string(), fmt % args))

    def _json(self, obj, status=200):
        data = json.dumps(obj, ensure_ascii=False, indent=None, separators=(",", ":")).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _download(self, data: bytes, filename: str, ctype: str = "application/octet-stream"):
        filename = sanitize_filename(filename, "download.bin")
        quoted = urllib.parse.quote(filename)
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Content-Disposition", f"attachment; filename*=UTF-8''{quoted}")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _error(self, exc, status=400):
        if isinstance(exc, FileNotFoundError):
            status = 404
        self._json({"ok": False, "error": str(exc), "type": type(exc).__name__}, status)

    def _read_json(self) -> dict:
        n = int(self.headers.get("Content-Length", "0") or 0)
        if n > 2 * 1024 * 1024:
            raise ValueError("JSON request too large")
        raw = self.rfile.read(n) if n else b"{}"
        return json.loads(raw.decode("utf-8"))

    def _serve_static(self, request_path: str):
        rel = "index.html" if request_path in ("", "/") else request_path.lstrip("/")
        path = (STATIC / rel).resolve()
        if STATIC.resolve() not in path.parents or not path.is_file():
            self.send_error(404)
            return
        data = path.read_bytes()
        ctype = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        # SGOLD_LIVE_DEBUGGER_GET_BEGIN
        if _live_debugger_handle_get(self):
            return
        # SGOLD_LIVE_DEBUGGER_GET_END
        u = urllib.parse.urlparse(self.path)
        path = u.path
        q = urllib.parse.parse_qs(u.query)
        try:
            if path == "/gprs-test":
                page=b"<html><head><title>GPRS OK</title></head><body><h1>GPRS OK</h1><p>Siemens native HTTP test</p></body></html>"
                agent=self.headers.get("User-Agent","")[:160].replace("\\r"," ").replace("\\n"," ")
                with (RUNTIME/"gprs-test.log").open("a",encoding="utf-8") as log:
                    log.write(time.strftime("%Y-%m-%d %H:%M:%S")+" HTTP GET /gprs-test "+agent+"\\n")
                self.send_response(200)
                self.send_header("Content-Type","text/html; charset=us-ascii")
                self.send_header("Content-Length",str(len(page)))
                self.send_header("Cache-Control","no-store")
                self.end_headers()
                self.wfile.write(page)
                return
            if path == "/api/config":
                self._json({
                    "ok": True,
                    "defaults": default_config(),
                    "fullflashes": list_fullflashes(),
                    "boards": list_boards(),
                    "patches": list_patches(),
                    "profiles": PROFILE_MANAGER.list_profiles(),
                    "status": EMULATOR.status(),
                    "qemu_found": QEMU_EXE.exists(),
                    "transparent_proxy_supported": TRANSPARENT_RUNTIME,
                    "qemu": relpath(QEMU_EXE),
                    "phone_to_qcode": PHONE_TO_QCODE,
                })
                return
            if path == "/api/status":
                self._json({"ok": True, **EMULATOR.status()})
                return
            if path == "/api/files/status":
                self._json(file_manager_status())
                return
            if path == "/api/files/pc/roots":
                self._json({"ok": True, **pc_roots()})
                return
            if path == "/api/files/phone/download":
                rel = urllib.parse.unquote(q.get("path", [""])[0])
                drive = q.get("drive", [""])[0]
                pid = q.get("profile_id", [""])[0]
                profile = PROFILE_MANAGER.read_profile(pid) if pid else current_profile()
                if drive in {"0", "1", "2"} and _livefs_ready():
                    target = _livefs_path(drive, rel)
                    data = _livefs_ensure().get_file(target)
                    name = Path(rel.replace("\\", "/")).name
                elif drive:
                    kind, target = phone_remote_path(drive, rel, profile)
                    if kind in {"local", "mirror"}:
                        target = Path(target)
                        if not target.is_file():
                            raise FileNotFoundError(target)
                        data = target.read_bytes()
                        name = target.name
                    else:
                        data = PHONE_OBEX.get_file(str(target))
                        name = Path(str(target).replace("\\", "/")).name
                else:
                    data = PHONE_OBEX.get_file(rel)
                    name = Path(rel.replace("\\", "/")).name
                self._download(data, name or "phone-file.bin")
                return
            if path == "/api/files/pc/download":
                target = pc_resolve(urllib.parse.unquote(q.get("path", [""])[0]))
                if not target.is_file():
                    raise FileNotFoundError(target)
                self._download(target.read_bytes(), target.name)
                return
            if path == "/api/files/host/download":
                pid = q.get("profile_id", [""])[0]
                profile = PROFILE_MANAGER.read_profile(pid) if pid else current_profile()
                if not profile:
                    raise FileNotFoundError("No active phone profile")
                volume = q.get("volume", ["mmc"])[0]
                rel = urllib.parse.unquote(q.get("path", [""])[0])
                target = safe_volume_path(host_volume(profile, volume), rel)
                if not target.is_file():
                    raise FileNotFoundError(target)
                self._download(target.read_bytes(), target.name)
                return
            if path == "/api/screen.png":
                try:
                    data = EMULATOR.capture_screen()
                except Exception as exc:
                    self._error(exc, 503)
                    return
                self.send_response(200)
                self.send_header("Content-Type", "image/png")
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "no-store, max-age=0")
                self.end_headers()
                self.wfile.write(data)
                return
            if path == "/api/log":
                kind = q.get("kind", ["qemu"])[0]
                lines = max(20, min(2000, int(q.get("lines", ["300"])[0])))
                log_path = RUNTIME / ("serial.log" if kind == "serial" else "qemu.log")
                self._json({"ok": True, "kind": kind, "text": tail_text(log_path, lines)})
                return
            if path.startswith("/api/"):
                self.send_error(404)
                return
            self._serve_static(path)
        except Exception as exc:
            self._error(exc, 500)

    def do_POST(self):
        # SGOLD_LIVE_DEBUGGER_POST_BEGIN
        if _live_debugger_handle_post(self):
            return
        # SGOLD_LIVE_DEBUGGER_POST_END
        u = urllib.parse.urlparse(self.path)
        path = u.path
        q = urllib.parse.parse_qs(u.query)
        try:
            if path == "/api/gprs/status":
                self._read_json()
                self._json({"ok":True,"results":gprs_diagnostics(False)})
                return
            if path == "/api/gprs/attach":
                self._read_json()
                self._json({"ok":True,"results":gprs_diagnostics(True)})
                return
            if path == "/api/gprs/pdp-test":
                self._read_json()
                self._json({"ok":True,"results":gprs_pdp_test()})
                return
            if path == "/api/start":
                cfg = self._read_json()
                self._json({"ok": True, "status": EMULATOR.start(cfg)})
                return
            if path == "/api/stop":
                self._json({"ok": True, "status": EMULATOR.stop()})
                return
            if path == "/api/control":
                body = self._read_json()
                self._json({"ok": True, "status": EMULATOR.control(str(body.get("command", "")))})
                return
            if path == "/api/key":
                body = self._read_json()
                self._json({"ok": True, "event": EMULATOR.key(str(body.get("key", "")), bool(body.get("down")))})
                return
            if path == "/api/storage/profile/ensure":
                body = self._read_json()
                profile = resolve_profile_from_request(body, create=True)
                self._json({"ok": True, "profile": profile})
                return
            if path == "/api/files/mirror/refresh":
                self._read_json()
                self._json({"ok": True, "manifest": refresh_ffs_mirror(), "status": file_manager_status()})
                return
            if path == "/api/storage/profile/reset":
                body = self._read_json()
                profile = resolve_profile_from_request(body, create=False)
                if EMULATOR._alive() and EMULATOR.config.get("profile_id") == profile.get("id"):
                    raise RuntimeError("Stop QEMU before restoring the working FullFlash")
                profile = PROFILE_MANAGER.reset(profile["id"])
                self._json({"ok": True, "profile": profile})
                return
            if path == "/api/storage/profile/backup":
                body = self._read_json()
                profile = resolve_profile_from_request(body, create=False)
                dst = PROFILE_MANAGER.backup(profile["id"], str(body.get("label") or "manual"))
                self._json({"ok": True, "profile": profile, "backup": str(dst)})
                return
            if path == "/api/files/obex/connect":
                body = self._read_json()
                if not EMULATOR._alive():
                    raise RuntimeError("Start the emulated phone first")
                preferred = str(body.get("transport") or "auto")
                if preferred == "livefs":
                    _livefs_ensure()
                    self._json(file_manager_status())
                    return
                self._json({"ok": True, "obex": PHONE_OBEX.connect(preferred)})
                return
            if path == "/api/files/obex/disconnect":
                self._read_json()
                PHONE_OBEX.disconnect()
                self._json({"ok": True, "obex": PHONE_OBEX.status()})
                return
            if path == "/api/files/phone/drives":
                body = self._read_json()
                profile = None
                try:
                    profile = resolve_profile_from_request(body, create=False)
                except Exception:
                    profile = current_profile()
                self._json({"ok": True, "drives": phone_drive_catalog(profile), "obex": PHONE_OBEX.status()})
                return
            if path == "/api/files/phone/list":
                body = self._read_json()
                drive = str(body.get("drive") or "")
                rel = str(body.get("path") or "")
                if drive:
                    profile = resolve_profile_from_request(body, create=(drive == "mmc")) if drive == "mmc" else current_profile()
                    if drive in {"0", "1", "2"} and _livefs_ready():
                        items = _livefs_items(drive, rel)
                    else:
                        kind, target = phone_remote_path(drive, rel, profile)
                        if kind in {"local", "mirror"}:
                            target = Path(target)
                            items = host_list_dir(target, "")
                        else:
                            items = PHONE_OBEX.list(str(target))
                    self._json({"ok": True, "drive": drive, "path": rel, "items": items, "drives": phone_drive_catalog(profile), "obex": PHONE_OBEX.status()})
                else:
                    remote = rel or "/"
                    self._json({"ok": True, "path": remote, "items": PHONE_OBEX.list(remote), "obex": PHONE_OBEX.status()})
                return
            if path == "/api/files/phone/mkdir":
                body = self._read_json()
                drive = str(body.get("drive") or "")
                rel = str(body.get("path") or "")
                if drive in {"0", "1", "2"} and _livefs_ready():
                    _livefs_ensure().mkdir(_livefs_path(drive, rel))
                elif drive:
                    profile = resolve_profile_from_request(body, create=(drive == "mmc")) if drive == "mmc" else current_profile()
                    kind, target = phone_remote_path(drive, rel, profile)
                    if kind == "local":
                        Path(target).mkdir(parents=True, exist_ok=False)
                    else:
                        PHONE_OBEX.mkdir(str(target))
                else:
                    PHONE_OBEX.mkdir(rel)
                self._json({"ok": True})
                return
            if path == "/api/files/phone/delete":
                body = self._read_json()
                drive = str(body.get("drive") or "")
                rel = str(body.get("path") or "")
                if drive in {"0", "1", "2"} and _livefs_ready():
                    fs = _livefs_ensure()
                    target = _livefs_path(drive, rel)
                    ent = fs.stat(target)
                    fs.delete(target, ent.is_dir)
                elif drive:
                    profile = resolve_profile_from_request(body, create=False) if drive == "mmc" else current_profile()
                    kind, target = phone_remote_path(drive, rel, profile)
                    if kind == "local":
                        target = Path(target)
                        if target.is_dir(): shutil.rmtree(target)
                        elif target.is_file(): target.unlink()
                        else: raise FileNotFoundError(target)
                    else:
                        PHONE_OBEX.delete(str(target))
                else:
                    PHONE_OBEX.delete(rel)
                self._json({"ok": True})
                return
            if path == "/api/files/phone/rename":
                body = self._read_json()
                drive = str(body.get("drive") or "")
                rel = str(body.get("path") or "")
                new_name = str(body.get("new_name") or "")
                if drive in {"0", "1", "2"} and _livefs_ready():
                    src, dst = _livefs_rename_target(drive, rel, new_name)
                    _livefs_ensure().rename(src, dst)
                elif drive:
                    profile = resolve_profile_from_request(body, create=False) if drive == "mmc" else current_profile()
                    kind, target = phone_remote_path(drive, rel, profile)
                    if kind == "local":
                        target = Path(target)
                        dst = target.with_name(sanitize_filename(new_name, target.name))
                        if dst.exists(): raise FileExistsError(dst)
                        target.rename(dst)
                    else:
                        PHONE_OBEX.rename(str(target), new_name)
                else:
                    PHONE_OBEX.rename(rel, new_name)
                self._json({"ok": True})
                return
            if path == "/api/files/pc/list":
                body = self._read_json()
                base, items = pc_list_dir(str(body.get("path") or ""))
                self._json({"ok": True, "path": str(base), "items": items, **pc_roots()})
                return
            if path == "/api/files/pc/mkdir":
                body = self._read_json()
                target = pc_resolve(str(body.get("path") or ""))
                target.mkdir(parents=True, exist_ok=False)
                self._json({"ok": True, "path": str(target)})
                return
            if path == "/api/files/pc/delete":
                body = self._read_json()
                target = pc_resolve(str(body.get("path") or ""))
                if target.is_dir(): shutil.rmtree(target)
                elif target.is_file(): target.unlink()
                else: raise FileNotFoundError(target)
                self._json({"ok": True})
                return
            if path == "/api/files/pc/rename":
                body = self._read_json()
                target = pc_resolve(str(body.get("path") or ""))
                new_name = sanitize_filename(str(body.get("new_name") or ""), target.name)
                dst = target.with_name(new_name)
                if dst.exists(): raise FileExistsError(dst)
                target.rename(dst)
                self._json({"ok": True, "path": str(dst)})
                return
            if path == "/api/files/host/list":
                body = self._read_json()
                profile = resolve_profile_from_request(body, create=True)
                volume = str(body.get("volume") or "mmc")
                rel = str(body.get("path") or "")
                base = host_volume(profile, volume)
                self._json({"ok": True, "volume": volume, "path": rel, "items": host_list_dir(base, rel), "profile": profile})
                return
            if path == "/api/files/host/mkdir":
                body = self._read_json()
                profile = resolve_profile_from_request(body, create=True)
                base = host_volume(profile, str(body.get("volume") or "mmc"))
                target = safe_volume_path(base, str(body.get("path") or ""))
                target.mkdir(parents=True, exist_ok=False)
                self._json({"ok": True})
                return
            if path == "/api/files/host/delete":
                body = self._read_json()
                profile = resolve_profile_from_request(body, create=True)
                base = host_volume(profile, str(body.get("volume") or "mmc"))
                target = safe_volume_path(base, str(body.get("path") or ""))
                if target == base.resolve():
                    raise ValueError("Cannot delete storage root")
                if target.is_dir():
                    shutil.rmtree(target)
                elif target.is_file():
                    target.unlink()
                else:
                    raise FileNotFoundError(target)
                self._json({"ok": True})
                return
            if path == "/api/files/host/rename":
                body = self._read_json()
                profile = resolve_profile_from_request(body, create=True)
                base = host_volume(profile, str(body.get("volume") or "mmc"))
                target = safe_volume_path(base, str(body.get("path") or ""))
                new_name = sanitize_filename(str(body.get("new_name") or ""), "renamed")
                dst = target.with_name(new_name)
                if dst.exists():
                    raise FileExistsError(dst)
                target.rename(dst)
                self._json({"ok": True})
                return
            if path in {"/api/files/phone/upload", "/api/files/host/upload", "/api/files/pc/upload"}:
                length = int(self.headers.get("Content-Length", "0") or 0)
                if length < 0 or length > 64 * 1024 * 1024:
                    raise ValueError("Upload size must be 0..64 MiB")
                data = self.rfile.read(length) if length else b""
                name = sanitize_filename(urllib.parse.unquote(q.get("name", [""])[0]), "upload.bin")
                rel = urllib.parse.unquote(q.get("path", [""])[0])
                if path.endswith("phone/upload"):
                    drive = q.get("drive", [""])[0]
                    pid = q.get("profile_id", [""])[0]
                    profile = PROFILE_MANAGER.read_profile(pid) if pid else current_profile()
                    if drive in {"0", "1", "2"} and _livefs_ready():
                        parent = _clean_phone_rel(rel)
                        child = f"{parent}/{name}" if parent else name
                        remote = _livefs_path(drive, child)
                        result = _livefs_ensure().put_file(remote, data)
                        result_path = remote
                    elif drive:
                        if drive == "mmc" and not profile:
                            source = q.get("source", [""])[0]
                            board = q.get("board", ["siemens-cx70.toml"])[0]
                            profile = resolve_profile_from_request({"source": source, "board": board}, create=True)
                        kind, parent_target = phone_remote_path(drive, rel, profile)
                        if kind == "local":
                            parent = Path(parent_target)
                            parent.mkdir(parents=True, exist_ok=True)
                            dst = parent / name
                            dst.write_bytes(data)
                            result_path = str(dst)
                        else:
                            remote_parent = str(parent_target).rstrip("/")
                            remote = f"{remote_parent}/{name}"
                            PHONE_OBEX.put_file(remote, data)
                            result_path = remote
                    else:
                        base = "/" + rel.strip("/\\") if rel.strip("/\\") else ""
                        remote = f"{base}/{name}" if base else f"/{name}"
                        PHONE_OBEX.put_file(remote, data)
                        result_path = remote
                    self._json({"ok": True, "path": result_path, "name": name, "size": len(data)})
                elif path.endswith("pc/upload"):
                    parent = pc_resolve(rel)
                    parent.mkdir(parents=True, exist_ok=True)
                    dst = parent / name
                    dst.write_bytes(data)
                    self._json({"ok": True, "path": str(dst), "name": name, "size": len(data)})
                else:
                    pid = q.get("profile_id", [""])[0]
                    profile = PROFILE_MANAGER.read_profile(pid) if pid else current_profile()
                    if not profile:
                        source = q.get("source", [""])[0]
                        board = q.get("board", ["siemens-cx70.toml"])[0]
                        profile = resolve_profile_from_request({"source": source, "board": board}, create=True)
                    volume = q.get("volume", ["mmc"])[0]
                    base = host_volume(profile, volume)
                    parent = safe_volume_path(base, rel)
                    parent.mkdir(parents=True, exist_ok=True)
                    dst = parent / name
                    dst.write_bytes(data)
                    self._json({"ok": True, "path": str(dst.relative_to(base)), "name": name, "size": len(data)})
                return
            if path == "/api/repo/kibab/catalog":
                body = self._read_json()
                source = safe_resolve(ROOT, str(body.get("source", "")), (".bin",))
                if not source.is_file():
                    raise FileNotFoundError(f"Fullflash not found: {source}")
                board = str(body.get("board", "") or "")
                model = str(body.get("model", "") or "")
                sw = str(body.get("sw", "") or "")
                category = str(body.get("category", "") or "")
                force = bool(body.get("force", False))
                self._json({"ok": True, **kibab_catalog(
                    source, board, model=model, sw=sw, category=category, force=force
                )})
                return
            if path == "/api/repo/kibab/detail":
                body = self._read_json()
                patch_id = str(body.get("id", "") or "")
                source_arg = str(body.get("source", "") or "")
                source = None
                if source_arg:
                    source = safe_resolve(ROOT, source_arg, (".bin",))
                    if not source.is_file():
                        raise FileNotFoundError(f"Fullflash not found: {source}")
                self._json({"ok": True, "detail": kibab_detail(
                    patch_id, source, force=bool(body.get("force", False))
                )})
                return
            if path == "/api/repo/kibab/download":
                body = self._read_json()
                patch_id = str(body.get("id", "") or "")
                source_arg = str(body.get("source", "") or "")
                source = None
                if source_arg:
                    source = safe_resolve(ROOT, source_arg, (".bin",))
                    if not source.is_file():
                        raise FileNotFoundError(f"Fullflash not found: {source}")
                result = kibab_download_patch(
                    KIBAB_REPO, KIBAB_CACHE, patch_id,
                    title_hint=str(body.get("title", "") or ""),
                    force=bool(body.get("force", False)),
                )
                patch_path = Path(result["path"])
                try:
                    # Reject malformed/non-VKP downloads before exposing them to Patch Manager.
                    read_patch(patch_path)
                except Exception:
                    if result.get("downloaded"):
                        patch_path.unlink(missing_ok=True)
                        (KIBAB_PATCHES / f"{patch_id}.json").unlink(missing_ok=True)
                    raise
                detail = kibab_detail(patch_id, source)
                self._json({
                    "ok": True,
                    "downloaded": bool(result.get("downloaded")),
                    "path": relpath(patch_path),
                    "name": patch_path.name,
                    "size": patch_path.stat().st_size,
                    "detail": detail,
                })
                return
            if path == "/api/patch/states":
                body = self._read_json()
                source = safe_resolve(ROOT, str(body.get("source", "")), (".bin",))
                if not source.is_file():
                    raise FileNotFoundError(f"Fullflash not found: {source}")
                self._json({
                    "ok": True,
                    "source": relpath(source),
                    "source_name": source.name,
                    "states": patch_states(source),
                    "running": EMULATOR.status().get("running", False),
                })
                return
            if path == "/api/patch/manage":
                body = self._read_json()
                source = safe_resolve(ROOT, str(body.get("source", "")), (".bin",))
                patch = safe_resolve(ROOT, str(body.get("patch", "")), (".vkp",))
                action = str(body.get("action", "")).lower()
                restart = bool(body.get("restart", True))
                if action not in {"apply", "revert"}:
                    raise ValueError("Patch action must be apply or revert")
                if not source.is_file() or not patch.is_file():
                    raise FileNotFoundError("FullFlash or VKP not found")

                before = inspect_patch_state(source, patch)
                required = "not_applied" if action == "apply" else "applied"
                if before["state"] != required:
                    raise VKPError(
                        f"Cannot {action} patch: current state is {before['state']} (expected {required})"
                    )

                st = EMULATOR.status()
                was_running = bool(st.get("running"))
                running_cfg = dict(st.get("config") or {})
                if was_running:
                    active_flash = str(running_cfg.get("flash", ""))
                    if active_flash != relpath(source):
                        raise RuntimeError(
                            "QEMU is running with another FullFlash. Select the active FullFlash or stop QEMU first."
                        )
                    # Remove diagnostic/runtime-only fields before feeding the config back to start().
                    running_cfg.pop("board_info", None)
                    running_cfg.pop("command", None)
                    EMULATOR.stop()

                backup, _ = _backup_before_patch(source, patch, action)
                operation_error = None
                report = None
                try:
                    report = _inplace_patch(source, patch, reverse=(action == "revert"))
                except Exception as exc:
                    operation_error = exc
                    # Atomic patching should leave source untouched on normal errors. If anything
                    # unexpected happened after the backup, restore the exact pre-operation image.
                    try:
                        shutil.copyfile(backup, source)
                    except Exception:
                        pass

                restart_error = None
                new_status = EMULATOR.status()
                if was_running and restart:
                    try:
                        new_status = EMULATOR.start(running_cfg)
                    except Exception as exc:
                        restart_error = str(exc)
                        new_status = EMULATOR.status()

                if operation_error is not None:
                    raise operation_error

                after = inspect_patch_state(source, patch)
                self._json({
                    "ok": True,
                    "action": action,
                    "source": relpath(source),
                    "patch": relpath(patch),
                    "before": before,
                    "after": after,
                    "report": report,
                    "was_running": was_running,
                    "restarted": bool(was_running and restart and new_status.get("running")),
                    "restart_requested": restart,
                    "restart_error": restart_error,
                    "status": new_status,
                    "backup": relpath(backup),
                })
                return
            if path == "/api/patch/check":
                body = self._read_json()
                source = safe_resolve(ROOT, str(body.get("source", "")), (".bin",))
                patch = safe_resolve(ROOT, str(body.get("patch", "")), (".vkp",))
                report = analyze_patch(source, patch, reverse=bool(body.get("reverse", False)))
                self._json({"ok": True, "report": report})
                return
            if path == "/api/patch/apply":
                # Legacy endpoint from the old UI.  It used to generate a new
                # FullFlash for every patch operation, which quickly produced
                # dozens of nearly-identical selector entries.  Keep an
                # explicit error instead of silently reviving that workflow.
                self._json({
                    "ok": False,
                    "error": (
                        "Legacy copy-per-patch API is disabled. Use /api/patch/manage "
                        "(Apply / Revert in the Patch Manager); it patches the selected FullFlash in place."
                    ),
                }, 410)
                return
            if path in {"/api/upload/patch", "/api/upload/fullflash"}:
                length = int(self.headers.get("Content-Length", "0") or 0)
                max_size = 8 * 1024 * 1024 if path.endswith("patch") else 128 * 1024 * 1024
                if length <= 0 or length > max_size:
                    raise ValueError(f"Upload size must be 1..{max_size} bytes")
                name = urllib.parse.unquote(q.get("name", [""])[0])
                if path.endswith("patch"):
                    name = sanitize_filename(name, "uploaded.vkp")
                    if not name.lower().endswith(".vkp"):
                        name += ".vkp"
                    dst = PATCHES / name
                else:
                    name = sanitize_filename(name, "uploaded.bin")
                    if not name.lower().endswith(".bin"):
                        name += ".bin"
                    dst = UPLOADS / name
                    if dst.exists() or (ORIGINALS / name).exists():
                        dst = UPLOADS / (Path(name).stem+"-"+uuid.uuid4().hex[:10]+".bin")
                tmp = dst.with_suffix(dst.suffix + ".uploading")
                remaining = length
                with tmp.open("wb") as f:
                    while remaining:
                        chunk = self.rfile.read(min(1024 * 1024, remaining))
                        if not chunk:
                            raise ConnectionError("Upload ended early")
                        f.write(chunk)
                        remaining -= len(chunk)
                if path.endswith("fullflash"):
                    # Preserve immutable imported bytes outside all patchable directories.
                    with (ORIGINALS / dst.name).open("xb") as orig, tmp.open("rb") as incoming:
                        shutil.copyfileobj(incoming, orig)
                os.replace(tmp, dst)
                if dst.suffix.lower() == ".vkp":
                    # Parse now so malformed uploads fail visibly.
                    read_patch(dst)
                self._json({"ok": True, "id": relpath(dst), "name": dst.name, "size": dst.stat().st_size})
                return
            self.send_error(404)
        except VKPError as exc:
            self._error(exc, 409)
        except Exception as exc:
            self._error(exc, 400)


def main():
    ap = argparse.ArgumentParser(description="Native Windows web control panel for pmb887x QEMU")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8876)
    ap.add_argument("--no-browser", action="store_true")
    ap.add_argument("--demo", action="store_true", help="Boot bundled CX70 on a writable profile copy")
    args = ap.parse_args()

    httpd = ThreadingHTTPServer((args.host, args.port), Handler)
    url = f"http://{args.host}:{args.port}/"
    print(f"SGold QEMU Control: {url}")
    print(f"Project: {ROOT}")
    print(f"QEMU: {QEMU_EXE}")
    from ballet_service import start as start_ballet_server
    try:
        if start_ballet_server(): print('BalletMiniServer: 10.0.2.2:9123')
    except Exception: print('BalletMiniServer unavailable')
    legacy_proxy = start_embedded_proxy()
    if legacy_proxy:
        print("Siemens legacy HTTP proxy: http://127.0.0.1:8888/")
    else:
        print("Legacy HTTP proxy port already occupied; existing service left unchanged.")

    if args.demo:
        demo = WORK / "CX70_FW56_BalletMini.bin"
        if demo.is_file():
            try:
                EMULATOR.start({"flash": relpath(demo), "board": "siemens-cx70.toml",
                    "persistent": True, "sim": "virtual", "startup": "ONLINE",
                    "gsm": True, "headless": True, "transparent_proxy": False,
                    "serial_backend": "webui_tcp", "operator": "00101"})
                print("Bundled CX70 booted")
            except Exception as exc:
                print("CX70 auto-start failed:", exc, flush=True)
        else: print("No bundled demo; upload a fullflash through WebUI")
    if not args.no_browser:
        threading.Timer(0.7, lambda: webbrowser.open(url)).start()
    try:
        httpd.serve_forever(poll_interval=0.25)
    except KeyboardInterrupt:
        pass
    finally:
        try:
            EMULATOR.stop()
        except Exception:
            pass
        httpd.server_close()
        if legacy_proxy:
            legacy_proxy.shutdown()
            legacy_proxy.server_close()


if __name__ == "__main__":
    main()
