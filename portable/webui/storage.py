from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import time
from pathlib import Path


def slugify(value: str, default: str = "phone") -> str:
    value = value.strip().replace(" ", "-")
    value = re.sub(r"[^A-Za-z0-9._()-]+", "-", value).strip("-._")
    return value[:120] or default


def sha256_file(path: Path, chunk: int = 1024 * 1024) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while True:
            data = f.read(chunk)
            if not data:
                break
            h.update(data)
    return h.hexdigest()


class PhoneProfiles:
    def __init__(self, root: Path):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    def _profile_id(self, source: Path, board_model: str = "") -> str:
        model = slugify(board_model or "phone")
        stem = slugify(source.stem, "fullflash")
        # Path+size+mtime makes the id cheap and stable for one imported image.
        sig = hashlib.sha1(f"{source.resolve()}|{source.stat().st_size}|{source.stat().st_mtime_ns}".encode()).hexdigest()[:8]
        return f"{model}-{stem}-{sig}"

    def from_working_path(self, path: Path) -> dict | None:
        path = path.resolve()
        try:
            rel = path.relative_to(self.root.resolve())
        except ValueError:
            return None
        if len(rel.parts) < 2 or rel.parts[-1].lower() != "phone.bin":
            return None
        pdir = self.root / rel.parts[0]
        return self.read_profile(pdir.name)

    def read_profile(self, profile_id: str) -> dict | None:
        pdir = self.root / profile_id
        meta = pdir / "profile.json"
        if not meta.is_file():
            return None
        try:
            obj = json.loads(meta.read_text(encoding="utf-8"))
        except Exception:
            return None
        obj["id"] = profile_id
        obj["dir"] = str(pdir)
        obj["base"] = str(pdir / "base.bin")
        obj["phone"] = str(pdir / "phone.bin")
        obj["mmc_dir"] = str(pdir / "mmc")
        return obj

    def list_profiles(self) -> list[dict]:
        out = []
        for pdir in sorted(self.root.iterdir() if self.root.exists() else []):
            if not pdir.is_dir():
                continue
            meta = self.read_profile(pdir.name)
            if meta:
                out.append(meta)
        return out

    def ensure(self, source: Path, board_name: str, board_model: str = "") -> dict:
        source = source.resolve()
        existing = self.from_working_path(source)
        if existing:
            return existing

        pid = self._profile_id(source, board_model or Path(board_name).stem)
        pdir = self.root / pid
        pdir.mkdir(parents=True, exist_ok=True)
        base = pdir / "base.bin"
        phone = pdir / "phone.bin"
        mmc = pdir / "mmc"
        mmc.mkdir(parents=True, exist_ok=True)

        if not base.exists():
            tmp = pdir / ".base.bin.tmp"
            shutil.copy2(source, tmp)
            os.replace(tmp, base)
        if not phone.exists():
            tmp = pdir / ".phone.bin.tmp"
            shutil.copy2(base, tmp)
            os.replace(tmp, phone)

        meta = {
            "id": pid,
            "name": f"{board_model or Path(board_name).stem} / {source.name}",
            "board": board_name,
            "board_model": board_model,
            "source": str(source),
            "source_name": source.name,
            "size": source.stat().st_size,
            "created_at": time.time(),
            "persistent": True,
        }
        (pdir / "profile.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
        return self.read_profile(pid) or meta

    def reset(self, profile_id: str) -> dict:
        p = self.read_profile(profile_id)
        if not p:
            raise FileNotFoundError(f"Profile not found: {profile_id}")
        base = Path(p["base"])
        phone = Path(p["phone"])
        if not base.is_file():
            raise FileNotFoundError("Profile base.bin is missing")
        tmp = phone.with_name(".phone.bin.resetting")
        shutil.copy2(base, tmp)
        os.replace(tmp, phone)
        return self.read_profile(profile_id) or p

    def backup(self, profile_id: str, label: str = "manual") -> Path:
        p = self.read_profile(profile_id)
        if not p:
            raise FileNotFoundError(f"Profile not found: {profile_id}")
        phone = Path(p["phone"])
        bdir = Path(p["dir"]) / "backups"
        bdir.mkdir(exist_ok=True)
        stamp = time.strftime("%Y%m%d-%H%M%S")
        dst = bdir / f"phone_{stamp}_{slugify(label, 'backup')}.bin"
        shutil.copy2(phone, dst)
        return dst


def safe_volume_path(base: Path, rel: str = "") -> Path:
    base = base.resolve()
    rel = rel.replace("\\", "/").lstrip("/")
    target = (base / rel).resolve()
    if target != base and base not in target.parents:
        raise ValueError("Path escapes storage volume")
    return target


def list_dir(base: Path, rel: str = "") -> list[dict]:
    path = safe_volume_path(base, rel)
    if not path.exists():
        raise FileNotFoundError(path)
    if not path.is_dir():
        raise NotADirectoryError(path)
    out = []
    for p in path.iterdir():
        try:
            st = p.stat()
        except OSError:
            continue
        out.append({
            "name": p.name,
            "type": "dir" if p.is_dir() else "file",
            "size": 0 if p.is_dir() else st.st_size,
            "modified": st.st_mtime,
        })
    out.sort(key=lambda x: (x["type"] != "dir", x["name"].lower()))
    return out
