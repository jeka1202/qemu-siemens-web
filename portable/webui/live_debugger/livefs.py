from __future__ import annotations

import re
import struct
import threading
from dataclasses import dataclass

from .cgsn import CGSN6846, CGSNError, CallResult
from .symbols import (
    CX70_FW56, A_ReadOnly, A_ReadWrite, A_Create, A_Truncate,
    P_READ, P_WRITE, FA_DIRECTORY,
)

# SGold/x65 DIR_ENTRY layout from historical swilib headers.
DIR_ENTRY_SIZE = 440
DIR_ATTR_OFF = 14
DIR_TIME_OFF = 16
DIR_SIZE_OFF = 20
DIR_FOLDER_OFF = 40
DIR_FOLDER_LEN = 128
DIR_NAME_OFF = 169
DIR_NAME_LEN = 271

# Fixed SRAM scratch. malloc() through extended CGSN is not reliable on the
# CX70 FW56/QEMU combination. 0x0008E004 is in the internal SRAM mirror and was
# already verified by the debugger/probe path.
SCRATCH_BASE = 0x0008E004
SCRATCH_SIZE = 0x1000
ERR_PTR = SCRATCH_BASE                       # 4 bytes
PATH1_PTR = 0x0008E008                       # 0x200 bytes
PATH1_CAP = 0x200
PATH2_PTR = 0x0008E208                       # 0x200 bytes
PATH2_CAP = 0x200
DIR_PTR = 0x0008E408                         # 440 bytes
IO_PTR = 0x0008E600
IO_CAP = 0x800                               # 2048 bytes

STRCMP_ADDR = 0xA16EF3BC


@dataclass
class FSEntry:
    name: str
    folder: str
    size: int
    attr: int
    create_time: int

    @property
    def is_dir(self) -> bool:
        return bool(self.attr & FA_DIRECTORY)

    def as_dict(self) -> dict:
        return {
            "name": self.name,
            "folder": self.folder,
            "size": self.size,
            "attr": self.attr,
            "is_dir": self.is_dir,
            "create_time": self.create_time,
        }


