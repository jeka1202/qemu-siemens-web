from __future__ import annotations

import email.message
import html
import json
import os
import re
import time
import urllib.parse
import urllib.request
import zipfile
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

BASE = "https://patches.kibab.com"
PATCHES_BASE = BASE + "/patches"
PHONE_LIST_URL = PATCHES_BASE + "/phonelist.php5"
DETAIL_URL = PATCHES_BASE + "/details.php5?id={id}"
DOWNLOAD_URL = PATCHES_BASE + "/dn.php5?id={id}"

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/151 Safari/537.36 "
    "SGold-QEMU-Patch-Repository/1.0"
)

# The online phone list is fetched dynamically. These entries only let the
# common SG/NSG targets resolve even when the model-index page is temporarily
# unavailable. Catalog pages themselves still require either network or cache.
FALLBACK_PHONE_INDEX = [
    ("CX70", "50", "11", "21"), ("CX70", "56", "11", "41"),
    ("S65", "43", "4", "6"), ("S65", "50", "4", "8"),
    ("S65", "53", "4", "32"), ("S65", "58", "4", "44"),
    ("CX65", "25", "2", "9"), ("CX65", "43", "2", "10"),
    ("CX65", "47", "2", "11"), ("CX65", "50", "2", "12"),
    ("C65", "50", "1", "19"), ("C65", "56", "1", "69"),
    ("M65", "50", "3", "4"), ("M65", "58", "3", "45"),
    ("EL71", "31", "35", "82"), ("EL71", "36", "35", "85"),
    ("EL71", "38", "35", "86"), ("EL71", "41", "35", "93"),
    ("EL71", "45", "35", "97"),
    ("E71", "41", "42", "95"), ("E71", "42", "42", "94"),
    ("E71", "45", "42", "98"),
    ("S75", "20", "25", "51"), ("S75", "22", "25", "52"),
    ("S75", "24", "25", "54"), ("S75", "26", "25", "57"),
    ("S75", "31", "25", "60"), ("S75", "32", "25", "62"),
    ("S75", "35", "25", "68"), ("S75", "40", "25", "72"),
    ("S75", "42", "25", "78"), ("S75", "47", "25", "84"),
    ("S75", "52", "25", "106"), ("S75", "53", "25", "120"),
    ("C81", "51", "43", "100"), ("C81", "43", "43", "101"),
    ("C81", "38", "43", "103"),
]


def _phone_entry(model: str, sw: str, model_id: str, sw_id: str) -> dict[str, str]:
    label = f"{model}v{sw}"
    return {
        "model": model,
        "sw": sw,
        "label": label,
        "model_id": str(model_id),
        "sw_id": str(sw_id),
        "official_url": (
            f"{PATCHES_BASE}/index.php5?ph_model={urllib.parse.quote(str(model_id))}"
            f"&ph_sw={urllib.parse.quote(str(sw_id))}&action=disp_patches"
        ),
    }


def _decode_body(data: bytes, content_type: str = "") -> str:
    m = re.search(r"charset\s*=\s*['\"]?([\w.-]+)", content_type or "", re.I)
    encodings = []
    if m:
        encodings.append(m.group(1))
    encodings += ["utf-8", "cp1251", "windows-1251", "latin-1"]
    seen = set()
    for enc in encodings:
        key = enc.lower()
        if key in seen:
            continue
        seen.add(key)
        try:
            return data.decode(enc)
        except (UnicodeDecodeError, LookupError):
            pass
    return data.decode("latin-1", errors="replace")


def http_get(url: str, *, timeout: float = 20.0, max_bytes: int = 16 * 1024 * 1024) -> tuple[bytes, Any, str]:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "text/html,application/xhtml+xml,application/octet-stream,*/*;q=0.8",
            "Accept-Language": "ru,en;q=0.7",
            "Accept-Encoding": "identity",
            "Connection": "close",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        length = resp.headers.get("Content-Length")
        if length and int(length) > max_bytes:
            raise ValueError(f"Remote response is too large: {length} bytes")
        data = resp.read(max_bytes + 1)
        if len(data) > max_bytes:
            raise ValueError(f"Remote response exceeded {max_bytes} bytes")
        return data, resp.headers, resp.geturl()


