#!/usr/bin/env python3
"""Weekly liveness + accuracy check for the portfolio's "Live sites" section.

Runs in GitHub Actions (see .github/workflows/sites-liveness.yml). It makes
sure every card shown on https://veeresh-bikkaneti.github.io/ is live and
accurate, and that no live site is missing or sneaking in unstyled.

FAIL (workflow fails, an issue is opened/updated):
  - a card's live-site URL does not return HTTP 200
  - a card's repo has been renamed on GitHub (the API answers under the
    new name, so the repo lookup succeeds while the card's name and
    github.io link are stale — this is how the antigravity-local →
    homeport rename slipped past this check)
  - a card links to its repo's github.io URL while that repo's GitHub
    Pages is disabled (cards hosted elsewhere, e.g. Cloudflare Workers,
    and private repos are exempt — their URLs are still verified)
  - a repo has Pages enabled (has_pages) but its site does not return 200
    AND the repo has been untouched for over 180 days (a stale flag —
    this is how the retired ai-subdomains project kept appearing after
    its page was deleted; an active repo whose root 404s is only a
    warning, since file/media hosts serve files without an index page)

WARN (printed in the report, does not fail the run):
  - a repo has a live Pages site but no card in index.html (it can only
    appear via the page's auto-discover script, with a generic icon)
  - a card's description differs from the repo's current GitHub
    description (static card copy is editorial, so this is a heads-up,
    not an error)

Usage: python3 scripts/check_live_sites.py [--file index.html]
              [--owner veeresh-bikkaneti] [--report report.md]
Exit code: 1 if any FAIL, else 0. Standard library only.
"""

import argparse
from datetime import datetime, timezone
import json
import os
import re
import sys
import urllib.error
import urllib.request
from html.parser import HTMLParser

TIMEOUT = 25
UA = {"User-Agent": "sites-liveness-check/1.0"}


