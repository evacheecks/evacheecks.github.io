#!/usr/bin/env python3
"""
Read-only inbound lead monitor for Reddit RSS/JSON feeds (r/forhire, r/smallbusiness,
r/excel, r/restaurateur, r/Barbershop).
Strictly read-only: never posts, comments, or sends messages.
Filters for [Hiring] or help-request posts matching Eva Cheeks' two tracks:
  1. One-page websites for restaurants, cafes, salons, and barbershops ($50-$120)
  2. ACCA/CFA B2B Excel COGS, bookkeeping, cash ledger, or commission trackers ($35-$125)
"""
import argparse
import json
import re
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

SUBREDDITS = ["forhire", "excel", "smallbusiness", "restaurateur"]
KEYWORDS_WEB = re.compile(r"\b(website|landing page|one[- ]page|menu page|restaurant site|cafe site|salon site|barber)\b", re.I)
KEYWORDS_FIN = re.compile(r"\b(excel|spreadsheet|google sheet|bookkeeping|cogs|recipe cost|cash flow|ledger|commission tracker|financial model)\b", re.I)
HIRING_TAG = re.compile(r"\[hiring\]|looking for|need help with|anyone build|recommend a", re.I)
FORBID_TAG = re.compile(r"^\[for hire\]", re.I)


import urllib.parse
import xml.etree.ElementTree as ET


def fetch_subreddit(sub: str, limit: int = 25) -> list:
    ua = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
    # 1. Try Reddit JSON
    json_url = f"https://www.reddit.com/r/{sub}/new.json?limit={limit}"
    req = urllib.request.Request(json_url, headers={"User-Agent": ua, "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            return [c["data"] for c in data.get("data", {}).get("children", [])]
    except Exception as json_err:
        # 2. Try Reddit RSS
        rss_url = f"https://www.reddit.com/r/{sub}/new/.rss?limit={limit}"
        req_rss = urllib.request.Request(rss_url, headers={"User-Agent": ua})
        try:
            with urllib.request.urlopen(req_rss, timeout=10) as resp:
                root = ET.fromstring(resp.read().decode("utf-8", errors="replace"))
                ns = {"atom": "http://www.w3.org/2005/Atom"}
                posts = []
                for entry in root.findall("atom:entry", ns):
                    t = (entry.findtext("atom:title", "", ns) or "").strip()
                    c = (entry.findtext("atom:content", "", ns) or "").strip()
                    link_el = entry.find("atom:link", ns)
                    href = link_el.attrib.get("href", "") if link_el is not None else ""
                    permalink = urllib.parse.urlparse(href).path
                    posts.append({"title": t, "selftext": re.sub(r"<[^>]+>", " ", c), "permalink": permalink, "created_utc": 0})
                if posts:
                    return posts
        except Exception:
            pass
        # 3. Fallback to DuckDuckGo site search for [Hiring] leads
        try:
            q = f'site:reddit.com/r/{sub} ("Hiring" OR "looking for") ("website" OR "excel" OR "spreadsheet")'
            ddg_url = "https://html.duckduckgo.com/html/?q=" + urllib.parse.quote_plus(q)
            req_ddg = urllib.request.Request(ddg_url, headers={"User-Agent": ua})
            with urllib.request.urlopen(req_ddg, timeout=12) as resp:
                html = resp.read().decode("utf-8", errors="replace")
            posts = []
            for m in re.finditer(r'<a[^>]+class="result__a"[^>]+href="([^"]+)"[^>]*>(.*?)</a>', html, flags=re.S | re.I):
                href = m.group(1)
                if "uddg=" in href:
                    qs = urllib.parse.parse_qs(urllib.parse.urlparse(href).query)
                    href = qs.get("uddg", [href])[0]
                if f"reddit.com/r/{sub}/" not in href.lower():
                    continue
                title = re.sub(r"<[^>]+>", " ", m.group(2)).strip()
                posts.append({"title": title, "selftext": "", "permalink": urllib.parse.urlparse(href).path, "created_utc": 0})
            if posts:
                return posts
        except Exception:
            pass
        return [{"_error": f"r/{sub}: {json_err} (RSS and search fallback returned 0)"}]


def main():
    ap = argparse.ArgumentParser(description="Read-only inbound lead watcher for Reddit feeds.")
    ap.add_argument("--out", default="", help="Optional markdown output file")
    args = ap.parse_args()

    matches = []
    errors = []
    for sub in SUBREDDITS:
        posts = fetch_subreddit(sub)
        for p in posts:
            if "_error" in p:
                errors.append(p["_error"])
                continue
            title = p.get("title", "")
            selftext = p.get("selftext", "")
            if FORBID_TAG.search(title):
                continue
            blob = f"{title}\n{selftext}"
            track = None
            if KEYWORDS_WEB.search(blob) and (sub != "forhire" or HIRING_TAG.search(blob)):
                track = "Web ($50-$120)"
            elif KEYWORDS_FIN.search(blob) and (sub != "forhire" or HIRING_TAG.search(blob)):
                track = "Excel/Finance ($35-$125)"
            if track:
                ts = p.get("created_utc", 0)
                created = datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%d %H:%MZ") if ts else "search-hit"
                matches.append({
                    "subreddit": f"r/{sub}",
                    "track": track,
                    "title": title.replace("|", "/"),
                    "url": f"https://www.reddit.com{p.get('permalink', '')}",
                    "created": created,
                })

    lines = [
        "# Inbound Lead Digest (Read-Only)",
        f"- **Scanned (UTC)**: `{datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')}`",
        f"- **Matches Found**: `{len(matches)}`",
        "",
        "| Subreddit | Track | Created (UTC) | Title | URL |",
        "|---|---|---|---|---|",
    ]
    for m in matches:
        lines.append(f"| `{m['subreddit']}` | **{m['track']}** | `{m['created']}` | {m['title'][:80]} | {m['url']} |")
    if errors:
        lines.extend(["", "## Feed Notes", *[f"- {e}" for e in errors]])

    out_text = "\n".join(lines) + "\n"
    if args.out:
        Path(args.out).write_text(out_text, encoding="utf-8")
        print(f"Wrote digest ({len(matches)} matches) to {args.out}")
    else:
        print(out_text)


if __name__ == "__main__":
    main()
