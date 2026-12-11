"""The pluggable connectors. Official APIs/feeds only (never scrape google.com, LinkedIn, G2, Glassdoor, Crunchbase).
Each connector: available(settings) -> (ok, setup hint); fetch(company, http) -> Ok(list[RawItem]) | Err."""
from __future__ import annotations

import html
import json
import re
import xml.etree.ElementTree as ET
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime

from ..config import Settings
from ..errors import Err, Ok, Result
from .base import CompanyCtx, Http, RawItem


def _strip_html(s: str | None) -> str | None:
    if not s:
        return None
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", s))).strip() or None


def _host(url: str | None) -> str | None:
    m = re.match(r"https?://([^/]+)", url or "")
    return m.group(1).lower().removeprefix("www.") if m else None


def _json(text: str, key: str) -> Result[dict]:
    try:
        return Ok(json.loads(text))
    except (json.JSONDecodeError, TypeError):
        return Err("error", f"{key}: response was not JSON")


class GDELT:
    name, requires, tier = "gdelt", None, "news"
    URL = "https://api.gdeltproject.org/api/v2/doc/doc"

    def available(self, settings: Settings):
        return True, None

    def fetch(self, c: CompanyCtx, http: Http) -> Result[list[RawItem]]:
        res = http.get(self.URL, "gdelt", params={"query": f'"{c.name}"', "mode": "artlist", "format": "json",
                                                   "maxrecords": 50, "timespan": "3months", "sort": "datedesc"})
        if isinstance(res, Err):
            return res
        if not res.value.strip():
            return Ok([])  # GDELT returns an empty body when nothing matches
        data = _json(res.value, "gdelt")
        if isinstance(data, Err):
            return data
        out = []
        for a in data.value.get("articles", []):
            try:
                ts = datetime.strptime(a.get("seendate", ""), "%Y%m%dT%H%M%SZ").replace(tzinfo=UTC)
            except ValueError:
                ts = None
            out.append(RawItem("gdelt", "news", a["url"], a.get("title", "").strip(), None, a.get("domain"),
                               f"https://{a.get('domain')}" if a.get("domain") else None, ts, raw=a))
        return Ok(out)


class GoogleNewsRSS:
    name, requires, tier = "gnews", None, "news"
    URL = "https://news.google.com/rss/search"

    def available(self, settings: Settings):
        return True, None

    def fetch(self, c: CompanyCtx, http: Http) -> Result[list[RawItem]]:
        res = http.get(self.URL, "gnews", params={"q": f'"{c.name}"', "hl": "en-US", "gl": "US", "ceid": "US:en"})
        if isinstance(res, Err):
            return res
        try:
            root = ET.fromstring(res.value)
        except ET.ParseError:
            return Err("error", "gnews: response was not RSS")
        out = []
        for it in root.iter("item"):
            title = (it.findtext("title") or "").strip()
            src = it.find("source")
            publisher = src.text.strip() if src is not None and src.text else None
            if publisher and title.endswith(f" - {publisher}"):
                title = title[: -len(publisher) - 3].strip()
            try:
                ts = parsedate_to_datetime(it.findtext("pubDate") or "")
            except (TypeError, ValueError):
                ts = None
            out.append(RawItem("gnews", "news", (it.findtext("link") or "").strip(), title,
                               _strip_html(it.findtext("description")), publisher,
                               src.get("url") if src is not None else None, ts, raw={"guid": it.findtext("guid")}))
        return Ok(out)


