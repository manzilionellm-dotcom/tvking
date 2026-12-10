"""Publish the TV QA download at one exact HTTPS route on an existing domain."""
import hashlib
import json
import os
import time

import requests

hostname = "novatube.zuno8k.com"
path = "/max-qa.apk"
alias = f"https://{hostname}{path}"
target = "https://github.com/manzilionellm-dotcom/tvking/releases/download/novatube-max-tv-qa-download/NOVATUBE-MAX-TV-QA.apk"
worker = "novatube-max-qa-downloader"
expected = "e484dbb70ddafbd3308d6f7661d80231706d8b486448038afed840a9cf5bb45c"


def verified_public_download():
    with requests.get(alias, stream=True, timeout=(15, 60)) as response:
        if response.status_code != 200:
            return False
        digest = hashlib.sha256()
        for block in response.iter_content(1024 * 1024):
            digest.update(block)
        return digest.hexdigest() == expected


def main():
    if verified_public_download():
        print(f"Verified existing link: {alias} SHA256={expected}")
        return
    token = os.environ["CF_API_TOKEN"]
    account = os.environ["CF_ACCOUNT_ID"]
    if not token or not account:
        raise RuntimeError("The Worker deployment credentials are unavailable")
    api = requests.Session()
    api.headers["Authorization"] = f"Bearer {token}"

    def request(method, endpoint, **arguments):
        reply = api.request(method, f"https://api.cloudflare.com/client/v4{endpoint}", timeout=35, **arguments)
        data = reply.json()
        if not reply.ok or not data.get("success"):
            errors = [(err.get("code"), err.get("message")) for err in data.get("errors", [])]
            raise RuntimeError(f"Cloudflare {method} {reply.status_code}: {errors}")
        return data["result"]

    zones = request("GET", "/zones", params={"name": "zuno8k.com", "account.id": account})
    if len(zones) != 1 or zones[0]["account"]["id"] != account:
        raise RuntimeError("Cannot identify the account's zuno8k.com zone")
    route_api = f"/zones/{zones[0]['id']}/workers/routes"
    routes = request("GET", route_api)
    exact = [r for r in routes if r["pattern"] in {hostname + path, alias}]
    if exact and any(r.get("script") != worker for r in exact):
        raise RuntimeError("This exact path already belongs to another route")

    if not exact:
        # Keep the existing hostname's Worker and all its routes intact.
        scripts_api = f"/accounts/{account}/workers/scripts"
        existing = request("GET", scripts_api)
        if any(s["id"] == worker for s in existing):
            raise RuntimeError("The new Worker name already exists without the expected route")
        source = f"""export default {{
  async fetch(request) {{
    const url = new URL(request.url);
    if (url.hostname !== '{hostname}' || url.pathname !== '{path}') return new Response(null, {{status: 404}});
    if (!['GET', 'HEAD'].includes(request.method)) return new Response(null, {{status: 405}});
    return new Response(null, {{status: 302, headers: {{Location: '{target}', 'Cache-Control': 'no-store'}}}});
  }}
}};"""
        request("PUT", f"{scripts_api}/{worker}", files={
            "metadata": (None, json.dumps({"main_module": "download.js"}), "application/json"),
            "download.js": ("download.js", source, "application/javascript+module"),
        })
        request("POST", route_api, json={"pattern": alias, "script": worker})

    for attempt in range(10):
        if verified_public_download():
            print(f"Verified public APK: {alias} SHA256={expected}")
            return
        time.sleep(6)
    raise RuntimeError("The short route did not serve the expected APK in time")


if __name__ == "__main__":
    main()
