"""ReelRate: find what's worth watching on your streaming services, by IMDb rating.

Run:  streamlit run app.py
Keys: TMDB_KEY / OMDB_KEY in .streamlit/secrets.toml (or env vars, or the sidebar).
"""
import html
import os
import random
from datetime import date

import pandas as pd
import streamlit as st

import core

st.set_page_config(page_title="The Shortlist · What's worth watching", page_icon="🎬",layout="wide", initial_sidebar_state="auto")

THIS_YEAR = date.today().year
NO_LIMIT = 10**9
TOP_SERVICES = 7  # logo tiles shown; the rest sit under "More"

REGIONS = {
    "AE": "United Arab Emirates", "SA": "Saudi Arabia", "KW": "Kuwait", "QA": "Qatar",
    "EG": "Egypt", "LB": "Lebanon", "GB": "United Kingdom", "US": "United States",
}
KIND_LABEL = {"tv": "Series", "movie": "Movie"}
KINDS = {"Series": ("tv",), "Movies": ("movie",), "Both": ("tv", "movie")}
LANGUAGES = {"Any language": None, "Arabic": "ar", "English": "en", "Korean": "ko",
             "Turkish": "tr", "Spanish": "es", "Hindi": "hi", "Japanese": "ja", "French": "fr"}

# One-tap filter choices (simple values: no range sliders)
RATINGS = {"Any": 0.0, "6+": 6.0, "7+": 7.0, "7.5+": 7.5, "8+": 8.0}
POPULARITY = {
    "Any": (0, NO_LIMIT),
    "10K+ votes": (10_000, NO_LIMIT),
    "100K+ votes": (100_000, NO_LIMIT),
    "Under the radar": (1_000, 50_000),
}
ERAS = {
    "Any time": None,
    "Last 2 years": (THIS_YEAR - 1, THIS_YEAR),
    "Last 5 years": (THIS_YEAR - 4, THIS_YEAR),
    "2010s": (2010, 2019),
    "2000s": (2000, 2009),
    "Before 2000": (1900, 1999),
}
DEPTHS = {"Quick": 60, "Standard": 200, "Deep": 400}
POOLS = {
    "Trending": "popularity.desc",
    "Best-known": "vote_count.desc",
    "Top-rated": "vote_average.desc",
}
SORTS = {
    "Smart score": "IMDb rating balanced by how many people voted, so a 9.0 from 300 votes "
                   "can't outrank an 8.7 from a million.",
    "IMDb rating": "Highest IMDb rating first; ties go to the title with more votes.",
    "Most voted": "Most IMDb votes first: the best-known titles.",
    "Trending": "What people are watching right now (TMDB popularity this week).",
    "Newest": "Most recent release first.",
}

DEFAULTS = {
    "kind": "Both", "genres": [], "lang": "Any language", "rating": "7+",
    "popularity": "10K+ votes", "era": "Any time", "pool": "Trending", "unrated": False,
    "sort": "Smart score", "depth": "Standard",
}

MOODS = {
    "🔥 Trending now": {"rating": "Any", "popularity": "Any", "sort": "Trending"},
    "💎 Hidden gems": {"rating": "7.5+", "popularity": "Under the radar", "pool": "Top-rated",
                      "sort": "IMDb rating"},
    "🏆 All-time greats": {"rating": "8+", "popularity": "100K+ votes", "pool": "Best-known"},
    "⚡ Boredom booster": {"any_genres": ("Action", "Adventure", "Thriller", "Sci-Fi", "Comedy"),
                          "rating": "7+"},
    "⚔️ War & history": {"any_genres": ("War", "History"), "rating": "7+",
                        "pool": "Best-known"},
    "📼 Throwback teen shows": {"kind": "Series", "all_genres": ("Family", "Comedy"),
                               "era": "2000s", "rating": "Any", "pool": "Best-known",
                               "sort": "Most voted"},
}
MOOD_GENRE_KEYS = ("any_genres", "all_genres")  # applied behind the scenes, not shown as genres

# Services pinned as logo tiles (matched by name), in this order; the rest go under "More".
PINNED_SERVICES = ["netflix", "prime video", "disney", "shahid", "osn", "zee5"]
NOT_PINNED = ("store", "justwatch", "sun nxt", "google play", "amazon video")

# Keep filter values when switching pages (Streamlit drops the state of widgets that
# aren't on screen; re-assigning them marks them as ours to keep).
for _k in list(st.session_state.keys()):
    if _k.startswith("f_"):
        st.session_state[_k] = st.session_state[_k]
for _k, _v in DEFAULTS.items():
    if st.session_state.get(f"f_{_k}") is None or (
            _k in ("rating", "popularity", "era", "pool", "depth", "sort")
            and st.session_state[f"f_{_k}"] not in
            {"rating": RATINGS, "popularity": POPULARITY, "era": ERAS, "pool": POOLS,
             "depth": DEPTHS, "sort": SORTS}[_k]):
        st.session_state[f"f_{_k}"] = _v
st.session_state.setdefault("watchlist", {})

