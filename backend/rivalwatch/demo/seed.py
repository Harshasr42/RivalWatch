"""Build the DEMO workspace (data/demo/rivalwatch-demo.db) fully offline:

  backend\\.venv\\Scripts\\python -m rivalwatch.demo.seed            # offline, replays recorded model outputs
  backend\\.venv\\Scripts\\python -m rivalwatch.demo.seed --record   # one-off: records missing model outputs from Gemini

13 weekly runs of the REAL pipeline (cleaner, hashing, validator, change detector, visual diff, moves gate, alerts) over
rendered fictional pages; real Chromium screenshots (set_content: no network); recorded connector responses through
the real entity resolution / dedupe. Dates are fixed to the demo anchor so recorded outputs replay exactly.
"""
from __future__ import annotations

import argparse
import html as H
import json
import shutil
import time
from datetime import timedelta
from pathlib import Path

from sqlalchemy import select, update

from .. import alerts, ask, battlecards, briefing, moves, ranking, store, visual_diff
from ..api_util import Ctx
from ..cleaner import clean
from ..collector import RawPage
from ..config import get_settings
from ..errors import Ok
from ..external.base import CompanyCtx, MockHttp
from ..external.service import refresh
from ..pipeline import Pipeline
from ..workspace import demo_db_path, demo_dir
from . import content as C
from .replay import REPLAY_FILE, ReplayLLM, text_key

PATHS = {"home": "/", "features": "/features", "pricing": "/pricing", "careers": "/careers", "changelog": "/changelog"}
THEMES = {
    "sage": ("#f6f4ee", "#1f2a24", "#3f6b4f", "Georgia, serif"),
    "ocean": ("#f3f7fa", "#13212c", "#1f5f8b", "system-ui, sans-serif"),
    "sand": ("#fbf7f0", "#2a2118", "#b0652a", "system-ui, sans-serif"),
    "sand-redesign": ("#1d1a16", "#f4ede2", "#f2a65a", "'Trebuchet MS', sans-serif"),
    "mint": ("#f2fbf7", "#10251c", "#1d8a5f", "Verdana, sans-serif"),
    "slate": ("#f1f2f4", "#16181d", "#4a5568", "Tahoma, sans-serif"),
}


def price_line(t: dict) -> str:
    if t["price"] is None:
        return f"{t['name']}: contact sales for a quote"
    if t["price"] == 0:
        return f"{t['name']}: free"
    return f"{t['name']}: ${t['price']:g} per user / month"


def render(c: dict, st: dict, page: str) -> str:
    bg, fg, accent, font = THEMES[st["theme"]]
    redesign = st["theme"].endswith("redesign")
    css = (f"body{{margin:0;background:{bg};color:{fg};font-family:{font}}}nav,footer{{padding:14px 32px;"
           f"background:{accent};color:white}}nav a,footer a{{color:white;margin-right:14px}}main{{max-width:"
           f"{1100 if redesign else 900}px;margin:auto;padding:{64 if redesign else 36}px 32px}}h1{{font-size:"
           f"{54 if redesign else 34}px}}section{{border-left:4px solid {accent};padding:6px 16px;margin:14px 0}}")
    nav = " ".join(f"<a href='{PATHS[p]}'>{p.title()}</a>" for p in c["pages"])
    if page == "home":
        body = (f"<h1>{H.escape(st['vp'])}</h1><p>{H.escape(st['tm'])}</p><h2>Why teams choose {c['name']}</h2><ul>"
                + "".join(f"<li>{H.escape(f['name'])}</li>" for f in st["features"][:3]) + "</ul>")
    elif page == "features":
        body = "<h1>Features</h1>" + "".join(f"<section><h3>{H.escape(f['name'])}</h3><p>{H.escape(f['desc'])}</p>"
                                             "</section>" for f in st["features"])
    elif page == "pricing":
        body = "<h1>Pricing</h1>" + "".join(
            f"<section><h2>{H.escape(t['name'])}</h2><p>{H.escape(price_line(t))}</p><ul>"
            + "".join(f"<li>{H.escape(i)}</li>" for i in t["included"]) + "</ul></section>" for t in st["tiers"])
        body += "<p>Prices in US dollars.</p>"
    elif page == "careers":
        body = "<h1>Careers</h1>" + "".join(f"<p>{H.escape(role_line(r))}</p>" for r in st["roles"])
    else:
        body = "<h1>Changelog</h1>" + "".join(f"<article><h2>{H.escape(dt)} - {H.escape(t)}</h2><p>{H.escape(x)}</p>"
                                              "</article>" for dt, t, x in st["changelog"])
    return (f"<!doctype html><html><head><meta charset='utf-8'><title>{c['name']} - {page}</title><style>{css}"
            f"</style></head><body><nav><b>{c['name']}</b> {nav}</nav><main>{body}</main><footer>&copy; 2026 "
            f"{c['name']} (fictional demo company)</footer></body></html>")


