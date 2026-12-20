# Kahoon LN API

JSON ternormalisasi untuk fitur Light Novel aplikasi Kahoon.
Di-generate terjadwal oleh GitHub Actions (`update.yml`, tiap 3 jam) dengan
`scraper.py` dari sumber publik berikut:

## Sumber

| ID | Situs | Metode |
|---|---|---|
| `archtranslation` | https://archtranslation.com | WP REST `archnovel/v1` + Next API `volumes` |

## File data

- `config/sources.json` — registry sumber (base URL, pola file, arah fetch chapter)
- `config/covers.json` — peta cover volume (slug → nomor volume → URL) hasil pencocokan judul di cyanodex; diterapkan `scraper.py` ke tiap `data/volumes/*.json` sebagai `coverUrl` agar tidak hilang saat scrape ulang
- `data/catalog.json` — semua novel: judul, penulis, genre, cover, status, rating, views, latestChapter. Sinopsis di sini kepotong 180 karakter dari asal (`synopsisTruncated: true`); versi penuh diambil aplikasi on-demand dari halaman detail asal.
- `data/volumes/{slug}.json` — struktur volume + chapter per novel (`id, slug, title, subTitle, chapterNumber, sort, releaseDate, quality, isFree`), plus `coverUrl` per volume bila cocok di `config/covers.json`, dan `arts[]` bila galeri art ada isinya.
- `data/latest.json` — 300 update chapter terbaru lintas novel.
- `data/leaderboard.json` — novel terlaris `weekly` + `monthly`.

Isi chapter **tidak** dimirror di repo ini (14k+ bab). Aplikasi mengambil
on-demand dari asal (`chapterPage` di config, fetch RSC), lalu cache lokal.

Hanya field yang benar-benar dikirim API asal yang ditulis. Normalisasi
terbatas pada: URL cover diabsolutkan, casing status diseragamkan
(`completed`/`Complete` → `Completed`), dan flag turunan yang diberi nama jelas.