ACCENT = "#f5b83d"
st.markdown(f"""
<style>
.block-container {{padding-top: 2.2rem; max-width: 1400px;}}
h1 {{font-size: 2rem !important; padding-bottom: 0 !important;}}
.rr-hero {{color:#aab0bb; margin:-0.4rem 0 1.4rem 0; font-size:1rem;}}
.rr-step {{display:flex; align-items:center; gap:.55rem; margin:1.3rem 0 .5rem 0;
           font-weight:600; font-size:1rem; color:inherit;}}
.rr-step span {{display:inline-flex; width:1.6rem; height:1.6rem; border-radius:50%;
                align-items:center; justify-content:center; background:{ACCENT}; color:#111;
                font-size:.85rem; font-weight:800;}}
/* service logo tiles */
.rr-svc {{text-align:center;}}
.rr-svc img {{width:64px; height:64px; border-radius:16px; display:block; margin:0 auto 8px;
              opacity:.38; filter:grayscale(70%); transition:all .15s ease;}}
.rr-svc.on img {{opacity:1; filter:none; box-shadow:0 0 0 3px {ACCENT};}}
div[class*="st-key-svc_"] button {{width:100%; font-size:.8rem; padding:.25rem .3rem;
                                   min-height:2rem;}}
/* poster tiles */
.rr-poster {{width:100%; aspect-ratio:2/3; object-fit:cover; border-radius:12px; display:block;
             box-shadow:0 6px 18px rgba(0,0,0,.35);}}
.rr-noimg {{display:flex; align-items:center; justify-content:center; font-size:2.5rem;
            background:#22262f;}}
.rr-title {{font-weight:600; font-size:.95rem; margin-top:.55rem; line-height:1.25;
            display:-webkit-box; -webkit-line-clamp:2; -webkit-box-orient:vertical;
            overflow:hidden; min-height:2.4rem;}}
.rr-meta {{color:#9aa0aa; font-size:.8rem; margin-top:.2rem; display:flex; align-items:center;
           gap:.35rem; flex-wrap:wrap;}}
.rr-badge {{display:inline-block; padding:1px 8px; border-radius:999px; font-weight:700;
            font-size:.8rem; color:#111;}}
.rr-logo {{width:20px; height:20px; border-radius:5px; vertical-align:middle;}}
.rr-logo-lg {{width:34px; height:34px; border-radius:8px; vertical-align:middle;
              margin-right:.35rem;}}
.rr-where {{display:flex; flex-wrap:wrap; gap:.8rem; align-items:center; margin:.3rem 0 .8rem 0;}}
.rr-where div {{display:flex; align-items:center; font-size:.9rem;}}
div[class*="st-key-disc_d_"] button, div[class*="st-key-trend_d_"] button,
div[class*="st-key-wl_d_"] button {{width:100%;}}
.rr-brand {{font-weight:700; font-size:1.25rem; white-space:nowrap; margin:.2rem 0 .9rem .4rem;}}
div[class*="st-key-nav_"] button {{width:100%; justify-content:flex-start; border-radius:8px;
                                  padding:.45rem .8rem; border:none;}}
div[class*="st-key-nav_"] button[data-testid="stBaseButton-tertiary"]:hover {{background:#262a33;}}
div[class*="st-key-nav_"] button[data-testid="stBaseButton-primary"] p,
div[class*="st-key-nav_"] button[data-testid="stBaseButton-primary"] span {{color:#111; font-weight:600;}}
/* ---- full-width buttons in tiles and menu ---- */
div[class*="st-key-svc_"], div[class*="st-key-svc_"] div[data-testid="stButton"],
div[class*="st-key-nav_"], div[class*="st-key-nav_"] div[data-testid="stButton"] {{width:100% !important;}}
div[class*="st-key-svc_"] button, div[class*="st-key-nav_"] button {{width:100% !important;}}
/* ---- tablets: 3 posters per row ---- */
@media (max-width: 1024px) {{
  div[data-testid="stHorizontalBlock"]:has(> div[data-testid="stColumn"] .rr-title) {{flex-wrap:wrap !important; gap:1rem .75rem !important;}}
  div[data-testid="stHorizontalBlock"]:has(> div[data-testid="stColumn"] .rr-title) > div[data-testid="stColumn"] {{flex:0 0 calc(33.33% - .5rem) !important; width:calc(33.33% - .5rem) !important; min-width:0 !important;}}
}}
/* ---- phones ---- */
@media (max-width: 640px) {{
  /* posters: 2 per row, Details + star side by side */
  div[data-testid="stHorizontalBlock"]:has(> div[data-testid="stColumn"] .rr-title) > div[data-testid="stColumn"] {{flex:0 0 calc(50% - .375rem) !important; width:calc(50% - .375rem) !important;}}
  div[data-testid="stColumn"]:has(.rr-title) div[data-testid="stHorizontalBlock"] {{flex-wrap:nowrap !important; flex-direction:row !important; gap:.4rem !important;}}
  div[data-testid="stColumn"]:has(.rr-title) div[data-testid="stHorizontalBlock"] > div[data-testid="stColumn"] {{min-width:0 !important; width:auto !important; flex:1 1 auto !important;}}
  div[data-testid="stColumn"]:has(.rr-title) div[data-testid="stHorizontalBlock"] > div[data-testid="stColumn"]:last-child {{flex:0 0 auto !important;}}
  /* services: 4 per row */
  div[data-testid="stHorizontalBlock"]:has(> div[data-testid="stColumn"] .rr-svc) {{flex-wrap:wrap !important; gap:.9rem .5rem !important;}}
  div[data-testid="stHorizontalBlock"]:has(> div[data-testid="stColumn"] .rr-svc) > div[data-testid="stColumn"] {{flex:0 0 calc(25% - .375rem) !important; width:calc(25% - .375rem) !important; min-width:0 !important;}}
  .rr-svc img {{width:52px; height:52px; border-radius:13px;}}
  div[class*="st-key-svc_"] button {{font-size:.68rem; padding:.2rem .15rem;}}
  div[class*="st-key-svc_"] button p {{white-space:nowrap; overflow:hidden; text-overflow:ellipsis;}}
  /* results bar: sort full width, View + Surprise side by side */
  div[data-testid="stHorizontalBlock"]:has(div[class*="st-key-f_sort"]) {{flex-wrap:wrap !important; gap:.6rem !important;}}
  div[data-testid="stHorizontalBlock"]:has(div[class*="st-key-f_sort"]) > div[data-testid="stColumn"] {{flex:1 1 100% !important; min-width:0 !important;}}
  div[data-testid="stHorizontalBlock"]:has(div[class*="st-key-f_sort"]) > div[data-testid="stColumn"]:nth-child(n+3) {{flex:1 1 calc(50% - .3rem) !important; width:calc(50% - .3rem) !important;}}
  /* details pop-up: poster on top, scores 2 x 2 */
  [role="dialog"] div[data-testid="stHorizontalBlock"]:has(.rr-poster) {{flex-direction:column !important;}}
  [role="dialog"] div[data-testid="stHorizontalBlock"]:has(.rr-poster) > div[data-testid="stColumn"] {{width:100% !important; flex:1 1 100% !important; min-width:0 !important;}}
  [role="dialog"] .rr-poster {{max-width:160px; margin:0 auto;}}
  [role="dialog"] div[data-testid="stHorizontalBlock"]:has(div[data-testid="stMetric"]):not(:has(.rr-poster)) {{flex-direction:row !important; flex-wrap:wrap !important; gap:.5rem !important;}}
  [role="dialog"] div[data-testid="stHorizontalBlock"]:has(div[data-testid="stMetric"]):not(:has(.rr-poster)) > div[data-testid="stColumn"] {{flex:1 1 calc(50% - .25rem) !important; width:calc(50% - .25rem) !important; min-width:0 !important;}}
}}
</style>
""", unsafe_allow_html=True)