def role_line(r: dict) -> str:
    return f"{r['title']} · {r['department']} · {r['location']}"


def profile(c: dict, st: dict, page: str) -> dict:
    """The authored extraction answer for this page version (evidence = verbatim page text)."""
    p: dict = {"value_proposition": None, "target_market": None, "features": [], "pricing_tiers": [], "open_roles": []}
    ev = lambda v, e: {"value": v, "evidence": e, "self_confidence": 0.95}  # noqa: E731
    if page == "home":
        p["value_proposition"], p["target_market"] = ev(st["vp"], st["vp"]), ev(st["tm"], st["tm"])
        p["features"] = [ev(f["name"], f["name"]) for f in st["features"][:3]]
    elif page == "features":
        p["features"] = [ev(f["name"], f["name"]) for f in st["features"]]
    elif page == "pricing":
        p["pricing_tiers"] = [{"name": t["name"], "price": t["price"], "currency": "USD" if t["price"] is not None
                               else None, "period": "month" if t["price"] is not None else None,
                               "included": t["included"], "evidence": price_line(t), "self_confidence": 0.95}
                              for t in st["tiers"]]
    elif page == "careers":
        p["open_roles"] = [{**r, "evidence": role_line(r), "self_confidence": 0.95} for r in st["roles"]]
    else:
        p["features"] = [ev(t, f"{dt} - {t}") for dt, t, _ in st["changelog"]]
    return p


class DemoCollector:
    """Collector stand-in: renders the current week's HTML in real Chromium via set_content (no network)."""

    def __init__(self, site: dict, shot_dir: Path, clock):
        self.site, self.dir, self.clock = site, shot_dir, clock
        self._shots: dict[str, str] = {}

    def __enter__(self):
        from playwright.sync_api import sync_playwright

        self._pw = sync_playwright().start()
        self._browser = self._pw.chromium.launch()
        self._page = self._browser.new_page(viewport={"width": 1280, "height": 800})
        return self

    def __exit__(self, *exc):
        self._browser.close()
        self._pw.stop()

    def collect(self, url: str):
        html = self.site[url]
        k = text_key(html)
        if k not in self._shots:  # one screenshot per distinct page version
            self._page.set_content(html, wait_until="load")
            path = self.dir / f"demo_{k[:16]}.png"
            self._page.screenshot(path=str(path), full_page=True)
            self._shots[k] = str(path)
        return Ok(RawPage(url, url, html, 200, self.clock(), 5, self._shots[k]))


