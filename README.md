# 🎬 The Shortlist

**What's actually worth watching on the services you already pay for?**
The Shortlist checks what's on Netflix, Prime Video, OSN+, Shahid and the rest in your country, then ranks it by IMDb.

## Features

- **Discover:** pick a mood (Trending, All-time greats, Hidden gems, Arabic picks…) and your services. You get a ranked poster wall with genre, language, year, rating and vote filters. Results can be sorted by Smart score, IMDb rating, votes, trending or newest, and each sort comes with a one-line explanation. There's also a 🎲 Surprise me button and a sortable table view.
- **Search:** typo-tolerant search ("the office us", "dune 2021", Arabic titles) showing IMDb, Rotten Tomatoes, Metacritic and TMDB scores, plus where to watch.
- **Watchlist:** save titles with ☆ and export them to CSV.

**Smart score** is IMDb's own Top-250 idea: ratings are pulled toward the average until enough people have voted. That way a 9.0 from 300 votes can't outrank an 8.7 from a million.

No AI needed: the app joins TMDB (catalogues, posters, JustWatch availability), IMDb's daily ratings file and OMDb.

## Run locally

```bash
pip install -r requirements.txt
mkdir -p .streamlit && cp secrets.toml.example .streamlit/secrets.toml   # paste your keys
streamlit run app.py
```

## Keys (both free)

| Key | Needed? | Where |
|---|---|---|
| TMDB | Required | Sign up at themoviedb.org, then go to Settings → API, request a developer key and copy the API Read Access Token |
| OMDb | Optional (adds RT + Metacritic) | omdbapi.com/apikey.aspx, pick FREE, then click the activation link in the email |

## Deploy (GitHub + Streamlit Community Cloud)

1. Push the folder to a GitHub repo. `.gitignore` already keeps `.streamlit/secrets.toml` out.
2. On share.streamlit.io choose **Create app**, then pick the repo and `app.py`.
3. Under **Advanced settings → Secrets**, paste:
   ```toml
   TMDB_KEY = "..."
   OMDB_KEY = "..."
   ```
   With keys in secrets, the sidebar key box is hidden, so visitors don't need their own keys.

## Credits

This product uses the TMDB API but is not endorsed or certified by TMDB. Streaming availability data by JustWatch. Information courtesy of IMDb (https://www.imdb.com), used with permission; IMDb data is for personal, non-commercial use. Rotten Tomatoes and Metacritic scores via OMDb.
