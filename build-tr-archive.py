#!/usr/bin/env python3
"""Append newly published Substack essays to tr-archive.json.

Only essays belong here. Announcements, calls for papers, pre-order notices,
life updates, and podcast appearances are listed under "excluded" in the JSON
and are never re-added. To drop a future post, move its URL into that list.

Substack's RSS feed only exposes the 20 most recent posts, so anything older
disappears from the feed permanently. This keeps a durable, version-controlled
copy. Run daily by .github/workflows/tr-archive.yml.
"""
import json, re, html, sys, urllib.request, urllib.error, urllib.parse
from datetime import datetime, timezone

API = "https://traditionandrenewal.substack.com/api/v1/archive?sort=new&limit=20"
# Dec 2026: Substack now rejects limit above 20 with a 400 (the archive went stale Nov 12 because of it).
# Nov 2026: Substack dropped offset paging (offset is now rejected with a 400)
# and wraps results as {"posts": [...], "nextCursor": "..."}; page with &cursor=.
PATH = "tr-archive.json"

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/129.0 Safari/537.36",
    "Accept": "application/json, */*",
}

def fetch(url):
    """Try Substack directly. It blocks GitHub's runners (403), so on a block
    retry through the r.jina.ai reader, which returns the raw response body."""
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=HEADERS), timeout=30) as r:
            return r.read()
    except urllib.error.HTTPError as e:
        if e.code not in (403, 429):
            raise
        print(f"direct fetch got {e.code}, retrying via r.jina.ai")
    req = urllib.request.Request("https://r.jina.ai/" + url, headers={"X-Return-Format": "text"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read()

def _norm(t):
    return re.sub(r"[^a-z0-9]+", "", (t or "").lower())

def clean(s, n=280):
    s = re.sub(r"<[^>]+>", " ", s or "")
    s = html.unescape(s)
    s = re.sub(r"\s+", " ", s).strip()
    return (s[:n].rsplit(" ", 1)[0] + "\u2026") if len(s) > n else s

def main():
    posts, cursor, pages = [], None, 0
    try:
        while True:
            url = API + ("&cursor=" + urllib.parse.quote(cursor) if cursor else "")
            data = json.loads(fetch(url))
            if isinstance(data, list):          # older response shape
                batch, cursor = data, None
            else:
                batch, cursor = data.get("posts") or [], data.get("nextCursor")
            posts += batch
            pages += 1
            if not batch or not cursor or pages > 60:
                break
    except urllib.error.HTTPError as e:
        if e.code == 400:
            # a 400 means Substack changed what it accepts; fail loudly so the run shows red
            print(f"Substack rejected the request ({e}); the request format needs updating")
            return 1
        print(f"could not reach Substack ({e}); archive left as is")
        return 0
    except Exception as e:
        print(f"could not reach Substack ({e}); archive left as is")
        return 0

    data = json.load(open(PATH, encoding="utf-8"))
    entries = data["entries"]
    known = {(e.get("url") or "").split("?")[0] for e in entries}
    # announcements, promos, and media appearances deliberately kept out of the archive
    excluded = {(u or "").split("?")[0] for u in data.get("excluded", [])}
    known |= excluded
    known |= {(a.get("url") or "").split("?")[0]
              for e in entries for a in e.get("also_at", [])}
    titles = {_norm(e["title"]): e for e in entries}

    added = 0
    for p in posts:
        link = (p.get("canonical_url") or "").split("?")[0]
        title_now = (p.get("title") or "").strip()
        date_str = (p.get("post_date") or "")[:10]
        if not link or link in known or not date_str:
            continue
        if title_now.lower() == "test":
            continue
        prior = titles.get(_norm(title_now))
        if prior is not None:
            # published elsewhere first — record the cross-post rather than duplicating
            prior.setdefault("also_at", []).append(
                {"venue": "Tradition & Renewal", "url": link})
            known.add(link)
            added += 1
            continue
        entries.append({
            "title": title_now,
            "url": link,
            "date": date_str,
            "venue": "Tradition & Renewal",
            "sections": [],
            "excerpt": clean(p.get("subtitle") or ""),
        })
        known.add(link)
        titles[_norm(title_now)] = entries[-1]
        added += 1

    if not added:
        print("no new essays")
        return 0

    entries.sort(key=lambda e: e["date"], reverse=True)
    data["updated"] = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    data["entries"] = entries
    with open(PATH, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1, ensure_ascii=False)
        f.write("\n")
    print(f"added {added} essay(s); archive now {len(entries)}")
    return 0

if __name__ == "__main__":
    sys.exit(main())
