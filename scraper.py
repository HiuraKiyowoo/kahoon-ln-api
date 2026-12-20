#!/usr/bin/env python3
"""Kahoon LN API generator - multi-source.

Sumber:
  archtranslation.com  katalog/volume/latest/leaderboard lewat WP REST + API internal
  litenovel.id         katalog/volume/latest lewat WP REST + halaman series

Output ternormalisasi di data/:
  catalog.json     katalog gabungan (dedupe judul, satu sumber utama per novel)
  volumes/*.json   struktur volume + chapter per novel
  latest.json      update chapter terbaru dari kedua sumber
  leaderboard.json leaderboard archtranslation (litenovel tidak punya views)
  sources.json     peta slug -> sumber (dipakai app untuk ambil isi chapter)

Prinsip: hanya field yang benar-benar dikirim sumber yang ditulis.
Chapter content TIDAK dimirror - aplikasi mengambil on-demand dari sumber asal.
"""
import argparse
import html as htmlmod
import json
import re
import shutil
import sys
import time
import unicodedata
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
COVERS_FILE = ROOT / "config" / "covers.json"

ARCH_BASE = "https://archtranslation.com"
LIT_BASE = "https://litenovel.id"
LIT_TZ = timezone(timedelta(hours=7))  # gmt_offset situs litenovel = +7
UA = ("Mozilla/5.0 (Linux; Android 14; SM-A536E) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/130.0 Mobile Safari/537.36")

STATUS_MAP = {
    "completed": "Completed",
    "complete": "Completed",
    "ongoing": "Ongoing",
    "new": "New",
    "dropped": "Dropped",
}

COUNTRY_CODES = {
    "jepang": "JP", "japan": "JP",
    "korea": "KR", "korea selatan": "KR", "south korea": "KR",
    "tiongkok": "CN", "cina": "CN", "china": "CN",
    "indonesia": "ID",
    "inggris": "EN", "england": "EN", "united kingdom": "EN",
    "amerika serikat": "US", "usa": "US", "united states": "US",
}


# --------------------------------------------------------------------------- HTTP

def http_get(url, headers=None, tries=3, accept="*/*"):
    h = {"User-Agent": UA, "Accept": accept}
    if headers:
        h.update(headers)
    req = urllib.request.Request(url, headers=h)
    last = None
    for i in range(tries):
        try:
            with urllib.request.urlopen(req, timeout=45) as r:
                return r.read().decode("utf-8", errors="replace")
        except Exception as e:  # retry singkat untuk 429/5xx/timeout
            last = e
            time.sleep(2 * (i + 1))
    raise RuntimeError(f"gagal fetch {url}: {last}")


def fetch_json(url, headers=None, tries=3):
    body = http_get(url, headers, tries, accept="application/json,*/*;q=0.8")
    return json.loads(body)


def fetch_text(url, headers=None, tries=3):
    return http_get(url, headers, tries, accept="text/html,*/*;q=0.8")


# --------------------------------------------------------------------------- helpers

def clean_text(raw):
    """HTML fragment -> teks rapi (baris baru dipertahankan untuk sinopsis)."""
    s = re.sub(r"(?is)<br\s*/?>", "\n", raw or "")
    s = re.sub(r"(?is)</p\s*>", "\n\n", s)
    s = re.sub(r"(?is)<[^>]+>", "", s)
    s = htmlmod.unescape(s)
    lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in s.splitlines()]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def one_line(raw):
    return re.sub(r"\s+", " ", clean_text(raw)).strip()


def absolutize(url, base=None):
    if not url:
        return None
    if url.startswith("http"):
        return url
    b = base or ARCH_BASE
    return b + (url if url.startswith("/") else "/" + url)


def canon_status(s):
    return STATUS_MAP.get(str(s or "").strip().lower(), s)


