from __future__ import annotations

import hashlib
import os
import re
import shutil
import tempfile
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import Iterable


class VKPError(ValueError):
    pass


@dataclass(frozen=True)
class PatchWrite:
    address: int
    old: bytes
    new: bytes
    allow_ff_old: bool
    line_no: int
    source_line: str

    def public(self) -> dict:
        return {
            "address": self.address,
            "address_hex": f"0x{self.address:08X}",
            "length": len(self.new),
            "old": self.old.hex().upper(),
            "new": self.new.hex().upper(),
            "line_no": self.line_no,
            "allow_ff_old": self.allow_ff_old,
        }


def _split_vkp_csv(text: str) -> list[str]:
    """Split a V_KLay byte expression on commas outside quoted strings.

    Advanced Siemens VKPs (Master Patch / Function Library / ElfPack helpers)
    use expressions such as::

        0xB1C2D3E4,0x00001EFF,0000000000000000,"name",00

    and strings themselves may contain commas.  A plain ``str.split(',')``
    therefore corrupts valid patches.
    """
    parts: list[str] = []
    buf: list[str] = []
    quote: str | None = None
    escaped = False

    for ch in text:
        if escaped:
            buf.append(ch)
            escaped = False
            continue
        if quote is not None:
            if ch == "\\":
                # Keep the slash; it may be a literal Siemens path separator.
                # We only use escaped=True so an immediately following quote
                # does not terminate the string by accident.
                buf.append(ch)
                escaped = True
                continue
            buf.append(ch)
            if ch == quote:
                quote = None
            continue
        if ch in {'"', "'"}:
            quote = ch
            buf.append(ch)
            continue
        if ch == ',':
            parts.append(''.join(buf).strip())
            buf.clear()
            continue
        buf.append(ch)

    if quote is not None:
        raise VKPError(f"Unterminated quoted string in {text!r}")
    parts.append(''.join(buf).strip())
    return parts


def _decode_vkp_string(token: str, encoding: str) -> bytes:
    """Decode a quoted V_KLay byte-string token.

    V_KLay uses quoted strings as literal bytes in advanced patches.  Keep
    backslashes literal (important for Siemens paths like ``2:\\...``), while
    accepting the common escaped quote/backslash forms.
    """
    if len(token) < 2 or token[0] not in {'"', "'"} or token[-1] != token[0]:
        raise VKPError(f"Invalid quoted string token: {token!r}")
    quote = token[0]
    body = token[1:-1]
    out: list[str] = []
    i = 0
    while i < len(body):
        ch = body[i]
        if ch == "\\" and i + 1 < len(body):
            nxt = body[i + 1]
            if nxt == quote or nxt == "\\":
                out.append(nxt)
                i += 2
                continue
        out.append(ch)
        i += 1
    try:
        return ''.join(out).encode(encoding)
    except UnicodeEncodeError as exc:
        raise VKPError(
            f"Quoted string cannot be encoded as {encoding}: {token!r}"
        ) from exc


def parse_bytes(text: str, *, string_encoding: str = "latin-1") -> bytes:
    """Parse V_KLay byte-expression syntax.

    Supported atoms:
    - plain hexadecimal bytes, e.g. ``AABBCC`` or ``AA BB CC``;
    - 32-bit little-endian integer atoms, e.g. ``0xA0FC3001``;
    - quoted literal byte strings, e.g. ``"ADD_TALKCURTIME"``;
    - comma-separated mixtures of the above.

    The 0x semantics match the original ``apply_vkp.py`` in this project.
    """
    out = bytearray()
    for part in _split_vkp_csv(text):
        part = part.strip()
        if not part:
            continue
        if part[0:1] in {'"', "'"}:
            out += _decode_vkp_string(part, string_encoding)
            continue
        if part.lower().startswith("0x"):
            try:
                value = int(part, 16)
            except ValueError as exc:
                raise VKPError(f"Invalid 32-bit value: {part}") from exc
            if not 0 <= value <= 0xFFFFFFFF:
                raise VKPError(f"32-bit value is out of range: {part}")
            out += value.to_bytes(4, "little")
            continue

        compact = re.sub(r"\s+", "", part)
        if not compact:
            continue
        if len(compact) % 2:
            raise VKPError(f"Odd hex length in {text!r}")
        if not re.fullmatch(r"[0-9A-Fa-f]+", compact):
            raise VKPError(f"Invalid hex bytes: {text!r}")
        try:
            out += bytes.fromhex(compact)
        except ValueError as exc:  # defensive; regex above should catch it
            raise VKPError(f"Invalid hex bytes: {text!r}") from exc
    return bytes(out)


