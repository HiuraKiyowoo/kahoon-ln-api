#!/usr/bin/env python3
"""Kahoon LN API generator — sumber archtranslation.com (Archives Novel).

Mengambil data publik situs lalu menulis JSON ternormalisasi ke data/:
  catalog.json     katalog semua novel (dari WP REST archnovel/v1/novels)
  volumes/*.json   struktur volume + chapter per novel (/api/novels/{slug}/volumes)
  latest.json      300 update chapter terbaru (dari sitemap-chapters, diperkaya judul)
  leaderboard.json novel terlaris mingguan + bulanan

Prinsip: hanya field yang benar-benar dikirim API asal yang ditulis.
Chapter content TIDAK dimirror (14k+ bab) — aplikasi mengambil on-demand
dari asal via RSC.
"""
import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

BASE = "https://archtranslation.com"
UA = ("Mozilla/5.0 (Linux; Android 14; SM-A536E) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0.0.0 Mobile Safari/537.36")
ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"

STATUS_MAP = {
    "completed": "Completed",
    "complete": "Completed",
    "ongoing": "Ongoing",
    "new": "New",
    "dropped": "Dropped",
}


def fetch_json(url, tries=3):
    req = urllib.request.Request(url, headers={
        "User-Agent": UA,
        "Accept": "application/json,*/*;q=0.8",
        "Referer": BASE + "/",
    })
    last = None
    for i in range(tries):
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.loads(r.read().decode("utf-8"))
        except Exception as e:  # retry singkat untuk 429/5xx/timeout
            last = e
            time.sleep(2 * (i + 1))
    raise RuntimeError(f"gagal fetch {url}: {last}")


def canon_status(s):
    return STATUS_MAP.get(str(s or "").strip().lower(), s)


def absolutize(u):
    if not u:
        return None
    if u.startswith("http"):
        return u
    return BASE + (u if u.startswith("/") else "/" + u)


def norm_novel(n):
    latest = n.get("latestChapter") or {}
    return {
        "id": n.get("id"),
        "slug": n.get("slug"),
        "title": n.get("title"),
        "author": n.get("author"),
        "genres": n.get("genres") or [],
        "isAdult": bool(n.get("isAdult")),
        "synopsis": n.get("synopsis") or "",
        "synopsisTruncated": len(n.get("synopsis") or "") >= 180,
        "coverImage": absolutize(n.get("coverImage")),
        "status": canon_status(n.get("status")),
        "storyStatus": n.get("storyStatus"),
        "releaseYear": n.get("releaseYear") or n.get("release"),
        "country": n.get("country"),
        "format": n.get("format"),
        "translationQuality": n.get("translationQuality"),
        "aiTransparency": n.get("aiTransparency"),
        "rating": n.get("rating"),
        "views": n.get("views"),
        "rawViews": n.get("rawViews"),
        "weekViews": n.get("weekViews"),
        "bookmarkCount": n.get("bookmarkCount"),
        "latestChapter": {
            "id": latest.get("id"),
            "title": latest.get("title"),
            "chapterNumber": latest.get("chapterNumber"),
            "releasedAt": latest.get("releasedAt"),
            "releasedAtRaw": latest.get("releasedAtRaw"),
        } if latest else None,
    }


def norm_articles(arts):
    return [{
        "id": a.get("id"),
        "title": a.get("title"),
        "category": a.get("category"),
        "imageUrl": absolutize(a.get("imageUrl")),
        "caption": a.get("caption"),
        "uploaderId": a.get("uploaderId"),
        "uploaderName": a.get("uploaderName"),
        "createdAt": a.get("createdAt"),
    } for a in arts]


def write_json(path, obj, indent=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=indent)