def title_key(title):
    """Kunci dedupe: huruf/angka saja, lowercase, tanpa diakritik."""
    t = unicodedata.normalize("NFKD", title or "")
    t = "".join(c for c in t if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", "", t.casefold())


def load_volume_covers():
    """Peta slug -> {nomor volume: url cover} dari config/covers.json (sumber: cyanodex)."""
    if not COVERS_FILE.exists():
        return {}
    try:
        data = json.loads(COVERS_FILE.read_text(encoding="utf-8"))
    except Exception as e:
        print(f"  ! covers: gagal baca {COVERS_FILE}: {e}", file=sys.stderr)
        return {}
    return data if isinstance(data, dict) else {}


def volume_number(vol):
    m = re.search(r"(\d+)", vol.get("volumeName") or "")
    if m:
        return int(m.group(1))
    vi = vol.get("volumeIndex")
    if isinstance(vi, int) and vi > 0:
        return vi
    return None


def apply_volume_covers(book, cover_map):
    entry = cover_map.get(book.get("slug") or "") or {}
    covers = entry.get("covers") or {}
    if not covers:
        return
    for vol in book.get("volumes") or []:
        num = volume_number(vol)
        if num is None:
            continue
        url = covers.get(str(num))
        if url:
            vol["coverUrl"] = url


def write_json(path, obj, indent=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=indent)


# --------------------------------------------------------------------------- archtranslation

def norm_arch_novel(n):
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
        "coverImage": absolutize(n.get("coverImage"), ARCH_BASE),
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
        "source": "archtranslation",
    }


def norm_arch_articles(arts):
    return [{
        "id": a.get("id"),
        "title": a.get("title"),
        "category": a.get("category"),
        "imageUrl": absolutize(a.get("imageUrl"), ARCH_BASE),
        "caption": a.get("caption"),
        "uploaderId": a.get("uploaderId"),
        "uploaderName": a.get("uploaderName"),
        "createdAt": a.get("createdAt"),
    } for a in arts]


def arch_volumes(slug):
    """Volume archtranslation ternormalisasi + daftar (chapterSlug -> title)."""
    v = fetch_json(f"{ARCH_BASE}/api/novels/{slug}/volumes")
    vols = []
    chapter_titles = {}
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
            chapter_titles[ch.get("slug")] = ch.get("title")
        vols.append({
            "id": vol.get("id"),
            "volumeName": vol.get("volumeName"),
            "volumeIndex": vol.get("volumeIndex"),
            "chapters": chs,
        })
    return {
        "schemaVersion": 1,
        "slug": slug,
        "source": "archtranslation",
        "title": v.get("title"),
        "format": v.get("format"),
        "volumes": vols,
    }, chapter_titles


# --------------------------------------------------------------------------- litenovel

LIT_MARKERS = re.compile(
    r"(Volume\s*\d+|\bBab\b|\bChapter\b|\bProlog(?:ue)?\b|\bEpilog(?:ue)?\b|"
    r"\bAfterword\b|\bKata Penutup\b|\bIlustrasi\b|\bColored Illustrations?\b|"
    r"\bInterlude\b|\bSide Story\b|\bBonus\b|\bEdisi Khusus\b|\bBab Terakhir\b|\bTamat\b)",
    re.I,
)


