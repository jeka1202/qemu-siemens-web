from __future__ import annotations

import socket
import struct
import threading
import time
from dataclasses import dataclass
from typing import Iterable


class CGSNError(RuntimeError):
    pass


@dataclass
class ATResult:
    command: str
    ok: bool
    data: bytes
    raw: bytes
    duration_ms: int

    @property
    def text(self) -> str:
        return self.data.decode("latin-1", "replace")

    @property
    def raw_hex(self) -> str:
        return self.raw.hex().upper()


@dataclass
class CallResult:
    address: int
    args: list[int]
    regs: dict[str, int]
    cpsr: int
    response: ATResult

    @property
    def r0(self) -> int:
        return self.regs["R0"]


class SerialATClient:
    """Direct TCP implementation kept for compatibility/testing.

    Normal WebUI integration should use SharedBridgeATClient so QEMU has exactly
    one serial connection. This class intentionally mirrors the public API.
    """

    def __init__(self, host: str = "127.0.0.1", port: int = 4457):
        self.host = host
        self.port = int(port)
        self.sock: socket.socket | None = None
        self.lock = threading.RLock()

    @property
    def connected(self) -> bool:
        return self.sock is not None

    def connect(self, timeout: float = 3.0) -> None:
        with self.lock:
            self.close()
            s = socket.create_connection((self.host, self.port), timeout=timeout)
            s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            s.settimeout(0.1)
            self.sock = s

    def close(self) -> None:
        with self.lock:
            s, self.sock = self.sock, None
            if s is not None:
                try:
                    s.close()
                except OSError:
                    pass

    def send(self, command: str, timeout: float = 3.0, expected_binary: int | None = None,
             safe_replay: bool = False, *, double_cr: bool = False) -> ATResult:
        if self.sock is None:
            raise CGSNError("serial is not connected")
        command = command.rstrip("\r\n")
        wire = command.encode("ascii", "replace") + (b"\r\r" if double_cr else b"\r")
        t0 = time.monotonic()
        with self.lock:
            try:
                self.sock.sendall(wire)
            except OSError as exc:
                raise CGSNError(f"serial send failed: {exc}") from exc
            raw = bytearray()
            deadline = t0 + max(timeout, 0.5)
            while time.monotonic() < deadline:
                try:
                    chunk = self.sock.recv(8192)
                except socket.timeout:
                    continue
                if not chunk:
                    break
                raw += chunk
                if expected_binary is None:
                    if raw.endswith(b"OK\r\n") or raw.endswith(b"ERROR\r\n"):
                        break
                else:
                    i = _binary_payload_index(bytes(raw), expected_binary)
                    if i is not None and _terminal_after(bytes(raw), i + expected_binary) is not None:
                        break
        return _parse_result(command, bytes(raw), expected_binary, t0)



def _terminal_after(data: bytes, offset: int) -> bool | None:
    tail = data[offset:]
    hits: list[tuple[int, bool]] = []
    for token, ok in ((b"OK\r\n", True), (b"ERROR\r\n", False),
                      (b"OK\n", True), (b"ERROR\n", False)):
        i = tail.find(token)
        if i >= 0:
            hits.append((i, ok))
    for token in (b"+CME ERROR", b"+CMS ERROR"):
        i = tail.find(token)
        if i >= 0:
            hits.append((i, False))
    return min(hits, key=lambda x: x[0])[1] if hits else None



def _binary_payload_index(data: bytes, expected_binary: int) -> int | None:
    """Locate the binary A1 block using the framing used by official Sie::SerialPort.

    Official tooling expects CRLF followed by exactly N binary bytes.  Accept an
    A1 at the start as a compatibility fallback when the bridge delivered CRLF
    before our RX mark.
    """
    needle = b"\r\n\xA1"
    i = data.find(needle)
    if i >= 0:
        i += 2
        if len(data) - i >= expected_binary:
            return i
    # Fallback only when A1 is the first non-CR/LF byte of this transaction.
    j = 0
    while j < len(data) and data[j] in (0x0D, 0x0A):
        j += 1
    if j < len(data) and data[j] == 0xA1 and len(data) - j >= expected_binary:
        return j
    return None



