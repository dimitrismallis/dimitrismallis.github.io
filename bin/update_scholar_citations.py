#!/usr/bin/env python

import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
import yaml
from datetime import datetime


def load_scholar_user_id() -> str:
    """Load the Google Scholar user ID from the configuration file."""
    config_file = "_data/socials.yml"
    if not os.path.exists(config_file):
        print(
            f"Configuration file {config_file} not found. Please ensure the file exists and contains your Google Scholar user ID."
        )
        sys.exit(1)
    try:
        with open(config_file, "r") as f:
            config = yaml.safe_load(f)
        scholar_user_id = config.get("scholar_userid")
        if not scholar_user_id:
            print(
                "No 'scholar_userid' found in the configuration file. Please add 'scholar_userid' to _data/socials.yml."
            )
            sys.exit(1)
        return scholar_user_id
    except yaml.YAMLError as e:
        print(
            f"Error parsing YAML file {config_file}: {e}. Please check the file for correct YAML syntax."
        )
        sys.exit(1)


SCHOLAR_USER_ID: str = load_scholar_user_id()
OUTPUT_FILE: str = "_data/citations.yml"


# LOCAL PATCH (not upstream): Google blocks scholarly's scrapes from GitHub's runner
# IPs most days, so with a SERPAPI_KEY set the counts come from SerpApi's Google
# Scholar Author API instead. One request returns up to 100 papers with their counts,
# so a refresh costs one search of the plan's monthly quota. Without a key the script
# falls back to scraping with scholarly, as upstream does.
SERPAPI_URL: str = "https://serpapi.com/search.json"
SERPAPI_PAGE_SIZE: int = 100


def fetch_publications_serpapi(api_key: str) -> tuple:
    """Return (profile totals, [(pub_id, title, year, citations)]), via SerpApi."""
    publications = []
    profile = {}
    start = 0
    while True:
        query = urllib.parse.urlencode(
            {
                "engine": "google_scholar_author",
                "author_id": SCHOLAR_USER_ID,
                "num": SERPAPI_PAGE_SIZE,
                "start": start,
                "api_key": api_key,
            }
        )
        try:
            with urllib.request.urlopen(f"{SERPAPI_URL}?{query}", timeout=60) as resp:
                data = json.load(resp)
        except urllib.error.HTTPError as e:
            # SerpApi puts the reason (bad key, quota used up, ...) in the JSON body.
            try:
                reason = json.load(e).get("error", e.reason)
            except Exception:
                reason = e.reason
            raise RuntimeError(f"SerpApi returned HTTP {e.code}: {reason}") from None
        if data.get("error"):
            raise RuntimeError(f"SerpApi error: {data['error']}")

        if not profile:
            # cited_by.table is [{"citations": {"all": N, ...}}, {"h_index": ...}, ...]
            table = {}
            for row in (data.get("cited_by") or {}).get("table", []):
                table.update(row)
            profile = {
                "citations": (table.get("citations") or {}).get("all"),
                "h_index": (table.get("h_index") or {}).get("all"),
                "i10_index": (table.get("i10_index") or {}).get("all"),
            }

        articles = data.get("articles", [])
        for article in articles:
            publications.append(
                (
                    article.get("citation_id"),
                    article.get("title", "Unknown Title"),
                    article.get("year") or "Unknown Year",
                    (article.get("cited_by") or {}).get("value") or 0,
                )
            )
        if len(articles) < SERPAPI_PAGE_SIZE:
            return profile, publications
        start += SERPAPI_PAGE_SIZE