def parse_lit_series_page(page, series_slug):
    title_m = re.search(r'<div class="series-titlex"><h2>(.*?)</h2>', page, re.S)
    if not title_m:
        return None
    title = one_line(title_m.group(1))
    alt_m = re.search(r'<div class="series-titlex"><h2>.*?</h2>\s*<span>(.*?)</span>', page, re.S)
    alt_title = one_line(alt_m.group(1)) if alt_m else ""
    cover_m = re.search(r'<div class="series-thumb">\s*<img src="([^"]+)"', page, re.S)
    cover = cover_m.group(1).strip() if cover_m else ""
    # Cover sakuranovel.id selalu 403 dari klien biasa; kosongkan supaya app tidak meminta gambar mati.
    if "sakuranovel.id" in cover:
        cover = ""
    type_m = re.search(r'class="type ([^"]+)"[^>]*>([^<]+)<', page)
    status_m = re.search(r'class="status ([^"]+)"[^>]*>([^<]+)<', page)
    rating_m = re.search(r'itemprop="ratingValue">([^<]+)<', page)
    best_m = re.search(r'itemprop="bestRating" content="([^"]+)"', page)
    bookmarks_m = re.search(r'data-favoritecount="(\d+)"', page)
    info = {}
    for m in re.finditer(r"<li><b>(.*?)</b><span>(.*?)</span></li>", page, re.S):
        info[one_line(m.group(1))] = one_line(m.group(2))
    genres_m = re.search(r'<div class="series-genres">(.*?)</div>', page, re.S)
    genres = [one_line(g) for g in re.findall(r"<a [^>]*>(.*?)</a>", genres_m.group(1), re.S)] if genres_m else []
    syn_m = re.search(r'<div class="series-synops">(.*?)</div>\s*<div class="series-chapter"', page, re.S)
    synopsis = clean_text(syn_m.group(1)) if syn_m else ""
    cover = absolutize(cover, LIT_BASE) if cover else ""
    country_raw = info.get("Country", "")
    country = COUNTRY_CODES.get(country_raw.casefold(), country_raw) if country_raw else ""
    year_m = re.search(r"(\d{4})", info.get("Published", ""))
    status = one_line(status_m.group(2)) if status_m else ""
    rating = None
    if rating_m:
        try:
            value = float(rating_m.group(1).replace(",", "."))
            best = float(best_m.group(1)) if best_m else 10.0
            rating = round(value * 5.0 / best, 2)  # skala 0-5 seperti archtranslation
        except ValueError:
            rating = None
    return {
        "id": None,  # diisi pemanggil (id seri)
        "slug": series_slug,
        "title": title,
        "altTitles": [alt_title] if alt_title else [],
        "author": info.get("Author", ""),
        "genres": genres,
        "isAdult": False,
        "synopsis": synopsis,
        "synopsisTruncated": False,
        "coverImage": cover,
        "status": canon_status(status),
        "storyStatus": canon_status(status),
        "releaseYear": year_m.group(1) if year_m else "",
        "country": country,
        "format": one_line(type_m.group(2)) if type_m else "",
        "translationQuality": None,
        "aiTransparency": None,
        "rating": rating,
        "views": None,
        "rawViews": 0,
        "weekViews": 0,
        "bookmarkCount": int(bookmarks_m.group(1)) if bookmarks_m else 0,
        "latestChapter": None,
        "source": "litenovel",
    }


def lit_posts(series_id):
    out = []
    page = 1
    while True:
        url = (f"{LIT_BASE}/wp-json/wp/v2/posts?seri={series_id}&per_page=100&page={page}"
               f"&orderby=date&order=asc&_fields=id,date,slug,title")
        chunk = fetch_json(url)
        if not isinstance(chunk, list) or not chunk:
            break
        out += chunk
        if len(chunk) < 100:
            break
        page += 1
    return out


def lit_display_title(raw, series_names):
    """Judul chapter litenovel: buang 'Bahasa Indonesia', awalan judul seri, token Volume."""
    t = one_line(raw)
    t = re.sub(r"(?:\s*[-–|:]\s*)?Bahasa Indonesia\s*$", "", t, flags=re.I).strip()
    # 1) buang awalan judul seri (cocok per-kata, toleran tanda baca)
    for name in sorted(series_names, key=len, reverse=True):
        words = re.findall(r"\w+", name)
        if not words:
            continue
        pat = r"^\W*" + r"\W+".join(re.escape(w) for w in words) + r"\W*"
        m = re.match(pat, t, re.I)
        if m:
            t = t[m.end():].strip()
            break
    # 2) buang apa pun sebelum penanda bab pertama
    m = LIT_MARKERS.search(t)
    if m and m.start() > 0:
        t = t[m.start():]
    return t.strip(" -–—|:,")


def lit_chapter_parts(raw_title, series_names):
    """(judul tampil, nomor bab) dari judul mentah litenovel."""
    t = lit_display_title(raw_title, series_names)
    num = ""
    vm = re.search(r"Volume\s*(\d+)", t, re.I)
    if vm:
        t = (t[:vm.start()] + t[vm.end():]).strip(" -–—|:,")
    m = re.search(r"\b(?:Bab|Chapter|Ch\.?)\s*([0-9]+(?:\.[0-9]+)?)", t, re.I)
    if m:
        num = m.group(1)
    elif re.search(r"\bProlog", t, re.I):
        num = "0"
    t = re.sub(r"^[:\-\u2013\u2014|\s]+", "", t)
    return t, num