def _strip_vkp_inline_comment(line: str) -> str:
    """Remove a V_KLay ';' comment without cutting semicolons inside strings."""
    quote = None
    escaped = False
    for i, ch in enumerate(line):
        if escaped:
            escaped = False
            continue
        if ch == "\\" and quote is not None:
            escaped = True
            continue
        if quote is not None:
            if ch == quote:
                quote = None
            continue
        if ch in {"'", '"'}:
            quote = ch
            continue
        if ch == ";":
            return line[:i].rstrip()
    return line.rstrip()


def _iter_vkp_logical_lines(text: str):
    """Yield ``(line_no, logical_line)`` with V_KLay string continuations joined.

    Master Patch / Function Library VKPs frequently embed long text blobs as::

        0FC3830: 0xB1C2D3E4,...,"\\
        {p=Example ...}\\
        {1 b Value v=10}\\
        ",00

    The trailing backslash continues the *quoted string* onto the next
    physical line.  Treating the file line-by-line makes these patches look
    malformed, so join those physical lines before normal parsing.
    """
    buf = ""
    start_no = 1
    quote: str | None = None

    def scan_piece(piece: str, current_quote: str | None) -> str | None:
        escaped = False
        q = current_quote
        for idx, ch in enumerate(piece):
            if escaped:
                escaped = False
                continue
            if q is not None:
                if ch == "\\":
                    # A final backslash while a quote is open is handled as a
                    # physical-line continuation below, not as string data.
                    if idx != len(piece) - 1:
                        escaped = True
                    continue
                if ch == q:
                    q = None
                continue
            if ch in {'"', "'"}:
                q = ch
        return q

    for line_no, raw in enumerate(text.splitlines(), 1):
        piece = raw.rstrip("\r\n")
        if not buf:
            start_no = line_no
        quote = scan_piece(piece, quote)

        if quote is not None and piece.endswith("\\"):
            # V_KLay/C-style physical continuation: remove only the final
            # continuation slash and do not inject a newline byte.
            buf += piece[:-1]
            continue

        buf += piece
        yield start_no, buf
        buf = ""
        quote = None

    if buf:
        # Let parse_bytes produce a useful unterminated-string error later.
        yield start_no, buf


def _split_old_new_columns(rest: str) -> tuple[str, str] | None:
    """Split OLD and NEW fields on the first whitespace outside quotes.

    This preserves spaces inside quoted byte strings.
    """
    quote: str | None = None
    escaped = False
    for i, ch in enumerate(rest):
        if escaped:
            escaped = False
            continue
        if quote is not None:
            if ch == "\\":
                escaped = True
                continue
            if ch == quote:
                quote = None
            continue
        if ch in {'"', "'"}:
            quote = ch
            continue
        if ch.isspace():
            left = rest[:i].strip()
            right = rest[i:].strip()
            if left and right:
                return left, right
    return None