class HackerNews:
    name, requires, tier = "hn", None, "social"
    URL = "https://hn.algolia.com/api/v1/search"

    def available(self, settings: Settings):
        return True, None

    def fetch(self, c: CompanyCtx, http: Http) -> Result[list[RawItem]]:
        res = http.get(self.URL, "hn", params={"query": f'"{c.name}"', "tags": "story", "hitsPerPage": 30})
        if isinstance(res, Err):
            return res
        data = _json(res.value, "hn")
        if isinstance(data, Err):
            return data
        out = []
        for h in data.value.get("hits", []):
            oid = h.get("objectID")
            url = h.get("url") or f"https://news.ycombinator.com/item?id={oid}"
            try:
                ts = datetime.fromisoformat((h.get("created_at") or "").replace("Z", "+00:00"))
            except ValueError:
                ts = None
            out.append(RawItem("hn", "social", url, h.get("title") or "", _strip_html(h.get("story_text")),
                               "Hacker News", "https://news.ycombinator.com", ts, native_id=f"hn:{oid}",
                               raw={"points": h.get("points"), "comments": h.get("num_comments")}))
        return Ok(out)


class Wikidata:
    """Facts: founded (P571), HQ (P159), founders (P112), employees (P1128), industry (P452), parent (P749),
    official website (P856, used for entity resolution). Wikipedia summary when an enwiki sitelink exists."""
    name, requires, tier = "wikidata", None, "reference"
    API = "https://www.wikidata.org/w/api.php"
    PROPS = {"P571": "founded", "P159": "hq", "P112": "founders", "P1128": "employees", "P452": "industry",
             "P749": "parent", "P856": "website"}

    def available(self, settings: Settings):
        return True, None

    def fetch(self, c: CompanyCtx, http: Http) -> Result[list[RawItem]]:
        res = http.get(self.API, "wikidata_search", params={"action": "wbsearchentities", "search": c.name,
                                                             "language": "en", "type": "item", "limit": 5,
                                                             "format": "json"})
        if isinstance(res, Err):
            return res
        data = _json(res.value, "wikidata_search")
        if isinstance(data, Err):
            return data
        ids = [x["id"] for x in data.value.get("search", [])][:5]
        if not ids:
            return Ok([])
        ent = http.get(self.API, "wikidata_entities", params={"action": "wbgetentities", "ids": "|".join(ids),
                                                              "props": "labels|descriptions|claims|sitelinks",
                                                              "languages": "en", "format": "json"})
        if isinstance(ent, Err):
            return ent
        ents = _json(ent.value, "wikidata_entities")
        if isinstance(ents, Err):
            return ents
        refs: set[str] = set()
        parsed = []
        for qid in ids:
            e = ents.value.get("entities", {}).get(qid)
            if not e:
                continue
            facts: dict = {}
            for pid, key in self.PROPS.items():
                vals = []
                for cl in e.get("claims", {}).get(pid, []):
                    v = (cl.get("mainsnak", {}).get("datavalue") or {}).get("value")
                    if isinstance(v, dict) and "id" in v:
                        refs.add(v["id"])
                        vals.append(v["id"])
                    elif isinstance(v, dict) and "time" in v:
                        vals.append(v["time"].lstrip("+")[:4])
                    elif isinstance(v, dict) and "amount" in v:
                        vals.append(v["amount"].lstrip("+"))
                    elif isinstance(v, str):
                        vals.append(v)
                if vals:
                    facts[key] = vals
            label = (e.get("labels", {}).get("en") or {}).get("value", qid)
            desc = (e.get("descriptions", {}).get("en") or {}).get("value")
            wiki = (e.get("sitelinks", {}).get("enwiki") or {}).get("title")
            parsed.append((qid, label, desc, facts, wiki))
        labels = {}
        if refs:
            lr = http.get(self.API, "wikidata_labels", params={"action": "wbgetentities", "ids": "|".join(sorted(refs)[:50]),
                                                               "props": "labels", "languages": "en", "format": "json"})
            if not isinstance(lr, Err) and not isinstance(lj := _json(lr.value, "wikidata_labels"), Err):
                labels = {k: (v.get("labels", {}).get("en") or {}).get("value", k)
                          for k, v in lj.value.get("entities", {}).items()}
        out = []
        for qid, label, desc, facts, wiki in parsed:
            facts = {k: [labels.get(v, v) for v in vs] for k, vs in facts.items()}
            out.append(RawItem("wikidata", "fact", f"https://www.wikidata.org/wiki/{qid}", label, desc, "Wikidata",
                               "https://www.wikidata.org", None, native_id=f"wikidata:{qid}", facts=facts,
                               entity_url=(facts.get("website") or [None])[0], raw={"enwiki": wiki}))
        return Ok(out)