def main():
    only = sys.argv[1] if len(sys.argv) > 1 else None  # slug tunggal utk tes

    # 1) Katalog
    raw = fetch_json(f"{BASE}/wp-json/archnovel/v1/novels")
    catalog = [norm_novel(n) for n in raw]
    print(f"catalog: {len(catalog)} novel")
    write_json(DATA / "catalog.json", {
        "schemaVersion": 1,
        "source": "archtranslation",
        "count": len(catalog),
        "novels": catalog,
    }, indent=1)

    by_slug = {n["slug"]: n for n in catalog}
    chapter_titles = {}  # (novelSlug, chapterSlug) -> title, utk latest.json

    # 2) Volumes per novel (+ arts bila ada isi)
    slugs = [only] if only else [n["slug"] for n in catalog]
    for i, slug in enumerate(slugs, 1):
        try:
            v = fetch_json(f"{BASE}/api/novels/{slug}/volumes")
        except Exception as e:
            print(f"  ! volumes {slug}: {e}", file=sys.stderr)
            continue
        vols = []
        for vol in v.get("volumes") or []:
            chs = []
            for ch in vol.get("chapters") or []:
                chs.append({
                    "id": ch.get("id"),
                    "slug": ch.get("slug"),
                    "title": ch.get("title"),
                    "subTitle": ch.get("subTitle"),
                    "chapterNumber": ch.get("chapterNumber"),
                    "sort": ch.get("sort"),
                    "releaseDate": ch.get("releaseDate"),
                    "releasedAt": ch.get("releasedAt"),
                    "quality": ch.get("quality"),
                    "isFree": ch.get("isFree"),
                })
                chapter_titles[(slug, ch.get("slug"))] = ch.get("title")
            vols.append({
                "id": vol.get("id"),
                "volumeName": vol.get("volumeName"),
                "volumeIndex": vol.get("volumeIndex"),
                "chapters": chs,
            })
        out = {
            "schemaVersion": 1,
            "slug": slug,
            "title": v.get("title") or (by_slug.get(slug) or {}).get("title"),
            "format": v.get("format") or (by_slug.get(slug) or {}).get("format"),
            "volumes": vols,
        }
        # Arts hanya bila situs punya isi (mayoritas kosong — hindari file sampah)
        try:
            ar = fetch_json(f"{BASE}/wp-json/archnovel/v1/novels/{slug}/arts")
            if ar.get("total"):
                out["arts"] = norm_articles(ar.get("arts") or [])
        except Exception:
            pass
        write_json(DATA / "volumes" / f"{slug}.json", out)
        if i % 25 == 0 or only:
            print(f"  volumes {i}/{len(slugs)}")

    if only:
        print("mode tes slug tunggal — latest & leaderboard dilewati")
        return

    # 3) Indeks update terbaru (300 terakhir dari sitemap-chapters)
    entries = fetch_json(f"{BASE}/wp-json/archnovel/v1/sitemap-chapters")
    entries.sort(key=lambda e: e.get("d") or "", reverse=True)
    latest = []
    for e in entries[:300]:
        novel = by_slug.get(e["n"]) or {}
        latest.append({
            "novelSlug": e["n"],
            "novelTitle": novel.get("title"),
            "coverImage": novel.get("coverImage"),
            "chapterSlug": e["c"],
            "chapterTitle": chapter_titles.get((e["n"], e["c"])),
            "releasedAtRaw": e["d"],
        })
    write_json(DATA / "latest.json", {
        "schemaVersion": 1, "source": "archtranslation", "updates": latest,
    }, indent=1)
    print(f"latest: {len(latest)} entri (total indeks asal: {len(entries)})")

    # 4) Leaderboard novel mingguan + bulanan
    lb = {"schemaVersion": 1, "source": "archtranslation"}
    for period in ("weekly", "monthly"):
        rows = fetch_json(f"{BASE}/wp-json/archnovel/v1/leaderboard/novels?period={period}")
        lb[period] = [{
            "id": r.get("id"), "slug": r.get("slug"), "title": r.get("title"),
            "coverImage": absolutize(r.get("coverImage")),
            "genres": r.get("genres") or [], "isAdult": bool(r.get("isAdult")),
            "status": canon_status(r.get("status")), "rating": r.get("rating"),
            "views": r.get("views"), "rawViews": r.get("rawViews"),
            "period": r.get("period"),
        } for r in rows]
        print(f"leaderboard {period}: {len(rows)}")
    write_json(DATA / "leaderboard.json", lb, indent=1)
    print("selesai.")


if __name__ == "__main__":
    main()
