from __future__ import annotations

import socket
import struct
import sys
import threading
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

VENDOR_DIR = Path(__file__).with_name("vendor")
if VENDOR_DIR.is_dir() and str(VENDOR_DIR) not in sys.path:
    sys.path.insert(0, str(VENDOR_DIR))

try:
    import serial
    from serial.tools import list_ports
except ImportError:
    serial = None
    list_ports = None

FBS_UUID = bytes.fromhex("F9EC7BC4953C11D2984E525400DC9E09")
S45_UUID = bytes.fromhex("6B01CB31410611D49A770050DA3F471F")


class SerialBridgeError(RuntimeError):
    pass


class ObexError(RuntimeError):
    pass


class TransportStateError(ObexError):
    """Raised when another transport attempt would corrupt the serial state."""


def available_serial_ports() -> list[dict]:
    if list_ports is None:
        return []
    return [
        {"device": p.device, "description": p.description, "hwid": p.hwid}
        for p in list_ports.comports()
    ]


class SerialBridge:
    """Host endpoint used by the WebUI AT/OBEX client.

    QEMU connects as a TCP client.  The bridge keeps a bounded copy of all
    received bytes so the web UI can both log the serial stream and run a
    synchronous AT/OBEX client without fighting a second socket reader.
    """

    def __init__(self, host: str, port: int, log_path: Path, max_buffer: int = 2 * 1024 * 1024):
        self.host = host
        self.port = port
        self.log_path = Path(log_path)
        self.max_buffer = max_buffer
        self._server: socket.socket | None = None
        self._conn: socket.socket | None = None
        self._serial = None
        self._accept_thread: threading.Thread | None = None
        self._reader_thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._cv = threading.Condition()
        self._buf = bytearray()
        self._base = 0
        self._total = 0
        self._send_lock = threading.RLock()
        self._tx_total = 0
        self.last_error = ""
        self.connected_at = 0.0
        self.backend = "tcp"
        self.device = ""
        self.baudrate = 115200

    def start(
        self,
        *,
        backend: str = "tcp",
        device: str = "",
        baudrate: int = 115200,
    ):
        self.stop()
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        self.log_path.unlink(missing_ok=True)
        self._stop.clear()
        self.backend = backend
        self.device = device.strip()
        self.baudrate = int(baudrate)
        self.last_error = ""
        if backend == "serial":
            if serial is None:
                raise SerialBridgeError("pyserial is not installed in webui/vendor")
            if not self.device:
                raise SerialBridgeError("WebUI COM port is not configured")
            try:
                self._serial = serial.Serial(
                    port=self.device,
                    baudrate=self.baudrate,
                    bytesize=serial.EIGHTBITS,
                    parity=serial.PARITY_NONE,
                    stopbits=serial.STOPBITS_ONE,
                    timeout=0.1,
                    write_timeout=2.0,
                    xonxoff=False,
                    rtscts=False,
                    dsrdtr=False,
                )
                self._serial.reset_input_buffer()
                self._serial.reset_output_buffer()
                self.connected_at = time.time()
                self._reader_thread = threading.Thread(
                    target=self._serial_reader_loop,
                    args=(self._serial,),
                    name="siemens-com-reader",
                    daemon=True,
                )
                self._reader_thread.start()
                return
            except Exception as exc:
                self._serial = None
                self.last_error = str(exc)
                raise SerialBridgeError(f"Cannot open WebUI port {self.device}: {exc}") from exc
        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        srv.bind((self.host, self.port))
        srv.listen(1)
        srv.settimeout(0.5)
        self._server = srv
        self._accept_thread = threading.Thread(target=self._accept_loop, name="siemens-usart-accept", daemon=True)
        self._accept_thread.start()

    def stop(self):
        self._stop.set()
        for s in (self._conn, self._server):
            try:
                if s:
                    s.shutdown(socket.SHUT_RDWR)
            except Exception:
                pass
            try:
                if s:
                    s.close()
            except Exception:
                pass
        self._conn = None
        self._server = None
        if self._serial is not None:
            try:
                self._serial.close()
            except Exception:
                pass
        self._serial = None
        reader = self._reader_thread
        if reader and reader is not threading.current_thread():
            reader.join(timeout=1.0)
        self._reader_thread = None
        with self._cv:
            self._cv.notify_all()

    def _accept_loop(self):
        while not self._stop.is_set() and self._server:
            try:
                conn, _addr = self._server.accept()
            except socket.timeout:
                continue
            except OSError:
                return
            try:
                conn.settimeout(0.5)
                try:
                    conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                except OSError:
                    pass
                old = self._conn
                self._conn = conn
                self.connected_at = time.time()
                if old:
                    try:
                        old.close()
                    except Exception:
                        pass
                self._reader_thread = threading.Thread(target=self._reader_loop, args=(conn,), name="siemens-usart-reader", daemon=True)
                self._reader_thread.start()
            except Exception as exc:
                self.last_error = str(exc)

    def _reader_loop(self, conn: socket.socket):
        try:
            with self.log_path.open("ab", buffering=0) as log:
                while not self._stop.is_set() and conn is self._conn:
                    try:
                        data = conn.recv(65536)
                    except socket.timeout:
                        continue
                    if not data:
                        break
                    log.write(data)
                    with self._cv:
                        self._buf.extend(data)
                        self._total += len(data)
                        if len(self._buf) > self.max_buffer:
                            trim = len(self._buf) - self.max_buffer
                            del self._buf[:trim]
                            self._base += trim
                        self._cv.notify_all()
        except Exception as exc:
            if not self._stop.is_set():
                self.last_error = str(exc)
        finally:
            if conn is self._conn:
                try:
                    conn.close()
                except Exception:
                    pass
                self._conn = None
            with self._cv:
                self._cv.notify_all()

    def _serial_reader_loop(self, port):
        try:
            with self.log_path.open("ab", buffering=0) as log:
                while not self._stop.is_set() and port is self._serial:
                    data = port.read(65536)
                    if not data:
                        continue
                    log.write(data)
                    with self._cv:
                        self._buf.extend(data)
                        self._total += len(data)
                        if len(self._buf) > self.max_buffer:
                            trim = len(self._buf) - self.max_buffer
                            del self._buf[:trim]
                            self._base += trim
                        self._cv.notify_all()
        except Exception as exc:
            if not self._stop.is_set():
                self.last_error = str(exc)
        finally:
            if port is self._serial:
                try:
                    port.close()
                except Exception:
                    pass
                self._serial = None
            with self._cv:
                self._cv.notify_all()

    def _append_rx(self, data: bytes, log) -> None:
        if not data:
            return
        log.write(data)
        with self._cv:
            self._buf.extend(data)
            self._total += len(data)
            if len(self._buf) > self.max_buffer:
                trim = len(self._buf) - self.max_buffer
                del self._buf[:trim]
                self._base += trim
            self._cv.notify_all()

    @property
    def connected(self) -> bool:
        if self.backend == "serial":
            return self._serial is not None and bool(self._serial.is_open)
        return self._conn is not None

    def wait_connected(self, timeout: float = 5.0) -> bool:
        end = time.time() + timeout
        while time.time() < end:
            if self.connected:
                return True
            time.sleep(0.05)
        return self.connected

    def mark(self) -> int:
        with self._cv:
            return self._total

    def bytes_from(self, mark: int) -> bytes:
        with self._cv:
            if mark < self._base:
                mark = self._base
            off = mark - self._base
            return bytes(self._buf[off:])

    def wait_from(self, mark: int, predicate: Callable[[bytes], bool], timeout: float = 3.0) -> bytes:
        end = time.time() + timeout
        with self._cv:
            while True:
                if mark < self._base:
                    mark = self._base
                data = bytes(self._buf[mark - self._base:])
                if predicate(data):
                    return data
                if self._stop.is_set():
                    raise SerialBridgeError("Serial bridge stopped")
                if not self.connected:
                    raise SerialBridgeError("QEMU USART is not connected")
                left = end - time.time()
                if left <= 0:
                    return data
                self._cv.wait(min(left, 0.2))

    def send(self, data: bytes):
        with self._send_lock:
            if self.backend == "serial":
                if not self.connected:
                    raise SerialBridgeError("WebUI COM port is not connected")
                self._serial.write(data)
                self._tx_total += len(data)
                return
            conn = self._conn
            if not conn:
                raise SerialBridgeError("QEMU USART is not connected")
            conn.sendall(data)
            self._tx_total += len(data)

    def send_paced(self, data: bytes, *, chunk_size: int = 1, delay: float = 0.02):
        """Send bytes at a serial-like pace instead of one TCP burst.

        A real COM port clocks bytes onto the wire.  A TCP chardev can otherwise
        present an entire AT/OBEX frame to the emulated PMB887x USART at once;
        the current UART model/firmware combination may only accept the first
        byte in that situation.
        """
        if not data:
            return
        chunk_size = max(1, int(chunk_size))
        with self._send_lock:
            if self.backend == "serial":
                if not self.connected:
                    raise SerialBridgeError("WebUI COM port is not connected")
                for pos in range(0, len(data), chunk_size):
                    part = data[pos:pos + chunk_size]
                    self._serial.write(part)
                    self._tx_total += len(part)
                    if delay > 0 and pos + chunk_size < len(data):
                        time.sleep(delay)
                return
            conn = self._conn
            if not conn:
                raise SerialBridgeError("QEMU USART is not connected")
            for pos in range(0, len(data), chunk_size):
                part = data[pos:pos + chunk_size]
                conn.sendall(part)
                self._tx_total += len(part)
                if delay > 0 and pos + chunk_size < len(data):
                    time.sleep(delay)

    def wait_quiet(self, quiet_for: float = 0.20, timeout: float = 1.5) -> bytes:
        """Wait until RX has not changed for quiet_for seconds."""
        start = self.mark()
        last_total = -1
        quiet_since = time.time()
        end = time.time() + timeout
        while time.time() < end:
            with self._cv:
                total = self._total
            if total != last_total:
                last_total = total
                quiet_since = time.time()
            elif time.time() - quiet_since >= quiet_for:
                break
            time.sleep(0.025)
        return self.bytes_from(start)

    def status(self) -> dict:
        return {
            "backend": self.backend,
            "listening": self._server is not None,
            "connected": self.connected,
            "host": self.host,
            "port": self.port,
            "device": self.device or None,
            "baudrate": self.baudrate,
            "available_ports": available_serial_ports(),
            "connected_at": self.connected_at or None,
            "rx_bytes": self._total,
            "tx_bytes": self._tx_total,
            "last_error": self.last_error,
        }