def parse_patch_text(text: str, *, string_encoding: str = "latin-1") -> list[PatchWrite]:
    base = 0
    allow_ff_old = False
    writes: list[PatchWrite] = []

    for line_no, raw in _iter_vkp_logical_lines(text):
        line = raw.strip()
        if not line or line.startswith(";"):
            continue

        line = _strip_vkp_inline_comment(line).strip()
        if not line:
            continue

        if line.startswith("#pragma"):
            low = line.lower()
            if "enable old_equal_ff" in low:
                allow_ff_old = True
            elif "disable old_equal_ff" in low:
                allow_ff_old = False
            continue

        # V_KLay offset directive.  Keep the project's historical behavior of
        # applying it to short/relative addresses only, but accept both signs.
        m_off = re.fullmatch(r"([+-])\s*([0-9A-Fa-f]+)", line)
        if m_off:
            value = int(m_off.group(2), 16)
            base = value if m_off.group(1) == "+" else -value
            continue

        if ":" not in line:
            # Header/metadata line.
            continue

        addr_text, rest = line.split(":", 1)
        addr_text = addr_text.strip()
        try:
            addr = int(addr_text, 16)
        except ValueError:
            # A colon in a human-readable header should not kill parsing.
            continue
        if addr < 0x1000 and base:
            addr += base

        rest = rest.strip()
        if not rest:
            raise VKPError(f"Line {line_no}: empty VKP write: {raw}")

        if allow_ff_old:
            # In old_equal_ff mode the complete expression is NEW data. This
            # is critical for MP/FL lines containing quoted strings with spaces.
            try:
                new = parse_bytes(rest, string_encoding=string_encoding)
                old = b"\xFF" * len(new)
            except VKPError as one_col_error:
                # Some historical VKPs still give explicit OLD NEW while the
                # pragma is active. Fall back to two-column parsing.
                cols = _split_old_new_columns(rest)
                if not cols:
                    raise VKPError(f"Line {line_no}: {one_col_error}") from one_col_error
                try:
                    old = parse_bytes(cols[0], string_encoding=string_encoding)
                    new = parse_bytes(cols[1], string_encoding=string_encoding)
                except VKPError as exc:
                    raise VKPError(f"Line {line_no}: {exc}") from exc
        else:
            cols = _split_old_new_columns(rest)
            if not cols:
                raise VKPError(f"Line {line_no}: cannot parse VKP write: {raw}")
            try:
                old = parse_bytes(cols[0], string_encoding=string_encoding)
                new = parse_bytes(cols[1], string_encoding=string_encoding)
            except VKPError as exc:
                raise VKPError(f"Line {line_no}: {exc}") from exc

        if not new:
            raise VKPError(f"Line {line_no}: empty patch write")
        if len(old) != len(new):
            raise VKPError(
                f"Line {line_no}: length mismatch at 0x{addr:08X}: "
                f"old={len(old)}, new={len(new)}"
            )
        writes.append(PatchWrite(addr, old, new, allow_ff_old, line_no, raw))

    if not writes:
        raise VKPError("No patch writes were found in the VKP file")
    return writes

