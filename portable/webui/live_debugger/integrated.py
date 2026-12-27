from __future__ import annotations

import base64
import json
import threading
import traceback
from contextlib import nullcontext
from urllib.parse import urlparse

from .cgsn import SharedBridgeATClient, CGSN6846, CGSNError
from .livefs import LiveFS
from .symbols import CX70_FW56

PREFIX = "/api/live-debugger"
_LOCK = threading.RLock()


class State:
    def __init__(self):
        self.bridge = None
        self.obex = None
        self.transport_lock = None
        self.at: SharedBridgeATClient | None = None
        self.cgsn: CGSN6846 | None = None
        self.fs: LiveFS | None = None
        self.last_error = ""

    def configure(self, bridge, obex=None):
        with _LOCK:
            self.bridge = bridge
            self.obex = obex
            self.transport_lock = getattr(obex, "lock", None)
            self.at = SharedBridgeATClient(bridge, self.transport_lock, obex)
            self.cgsn = CGSN6846(self.at)
            self.fs = LiveFS(self.cgsn)
            self.last_error = ""

    def require_configured(self):
        if self.bridge is None or self.at is None or self.cgsn is None or self.fs is None:
            raise CGSNError("Live Debugger shared USART transport is not configured")

    def ensure(self):
        self.require_configured()
        assert self.at is not None
        self.at.connect(3.0)

    def connect(self):
        # This does NOT open a second TCP socket.  It enters the same Siemens
        # AT/RCCP state used by pmb887x-dev/node-sie-serial:
        # ATQ0 V1 E0 -> AT^SIFS -> AT^SQWE -> ATQ0 V1 E0.
        self.ensure()
        assert self.at is not None
        session = self.at.enter_native_session()
        self.last_error = ""
        return {"session": session}

    def close(self):
        # Shared USART belongs to QEMU/WebUI, so debugger disconnect is a no-op.
        return None

    def serial_status(self) -> dict:
        if self.bridge is None:
            return {"connected": False, "configured": False}
        try:
            st = dict(self.bridge.status())
        except Exception:
            st = {"connected": bool(getattr(self.bridge, "connected", False))}
        st["configured"] = True
        st["shared"] = True
        return st

    def obex_status(self) -> dict:
        if self.obex is None:
            return {"connected": False, "mode": "unavailable"}
        try:
            return dict(self.obex.status())
        except Exception:
            return {
                "connected": bool(getattr(self.obex, "connected", False)),
                "mode": str(getattr(self.obex, "mode", "unknown")),
                "last_error": str(getattr(self.obex, "last_error", "")),
            }

    def session(self):
        return self.transport_lock if self.transport_lock is not None else nullcontext()


STATE = State()


def configure_shared_transport(bridge, obex=None):
    """Bind debugger to WebUI's existing SerialBridge/OBEX lock.

    Must be called by server.py after SERIAL_BRIDGE and PHONE_OBEX are created.
    No sockets are opened here.
    """
    STATE.configure(bridge, obex)


def _json(handler, obj, status=200):
    body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Content-Length", str(len(body)))
    handler.send_header("Cache-Control", "no-store")
    handler.end_headers()
    handler.wfile.write(body)


def _read_json(handler):
    n = int(handler.headers.get("Content-Length", "0") or "0")
    if n > 32 * 1024 * 1024:
        raise ValueError("request too large")
    raw = handler.rfile.read(n) if n else b"{}"
    return json.loads(raw.decode("utf-8"))


def _ival(v):
    if isinstance(v, int):
        return v
    s = str(v or "0").strip()
    if not s:
        return 0
    return int(s, 16) if s.lower().startswith("0x") or any(c in "abcdefABCDEF" for c in s) else int(s)


def _hexdump(data: bytes, base=0):
    out = []
    for off in range(0, len(data), 16):
        c = data[off:off + 16]
        hs = " ".join(f"{x:02X}" for x in c)
        asc = "".join(chr(x) if 32 <= x < 127 else "." for x in c)
        out.append(f"{(base + off) & 0xFFFFFFFF:08X}  {hs:<47}  |{asc}|")
    return "\n".join(out)


def _at_json(r):
    return {
        "command": r.command,
        "ok": r.ok,
        "text": r.text,
        "data_hex": r.data.hex().upper(),
        "raw_hex": r.raw_hex,
        "duration_ms": r.duration_ms,
    }


def _call_json(cr):
    return {
        "address": f"0x{cr.address:08X}",
        "args": [f"0x{x:08X}" for x in cr.args],
        "regs": {k: f"0x{v:08X}" for k, v in cr.regs.items()},
        "r0": f"0x{cr.r0:08X}",
        "cpsr": f"0x{cr.cpsr:08X}",
        "raw_hex": cr.response.raw_hex,
    }


def _ret(handler, obj, status=200):
    _json(handler, obj, status)
    return True


def _status_payload():
    serial = STATE.serial_status()
    obex = STATE.obex_status()
    return {
        "ok": True,
        "connected": bool(serial.get("connected")),
        "shared": True,
        "transport": "shared-usart0",
        "serial": serial,
        "obex": {
            "connected": bool(obex.get("connected")),
            "mode": obex.get("mode", "unknown"),
            "last_error": obex.get("last_error", ""),
        },
        "last_error": STATE.last_error,
        "protocol": "CX70 FW56 / patch 6846 binary CGSN",
        "cgsn_session": (STATE.at.session_info if STATE.at is not None else {}),
    }


