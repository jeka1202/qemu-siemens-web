import json, sys
from html.parser import HTMLParser
from legacy_proxy import fetch_public, decode_html, SimpleHTML

class Tokens(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.items=[]; self.remaining=20000
    def add(self, kind, value=""):
        if len(self.items)<400:
            self.items.append([kind,value])
    def handle_starttag(self, tag, attrs):
        if tag in ("p","li","br","hr","blockquote","pre"): self.add("br")
        if tag=="a": self.add("link",dict(attrs).get("href","")[:2048])
    def handle_endtag(self, tag):
        if tag=="a": self.add("endlink")
        if tag in ("p","li","blockquote","pre"): self.add("br")
    def handle_data(self, data):
        data=data[:self.remaining]
        if data:
            self.add("text",data); self.remaining-=len(data)
def main():
    request=json.load(sys.stdin)
    url,status,headers,data=fetch_public(request["url"])
    ctype=headers.get("content-type","")
    if status>=400: raise ValueError("HTTP error")
    if "html" not in ctype.lower() and "text/plain" not in ctype.lower():
        raise ValueError("Unsupported document")
    parser=SimpleHTML(url,lambda s:s)
    parser.feed(decode_html(data,ctype)); parser.close()
    tokens=Tokens(); tokens.feed(parser.document()); tokens.close()
    return {"url":url,"title":parser.title.strip() or url,"tokens":tokens.items}
if __name__=="__main__":
    try: result=main()
    except Exception: result={"error":"Unable to load the public web page."}
    print(json.dumps(result,ensure_ascii=True))
