"""Data layer for ReelRate: TMDB (search, catalogues, where-to-watch),
IMDb's daily ratings file, and OMDb (Rotten Tomatoes / Metacritic).

Nothing in here imports Streamlit, so every function can be tested or reused
on its own. app.py wraps these functions with Streamlit caching.
"""
from __future__ import annotations

import io
import math
import re
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from urllib.parse import unquote, urlparse

import pandas as pd
import requests
from bs4 import BeautifulSoup
from rapidfuzz import fuzz

TMDB_BASE = "https://api.themoviedb.org/3"
TMDB_IMG = "https://image.tmdb.org/t/p/"
OMDB_BASE = "https://www.omdbapi.com/"
IMDB_RATINGS_URL = "https://datasets.imdbws.com/title.ratings.tsv.gz"

BROWSER_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/130.0 Safari/537.36"
    ),
    "Accept-Language": "en-US,en;q=0.9,ar;q=0.8",
}


class ApiError(Exception):
    """A readable error that the UI can show as-is."""


# --------------------------------------------------------------------------
# TMDB client
# --------------------------------------------------------------------------
class TMDB:
    """Tiny TMDB client. Accepts either a v3 API key or a v4 read-access token."""

    def __init__(self, key: str, timeout: int = 15):
        key = (key or "").strip()
        if not key:
            raise ApiError("TMDB key is missing. Add it in the sidebar.")
        self.timeout = timeout
        self.session = requests.Session()
        self.base_params: dict = {}
        if key.startswith("eyJ"):  # v4 read-access tokens are JWTs
            self.session.headers["Authorization"] = f"Bearer {key}"
        else:
            self.base_params["api_key"] = key

    def get(self, path: str, **params) -> dict:
        for attempt in range(4):
            try:
                r = self.session.get(
                    f"{TMDB_BASE}{path}",
                    params={**self.base_params, **params},
                    timeout=self.timeout,
                )
            except requests.RequestException as e:
                raise ApiError(f"Couldn't reach TMDB: {e}") from e
            if r.status_code == 429 and attempt < 3:  # rate limited: back off
                time.sleep(1 + attempt)
                continue
            if r.status_code == 401:
                raise ApiError("TMDB rejected the key (401). Check it in the sidebar.")
            if r.status_code == 404:
                return {}
            if not r.ok:
                raise ApiError(f"TMDB error {r.status_code} on {path}")
            return r.json()
        raise ApiError("TMDB rate limit hit. Wait a few seconds and try again.")


def img_url(path: str | None, size: str = "w342") -> str | None:
    return f"{TMDB_IMG}{size}{path}" if path else None


def _year(d: str | None) -> int | None:
    d = (d or "")[:4]
    return int(d) if d.isdigit() else None


def _normalize(item: dict, kind: str | None = None) -> dict:
    kind = kind or item.get("media_type")
    return {
        "kind": kind,  # "movie" or "tv"
        "tmdb_id": item["id"],
        "title": item.get("title") or item.get("name") or "",
        "original_title": item.get("original_title") or item.get("original_name") or "",
        "year": _year(item.get("release_date") or item.get("first_air_date")),
        "date": item.get("release_date") or item.get("first_air_date") or "",
        "language": item.get("original_language") or "",
        "poster": img_url(item.get("poster_path"), "w342"),
        "overview": item.get("overview") or "",
        "popularity": item.get("popularity") or 0.0,
        "tmdb_votes": item.get("vote_count") or 0,
        "tmdb_rating": item.get("vote_average"),
        "origin_country": item.get("origin_country") or [],
        "genre_ids": item.get("genre_ids") or [],
    }


# --------------------------------------------------------------------------
# Search + fuzzy matching
# --------------------------------------------------------------------------
COUNTRY_HINTS = {
    "us": "US", "usa": "US", "uk": "GB", "gb": "GB", "au": "AU", "aus": "AU",
    "ca": "CA", "nz": "NZ", "kr": "KR", "jp": "JP", "eg": "EG", "lb": "LB",
    "fr": "FR", "es": "ES", "tr": "TR",
}
_YEAR_RE = re.compile(r"[\(\[]?\b(19\d{2}|20\d{2})\b[\)\]]?$")