def fetch_publications_scholarly() -> tuple:
    """Return (profile totals, [(pub_id, title, year, citations)]), via scholarly."""
    from scholarly import scholarly

    scholarly.set_timeout(15)
    scholarly.set_retries(3)
    author = scholarly.search_author_id(SCHOLAR_USER_ID)
    author_data = scholarly.fill(author)
    if not author_data or "publications" not in author_data:
        raise RuntimeError("no publications in the author data")
    profile = {
        "citations": author_data.get("citedby"),
        "h_index": author_data.get("hindex"),
        "i10_index": author_data.get("i10index"),
    }
    return profile, [
        (
            pub.get("pub_id") or pub.get("author_pub_id"),
            pub.get("bib", {}).get("title", "Unknown Title"),
            pub.get("bib", {}).get("pub_year", "Unknown Year"),
            pub.get("num_citations", 0),
        )
        for pub in author_data["publications"]
    ]


def get_scholar_citations() -> None:
    """Fetch and update Google Scholar citation data."""
    print(f"Fetching citations for Google Scholar ID: {SCHOLAR_USER_ID}")
    today = datetime.now().strftime("%Y-%m-%d")

    # LOCAL PATCH (one line, not upstream): the old/new comparison further down reads
    # `existing_data`, which upstream only assigns inside the `os.path.exists` branch
    # below. With no _data/citations.yml yet that comparison raises UnboundLocalError
    # after the scrape has already run, and the file is never written -- so a fresh
    # site cannot bootstrap. Drop this once upstream initialises it.
    existing_data = None

    # Check if the output file was already updated today
    if os.path.exists(OUTPUT_FILE):
        try:
            with open(OUTPUT_FILE, "r") as f:
                existing_data = yaml.safe_load(f)
            if (
                existing_data
                and "metadata" in existing_data
                and "last_updated" in existing_data["metadata"]
            ):
                print(f"Last updated on: {existing_data['metadata']['last_updated']}")
                if existing_data["metadata"]["last_updated"] == today:
                    print("Citations data is already up-to-date. Skipping fetch.")
                    return
        except Exception as e:
            print(
                f"Warning: Could not read existing citation data from {OUTPUT_FILE}: {e}. The file may be missing or corrupted."
            )

    citation_data = {"metadata": {"last_updated": today}, "papers": {}}

    api_key = os.environ.get("SERPAPI_KEY", "").strip()
    source = "SerpApi" if api_key else "scholarly"
    try:
        if api_key:
            profile, publications = fetch_publications_serpapi(api_key)
        else:
            profile, publications = fetch_publications_scholarly()
    except Exception as e:
        print(
            f"Error fetching author data from Google Scholar ({source}) for user ID '{SCHOLAR_USER_ID}': {e}"
        )
        sys.exit(1)

    if not publications:
        print(f"No publications found for user ID '{SCHOLAR_USER_ID}' ({source}).")
        sys.exit(1)

    for pub_id, title, year, citations in publications:
        if not pub_id:
            print(f"Warning: No ID found for publication: {title}. This publication will be skipped.")
            continue
        print(f"Found: {title} ({year}) - Citations: {citations}")
        citation_data["papers"][pub_id] = {
            "title": title,
            "year": str(year),
            "citations": int(citations),
        }

    # LOCAL ADDITION: profile-wide totals, shown on the About page. Kept out of
    # "papers", which is all the badge plugin reads.
    profile = {k: int(v) for k, v in profile.items() if v is not None}
    if profile:
        citation_data["profile"] = profile
        print(f"Profile totals: {profile}")

    # Compare new data with existing data
    if (
        existing_data
        and existing_data.get("papers") == citation_data["papers"]
        and existing_data.get("profile") == citation_data.get("profile")
    ):
        print("No changes in citation data. Skipping file update.")
        return

    try:
        with open(OUTPUT_FILE, "w") as f:
            yaml.dump(citation_data, f, width=1000, sort_keys=True)
        print(f"Citation data saved to {OUTPUT_FILE}")
    except Exception as e:
        print(
            f"Error writing citation data to {OUTPUT_FILE}: {e}. Please check file permissions and disk space."
        )
        sys.exit(1)


if __name__ == "__main__":
    try:
        get_scholar_citations()
    except Exception as e:
        print(f"Unexpected error: {e}")
        sys.exit(1)