class _LinkParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.links: list[dict[str, str]] = []
        self._href: str | None = None
        self._text: list[str] = []

    def handle_starttag(self, tag: str, attrs):
        if tag.lower() == "a":
            d = dict(attrs)
            self._href = d.get("href")
            self._text = []

    def handle_data(self, data: str):
        if self._href is not None:
            t = " ".join(data.split())
            if t:
                self._text.append(t)

    def handle_endtag(self, tag: str):
        if tag.lower() == "a" and self._href is not None:
            self.links.append({"href": self._href, "text": " ".join(self._text).strip()})
            self._href = None
            self._text = []


class _TableParser(HTMLParser):
    """Small legacy-HTML table parser; enough for Kibab's row-oriented pages."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.rows: list[list[dict[str, Any]]] = []
        self._row: list[dict[str, Any]] | None = None
        self._cell: dict[str, Any] | None = None
        self._link: dict[str, Any] | None = None
        self._skip_depth = 0

    def handle_starttag(self, tag: str, attrs):
        tag = tag.lower()
        if tag in {"script", "style"}:
            self._skip_depth += 1
            return
        if self._skip_depth:
            return
        if tag == "tr":
            self._row = []
        elif tag in {"td", "th"} and self._row is not None:
            self._cell = {"text_parts": [], "links": [], "images": []}
        elif tag == "a" and self._cell is not None:
            d = dict(attrs)
            self._link = {"href": d.get("href", ""), "text_parts": []}
        elif tag == "img" and self._cell is not None:
            d = dict(attrs)
            if d.get("src"):
                self._cell["images"].append(d.get("src"))

    def handle_data(self, data: str):
        if self._skip_depth:
            return
        t = " ".join(data.split())
        if not t:
            return
        if self._cell is not None:
            self._cell["text_parts"].append(t)
        if self._link is not None:
            self._link["text_parts"].append(t)

    def handle_endtag(self, tag: str):
        tag = tag.lower()
        if tag in {"script", "style"} and self._skip_depth:
            self._skip_depth -= 1
            return
        if self._skip_depth:
            return
        if tag == "a" and self._link is not None:
            self._link["text"] = " ".join(self._link.pop("text_parts", [])).strip()
            if self._cell is not None:
                self._cell["links"].append(self._link)
            self._link = None
        elif tag in {"td", "th"} and self._cell is not None and self._row is not None:
            self._cell["text"] = " ".join(self._cell.pop("text_parts", [])).strip()
            self._row.append(self._cell)
            self._cell = None
        elif tag == "tr" and self._row is not None:
            if self._row:
                self.rows.append(self._row)
            self._row = None
            self._cell = None
            self._link = None


def _plain_text(source: str) -> str:
    # Preserve useful block boundaries before removing tags.
    s = re.sub(r"(?is)<(script|style)\b.*?</\1>", " ", source)
    s = re.sub(r"(?i)<br\s*/?>", "\n", s)
    s = re.sub(r"(?i)</(?:p|div|tr|td|table|h[1-6]|li)\s*>", "\n", s)
    s = re.sub(r"(?s)<[^>]+>", " ", s)
    s = html.unescape(s).replace("\xa0", " ")
    lines = [" ".join(line.split()) for line in s.splitlines()]
    return "\n".join(line for line in lines if line)


def _json_read(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None


def _json_write_atomic(path: Path, obj: Any):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)


def _cache_get(path: Path, ttl: float, fetcher, *, force: bool = False):
    cached = _json_read(path)
    if cached and not force:
        age = time.time() - float(cached.get("cached_at", 0))
        if age <= ttl:
            cached["cache_stale"] = False
            return cached
    try:
        value = fetcher()
        value["cached_at"] = time.time()
        value["cache_stale"] = False
        _json_write_atomic(path, value)
        return value
    except Exception:
        if cached:
            cached["cache_stale"] = True
            return cached
        raise


def parse_phone_index(source: str) -> list[dict[str, str]]:
    p = _LinkParser()
    p.feed(source)
    out: list[dict[str, str]] = []
    seen = set()
    for link in p.links:
        href = html.unescape(link.get("href", ""))
        q = urllib.parse.parse_qs(urllib.parse.urlparse(href).query)
        if "ph_model" not in q or "ph_sw" not in q:
            continue
        text = link.get("text", "")
        m = re.search(r"(?:Патчи\s+для\s+)?([A-Za-z0-9]+)v([0-9]+)", text, re.I)
        if not m:
            continue
        model, sw = m.group(1).upper(), m.group(2)
        key = (model, sw)
        if key in seen:
            continue
        seen.add(key)
        out.append(_phone_entry(model, sw, q["ph_model"][0], q["ph_sw"][0]))
    return out


def get_phone_index(cache_dir: Path, *, force: bool = False) -> dict[str, Any]:
    cache_file = cache_dir / "phones.json"

    def fetch():
        data, headers, final_url = http_get(PHONE_LIST_URL)
        source = _decode_body(data, headers.get("Content-Type", ""))
        entries = parse_phone_index(source)
        if not entries:
            raise ValueError("Kibab phone list parser returned no models")
        return {"entries": entries, "source_url": final_url, "source": "online"}

    try:
        result = _cache_get(cache_file, 24 * 3600, fetch, force=force)
    except Exception as exc:
        entries = [_phone_entry(*x) for x in FALLBACK_PHONE_INDEX]
        return {
            "entries": entries,
            "source_url": PHONE_LIST_URL,
            "source": "fallback",
            "cache_stale": True,
            "warning": f"Не удалось обновить список моделей Kibab: {exc}",
        }

    # Merge in fallback entries only when the dynamic page happens to omit one.
    merged = {(e["model"], e["sw"]): e for e in result.get("entries", [])}
    for x in FALLBACK_PHONE_INDEX:
        e = _phone_entry(*x)
        merged.setdefault((e["model"], e["sw"]), e)
    result["entries"] = sorted(merged.values(), key=lambda e: (e["model"], int(e["sw"])))
    return result


def detect_target(source_name: str, board_name: str | None, entries: list[dict[str, str]], *, model_override: str = "", sw_override: str = "") -> dict[str, Any]:
    models = sorted({e["model"] for e in entries})

    model = model_override.strip().upper()
    if not model:
        upper_name = Path(source_name).stem.upper()
        # Prefer the longest name so EL71 wins over E71.
        for candidate in sorted(models, key=len, reverse=True):
            if candidate in upper_name:
                model = candidate
                break
    if not model and board_name:
        stem = Path(board_name).stem.upper()
        stem = re.sub(r"^(?:BENQ-)?SIEMENS-", "", stem)
        for candidate in sorted(models, key=len, reverse=True):
            if candidate == stem or candidate in stem:
                model = candidate
                break

    sw = sw_override.strip().lstrip("vV")
    stem = Path(source_name).stem
    if not sw:
        # Model-adjacent forms: EL71v41lg91, CX70_FW56, S65-SW58.
        if model:
            m = re.search(re.escape(model) + r"[^0-9]{0,8}(?:FW|SW|V)?[^0-9]{0,4}(\d{1,4})", stem, re.I)
            if m:
                sw = m.group(1)
        if not sw:
            m = re.search(r"(?:FW|SW|V)[ _.-]?(\d{1,4})(?!\d)", stem, re.I)
            if m:
                sw = m.group(1)

    choices = [e for e in entries if not model or e["model"] == model]
    exact = next((e for e in choices if e["sw"] == sw), None) if sw else None
    versions = sorted({e["sw"] for e in choices}, key=lambda x: int(x)) if model else []

    return {
        "model": model,
        "sw": sw,
        "label": f"{model}v{sw}" if model and sw else (model or ""),
        "resolved": bool(exact),
        "entry": exact,
        "available_models": models,
        "available_versions": versions,
        "detected_from": "override" if (model_override or sw_override) else "auto",
    }


def _extract_categories(source: str) -> list[dict[str, str]]:
    # Legacy HTML puts label text immediately after each pt[] checkbox.
    # Iterate only over the INPUT tag itself; consuming an arbitrary tail in
    # the regex would skip following checkboxes on compact legacy markup.
    out = []
    seen = set()
    input_re = re.compile(r"(?is)<input\b([^>]*)>")
    matches = list(input_re.finditer(source))
    for i, m in enumerate(matches):
        attrs = m.group(1)
        nm = re.search(r"\bname\s*=\s*['\"]?pt\[\]['\"]?", attrs, re.I)
        if not nm:
            continue
        vm = re.search(r"\bvalue\s*=\s*['\"]?([^'\"\s>]+)", attrs, re.I)
        if not vm:
            continue
        value = html.unescape(vm.group(1))
        next_start = matches[i + 1].start() if i + 1 < len(matches) else min(len(source), m.end() + 300)
        tail = source[m.end():next_start]
        tail = re.split(r"(?is)<(?:br|div|tr|td|p|label|table)\b", tail, maxsplit=1)[0]
        name = " ".join(html.unescape(re.sub(r"(?s)<[^>]+>", " ", tail)).split())
        if not name:
            continue
        key = (value, name)
        if key in seen:
            continue
        seen.add(key)
        out.append({"value": value, "name": name})
    return out

def _html_fragment_text(fragment: str) -> str:
    fragment = re.sub(r"(?is)<(script|style)\b.*?</\1>", " ", fragment)
    fragment = re.sub(r"(?i)<br\s*/?>", " ", fragment)
    fragment = re.sub(r"(?s)<[^>]+>", " ", fragment)
    return " ".join(html.unescape(fragment).replace("\xa0", " ").split())


def _parse_patch_catalog_legacy(source: str) -> list[dict[str, str]]:
    """Fallback for Kibab's old nested/malformed table HTML.

    A real catalog row contains both a details.php5?id=N link and a
    dn.php5?id=N download link. The 'last 5 patches' links in the page header
    contain only the details link, which naturally filters them out.
    """
    patches: list[dict[str, str]] = []
    seen: set[str] = set()
    detail_re = re.compile(
        r'''(?is)<a\b[^>]*href\s*=\s*["']?([^"' >]*details\.php5\?id=(\d+)[^"' >]*)["']?[^>]*>(.*?)</a\s*>'''
    )

    for m in detail_re.finditer(source):
        patch_id = m.group(2)
        if patch_id in seen:
            continue

        row_start = source.rfind("<tr", 0, m.start())
        if row_start < 0:
            row_start = max(0, m.start() - 1500)
        row_end = source.find("</tr", m.end())
        if row_end < 0 or row_end - row_start > 12000:
            row_end = min(len(source), m.end() + 6000)
        else:
            row_end += 5
        row_html = source[row_start:row_end]

        if not re.search(
            r"dn\.php5\?id=" + re.escape(patch_id) + r"(?:[^0-9]|$)",
            html.unescape(row_html),
            re.I,
        ):
            continue

        title = _html_fragment_text(m.group(3)) or f"Patch {patch_id}"
        row_text = _html_fragment_text(row_html)
        dates = re.findall(r"\b\d{2}\.\d{2}\.\d{4}\b", row_text)

        credits = ""
        cells = re.findall(r"(?is)<td\b[^>]*>(.*?)</td\s*>", row_html)
        cell_texts = [_html_fragment_text(c) for c in cells]
        for i, cell in enumerate(cell_texts):
            if title and (title in cell or (cell and cell in title)) and i + 1 < len(cell_texts):
                cand = cell_texts[i + 1]
                if cand and not re.fullmatch(r"\d{2}\.\d{2}\.\d{4}", cand):
                    credits = cand
                break

        seen.add(patch_id)
        patches.append({
            "id": patch_id,
            "title": title.strip(),
            "credits": credits.strip(),
            "added": dates[0] if dates else "",
            "updated": dates[1] if len(dates) > 1 else (dates[0] if dates else ""),
            "official_url": DETAIL_URL.format(id=patch_id),
            "download_url": DOWNLOAD_URL.format(id=patch_id),
        })

    return patches


def parse_patch_catalog(source: str) -> dict[str, Any]:
    p = _TableParser()
    p.feed(source)
    patches = []
    seen = set()
    for row in p.rows:
        if len(row) < 2:
            continue
        first = row[0].get("text", "").strip()
        if not re.fullmatch(r"\d+", first):
            continue
        patch_id = first
        detail_link = None
        for cell in row:
            for link in cell.get("links", []):
                if re.search(r"details\.php5\?id=" + re.escape(patch_id) + r"(?:\D|$)", html.unescape(link.get("href", ""))):
                    detail_link = link
                    break
            if detail_link:
                break
        if not detail_link or patch_id in seen:
            continue
        seen.add(patch_id)
        title = detail_link.get("text") or row[1].get("text", "") or f"Patch {patch_id}"
        credits = row[2].get("text", "") if len(row) > 2 else ""
        added = row[3].get("text", "") if len(row) > 3 else ""
        updated = row[4].get("text", "") if len(row) > 4 else ""
        patches.append({
            "id": patch_id,
            "title": title.strip(),
            "credits": credits.strip(),
            "added": added.strip(),
            "updated": updated.strip(),
            "official_url": DETAIL_URL.format(id=patch_id),
            "download_url": DOWNLOAD_URL.format(id=patch_id),
        })

    text = _plain_text(source)
    mm = re.search(r"Модель\s+телефона:\s*([A-Za-z0-9]+v\d+)", text, re.I)
    count = None
    cm = re.search(r"Найдено\s+патчей:\s*(\d+)", text, re.I)
    if cm:
        count = int(cm.group(1))

    # Current Kibab pages use legacy nested HTML. If HTMLParser loses all or
    # part of the inner rows, merge results from the invariant
    # details.php5?id=N + dn.php5?id=N relation.
    if not patches or (count is not None and len(patches) < count):
        legacy = _parse_patch_catalog_legacy(source)
        by_id = {p["id"]: p for p in patches}
        for item in legacy:
            by_id.setdefault(item["id"], item)
        patches = list(by_id.values())
    return {
        "patches": patches,
        "categories": _extract_categories(source),
        "phone_label": mm.group(1) if mm else "",
        "reported_count": count,
    }

def get_catalog(cache_dir: Path, entry: dict[str, str], *, category: str = "", force: bool = False) -> dict[str, Any]:
    model_id, sw_id = entry["model_id"], entry["sw_id"]
    category = str(category or "").strip()
    key = f"catalog_{model_id}_{sw_id}" + (f"_pt_{re.sub(r'[^A-Za-z0-9_.-]+', '_', category)}" if category else "") + ".json"
    cache_file = cache_dir / key

    params: list[tuple[str, str]] = [
        ("ph_model", model_id), ("ph_sw", sw_id), ("action", "disp_patches"),
    ]
    if category:
        params.append(("pt[]", category))
    url = PATCHES_BASE + "/index.php5?" + urllib.parse.urlencode(params)

    def fetch():
        data, headers, final_url = http_get(url)
        source = _decode_body(data, headers.get("Content-Type", ""))
        result = parse_patch_catalog(source)
        if not result["patches"] and result.get("reported_count") not in (0, None):
            raise ValueError("Kibab catalog parser found no patch rows")
        result.update({"source_url": final_url, "source": "online"})
        return result

    result = _cache_get(cache_file, 15 * 60, fetch, force=force)
    result["entry"] = entry
    return result


def _field_value_from_plain(lines: list[str], label: str) -> str:
    """Extract one metadata value from Kibab's plain-text sequence."""
    known = {
        "ID", "Название", "Версия", "Модель", "Тип", "Автор", "Портер",
        "Респект", "Конфликты", "Зависимости", "Доп.файл", "Скриншот",
    }
    target = label.rstrip(":").strip()
    rx = re.compile(r"^" + re.escape(target) + r"\s*:?\s*(.*)$", re.I)
    for i, raw in enumerate(lines):
        m = rx.match(raw.strip())
        if not m:
            continue
        inline = m.group(1).strip()
        if inline:
            return inline
        if i + 1 >= len(lines):
            return ""
        nxt = lines[i + 1].strip()
        if nxt.rstrip(":").strip() in known:
            return ""
        if re.match(r"^(?:Количество\s+скачиваний|Добавлен\s+в\s+базу)\b", nxt, re.I):
            return ""
        return nxt
    return ""