def _parse_result(command: str, raw: bytes, expected_binary: int | None, t0: float) -> ATResult:
    if expected_binary is not None:
        i = _binary_payload_index(raw, expected_binary)
        if i is None:
            raise CGSNError(
                f"short/no CGSN binary reply for {command}; expected={expected_binary}; "
                f"transport=official-sie-sendat; raw={raw.hex().upper()[:4096]}"
            )
        data = raw[i:i + expected_binary]
        suffix = raw[i + expected_binary:].lstrip(b"\r\n")
        if not suffix.startswith((b"OK\r\n", b"ERROR\r\n")):
            raise CGSNError(f"Incomplete or oversized CGSN reply for {command}")
        return ATResult(command, data[:1] == b"\xA1", data, raw,
                        int((time.monotonic() - t0) * 1000))

    status = None
    cut = None
    for token, ok in ((b"OK\r\n", True), (b"ERROR\r\n", False)):
        i = raw.rfind(token)
        if i >= 0 and (cut is None or i > cut):
            cut, status = i, ok
    if status is None:
        raise CGSNError(f"AT timeout for {command}; raw={raw.hex().upper()[:2048]}")
    payload = raw[:cut]
    # Remove optional command echo and framing.
    w = command.encode("ascii", "replace")
    for e in (w + b"\r", w + b"\r\r", w + b"\r\n"):
        if payload.startswith(e):
            payload = payload[len(e):]
            break
    while payload.startswith(b"\r\n"):
        payload = payload[2:]
    while payload.endswith((b"\r\n", b"\r", b"\n")):
        payload = payload[:-2] if payload.endswith(b"\r\n") else payload[:-1]
    return ATResult(command, bool(status), payload, raw,
                    int((time.monotonic() - t0) * 1000))


