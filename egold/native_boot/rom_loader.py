#!/usr/bin/env python3
"""C60 hardware-level micro-payload ROM loader test, no firmware writes."""
import argparse, functools, json, pathlib, re, socket, subprocess, sys, tempfile, time
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/"qemu"))
from smoke import connect,QMP

# Self-authored C166: MOV R0,#0x1234; JMPR cc_UC,$.
# The loop is a diagnostic payload, not handset firmware.
PAYLOAD=bytes.fromhex("E6 F0 34 12 0D FF")

def expect(sock,byte,seconds=1):
    deadline=time.monotonic()+seconds
    output=bytearray()
    while time.monotonic()<deadline:
        try:
            data=sock.recv(64)
            if not data: break
            output.extend(data)
            if byte in output: break
        except socket.timeout: pass
    return bytes(output)

def run(qemu,board):
    with tempfile.TemporaryDirectory(prefix="egold-loader-") as tmp:
        root=pathlib.Path(tmp)
        qp=root/"qmp"; up=root/"uart"
        cmd=[str(qemu.resolve()),"-M","generic-board,board="+str(board.resolve()),
             "-display","none","-monitor","none","-S","-qmp","unix:"+str(qp)+",server=on,wait=off",
             "-chardev","socket,id=uart,path="+str(up)+",server=on,wait=off","-serial","chardev:uart"]
        result={"kind":"real-mask-ROM-control","lcd_boot_verified":False,"payload_bytes":len(PAYLOAD)}
        with (root/"err").open("w+b") as log:
            proc=subprocess.Popen(cmd,stdout=log,stderr=log)
            try:
                with connect(qp,proc) as qs,connect(up,proc) as uart:
                    q=QMP(qs);uart.settimeout(.2)
                    q.call("cont");time.sleep(.05)
                    ack=b""
                    # Match the proven smoke test: reset/PMIC may not have reached
                    # the ROM's autobaud receiver when the first sync byte arrives.
                    for _ in range(8):
                        uart.sendall(b"\x55")
                        ack+=expect(uart,0xa0,.25)
                        if 0xa0 in ack: break
                    result["sync_reply"]=ack.hex()
                    if 0xa0 not in ack:
                        raise RuntimeError("No mask ROM A0 reply")
                    check=functools.reduce(lambda a,b:a^b,PAYLOAD,0)
                    for b in bytes([len(PAYLOAD)])+PAYLOAD+bytes([check]):
                        uart.sendall(bytes([b]));time.sleep(.002)
                    ack=expect(uart,0xa5,1)
                    result["loader_reply"]=ack.hex()
                    time.sleep(.025);q.call("stop")
                    regs=q.hmp("info registers")
                    result["registers"]=regs
                    result["payload_executed"]=bool(re.search(r"R0\s*=1234",regs,re.I) and re.search(r"PC=00fa0[46]",regs,re.I))
                    result["loader_ack"]=0xa5 in ack
                    q.call("quit")
            except Exception as exc:
                result["error"]=str(exc)
            finally:
                if proc.poll() is None:
                    proc.terminate()
                    try:proc.wait(timeout=3)
                    except subprocess.TimeoutExpired:proc.kill();proc.wait()
                log.seek(0);result["stderr_tail"]=log.read()[-1000:].decode(errors="replace")
            return result

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("qemu",type=pathlib.Path)
    p.add_argument("board",type=pathlib.Path)
    p.add_argument("--report",type=pathlib.Path,required=True)
    a=p.parse_args()
    r=run(a.qemu,a.board)
    s=json.dumps(r,indent=2);print(s);a.report.write_text(s+"\n")
    assert r.get("loader_ack") and r.get("payload_executed"),"Mask ROM RAM-loader execution not verified"