def secret(name: str) -> str:
    try:
        value = st.secrets.get(name)
        if value:
            return str(value)
    except Exception:  # no secrets.toml: fine
        pass
    return os.environ.get(name, "")


# --------------------------------------------------------------------------
# Cached data access (errors are never cached, so a bad key doesn't stick)
# --------------------------------------------------------------------------
@st.cache_resource(ttl=24 * 3600, show_spinner="Loading today's IMDb ratings…")
def imdb_ratings():
    return core.load_imdb_ratings()


@st.cache_data(ttl=6 * 3600, show_spinner=False)
def search(tmdb_key, text):
    return core.search_titles(core.TMDB(tmdb_key), text)


@st.cache_data(ttl=6 * 3600, show_spinner=False)
def details(tmdb_key, kind, tmdb_id, region):
    return core.title_details(core.TMDB(tmdb_key), kind, tmdb_id, region)


@st.cache_data(ttl=24 * 3600, show_spinner=False)
def providers(tmdb_key, region):
    return core.list_providers(core.TMDB(tmdb_key), region)


@st.cache_data(ttl=12 * 3600, show_spinner=False)
def catalogue(tmdb_key, region, provider_ids, provider_names, kinds, per_platform, filters):
    return core.discover_catalogue(core.TMDB(tmdb_key), region, provider_ids, provider_names,
                                   kinds, per_platform, dict(filters))


@st.cache_data(ttl=7 * 24 * 3600, show_spinner=False)
def omdb(omdb_key, imdb_id):
    return core.omdb_lookup(omdb_key, imdb_id)


@st.cache_data(ttl=6 * 3600, show_spinner=False)
def page_title(url):
    return core.title_from_url(url)


# --------------------------------------------------------------------------
# Sidebar: vertical menu + settings
# --------------------------------------------------------------------------
tmdb_key, omdb_key = secret("TMDB_KEY"), secret("OMDB_KEY")
keys_from_secrets = bool(tmdb_key)

with st.sidebar:
    st.markdown("<div class='rr-brand'>🎬 The Shortlist</div>", unsafe_allow_html=True)
    NAV = {"Discover": ":material/explore:", "Search": ":material/search:",
           "Watchlist": ":material/bookmark:", "About": ":material/info:"}
    st.session_state.setdefault("nav", "Discover")

    def go(p):
        st.session_state["nav"] = p

    for name, icon in NAV.items():
        st.button(name, key=f"nav_{name}", icon=icon, on_click=go, args=(name,),
                  type="primary" if st.session_state["nav"] == name else "tertiary")
    page = st.session_state["nav"]
    st.divider()
    n_saved = len(st.session_state["watchlist"])
    if n_saved:
        st.caption(f"🔖 {n_saved} title{'s' if n_saved != 1 else ''} in your watchlist")

    region = st.selectbox("Streaming country", list(REGIONS), key="region",
                          format_func=lambda c: f"{REGIONS[c]} ({c})")

    if not keys_from_secrets:
        with st.expander("🔑 API keys", expanded=not st.session_state.get("tmdb_key_input")):
            tmdb_key = st.text_input("TMDB key or read-access token", type="password",
                                     key="tmdb_key_input").strip()
            omdb_typed = st.text_input("OMDb key (optional)", type="password",
                                       key="omdb_key_input",
                                       help="Adds Rotten Tomatoes and Metacritic.").strip()
            omdb_key = omdb_typed or omdb_key
            st.caption("See **About** for how to get them (free, ~5 min).")