def handle_get(handler) -> bool:
    path = urlparse(handler.path).path
    if not path.startswith(PREFIX):
        return False
    try:
        if path == PREFIX + "/status":
            return _ret(handler, _status_payload())
        if path == PREFIX + "/symbols":
            return _ret(handler, {
                "ok": True,
                "symbols": {k: {**v, "address_hex": f"0x{v['address']:08X}"} for k, v in CX70_FW56.items()},
            })
        return _ret(handler, {"ok": False, "error": "not found"}, 404)
    except Exception as exc:
        STATE.last_error = str(exc)
        traceback.print_exc()
        return _ret(handler, {"ok": False, "error": str(exc)}, 500)


def handle_post(handler) -> bool:
    path = urlparse(handler.path).path
    if not path.startswith(PREFIX):
        return False
    try:
        data = _read_json(handler)
        # _LOCK serializes debugger requests. PHONE_OBEX.lock (STATE.session)
        # serializes the entire debugger operation against Files/OBEX traffic.
        with _LOCK:
            with STATE.session():
                if path == PREFIX + "/connect":
                    init = STATE.connect()
                    payload = _status_payload()
                    payload["init"] = init
                    return _ret(handler, payload)
                if path == PREFIX + "/disconnect":
                    # Never close the shared serial bridge from debugger UI.
                    return _ret(handler, _status_payload())

                STATE.ensure()
                assert STATE.at is not None and STATE.cgsn is not None and STATE.fs is not None

                if path == PREFIX + "/test":
                    t = STATE.cgsn.test()
                    ats = {k: _at_json(v) for k, v in t["at"].items()}
                    return _ret(handler, {"ok": True, "at": ats, "flash_probe": t["flash_probe"], **_status_payload()})
                if path == PREFIX + "/cgsn/probe":
                    return _ret(handler, {"ok": True, "probe": STATE.cgsn.probe_dialect()})
                if path == PREFIX + "/at":
                    r = STATE.at.send(str(data.get("command") or "AT"), float(data.get("timeout") or 3.0))
                    return _ret(handler, {"ok": True, "result": _at_json(r)})
                if path == PREFIX + "/memory/read":
                    addr = _ival(data.get("address"))
                    size = _ival(data.get("size", 256))
                    b = STATE.cgsn.read_memory(addr, size)
                    return _ret(handler, {
                        "ok": True,
                        "address": f"0x{addr:08X}",
                        "size": len(b),
                        "hex": b.hex().upper(),
                        "base64": base64.b64encode(b).decode(),
                        "hexdump": _hexdump(b, addr),
                    })
                if path == PREFIX + "/memory/write":
                    addr = _ival(data.get("address"))
                    hs = "".join(c for c in str(data.get("hex") or "") if c in "0123456789abcdefABCDEF")
                    if len(hs) % 2:
                        raise ValueError("hex byte string has odd length")
                    b = bytes.fromhex(hs)
                    STATE.cgsn.write_memory(addr, b, bool(data.get("verify")))
                    return _ret(handler, {"ok": True, "bytes": len(b)})
                if path == PREFIX + "/function/call":
                    addr = _ival(data.get("address"))
                    args = [_ival(x) for x in data.get("args", []) if str(x).strip()][:8]
                    return _ret(handler, {"ok": True, **_call_json(STATE.cgsn.call(addr, args))})
                if path == PREFIX + "/fs/probe":
                    probe = STATE.fs.probe(str(data.get("path") or "0:\\"))
                    return _ret(handler, {"ok": True, "probe": probe})
                if path == PREFIX + "/fs/list":
                    items = STATE.fs.list_dir(str(data.get("path") or "0:\\"))
                    return _ret(handler, {"ok": True, "items": [x.as_dict() for x in items]})
                if path == PREFIX + "/fs/get":
                    p = str(data.get("path") or "")
                    b = STATE.fs.get_file(p)
                    return _ret(handler, {"ok": True, "path": p, "bytes": len(b), "base64": base64.b64encode(b).decode()})
                if path == PREFIX + "/fs/put":
                    p = str(data.get("path") or "")
                    b = base64.b64decode(str(data.get("base64") or ""), validate=False)
                    if len(b) > 16 * 1024 * 1024:
                        raise ValueError("upload limit is 16 MiB in v4")
                    return _ret(handler, {"ok": True, **STATE.fs.put_file(p, b)})
                if path == PREFIX + "/fs/delete":
                    rc = STATE.fs.delete(str(data.get("path") or ""), bool(data.get("is_dir")))
                    return _ret(handler, {"ok": True, "rc": rc})
                if path == PREFIX + "/fs/mkdir":
                    rc = STATE.fs.mkdir(str(data.get("path") or ""))
                    return _ret(handler, {"ok": True, "rc": rc})
                if path == PREFIX + "/fs/rename":
                    rc = STATE.fs.rename(str(data.get("src") or ""), str(data.get("dst") or ""))
                    return _ret(handler, {"ok": True, "rc": rc})
                return _ret(handler, {"ok": False, "error": "not found"}, 404)
    except Exception as exc:
        STATE.last_error = str(exc)
        traceback.print_exc()
        return _ret(handler, {"ok": False, "error": str(exc), "type": type(exc).__name__}, 500)
