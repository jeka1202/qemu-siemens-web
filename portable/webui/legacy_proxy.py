"""Local read-only web adapter for legacy Siemens browsers.

The phone uses plain HTTP on 127.0.0.1 (10.0.2.2 inside QEMU).  The
adapter makes verified HTTPS requests on its behalf and renders a small,
script-free document. It is intentionally not a CONNECT/TLS interception
proxy, does not forward credentials/cookies, and reaches public hosts only.
"""
from __future__ import annotations
import argparse
from collections import OrderedDict
from html import escape
from html.parser import HTMLParser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import http.client
import ipaddress
import json
import os
import re
import secrets
import socket
import ssl
import threading
import time
from urllib.parse import parse_qs, quote, urljoin, urlsplit, urlunsplit
from pathlib import Path

HOST="127.0.0.1"
GUEST_HOST="10.0.2.2"
PORT=8888
SIGNATURE="Siemens Legacy Web Proxy/1"
MAX_REMOTE=2*1024*1024
MAX_PAGE=36*1024
MAX_LINKS=100
FETCH_LIMIT=threading.BoundedSemaphore(4)
TLS=ssl.create_default_context()

class ProxyError(Exception):
    pass

def normalize_url(raw):
    raw=raw.strip()
    if not raw or len(raw)>4096 or any(ord(c)<32 or ord(c)==127 for c in raw):
        raise ProxyError("Invalid address")
    if "://" not in raw:
        raw="https://"+raw
    u=urlsplit(raw)
    if u.scheme.lower() not in ("http","https") or not u.hostname:
        raise ProxyError("Only HTTP and HTTPS websites are supported")
    if u.username or u.password:
        raise ProxyError("Credentials in addresses are not accepted")
    try:
        port=u.port or (443 if u.scheme=="https" else 80)
    except ValueError as exc:
        raise ProxyError("Invalid port") from exc
    if port!=(443 if u.scheme=="https" else 80):
        raise ProxyError("Only standard web ports 80 and 443 are supported")
    host=u.hostname.encode("idna").decode("ascii").lower()
    if host.endswith(".local") or host=="localhost" or any(c in host for c in "/\\%"):
        raise ProxyError("Local/private addresses are not allowed")
    try:
        addr=ipaddress.ip_address(host)
        if not addr.is_global:
            raise ProxyError("Local/private addresses are not allowed")
    except ValueError:
        pass
    netloc="["+host+"]" if ":" in host else host
    path=quote(u.path or "/",safe="/%:@!$&'()*+,;=-._~")
    query=quote(u.query,safe="=&?/%:@!$'()*+,;~.-_")
    return urlunsplit((u.scheme.lower(),netloc,path,query,""))

def public_addresses(host,port):
    try:
        infos=socket.getaddrinfo(host,port,0,socket.SOCK_STREAM)
    except OSError as exc:
        raise ProxyError("DNS lookup failed") from exc
    ips=[]
    for item in infos:
        ip=item[4][0]
        try:
            addr=ipaddress.ip_address(ip)
            if addr.is_global and ip not in ips:
                ips.append(ip)
        except ValueError:
            continue
    if not ips:
        raise ProxyError("No public IP address; private addresses are blocked")
    return sorted(ips,key=lambda s:":" in s)

def fetch_once(url,deadline):
    u=urlsplit(normalize_url(url))
    port=443 if u.scheme=="https" else 80
    ips=public_addresses(u.hostname,port)
    last=None
    for ip in ips[:3]:
        remaining=deadline-time.monotonic()
        if remaining<=0:
            break
        timeout=max(.3,min(remaining,7))
        conn=(http.client.HTTPSConnection(u.hostname,port,timeout=timeout,context=TLS)
              if u.scheme=="https" else http.client.HTTPConnection(u.hostname,port,timeout=timeout))
        # Pin the validated IP. The original hostname is still used for TLS
        # certificate verification/SNI and the HTTP Host header.
        conn._create_connection=lambda address,timeout=timeout,source_address=None,ip=ip: socket.create_connection((ip,port),timeout,source_address)
        dest=u.path or "/"
        if u.query: dest+="?"+u.query
        try:
            conn.request("GET",dest,headers={
                "User-Agent":"Mozilla/5.0 (Windows NT 10.0; Win64; x64) SiemensLegacyGateway/1.0",
                "Accept":"text/html,application/xhtml+xml,text/plain,image/*;q=0.3,*/*;q=0.1",
                "Accept-Encoding":"identity","Connection":"close",
            })
            response=conn.getresponse()
            status=response.status
            headers={k.lower():v for k,v in response.getheaders()}
            if status in (301,302,303,307,308):
                return status,headers,b""
            content=response.read(MAX_REMOTE+1)
            if len(content)>MAX_REMOTE:
                content=content[:MAX_REMOTE]
                headers["x-legacy-truncated"]="1"
            return status,headers,content
        except (OSError,http.client.HTTPException,ssl.SSLError) as exc:
            last=exc
        finally:
            conn.close()
    raise ProxyError("Remote connection failed: "+(type(last).__name__ if last else "timeout"))

