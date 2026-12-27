"""Local, opt-in GSMTAP capture from the virtual phone only."""
import socket, struct, threading, time
from pathlib import Path

def _checksum(data):
    words=struct.unpack("!%dH"%(len(data)//2),data)
    n=sum(words)
    while n>>16:n=(n&0xffff)+(n>>16)
    return (~n)&0xffff

def _packet(data,source_port,dest_port):
    # Reconstruct an IPv4 Ethernet frame for Wireshark's UDP/GSMTAP decoder.
    eth=b"\x02\x00\x00\x00\x00\x02\x02\x00\x00\x00\x00\x01\x08\x00"
    ip=struct.pack("!BBHHHBBH4s4s",0x45,0,28+len(data),0,0,64,17,0,b"\x7f\0\0\1",b"\x7f\0\0\1")
    ip=ip[:10]+struct.pack("!H",_checksum(ip))+ip[12:]
    udp=struct.pack("!HHHH",source_port,dest_port,8+len(data),0)
    return eth+ip+udp+data

class GSMTapRecorder:
    def __init__(self):
        self.sock=None
        self.thread=None
        self.done=threading.Event()
        self.count=0
        self.port=None
    def start(self,path,port=4729,max_bytes=16*1024*1024):
        self.stop()
        sock=socket.socket(socket.AF_INET,socket.SOCK_DGRAM)
        try:
            if hasattr(socket,"SO_EXCLUSIVEADDRUSE"):
                sock.setsockopt(socket.SOL_SOCKET,socket.SO_EXCLUSIVEADDRUSE,1)
            sock.bind(("127.0.0.1",port))
            sock.settimeout(0.25)
            f=Path(path).open("wb")
            f.write(struct.pack("<IHHIIII",0xa1b2c3d4,2,4,0,0,65535,1))
            f.flush()
        except Exception:
            sock.close()
            raise
        self.sock=sock
        self.port=sock.getsockname()[1]
        self.count=0
        self.done.clear()
        def worker():
            size=24
            try:
                while not self.done.is_set():
                    try:data,addr=sock.recvfrom(4096)
                    except socket.timeout:continue
                    except OSError:break
                    if len(data)<16 or data[0]!=2 or data[1]<4 or data[1]*4>len(data):continue
                    frame=_packet(data,addr[1],self.port)
                    if size+16+len(frame)>max_bytes:break
                    now=time.time()
                    f.write(struct.pack("<IIII",int(now),int((now%1)*1e6),len(frame),len(frame))+frame)
                    f.flush();self.count+=1;size+=16+len(frame)
            finally:
                f.close()
                sock.close()
        self.thread=threading.Thread(target=worker,name="gsmtap-capture",daemon=True)
        self.thread.start()
    def stop(self):
        self.done.set()
        if self.sock is not None:
            try:self.sock.close()
            except OSError:pass
        if self.thread is not None:self.thread.join(timeout=1)
        self.sock=None
        self.thread=None