def _detail_images(source: str) -> list[str]:
    """Return content screenshots/images, excluding Kibab site chrome."""
    found: list[str] = []
    seen: set[str] = set()
    img_re = re.compile(r"(?is)<img\b[^>]*\bsrc\s*=\s*[\"']?([^\"' >]+)")
    for m in img_re.finditer(source):
        src = html.unescape(m.group(1)).strip()
        if not src:
            continue
        absolute = urllib.parse.urljoin(BASE + "/", src)
        low = absolute.lower()
        if any(x in low for x in (
            "/img/kibab_logo", "/img/stickers/", "/img/down.",
            "/img/rss", "/img/spacer", "/img/blank", "/img/logo",
        )):
            continue
        if "/img/screenshots/" not in low and "/img/" in low:
            continue
        if absolute not in seen:
            seen.add(absolute)
            found.append(absolute)
    return found



def _field_value_from_html_pairs(source: str, label: str) -> str:
    """Read a legacy two-column metadata row without relying on table nesting.

    This preserves multi-item cells such as Conflicts/Dependencies.
    """
    target = label.rstrip(":").strip().casefold()
    pair_re = re.compile(
        r"(?is)<t[dh]\b[^>]*>(.*?)</t[dh]\s*>\s*<t[dh]\b[^>]*>(.*?)</t[dh]\s*>"
    )
    for m in pair_re.finditer(source):
        key = _html_fragment_text(m.group(1)).rstrip(":").strip().casefold()
        if key != target:
            continue
        # Keep each BR-separated item readable in the WebUI.
        value_html = re.sub(r"(?i)<br\s*/?>", "\n", m.group(2))
        value_html = re.sub(r"(?i)</(?:div|p|li)\s*>", "\n", value_html)
        value_html = re.sub(r"(?s)<[^>]+>", " ", value_html)
        value = html.unescape(value_html).replace("\xa0", " ")
        lines = [" ".join(x.split()) for x in value.splitlines()]
        return "\n".join(x for x in lines if x).strip()
    return ""