def fetch_public(raw,fetcher=fetch_once):
    url=normalize_url(raw)
    deadline=time.monotonic()+20
    redirects=0
    upgraded=False
    while True:
        try:
            code,headers,data=fetcher(url,deadline)
        except ProxyError:
            if url.startswith("http://") and not upgraded and time.monotonic()<deadline:
                url="https://"+url[7:]
                upgraded=True
                continue
            raise
        if code in (301,302,303,307,308):
            location=headers.get("location")
            if not location: raise ProxyError("Redirect had no location")
            if redirects>=5: raise ProxyError("Too many redirects")
            url=normalize_url(urljoin(url,location))
            redirects+=1
            continue
        return url,code,headers,data

def decode_html(data,ctype):
    match=re.search(r"charset\s*=\s*[\"']?([\w.-]+)",ctype,re.I)
    enc=match.group(1) if match else None
    if not enc:
        match=re.search(br"charset\s*=\s*[\"']?([\w.-]+)",data[:4096],re.I)
        enc=match.group(1).decode("ascii","ignore") if match else "utf-8"
    try:
        return data.decode(enc,"replace")
    except LookupError:
        return data.decode("utf-8","replace")

class LinkStore:
    def __init__(self):
        self.items=OrderedDict()
        self.lock=threading.Lock()
    def add(self,url):
        token=secrets.token_hex(5)
        with self.lock:
            self.items[token]=url
            while len(self.items)>2048:
                self.items.popitem(last=False)
        return token
    def get(self,token):
        with self.lock:
            return self.items.get(token)

class SimpleHTML(HTMLParser):
    skipped={"script","style","noscript","iframe","object","embed","svg","canvas","template","video","audio","form","nav"}
    void={"input","embed","img","br","hr","source","meta","link","area","base","wbr"}
    allowed={"p","b","strong","i","em","ul","ol","li","pre","code","blockquote"}
    def __init__(self,base,link_url):
        super().__init__(convert_charrefs=True)
        self.base=base
        self.link_url=link_url
        self.parts=[]
        self.length=0
        self.skip=[]
        self.open_tags=[]
        self.head=False
        self.title_mode=False
        self.title=""
        self.links=0
        self.full=False
    def put(self,s):
        if self.full:return
        if self.length+len(s.encode("utf-8"))>MAX_PAGE-2048:
            self.full=True
            return
        self.parts.append(s)
        self.length+=len(s.encode("utf-8"))
    def href(self,v):
        if not v or v.startswith("#"):return None
        if self.links>=MAX_LINKS:return None
        try:
            absolute=normalize_url(urljoin(self.base,v))
        except (ProxyError,ValueError,UnicodeError):
            return None
        self.links+=1
        return self.link_url(absolute)
    def handle_startendtag(self,tag,attrs):
        self.handle_starttag(tag,attrs)
        if tag not in self.void:self.handle_endtag(tag)
    def handle_starttag(self,tag,attrs):
        a=dict(attrs)
        if self.skip:
            if tag in self.skipped and tag not in self.void:self.skip.append(tag)
            return
        if tag in self.skipped:
            if tag not in self.void:self.skip.append(tag)
            return
        if tag=="head":self.head=True;return
        if tag=="title":self.title_mode=True;return
        if self.head:return
        if tag=="a":
            dest=self.href(a.get("href"))
            if dest:
                self.put('<a href="'+escape(dest,quote=True)+'">')
                self.open_tags.append(("a","a"))
            return
        if tag=="img":
            alt=a.get("alt") or ""
            if alt:self.put(" ["+escape(alt[:120])+"] ")
            return
        if tag in ("br","hr"):self.put("<"+tag+">");return
        if tag in ("div","section","article","header","footer","main","tr"):self.put("<br>");return
        if tag in ("td","th"):self.put(" | ");return
        if re.fullmatch("h[1-6]",tag):
            self.put("<br><b>");self.open_tags.append((tag,"b"));return
        if tag in self.allowed:
            self.put("<"+tag+">")
            self.open_tags.append((tag,tag))
    def handle_endtag(self,tag):
        if self.skip:
            if tag==self.skip[-1]:self.skip.pop()
            return
        if tag=="head":self.head=False;return
        if tag=="title":self.title_mode=False;return
        for n in range(len(self.open_tags)-1,-1,-1):
            if self.open_tags[n][0]==tag:
                for _,t in reversed(self.open_tags[n:]):self.put("</"+t+">")
                del self.open_tags[n:]
                if tag.startswith("h"):self.put("<br>")
                return
    def handle_data(self,data):
        if self.skip:return
        if self.title_mode:
            self.title=(self.title+data)[:160];return
        if self.head:return
        self.put(escape(re.sub(r"\s+"," ",data)))
    def document(self):
        # Limited HTML output; close remaining allowed tags if truncated.
        body="".join(self.parts)+"".join("</"+t+">" for _,t in reversed(self.open_tags))
        if self.full:body+="<p>[Page shortened for this phone.]</p>"
        return body