class NativeSiemensSerialATClient:
    """Native Siemens serial transport over WebUI's QEMU USART0 TCP listener.

    The WebUI already owns a TCP server (SerialBridge) on 127.0.0.1:4457 and
    launches QEMU with ``-serial tcp:127.0.0.1:4457,...``.  QEMU is therefore
    the TCP client and this object is the Siemens-side serial client layered on
    the *accepted* USART0 connection.  No second connection to QEMU is created.

    Transaction semantics deliberately follow pmb887x-dev's Sie::SerialPort +
    Sie::CGSN:
      * short terminal setup (Q0/V1/E0);
      * one logical write of the AT line over a serial-like byte clock;
      * binary replies are framed as CRLF + exact N bytes;
      * the final textual OK/ERROR is harvested before the next command;
      * CGSN function calls keep the historical double-CR behaviour.

    The only adaptation for QEMU's TCP chardev is byte pacing.  On a physical
    COM port the UART clocks bytes naturally; a TCP write has no such timing.
    SerialBridge.send_paced() provides that missing host-side serial clock while
    QEMU still owns the guest USART FIFO/backpressure.
    """

    BYTE_DELAY = 0.005
    CONTROL_DELAY = 0.005
    RX_FIFO_GUARD = 0.25
    ECHO_GATED_BYTES = 8

    def __init__(self, bridge, shared_lock=None, obex=None):
        self.bridge = bridge
        self.session_lock = shared_lock or threading.RLock()
        self.obex = obex
        self.host = getattr(bridge, "host", "127.0.0.1")
        self.port = int(getattr(bridge, "port", 4457) or 4457)
        self._prepared_epoch = None
        self._native_session_active = False
        self._native_session_entered_at = None
        self._native_session_last_error = ""

    @property
    def connected(self) -> bool:
        return bool(getattr(self.bridge, "connected", False))

    @property
    def native_session_active(self) -> bool:
        return bool(self._native_session_active and self.connected
                    and self._prepared_epoch == self._epoch())

    @property
    def session_active(self) -> bool:
        return self.native_session_active

    @property
    def in_native_session(self) -> bool:
        return self.native_session_active

    @property
    def session_info(self) -> dict:
        try:
            obex_mode = str(getattr(self.obex, "mode", "") or "") if self.obex is not None else ""
            obex_connected = bool(getattr(self.obex, "connected", False)) if self.obex is not None else False
        except Exception:
            obex_mode = ""
            obex_connected = False
        epoch = self._epoch()
        return {
            "active": self.native_session_active,
            "native": True,
            "connected": self.connected,
            "shared": True,
            "transport": "native-siemens-serial",
            "backend": "qemu--serial/usart0",
            "host": self.host,
            "port": self.port,
            "prepared": bool(epoch is not None and self._prepared_epoch == epoch),
            "epoch": epoch,
            "entered_at": self._native_session_entered_at,
            "obex_mode": obex_mode,
            "obex_connected": obex_connected,
            "last_error": self._native_session_last_error,
        }

    def _epoch(self):
        return getattr(self.bridge, "connected_at", None)

    def connect(self, timeout: float = 3.0) -> None:
        if not self.bridge.wait_connected(timeout):
            self._native_session_active = False
            raise CGSNError(
                f"QEMU USART0 is not connected to WebUI native serial server "
                f"{self.host}:{self.port}"
            )

    def close(self) -> None:
        # The accepted TCP connection belongs to WebUI/QEMU, not to one HTTP
        # debugger request.  Never close it from the serial client.
        return

    def _guard_at_mode(self) -> None:
        if self.obex is None:
            return
        mode = str(getattr(self.obex, "mode", "") or "").lower()
        if bool(getattr(self.obex, "connected", False)) or mode not in ("", "idle", "unknown", "disconnected", "at"):
            raise CGSNError(
                f"USART0 is currently in {mode or 'OBEX'} mode. "
                f"Disconnect OBEX or restart the phone serial session before Native Siemens Serial."
            )

    def enter_native_session(self, timeout: float = 3.0, *args, **kwargs) -> bool:
        with self.session_lock:
            try:
                self.connect(float(timeout))
                self._guard_at_mode()
                # Reset only WebUI's OBEX bookkeeping.  We intentionally do not
                # send SQWE/SBFB here; a fresh AT session must remain in AT mode.
                if self.obex is not None:
                    try:
                        if hasattr(self.obex, "reset_session"):
                            self.obex.reset_session()
                        self.obex.mode = "at"
                        self.obex.connected = False
                    except Exception:
                        pass
                self._prepared_epoch = None
                self._prepare()
                self._native_session_active = True
                self._native_session_entered_at = time.time()
                self._native_session_last_error = ""
            except Exception as exc:
                self._native_session_active = False
                self._native_session_last_error = str(exc)
                raise
        return True

    def leave_native_session(self, *args, **kwargs) -> bool:
        self._native_session_active = False
        return True

    def exit_native_session(self, *args, **kwargs) -> bool:
        return self.leave_native_session(*args, **kwargs)

    def _wait(self, mark: int, predicate, absolute: float = 10.0, idle: float = 2.0) -> bytes:
        started = time.monotonic()
        last_len = -1
        last_progress = started
        data = b""
        while time.monotonic() - started < absolute:
            data = self.bridge.bytes_from(mark)
            if predicate(data):
                return data
            n = len(data)
            if n != last_len:
                last_len = n
                last_progress = time.monotonic()
            elif n and time.monotonic() - last_progress >= idle:
                return data
            if not self.connected:
                raise CGSNError("QEMU USART0 disconnected during Siemens serial transaction")
            time.sleep(0.005)
        return data

    @staticmethod
    def _has_terminal(data: bytes) -> bool:
        return (
            b"OK\r\n" in data or b"ERROR\r\n" in data or
            b"OK\n" in data or b"ERROR\n" in data or
            b"+CME ERROR" in data or b"+CMS ERROR" in data
        )

    def _serial_write(self, data: bytes, *, delay: float | None = None) -> None:
        """Clock bytes onto QEMU USART0 like a physical host serial port."""
        if delay is None:
            delay = self.BYTE_DELAY
        if data.endswith(b"\r"):
            body = data.rstrip(b"\r")
            if body.startswith(b"AT"):
                mark = self.bridge.mark()
                for index, value in enumerate(body):
                    self.bridge.send(bytes([value]))
                    if index < self.ECHO_GATED_BYTES:
                        prefix = body[:index + 1]
                        echoed = self.bridge.wait_from(mark, lambda b: prefix in b, timeout=5.0)
                        if prefix not in echoed:
                            raise CGSNError(
                                f"Incomplete AT command echo at byte {index}; command aborted"
                            )
                    time.sleep(max(self.RX_FIFO_GUARD, float(delay)))
                self.bridge.send(b"\r")
                time.sleep(self.RX_FIFO_GUARD)
            else:
                self.bridge.send_paced(body, chunk_size=1, delay=max(0.02, float(delay)))
        else:
            self.bridge.send_paced(data, chunk_size=1, delay=max(0.0, float(delay)))

    def _send_terminal(self, command: str, *, timeout: float = 3.0) -> bytes:
        command = command.rstrip("\r\n")
        try:
            self.bridge.wait_quiet(quiet_for=0.10, timeout=0.8)
        except Exception:
            time.sleep(0.10)
        mark = self.bridge.mark()
        self._serial_write(command.encode("ascii", "replace") + b"\r", delay=self.CONTROL_DELAY)
        raw = self._wait(
            mark, self._has_terminal,
            absolute=max(8.0, timeout), idle=max(5.0, timeout),
        )
        echo = command.encode("ascii", "replace") + b"\r"
        echo_pos = raw.rfind(echo)
        response = raw[echo_pos + len(echo):] if echo_pos >= 0 else raw
        if b"OK\r\n" not in response and b"OK\n" not in response:
            raise CGSNError(
                f"AT preparation failed for {command}; transport=native-siemens-serial; "
                f"raw={raw.hex().upper()[:2048]}"
            )
        return raw

    def _resync_at_line(self) -> None:
        """Terminate and drain a delayed partial command before sending AT."""
        mark = self.bridge.mark()
        self.bridge.send(b"\r")
        try:
            self.bridge.wait_quiet(quiet_for=0.25, timeout=0.8)
        except Exception:
            time.sleep(0.25)

    def _prepare(self) -> None:
        epoch = self._epoch()
        if epoch is not None and self._prepared_epoch == epoch:
            return

        # Clear any half-entered line left by an earlier debugger/OBEX attempt.
        try:
            self.bridge.wait_quiet(quiet_for=0.25, timeout=1.0)
            self._resync_at_line()
        except Exception:
            pass

        # Equivalent terminal state to the historical "ATQ0 V1 E0" handshake,
        # split into short commands because that is demonstrably more robust on
        # the current CX70/QEMU USART0 path.
        last_exc = None
        for attempt in range(3):
            try:
                self._send_terminal("AT", timeout=3.0)
                last_exc = None
                break
            except Exception as exc:
                last_exc = exc
                try:
                    self._resync_at_line()
                except Exception:
                    pass
        if last_exc is not None:
            raise last_exc

        self._send_terminal("ATQ0", timeout=3.0)
        self._send_terminal("ATV1", timeout=3.0)
        self._send_terminal("ATE1", timeout=3.0)
        try:
            self.bridge.wait_quiet(quiet_for=0.20, timeout=1.0)
        except Exception:
            time.sleep(0.20)
        self._prepared_epoch = epoch

    def send(self, command: str, timeout: float = 3.0, expected_binary: int | None = None,
             safe_replay: bool = False, *, double_cr: bool = False) -> ATResult:
        if not command:
            raise CGSNError("empty AT command")
        command = command.rstrip("\r\n")

        with self.session_lock:
            self.connect(timeout=min(max(float(timeout), 0.2), 4.0))
            self._guard_at_mode()
            self._prepare()
            try:
                self.bridge.wait_quiet(quiet_for=0.12, timeout=1.0)
            except Exception:
                time.sleep(0.12)

            wire = command.encode("ascii", "replace") + (b"\r\r" if double_cr else b"\r")

            def response_for_command(data):
                echo = command.encode("ascii") + b"\r"
                index = data.find(echo)
                return data[index + len(echo):] if index >= 0 else b""

            def transact() -> tuple[int, bytes, float]:
                self.bridge.send(b"\r")
                self.bridge.wait_quiet(quiet_for=0.15, timeout=0.8)
                mark = self.bridge.mark()
                t0 = time.monotonic()
                self._serial_write(wire)
                if expected_binary is None:
                    raw0 = self._wait(
                        mark, self._has_terminal,
                        absolute=max(5.0, float(timeout)), idle=1.5,
                    )
                    return mark, raw0, t0

                # Sie::SerialPort::sendAt(binary:N): first CRLF + exact N binary
                # bytes, then the trailing textual result line.
                raw0 = self._wait(
                    mark,
                    lambda d: _binary_payload_index(response_for_command(d), expected_binary) is not None,
                    absolute=max(10.0, float(timeout)), idle=3.0,
                )
                raw0 = response_for_command(raw0)
                i0 = _binary_payload_index(raw0, expected_binary)
                if i0 is None:
                    return mark, raw0, t0
                end0 = i0 + expected_binary
                raw1 = self._wait(
                    mark,
                    lambda d: _terminal_after(response_for_command(d), end0) is not None,
                    absolute=6.0, idle=1.5,
                )
                raw1 = response_for_command(raw1)
                return mark, raw1 if len(raw1) >= len(raw0) else raw0, t0

            mark, raw, t0 = transact()
            first_raw = raw
            replayed = False

            if expected_binary is not None and _binary_payload_index(raw, expected_binary) is None:
                if safe_replay:
                    # Only idempotent reads/memset bootstrap may replay once.
                    # Re-synchronise terminal state first; stateful FindNextFile
                    # calls never set safe_replay and therefore never execute twice.
                    self._prepared_epoch = None
                    self._prepare()
                    mark, raw, t0 = transact()
                    replayed = True
                if _binary_payload_index(raw, expected_binary) is None:
                    raise CGSNError(
                        f"short/no CGSN binary reply for {command}; expected={expected_binary}; "
                        f"transport=native-siemens-serial; double_cr={int(double_cr)}; "
                        f"safe_replay={int(bool(safe_replay))}; replayed={int(replayed)}; "
                        f"raw1={first_raw.hex().upper()[:2048]}; raw2={raw.hex().upper()[:2048]}"
                    )

            result = _parse_result(command, raw, expected_binary, t0)
            try:
                self.bridge.wait_quiet(quiet_for=0.20, timeout=1.0)
            except Exception:
                pass
            return result

    def initialize(self) -> dict[str, ATResult]:
        with self.session_lock:
            self.connect(3.0)
            self._prepared_epoch = None
            self._prepare()
        return {
            "AT": self.send("AT", 2.5),
            "CGMI": self.send("AT+CGMI", 3.0),
            "CGMM": self.send("AT+CGMM", 3.0),
        }


