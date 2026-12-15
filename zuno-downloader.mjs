// La branche ne contient que le manifeste du dernier APK vérifié par GitHub Actions.
const REPO = "manzilionellm-dotcom/tvking";
const HOST = "apk.zuno8k.com";
const SOURCE = "https://raw.githubusercontent.com/" + REPO + "/zuno-android-stable/latest.json";
const CERT = "5145b8e019f6d5fb96a207f2e73673fd954f799966fd598889211556cbdf9e61";
const FIRST = "846c85a63d406edc7af3fbb298487a98301726fae2dcc8b70f534984a2ccbdf1";
const BASE = {"X-Content-Type-Options":"nosniff","Cache-Control":"no-store, no-transform",
  "Strict-Transport-Security":"max-age=31536000","X-Robots-Tag":"noindex, nofollow"};

export function valid(m) {
  return m?.packageName === "com.sevenmotion.tv.seven_tv" && m.certificateSha256 === CERT &&
    Number.isInteger(m.versionCode) && m.versionCode >= 1794999784 && m.versionCode <= 2100000000 &&
    typeof m.versionName === "string" && /^[1-9][0-9]{0,8}$/.test(m.versionName) && +m.versionName >= 125 &&
    m.file === "ZUNO-auto-" + m.versionName + ".apk" && /^[a-f0-9]{64}$/.test(m.sha256) &&
    Number.isInteger(m.size) && m.size > 0 && m.size <= 536870912 && /^[a-f0-9]{40}$/.test(m.source) &&
    (m.versionCode !== 1794999784 || (m.sha256 === FIRST && m.size === 128272449 && m.versionName === "125"));
}

async function current(ctx) {
  const cache = caches.default;
  const key = "https://" + HOST + "/_internal/approved-v1";
  let prior = null;
  try {
    const saved = await cache.match(key);
    if (saved) {
      const row = await saved.json();
      if (valid(row.item)) {
        prior = row.item;
        if (Date.now() - row.savedAt < 60000) return prior;
      }
    }
  } catch {}
  try {
    const res = await fetch(SOURCE, {redirect:"manual", signal:AbortSignal.timeout(6000),
      headers:{"User-Agent":"ZUNO-Android-Distribution","Accept":"application/json"}});
    if (res.status !== 200 || Number(res.headers.get("content-length")) > 4096) throw Error("manifest-" + res.status);
    const item = await res.json();
    if (!valid(item) || (prior && (item.versionCode < prior.versionCode ||
        (item.versionCode === prior.versionCode && item.sha256 !== prior.sha256)))) throw Error("identity");
    ctx.waitUntil(cache.put(key, Response.json({item,savedAt:Date.now()},
      {headers:{"Cache-Control":"public, max-age=86400"}})).catch(()=>{}));
    return item;
  } catch (e) {
    console.error(JSON.stringify({event:"zuno-manifest",stage:/^(identity|manifest-\d+)$/.test(e.message)?e.message:e.name}));
    if (prior) return prior;
    throw Error("version");
  }
}

export function bytes(value,size) {
  const m = /^bytes=(\d*)-(\d*)$/i.exec(value.trim());
  if (!m || (!m[1] && !m[2])) return null;
  const start = m[1] ? Number(m[1]) : Math.max(0,size-Number(m[2]));
  const end = m[1] && m[2] ? Math.min(Number(m[2]),size-1) : size-1;
  return start <= end && start < size ? [start,end] : null;
}

async function download(req, item) {
  const {size,versionName,versionCode,sha256,file} = item;
  const etag = '"' + sha256 + '"';
  const headers = {...BASE,"Content-Type":"application/vnd.android.package-archive",
    "Content-Disposition":'attachment; filename="ZUNO-' + versionName + '.apk"',
    "Content-Length":String(size),"Accept-Ranges":"bytes","ETag":etag,
    "X-Zuno-Version":versionName,"X-Zuno-Version-Code":String(versionCode),"X-SHA256":sha256};
  const range = req.headers.get("Range");
  const guard = req.headers.get("If-Range");
  const part = range && (!guard || guard === etag) && req.method === "GET";
  const send = {"User-Agent":"ZUNO-Android-Distribution", "Accept-Encoding":"identity"};
  if (part) {
    const pair = bytes(range,size);
    if (!pair) return new Response(null,{status:416,headers:{...BASE,"Content-Range":"bytes */"+size}});
    const [a,b] = pair;
    send.Range = "bytes=" + a + "-" + b;
    headers["Content-Length"] = String(b-a+1);
    headers["Content-Range"] = "bytes " + a + "-" + b + "/" + size;
  }
  if (req.method === "HEAD") return new Response(null,{headers});
  // Reconstruction locale. Les en-têtes et cookies clients ne sont jamais relayés.
  const path = "https://github.com/" + REPO + "/releases/download/zuno-download-" +
    versionName + "-" + versionCode + "/" + file;
  let upstream = await fetch(path,{headers:send,redirect:"manual",cache:"no-store"});
  if ([301,302,303,307,308].includes(upstream.status)) {
    const next = new URL(upstream.headers.get("location"));
    await upstream.body?.cancel();
    if (next.protocol !== "https:" || !["release-assets.githubusercontent.com",
        "objects.githubusercontent.com","github-releases.githubusercontent.com"].includes(next.host))
      throw Error("origin");
    upstream = await fetch(next.href,{headers:send,redirect:"manual",cache:"no-store"});
  }
  if (upstream.status !== (part ? 206 : 200) ||
      (upstream.headers.has("content-length") && upstream.headers.get("content-length") !== headers["Content-Length"]) ||
      (part && upstream.headers.get("content-range") !== headers["Content-Range"]) ||
      /text\/html/i.test(upstream.headers.get("content-type") || "")) {
    await upstream.body?.cancel();
    throw Error("asset-" + upstream.status);
  }
  return new Response(upstream.body,{status:upstream.status,headers});
}

export default {
  async fetch(req,env,ctx) {
    const url = new URL(req.url);
    if (url.hostname !== HOST || !["/","/zuno.apk","/latest.json","/zuno.apk.sha256"].includes(url.pathname))
      return new Response(null,{status:404,headers:BASE});
    if (!["GET","HEAD"].includes(req.method)) return new Response(null,{status:405,headers:{...BASE,Allow:"GET, HEAD"}});
    if (url.protocol === "http:") return Response.redirect("https://"+HOST+url.pathname,301);
    try {
      const item = await current(ctx);
      if (url.pathname === "/latest.json") return Response.json({...item,url:"https://"+HOST+"/zuno.apk"},{headers:BASE});
      if (url.pathname === "/zuno.apk.sha256") return new Response(item.sha256+"  ZUNO-"+item.versionName+".apk\n",{headers:BASE});
      return await download(req,item);
    } catch (e) {
      console.error(JSON.stringify({event:"zuno-unavailable",stage:/^(asset-\d+|version|origin)$/.test(e.message)?e.message:"upstream"}));
      return new Response("ZUNO temporarily unavailable", {status:503,headers:{...BASE,"Retry-After":"60"}});
    }
  }
};