class GitHub:
    """Org repos, releases and stars. Works without GITHUB_TOKEN (60 requests/hour); a token raises the limit."""
    name, requires, tier = "github", None, "official"
    API = "https://api.github.com"

    def available(self, settings: Settings):
        return True, None if settings.github_token else "Optional: set GITHUB_TOKEN for a higher rate limit."

    def fetch(self, c: CompanyCtx, http: Http) -> Result[list[RawItem]]:
        h = {"Accept": "application/vnd.github+json"}
        if http.settings and getattr(http.settings, "github_token", ""):
            h["Authorization"] = f"Bearer {http.settings.github_token}"
        res = http.get(f"{self.API}/search/users", "github_search", params={"q": f"{c.name} type:org", "per_page": 5},
                       headers=h)
        if isinstance(res, Err):
            return res
        data = _json(res.value, "github_search")
        if isinstance(data, Err):
            return data
        out = []
        for org in data.value.get("items", [])[:2]:
            login = org["login"]
            o = http.get(f"{self.API}/orgs/{login}", "github_org", headers=h)
            od = _json(o.value, "github_org").value if not isinstance(o, Err) else {}
            od = od if isinstance(od, dict) else {}
            r = http.get(f"{self.API}/orgs/{login}/repos", "github_repos", params={"sort": "pushed", "per_page": 10},
                         headers=h)
            repos = _json(r.value, "github_repos").value if not isinstance(r, Err) else []
            repos = repos if isinstance(repos, list) else []
            stars = sum(x.get("stargazers_count", 0) for x in repos)
            out.append(RawItem("github", "fact", f"https://github.com/{login}", od.get("name") or login,
                               od.get("description"), "GitHub", "https://github.com", None,
                               native_id=f"github:{login}", entity_url=od.get("blog") or None,
                               facts={"github_org": [login], "github_public_repos": [str(od.get("public_repos", len(repos)))],
                                      "github_stars_top10": [str(stars)]}))
            for x in sorted(repos, key=lambda x: -x.get("stargazers_count", 0))[:5]:
                try:
                    ts = datetime.fromisoformat((x.get("pushed_at") or "").replace("Z", "+00:00"))
                except ValueError:
                    ts = None
                out.append(RawItem("github", "repo", x["html_url"], f"{x['full_name']} ★{x.get('stargazers_count', 0)}",
                                   x.get("description"), "GitHub", "https://github.com", ts,
                                   entity_url=od.get("blog") or None, raw={"stars": x.get("stargazers_count"),
                                                                           "org": login}))
            if repos:
                top = max(repos, key=lambda x: x.get("stargazers_count", 0))
                rel = http.get(f"{self.API}/repos/{top['full_name']}/releases", "github_releases",
                               params={"per_page": 5}, headers=h)
                rels = _json(rel.value, "github_releases").value if not isinstance(rel, Err) else []
                for x in rels if isinstance(rels, list) else []:
                    try:
                        ts = datetime.fromisoformat((x.get("published_at") or "").replace("Z", "+00:00"))
                    except ValueError:
                        ts = None
                    out.append(RawItem("github", "release", x["html_url"],
                                       f"{top['full_name']} release {x.get('name') or x.get('tag_name')}",
                                       _strip_html((x.get("body") or "")[:400]), "GitHub", "https://github.com", ts,
                                       entity_url=od.get("blog") or None, raw={"org": login}))
        return Ok(out)