ratings = None
try:
    ratings = imdb_ratings()
except core.ApiError as e:
    st.sidebar.warning(f"{e} Ratings will come from OMDb instead.")

country = REGIONS[region]

LOGOS: dict[str, str | None] = {}
if tmdb_key:
    try:
        LOGOS = {p["name"]: p["logo"] for p in providers(tmdb_key, region)}
    except core.ApiError:
        pass


# --------------------------------------------------------------------------
# Small helpers
# --------------------------------------------------------------------------
def header(title: str, sub: str):
    st.title(title)
    st.markdown(f"<div class='rr-hero'>{sub}</div>", unsafe_allow_html=True)


def step(n: str, text: str):
    st.markdown(f"<div class='rr-step'><span>{n}</span>{text}</div>", unsafe_allow_html=True)


def short_name(name: str) -> str:
    name = name.replace("Amazon Prime Video", "Prime Video").replace(" Plus", "+")
    return name if len(name) <= 14 else name[:13] + "…"


def fmt_votes(v) -> str:
    if v is None or pd.isna(v):
        return "no votes yet"
    v = int(v)
    if v >= 1_000_000:
        return f"{v / 1_000_000:.1f}M"
    if v >= 1_000:
        return f"{v / 1_000:.0f}K"
    return str(v)


def fmt_year(y) -> str:
    return "—" if y is None or pd.isna(y) else str(int(y))


def badge(rating) -> str:
    if rating is None or pd.isna(rating):
        return "<span class='rr-badge' style='background:#555;color:#ddd'>n/a</span>"
    color = "#4ade80" if rating >= 8 else ACCENT if rating >= 7 else "#a3a3a3"
    return f"<span class='rr-badge' style='background:{color}'>★ {rating:.1f}</span>"


def logos_html(names: str, extra: dict | None = None) -> str:
    out = []
    for n in [x.strip() for x in (names or "").split(",") if x.strip()]:
        url = (extra or {}).get(n) or LOGOS.get(n)
        out.append(f"<img class='rr-logo' src='{url}' title='{html.escape(n)}'>" if url
                   else f"<span>{html.escape(short_name(n))}</span>")
    return "".join(out)


def ratings_for(imdb_id):
    out = {"imdb": None, "votes": None, "rt": None, "metacritic": None, "awards": None}
    hit = core.rating_from_dataset(ratings, imdb_id)
    if hit:
        out["imdb"], out["votes"] = hit
    if omdb_key and imdb_id:
        try:
            o = omdb(omdb_key, imdb_id)
        except core.ApiError:
            o = None
        if o:
            out.update(rt=o["rt"], metacritic=o["metacritic"], awards=o["awards"])
            if out["imdb"] is None:
                out["imdb"], out["votes"] = o["imdb_rating"], o["imdb_votes"]
    return out


def add_ratings(df: pd.DataFrame) -> pd.DataFrame:
    hits = [core.rating_from_dataset(ratings, i) for i in df["imdb_id"]]
    if ratings is None and omdb_key:
        hits = []
        for i in df["imdb_id"]:
            o = None
            if isinstance(i, str):
                try:
                    o = omdb(omdb_key, i)
                except core.ApiError:
                    pass
            hits.append((o["imdb_rating"], o["imdb_votes"]) if o else None)
    df = df.copy()
    df["imdb"] = pd.Series([h[0] if h else None for h in hits], index=df.index, dtype=float)
    df["votes"] = pd.Series([h[1] if h else None for h in hits], index=df.index, dtype=float)
    df["smart"] = core.smart_scores(df["imdb"], df["votes"])
    return df


def toggle_watch(key, item):
    wl = st.session_state["watchlist"]
    if key in wl:
        del wl[key]
    else:
        wl[key] = item


def need_key():
    st.info("Add your free TMDB key in the sidebar (**🔑 API keys**) to start. "
            "**About** has the two-minute steps.")
    st.stop()