def parse_patch_detail(source: str, patch_id: str) -> dict[str, Any]:
    p = _TableParser()
    p.feed(source)
    fields: dict[str, str] = {}
    links: list[dict[str, str]] = []
    wanted = {"ID", "Название", "Версия", "Модель", "Тип", "Автор", "Портер", "Респект", "Конфликты", "Зависимости", "Доп.файл"}

    for row in p.rows:
        for c in row:
            links.extend(c.get("links", []))
        if len(row) == 2:
            key = row[0].get("text", "").strip().rstrip(":")
            val = row[1].get("text", "").strip()
            if key in wanted and val:
                fields[key] = val

    # Direct TD-pair parsing is independent of malformed outer table nesting
    # and preserves multi-line Conflicts/Dependencies cells.
    for key in wanted:
        val = _field_value_from_html_pairs(source, key)
        if val:
            fields[key] = val

    plain = _plain_text(source)
    lines = [x.strip() for x in plain.splitlines() if x.strip()]
    for key in wanted:
        if fields.get(key):
            continue
        val = _field_value_from_plain(lines, key)
        if val:
            fields[key] = val

    download_url = DOWNLOAD_URL.format(id=patch_id)
    for link in links:
        href = html.unescape(link.get("href", ""))
        if re.search(r"/patches/dn\.php5\?id=" + re.escape(str(patch_id)) + r"(?:\D|$)", href):
            download_url = urllib.parse.urljoin(BASE, href)
            break
    dm = re.search(r"(?is)href\s*=\s*[\"']?([^\"' >]*dn\.php5\?id=" + re.escape(str(patch_id)) + r"(?:&[^\"' >]*)?)", source)
    if dm:
        download_url = urllib.parse.urljoin(BASE, html.unescape(dm.group(1)))

    end_idx = len(lines)
    for i, line in enumerate(lines):
        if re.match(r"^Количество\s+скачиваний\s*:", line, re.I):
            end_idx = i
            break

    # Prefer the explicit Screenshot field because on Kibab free-form
    # description text follows it. If there is no screenshot field, start
    # after Dependencies/Conflicts/Extra-file and their value.
    start_idx = -1
    screenshot_idx = next((i for i, line in enumerate(lines[:end_idx])
                           if line.rstrip(":").strip() == "Скриншот"), -1)
    if screenshot_idx >= 0:
        start_idx = screenshot_idx + 1
    else:
        last_field = -1
        last_key = ""
        for i, line in enumerate(lines[:end_idx]):
            key = line.rstrip(":").strip()
            if key in {"Зависимости", "Конфликты", "Доп.файл"}:
                last_field, last_key = i, key
        if last_field >= 0:
            start_idx = last_field + 1
            val = fields.get(last_key, "")
            if val and start_idx < end_idx and lines[start_idx].strip() == val.strip():
                start_idx += 1

    desc_lines = lines[start_idx:end_idx] if 0 <= start_idx < end_idx else []
    cleaned: list[str] = []
    for line in desc_lines:
        key = line.rstrip(":").strip()
        if key in wanted | {"Скриншот"}:
            continue
        if re.match(r"^(?:Добавить\s+для\s+загрузки|Скачать|Вернуться)$", line, re.I):
            continue
        cleaned.append(line)
    desc = "\n".join(cleaned).strip()[:8000]

    if not desc:
        before_count = re.split(r"Количество\s+скачиваний\s*:", plain, maxsplit=1, flags=re.I)[0]
        pos = max(before_count.rfind("Зависимости:"), before_count.rfind("Конфликты:"), before_count.rfind("Скриншот:"))
        if pos >= 0:
            desc = before_count[pos:].split("\n", 1)[-1].strip()[:8000]

    added = ""
    am = re.search(r"Добавлен\s+в\s+базу\s+(\d{2}\.\d{2}\.\d{4})", plain, re.I)
    if am:
        added = am.group(1)
    updated = ""
    um = re.search(r"Обновл[её]н\s+(\d{2}\.\d{2}\.\d{4})(?:\s+(\d{2}:\d{2}))?", plain, re.I)
    if um:
        updated = um.group(1) + ((" " + um.group(2)) if um.group(2) else "")

    model_label = fields.get("Модель", "")
    title = fields.get("Название", "") or f"Patch {patch_id}"
    return {
        "id": str(patch_id),
        "title": title,
        "version": fields.get("Версия", ""),
        "model": model_label,
        "type": fields.get("Тип", ""),
        "author": fields.get("Автор", ""),
        "porter": fields.get("Портер", ""),
        "respect": fields.get("Респект", ""),
        "conflicts": fields.get("Конфликты", ""),
        "dependencies": fields.get("Зависимости", ""),
        "extra_file": fields.get("Доп.файл", ""),
        "description": desc,
        "images": _detail_images(source),
        "added": added,
        "updated": updated,
        "official_url": DETAIL_URL.format(id=patch_id),
        "download_url": download_url,
    }

