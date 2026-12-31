#!/usr/bin/env python3
"""Windows/Linux TCP-only C60 ROM-loader proof on real QEMU C166."""
import argparse, functools, json, pathlib, re, socket, subprocess, tempfile, time

def port():
    with socket.socket() as s:
        s.bind(("127.0.0.1",0))
        return s.getsockname()[1]

def connect_tcp(n,process):
    deadline=time.monotonic()+15
    while time.monotonic()<deadline:
        if process.poll() is not None: raise RuntimeError("QEMU exited before TCP socket")
        try:
            s=socket.create_connection(("127.0.0.1",n),timeout=.25)
            s.settimeout(4)
            return s
        except OSError: time.sleep(.05)
    raise TimeoutError("QEMU TCP endpoint not ready")

class QMP:
    def __init__(self,sock):
        self.io=sock.makefile("rwb")
        self.shutdown_causes=set()
        assert "QMP" in json.loads(self.io.readline())
        self.call("qmp_capabilities")
    def call(self,name,args=None):
        msg={"execute":name,"id":"q"}
        if args:msg["arguments"]=args
        self.io.write(json.dumps(msg).encode()+b"\n");self.io.flush()
        while True:
            line=self.io.readline()
            if not line: raise EOFError("QMP disconnected")
            r=json.loads(line)
            if r.get("event")=="SHUTDOWN":
                cause=r.get("data",{}).get("reason")
                allowed=("host-error","host-qmp-quit","host-qmp-system-reset","host-signal","host-ui","guest-shutdown","guest-reset","guest-panic","subsystem-reset")
                self.shutdown_causes.add(cause if cause in allowed else "other")
            if r.get("id")!="q":continue
            if "error" in r:raise RuntimeError(str(r["error"]))
            return r["return"]
    def hmp(self,text): return self.call("human-monitor-command",{"command-line":text})

def expect(s,byte,seconds):
    end=time.monotonic()+seconds;out=bytearray()
    while time.monotonic()<end:
        try:
            data=s.recv(64)
            if not data:break
            out.extend(data)
            if byte in out:break
        except (TimeoutError,socket.timeout):pass
    return bytes(out)

def verify(binary,board):
    qmp_port=port();uart_port=port()
    while uart_port==qmp_port:uart_port=port()
    cmd=[str(binary.resolve()),"-M","generic-board,board="+str(board.resolve()),
         "-display","none","-monitor","none","-S",
         "-qmp",f"tcp:127.0.0.1:{qmp_port},server=on,wait=off",
         "-chardev",f"socket,id=uart,host=127.0.0.1,port={uart_port},server=on,wait=off","-serial","chardev:uart"]
    result={"platform":"Windows" if binary.suffix.lower()==".exe" else "Linux",
            "lcd_boot_verified":False,"image":"upstream C60 board / BROM; no fullflash"}
    with tempfile.TemporaryDirectory() as d:
        logpath=pathlib.Path(d)/"qemu.log"
        with logpath.open("w+b") as log:
            proc=subprocess.Popen(cmd,stdout=log,stderr=log,cwd=binary.resolve().parent)
            try:
                with connect_tcp(qmp_port,proc) as qs,connect_tcp(uart_port,proc) as us:
                    q=QMP(qs);us.settimeout(.2)
                    result["scu_id"]=q.hmp("xp /1hx 0xf00e").strip()
                    result["scu_id_is_6101"]="0x6101" in result["scu_id"]
                    q.call("cont");time.sleep(.05)
                    ack=b""
                    for _ in range(10):
                        us.sendall(b"\x55")
                        ack+=expect(us,0xa0,.25)
                        if 0xa0 in ack:break
                    result["sync_reply"]=ack.hex()
                    if 0xa0 not in ack:raise RuntimeError("BROM did not reply A0")
                    payload=bytes.fromhex("E6 F0 34 12 0D FF")
                    checksum=functools.reduce(lambda a,b:a^b,payload,0)
                    for b in bytes([len(payload)])+payload+bytes([checksum]):
                        us.sendall(bytes([b]));time.sleep(.002)
                    ack=expect(us,0xa5,2)
                    result["loader_reply"]=ack.hex()
                    time.sleep(.025);q.call("stop")
                    regs=q.hmp("info registers")
                    result["registers"]=regs
                    result["payload_executed"]=bool(re.search(r"R0\s*=1234",regs,re.I) and re.search(r"PC=00fa0[46]",regs,re.I))
                    result["loader_ack"]=0xa5 in ack
                    q.call("quit")
            except Exception as exc:result["error"]=str(exc)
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
    a=p.parse_args();r=verify(a.qemu,a.board)
    s=json.dumps(r,indent=2);print(s);a.report.write_text(s+"\n",encoding="utf-8")
    assert r.get("scu_id_is_6101") and r.get("loader_ack") and r.get("payload_executed"),"Windows native BROM proof not verified"
