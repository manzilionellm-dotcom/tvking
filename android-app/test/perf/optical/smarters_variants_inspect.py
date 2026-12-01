from urllib.request import urlopen
from urllib.error import HTTPError
from html.parser import HTMLParser
from urllib.parse import urlparse
import json
class CandidateLinks(HTMLParser):
    def __init__(self):
        super().__init__()
        self.matches = []
    def handle_starttag(self, tag, attrs):
        values=dict(attrs)
        ident=" ".join(str(values.get(k,"")) for k in ("id","class","aria-label","title","data-testid")).lower()
        direct = str(values.get("href",""))
        if any(v in ident for v in ("download","variant","architecture","version")) or direct.lower().endswith((".apk",".xapk")) or "d.apkpure" in direct or "x86_64" in direct:
            clean = {k:str(v)[:320] for k,v in values.items() if k != "class" and v and (k in ("id","href","title","aria-label") or k.startswith("data-"))}
            if clean:
                self.matches.append([tag,clean])
sources={"uptodown":"https://com-smarters-smarterspro.en.uptodown.com/android/download","apkpure":"https://apkpure.net/smarters-pro-mobile/com.smarters.smarterspro/download/1.2.0","apkcombo":"https://apkcombo.com/smarters-pro-mobile/com.smarters.smarterspro/download/apk","official":"https://smarterspro.com/downloads/"}
out={}
for name,url in sources.items():
    try:
        with urlopen(url,timeout=18) as resp:
            body=resp.read(3_000_000).decode("utf-8","replace")
        parser=CandidateLinks()
        parser.feed(body)
        out[name]={"length":len(body),"tags":parser.matches[:85]}
    except Exception as e:
        out[name]={"error":str(getattr(e,"code",type(e).__name__))}
print(json.dumps(out,indent=2))
