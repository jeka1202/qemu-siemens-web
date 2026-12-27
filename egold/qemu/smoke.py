#!/usr/bin/env python3
"""QMP hardware smoke for the real C166 QEMU SoC (no invented phone UI)."""
import argparse, hashlib, json, pathlib, re, socket, subprocess, tempfile, time

def connect(path, process):
    deadline=time.monotonic()+10
    while time.monotonic()<deadline:
        if process.poll() is not None:
            raise RuntimeError("qemu exited before socket was ready")
        s=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM)
        try:
            s.connect(str(path))
            s.settimeout(4)
            return s
        except OSError:
            s.close()
            time.sleep(.05)
    raise TimeoutError("socket not ready")

class QMP:
    def __init__(self, sock):
        self.io=sock.makefile("rwb")
        greeting=json.loads(self.io.readline())
        assert "QMP" in greeting
        self.call("qmp_capabilities")
    def call(self, cmd, arguments=None):
        msg={"execute":cmd,"id":"request"}
        if arguments: msg["arguments"]=arguments
        self.io.write(json.dumps(msg).encode()+b"\n")
        self.io.flush()
        while True:
            line=self.io.readline()
            if not line: raise EOFError("QMP disconnected")
            reply=json.loads(line)
            if reply.get("id")!="request": continue
            if "error" in reply: raise RuntimeError(str(reply["error"]))
            return reply["return"]
    def hmp(self, text):
        return self.call("human-monitor-command",{"command-line":text})

def read_values(text):
    values=[]
    for line in text.splitlines():
        if ":" in line:
            values.extend(int(x,16) for x in re.findall(r"0x([0-9a-fA-F]+)",line.split(":",1)[1]))
    return values

def test_machine(binary, machine, cpu, brom, serial_probe):
    with tempfile.TemporaryDirectory(prefix="egold-qmp-") as tmp:
        root=pathlib.Path(tmp); qm=root/"qmp"; uart=root/"uart"
        cmd=[str(binary),"-M",machine,"-display","none","-monitor","none","-S",
             "-qmp","unix:"+str(qm)+",server=on,wait=off",
             "-chardev","socket,id=uart,path="+str(uart)+",server=on,wait=off",
             "-serial","chardev:uart"]
        if cpu: cmd += ["-cpu",cpu]
        with (root/"err.log").open("w+b") as log:
            proc=subprocess.Popen(cmd,stdout=log,stderr=log)
            result={"machine":machine, "lcd_verified":False}
            try:
                with connect(qm,proc) as sock:
                    q=QMP(sock)
                    result["initial_status"]=q.call("query-status")
                    result["registers_at_reset"]=q.hmp("info registers")[:1800]
                    result["scu_id"]=q.hmp("xp /1hx 0xf00e").strip()
                    result["scu_id_is_6101"]=0x6101 in read_values(result["scu_id"])
                    values=read_values(q.hmp("xp /16bx 0"))
                    result["brom_prefix_matches_reference"]=bytes(values[:16])==brom[:16]
                    if serial_probe:
                        with connect(uart,proc) as ser:
                            q.call("cont")
                            time.sleep(.05)
                            ser.settimeout(.25)
                            response=bytearray()
                            for _ in range(8):
                                ser.sendall(b"\x55")
                                try: response.extend(ser.recv(16))
                                except (socket.timeout, TimeoutError): pass
                                if 0xA0 in response: break
                            result["mask_rom_serial_a0"]=0xA0 in response
                            result["serial_response_hex"]=response[:32].hex()
                            q.call("stop")
                            result["registers_after_run"]=q.hmp("info registers")[:1800]
                    q.call("quit")
                    result["qmp_ok"]=True
            except Exception as exc:
                result["error"]=str(exc)[:500]
            finally:
                if proc.poll() is None:
                    proc.terminate()
                    try: proc.wait(timeout=3)
                    except subprocess.TimeoutExpired: proc.kill();proc.wait()
                log.seek(0)
                result["stderr_tail"]=log.read()[-1000:].decode(errors="replace")
            return result

def main():
    pa=argparse.ArgumentParser()
    pa.add_argument("qemu",type=pathlib.Path)
    pa.add_argument("board",type=pathlib.Path)
    pa.add_argument("brom",type=pathlib.Path)
    pa.add_argument("--output",type=pathlib.Path,required=True)
    a=pa.parse_args()
    brom=a.brom.read_bytes()
    assert len(brom)==2048,"Expected real PMB7850 2 KiB Boot ROM"
    result={"brom_reference_sha256":hashlib.sha256(brom).hexdigest(),
            "test_machine":test_machine(a.qemu.resolve(),"c166-test,peripheral-profile=pmb7850","c166s",brom,True),
            "c60_board":test_machine(a.qemu.resolve(),"generic-board,board="+str(a.board.resolve()),None,brom,False)}
    out=json.dumps(result,indent=2)
    print(out)
    a.output.write_text(out+"\n")
    assert result["test_machine"].get("qmp_ok"),"native PMB7850 test machine did not start"
    assert result["test_machine"].get("scu_id_is_6101"),"incorrect PMB7850 ID"

if __name__=="__main__":main()