def _zstr(data: bytes) -> str:
    raw = data.split(b"\x00", 1)[0]
    for enc in ("cp1251", "latin-1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            pass
    return raw.decode("latin-1", "replace")


def parse_dir_entry(data: bytes) -> FSEntry:
    if len(data) < DIR_ENTRY_SIZE:
        raise CGSNError(f"short DIR_ENTRY: {len(data)}")
    return FSEntry(
        name=_zstr(data[DIR_NAME_OFF:DIR_NAME_OFF + DIR_NAME_LEN]),
        folder=_zstr(data[DIR_FOLDER_OFF:DIR_FOLDER_OFF + DIR_FOLDER_LEN]),
        size=struct.unpack_from("<I", data, DIR_SIZE_OFF)[0],
        attr=struct.unpack_from("<H", data, DIR_ATTR_OFF)[0],
        create_time=struct.unpack_from("<I", data, DIR_TIME_OFF)[0],
    )


class LiveFS:
    """Native Siemens filesystem through firmware functions and patch 6846.

    All scratch addresses are 4-byte aligned. Arbitrary C strings are written by
    CGSN6846.write_memory(), which performs aligned read-modify-write for the
    partial edge word; this is essential for masks such as ``0:\\*\\0``.
    """

    def __init__(self, cgsn: CGSN6846):
        self.cgsn = cgsn
        # The aligned read-modify-write implementation makes short C strings
        # safe for patch 6846's word-oriented '*' dialect.
        self.cgsn.prefer_memset = False
        self._lock = getattr(cgsn.at, "session_lock", threading.RLock())

    def _addr(self, name: str) -> int:
        return int(CX70_FW56[name]["address"])

    @staticmethod
    def _r0(cr: CallResult, what: str) -> int:
        try:
            return cr.r0 & 0xFFFFFFFF
        except Exception as exc:
            raise CGSNError(f"cannot get R0 after {what}") from exc

    @staticmethod
    def _norm(path: str, *, directory: bool | None = None) -> str:
        p = str(path or "").replace("/", "\\").strip()
        # UI/JSON may visually expose an escaped root as 0:\\; the firmware must
        # receive exactly one separator.
        p = re.sub(r"\\+", r"\\", p)
        if not re.match(r"^[0-9]:", p):
            raise ValueError(f"Siemens path must start with drive, e.g. 0:\\ : {path!r}")
        if len(p) == 2:
            p += "\\"
        if directory is True and not p.endswith("\\"):
            p += "\\"
        if directory is False and len(p) > 3:
            p = p.rstrip("\\")
        return p

    def _clear_err(self) -> None:
        self.cgsn.write_memory(ERR_PTR, b"\x00\x00\x00\x00", verify=False)

    def _err(self) -> int:
        return struct.unpack("<I", self.cgsn.read_memory(ERR_PTR, 4))[0]

    def _clear_dir(self) -> None:
        # Large homogeneous block becomes one idempotent firmware memset call.
        self.cgsn.write_memory(DIR_PTR, b"\x00" * DIR_ENTRY_SIZE, verify=False)

    def _write_cstr(self, ptr: int, cap: int, text: str, *, verify: bool = True) -> int:
        raw = text.encode("cp1251", "replace") + b"\x00"
        if len(raw) > cap:
            raise ValueError(f"path too long for scratch buffer ({len(raw)} > {cap})")
        self.cgsn.write_memory(ptr, raw, verify=verify)
        return len(raw)

    def _read_dir(self) -> FSEntry:
        meta = self.cgsn.read_memory(DIR_PTR + 12, 12)
        def read_string(offset, maximum):
            result = bytearray()
            while len(result) < maximum:
                part = self.cgsn.read_memory(DIR_PTR + offset + len(result), min(32, maximum - len(result)))
                result.extend(part.split(b"\0", 1)[0])
                if b"\0" in part:
                    return _zstr(bytes(result))
            raise CGSNError("Unterminated DIR_ENTRY string")
        return FSEntry(name=read_string(DIR_NAME_OFF, DIR_NAME_LEN),
                       folder=read_string(DIR_FOLDER_OFF, DIR_FOLDER_LEN),
                       size=struct.unpack_from("<I", meta, 8)[0],
                       attr=struct.unpack_from("<H", meta, 2)[0],
                       create_time=struct.unpack_from("<I", meta, 4)[0])

    def _fs_call(self, name: str, args: list[int], *, safe_replay: bool = False) -> int:
        return self._r0(self.cgsn.call(self._addr(name), args, safe_replay=safe_replay), name)

    def _list_dir_once(self, path: str, max_entries: int = 500, _restart: int = 0) -> list[FSEntry]:
        """Enumerate a live directory. Stateful FindNextFile is never replayed."""
        with self._lock:
            p = self._norm(path, directory=True)
            mask = p + "*"
            self._clear_err()
            self._clear_dir()
            self._write_cstr(PATH1_PTR, PATH1_CAP, mask, verify=True)

            ok = self._fs_call("FindFirstFile", [DIR_PTR, PATH1_PTR, ERR_PTR])
            items: list[FSEntry] = []
            opened = bool(ok)
            try:
                if not ok:
                    err = self._err()
                    # Empty directory is valid only when firmware reported no
                    # filesystem error. Transport errors already raise earlier.
                    if err:
                        raise CGSNError(f"FindFirstFile({mask!r}) failed: fs_error=0x{err:08X}")
                    return []

                while ok:
                    try:
                        ent = self._read_dir()
                        if ent.name and ent.name not in (".", ".."):
                            items.append(ent)
                        if len(items) >= int(max_entries):
                            break
                        # IMPORTANT: no safe_replay here. A retry would advance
                        # the iterator twice and silently skip a file.
                        ok = self._fs_call("FindNextFile", [DIR_PTR, ERR_PTR])
                    except CGSNError:
                        # USART0 can swallow a complete command after a long
                        # enumeration. Close the iterator and restart from the
                        # beginning; de-duplication preserves entries already read.
                        try:
                            self._fs_call("FindClose", [DIR_PTR, ERR_PTR])
                        except Exception:
                            pass
                        opened = False
                        if _restart >= 2:
                            if items:
                                return items
                            raise
                        repeated = self._list_dir_once(path, max_entries, _restart + 1)
                        merged = {entry.name: entry for entry in items}
                        merged.update({entry.name: entry for entry in repeated})
                        return list(merged.values())[:int(max_entries)]

                if not ok:
                    err = self._err()
                    # End-of-enumeration can leave an implementation-specific
                    # nonzero code. Do not turn a successfully collected list
                    # into an empty directory; only transport failures abort.
                    _ = err
                return items
            finally:
                if opened:
                    try:
                        self._fs_call("FindClose", [DIR_PTR, ERR_PTR])
                    except Exception:
                        pass

    def list_dir(self, path: str, max_entries: int = 500) -> list[FSEntry]:
        last_error = None
        for attempt in range(3):
            try:
                return self._list_dir_once(path, max_entries, attempt)
            except CGSNError as exc:
                last_error = exc
                # Re-enter a clean AT session before restarting FindFirstFile.
                if hasattr(self.cgsn.at, "_prepared_epoch"):
                    self.cgsn.at._prepared_epoch = None
                try:
                    self.cgsn.at._prepare()
                except Exception:
                    pass
        raise last_error or CGSNError("directory enumeration failed")

    def stat(self, path: str) -> FSEntry:
        with self._lock:
            p = self._norm(path, directory=False)
            self._clear_err()
            self._clear_dir()
            self._write_cstr(PATH1_PTR, PATH1_CAP, p, verify=True)
            ok = self._fs_call("FindFirstFile", [DIR_PTR, PATH1_PTR, ERR_PTR])
            if not ok:
                err = self._err()
                raise FileNotFoundError(f"{p} (fs_error=0x{err:08X})")
            try:
                return self._read_dir()
            finally:
                try:
                    self._fs_call("FindClose", [DIR_PTR, ERR_PTR])
                except Exception:
                    pass

    def get_file(self, path: str, chunk_size: int = 1024) -> bytes:
        with self._lock:
            p = self._norm(path, directory=False)
            ent = self.stat(p)
            if ent.is_dir:
                raise IsADirectoryError(p)
            chunk_size = max(4, min(int(chunk_size), IO_CAP))
            self._clear_err()
            self._write_cstr(PATH1_PTR, PATH1_CAP, p, verify=True)
            fd = self._fs_call("fopen", [PATH1_PTR, A_ReadOnly, P_READ, ERR_PTR])
            if fd in (0, 0xFFFFFFFF):
                raise CGSNError(f"fopen read failed for {p}: r0=0x{fd:08X}, fs_error=0x{self._err():08X}")
            try:
                out = bytearray()
                while len(out) < ent.size:
                    want = min(chunk_size, ent.size - len(out))
                    n = self._fs_call("fread", [fd, IO_PTR, want, ERR_PTR])
                    if n in (0xFFFFFFFF,):
                        raise CGSNError(f"fread failed at {len(out)}: fs_error=0x{self._err():08X}")
                    if n == 0:
                        break
                    if n > want:
                        raise CGSNError(f"invalid fread result {n} > {want}")
                    out += self.cgsn.read_memory(IO_PTR, n)
                if len(out) != ent.size:
                    raise CGSNError(f"short file read: {len(out)} != expected {ent.size} for {p}")
                return bytes(out)
            finally:
                try:
                    self._fs_call("fclose", [fd, ERR_PTR])
                except Exception:
                    pass

    def put_file(self, path: str, data: bytes, chunk_size: int = 1024) -> dict:
        with self._lock:
            p = self._norm(path, directory=False)
            payload = bytes(data)
            chunk_size = max(4, min(int(chunk_size), IO_CAP))
            self._clear_err()
            self._write_cstr(PATH1_PTR, PATH1_CAP, p, verify=True)
            # Create|truncate makes upload deterministic; no separate unlink is
            # needed and therefore one stateful FS call is removed.
            fd = self._fs_call(
                "fopen",
                [PATH1_PTR, A_ReadWrite | A_Create | A_Truncate, P_WRITE | P_READ, ERR_PTR],
            )
            if fd in (0, 0xFFFFFFFF):
                raise CGSNError(f"fopen write failed for {p}: r0=0x{fd:08X}, fs_error=0x{self._err():08X}")
            off = 0
            try:
                while off < len(payload):
                    chunk = payload[off:off + chunk_size]
                    self.cgsn.write_memory(IO_PTR, chunk, verify=False)
                    n = self._fs_call("fwrite", [fd, IO_PTR, len(chunk), ERR_PTR])
                    if n != len(chunk):
                        raise CGSNError(
                            f"short fwrite at {off}: {n} != {len(chunk)}; fs_error=0x{self._err():08X}"
                        )
                    off += n
                try:
                    self._fs_call("fflush", [fd, ERR_PTR])
                except Exception:
                    # Some FW builds do not need/like an explicit fflush; fclose
                    # below is still authoritative.
                    pass
            finally:
                try:
                    self._fs_call("fclose", [fd, ERR_PTR])
                except Exception:
                    pass
            return {"path": p, "bytes": off}

    def _path_call(self, fn: str, path: str) -> int:
        with self._lock:
            p = self._norm(path, directory=None)
            self._clear_err()
            self._write_cstr(PATH1_PTR, PATH1_CAP, p, verify=True)
            rc = self._fs_call(fn, [PATH1_PTR, ERR_PTR])
            if rc in (0xFFFFFFFF,):
                raise CGSNError(f"{fn}({p!r}) failed: fs_error=0x{self._err():08X}")
            return rc

    def delete(self, path: str, is_dir: bool = False) -> int:
        return self._path_call("rmdir" if is_dir else "unlink", path)

    def mkdir(self, path: str) -> int:
        return self._path_call("mkdir", path)

    def rename(self, src: str, dst: str) -> int:
        with self._lock:
            a = self._norm(src, directory=None)
            b = self._norm(dst, directory=None)
            self._clear_err()
            self._write_cstr(PATH1_PTR, PATH1_CAP, a, verify=True)
            self._write_cstr(PATH2_PTR, PATH2_CAP, b, verify=True)
            rc = self._fs_call("fmove", [PATH1_PTR, PATH2_PTR, ERR_PTR])
            if rc in (0xFFFFFFFF,):
                raise CGSNError(f"fmove failed: fs_error=0x{self._err():08X}")
            return rc

    def probe(self, path: str = "0:\\") -> dict:
        """Low-risk end-to-end diagnostic used by the WebUI Probe button."""
        with self._lock:
            p = self._norm(path, directory=True)
            checks: list[dict] = []
            result = {
                "ok": False,
                "scratch": f"0x{SCRATCH_BASE:08X}",
                "path": p,
                "checks": checks,
            }

            # 1) Arbitrary RAM write/read, intentionally 5 bytes to exercise the
            # partial-word fix rather than only a convenient 4-byte case.
            try:
                sample = b"LFS8\x00"
                self.cgsn.write_memory(SCRATCH_BASE, sample, verify=True)
                got = self.cgsn.read_memory(SCRATCH_BASE, 16)
                checks.append({
                    "name": "CGSN RAM read/write", "ok": True,
                    "hex": got.hex().upper(),
                    "write_mode": getattr(self.cgsn, "last_write_mode", "unknown"),
                })
            except Exception as exc:
                checks.append({"name": "CGSN RAM read/write", "ok": False, "error": str(exc)})
                result["error"] = str(exc)
                return result

            # 2) Generic idempotent firmware call (strcmp of equal strings).
            try:
                self._write_cstr(PATH1_PTR, PATH1_CAP, "LFS-CGSN", verify=True)
                self._write_cstr(PATH2_PTR, PATH2_CAP, "LFS-CGSN", verify=True)
                r0 = self._r0(
                    self.cgsn.call(STRCMP_ADDR, [PATH1_PTR, PATH2_PTR], safe_replay=True),
                    "strcmp",
                )
                checks.append({"name": "CGSN @ generic firmware call", "ok": r0 == 0,
                               "function": "strcmp", "r0": f"0x{r0:08X}"})
                if r0 != 0:
                    result["error"] = f"strcmp returned 0x{r0:08X}"
                    return result
            except Exception as exc:
                checks.append({"name": "CGSN @ generic firmware call", "ok": False, "error": str(exc)})
                result["error"] = str(exc)
                return result

            # 3) Firmware filesystem sanity.
            try:
                self._clear_err()
                self._write_cstr(PATH1_PTR, PATH1_CAP, p, verify=True)
                r0 = self._fs_call("isdir", [PATH1_PTR, ERR_PTR])
                ferr = self._err()
                checks.append({"name": "FS isdir", "ok": bool(r0) and ferr == 0,
                               "r0": f"0x{r0:08X}", "fs_error": f"0x{ferr:08X}"})
                if not r0 or ferr:
                    result["error"] = f"isdir failed r0=0x{r0:08X} err=0x{ferr:08X}"
                    return result
            except Exception as exc:
                checks.append({"name": "FS isdir", "ok": False, "error": str(exc)})
                result["error"] = str(exc)
                return result

            # 4) Real directory entry through FindFirstFile. This is the proof
            # that we are reading the running Siemens filesystem, not phone.bin.
            try:
                entries = self.list_dir(p, max_entries=1)
                first = entries[0].as_dict() if entries else None
                checks.append({"name": "FS FindFirstFile", "ok": first is not None, "first": first})
                if first is None:
                    result["error"] = "FindFirstFile returned no entry"
                    return result
            except Exception as exc:
                checks.append({"name": "FS FindFirstFile", "ok": False, "error": str(exc)})
                result["error"] = str(exc)
                return result

            result["ok"] = True
            return result
