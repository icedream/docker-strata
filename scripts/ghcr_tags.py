#!/usr/bin/env python3
"""Fetch every GHCR tag page without exposing the bearer token to another host."""

import argparse
import json
import os
import re
import urllib.parse
import urllib.request

TIMEOUT_SECONDS = 30
DEFAULT_MAX_PAGES = 100


def _request(url, token=None):
    headers = {"Accept": "application/json"}
    if token is not None:
        headers["Authorization"] = f"Bearer {token}"
    return urllib.request.Request(url, headers=headers)


def fetch_access_token(host, repository, opener=urllib.request.urlopen):
    query = urllib.parse.urlencode({"scope": f"repository:{repository}:pull"})
    url = f"https://{host}/token?{query}"
    with opener(_request(url), timeout=TIMEOUT_SECONDS) as response:
        payload = json.load(response)
    token = payload.get("token")
    if not isinstance(token, str) or not token:
        raise RuntimeError("invalid token response")
    return token


def _next_url(current_url, link):
    for part in link.split(","):
        match = re.match(r'\s*<([^>]+)>\s*;\s*rel="?next"?\s*$', part)
        if match:
            return urllib.parse.urljoin(current_url, match.group(1))
    return None


def fetch_tags(host, repository, token, opener=urllib.request.urlopen, max_pages=DEFAULT_MAX_PAGES):
    if max_pages < 1:
        raise ValueError("max_pages must be positive")
    current_url = f"https://{host}/v2/{repository}/tags/list"
    origin_netloc = urllib.parse.urlsplit(current_url).netloc
    visited = set()
    pages = []
    tags = []
    while current_url is not None:
        if current_url in visited:
            raise RuntimeError("pagination loop")
        if len(pages) >= max_pages:
            raise RuntimeError("too many tag pages")
        visited.add(current_url)
        with opener(_request(current_url, token), timeout=TIMEOUT_SECONDS) as response:
            payload = json.load(response)
            link = response.headers.get("Link")
        page_tags = payload.get("tags")
        if not isinstance(page_tags, list) or not all(isinstance(tag, str) for tag in page_tags):
            raise RuntimeError("invalid tags response")
        pages.append(page_tags)
        tags.extend(page_tags)
        if link is None:
            current_url = None
            continue
        current_url = _next_url(current_url, link)
        if current_url is not None and urllib.parse.urlsplit(current_url).netloc != origin_netloc:
            raise RuntimeError("pagination host changed")
    return tags


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("host")
    parser.add_argument("repository")
    args = parser.parse_args()
    token = os.environ.get("GHCR_TOKEN") or fetch_access_token(args.host, args.repository)
    for tag in fetch_tags(args.host, args.repository, token):
        print(tag)


if __name__ == "__main__":
    main()