def parse_query(text: str) -> tuple[str, int | None, str | None]:
    """'the office us' -> ('the office', None, 'US'); 'dune (2021)' -> ('dune', 2021, None)."""
    q = " ".join((text or "").split())
    year = country = None
    for _ in range(2):  # year and country can come in either order
        m = _YEAR_RE.search(q)
        if year is None and m and q[: m.start()].strip():
            y = int(m.group(1))
            if 1900 <= y <= date.today().year + 2:  # keeps "Blade Runner 2049" intact
                year, q = y, q[: m.start()].strip(" -,")
                continue
        parts = q.rsplit(" ", 1)
        if country is None and len(parts) == 2:
            token = parts[1].lower().strip("()[]")
            if token in COUNTRY_HINTS:
                country, q = COUNTRY_HINTS[token], parts[0].strip(" -,")
                continue
    return q, year, country


def match_score(c: dict, q: str, year: int | None, country: str | None) -> float:
    names = [n for n in (c["title"], c["original_title"]) if n]
    s = max((fuzz.WRatio(q.lower(), n.lower()) for n in names), default=0)
    if year and c["year"]:
        s += 15 if c["year"] == year else 5 if abs(c["year"] - year) == 1 else 0
    if country and country in c["origin_country"]:
        s += 15
    # Tie-breakers: well-known titles beat obscure ones with the same name
    s += min(math.log10(c["tmdb_votes"] + 1), 4) * 1.5
    s += min(c["popularity"], 100) / 50
    return s


def search_titles(tmdb: TMDB, text: str, limit: int = 8) -> list[dict]:
    """Search movies and series, then re-rank the hits with rapidfuzz."""
    q, year, country = parse_query(text)
    if not q:
        return []
    queries = [q]
    if text.strip().lower() != q.lower():
        queries.append(text.strip())

    found: dict[tuple, dict] = {}

    def run(query: str):
        data = tmdb.get("/search/multi", query=query, include_adult="false",
                        language="en-US", page=1)
        for item in data.get("results", []):
            if item.get("media_type") in ("movie", "tv"):
                found[(item["media_type"], item["id"])] = _normalize(item)

    for query in queries:
        run(query)

    # Typo fallback: nothing found -> try shorter versions of the query
    words = q.split()
    while not found and len(words) > 1:
        words = words[:-1]
        run(" ".join(words))
    if not found and len(q.split()) > 1:
        run(max(q.split(), key=len))

    ranked = sorted(found.values(), key=lambda c: match_score(c, q, year, country),
                    reverse=True)
    return ranked[:limit]


# --------------------------------------------------------------------------
# Title details + where to watch
# --------------------------------------------------------------------------
def title_details(tmdb: TMDB, kind: str, tmdb_id: int, region: str) -> dict:
    d = tmdb.get(f"/{kind}/{tmdb_id}", append_to_response="external_ids,watch/providers",
                 language="en-US")
    if not d:
        raise ApiError("TMDB has no details for that title.")
    imdb_id = d.get("imdb_id") or (d.get("external_ids") or {}).get("imdb_id")
    prov = ((d.get("watch/providers") or {}).get("results") or {}).get(region) or {}

    logos: dict[str, str | None] = {}

    def names(*keys):
        seen, out = set(), []
        for k in keys:
            for p in sorted(prov.get(k, []), key=lambda p: p.get("display_priority", 999)):
                if p["provider_name"] not in seen:
                    seen.add(p["provider_name"])
                    out.append(p["provider_name"])
                    logos[p["provider_name"]] = img_url(p.get("logo_path"), "w92")
        return out

    runtime = d.get("runtime") or (d.get("episode_run_time") or [None])[0]
    return {
        "kind": kind,
        "tmdb_id": tmdb_id,
        "imdb_id": imdb_id or None,
        "title": d.get("title") or d.get("name") or "",
        "original_title": d.get("original_title") or d.get("original_name") or "",
        "year": _year(d.get("release_date") or d.get("first_air_date")),
        "poster": img_url(d.get("poster_path"), "w342"),
        "overview": d.get("overview") or "",
        "tagline": d.get("tagline") or "",
        "genres": [g["name"] for g in d.get("genres", [])],
        "runtime": runtime,
        "seasons": d.get("number_of_seasons"),
        "status": d.get("status"),
        "tmdb_rating": d.get("vote_average"),
        "providers": {
            "Stream": names("flatrate"),
            "Free / with ads": names("free", "ads"),
            "Rent": names("rent"),
            "Buy": names("buy"),
        },
        "providers_link": prov.get("link"),
        "provider_logos": logos,
    }


