import os
import re
import time

import pandas as pd
import streamlit as st
from apify_client import ApifyClient

MAX_LINKS = 10
ACTOR = "apify/instagram-scraper"
URL_RE = re.compile(r"https?://(?:www\.)?instagram\.com/(?:[\w.]+/)?(reel|reels|p|tv)/([\w-]+)", re.I)


def get_token() -> str:
    try:
        token = st.secrets.get("APIFY_TOKEN", "")
    except Exception:
        token = ""
    return token or os.getenv("APIFY_TOKEN", "")


def parse_links(raw: str):
    """Return (valid [(shortcode, clean_url)], invalid [str]) without duplicates."""
    valid, invalid, seen = [], [], set()
    for line in raw.splitlines():
        line = line.strip()
        if not line:
            continue
        m = URL_RE.search(line)
        if not m:
            invalid.append(line)
            continue
        kind, code = m.group(1).lower(), m.group(2)
        if code in seen:
            continue
        seen.add(code)
        kind = "reel" if kind == "reels" else kind
        valid.append((code, f"https://www.instagram.com/{kind}/{code}/"))
    return valid, invalid


def fetch_views(token: str, links):
    client = ApifyClient(token)
    run = client.actor(ACTOR).call(
        run_input={
            "directUrls": [u for _, u in links],
            "resultsType": "posts",
            "resultsLimit": 1,
            "addParentData": False,
        }
    )
    dataset_id = run["defaultDatasetId"] if isinstance(run, dict) else run.default_dataset_id
    items = client.dataset(dataset_id).list_items().items
    by_code = {str(i.get("shortCode")): i for i in items if i.get("shortCode")}

    rows = []
    for code, url in links:
        item = by_code.get(code)
        if not item:
            rows.append({"Link": url, "Creator": "-", "Views": None,
                         "Plays": None, "Likes": None, "Comments": None,
                         "Status": "Not found / private"})
            continue
        rows.append({
            "Link": url,
            "Creator": item.get("ownerUsername", "-"),
            "Views": item.get("videoViewCount"),
            "Plays": item.get("videoPlayCount"),
            "Likes": item.get("likesCount"),
            "Comments": item.get("commentsCount"),
            "Status": "OK",
        })
    return pd.DataFrame(rows)


st.set_page_config(page_title="Instagram Views Tracker", page_icon="📊", layout="wide")
st.title("📊 Instagram Views Tracker")
st.caption(f"Paste up to {MAX_LINKS} reel/post links (one per line) and get the views.")

token = get_token()
if not token:
    token = st.sidebar.text_input("Apify API token", type="password")
    st.sidebar.caption("Or set APIFY_TOKEN in Streamlit secrets / environment.")

raw = st.text_area(
    "Instagram links",
    height=250,
    placeholder="https://www.instagram.com/reel/XXXXXXXXXXX/\nhttps://www.instagram.com/p/YYYYYYYYYYY/",
)

if st.button("Get views", type="primary"):
    links, bad = parse_links(raw)
    if bad:
        st.warning("Skipped (not valid Instagram links):\n\n" + "\n".join(bad))
    if not token:
        st.error("Add your Apify API token first.")
    elif not links:
        st.error("Add at least one valid Instagram reel/post link.")
    else:
        if len(links) > MAX_LINKS:
            st.warning(f"Only the first {MAX_LINKS} links will be used.")
            links = links[:MAX_LINKS]
        start = time.time()
        with st.spinner("Fetching views... usually 1-2 minutes"):
            try:
                df = fetch_views(token, links)
            except Exception as e:
                st.error(f"Something went wrong: {e}")
                st.stop()
        st.success(f"Done in {time.time() - start:.0f}s at {time.strftime('%H:%M:%S')}")
        st.dataframe(df, use_container_width=True, hide_index=True)
        total = pd.to_numeric(df["Views"], errors="coerce").sum()
        st.metric("Total views", f"{int(total):,}")
        st.download_button("Download CSV", df.to_csv(index=False), "views.csv", "text/csv")
