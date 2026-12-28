"""List the Spanish texts the English pages still show (#161).

Loads the example data in a throwaway database, signs in as every example
NGO member and volunteer, follows every link of the web pages (GET only, at
most --max pages) with ?lang=en and prints each text that still looks
Spanish, most frequent first, with one page where it shows.

    python scripts/i18n_missing.py [--max 400]
"""
from __future__ import annotations

import argparse
import collections
import html
import os
import re
import sys
import tempfile
from urllib.parse import urljoin, urlparse

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from fastapi.testclient import TestClient  # noqa: E402

from minga import i18n  # noqa: E402
from minga.api import create_app  # noqa: E402
from minga.db import Database  # noqa: E402
from minga.demo_data import seed, seed_workspace  # noqa: E402
from minga.platform import Platform  # noqa: E402

SKIP = ("/logout", "/salir", "/file/", "/download", "/export", ".pdf", ".csv", ".json", "/assets/")


def crawl(http: TestClient, starts: list[str], limit: int, seen: set, out: collections.Counter, where: dict):
    queue = list(starts)
    while queue and len(seen) < limit:
        path = queue.pop(0)
        key = re.sub(r"[0-9a-f]{16,}", "ID", path)
        if path in seen or any(s in path for s in SKIP):
            continue
        seen.add(path)
        r = http.get(path + ("&" if "?" in path else "?") + "lang=en")
        if r.status_code != 200 or not r.headers.get("content-type", "").startswith("text/html"):
            continue
        for t in i18n.spanish_left(r.text):
            out[t] += 1
            where.setdefault(t, key)
        for href in re.findall(r'href="([^"#]+)"', r.text):
            href = html.unescape(href)
            u = urlparse(urljoin("http://testserver" + path, href))
            if u.netloc == "testserver" and not u.query.startswith("lang="):
                queue.append(u.path + (f"?{u.query}" if u.query else ""))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--max", type=int, default=400)
    args = ap.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        p = Platform(Database(os.path.join(tmp, "m.db")))
        p.bootstrap_admin()
        logins = seed(p)["logins"]
        seed_workspace(p)
        out: collections.Counter = collections.Counter()
        where: dict = {}
        seen: set = set()
        anon = TestClient(create_app(p, cookie_secure=False))
        crawl(anon, ["/", "/ngo/login", "/approve/login", "/alta", "/ngo/alta"], args.max, seen, out, where)
        for x in logins:
            http = TestClient(create_app(p, cookie_secure=False))
            area = "/ngo" if x["area"] == "ONG" else "/approve"
            http.post(f"{area}/login", data={"login": x["login"], "password": x["password"]})
            crawl(http, [area], args.max, set(), out, where)
        for t, n in out.most_common():
            print(f"{n:4d}  {where[t]:40s}  {t}")
        print(f"\n{len(out)} texts still in Spanish", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