# --------------------------------------------------------------------------
# Title card + details pop-up
# --------------------------------------------------------------------------
def show_card(kind, tmdb_id, ns):
    try:
        d = details(tmdb_key, kind, tmdb_id, region)
    except core.ApiError as e:
        st.error(str(e))
        return
    r = ratings_for(d["imdb_id"])

    left, right = st.columns([1, 2.6], gap="large")
    with left:
        if d["poster"]:
            st.markdown(f"<img class='rr-poster' src='{d['poster']}'>", unsafe_allow_html=True)
    with right:
        st.subheader(f"{d['title']} ({d['year'] or '—'})")
        meta = [KIND_LABEL[kind], ", ".join(d["genres"])]
        if d["runtime"]:
            meta.append(f"{d['runtime']} min")
        if d["seasons"]:
            meta.append(f"{d['seasons']} season{'s' if d['seasons'] != 1 else ''}")
        st.caption(" · ".join(m for m in meta if m))

        c1, c2, c3, c4 = st.columns(4)
        c1.metric("IMDb", f"{r['imdb']:.1f}" if r["imdb"] else "—")
        c2.metric("Rotten Tomatoes", r["rt"] or "—")
        c3.metric("Metacritic", r["metacritic"] or "—")
        c4.metric("TMDB", f"{d['tmdb_rating']:.1f}" if d["tmdb_rating"] else "—")
        if r["votes"]:
            st.caption(f"IMDb: {int(r['votes']):,} votes")

        st.write(d["overview"] or "No overview available.")
        if r["awards"]:
            st.caption(f"🏆 {r['awards']}")

        plogos = d.get("provider_logos") or {}

        def where(names):
            parts = []
            for n in names:
                url = plogos.get(n) or LOGOS.get(n)
                img = f"<img class='rr-logo-lg' src='{url}'>" if url else ""
                parts.append(f"<div>{img}{html.escape(n)}</div>")
            return "".join(parts)

        streams = d["providers"]["Stream"] + d["providers"]["Free / with ads"]
        paid = d["providers"]["Rent"] + d["providers"]["Buy"]
        st.markdown(f"**Where to watch in {country}**")
        if streams:
            st.markdown(f"<div class='rr-where'>{where(streams)}</div>", unsafe_allow_html=True)
        elif paid:
            st.markdown(f"<div class='rr-where'><b>Rent / buy:</b>&nbsp;{where(paid)}</div>",
                        unsafe_allow_html=True)
        else:
            st.caption("Not on any tracked service here right now.")

        key = f"{kind}:{tmdb_id}"
        saved = key in st.session_state["watchlist"]
        item = {"kind": kind, "tmdb_id": tmdb_id, "title": d["title"], "year": d["year"],
                "poster": d["poster"], "imdb": r["imdb"], "votes": r["votes"],
                "imdb_id": d["imdb_id"], "platforms": ", ".join(streams)}
        b1, b2, b3 = st.columns(3)
        b1.button("✓ Saved" if saved else "🔖 Save to watchlist", key=f"{ns}_wl_{key}",
                  on_click=toggle_watch, args=(key, item),
                  type="secondary" if saved else "primary")
        if d["imdb_id"]:
            b2.link_button("Open on IMDb", f"https://www.imdb.com/title/{d['imdb_id']}/")
        if d["providers_link"]:
            b3.link_button("All watch options", d["providers_link"])


@st.dialog("🎬 Title details", width="large")
def details_dialog(kind, tmdb_id):
    show_card(kind, tmdb_id, ns="dlg")


def poster_grid(rows: pd.DataFrame, ns: str, per_row: int = 6)::
    """Poster tiles: rating badge, votes, service logos, Details + save."""
    records = rows.to_dict("records")
    for start in range(0, len(records), per_row):
        cols = st.columns(per_row, gap="medium")
        for col, r in zip(cols, records[start:start + per_row]):
            with col:
                img = (f"<img class='rr-poster' src='{r['poster']}' loading='lazy'>"
                       if r.get("poster") else "<div class='rr-poster rr-noimg'>🎬</div>")
                st.markdown(
                    f"{img}<div class='rr-title'>{html.escape(r['title'])}</div>"
                    f"<div class='rr-meta'>{fmt_year(r.get('year'))} · "
                    f"{KIND_LABEL[r['kind']]}</div>"
                    f"<div class='rr-meta'>{badge(r.get('imdb'))}"
                    f"<span>{fmt_votes(r.get('votes'))}</span>"
                    f"{logos_html(r.get('platforms'))}</div>",
                    unsafe_allow_html=True,
                )
                key = f"{r['kind']}:{r['tmdb_id']}"
                saved = key in st.session_state["watchlist"]
                a, b = st.columns([3, 1], gap="small")
                if a.button("Details", key=f"{ns}_d_{key}"):
                    details_dialog(r["kind"], r["tmdb_id"])
                b.button("★" if saved else "☆", key=f"{ns}_s_{key}",
                         help="Remove from watchlist" if saved else "Save to watchlist",
                         on_click=toggle_watch,
                         args=(key, {k: r.get(k) for k in ("kind", "tmdb_id", "title", "year",
                                                            "poster", "imdb", "votes",
                                                            "imdb_id", "platforms")}))
        st.write("")


# --------------------------------------------------------------------------
# Page: Discover
# --------------------------------------------------------------------------
def apply_mood():
    mood = st.session_state.get("mood")
    st.session_state["mood_genres"] = {}
    if mood:
        for k, v in {**DEFAULTS, **MOODS[mood]}.items():
            if k in MOOD_GENRE_KEYS:
                st.session_state["mood_genres"][k] = v
            else:
                st.session_state[f"f_{k}"] = v


def reset_filters():
    st.session_state["mood"] = None
    st.session_state["mood_genres"] = {}
    for k, v in DEFAULTS.items():
        st.session_state[f"f_{k}"] = v


def _svc_norm(name: str) -> str:
    return name.lower().replace("amazon prime video", "prime video").replace("+", " plus")


