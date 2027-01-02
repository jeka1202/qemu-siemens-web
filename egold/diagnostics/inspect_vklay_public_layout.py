#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Read-only package metadata check for C55 public V_KLay layout definitions.
Never executes the legacy installer or loader; no flash image is accessed.
"""
import collections, pathlib, re, subprocess, tempfile, urllib.request, zipfile, sys
URLS={
    "2.7.2":"https://git.siepatch.dev/siepatch/soft/media/branch/main/catalog/service/v-klay/files/v_klay_setup_v272.zip",
    "3.3":"https://git.siepatch.dev/siepatch/soft/media/branch/main/catalog/service/v-klay/files/v_klay_setup.zip",
}
def examine(version,url,root):
    inp=root/"package.zip"
    subprocess.run(["curl","-fLsS","--max-time","70","--max-filesize","8000000","-o",str(inp),url],check=True,stdout=subprocess.DEVNULL)
    with zipfile.ZipFile(inp) as z:
        entries=[i for i in z.infolist() if not i.is_dir() and i.file_size<=12_000_000]
        candidates=[i for i in entries if "c55" in i.filename.lower()]
        print(f"Package={version} ZIP entries={len(entries)} named_C55={len(candidates)}")
        installers=[i for i in entries if i.filename.lower().endswith(".exe")]
        if len(installers)!=1:
            return
        tmp=root/"installer.exe"
        tmp.write_bytes(z.read(installers[0]))
    for command in (["innoextract","--list",str(tmp)],["7z","l","-slt",str(tmp)]):
        p=subprocess.run(command,capture_output=True,text=True,encoding="utf-8",errors="replace",timeout=30)
        if p.returncode:continue
        lines=p.stdout.splitlines()
        names=[x for x in lines if re.search(r"c55.{0,90}\.(vkd|ini|cfg|txt|xml|vkl|map)\b",x,re.I)]
        suffixes=collections.Counter(re.search(r"\.(vkd|ini|cfg|txt|xml|vkl|map)\b",x,re.I)[1].lower() for x in names)
        print(f"Package={version} listing={command[0]} C55_layout_candidates={len(names)} types={dict(suffixes)}")
        # Only public filenames are listed; never run or inspect executable code.
        for line in names[:10]:
            m=re.search(r"[^\"\\/ ]*c55[^\"\\/ ]*\.(vkd|ini|cfg|txt|xml|vkl|map)\b",line,re.I)
            if m: print("Public layout filename:",m[0])
        break
    else:print(f"Package={version} recognized installer listing unavailable")
def main():
    for version,url in URLS.items():
        try:
            with tempfile.TemporaryDirectory() as td:examine(version,url,pathlib.Path(td))
        except (OSError,zipfile.BadZipFile,subprocess.SubprocessError) as e:
            print(f"Package={version} metadata unavailable ({type(e).__name__})")
if __name__=="__main__":main()