def read_patch(path: Path) -> list[PatchWrite]:
    # Siemens/V_KLay-era patch files are commonly ANSI/Windows-1251 or Latin-1.
    # latin-1 is lossless for byte syntax and comments; retry cp1251 only for
    # nicer error/report text when it decodes cleanly.
    raw = path.read_bytes()
    for enc in ("utf-8-sig", "cp1251", "latin-1"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    else:  # pragma: no cover - latin-1 never fails
        text = raw.decode("latin-1")
    string_encoding = "utf-8" if enc == "utf-8-sig" else enc
    return parse_patch_text(text, string_encoding=string_encoding)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()



def inspect_patch_state(source: Path, patch: Path, *, mismatch_limit: int = 12) -> dict:
    """Inspect whether a VKP is already applied to *source*.

    This is deliberately cheaper than calling analyze_patch twice: it reads
    only the address ranges touched by the VKP and does not hash the complete
    fullflash. States:
      - not_applied: every write currently contains its expected OLD bytes;
      - applied:     every write currently contains its NEW bytes;
      - partial:     all writes are recognizable, but some are OLD and some NEW;
      - conflict:    at least one write contains neither expected state;
      - neutral:     OLD == NEW for every write (rare/no-op patch).
    """
    writes = read_patch(patch)
    size = source.stat().st_size
    old_count = 0
    new_count = 0
    neutral_count = 0
    conflicts: list[dict] = []

    with source.open("rb") as f:
        for w in writes:
            if w.address < 0 or w.address + len(w.new) > size:
                if len(conflicts) < mismatch_limit:
                    conflicts.append({
                        "line_no": w.line_no,
                        "address": w.address,
                        "address_hex": f"0x{w.address:08X}",
                        "reason": "outside_fullflash",
                    })
                continue

            f.seek(w.address)
            current = f.read(len(w.new))
            old_ok = current == w.old
            if w.allow_ff_old and current == b"\xFF" * len(w.old):
                old_ok = True
            new_ok = current == w.new

            if old_ok and new_ok:
                neutral_count += 1
            elif old_ok:
                old_count += 1
            elif new_ok:
                new_count += 1
            elif len(conflicts) < mismatch_limit:
                conflicts.append({
                    "line_no": w.line_no,
                    "address": w.address,
                    "address_hex": f"0x{w.address:08X}",
                    "reason": "bytes_do_not_match_old_or_new",
                    "old": w.old.hex().upper(),
                    "new": w.new.hex().upper(),
                    "current": current.hex().upper(),
                })

    n = len(writes)
    recognized = old_count + new_count + neutral_count
    if conflicts or recognized != n:
        state = "conflict"
    elif old_count == 0 and new_count > 0:
        state = "applied"
    elif new_count == 0 and old_count > 0:
        state = "not_applied"
    elif old_count > 0 and new_count > 0:
        state = "partial"
    else:
        state = "neutral"

    addresses = [w.address for w in writes]
    ends = [w.address + len(w.new) - 1 for w in writes]
    return {
        "state": state,
        "write_count": n,
        "old_count": old_count,
        "new_count": new_count,
        "neutral_count": neutral_count,
        "recognized_count": recognized,
        "conflict_count": max(0, n - recognized),
        "conflicts": conflicts,
        "total_patch_bytes": sum(len(w.new) for w in writes),
        "first_address_hex": f"0x{min(addresses):08X}",
        "last_address_hex": f"0x{max(ends):08X}",
    }


def analyze_patch(source: Path, patch: Path, *, reverse: bool = False, mismatch_limit: int = 50) -> dict:
    writes = read_patch(patch)
    size = source.stat().st_size
    mismatches: list[dict] = []
    verified = 0
    total_bytes = 0

    with source.open("rb") as f:
        for w in writes:
            expected = w.new if reverse else w.old
            replacement = w.old if reverse else w.new
            total_bytes += len(replacement)

            if w.address < 0 or w.address + len(expected) > size:
                if len(mismatches) < mismatch_limit:
                    mismatches.append({
                        "line_no": w.line_no,
                        "address": w.address,
                        "address_hex": f"0x{w.address:08X}",
                        "reason": "outside_fullflash",
                        "length": len(expected),
                        "flash_size": size,
                    })
                continue

            f.seek(w.address)
            current = f.read(len(expected))
            ok = current == expected
            # Preserve the semantics of the original project script: while the
            # pragma is active, an erased (FF) source block is accepted in the
            # forward direction even if an explicit old value was supplied.
            if not reverse and w.allow_ff_old and current == b"\xFF" * len(expected):
                ok = True

            if ok:
                verified += 1
            elif len(mismatches) < mismatch_limit:
                mismatches.append({
                    "line_no": w.line_no,
                    "address": w.address,
                    "address_hex": f"0x{w.address:08X}",
                    "reason": "old_bytes_mismatch" if not reverse else "patched_bytes_mismatch",
                    "expected": expected.hex().upper(),
                    "current": current.hex().upper(),
                    "replacement": replacement.hex().upper(),
                })

    addresses = [w.address for w in writes]
    end_addresses = [w.address + len(w.new) - 1 for w in writes]
    return {
        "ok": not mismatches and verified == len(writes),
        "mode": "revert" if reverse else "apply",
        "source": str(source),
        "patch": str(patch),
        "flash_size": size,
        "write_count": len(writes),
        "verified_count": verified,
        "total_patch_bytes": total_bytes,
        "first_address": min(addresses),
        "first_address_hex": f"0x{min(addresses):08X}",
        "last_address": max(end_addresses),
        "last_address_hex": f"0x{max(end_addresses):08X}",
        "mismatches": mismatches,
        "mismatch_count_visible": len(mismatches),
        "writes_preview": [w.public() for w in writes[:32]],
        "source_sha256": sha256_file(source),
    }


def apply_patch(source: Path, patch: Path, destination: Path, *, reverse: bool = False) -> dict:
    report = analyze_patch(source, patch, reverse=reverse)
    if not report["ok"]:
        raise VKPError(
            f"Patch verification failed: {len(report['mismatches'])} mismatch(es). "
            "No output file was written."
        )

    writes = read_patch(patch)
    destination.parent.mkdir(parents=True, exist_ok=True)

    # Write to a temp file in the destination directory, then atomically replace.
    fd, tmp_name = tempfile.mkstemp(prefix=destination.name + ".", suffix=".tmp", dir=destination.parent)
    os.close(fd)
    tmp = Path(tmp_name)
    try:
        shutil.copyfile(source, tmp)
        with tmp.open("r+b") as f:
            for w in writes:
                replacement = w.old if reverse else w.new
                f.seek(w.address)
                f.write(replacement)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, destination)
    finally:
        if tmp.exists():
            tmp.unlink(missing_ok=True)

    report["destination"] = str(destination)
    report["destination_size"] = destination.stat().st_size
    report["destination_sha256"] = sha256_file(destination)
    return report