def order_services(provs):
    """Pinned services first (if available in this country), then the most popular others."""
    top = []
    for pat in PINNED_SERVICES:
        p = next((p for p in provs if pat in _svc_norm(p["name"]) and p not in top), None)
        if p:
            top.append(p)
    for p in provs:
        if len(top) >= TOP_SERVICES:
            break
        if p not in top and not any(x in _svc_norm(p["name"]) for x in NOT_PINNED):
            top.append(p)
    return top, [p for p in provs if p not in top]


def toggle_service(pkey, name):
    sel = list(st.session_state.get(pkey, []))
    st.session_state[pkey] = [n for n in sel if n != name] if name in sel else sel + [name]


def service_picker(provs) -> list[str]:
    """Logo tiles for the top services; everything else under 'More'."""
    pkey = f"svc_sel_{region}"
    names = [p["name"] for p in provs]
    if pkey not in st.session_state:
        st.session_state[pkey] = ["Netflix"] if "Netflix" in names else names[:1]
    sel = st.session_state[pkey]
    top, rest = order_services(provs)

    cols = st.columns(TOP_SERVICES + 1, gap="small")
    for col, p in zip(cols, top):
        on = p["name"] in sel
        with col:
            logo = (f"<img src='{p['logo']}'>" if p["logo"]
                    else "<div style='height:64px'></div>")
            st.markdown(f"<div class='rr-svc {'on' if on else ''}'>{logo}</div>",
                        unsafe_allow_html=True)
            st.button(("✓ " if on else "") + short_name(p["name"]),
                      key=f"svc_{region}_{p['id']}", on_click=toggle_service,
                      args=(pkey, p["name"]), type="primary" if on else "secondary",
                      help=p["name"])
    extra = []
    if rest:
        with cols[-1]:
            st.markdown("<div class='rr-svc'><div style='height:64px;display:flex;"
                        "align-items:center;justify-content:center;font-size:1.6rem'>＋</div>"
                        "</div>", unsafe_allow_html=True)
            with st.popover("More", help="Other services in this country"):
                extra = st.multiselect("Other services", [p["name"] for p in rest],
                                       key=f"f_more_{region}")
    return [n for n in names if n in sel or n in extra]