class Reddit:
    """Official Reddit API (OAuth client credentials). Needs REDDIT_CLIENT_ID + REDDIT_CLIENT_SECRET."""
    name, requires, tier = "reddit", "REDDIT_CLIENT_ID/REDDIT_CLIENT_SECRET", "social"

    def available(self, settings: Settings):
        ok = bool(settings.reddit_client_id and settings.reddit_client_secret)
        return ok, None if ok else "Set REDDIT_CLIENT_ID and REDDIT_CLIENT_SECRET (reddit.com/prefs/apps, script app)."

    def fetch(self, c: CompanyCtx, http: Http) -> Result[list[RawItem]]:
        s = http.settings
        auth = (s.reddit_client_id, s.reddit_client_secret) if s else ("", "")
        tok = http.post("https://www.reddit.com/api/v1/access_token", "reddit_token",
                        {"grant_type": "client_credentials"}, auth=auth)
        if isinstance(tok, Err):
            return tok
        t = _json(tok.value, "reddit_token")
        if isinstance(t, Err) or "access_token" not in t.value:
            return Err("error", "reddit: no access token")
        res = http.get("https://oauth.reddit.com/search", "reddit_search",
                       params={"q": f'"{c.name}"', "limit": 25, "sort": "new", "type": "link"},
                       headers={"Authorization": f"Bearer {t.value['access_token']}"})
        if isinstance(res, Err):
            return res
        data = _json(res.value, "reddit_search")
        if isinstance(data, Err):
            return data
        out = []
        for ch in data.value.get("data", {}).get("children", []):
            d = ch.get("data", {})
            out.append(RawItem("reddit", "social", f"https://www.reddit.com{d.get('permalink', '')}", d.get("title", ""),
                               (d.get("selftext") or "")[:500] or None, f"r/{d.get('subreddit')}",
                               "https://www.reddit.com", datetime.fromtimestamp(d.get("created_utc", 0), UTC),
                               native_id=f"reddit:{d.get('id')}", raw={"score": d.get("score")}))
        return Ok(out)


class StatusPage:
    """Public Atlassian Statuspage API on status.<domain> -> reliability incidents. No status page = no items."""
    name, requires, tier = "statuspage", None, "official"

    def available(self, settings: Settings):
        return True, None

    def fetch(self, c: CompanyCtx, http: Http) -> Result[list[RawItem]]:
        if not c.domain:
            return Ok([])
        base = f"https://status.{c.domain.removeprefix('www.')}"
        res = http.get(f"{base}/api/v2/incidents.json", "statuspage")
        if isinstance(res, Err):
            return Ok([]) if "HTTP 404" in res.reason or "HTTP 403" in res.reason else res
        data = _json(res.value, "statuspage")
        if isinstance(data, Err):
            return Ok([])  # an HTML status page from another vendor: nothing we can read reliably
        out = []
        for inc in data.value.get("incidents", [])[:30]:
            try:
                ts = datetime.fromisoformat((inc.get("created_at") or "").replace("Z", "+00:00"))
            except ValueError:
                ts = None
            updates = inc.get("incident_updates") or []
            body = _strip_html((updates[-1] if updates else {}).get("body"))
            impact = inc.get("impact") or "none"
            out.append(RawItem("statuspage", "incident", inc.get("shortlink") or f"{base}/incidents/{inc.get('id')}",
                               f"{c.name} incident: {inc.get('name') or 'service disruption'}",
                               f"Impact {impact}, status {inc.get('status')}." + (f" {body[:400]}" if body else ""),
                               "Status page", base, ts, native_id=f"statuspage:{inc.get('id')}",
                               raw={"impact": impact, "status": inc.get("status"),
                                    "components": [x.get("name") for x in inc.get("components") or []]}))
        return Ok(out)


ALL = [GDELT(), GoogleNewsRSS(), Wikidata(), GitHub(), HackerNews(), Reddit(), StatusPage()]