def get_detail(cache_dir: Path, patch_id: str, *, force: bool = False) -> dict[str, Any]:
    patch_id = str(patch_id)
    if not re.fullmatch(r"\d+", patch_id):
        raise ValueError("Invalid Kibab patch ID")
    cache_file = cache_dir / f"detail_v2_{patch_id}.json"

    def fetch():
        url = DETAIL_URL.format(id=patch_id)
        data, headers, final_url = http_get(url)
        source = _decode_body(data, headers.get("Content-Type", ""))
        result = parse_patch_detail(source, patch_id)
        result.update({"source_url": final_url, "source": "online"})
        return result

    return _cache_get(cache_file, 6 * 3600, fetch, force=force)


def local_meta_path(repo_dir: Path, patch_id: str) -> Path:
    return repo_dir / "patches" / f"{patch_id}.json"


def get_local_patch(repo_dir: Path, patch_id: str) -> tuple[Path | None, dict[str, Any] | None]:
    meta = _json_read(local_meta_path(repo_dir, str(patch_id)))
    if meta:
        p = Path(meta.get("path", ""))
        if not p.is_absolute():
            p = (repo_dir / p).resolve()
        if p.is_file():
            return p, meta
    # Recovery if metadata was lost.
    for p in (repo_dir / "patches").glob(f"Kibab_{patch_id}_*.vkp"):
        if p.is_file():
            return p.resolve(), meta
    return None, meta