def page_discover():
    header("Discover", f"Pick a mood and the services you have. The Shortlist checks what's on "
                       f"them in {country} and ranks it by IMDb.")
    if not tmdb_key:
        need_key()
    try:
        provs = providers(tmdb_key, region)
    except core.ApiError as e:
        st.error(str(e))
        return
    if not provs:
        st.info(f"No streaming services are tracked for {country}.")
        return
    by_name = {p["name"]: p["id"] for p in provs}

    step("1", "What are you in the mood for?")
    st.pills("Mood", list(MOODS), key="mood", on_change=apply_mood,
             label_visibility="collapsed")

    step("2", "Which services do you have?")
    chosen = service_picker(provs)

    step("3", "Fine-tune (optional)")
    c1, c2, c3, c4 = st.columns([1.3, 2.2, 1.3, 1], vertical_alignment="bottom")
    kind = c1.segmented_control("Type", list(KINDS), key="f_kind") or "Both"
    genres = c2.multiselect("Genres", list(core.GENRES), key="f_genres",
                            placeholder="Any genre")
    lang = c3.selectbox("Original language", list(LANGUAGES), key="f_lang",
                        help="The language the title was made in, per TMDB. A US show "
                             "filmed partly in Spanish (e.g. Narcos) counts as English.")
    with c4.popover("⚙️ More filters"):
        rating_l = st.segmented_control("Minimum IMDb rating", list(RATINGS),
                                        key="f_rating") or "Any"
        pop_l = st.segmented_control("How well-known", list(POPULARITY),
                                     key="f_popularity") or "Any"
        era_l = st.segmented_control("Released", list(ERAS), key="f_era") or "Any time"
        pool = st.segmented_control(
            "Pull titles from", list(POOLS), key="f_pool",
            help="Which titles get fetched before ranking: trending now, most voted ever, "
                 "or highest TMDB score.") or "Trending"
        depth = st.segmented_control(
            "Search depth", list(DEPTHS), key="f_depth",
            help="Titles checked per service. Deeper finds more; slower the first time.") \
            or "Standard"
        show_unrated = st.toggle("Include titles with no IMDb rating yet", key="f_unrated",
                                 help="New or regional titles that TMDB hasn't linked to IMDb.")
        st.button("↺ Reset filters", on_click=reset_filters)

    mood_g = {} if genres else st.session_state.get("mood_genres", {})
    all_g = tuple(genres) or tuple(mood_g.get("all_genres", ()))
    any_g = tuple(mood_g.get("any_genres", ()))
    chips = [kind, " + ".join(genres) or ("mood picks" if mood_g else "all genres"), lang.lower(),
             f"IMDb {rating_l}" if rating_l != "Any" else "any rating",
             pop_l.lower() if pop_l != "Any" else "any popularity", era_l.lower()]
    st.caption("Showing: " + " · ".join(chips))

    if not chosen:
        st.info("Tap at least one service above.")
        return
    kinds = core.kinds_for_genres(KINDS[kind], all_g, any_g)
    if not kinds:
        st.warning(f"TMDB has no matching genre for {kind.lower()}. "
                   "Switch Type to Movies or Both.")
        return

    filters = (("genres", all_g), ("any_genres", any_g), ("language", LANGUAGES[lang]),
               ("pool", POOLS[pool]), ("years", ERAS[era_l]))
    try:
        with st.spinner(f"Checking {', '.join(map(short_name, chosen))} in {country}…"):
            rows = catalogue(tmdb_key, region, tuple(by_name[n] for n in chosen),
                             tuple(chosen), kinds, DEPTHS[depth], filters)
    except core.ApiError as e:
        st.error(str(e))
        return
    if not rows:
        st.warning("Nothing on these services matches. Try fewer genres or another era.")
        return

    df = add_ratings(pd.DataFrame(rows))
    lo, hi = POPULARITY[pop_l]
    keep = (df["votes"].fillna(0).between(lo, hi)
            & (df["imdb"].fillna(0) >= RATINGS[rating_l]))
    view = df[keep | (df["imdb"].isna() & show_unrated)]
    # ---- results bar
    st.divider()
    h1, h2, h3, h4 = st.columns([2.6, 1.4, 1.1, 1], vertical_alignment="bottom")
    sort = h2.selectbox("Sort by", list(SORTS), key="f_sort")
    layout = h3.segmented_control("View", ["Posters", "Table"], key="layout",
                                  default="Posters") or "Posters"
    surprise = h4.button("🎲 Surprise me", disabled=view.empty, type="primary")
    with h1:
        st.markdown(f"### {len(view)} titles worth a look")
        st.caption(f"Sorted by **{sort}**: {SORTS[sort]}")

    with st.popover("ℹ️ How is this list built?"):
        st.markdown(
            f"1. **Pull:** asks TMDB (streaming data by JustWatch) for up to "
            f"{DEPTHS[depth]} *{pool.lower()}* titles per service that are on "
            f"{', '.join(chosen)} in {country} and match your type, genres, language and era.\n"
            f"2. **Rate:** gives each one its official IMDb rating and vote count from "
            f"IMDb's daily file.\n"
            f"3. **Filter & sort:** keeps titles matching your rating and popularity choices, "
            f"then sorts by **{sort}**.\n\n"
            f"Scanned **{len(df)}** titles; **{len(view)}** passed. Missing something? "
            "Set *Search depth* to Deep or change *Pull titles from* in More filters."
        )

    if view.empty:
        st.warning("No titles pass these filters. Lower the minimum rating or set "
                   "*How well-known* to Any in ⚙️ More filters.")
        return

    order = {
        "Smart score": ["smart", "votes"], "IMDb rating": ["imdb", "votes"],
        "Most voted": ["votes", "imdb"], "Trending": ["popularity"],
        "Newest": ["date", "popularity"],
    }[sort]
    view = view.sort_values(order, ascending=False, na_position="last")

    if surprise:
        pick = view.head(30).sample(1, random_state=random.randint(0, 10**6)).iloc[0]
        details_dialog(pick["kind"], int(pick["tmdb_id"]))

    sig = f"{region}|{chosen}|{kinds}|{filters}|{pop_l}|{rating_l}|{sort}"
    if layout == "Posters":
        shown = st.session_state.get("shown", {}).get(sig, 18)
        poster_grid(view.head(shown), ns="disc")
        if len(view) > shown:
            if st.button(f"Show more ({len(view) - shown} left)"):
                st.session_state.setdefault("shown", {})[sig] = shown + 18
                st.rerun()
    else:
        table = pd.DataFrame({
            "Poster": view["poster"], "Title": view["title"], "Year": view["year"],
            "Type": view["kind"].map(KIND_LABEL), "IMDb": view["imdb"], "Votes": view["votes"],
            "Smart score": view["smart"], "Genres": view["genres"], "On": view["platforms"],
        })
        st.caption("Click a row to open its details. Click a column header to re-sort.")
        event = st.dataframe(
            table, hide_index=True, width="stretch", height=620,
            on_select="rerun", selection_mode="single-row", key=f"tbl_{hash(sig)}",
            column_config={
                "Poster": st.column_config.ImageColumn("Poster", width="small"),
                "Year": st.column_config.NumberColumn("Year", format="%d"),
                "IMDb": st.column_config.NumberColumn("IMDb", format="⭐ %.1f"),
                "Votes": st.column_config.NumberColumn("Votes", format="localized"),
                "Smart score": st.column_config.ProgressColumn(
                    "Smart score", min_value=0, max_value=10, format="%.2f"),
            },
        )
        sel = event.selection.rows
        if sel and not surprise:
            row = view.iloc[sel[0]]
            token = (row["kind"], int(row["tmdb_id"]))
            if st.session_state.get("last_row") != token:
                st.session_state["last_row"] = token
                details_dialog(*token)
        if not sel:
            st.session_state["last_row"] = None

    st.download_button(
        "⬇️ Download this list (CSV)",
        view[["title", "year", "kind", "imdb", "votes", "smart", "genres", "platforms",
              "imdb_id"]].to_csv(index=False).encode("utf-8-sig"),
        file_name=f"shortlist_{region}.csv", mime="text/csv",
    )