def write_connector_mocks(root: Path) -> None:
    for slug, n in C.NEWS.items():
        d = root / slug
        d.mkdir(parents=True, exist_ok=True)
        if n.get("gdelt"):
            (d / "gdelt.json").write_text(json.dumps({"articles": [
                {"url": u, "title": t, "domain": dom, "seendate": ts.strftime("%Y%m%dT%H%M%SZ")}
                for u, t, dom, ts in n["gdelt"]]}), "utf-8")
        if n.get("gnews"):
            items = "".join(
                f"<item><title>{H.escape(t)} - {H.escape(pub)}</title><link>{H.escape(u)}</link>"
                f"<pubDate>{ts.strftime('%a, %d %b %Y %H:%M:%S GMT')}</pubDate><description>{H.escape(desc)}"
                f"</description><source url='{H.escape(pu)}'>{H.escape(pub)}</source></item>"
                for u, t, pub, pu, ts, desc in n["gnews"])
            (d / "gnews.xml").write_text(f"<?xml version='1.0'?><rss><channel>{items}</channel></rss>", "utf-8")
        if n.get("hn"):
            (d / "hn.json").write_text(json.dumps({"hits": [
                {"objectID": i, "title": t, "url": u, "created_at": ts.isoformat().replace("+00:00", "Z"),
                 "story_text": txt, "points": 40} for i, t, u, ts, txt in n["hn"]]}), "utf-8")
        if n.get("reddit"):
            (d / "reddit_token.json").write_text(json.dumps({"access_token": "recorded"}), "utf-8")
            (d / "reddit_search.json").write_text(json.dumps({"data": {"children": [
                {"data": {"id": i, "title": t, "subreddit": sub, "selftext": txt, "permalink": f"/r/{sub}/comments/{i}/",
                          "created_utc": ts.timestamp(), "score": 25}} for i, t, sub, txt, ts in n["reddit"]]}}), "utf-8")
        if wd := n.get("wikidata"):
            (d / "wikidata_search.json").write_text(json.dumps({"search": [{"id": wd["id"], "label": wd["label"]}]}),
                                                    "utf-8")
            claims = {"P571": [{"mainsnak": {"datavalue": {"value": {"time": f"+{wd['founded']}-01-01T00:00:00Z"}}}}],
                      "P159": [{"mainsnak": {"datavalue": {"value": {"id": "Q16559"}}}}],
                      "P452": [{"mainsnak": {"datavalue": {"value": {"id": "Q7000001"}}}}],
                      "P1128": [{"mainsnak": {"datavalue": {"value": {"amount": f"+{wd['employees']}"}}}}],
                      "P856": [{"mainsnak": {"datavalue": {"value": wd["website"]}}}]}
            (d / "wikidata_entities.json").write_text(json.dumps({"entities": {wd["id"]: {
                "labels": {"en": {"value": wd["label"]}}, "descriptions": {"en": {"value": wd["description"]}},
                "claims": claims, "sitelinks": {}}}}), "utf-8")
            (d / "wikidata_labels.json").write_text(json.dumps({"entities": {
                "Q16559": {"labels": {"en": {"value": wd["hq"]}}},
                "Q7000001": {"labels": {"en": {"value": wd["industry"]}}}}}), "utf-8")
        if gh := n.get("github"):
            (d / "github_search.json").write_text(json.dumps({"items": [{"login": gh["login"]}]}), "utf-8")
            (d / "github_org.json").write_text(json.dumps({"login": gh["login"], "name": slug.title(),
                                                           "blog": gh["blog"], "public_repos": len(gh["repos"])}), "utf-8")
            (d / "github_repos.json").write_text(json.dumps([
                {"full_name": fn, "html_url": f"https://github.com/{fn}", "description": desc, "stargazers_count": st,
                 "pushed_at": gh["release"][2].isoformat()} for fn, desc, st in gh["repos"]]), "utf-8")
            tag, body, ts = gh["release"]
            (d / "github_releases.json").write_text(json.dumps([
                {"html_url": f"https://github.com/{gh['repos'][0][0]}/releases/tag/{tag}", "name": tag, "tag_name": tag,
                 "body": body, "published_at": ts.isoformat()}]), "utf-8")