def lit_iso_utc(raw):
    """'2025-04-12T05:45:40' (WIB) -> '2025-04-11T22:45:40Z'."""
    try:
        dt = datetime.fromisoformat(raw)
    except ValueError:
        return ""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=LIT_TZ)
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def lit_release_date(raw):
    """'2025-04-12T05:45:40' -> '2025-04-12 05:45:40' (format releaseDate arch)."""
    return raw.replace("T", " ")[:19]


def lit_volumes(series, posts):
    names = [series["title"]] + list(series.get("altTitles") or [])
    vols = {}
    ordered = sorted(posts, key=lambda p: p.get("date") or "")
    for idx, p in enumerate(ordered):
        raw_title = (p.get("title") or {}).get("rendered", "")
        display, num = lit_chapter_parts(raw_title, names)
        vm = re.search(r"Volume\s*(\d+)", raw_title, re.I)
        vol_idx = int(vm.group(1)) if vm else 0
        ch = {
            "id": str(p.get("id")),
            "slug": p.get("slug"),
            "title": display or one_line(raw_title),
            "subTitle": display,
            "chapterNumber": num,
            "sort": 0.0,
            "releaseDate": lit_release_date(p.get("date") or ""),
            "releasedAt": "",
            "quality": None,
            "isFree": True,
        }
        vols.setdefault(vol_idx, []).append(ch)
    out = []
    pos = 0
    for vol_idx in sorted(vols):
        chs = vols[vol_idx]
        for ch in chs:
            ch["sort"] = float(vol_idx * 100000 + pos)
            pos += 1
        out.append({
            "id": f"v{vol_idx}",
            "volumeName": f"Volume {vol_idx}" if vol_idx else "Chapter List",
            "volumeIndex": vol_idx,
            "chapters": chs,
        })
    return {
        "schemaVersion": 1,
        "slug": series["slug"],
        "source": "litenovel",
        "title": series["title"],
        "format": series.get("format") or "",
        "volumes": out,
    }


def latest_chapter_of(series, posts):
    if not posts:
        return None
    p = max(posts, key=lambda x: x.get("date") or "")
    names = [series["title"]] + list(series.get("altTitles") or [])
    display, num = lit_chapter_parts((p.get("title") or {}).get("rendered", ""), names)
    return {
        "id": p.get("slug"),
        "title": display,
        "chapterNumber": num,
        "releasedAt": "",
        "releasedAtRaw": lit_iso_utc(p.get("date") or ""),
    }


# --------------------------------------------------------------------------- dedupe