def generate_patch_from_diff(original: Path, modified: Path, out_path: Path, *, title: str = "Recovered patch") -> dict:
    """Create a conservative VKP from byte differences between equal-size files.

    Runs are split only where bytes are equal, so the generated patch represents
    exactly the observed difference. It is useful when the original VKP is gone.
    """
    a = original.read_bytes()
    b = modified.read_bytes()
    if len(a) != len(b):
        raise VKPError("Cannot recover a VKP from fullflashes of different sizes")

    runs: list[tuple[int, int]] = []
    start = None
    for i, (x, y) in enumerate(zip(a, b)):
        if x != y and start is None:
            start = i
        elif x == y and start is not None:
            runs.append((start, i))
            start = None
    if start is not None:
        runs.append((start, len(a)))

    if not runs:
        raise VKPError("The two files are identical")

    lines = [
        "; " + title,
        "; Generated by webui/vkp.py from an observed fullflash diff.",
        f"; Original: {original.name}",
        f"; Modified: {modified.name}",
        f"; Original SHA256: {sha256_file(original)}",
        f"; Modified SHA256: {sha256_file(modified)}",
        "; This is an equivalent patch, not a claim that it is byte-for-byte the original VKP text.",
        "",
    ]
    for s, e in runs:
        lines.append(f"{s:08X}: {a[s:e].hex().upper()} {b[s:e].hex().upper()}")

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text("\n".join(lines) + "\n", encoding="ascii")
    return {
        "output": str(out_path),
        "run_count": len(runs),
        "changed_bytes": sum(e - s for s, e in runs),
    }


if __name__ == "__main__":
    import argparse
    import json

    ap = argparse.ArgumentParser(description="Validate/apply/revert Siemens VKP patches")
    ap.add_argument("patch", type=Path)
    ap.add_argument("source", type=Path)
    ap.add_argument("destination", type=Path, nargs="?")
    ap.add_argument("--reverse", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    if args.dry_run:
        result = analyze_patch(args.source, args.patch, reverse=args.reverse)
    else:
        if args.destination is None:
            ap.error("destination is required unless --dry-run is used")
        result = apply_patch(args.source, args.patch, args.destination, reverse=args.reverse)
    print(json.dumps(result, indent=2, ensure_ascii=False))