@dataclass
class ObexResponse:
    code: int
    raw: bytes
    headers: list[tuple[int, bytes | int]]

    @property
    def ok(self) -> bool:
        return self.code == 0xA0


class SiemensObexFTP:
    """Minimal Siemens OBEX FTP client with transparent and legacy BFB transports.

    Siemens firmware generations expose two serial paths.  The historical
    ObexFTP implementation probes AT^SBFB=? first: newer phones can switch to
    transparent OBEX through SQWE, while older/compatibility modes encapsulate
    OBEX inside Siemens BFB frames.  We implement both and auto-select.
    """

    def __init__(self, bridge: SerialBridge):
        self.bridge = bridge
        self.lock = threading.RLock()
        self.connected = False
        self.connection_id: int | None = None
        self.max_packet = 4096
        self.mode = "disconnected"
        self.last_error = ""
        self.cwd = "/"
        self.transport = "plain"
        self.bfb_seq = 0
        self.diagnostics: list[str] = []

    @staticmethod
    def _packet(opcode: int, payload: bytes = b"") -> bytes:
        total = 3 + len(payload)
        return bytes([opcode]) + struct.pack(">H", total) + payload

    @staticmethod
    def _h_bytes(hid: int, data: bytes) -> bytes:
        return bytes([hid]) + struct.pack(">H", len(data) + 3) + data

    @staticmethod
    def _h_name(name: str) -> bytes:
        if name == "":
            data = b""
        else:
            data = name.encode("utf-16-be") + b"\x00\x00"
        return SiemensObexFTP._h_bytes(0x01, data)

    @staticmethod
    def _h_type(value: str) -> bytes:
        return SiemensObexFTP._h_bytes(0x42, value.encode("ascii") + b"\x00")

    def _h_conn(self) -> bytes:
        return b"" if self.connection_id is None else bytes([0xCB]) + struct.pack(">I", self.connection_id)

    @staticmethod
    def _h_length(n: int) -> bytes:
        return bytes([0xC3]) + struct.pack(">I", n)

    @staticmethod
    def _parse_headers(buf: bytes, offset: int = 0) -> list[tuple[int, bytes | int]]:
        out: list[tuple[int, bytes | int]] = []
        p = offset
        while p < len(buf):
            hid = buf[p]
            kind = hid & 0xC0
            if kind in (0x00, 0x40):
                if p + 3 > len(buf):
                    break
                ln = struct.unpack(">H", buf[p + 1:p + 3])[0]
                if ln < 3 or p + ln > len(buf):
                    break
                out.append((hid, bytes(buf[p + 3:p + ln])))
                p += ln
            elif kind == 0x80:
                if p + 2 > len(buf):
                    break
                out.append((hid, buf[p + 1]))
                p += 2
            else:
                if p + 5 > len(buf):
                    break
                out.append((hid, struct.unpack(">I", buf[p + 1:p + 5])[0]))
                p += 5
        return out

    @staticmethod
    def _irda_fcs(data: bytes) -> int:
        """CRC-16/IrDA FCS used by Siemens BFB data frames."""
        fcs = 0xFFFF
        for byte in data:
            fcs ^= byte
            for _ in range(8):
                fcs = (fcs >> 1) ^ (0x8408 if (fcs & 1) else 0)
        return fcs ^ 0xFFFF

    @staticmethod
    def _bfb_outer_frame(frame_type: int, payload: bytes) -> bytes:
        if len(payload) > 32:
            raise ObexError("BFB outer payload exceeds 32 bytes")
        ln = len(payload)
        return bytes((frame_type & 0xFF, ln, (frame_type ^ ln) & 0xFF)) + payload

    def _bfb_send_outer(self, frame_type: int, payload: bytes):
        # BFB splits each logical payload into <=32-byte outer frames.
        if not payload:
            self.bridge.send_paced(self._bfb_outer_frame(frame_type, b""), chunk_size=1, delay=0.0015)
            return
        for pos in range(0, len(payload), 32):
            frame = self._bfb_outer_frame(frame_type, payload[pos:pos + 32])
            self.bridge.send_paced(frame, chunk_size=1, delay=0.0015)

    @staticmethod
    def _bfb_parse_outer(data: bytes) -> list[tuple[int, bytes, int]]:
        out: list[tuple[int, bytes, int]] = []
        p = 0
        while p + 3 <= len(data):
            frame_type, ln, chk = data[p], data[p + 1], data[p + 2]
            if ((frame_type ^ ln) & 0xFF) != chk:
                p += 1
                continue
            end = p + 3 + ln
            if end > len(data):
                break
            out.append((frame_type, bytes(data[p + 3:end]), end))
            p = end
        return out

    def _bfb_init(self, timeout: float = 3.0):
        # Equivalent wire handshake to ObexFTP bfb_io_init(): CONNECT/HELLO 0x14
        # and expect payload 14 AA.
        last = b""
        for _ in range(3):
            mark = self.bridge.mark()
            self._bfb_send_outer(0x02, b"\x14")
            data = self.bridge.wait_from(
                mark,
                lambda d: any(t == 0x02 and p[:2] == b"\x14\xAA" for t, p, _e in self._bfb_parse_outer(d)),
                timeout,
            )
            last = data
            if any(t == 0x02 and p[:2] == b"\x14\xAA" for t, p, _e in self._bfb_parse_outer(data)):
                self.bfb_seq = 0
                self.transport = "bfb"
                self.diagnostics.append("BFB HELLO: OK")
                return
            self.bridge.wait_quiet(0.15, 0.5)
        sample = last[-96:].hex(" ") if last else "<no data>"
        raise ObexError(f"BFB HELLO timeout; received {sample}")

    def _bfb_stuff_obex(self, packet: bytes) -> bytes:
        cmd = 0x02 if self.bfb_seq == 0 else 0x03
        seq = self.bfb_seq & 0xFF
        self.bfb_seq = (self.bfb_seq + 1) & 0xFF
        head = bytes((cmd, (~cmd) & 0xFF, seq)) + len(packet).to_bytes(2, "big")
        crc_input = head[2:] + packet
        crc = self._irda_fcs(crc_input)
        return head + packet + crc.to_bytes(2, "little")

    def _bfb_send_ack(self):
        # BFB DATA_ACK special inner frame is simply 01 FE.
        self._bfb_send_outer(0x16, b"\x01\xFE")

    def _bfb_send_obex(self, packet: bytes):
        self._bfb_send_outer(0x16, self._bfb_stuff_obex(packet))

    def _bfb_extract_obex(self, data: bytes) -> bytes | None:
        assembled = bytearray()
        for frame_type, payload, _end in self._bfb_parse_outer(data):
            if frame_type != 0x16:
                continue
            # Outer BFB frames are fragments of one inner BFB DATA message.
            assembled.extend(payload)
            # ACK from phone is not an OBEX payload.
            while len(assembled) >= 2 and assembled[0] == 0x01 and assembled[1] == 0xFE:
                del assembled[:2]
            if len(assembled) < 5:
                continue
            cmd = assembled[0]
            if cmd not in (0x02, 0x03) or assembled[1] != ((~cmd) & 0xFF):
                # Try to re-sync inside noisy input.
                del assembled[0]
                continue
            ln = int.from_bytes(assembled[3:5], "big")
            total = 5 + ln + 2
            if len(assembled) < total:
                continue
            # CRC errors are diagnostic, not fatal for the first implementation;
            # the phone already supplied a complete length-delimited frame.
            return bytes(assembled[5:5 + ln])
        return None

    def _recv_bfb_packet(self, mark: int, timeout: float, connect_response: bool) -> ObexResponse:
        data = self.bridge.wait_from(mark, lambda d: self._bfb_extract_obex(d) is not None, timeout)
        raw = self._bfb_extract_obex(data)
        if raw is None:
            sample = data[-120:].hex(" ") if data else "<no data>"
            raise ObexError(f"Timeout waiting for BFB/OBEX response; received {sample}")
        self._bfb_send_ack()
        if len(raw) < 3:
            raise ObexError("Short OBEX packet inside BFB")
        ln = int.from_bytes(raw[1:3], "big")
        raw = raw[:ln]
        header_off = 7 if connect_response and len(raw) >= 7 else 3
        return ObexResponse(raw[0], raw, self._parse_headers(raw, header_off))

    def _at_info_lines(self, command: str, response: str) -> list[str]:
        cmd = command.strip().upper()
        lines = []
        for line in response.replace("\r", "\n").split("\n"):
            line = line.strip()
            if not line:
                continue
            up = line.upper()
            if up in {"OK", "ERROR", cmd}:
                continue
            lines.append(line)
        return lines

    def _recv_packet(self, mark: int, timeout: float = 4.0, connect_response: bool = False) -> ObexResponse:
        def locate(data: bytes):
            # Search the most recent 64 KiB, but still scan short packets.
            # The old code used range(max(0, len(data)-65536)), which becomes
            # range(0) for every normal small OBEX reply and therefore could
            # never detect CONNECT/GET/PUT responses.
            start = max(0, len(data) - 65536)
            stop = max(start, len(data) - 2)
            for i in range(start, stop):
                code = data[i]
                if code < 0x90:
                    continue
                ln = (data[i + 1] << 8) | data[i + 2]
                if 3 <= ln <= 65535 and i + ln <= len(data):
                    return i, ln
            return None

        data = self.bridge.wait_from(mark, lambda d: locate(d) is not None, timeout)
        loc = locate(data)
        if not loc:
            sample = data[-80:].hex(" ") if data else "<no data>"
            raise ObexError(f"Timeout waiting for OBEX response; received {sample}")
        i, ln = loc
        raw = data[i:i + ln]
        header_off = 7 if connect_response and len(raw) >= 7 else 3
        return ObexResponse(raw[0], raw, self._parse_headers(raw, header_off))

    def _request(
        self,
        packet: bytes,
        *,
        timeout: float = 4.0,
        connect_response: bool = False,
        plain_chunk_size: int = 4,
        plain_delay: float = 0.0008,
    ) -> ObexResponse:
        mark = self.bridge.mark()
        if self.transport == "bfb":
            self._bfb_send_obex(packet)
            return self._recv_bfb_packet(mark, timeout, connect_response)

        # IMPORTANT: MultiCObex writes a full OBEX packet to a real serial
        # device in one write(), but the OS UART still clocks those bytes onto
        # the wire at the configured baud rate.  Our QEMU link is TCP, so a
        # sendall() would present the whole packet as a burst and can overrun
        # the small emulated PMB887x receive FIFO.  Pace transparent OBEX data
        # in FIFO-friendly chunks while keeping the binary packet unchanged.
        self.bridge.send_paced(
            packet,
            chunk_size=max(1, int(plain_chunk_size)),
            delay=max(0.0, float(plain_delay)),
        )
        return self._recv_packet(mark, timeout, connect_response)

    @staticmethod
    def _at_done(data: bytes) -> bool:
        # Treat OK/ERROR as complete result lines regardless of the exact CR/LF
        # arrangement or whether command echo is enabled.
        text = data.replace(b"\x00", b"")
        lines = [x.strip().upper() for x in text.replace(b"\r", b"\n").split(b"\n") if x.strip()]
        return any(
            x in (b"OK", b"ERROR")
            or x.startswith(b"+CME ERROR")
            or x.startswith(b"+CMS ERROR")
            for x in lines
        )

    @staticmethod
    def _sbfb_selects_plain(info_lines: list[str]) -> bool:
        sbfb_upper = " ".join(info_lines).upper()
        # ObexFTP's Siemens path checks for a response beginning with
        # "^SBFB: (0-3" and then uses the newer SQWE transparent protocol.
        return "^SBFB:" in sbfb_upper and "0-3" in sbfb_upper

    @staticmethod
    def _parse_sqwe_state(info_lines: list[str]) -> int | None:
        # Expected Siemens response: ^SQWE: 0 (RCCP), 2 (GIPSY), 3 (OBEX).
        # Keep this parser deliberately small and protocol-specific.
        import re
        text = " ".join(info_lines).upper()
        m = re.search(r"\^SQWE\s*:\s*([0-9]+)", text)
        return int(m.group(1)) if m else None

    def _serial_resync(self):
        # Complete any half-received AT line, then wait until the UART is quiet.
        try:
            self.bridge.send_paced(b"\r", chunk_size=1, delay=0.03)
            self.bridge.wait_quiet(0.18, 0.8)
        except Exception:
            pass

    def _at_once(self, command: str, timeout: float, char_delay: float) -> tuple[bytes, bool]:
        mark = self.bridge.mark()
        payload = command.encode("ascii") + b"\r"
        self.bridge.send_paced(payload, chunk_size=1, delay=char_delay)
        data = self.bridge.wait_from(mark, self._at_done, timeout)

        # QEMU's TCP-backed USART can occasionally accept/echo the whole AT
        # command but lose the terminating CR.  The characteristic symptom is
        # exactly what CX70 produced for AT^SQWE?: the RX stream contains only
        # the command echo and no final result.  In that case do NOT resend the
        # whole command immediately; first send one extra CR, which is the
        # least invasive way to let the firmware execute the already buffered
        # line.
        if not self._at_done(data) and data:
            echo = command.encode("ascii", errors="ignore").upper()
            compact = data.replace(b"\x00", b"").upper()
            if echo and echo in compact:
                try:
                    self.bridge.send_paced(b"\r", chunk_size=1, delay=0.0)
                    data = self.bridge.wait_from(mark, self._at_done, 2.5)
                except Exception:
                    pass

        if not self._at_done(data) and data:
            data = self.bridge.wait_from(mark, self._at_done, 2.0)
        return data, self._at_done(data)

    def _at(self, command: str, timeout: float = 6.0) -> str:
        # TCP is not a UART: without pacing the custom PMB887x USART can see only
        # the first character of a command.  Retry progressively slower.
        attempts = (0.012, 0.030, 0.065)
        last = b""
        for idx, delay in enumerate(attempts):
            if idx:
                self._serial_resync()
            data, done = self._at_once(command, timeout, delay)
            last = data
            text = data.decode("latin-1", errors="replace")
            up = text.upper()
            if done:
                if any(line.strip() == "ERROR" for line in up.replace("\r", "\n").split("\n")):
                    raise ObexError(f"{command}: ERROR ({text.strip()})")
                return text
        sample = last[-160:].hex(" ") if last else "<no data>"
        raise ObexError(f"{command}: no complete response after paced retries; received {sample}")

    def _obex_connect(
        self,
        *,
        plain_chunk_size: int = 4,
        plain_delay: float = 0.0008,
        target: bytes | None = FBS_UUID,
        advertised_mtu: int = 4096,
    ):
        # OBEX CONNECT fixed fields: version 1.0, flags 0, receive MTU.
        # TARGET is optional in OBEX itself; ObexFTP normally uses UUID_FBS,
        # and historically also carries a Siemens S45 UUID compatibility path.
        payload = bytes([0x10, 0x00]) + struct.pack(">H", int(advertised_mtu))
        if target is not None:
            payload += self._h_bytes(0x46, target)
        rsp = self._request(
            self._packet(0x80, payload),
            timeout=8.0,
            connect_response=True,
            plain_chunk_size=plain_chunk_size,
            plain_delay=plain_delay,
        )
        if not rsp.ok:
            raise ObexError(f"OBEX CONNECT failed: 0x{rsp.code:02X}")
        if len(rsp.raw) >= 7:
            self.max_packet = max(255, struct.unpack(">H", rsp.raw[5:7])[0])
        self.connection_id = None
        for hid, value in rsp.headers:
            if hid == 0xCB and isinstance(value, int):
                self.connection_id = value
                break
        self.connected = True
        self.mode = "bfb-obex" if self.transport == "bfb" else "transparent-obex"
        self.cwd = "/"

    def connect(self, preferred: str = "auto") -> dict:
        with self.lock:
            if not self.bridge.wait_connected(4.0):
                raise ObexError("USART0 is not connected to WebUI serial bridge")
            if self.connected:
                return self.status()
            preferred = (preferred or "auto").strip().lower()
            if preferred not in {"auto", "plain", "bfb"}:
                preferred = "auto"
            self.last_error = ""
            self.diagnostics = [f"Preferred transport: {preferred}"]
            self.transport = "plain"
            self.bfb_seq = 0

            # Follow MultiCObex/ObexFTP as closely as possible.  It starts with
            # SIFS/SBFB and does not reset the modem profile with ATZ first.
            # If SIFS cannot be parsed, do one conservative ATZ resync and retry.
            try:
                try:
                    sifs = self._at("AT^SIFS", 6.0)
                except Exception as first_sifs_exc:
                    self.diagnostics.append(f"SIFS first probe: {first_sifs_exc}")
                    self._serial_resync()
                    self._at("ATZ", 8.0)
                    self.diagnostics.append("ATZ recovery: OK")
                    sifs = self._at("AT^SIFS", 6.0)
                info = self._at_info_lines("AT^SIFS", sifs)
                if info:
                    self.diagnostics.append("SIFS: " + " | ".join(info))

                sbfb_text = ""
                sbfb_info: list[str] = []
                try:
                    sbfb_text = self._at("AT^SBFB=?", 6.0)
                    sbfb_info = self._at_info_lines("AT^SBFB=?", sbfb_text)
                    self.diagnostics.append("SBFB: " + (" | ".join(sbfb_info) or "OK/no info"))
                except Exception as exc:
                    self.diagnostics.append(f"SBFB probe: {exc}")

                plain_supported = self._sbfb_selects_plain(sbfb_info)
                if preferred == "plain":
                    plain_supported = True
                elif preferred == "bfb":
                    plain_supported = False

                if plain_supported:
                    self.diagnostics.append("Transport: SQWE transparent OBEX (ObexFTP-compatible)")

                    # MultiCObex cobex_io_init_siemens2(): query current state;
                    # only force RCCP(0) if the phone is not already in state 0.
                    # Query current SQWE state first, like MultiCObex.  Some
                    # CX70 firmware/QEMU combinations echo AT^SQWE? but never
                    # return a final result.  That does not make the transition
                    # impossible: ObexFTP only needs state 0 before entering 3,
                    # and forcing SQWE=0 is safe/idempotent for this purpose.
                    sqwe_state = None
                    sqwe_query_failed = False
                    try:
                        q = self._at("AT^SQWE?", 6.0)
                        qi = self._at_info_lines("AT^SQWE?", q)
                        sqwe_state = self._parse_sqwe_state(qi)
                        self.diagnostics.append(
                            "SQWE?: " + (" | ".join(qi) if qi else "no info") +
                            f"; parsed={sqwe_state if sqwe_state is not None else 'unknown'}"
                        )
                    except Exception as exc:
                        sqwe_query_failed = True
                        self.diagnostics.append(
                            f"SQWE?: no final response ({exc}); forcing RCCP/0 safely"
                        )
                        # Finish any half-buffered AT line before issuing the
                        # idempotent state-setting command.
                        self._serial_resync()

                    if sqwe_query_failed or sqwe_state != 0:
                        self._at("AT^SQWE=0", 8.0)
                        self.diagnostics.append(
                            "SQWE=0: OK" + (" (fallback after silent SQWE?)" if sqwe_query_failed else "")
                        )
                        time.sleep(1.0)
                    else:
                        self.diagnostics.append("SQWE=0: skipped (already RCCP/0)")

                    # ObexFTP requires a final OK from SQWE=3 and then sleeps a
                    # full second before sending the first binary OBEX packet.
                    self._at("AT^SQWE=3", 6.0)
                    self.diagnostics.append("SQWE=3: OK")
                    time.sleep(1.0)
                    self.transport = "plain"

                    # Stay in the same transport state on failure.  A lost first
                    # binary packet is safe to retry without mixing in BFB.
                    # First request uses the exact MultiCObex-style raw write.
                    connect_exc = None
                    # At this point SQWE itself is proven to complete.  If the
                    # phone remains completely silent on CONNECT, distinguish a
                    # transport failure from service/target negotiation without
                    # touching QEMU: probe only legal OBEX CONNECT variants in
                    # the SAME transparent transport.
                    connect_profiles = (
                        (FBS_UUID, 4096, 4, 0.0008, "FBS UUID, MTU 4096"),
                        (FBS_UUID, 1024, 1, 0.0012, "FBS UUID, MTU 1024"),
                        (S45_UUID, 4096, 1, 0.0012, "Siemens S45 UUID, MTU 4096"),
                        (None, 4096, 1, 0.0012, "no TARGET header, MTU 4096"),
                    )
                    for attempt, (target, mtu, chunk_size, delay, label) in enumerate(connect_profiles, 1):
                        try:
                            self.diagnostics.append(f"OBEX CONNECT attempt {attempt}: {label}")
                            self._obex_connect(
                                plain_chunk_size=chunk_size,
                                plain_delay=delay,
                                target=target,
                                advertised_mtu=mtu,
                            )
                            connect_exc = None
                            self.diagnostics.append(f"OBEX CONNECT accepted: {label}")
                            break
                        except Exception as exc:
                            connect_exc = exc
                            self.diagnostics.append(f"OBEX CONNECT attempt {attempt}: {exc}")
                            if attempt < len(connect_profiles):
                                time.sleep(0.8)
                    if connect_exc is not None:
                        self.last_error = (
                            f"SQWE transparent OBEX failed after an ObexFTP-compatible SQWE sequence: {connect_exc}. "
                            "No BFB fallback was attempted and QEMU launch/runtime settings were not changed. "
                            "Restart the emulator before another transport mode is tried."
                        )
                        self.diagnostics.append("Transport state: SQWE/OBEX; all legal CONNECT compatibility probes were silent")
                        raise TransportStateError(self.last_error) from connect_exc
                else:
                    # Old/compatibility path used by Siemens tooling: switch the
                    # firmware into BFB, perform BFB HELLO, then encapsulate OBEX.
                    self.diagnostics.append("Transport: legacy BFB OBEX")
                    try:
                        self._at("AT^SBFB=1", 6.0)
                    except Exception as exc:
                        # Some firmware changes mode before returning a final OK.
                        self.diagnostics.append(f"SBFB=1 final result: {exc}")
                    time.sleep(0.35)
                    self.bridge.wait_quiet(0.12, 0.6)
                    self._bfb_init()
                    self._obex_connect()

            except Exception as first_exc:
                if isinstance(first_exc, TransportStateError):
                    raise
                # If AT mode is unavailable before selecting a transport, the
                # phone may already be in one OBEX mode. Avoid trying both
                # transports in one session: that can leave Siemens serial
                # firmware in a mode that cannot be recovered without restart.
                self.diagnostics.append(f"Primary init failed: {first_exc}")
                diag = "; ".join(self.diagnostics[-8:])
                self.last_error = (
                    f"Init failed before a safe transport was established: {first_exc}; diag: {diag}. "
                    "Restart the emulator or reconnect the serial bridge before trying another transport."
                )
                raise ObexError(self.last_error) from first_exc
            return self.status()

    def disconnect(self):
        with self.lock:
            if self.connected:
                try:
                    rsp = self._request(self._packet(0x81, self._h_conn()), timeout=2.0)
                    if rsp.code not in (0xA0, 0xA1):
                        pass
                except Exception:
                    pass
            self.connected = False
            self.connection_id = None
            self.mode = "disconnected"
            self.transport = "plain"
            self.bfb_seq = 0
            self.cwd = "/"

    def reset_session(self):
        self.connected = False
        self.connection_id = None
        self.mode = "disconnected"
        self.transport = "plain"
        self.bfb_seq = 0
        self.cwd = "/"
        self.last_error = ""
        self.diagnostics = []

    def _require(self):
        if not self.connected:
            raise ObexError("OBEX is not connected. Press «Подключить к телефону» first.")

    def _setpath_one(self, name: str | None, create: bool = False):
        flags = 0 if create else 2
        if name is None:
            flags = 1
            hdr = b""
        else:
            hdr = self._h_name(name)
        rsp = self._request(self._packet(0x85, bytes([flags, 0]) + self._h_conn() + hdr), timeout=3.0)
        if not rsp.ok:
            raise ObexError(f"SETPATH {name!r} failed: 0x{rsp.code:02X}")

    def chdir(self, path: str, create: bool = False):
        self._require()
        path = "/" + path.replace("\\", "/").strip("/") if path.strip("/\\") else "/"
        # empty NAME means default/top directory on Siemens OBEX FTP
        self._setpath_one("", False)
        if path != "/":
            parts = [p for p in path.strip("/").split("/") if p not in ("", ".")]
            for part in parts:
                if part == "..":
                    self._setpath_one(None, False)
                else:
                    self._setpath_one(part, create=create)
        self.cwd = path

    @staticmethod
    def _body_from_response(rsp: ObexResponse) -> bytes:
        out = bytearray()
        for hid, value in rsp.headers:
            if hid in (0x48, 0x49) and isinstance(value, (bytes, bytearray)):
                out.extend(value)
        return bytes(out)

    def _get(self, name: str | None, type_name: str | None = None) -> bytes:
        payload = bytearray(self._h_conn())
        if type_name:
            payload.extend(self._h_type(type_name))
        if name is not None:
            payload.extend(self._h_name(name))
        body = bytearray()
        rsp = self._request(self._packet(0x83, bytes(payload)), timeout=5.0)
        body.extend(self._body_from_response(rsp))
        rounds = 0
        while rsp.code == 0x90:
            rounds += 1
            if rounds > 4096:
                raise ObexError("Too many OBEX GET continuation packets")
            rsp = self._request(self._packet(0x83, self._h_conn()), timeout=5.0)
            body.extend(self._body_from_response(rsp))
        if not rsp.ok:
            raise ObexError(f"OBEX GET failed: 0x{rsp.code:02X}")
        return bytes(body)

    def list(self, path: str = "/") -> list[dict]:
        with self.lock:
            self.chdir(path)
            xml = self._get(None, "x-obex/folder-listing")
            # Some phones prepend whitespace/encoding noise.  Keep only XML.
            start = xml.find(b"<")
            if start > 0:
                xml = xml[start:]
            try:
                root = ET.fromstring(xml.decode("utf-8", errors="replace"))
            except Exception as exc:
                preview = xml[:240].decode("latin-1", errors="replace")
                raise ObexError(f"Invalid folder listing XML: {exc}; {preview}") from exc
            out = []
            for node in list(root):
                tag = node.tag.rsplit("}", 1)[-1].lower()
                if tag not in {"file", "folder", "parent-folder"}:
                    continue
                if tag == "parent-folder":
                    continue
                a = node.attrib
                out.append({
                    "name": a.get("name", ""),
                    "type": "dir" if tag == "folder" else "file",
                    "size": int(a.get("size", "0") or 0),
                    "modified": a.get("modified") or a.get("created") or "",
                    "perm": a.get("user-perm", ""),
                })
            out.sort(key=lambda x: (x["type"] != "dir", x["name"].lower()))
            return out

    @staticmethod
    def split_remote(path: str) -> tuple[str, str]:
        p = path.replace("\\", "/").rstrip("/")
        if not p or p == "/":
            raise ObexError("A file/folder name is required")
        parent, _, name = p.rpartition("/")
        return (parent or "/", name)

    def get_file(self, path: str) -> bytes:
        with self.lock:
            parent, name = self.split_remote(path)
            self.chdir(parent)
            return self._get(name, None)

    def delete(self, path: str):
        with self.lock:
            parent, name = self.split_remote(path)
            self.chdir(parent)
            rsp = self._request(self._packet(0x82, self._h_conn() + self._h_name(name)), timeout=4.0)
            if not rsp.ok:
                raise ObexError(f"DELETE failed: 0x{rsp.code:02X}")

    def mkdir(self, path: str):
        with self.lock:
            parent, name = self.split_remote(path)
            self.chdir(parent)
            self._setpath_one(name, True)

    def rename(self, path: str, new_name: str):
        with self.lock:
            parent, old_name = self.split_remote(path)
            self.chdir(parent)
            src = old_name.encode("utf-16-be")
            dst = new_name.encode("utf-16-be")
            app = b"\x34\x04move" + bytes([0x35, len(src)]) + src + bytes([0x36, len(dst)]) + dst
            rsp = self._request(self._packet(0x82, self._h_conn() + self._h_bytes(0x4C, app)), timeout=4.0)
            if not rsp.ok:
                raise ObexError(f"RENAME failed: 0x{rsp.code:02X}")

    def put_file(self, remote_path: str, data: bytes):
        with self.lock:
            parent, name = self.split_remote(remote_path)
            self.chdir(parent)
            base = self._h_conn() + self._h_name(name) + self._h_length(len(data))
            # Keep enough room for OBEX body header and conservative device MTU.
            mtu = max(255, min(self.max_packet, 8192))
            pos = 0
            first = True
            while True:
                prefix = base if first else self._h_conn()
                room = max(1, mtu - 3 - len(prefix) - 3)
                chunk = data[pos:pos + room]
                pos += len(chunk)
                final = pos >= len(data)
                body_h = self._h_bytes(0x49 if final else 0x48, chunk)
                rsp = self._request(self._packet(0x82 if final else 0x02, prefix + body_h), timeout=6.0)
                if final:
                    if not rsp.ok:
                        raise ObexError(f"PUT failed: 0x{rsp.code:02X}")
                    break
                if rsp.code not in (0x90, 0xA0):
                    raise ObexError(f"PUT continuation failed: 0x{rsp.code:02X}")
                first = False
                if len(data) == 0:
                    break

    def status(self) -> dict:
        return {
            "connected": self.connected,
            "mode": self.mode,
            "connection_id": None if self.connection_id is None else f"0x{self.connection_id:08X}",
            "max_packet": self.max_packet,
            "cwd": self.cwd,
            "last_error": self.last_error,
            "transport": self.transport,
            "diagnostics": list(self.diagnostics[-20:]),
            "serial": self.bridge.status(),
        }