def dedupe_novels(entries):
    """Satu novel utama per judul; kunci = judul + judul alternatif yang dinormalisasi.

    entries: list dict dengan 'source' dan '_chapters' (jumlah bab).
    Return (primaries, dropped) - primaries membawa _altSources.
    """
    parent = list(range(len(entries)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    owner = {}
    for i, e in enumerate(entries):
        keys = {title_key(e.get("title"))}
        for alt in e.get("altTitles") or []:
            keys.add(title_key(alt))
        keys.discard("")
        for k in keys:
            if k in owner:
                union(i, owner[k])
            else:
                owner[k] = i

    # Slug yang sama persis di dua sumber = seri yang sama (sumber memakai romanisasi yang sama),
    # meski salah satu pihak menambahkan subjudul. Bukan fuzzy match: hanya kesamaan persis.
    slug_owner = {}
    for i, e in enumerate(entries):
        s = e.get("slug") or ""
        if not s:
            continue
        if s in slug_owner:
            union(i, slug_owner[s])
        else:
            slug_owner[s] = i

    groups = {}
    for i in range(len(entries)):
        groups.setdefault(find(i), []).append(i)

    primaries, dropped = [], []
    for members in groups.values():
        best = max(members, key=lambda i: (entries[i]["_chapters"], entries[i]["source"] == "archtranslation"))
        primary = entries[best]
        alts = []
        for i in members:
            if i == best:
                continue
            other = entries[i]
            dropped.append(other)
            alts.append({
                "source": other["source"],
                "slug": other["slug"],
                "title": other["title"],
                "chapters": other["_chapters"],
            })
        if alts:
            primary["altSources"] = alts
        primaries.append(primary)
    return primaries, dropped


# --------------------------------------------------------------------------- main

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--source", choices=["all", "archtranslation", "litenovel"], default="all")
    ap.add_argument("--slug", default=None, help="tes volume satu novel archtranslation")
    ap.add_argument("--out", default=str(DATA))
    args = ap.parse_args()
    out_dir = Path(args.out)
    do_arch = args.source in ("all", "archtranslation")
    do_lit = args.source in ("all", "litenovel")

    entries = []
    arch_vol_map = {}    # slug -> volumes json
    arch_ch_titles = {}  # slug -> {chapterSlug: title}
    arch_latest = []
    lit_vol_map = {}
    lit_latest = []

    # ---------------------------------------------------------------- archtranslation
    if do_arch:
        raw = fetch_json(f"{ARCH_BASE}/wp-json/archnovel/v1/novels",
                         {"Referer": ARCH_BASE + "/"})
        arch_catalog = [norm_arch_novel(n) for n in raw]
        print(f"archtranslation: {len(arch_catalog)} novel")
        slugs = [args.slug] if args.slug else [n["slug"] for n in arch_catalog]
        for i, slug in enumerate(slugs, 1):
            try:
                vol, ch_titles = arch_volumes(slug)
            except Exception as e:
                print(f"  ! volumes {slug}: {e}", file=sys.stderr)
                continue
            try:
                ar = fetch_json(f"{ARCH_BASE}/wp-json/archnovel/v1/novels/{slug}/arts")
                if ar.get("total"):
                    vol["arts"] = norm_arch_articles(ar.get("arts") or [])
            except Exception:
                pass
            arch_vol_map[slug] = vol
            arch_ch_titles[slug] = ch_titles
            if i % 25 == 0 or args.slug:
                print(f"  volumes {i}/{len(slugs)}")
        for n in arch_catalog:
            vol = arch_vol_map.get(n["slug"])
            n["_chapters"] = sum(len(v["chapters"]) for v in vol["volumes"]) if vol else 0
            entries.append(n)

        if not args.slug:
            # latest archtranslation: 300 terakhir dari sitemap-chapters
            sm = fetch_json(f"{ARCH_BASE}/wp-json/archnovel/v1/sitemap-chapters")
            sm.sort(key=lambda e: e.get("d") or "", reverse=True)
            arch_by_slug = {n["slug"]: n for n in arch_catalog}
            for e in sm[:300]:
                novel = arch_by_slug.get(e["n"]) or {}
                arch_latest.append({
                    "novelSlug": e["n"],
                    "novelTitle": novel.get("title"),
                    "coverImage": novel.get("coverImage"),
                    "chapterSlug": e["c"],
                    "chapterTitle": arch_ch_titles.get(e["n"], {}).get(e["c"]),
                    "releasedAtRaw": e["d"],
                    "source": "archtranslation",
                })

    # ---------------------------------------------------------------- litenovel
    if do_lit:
        seri = fetch_json(f"{LIT_BASE}/wp-json/wp/v2/seri?per_page=100")
        print(f"litenovel: {len(seri)} seri")
        skipped = []
        for i, s in enumerate(seri, 1):
            sid = s.get("id")
            slug = s.get("slug") or ""
            try:
                page = fetch_text(f"{LIT_BASE}/series/{slug}/")
            except Exception as e:
                skipped.append((sid, slug, str(e)))
                continue
            series = parse_lit_series_page(page, slug)
            if series is None:
                skipped.append((sid, slug, "halaman tanpa series-titlex"))
                continue
            series["id"] = sid
            try:
                posts = lit_posts(sid)
            except Exception as e:
                print(f"  ! posts {sid} {slug}: {e}", file=sys.stderr)
                posts = []
            if not posts:
                skipped.append((sid, slug, "tanpa chapter"))
                continue
            series["_chapters"] = len(posts)
            series["latestChapter"] = latest_chapter_of(series, posts)
            if series["latestChapter"]:
                lc = series["latestChapter"]
                lit_latest.append({
                    "novelSlug": slug,
                    "novelTitle": series["title"],
                    "coverImage": series.get("coverImage"),
                    "chapterSlug": lc.get("id"),
                    "chapterTitle": lc.get("title"),
                    "releasedAtRaw": lc.get("releasedAtRaw"),
                    "source": "litenovel",
                })
            lit_vol_map[slug] = lit_volumes(series, posts)
            entries.append(series)
            if i % 20 == 0:
                print(f"  seri {i}/{len(seri)}")
        if skipped:
            print(f"  dilewati {len(skipped)} seri: {[(a, b, c[:40]) for a, b, c in skipped]}")

    if args.slug:
        # mode tes satu slug: tulis volume saja, jangan sentuh katalog gabungan
        if args.slug in arch_vol_map:
            apply_volume_covers(arch_vol_map[args.slug], load_volume_covers())
            write_json(out_dir / "volumes" / f"{args.slug}.json", arch_vol_map[args.slug])
            print("tulis volume", args.slug)
        return

    # ---------------------------------------------------------------- gabung + dedupe
    primaries, dropped = dedupe_novels(entries)
    primaries.sort(key=lambda n: (n.get("title") or "").casefold())
    print(f"gabungan: {len(entries)} -> {len(primaries)} novel ({len(dropped)} duplikat dilebur)")

    # latest hanya dari novel utama (chapter dari sumber yang dilebur tidak bisa dibuka)
    dropped_keys = {(d["source"], d["slug"]) for d in dropped}
    latest = [e for e in arch_latest + lit_latest if (e.get("source"), e.get("novelSlug")) not in dropped_keys]
    by_slug = {n["slug"]: n for n in primaries}
    for e in latest:
        n = by_slug.get(e.get("novelSlug"))
        if not n:
            continue
        e["novelSlug"] = n["slug"]
        e["novelTitle"] = n.get("title")
        e["coverImage"] = n.get("coverImage")

    def instant(raw):
        try:
            return datetime.fromisoformat((raw or "").replace("Z", "+00:00"))
        except ValueError:
            return datetime.min.replace(tzinfo=timezone.utc)

    latest.sort(key=lambda e: instant(e.get("releasedAtRaw")), reverse=True)

    catalog_out = []
    for n in primaries:
        n = dict(n)
        n.pop("_chapters", None)
        catalog_out.append(n)

    # ---------------------------------------------------------------- tulis data
    if args.source == "all":
        vols_dir = out_dir / "volumes"
        if vols_dir.exists():
            shutil.rmtree(vols_dir)

    cover_map = load_volume_covers()
    written = 0
    for n in primaries:
        slug = n["slug"]
        vol = arch_vol_map.get(slug) if n["source"] == "archtranslation" else lit_vol_map.get(slug)
        if vol:
            apply_volume_covers(vol, cover_map)
            write_json(out_dir / "volumes" / f"{slug}.json", vol)
            written += 1
    print(f"volumes: {written} file")

    write_json(out_dir / "catalog.json", {
        "schemaVersion": 2,
        "count": len(catalog_out),
        "sources": sorted({n["source"] for n in catalog_out}),
        "novels": catalog_out,
    }, indent=1)

    write_json(out_dir / "latest.json", {
        "schemaVersion": 2,
        "updates": latest,
    }, indent=1)
    print(f"latest: {len(latest)} entri")

    write_json(out_dir / "sources.json", {
        "schemaVersion": 1,
        "sources": {n["slug"]: n["source"] for n in catalog_out},
    }, indent=1)

    # leaderboard: archtranslation tetap satu-satunya sumber yang punya views
    lb = {"schemaVersion": 1}
    try:
        for period in ("weekly", "monthly"):
            rows = fetch_json(f"{ARCH_BASE}/wp-json/archnovel/v1/leaderboard/novels?period={period}")
            lb[period] = [{
                "id": r.get("id"), "slug": r.get("slug"), "title": r.get("title"),
                "coverImage": absolutize(r.get("coverImage"), ARCH_BASE),
                "genres": r.get("genres") or [], "isAdult": bool(r.get("isAdult")),
                "status": canon_status(r.get("status")), "rating": r.get("rating"),
                "views": r.get("views"), "rawViews": r.get("rawViews"),
                "period": r.get("period"),
            } for r in rows]
            print(f"leaderboard {period}: {len(rows)}")
    except Exception as e:
        print(f"  ! leaderboard: {e}", file=sys.stderr)
    write_json(out_dir / "leaderboard.json", lb, indent=1)
    print("selesai.")


if __name__ == "__main__":
    main()
