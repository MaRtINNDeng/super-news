"""Collect dated public RSS and Atom metadata for the site."""

import json
import re
import sys
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime
from html import unescape
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from urllib.request import Request, urlopen


FEEDS = [
    ("world", "BBC", "report", "https://feeds.bbci.co.uk/news/world/rss.xml"),
    ("world", "The Guardian", "report", "https://www.theguardian.com/world/rss"),
    ("world", "Al Jazeera", "report", "https://www.aljazeera.com/xml/rss/all.xml"),
    ("world", "France 24", "report", "https://www.france24.com/en/rss"),
    ("ai", "TechCrunch", "report", "https://techcrunch.com/category/artificial-intelligence/feed/"),
    ("ai", "The Verge", "report", "https://www.theverge.com/rss/ai-artificial-intelligence/index.xml"),
    ("ai", "MIT Technology Review", "report", "https://www.technologyreview.com/topic/artificial-intelligence/feed"),
    ("ai", "OpenAI", "primary", "https://openai.com/news/rss.xml"),
    ("robotics", "IEEE Spectrum", "report", "https://spectrum.ieee.org/feeds/topic/robotics.rss"),
    ("robotics", "Robotics & Automation News", "report", "https://roboticsandautomationnews.com/feed/"),
]
OMIT = re.compile(r"/(?:opinion|podcasts?|letters|video|shorts|programs|gallery|liveblogs?)/", re.I)
ROUNDUP = re.compile(r"\byear in review\b|\btop \d+ .+ (?:stories|trends) of 20\d\d\b|\bbuying guide\b", re.I)
ROBOTICS = re.compile(r"\b(?:robots?|robotics?|humanoids?|robotaxis?|cobots?|machine vision|autonomous (?:vehicles?|forklifts?)|driverless)\b", re.I)
NOW = datetime.now(UTC)
CUTOFF = NOW - timedelta(days=22)


def name(node):
    return node.tag.rsplit("}", 1)[-1]


def children(entry, key):
    return [child for child in entry if name(child) == key]


def text(entry, *keys):
    for key in keys:
        fields = children(entry, key)
        if fields:
            value = "".join(fields[0].itertext()).strip()
            if value:
                return value
    return ""


def plain(value):
    return " ".join(unescape(re.sub(r"<[^>]+>", " ", value)).split())


def publication(value):
    try:
        date = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        try:
            date = parsedate_to_datetime(value)
        except (ValueError, TypeError, OverflowError):
            return None
    if not date.tzinfo or not CUTOFF <= date <= NOW:
        return None
    return date.astimezone(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def article_link(entry):
    for field in children(entry, "link"):
        if field.get("rel", "alternate") != "alternate":
            continue
        value = field.get("href") or field.text or ""
        url = urlsplit(value.strip())
        if url.scheme != "https" or not url.hostname or OMIT.search(url.path):
            continue
        query = [(key, val) for key, val in parse_qsl(url.query)
                 if not key.lower().startswith("utm_") and key.lower() not in {"cmp", "at_medium", "at_campaign", "fbclid"}]
        return urlunsplit((url.scheme, url.netloc, url.path, urlencode(query), ""))
    return ""


def collect(feed):
    category, source, kind, address = feed
    request = Request(address, headers={"User-Agent": "SuperNews/1.0 (public feed reader)", "Accept": "application/rss+xml, application/atom+xml, application/xml, text/xml"})
    with urlopen(request, timeout=12) as response:
        payload = response.read(2_000_001)
    if len(payload) > 2_000_000:
        raise ValueError("feed exceeded the size limit")
    xml = ET.fromstring(payload)
    if name(xml) not in {"rss", "feed", "RDF"}:
        raise ValueError("unrecognized feed format")
    records = []
    for entry in xml.iter():
        if name(entry) not in {"item", "entry"}:
            continue
        published_at = publication(text(entry, "pubDate", "published", "date"))
        title = plain(text(entry, "title"))
        url = article_link(entry)
        if not title or not published_at or not url or ROUNDUP.search(title):
            continue
        if category == "robotics" and not ROBOTICS.search(title):
            continue
        summary = plain(text(entry, "description", "summary"))
        summary = re.split(r"\b(?:Continue reading|The post .+ appeared first on)\b", summary)[0].strip()
        if len(summary) > 120:
            summary = summary[:117].rsplit(" ", 1)[0] + "…"
        records.append({
            "category": category,
            "name": source,
            "kind": kind,
            "title": title,
            "url": url,
            "publishedAt": published_at,
            "excerpt": summary,
        })
    return records


def main():
    records = []
    successful = 0
    with ThreadPoolExecutor(max_workers=8) as executor:
        tasks = [executor.submit(collect, feed) for feed in FEEDS]
        for feed, task in zip(FEEDS, tasks):
            try:
                batch = task.result()
            except Exception as error:
                print(f"{feed[1]}: {error}", file=sys.stderr)
                continue
            successful += 1
            records.extend(batch)
            print(f"{feed[1]}: {len(batch)} dated entries", file=sys.stderr)
    if not successful:
        raise SystemExit("No feeds could be read. The existing archive is preserved.")
    print(json.dumps(records, ensure_ascii=True, separators=(",", ":")))


if __name__ == "__main__":
    main()
