import http.client,json,socket,threading,unittest
from unittest.mock import patch
from legacy_proxy import ProxyHTTPServer,ProxyError,normalize_url,public_addresses,fetch_public,SIGNATURE

class ProxyTests(unittest.TestCase):
    def test_private_and_scheme(self):
        for bad in ("file:///C:/", "http://127.0.0.1/", "http://10.0.2.2/", "https://localhost/", 
                    "http://192.168.1.1/", "http://169.254.169.254/", "http://[::1]/","http://100.64.0.1/",
                    "https://user:password@example.com/", "http://example.com:8080/","http://example.com/\nX: nope"):
            with self.assertRaises((ProxyError,ValueError),msg=bad):normalize_url(bad)
        self.assertEqual(normalize_url("example.com/a b"),"https://example.com/a%20b")
        with patch("socket.getaddrinfo",return_value=[(socket.AF_INET,socket.SOCK_STREAM,0,"",("192.168.1.12",80))]):
            with self.assertRaises(ProxyError):public_addresses("test.example",80)
    def test_redirect_and_upgrade(self):
        calls=[]
        def upstream(url,deadline):
            calls.append(url)
            if url=="http://example.com/":return 302,{"location":"https://example.com/s"},b""
            return 200,{"content-type":"text/html"},b"<p>OK</p>"
        url,code,h,d=fetch_public("http://example.com/",upstream)
        self.assertEqual(calls,["http://example.com/","https://example.com/s"])
        self.assertEqual((url,code),("https://example.com/s",200))
        with self.assertRaises(ProxyError):
            fetch_public("https://example.com",lambda u,d:(302,{"location":"http://127.0.0.1:80/"},b""))
    def test_gateway_and_forward_proxy(self):
        seen=[]
        def fetch(url):
            seen.append(url)
            return "https://example.com/path",200,{"content-type":"text/html; charset=utf-8"},b"""<html><head><title>Legacy Test</title><meta http-equiv="refresh" content="0; url=https://x.example"></head><body>
             <script>EVIL_JS</script><style>EVIL_STYLE</style><h1>Hello Siemens</h1><form><input value="SECRET"></form>
             <a href="/second">Next</a><a href="javascript:alert(1)">Bad</a><img src="https://x.example/ad" alt="Picture">
             </body></html>"""
        s=ProxyHTTPServer(("127.0.0.1",0),fetch)
        t=threading.Thread(target=s.serve_forever,daemon=True);t.start()
        try:
            def req(path,method="GET",headers=None):
                c=http.client.HTTPConnection("127.0.0.1",s.server_port,timeout=5)
                try:
                    c.request(method,path,headers=headers or {})
                    r=c.getresponse();return r.status,r.read().decode("utf-8")
                finally:c.close()
            self.assertIn("Proxy ready",req("/")[1])
            self.assertEqual(json.loads(req("/__health__")[1])["service"],SIGNATURE)
            code,html=req("/open?url=https%3A%2F%2Fexample.com%2F")
            self.assertEqual(code,200);self.assertIn("Hello Siemens",html)
            for bad in ("EVIL_JS","EVIL_STYLE","SECRET","javascript:","http-equiv=\"refresh\"","https://x.example"):
                self.assertNotIn(bad,html)
            import re
            link=re.search(r'href="(/p/[a-f0-9]+)"',html).group(1)
            self.assertEqual(req(link)[0],200);self.assertEqual(seen[-1],"https://example.com/second")
            code,html=req("http://example.com/")
            self.assertEqual(code,200)
            self.assertIn("http://10.0.2.2:"+str(s.server_port)+"/p/",html)
            self.assertEqual(req("example.com:443","CONNECT")[0],501)
            self.assertEqual(req("/open","POST")[0],405)
            code,html=req("/native-page",headers={"Host":"example.com"})
            self.assertEqual(code,200);self.assertIn("Hello Siemens",html)
            self.assertEqual(seen[-1],"http://example.com/native-page")
            self.assertEqual(req("/native-page",headers={"Host":"127.0.0.1:80"})[0],400)
            self.assertEqual(req("/",headers={"Host":"10.0.2.2:"+str(s.server_port)})[0],200)
            health=json.loads(req("/__health__")[1])
            self.assertIs(health["transparent_origin"],True)
            self.assertEqual(health["upstream_ok"],4)
        finally:s.shutdown();s.server_close();t.join(timeout=1)
if __name__=="__main__":unittest.main()
