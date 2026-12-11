"""AtsJobsConnector: public Greenhouse / Lever / Ashby / Workable / SmartRecruiters job-board JSON, normalised to role dicts
(title, department, seniority, location) compatible with hiring.py (`department`, `summarize`)."""
from __future__ import annotations

import re
from urllib.parse import urlsplit

import httpx

from ..models import CollectionStatus, RawDocument, SourceType, make_doc
from ..net import polite_get

API = {
    "greenhouse": "https://boards-api.greenhouse.io/v1/boards/{t}/jobs?content=true",  # content=true is what includes departments
    "lever": "https://api.lever.co/v0/postings/{t}?mode=json",
    "ashby": "https://api.ashbyhq.com/posting-api/job-board/{t}",
    "workable": "https://apply.workable.com/api/v1/widget/accounts/{t}",
    "smartrecruiters": "https://api.smartrecruiters.com/v1/companies/{t}/postings",
}
BOARD_HOSTS = {"boards.greenhouse.io": "greenhouse", "job-boards.greenhouse.io": "greenhouse",
               "jobs.lever.co": "lever", "jobs.ashbyhq.com": "ashby", "apply.workable.com": "workable",
               "jobs.smartrecruiters.com": "smartrecruiters", "careers.smartrecruiters.com": "smartrecruiters"}
# the API URLs in API (what discovery stores): (provider, index of the token path segment)
API_HOSTS = {"boards-api.greenhouse.io": ("greenhouse", 2), "api.lever.co": ("lever", 2),
             "api.ashbyhq.com": ("ashby", 2), "api.smartrecruiters.com": ("smartrecruiters", 2)}
SENIORITY = (  # first match wins, most senior first
    ("exec", r"\b(chief|cto|cfo|coo|ceo|cmo|cpo|vp|vice president|svp|evp)\b"),
    ("director", r"\b(director|head of)\b"), ("principal", r"\b(principal|distinguished|fellow)\b"),
    ("staff", r"\bstaff\b"), ("lead", r"\b(lead|manager)\b"), ("senior", r"\b(senior|sr)\b"),
    ("intern", r"\b(intern|internship|co-?op)\b"), ("junior", r"\b(junior|jr|associate|entry|graduate)\b"),
)


def seniority(title: str) -> str:
    t = title.lower()
    return next((name for name, pat in SENIORITY if re.search(pat, t)), "mid")


def parse_target(target: str) -> tuple[str, str]:
    """'greenhouse:acme' or a public board URL -> (provider, token). Raises ValueError otherwise."""
    if ":" in target and not target.startswith("http"):
        provider, token = target.split(":", 1)
    else:
        parts = urlsplit(target)
        host, segs = parts.netloc.lower(), parts.path.strip("/").split("/")
        if host == "apply.workable.com" and segs[0] == "api":  # api/v1/widget/accounts/{t}
            provider, token = "workable", segs[4] if len(segs) > 4 else ""
        elif host in API_HOSTS:
            provider, i = API_HOSTS[host]
            token = segs[i] if len(segs) > i else ""
        else:
            provider, token = BOARD_HOSTS.get(host, ""), segs[0]
    if provider not in API or not re.fullmatch(r"[A-Za-z0-9_.-]+", token or ""):
        raise ValueError(f"unrecognised ATS target: {target!r}")
    return provider, token


def normalize_jobs(provider: str, data) -> list[dict]:
    if provider == "greenhouse":
        raw = [{"title": j.get("title", ""), "department": ((j.get("departments") or [{}])[0] or {}).get("name", ""),
                "location": (j.get("location") or {}).get("name", ""), "url": j.get("absolute_url", "")}
               for j in data["jobs"]]
    elif provider == "lever":
        raw = [{"title": j.get("text", ""), "department": (j.get("categories") or {}).get("department", "")
                or (j.get("categories") or {}).get("team", ""),
                "location": (j.get("categories") or {}).get("location", ""), "url": j.get("hostedUrl", "")}
               for j in data]
    elif provider == "workable":
        raw = [{"title": j.get("title", ""), "department": j.get("department") or "",
                "location": ", ".join(x for x in (j.get("city"), j.get("country")) if x), "url": j.get("url", "")}
               for j in data["jobs"]]
    elif provider == "smartrecruiters":
        raw = [{"title": j.get("name", ""), "department": (j.get("department") or {}).get("label", "")
                or (j.get("function") or {}).get("label", ""),
                "location": ", ".join(x for x in ((j.get("location") or {}).get("city"),
                                                  (j.get("location") or {}).get("country")) if x),
                "url": f"https://jobs.smartrecruiters.com/{(j.get('company') or {}).get('identifier', '')}/{j.get('id', '')}"}
               for j in data["content"]]
    else:  # ashby
        raw = [{"title": j.get("title", ""), "department": j.get("department") or j.get("team") or "",
                "location": j.get("location", ""), "url": j.get("jobUrl", "")} for j in data["jobs"]]
    return [{**r, "seniority": seniority(r["title"])} for r in raw if r["title"]]


class AtsJobsConnector:
    source_type = SourceType.ATS_JOBS

    def __init__(self, http: httpx.Client, robots, delay):
        self.http, self.robots, self.delay = http, robots, delay

    def collect(self, competitor_id: int | str, target: str) -> RawDocument:
        try:
            provider, token = parse_target(target)
        except ValueError as e:
            return make_doc(competitor_id, self.source_type, target, CollectionStatus.PARSE_ERROR,
                            metadata={"reason": str(e)})
        url = API[provider].format(t=token)
        meta = {"provider": provider, "board": token}
        status, r, reason = polite_get(url, http=self.http, robots=self.robots, delay=self.delay)
        code = r.status_code if r is not None else 0
        if status != CollectionStatus.FETCHED:
            return make_doc(competitor_id, self.source_type, url, status, http_status=code,
                            metadata={**meta, "reason": reason})
        try:
            roles = normalize_jobs(provider, r.json())
        except (ValueError, KeyError, TypeError, AttributeError) as e:
            return make_doc(competitor_id, self.source_type, url, CollectionStatus.PARSE_ERROR, raw=r.text,
                            http_status=code, metadata={**meta, "reason": f"unexpected payload: {type(e).__name__}"})
        md = "\n".join(f"- {j['title']} | {j['department'] or 'n/a'} | {j['seniority']} | {j['location'] or 'n/a'}"
                       for j in sorted(roles, key=lambda j: (j["department"], j["title"])))
        return make_doc(competitor_id, self.source_type, url, CollectionStatus.FETCHED, raw=r.text,
                        title=f"{token} open roles ({provider})", markdown=md, http_status=code,
                        metadata={**meta, "roles": roles, "role_count": len(roles)})