def list_providers(tmdb: TMDB, region: str) -> list[dict]:
    """All streaming services TMDB/JustWatch track in a country, most popular first."""
    out: dict[int, dict] = {}
    for kind in ("tv", "movie"):
        data = tmdb.get(f"/watch/providers/{kind}", watch_region=region, language="en-US")
        for p in data.get("results", []):
            prio = (p.get("display_priorities") or {}).get(region, p.get("display_priority", 999))
            prev = out.get(p["provider_id"])
            if prev is None or prio < prev["priority"]:
                out[p["provider_id"]] = {
                    "id": p["provider_id"],
                    "name": p["provider_name"],
                    "logo": img_url(p.get("logo_path"), "w92"),
                    "priority": prio,
                }
    return sorted(out.values(), key=lambda p: p["priority"])


# --------------------------------------------------------------------------
# Platform catalogue
# --------------------------------------------------------------------------
# Friendly genre names -> TMDB genre ids. Movies and series use different id sets,
# and some genres only exist on one side (e.g. no "Horror" for series on TMDB).
GENRES: dict[str, dict[str, str]] = {
    "Action": {"movie": "28", "tv": "10759"},
    "Adventure": {"movie": "12", "tv": "10759"},
    "Animation": {"movie": "16", "tv": "16"},
    "Comedy": {"movie": "35", "tv": "35"},
    "Crime": {"movie": "80", "tv": "80"},
    "Documentary": {"movie": "99", "tv": "99"},
    "Drama": {"movie": "18", "tv": "18"},
    "Family": {"movie": "10751", "tv": "10751"},
    "Fantasy": {"movie": "14", "tv": "10765"},
    "History": {"movie": "36"},
    "Horror": {"movie": "27"},
    "Kids": {"tv": "10762"},
    "Mystery": {"movie": "9648", "tv": "9648"},
    "Reality": {"tv": "10764"},
    "Romance": {"movie": "10749"},
    "Sci-Fi": {"movie": "878", "tv": "10765"},
    "Thriller": {"movie": "53"},
    "War": {"movie": "10752", "tv": "10768"},
}


def kinds_for_genres(kinds: tuple, genres: tuple, any_genres: tuple = ()) -> tuple:
    """Keep only the types (movie/tv) where every chosen genre exists
    (or, for any_genres, where at least one of them exists)."""
    ks = tuple(k for k in kinds if all(k in GENRES.get(g, {}) for g in genres))
    if any_genres and not genres:
        ks = tuple(k for k in ks if any(k in GENRES.get(g, {}) for g in any_genres))
    return ks


def attach_imdb_ids(tmdb: TMDB, items: list[dict]) -> None:
    def imdb_id_for(c):
        try:
            return tmdb.get(f"/{c['kind']}/{c['tmdb_id']}/external_ids").get("imdb_id") or None
        except ApiError:
            return None

    with ThreadPoolExecutor(max_workers=8) as pool:
        for c, imdb_id in zip(items, pool.map(imdb_id_for, items)):
            c["imdb_id"] = imdb_id


