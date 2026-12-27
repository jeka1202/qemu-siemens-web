"""Native pmb887x-emu launcher integration: no handset-specific defaults."""
from pathlib import Path
import re
import subprocess

def detect_board(launcher, flash, boards):
    launcher,flash,boards=map(Path,(launcher,flash,boards))
    if not launcher.is_file(): raise FileNotFoundError("New pmb887x-emu launcher not installed")
    result=subprocess.run([str(launcher),"--fullflash",str(flash),"--dry-run","--gsm-off"],
        cwd=str(launcher.parent),capture_output=True,text=True,encoding="utf-8",errors="replace",
        timeout=40,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
    match=re.search(r"Detected device:\s*([a-zA-Z0-9_-]+)", result.stdout+"\n"+result.stderr)
    if result.returncode or not match:
        raise ValueError("Automatic detection failed or ambiguous; select the exact device manually.")
    name=match.group(1)+".toml"
    if not (boards/name).is_file(): raise ValueError("Detected board not installed: "+name)
    return name

def build_command(launcher,flash,board,*,writable,sim,startup,operator,serial_backend,
                  serial_device,serial_host,serial_port,qmp_host,qmp_port,headless,
                  mmc_dir=None,otp0="",otp1="",gsm=True,packet_trace=None):
    args=[str(launcher),"--fullflash",str(flash),"--device",str(board),
          "--startup",startup,"--sim",sim,
          "--qemu-accel","tcg,vcpu-timers=on,cross-page-links=on,tb-size=64",
          "--qemu-monitor","none"]
    if writable: args+=["--rw"]
    if sim=="virtual": args+=["--sim-operator",operator]
    if not gsm: args+=["--gsm-off"]
    if headless: args+=["--headless"]
    if otp0: args+=["--flash-otp0",otp0]
    if otp1: args+=["--flash-otp1",otp1]
    if serial_backend=="virtual_com": args+=["--serial","USART0="+serial_device]
    else: args+=["--serial",f"tcp:{serial_host}:{serial_port},nodelay=on"]
    if mmc_dir is not None: args+=["--sdcard",str(mmc_dir)]
    if gsm and packet_trace is not None:
        args+=["--gsm-gsmtap","127.0.0.1"]
    args+=["--","-qmp",f"tcp:{qmp_host}:{qmp_port},server=on,wait=off"]
    if gsm and packet_trace is not None:
        # Only the emulated GSM network, with a short packet snapshot.
        trace_path=str(Path(packet_trace).resolve()).replace(",",",,")
        args+=["-object",f"filter-dump,id=gsm-packet-trace,netdev=gsm-net,file={trace_path},maxlen=54"]
    return args