def _content_disposition_filename(headers) -> str:
    cd = headers.get("Content-Disposition", "") if headers else ""
    if not cd:
        return ""
    try:
        msg = email.message.Message()
        msg["content-disposition"] = cd
        fn = msg.get_filename()
        return fn or ""
    except Exception:
        m = re.search(r"filename\*?=(?:UTF-8''|)[\"']?([^\"';]+)", cd, re.I)
        return urllib.parse.unquote(m.group(1)) if m else ""


def _safe_title_filename(text: str, max_len: int = 90) -> str:
    text = html.unescape(text or "patch")
    text = re.sub(r"[<>:\"/\\|?*\x00-\x1f]+", "_", text)
    text = re.sub(r"\s+", " ", text).strip(" ._")
    return (text[:max_len] or "patch").strip(" ._")


def download_patch(repo_dir: Path, cache_dir: Path, patch_id: str, *, title_hint: str = "", force: bool = False) -> dict[str, Any]:
    patch_id = str(patch_id)
    if not re.fullmatch(r"\d+", patch_id):
        raise ValueError("Invalid Kibab patch ID")
    patch_dir = repo_dir / "patches"
    patch_dir.mkdir(parents=True, exist_ok=True)

    existing, meta = get_local_patch(repo_dir, patch_id)
    if existing is not None and not force:
        return {"path": existing, "meta": meta or {}, "downloaded": False}

    detail = get_detail(cache_dir, patch_id)
    # Kibab has a stable direct download endpoint. Do not depend on parsing a
    # download link from legacy/malformed detail-page HTML.
    # https://patches.kibab.com/patches/dn.php5?id=<patch_id>
    url = DOWNLOAD_URL.format(id=patch_id)
    data, headers, final_url = http_get(url, max_bytes=12 * 1024 * 1024)
    ctype = (headers.get("Content-Type", "") or "").lower()

    title = detail.get("title") or title_hint or f"Patch {patch_id}"
    supplied_name = _content_disposition_filename(headers)
    payload = data
    remote_name = supplied_name

    if data.startswith(b"PK\x03\x04"):
        # Some legacy downloads may be wrapped. Extract the first VKP safely.
        import io
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            names = [n for n in z.namelist() if not n.endswith("/") and n.lower().endswith(".vkp")]
            if not names:
                raise ValueError("Kibab download is a ZIP but contains no .vkp")
            name = names[0]
            info = z.getinfo(name)
            if info.file_size > 8 * 1024 * 1024:
                raise ValueError("VKP inside ZIP is unexpectedly large")
            payload = z.read(name)
            remote_name = Path(name).name
    elif "text/html" in ctype or data.lstrip().lower().startswith((b"<!doctype html", b"<html")):
        text = _decode_body(data, headers.get("Content-Type", ""))
        raise ValueError("Kibab returned HTML instead of a VKP file: " + " ".join(_plain_text(text)[:300].split()))

    display = _safe_title_filename(title)
    dst = patch_dir / f"Kibab_{patch_id}_{display}.vkp"
    # Keep one file per remote ID.
    for old in patch_dir.glob(f"Kibab_{patch_id}_*.vkp"):
        if old.resolve() != dst.resolve():
            old.unlink(missing_ok=True)
    tmp = dst.with_suffix(".vkp.downloading")
    tmp.write_bytes(payload)
    os.replace(tmp, dst)

    meta = {
        "id": patch_id,
        "title": title,
        "model": detail.get("model", ""),
        "type": detail.get("type", ""),
        "official_url": detail.get("official_url", DETAIL_URL.format(id=patch_id)),
        "download_url": final_url,
        "remote_filename": remote_name,
        "path": str(Path("patches") / dst.name),
        "downloaded_at": time.time(),
        "size": dst.stat().st_size,
    }
    _json_write_atomic(local_meta_path(repo_dir, patch_id), meta)
    return {"path": dst.resolve(), "meta": meta, "downloaded": True}
