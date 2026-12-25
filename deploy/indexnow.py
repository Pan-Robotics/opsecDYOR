#!/usr/bin/env python3
"""Tell IndexNow search engines (Bing, Yandex, Seznam, Naver...) about every URL
in the CryptoOpsec sitemaps. Google does not use IndexNow: it reads the same
sitemaps through Search Console.

Stdlib only, so it runs with the system python3 on the VPS:
    python3 deploy/indexnow.py            # submit
    python3 deploy/indexnow.py --dry-run  # list what would be sent

The key is public by design: each host serves it at /<key>.txt (dyor:
web/public, cryptoopsec.com + apps.: OpsecSite client/public, bridge: public/),
which proves the submitter controls the host. Scheduled weekly after the DYOR
refresh (deploy/dyor-refresh.cron), when every token page has new scores.
"""
import json
import sys
import urllib.request
import xml.etree.ElementTree as ET
from collections import defaultdict
from urllib.parse import urlparse

KEY = "21bc91e0bc774a85e120c8c7d05f0842"
ENDPOINT = "https://api.indexnow.org/indexnow"
SITEMAPS = [
    "https://cryptoopsec.com/sitemap.xml",
    "https://dyor.cryptoopsec.com/sitemap.xml",
    "https://bridge.cryptoopsec.com/sitemap.xml",
]
UA = "cryptoopsec-indexnow/1.0"
NS = "{http://www.sitemaps.org/schemas/sitemap/0.9}"


def fetch(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read()


def urls_by_host() -> dict[str, list[str]]:
    hosts: dict[str, list[str]] = defaultdict(list)
    for sm in SITEMAPS:
        try:
            root = ET.fromstring(fetch(sm))
        except Exception as e:  # one broken sitemap must not block the others
            print(f"skip {sm}: {e}", file=sys.stderr)
            continue
        for loc in root.iter(f"{NS}loc"):
            u = (loc.text or "").strip()
            if u.startswith("https://"):
                host = urlparse(u).hostname or ""
                if u not in hosts[host]:
                    hosts[host].append(u)
    return hosts


def main() -> int:
    dry = "--dry-run" in sys.argv
    failed = 0
    for host, urls in sorted(urls_by_host().items()):
        if dry:
            print(f"{host}: {len(urls)} urls (dry run)")
            continue
        body = json.dumps({"host": host, "key": KEY, "keyLocation": f"https://{host}/{KEY}.txt", "urlList": urls}).encode()
        req = urllib.request.Request(ENDPOINT, data=body, method="POST",
                                     headers={"Content-Type": "application/json; charset=utf-8", "User-Agent": UA})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                print(f"{host}: {len(urls)} urls -> HTTP {r.status}")
        except urllib.error.HTTPError as e:
            failed += 1
            print(f"{host}: {len(urls)} urls -> HTTP {e.code} {e.read()[:200]!r}", file=sys.stderr)
        except Exception as e:
            failed += 1
            print(f"{host}: {e}", file=sys.stderr)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