# --------------------------------------------------------------------------
# Page: Search
# --------------------------------------------------------------------------
def search_flow(text, ns):
    try:
        cands = search(tmdb_key, text)
    except core.ApiError as e:
        st.error(str(e))
        return
    if not cands:
        st.warning("No match. Try the original title, or add the year, e.g. “dune 2021”.")
        return
    labels = [f"{c['title']} ({c['year'] or '—'}) · {KIND_LABEL[c['kind']]}" for c in cands]
    i = st.selectbox("Best match (change it if I picked the wrong one)", range(len(cands)),
                     format_func=lambda i: labels[i], key=f"{ns}_pick_{text}")
    st.divider()
    show_card(cands[i]["kind"], cands[i]["tmdb_id"], ns=ns)


def page_search():
    header("Search", "Any movie or series. Typos and hints like “the office us” or "
                     "“dune 2021” are fine.")
    if not tmdb_key:
        need_key()
    q = st.text_input("Title", placeholder="🔎  e.g. the office us · dune 2021 · الهيبة",
                      label_visibility="collapsed")
    if q.strip():
        search_flow(q.strip(), "s")
        return

    step("🔥", f"Popular right now on Netflix in {country}")
    try:
        provs = providers(tmdb_key, region)
        netflix = next((p for p in provs if p["name"] == "Netflix"), provs[0] if provs else None)
        if netflix:
            rows = catalogue(tmdb_key, region, (netflix["id"],), (netflix["name"],),
                             ("tv", "movie"), 40, (("pool", "popularity.desc"),))
            df = add_ratings(pd.DataFrame(rows)).sort_values("popularity", ascending=False)
            poster_grid(df.head(12), ns="trend")
    except core.ApiError as e:
        st.caption(str(e))


# --------------------------------------------------------------------------
# Page: Paste a link
# --------------------------------------------------------------------------
# def page_link():
#     header("Paste a link", "Copy a link from Netflix, Shahid, OSN+, Prime Video or Apple TV "
#                            "and get its ratings instantly.")
#     if not tmdb_key:
#         need_key()
#     url = st.text_input("Link", placeholder="🔗  https://www.netflix.com/ae/title/80057281",
#                         label_visibility="collapsed")
#     if not url.strip():
#         return
#     guess = ""
#     try:
#         with st.spinner("Reading the page…"):
#             found = page_title(url.strip())
#         guess = found["title"]
#         where = "page title" if found["source"] == "page" else "link"
#         st.caption(f"Read from the {where}: “{found['raw']}”")
#     except core.ApiError as e:
#         st.warning(str(e))
#     lq = st.text_input("Title to look up (edit it if it's off)", value=guess,
#                        key=f"link_q_{url.strip()}")
#     if lq.strip():
#         search_flow(lq.strip(), "l")


# --------------------------------------------------------------------------
# Page: Watchlist
# --------------------------------------------------------------------------
def page_watchlist():
    header("Watchlist", "Titles you saved. Kept for this browser session; download to keep "
                        "them.")
    wl = st.session_state["watchlist"]
    if not wl:
        st.info("Nothing saved yet. Tap ☆ under any poster, or **Save to watchlist** in a "
                "title's details.")
        return
    df = pd.DataFrame(list(wl.values()))
    df["imdb"] = df["imdb"].astype(float)
    df = df.sort_values("imdb", ascending=False, na_position="last")
    poster_grid(df, ns="wl")
    c1, c2, _ = st.columns([1, 1, 3])
    c1.download_button("⬇️ Download (CSV)",
                       df.drop(columns=["poster"]).to_csv(index=False).encode("utf-8-sig"),
                       file_name="shortlist_watchlist.csv", mime="text/csv")
    if c2.button("Clear watchlist"):
        st.session_state["watchlist"] = {}
        st.rerun()


# --------------------------------------------------------------------------
# Page: About
# --------------------------------------------------------------------------
def page_about():
    header("About The Shortlist", "What's actually worth watching on the services you already "
                             "pay for?")
    st.markdown(
        "No AI involved, just three public data sources joined together.\n\n"
        "| What | Source |\n|---|---|\n"
        "| Titles, posters, which service has what in your country | TMDB, with streaming data by JustWatch |\n"
        "| IMDb rating and vote count | IMDb's official daily ratings file |\n"
        "| Rotten Tomatoes, Metacritic, awards | OMDb |\n\n"
        "**Smart score** works like IMDb's own Top 250 formula: a title's rating is pulled "
        "toward the average until enough people have voted, so titles with few votes can't "
        "jump to the top on a handful of 10s.\n\n"
        "#### Getting the API keys (both free)\n"
        "**TMDB (required):** sign up at [themoviedb.org](https://www.themoviedb.org/signup), "
        "verify your email, open [Settings → API](https://www.themoviedb.org/settings/api), "
        "request a developer key and copy the **API Read Access Token**.\n\n"
        "**OMDb (optional):** [omdbapi.com/apikey.aspx](https://www.omdbapi.com/apikey.aspx), "
        "pick **FREE**, then click the activation link in the email."
    )
    st.caption(
        "This product uses the TMDB API but is not endorsed or certified by TMDB. "
        "Streaming availability data by JustWatch. Information courtesy of IMDb "
        "(https://www.imdb.com). Used with permission. Rotten Tomatoes and Metacritic scores "
        "via OMDb."
    )


{
    "Discover": page_discover,
    "Search": page_search,
    "Watchlist": page_watchlist,
    "About": page_about,
}.get(page or "Discover", page_discover)()