# Compatibility name used by the existing integrated.py.  The implementation
# is no longer the experimental SharedBridge transport: it is the Native Siemens
# Serial client above, running on the same WebUI TCP server/QEMU --serial socket.
SharedBridgeATClient = NativeSiemensSerialATClient

class CGSN6846:
    MAX_RW_CHUNK = 128
    MEMSET_ADDR = 0xA16EEDB8

    def __init__(self, at):
        self.at = at
        self.last_write_mode = "none"
        self.prefer_memset = False
        # Native Siemens transport gives AT+CGSN* a fresh chance.  Earlier
        # failures were observed on the experimental SharedBridge transaction
        # layer, not on the official-style SerialPort framing.  Cache the result
        # so one unsupported '*' attempt cannot poison every later FS write.
        self._star_state = "unknown"   # unknown | supported | unsupported
        # Accepted for compatibility with v16+ LiveFS, but native readMemory()
        # deliberately follows Sie::CGSN and uses AT+CGSN:addr,len.
        self.prefer_query_reads = False

    def _read_aligned(self, address: int, size: int) -> bytes:
        if address & 3 or size & 3:
            raise CGSNError("internal CGSN read requires 4-byte alignment")
        out = bytearray()
        pos = 0
        while pos < size:
            n = min(self.MAX_RW_CHUNK, size - pos)
            n &= ~3
            if n <= 0:
                n = 4
            cmd = f"AT+CGSN:{(address + pos) & 0xFFFFFFFF:08X},{n:08X}"
            r = self.at.send(cmd, timeout=12.0, expected_binary=n + 1, safe_replay=True)
            if not r.ok or len(r.data) != n + 1 or r.data[0] != 0xA1:
                raise CGSNError(f"CGSN read failed at 0x{address+pos:08X}")
            out += r.data[1:]
            pos += n
        return bytes(out)

    def read_memory(self, address: int, size: int) -> bytes:
        """Read arbitrary bytes through 4-byte-aligned patch transactions."""
        size = int(size)
        if size < 0 or size > 32 * 1024 * 1024:
            raise CGSNError("invalid memory read size")
        if size == 0:
            return b""
        address &= 0xFFFFFFFF
        base = address & ~3
        lead = address - base
        total = (lead + size + 3) & ~3
        raw = self._read_aligned(base, total)
        return raw[lead:lead + size]

    def query_words(self, addresses: Iterable[int]) -> list[int]:
        addrs = [int(a) & 0xFFFFFFFF for a in addresses]
        if not addrs:
            return []
        cmd = "AT+CGSN%" + "".join(f"{a:08X}" for a in addrs)
        r = self.at.send(cmd, timeout=10.0, expected_binary=1 + 4 * len(addrs), safe_replay=True)
        if not r.ok or r.data[:1] != b"\xA1":
            raise CGSNError("CGSN query failed")
        return list(struct.unpack("<" + "I" * len(addrs), r.data[1:]))

    def call(self, address: int, args: Iterable[int] = (), *, safe_replay: bool = False) -> CallResult:
        regs_in = [int(x) & 0xFFFFFFFF for x in args][:8]
        # Match tools/lib/Sie/CGSN.pm: AT+CGSN@... already has CR in $cmd and
        # sendAt() is called with another CR, i.e. two CR bytes for function calls.
        cmd = f"AT+CGSN@{address & 0xFFFFFFFF:08X}"
        if regs_in:
            cmd += "," + ",".join(f"{x:08X}" for x in regs_in)
        else:
            # Historical code leaves the separator before an empty arg list.
            cmd += ","
        r = self.at.send(cmd, timeout=10.0, expected_binary=57,
                         safe_replay=safe_replay, double_cr=True)
        if not r.ok or len(r.data) != 57 or r.data[0] != 0xA1:
            raise CGSNError(f"CGSN function call failed: 0x{address:08X}")
        vals = struct.unpack("<14I", r.data[1:57])
        regs = {f"R{i}": vals[i] for i in range(13)}
        return CallResult(address & 0xFFFFFFFF, regs_in, regs, vals[13], r)

    def _write_star_aligned(self, address: int, data: bytes) -> None:
        """Patch 6846 word writer.

        The handler consumes complete 32-bit words.  Sending a 5-byte C string
        directly can overwrite/truncate the final partial word.  Callers merge
        unaligned edges with the existing RAM first, then this routine only
        transmits address/length multiples of four.
        """
        data = bytes(data)
        if address & 3 or len(data) & 3:
            raise CGSNError("CGSN * write requires 4-byte-aligned address and length")
        pos = 0
        while pos < len(data):
            n = min(self.MAX_RW_CHUNK, len(data) - pos) & ~3
            if n <= 0:
                n = 4
            chunk = data[pos:pos + n]
            cmd = f"AT+CGSN*{(address + pos) & 0xFFFFFFFF:08X}{chunk.hex().upper()}"
            r = self.at.send(cmd, timeout=12.0, expected_binary=1,
                             safe_replay=True, double_cr=False)
            if not r.ok or r.data != b"\xA1":
                raise CGSNError(f"CGSN * write failed at 0x{address+pos:08X}")
            # The patch acknowledges before its AT handler has fully returned.
            # Without this guard the following function call can disappear.
            time.sleep(0.75)
            try:
                self.at.send("AT", timeout=4.0, safe_replay=True)
            except Exception:
                # The wake-up probe itself may be swallowed by USART0; the
                # completed '*' write is still valid and must not be replayed.
                pass
            pos += len(chunk)
        self._star_state = "supported"
        self.last_write_mode = "star-word-aligned"

    def _write_star(self, address: int, data: bytes, *, verify: bool = False) -> None:
        data = bytes(data)
        if not data:
            return
        address &= 0xFFFFFFFF
        base = address & ~3
        end = address + len(data)
        aligned_end = (end + 3) & ~3
        lead = address - base

        # Read-modify-write the edge words.  This is the key fix for path/mask
        # strings such as b"0:\\\\*\\0" whose length is not a multiple of four.
        if lead or end != aligned_end:
            merged = bytearray(self._read_aligned(base, aligned_end - base))
            merged[lead:lead + len(data)] = data
            payload = bytes(merged)
        else:
            payload = data
        self._write_star_aligned(base, payload)
        if verify:
            got = self.read_memory(address, len(data))
            if got != data:
                raise CGSNError(
                    f"CGSN * verify failed at 0x{address:08X}: "
                    f"want={data.hex().upper()} got={got.hex().upper()}"
                )
            self.last_write_mode = "star-word-aligned-verified"

    def _write_via_memset(self, address: int, data: bytes, verify: bool = False) -> None:
        """Fallback writer using firmware memset().

        Consecutive equal bytes are collapsed into one call.  This remains very
        efficient for the large zero-filled DIR_ENTRY/error buffers used by
        LiveFS, but it is intentionally no longer the first choice for mixed
        strings/control blocks because that could require one AT+CGSN@ call per
        character.
        """
        if not data:
            return
        i = 0
        while i < len(data):
            b = data[i]
            j = i + 1
            while j < len(data) and data[j] == b:
                j += 1
            self.call(self.MEMSET_ADDR, [address + i, b, j - i], safe_replay=True)
            i = j
        self.last_write_mode = "call-memset"
        if verify:
            got = self.read_memory(address, len(data))
            if got != data:
                raise CGSNError(
                    f"memory verify failed at 0x{address:08X}: want={data.hex().upper()} got={got.hex().upper()}"
                )
            self.last_write_mode = "call-memset-verified"

    @staticmethod
    def _all_same(data: bytes) -> bool:
        return bool(data) and data.count(data[:1]) == len(data)

    def write_memory(self, address: int, data: bytes, verify: bool = False) -> None:
        data = bytes(data)
        if not data:
            return
        if self.prefer_memset:
            self._write_via_memset(address, data, verify=verify)
            return

        # Large homogeneous regions are exactly what memset is good at: one @
        # call instead of several 128-byte '*' commands.  This covers clearing
        # DIR_ENTRY/error buffers without changing their semantics.
        if len(data) >= 16 and self._all_same(data):
            self._write_via_memset(address, data, verify=verify)
            return

        # Mixed data uses the patch word writer.  _write_star performs an
        # aligned read-modify-write for partial edge words, which prevents
        # C strings/masks from corrupting neighbouring scratch bytes.
        if self._star_state != "unsupported":
            try:
                self._write_star(address, data, verify=verify)
                return
            except Exception as star_exc:
                self._star_state = "unsupported"
                # Re-sync only for a fallback which is safe to repeat.  The
                # NativeSerial client owns the same USART session and can prepare
                # AT mode again without touching QEMU or the phone runtime.
                try:
                    if hasattr(self.at, "_prepared_epoch"):
                        self.at._prepared_epoch = None
                    if hasattr(self.at, "_prepare"):
                        self.at._prepare()
                except Exception:
                    pass
                # Preserve the reason in the mode string for Probe diagnostics.
                self.last_write_mode = f"star-failed:{type(star_exc).__name__}"

        # Fallback for firmware/patch variants where '*' is genuinely absent.
        self._write_via_memset(address, data, verify=verify)

    def test(self) -> dict:
        ats = {
            "AT": self.at.send("AT", 3.0),
            "CGMI": self.at.send("AT+CGMI", 3.0),
            "CGMM": self.at.send("AT+CGMM", 3.0),
        }
        probe = self.read_memory(0xA000003C, 4)
        return {"at": ats, "flash_probe": probe.hex().upper()}

    def probe_dialect(self) -> dict:
        tests = []
        for name, fn in (
            ("read-colon", lambda: self.read_memory(0x0008E004, 4)),
            ("query-percent", lambda: struct.pack("<I", self.query_words([0x0008E004])[0])),
            ("call-at", lambda: struct.pack("<I", self.call(0xA082100C, []).r0)),
        ):
            rec = {"name": name, "ok": False}
            try:
                b = fn()
                rec.update(ok=True, data_hex=b.hex().upper())
            except Exception as exc:
                rec["error"] = str(exc)
            tests.append(rec)
        return {"modern_detected": any(t["ok"] for t in tests), "legacy_detected": False, "tests": tests}