def wrap(title,body,home="/"):
    title=escape(title[:160])
    return ('<!DOCTYPE html><html><head><meta http-equiv="Content-Type" content="text/html; charset=utf-8">'
            "<title>"+title+"</title></head><body><p><b>"+title+"</b></p>"+body+
            '<hr><p><a href="'+escape(home,quote=True)+'">Proxy home</a></p></body></html>').encode("utf-8")

def simplify(url,status,headers,data,link_url,home):
    ctype=headers.get("content-type","text/html").lower()
    if "html" in ctype or data.lstrip().lower().startswith((b"<html",b"<!doctype")):
        parser=SimpleHTML(url,link_url)
        parser.feed(decode_html(data,ctype))
        body=parser.document()
        title=parser.title.strip() or urlsplit(url).hostname
        if not body.strip():body="<p>No static page content. A modern script-based site may require a newer browser.</p>"
    elif ctype.startswith("text/"):
        title=urlsplit(url).hostname
        body="<pre>"+escape(decode_html(data[:MAX_PAGE//2],ctype))+"</pre>"
    else:
        title=urlsplit(url).hostname
        body="<p>Only readable HTML/text pages are displayed in legacy mode.</p>"
    if headers.get("x-legacy-truncated"):
        body+="<p>[Upstream response shortened.]</p>"
    if status>=400:
        body="<p>Upstream HTTP status "+str(status)+"</p>"+body
    result=wrap(title,body,home)
    if len(result)>MAX_PAGE*2:
        result=wrap(title,"<p>Page too long for legacy browser.</p>",home)
    return result

class ProxyHTTPServer(ThreadingHTTPServer):
    daemon_threads=True
    request_queue_size=8
    def __init__(self,address,fetcher=fetch_public):
        self.links=LinkStore()
        self.fetcher=fetcher
        self.metrics_lock=threading.Lock()
        self.metrics={"requests":0,"upstream_ok":0,"errors":0,"last_host":"","last_status":None}
        super().__init__(address,ProxyHandler)

class ProxyHandler(BaseHTTPRequestHandler):
    protocol_version="HTTP/1.0"
    server_version="SiemensLegacyProxy/1.0"
    def setup(self):
        self.request.settimeout(25)
        super().setup()
    def log_message(self,fmt,*args):
        # Do not retain browsing URLs, credentials, query strings or page content.
        pass
    def reply(self,body,status=200,ctype="text/html; charset=utf-8",head=False):
        self.send_response(status)
        self.send_header("Content-Type",ctype)
        self.send_header("Content-Length",str(len(body)))
        self.send_header("Cache-Control","no-store")
        self.send_header("Connection","close")
        self.send_header("X-Content-Type-Options","nosniff")
        self.end_headers()
        if not head:
            try:self.wfile.write(body)
            except (BrokenPipeError,ConnectionResetError):pass
    def do_CONNECT(self):
        self.reply(wrap("Legacy browser","<p>Use an http:// address or the proxy home page. TLS interception is disabled.</p>",
                        f"http://{GUEST_HOST}:{self.server.server_port}/"),501)
    def do_POST(self):
        self.reply(wrap("Read-only proxy","<p>Forms, passwords and file uploads are disabled.</p>"),405)
    def do_HEAD(self):
        self.handle_get(True)
    def do_GET(self):
        self.handle_get(False)
    def handle_get(self,head):
        request=self.path
        abs_url=request.startswith(("http://","https://"))
        if abs_url:
            req=urlsplit(request)
            # A gateway URL can be sent as absolute-form by proxy-enabled handsets.
            if req.hostname in (HOST,GUEST_HOST,"localhost") and req.port==self.server.server_port:
                request=urlunsplit(("","",req.path or "/",req.query,""))
                abs_url=False
        # Transparent mode receives origin-form requests, preserving the
        # firmware's Host header. Local gateway requests remain local.
        if not abs_url and request.startswith("/"):
            host=(self.headers.get("Host") or "").strip()
            if host:
                try:
                    authority=urlsplit("http://"+host)
                    if authority.path not in ("","/") or authority.query or authority.fragment or authority.username or authority.password:
                        raise ValueError("invalid Host")
                    local=(authority.hostname in (HOST,GUEST_HOST,"localhost") and authority.port in (None,self.server.server_port))
                    if not local:
                        request=normalize_url("http://"+host+request)
                        abs_url=True
                except (ValueError,ProxyError,UnicodeError):
                    self.reply(wrap("Proxy error","<p>Invalid or private destination.</p>"),400,head=head)
                    return
        gateway=f"http://{GUEST_HOST}:{self.server.server_port}"
        home=gateway+"/" if abs_url else "/"
        prefix=gateway if abs_url else ""
        raw=None
        if abs_url:
            raw=request
        else:
            u=urlsplit(request)
            if u.path=="/__health__":
                with self.server.metrics_lock:stats=dict(self.server.metrics)
                self.reply(json.dumps({"service":SIGNATURE,"pid":os.getpid(),"transparent_origin":True,**stats}).encode("utf-8"),ctype="application/json",head=head)
                return
            if u.path=="/":
                self.reply(wrap("Siemens Web Proxy",
                    '<p>Proxy ready. Enter a website:</p><form action="/open" method="get">'
                    '<input name="url" value="https://" type="text" size="16"><input type="submit" value="Open"></form>'
                    '<p><a href="/open?url=https%3A%2F%2Fexample.com%2F">Example.com</a></p>'
                    '<p>Read-only pages. Do not use passwords, banking or private information.</p>'),head=head)
                return
            if u.path=="/open":
                raw=parse_qs(u.query).get("url",[""])[0]
            elif u.path.startswith("/p/"):
                raw=self.server.links.get(u.path[3:])
                if raw is None:
                    self.reply(wrap("Link expired","<p>Open the site again from the proxy home page.</p>"),404,head=head)
                    return
            else:
                self.reply(wrap("Not found","<p>Open the proxy home page.</p>"),404,head=head)
                return
        if not FETCH_LIMIT.acquire(blocking=False):
            self.reply(wrap("Try again","<p>Proxy is busy.</p>",home),503,head=head)
            return
        try:
            with self.server.metrics_lock:self.server.metrics["requests"]+=1
            url,status,headers,data=self.server.fetcher(raw)
            def link(v):return prefix+"/p/"+self.server.links.add(v)
            result=simplify(url,status,headers,data,link,home)
            with self.server.metrics_lock:
                self.server.metrics["upstream_ok"]+=1
                self.server.metrics["last_host"]=urlsplit(url).hostname
                self.server.metrics["last_status"]=status
            self.reply(result,head=head)
        except Exception as exc:
            with self.server.metrics_lock:self.server.metrics["errors"]+=1
            msg=str(exc) if isinstance(exc,ProxyError) else "Unable to open the page"
            self.reply(wrap("Proxy error","<p>"+escape(msg[:200])+"</p>",home),502,head=head)
        finally:
            FETCH_LIMIT.release()

def proxy_origin_ready():
    import urllib.request
    try:
        with urllib.request.urlopen(f"http://{HOST}:{PORT}/__health__",timeout=3) as response:
            data=json.load(response)
        return data.get("service")==SIGNATURE and data.get("transparent_origin") is True
    except Exception:
        return False

def start_embedded_proxy():
    try:
        srv=ProxyHTTPServer((HOST,PORT))
    except OSError:
        # A separately launched proxy may already be active; never displace a service.
        return None
    threading.Thread(target=srv.serve_forever,kwargs={"poll_interval":.25},daemon=True).start()
    return srv

def main():
    ap=argparse.ArgumentParser(description=SIGNATURE)
    ap.add_argument("--port",type=int,default=PORT)
    args=ap.parse_args()
    srv=ProxyHTTPServer((HOST,args.port))
    print(f"{SIGNATURE} listening on {HOST}:{srv.server_port}",flush=True)
    try:srv.serve_forever(poll_interval=.25)
    except KeyboardInterrupt:pass
    finally:srv.server_close()

if __name__=="__main__":
    main()