def build(record: bool = False) -> dict:
    t0 = time.monotonic()
    base_settings = get_settings()
    root = demo_dir(base_settings)
    if root.exists():
        shutil.rmtree(root)
    (root / "screenshots" / "diffs").mkdir(parents=True)
    settings = base_settings.model_copy(update={"data_dir": root, "tuned_params_path": None, "gemini_api_key": "",
                                                "telegram_bot_token": "", "smtp_host": ""})
    sessions = store.make_session_factory(f"sqlite:///{demo_db_path(base_settings).as_posix()}")
    write_connector_mocks(root / "connectors")

    # page versions + authored profiles
    site_by_week: list[dict[str, str]] = []
    profiles: dict[str, str] = {}
    for w in range(C.WEEKS):
        site = {}
        for c in C.COMPANIES:
            st = C.state(c, w)
            for pg in c["pages"]:
                html = render(c, st, pg)
                site[f"https://{c['domain']}{PATHS[pg]}"] = html
                profiles[text_key(clean(html).text)] = json.dumps(profile(c, st, pg))
        site_by_week.append(site)
    replay = json.loads(REPLAY_FILE.read_text("utf-8")) if REPLAY_FILE.exists() else {}
    recorder = None
    if record:
        from ..llm_client import make_llm

        recorder = make_llm(base_settings)
        if recorder is None:
            raise SystemExit("--record needs GEMINI_API_KEY")
    llm = ReplayLLM(replay, profiles, recorder)
    ctx = Ctx(settings, lambda: llm, lambda: sessions, lambda: "demo")

    ids: dict[str, int] = {}
    with sessions() as s:
        for c in C.COMPANIES:
            co = store.Company(name=c["name"], base_url=f"https://{c['domain']}", is_baseline=c["baseline"],
                               domain=c["domain"], schedule="weekly", created_at=C.week_date(0) - timedelta(days=1))
            s.add(co)
            s.flush()
            ids[c["slug"]] = co.id
            for pg in c["pages"]:
                s.add(store.Page(company_id=co.id, url=f"https://{c['domain']}{PATHS[pg]}", kind=pg, tracked=True,
                                 discovered_via="demo", created_at=co.created_at))
        s.add(store.Setting(key="workspace_label", value="Sandbox: fictional companies, offline"))
        s.commit()
        alerts.ensure_default_rules(s)
        s.add(store.AlertRule(name="Anything from Shiftwell", kind="competitor", company_id=ids["shiftwell"],
                              channels=["in_app", "telegram", "email"]))
        s.commit()

    clock = {"t": C.week_date(0)}
    pipe = Pipeline(settings, sessions, llm, collector_factory=lambda shots: DemoCollector(
        site_by_week[clock["w"]], root / "screenshots", lambda: clock["t"]))
    params = pipe.params(mode="rule", screenshots=True)

    with sessions() as s:  # external intelligence first (published dates spread over the 3 months)
        for c in C.COMPANIES:
            last = C.state(c, C.WEEKS - 1)
            cc = CompanyCtx(ids[c["slug"]], c["name"], c["domain"], [],
                            [last["tm"], last["vp"], *(f["name"] for f in last["features"])])
            refresh(s, s.get(store.Company, ids[c["slug"]]), MockHttp(root / "connectors" / c["slug"], settings),
                    company=cc)
        s.execute(update(store.ExternalItem).values(fetched_at=C.ANCHOR))
        s.execute(update(store.Coverage).values(checked_at=C.ANCHOR))
        s.commit()

    ranking.clock = lambda: clock["t"]  # alert novelty is judged in simulated time
    for w in range(C.WEEKS):
        t = C.week_date(w)
        clock.update(t=t, w=w)
        for c in C.COMPANIES:
            cid = ids[c["slug"]]
            rid = pipe.create_run(cid, "scheduled")
            pipe.execute(rid, params=params)
            with sessions() as s:
                s.execute(update(store.Run).where(store.Run.id == rid).values(started_at=t, finished_at=t))
                s.execute(update(store.RunEvent).where(store.RunEvent.run_id == rid).values(ts=t))
                visual_diff.compute_for_run(s, rid, root / "screenshots" / "diffs")
                chg = list(s.scalars(select(store.Change.id).join(
                    store.Snapshot, store.Change.new_snapshot_id == store.Snapshot.id).where(store.Snapshot.run_id == rid)))
                s.execute(update(store.Change).where(store.Change.id.in_(chg)).values(created_at=t))
                s.execute(update(store.VisualChange).where(store.VisualChange.new_snapshot_id.in_(
                    select(store.Snapshot.id).where(store.Snapshot.run_id == rid))).values(created_at=t))
                a1 = alerts.on_changes(s, ctx, chg)
                if not c["baseline"]:
                    mv = moves.detect(s, llm, cid, since=t - timedelta(days=7), until=t)
                    s.execute(update(store.Move).where(store.Move.id.in_(mv["created"] + [0])).values(created_at=t))
                    a1 += alerts.on_moves(s, ctx, mv["created"])
                ext = list(s.scalars(select(store.ExternalItem.id).where(
                    store.ExternalItem.company_id == cid, store.ExternalItem.published_at > t - timedelta(days=7),
                    store.ExternalItem.published_at <= t)))
                a1 += alerts.on_external(s, ctx, ext)
                s.execute(update(store.Alert).where(store.Alert.id.in_(a1 + [0])).values(created_at=t))
                s.commit()

    ranking.clock = store.now
    with sessions() as s:
        cards = [battlecards.build(s, llm, ids[c["slug"]]).id for c in C.COMPANIES if not c["baseline"]]
        s.execute(update(store.Battlecard).values(created_at=C.ANCHOR, updated_at=C.ANCHOR))
        briefs = [briefing.build(s, llm, 7, C.ANCHOR - timedelta(days=7)).id, briefing.build(s, llm, 7, C.ANCHOR).id]
        s.execute(update(store.Briefing).values(created_at=C.ANCHOR))
        s.commit()
        ask.reindex(s, llm)
        examples = [ask.ask(s, llm, q) for q in C.ASK_EXAMPLES]
    (root / "ask_examples.json").write_text(json.dumps(examples, indent=2, default=str), "utf-8")
    if record and llm.recorded:
        REPLAY_FILE.write_text(json.dumps(llm.replay, indent=1, sort_keys=True), "utf-8")
    with sessions() as s:
        from sqlalchemy import text

        s.execute(text("PRAGMA wal_checkpoint(TRUNCATE)"))
        counts = {m.__tablename__: len(list(s.scalars(select(m.id)))) for m in (
            store.Company, store.Snapshot, store.Change, store.Move, store.VisualChange, store.ExternalItem,
            store.Alert, store.Battlecard, store.Briefing, store.EvidenceChunk)}
    return {"db": str(demo_db_path(base_settings)), "counts": counts, "battlecards": cards, "briefings": briefs,
            "llm": llm.stats, "recorded_now": len(llm.recorded), "seconds": round(time.monotonic() - t0, 1)}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--record", action="store_true", help="record missing model outputs from Gemini (one-off)")
    print(json.dumps(build(ap.parse_args().record), indent=2))


if __name__ == "__main__":
    main()