def http_status(url):
    """Return the final HTTP status for url, or None if unreachable."""
    req = urllib.request.Request(url, headers=UA, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            resp.read(512)
            return resp.status
    except urllib.error.HTTPError as e:
        return e.code
    except Exception:
        return None


def gh_api(path, token):
    """GET a GitHub API path; return parsed JSON or None on failure."""
    headers = dict(UA)
    headers["Accept"] = "application/vnd.github+json"
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(f"https://api.github.com{path}", headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except Exception:
        return None


class SitesCards(HTMLParser):
    """Collect the cards of the <section id="sites"> in index.html."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.in_sites = False
        self.section_depth = 0
        self.cards = []
        self.card = None
        self.capture = None  # 'desc' while inside the card's first <p>
        self.in_h3 = False

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "section":
            if a.get("id") == "sites":
                self.in_sites = True
                self.section_depth = 1
            elif self.in_sites:
                self.section_depth += 1
            return
        if not self.in_sites:
            return
        if tag == "article" and a.get("data-repo"):
            self.card = {"repo": a["data-repo"], "url": "", "desc": ""}
        elif self.card is not None:
            if tag == "h3":
                self.in_h3 = True
            elif tag == "a" and self.in_h3 and not self.card["url"]:
                self.card["url"] = a.get("href", "")
            elif tag == "p" and not self.card["desc"] and self.capture is None:
                self.capture = "desc"

    def handle_endtag(self, tag):
        if tag == "section" and self.in_sites:
            self.section_depth -= 1
            if self.section_depth == 0:
                self.in_sites = False
            return
        if not self.in_sites or self.card is None:
            return
        if tag == "h3":
            self.in_h3 = False
        elif tag == "p" and self.capture == "desc":
            self.capture = None
        elif tag == "article":
            self.card["desc"] = " ".join(self.card["desc"].split())
            self.cards.append(self.card)
            self.card = None

    def handle_data(self, data):
        if self.capture == "desc" and self.card is not None:
            self.card["desc"] += data


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--file", default="index.html")
    ap.add_argument("--owner", default="veeresh-bikkaneti")
    ap.add_argument("--report", default="")
    args = ap.parse_args()

    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or ""
    fails, warns = [], []

    page_text = open(args.file, encoding="utf-8").read()
    # Repos the page's auto-discover script is told never to list
    # (e.g. meridian-media, a media host with no index page).
    m = re.search(r"EXCLUDED\s*=\s*new Set\(\[([^\]]*)\]\)", page_text)
    excluded = set()
    if m:
        excluded = {n.strip().strip("\"'").lower() for n in m.group(1).split(",") if n.strip()}
    parser = SitesCards()
    parser.feed(page_text)
    cards = parser.cards
    if not cards:
        fails.append("No #sites cards found in index.html — parser or page structure changed.")
        cards = []

    card_repos = set()
    for c in cards:
        card_repos.add(c["repo"].lower())
        status = http_status(c["url"]) if c["url"] else None
        if status != 200:
            fails.append(f"**{c['repo']}** — card links to {c['url']} which returned "
                         f"{status if status else 'no response (unreachable)'} (expected 200).")
        info = gh_api(f"/repos/{args.owner}/{c['repo']}", token)
        if info is None:
            # A private repo is invisible to this token: not an error.
            # The URL check above is the part that must hold.
            warns.append(f"**{c['repo']}** — repo not visible via the GitHub API "
                         f"(private repo?) — Pages and description checks skipped; "
                         f"the live URL was still verified.")
            continue
        actual_name = info.get("name") or ""
        if actual_name and actual_name.lower() != c["repo"].lower():
            fails.append(f"**{c['repo']}** — this repo was renamed to "
                         f"**{actual_name}** on GitHub, so the card's name and link "
                         f"are stale. Its site now lives at "
                         f"https://{args.owner}.github.io/{actual_name}/ — update the "
                         f"card's data-repo, title, and links to match.")
        if c["url"].startswith(f"https://{args.owner}.github.io/") and not info.get("has_pages"):
            fails.append(f"**{c['repo']}** — GitHub Pages is disabled for this repo, "
                         f"but its card is still listed.")
        repo_desc = " ".join((info.get("description") or "").split())
        if repo_desc != c["desc"]:
            warns.append(f"**{c['repo']}** — description drift. Card: “{c['desc']}” "
                         f"vs repo: “{repo_desc or '(empty)'}”.")

    repos = gh_api(f"/users/{args.owner}/repos?per_page=100", token) or []
    self_repo = f"{args.owner}.github.io".lower()
    for r in repos:
        name = r["name"]
        if name.lower() == self_repo or not r.get("has_pages"):
            continue
        if name.lower() in excluded:
            continue  # curated out of the auto-discover list on purpose
        if name.lower() in card_repos:
            continue
        url = f"https://{args.owner}.github.io/{name}/"
        status = http_status(url)
        if status != 200:
            # A repo with no index page 404s at its root even while Pages
            # serves its files (e.g. a media host the game loads from).
            # Only an untouched repo counts as a stale flag.
            pushed = r.get("pushed_at") or ""
            try:
                last_push = datetime.strptime(pushed, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
                idle_days = (datetime.now(timezone.utc) - last_push).days
            except ValueError:
                idle_days = 9999
            if idle_days > 180:
                fails.append(f"**{name}** — Pages is enabled (has_pages) but {url} returned "
                             f"{status if status else 'no response'}, and the repo has been "
                             f"untouched for {idle_days} days — stale flag on a dead or "
                             f"retired site. Disable Pages on the repo or restore the site.")
            else:
                warns.append(f"**{name}** — Pages root {url} returned "
                             f"{status if status else 'no response'}, but the repo is active "
                             f"(last push {idle_days}d ago) — likely a file/media host with "
                             f"no index page, not a visitable site.")
            warns.append(f"**{name}** — live Pages site with no card in index.html "
                         f"(it can only appear via the auto-discover script, unstyled).")

    lines = [f"## Live sites check — {len(cards)} cards", ""]
    if fails:
        lines += ["### ❌ Problems", ""] + [f"- {f}" for f in fails] + [""]
    if warns:
        lines += ["### ⚠️ Heads-up (not failures)", ""] + [f"- {w}" for w in warns] + [""]
    if not fails and not warns:
        lines += ["All cards are live, Pages flags are truthful, and descriptions match.", ""]
    report = "\n".join(lines)
    print(report)
    if args.report:
        open(args.report, "w", encoding="utf-8").write(report)
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