def discover_catalogue(tmdb: TMDB, region: str, provider_ids: tuple, provider_names: tuple,
                       kinds: tuple, per_platform: int, filters: dict | None = None) -> list[dict]:
    """Titles currently on each chosen platform in `region`, tagged with platform + IMDb ID.

    filters (all optional):
      genres   tuple of names from GENRES (all must match)
      language original-language code, e.g. "ar", "ko"
      years    (from_year, to_year)
      pool     TMDB sort used to pick WHICH titles are pulled:
               "popularity.desc" (trending), "vote_count.desc" (best known),
               "vote_average.desc" (highest rated on TMDB, min 150 votes)
    """
    f = dict(filters or {})
    genres = tuple(f.get("genres") or ())
    any_genres = () if genres else tuple(f.get("any_genres") or ())
    kinds = kinds_for_genres(tuple(kinds), genres, any_genres)
    if not kinds or not provider_ids:
        return []

    genre_names: dict[tuple, str] = {}
    for kind in kinds:
        for g in tmdb.get(f"/genre/{kind}/list", language="en-US").get("genres", []):
            genre_names[(kind, g["id"])] = g["name"]

    base = {"watch_region": region, "include_adult": "false", "language": "en-US",
            "sort_by": f.get("pool") or "popularity.desc"}
    if base["sort_by"] == "vote_average.desc":
        base["vote_count.gte"] = 150  # otherwise a 10/10 from 2 votes tops the list
    if f.get("language"):
        base["with_original_language"] = f["language"]

    per_kind = max(20, per_platform // len(kinds))
    pages = math.ceil(per_kind / 20)
    rows: dict[tuple, dict] = {}

    for pid, pname in zip(provider_ids, provider_names):
        for kind in kinds:
            params = dict(base, with_watch_providers=str(pid))
            if genres:
                params["with_genres"] = ",".join(dict.fromkeys(GENRES[g][kind] for g in genres))
            elif any_genres:  # "|" = any of these genres
                params["with_genres"] = "|".join(dict.fromkeys(GENRES[g][kind] for g in any_genres if kind in GENRES[g]))   
            if f.get("years"):
                y0, y1 = f["years"]
                date_key = "primary_release_date" if kind == "movie" else "first_air_date"
                params[f"{date_key}.gte"] = f"{y0}-01-01"
                params[f"{date_key}.lte"] = f"{y1}-12-31"
            for page in range(1, pages + 1):
                data = tmdb.get(f"/discover/{kind}", page=page, **params)
                for item in data.get("results", []):
                    key = (kind, item["id"])
                    if key in rows:
                        if pname not in rows[key]["platforms"]:
                            rows[key]["platforms"].append(pname)
                        continue
                    c = _normalize(item, kind)
                    c["genres"] = ", ".join(genre_names[(kind, g)] for g in c["genre_ids"]
                                            if (kind, g) in genre_names)
                    c["platforms"] = [pname]
                    rows[key] = c
                if page >= min(data.get("total_pages", 1), 500):
                    break

    items = list(rows.values())
    attach_imdb_ids(tmdb, items)
    for c in items:
        c["platforms"] = ", ".join(c["platforms"])
    return items


def smart_scores(ratings: pd.Series, votes: pd.Series, m: int = 10_000) -> pd.Series:
    """IMDb-style weighted rating: pulls low-vote titles toward the average,
    so a 9.0 from 300 votes doesn't beat an 8.7 from a million."""
    r, v = ratings.astype(float), votes.fillna(0).astype(float)
    c = r.mean() if r.notna().any() else 6.8
    return ((v / (v + m)) * r + (m / (v + m)) * c).round(2)


# --------------------------------------------------------------------------
# Ratings: IMDb daily file (primary) and OMDb (extras / fallback)
# --------------------------------------------------------------------------
def load_imdb_ratings(timeout: int = 120) -> pd.DataFrame:
    """IMDb's official ratings file (~8 MB, refreshed daily), indexed by numeric tconst."""
    try:
        r = requests.get(IMDB_RATINGS_URL, timeout=timeout, headers=BROWSER_HEADERS)
        r.raise_for_status()
    except requests.RequestException as e:
        raise ApiError(f"Couldn't download IMDb's ratings file: {e}") from e
    df = pd.read_csv(io.BytesIO(r.content), sep="\t", compression="gzip",
                     na_values="\\N", dtype={"tconst": "string"})
    df = df.dropna(subset=["tconst", "averageRating", "numVotes"])
    df.index = df["tconst"].str[2:].astype("int64")
    return df[["averageRating", "numVotes"]].astype({"averageRating": "float32",
                                                     "numVotes": "int32"})


def rating_from_dataset(ratings: pd.DataFrame | None, imdb_id: str | None):
    """-> (rating, votes) or None."""
    if ratings is None or not isinstance(imdb_id, str) or not imdb_id.startswith("tt"):
        return None
    try:
        row = ratings.loc[int(imdb_id[2:])]
    except (KeyError, ValueError):
        return None
    return round(float(row["averageRating"]), 1), int(row["numVotes"])


def _num(v, cast=float):
    try:
        return cast(str(v).replace(",", ""))
    except (TypeError, ValueError):
        return None


def omdb_lookup(key: str, imdb_id: str, timeout: int = 15) -> dict | None:
    try:
        r = requests.get(OMDB_BASE, params={"apikey": key, "i": imdb_id}, timeout=timeout)
    except requests.RequestException as e:
        raise ApiError(f"Couldn't reach OMDb: {e}") from e
    try:
        data = r.json()
    except ValueError:
        data = {}
    if r.status_code == 401:
        msg = data.get("Error") or "key rejected or daily limit reached"
        raise ApiError(f"OMDb: {msg}")
    if data.get("Response") != "True":
        return None
    extra = {x["Source"]: x["Value"] for x in data.get("Ratings", [])}
    return {
        "imdb_rating": _num(data.get("imdbRating")),
        "imdb_votes": _num(data.get("imdbVotes"), int),
        "rt": extra.get("Rotten Tomatoes"),
        "metacritic": extra.get("Metacritic"),
        "rated": data.get("Rated"),
        "awards": data.get("Awards") if data.get("Awards") not in (None, "N/A") else None,
    }


# --------------------------------------------------------------------------
# Paste-a-link: read the title from a streaming page
# --------------------------------------------------------------------------
_PLATFORM_WORDS = re.compile(
    r"netflix|shahid|شاهد|prime\s*video|amazon|osn\+?|official\s*site|watch\s*online|"
    r"apple\s*tv\+?|disney\+?|starzplay|tod\b|watchit|yango\s*play|stream(ing)?|"
    r"tv\s*shows?|movies?|online|\bon\b|\bthe\b|\bin\b|\band\b|[|\-–:·,.!]",
    re.I,
)
_LEADING = re.compile(r"^(watch|stream|مشاهدة|شاهد|مسلسل|فيلم|برنامج|series|movie|film)\s+", re.I)
_TRAILING = re.compile(
    r"\s+(online|free|now|in\s+hd|hd|for\s+free|اون\s*لاين|أون\s*لاين|مجانا|بجودة\s+عالية)$", re.I)
_ON_PLATFORM = re.compile(
    r"\s+(on|at|على|علي)\s+(netflix|shahid|شاهد|prime\s*video|amazon.*|osn\+?|apple\s*tv\+?|disney\+?).*$",
    re.I)
_SEASON = re.compile(r"\s*[-–:,]?\s*(season|الموسم|series)\s*\d+.*$", re.I)
_SLUG_SKIP = {"title", "titles", "series", "movie", "movies", "en", "ar", "watch", "player",
              "shows", "show", "details", "detail", "ae", "browse", "play", "video", "asset",
              "dp", "gp", "program", "programs", "content"}


def _is_platform_segment(seg: str) -> bool:
    return len(_PLATFORM_WORDS.sub("", seg).strip()) < 2


def clean_page_title(raw: str) -> str:
    """'Watch Stranger Things | Netflix Official Site' -> 'Stranger Things'."""
    t = " ".join((raw or "").split())
    segs = [s for s in re.split(r"\s+[|·]\s+", t) if s.strip()]
    kept = [s for s in segs if not _is_platform_segment(s)]
    t = (kept or segs or [""])[0]
    # Drop trailing " - Netflix" / " – Prime Video" style suffixes
    parts = re.split(r"\s+[-–]\s+", t)
    while len(parts) > 1 and _is_platform_segment(parts[-1]):
        parts.pop()
    t = " - ".join(parts)
    t = _ON_PLATFORM.sub("", t)
    for _ in range(3):  # "مشاهدة مسلسل X" needs two passes
        t = _LEADING.sub("", t)
    t = _TRAILING.sub("", t)
    t = _SEASON.sub("", t)
    return t.strip(" -–:|,")


def slug_from_url(url: str) -> str | None:
    """Fallback when the page can't be read: pull a name out of the URL path."""
    parts = [unquote(p) for p in urlparse(url).path.split("/") if p]
    cands = []
    for p in parts:
        p = re.sub(r"[-_]?\d{4,}$", "", p)  # strip trailing ids like -12345
        if p.lower() in _SLUG_SKIP or not re.search(r"[^\W\d_]", p):
            continue
        cands.append(p)
    if not cands:
        return None
    best = max(cands, key=lambda p: (("-" in p or "_" in p), len(p)))
    return re.sub(r"[-_]+", " ", best).strip() or None


def title_from_url(url: str, timeout: int = 15) -> dict:
    url = url.strip()
    if not re.match(r"^https?://", url, re.I):
        url = "https://" + url
    raw = None
    try:
        r = requests.get(url, headers=BROWSER_HEADERS, timeout=timeout, allow_redirects=True)
        if r.ok:
            soup = BeautifulSoup(r.text, "html.parser")
            for attrs in ({"property": "og:title"}, {"name": "twitter:title"},
                          {"name": "title"}):
                tag = soup.find("meta", attrs=attrs)
                if tag and tag.get("content"):
                    raw = tag["content"]
                    break
            if not raw and soup.title and soup.title.string:
                raw = soup.title.string
    except requests.RequestException:
        pass  # fall back to the URL slug below

    if raw:
        cleaned = clean_page_title(raw)
        if cleaned:
            return {"raw": raw.strip(), "title": cleaned, "source": "page"}
    slug = slug_from_url(url)
    if slug:
        return {"raw": url, "title": slug, "source": "url"}
    raise ApiError("Couldn't read a title from that link. Type the title below instead.")
