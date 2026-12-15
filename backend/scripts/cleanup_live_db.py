"""One-off live-DB hygiene: duplicate company hosts, QA test alerts, optional unrelated companies, annual-billed
monthly price tiers. Dry-run by default; --apply backs the DB up first (db, -wal, -shm).

  python scripts/cleanup_live_db.py data/rivalwatch.db                      # dry run
  python scripts/cleanup_live_db.py data/rivalwatch.db --also-delete Anthropic spaceX --apply
"""
from __future__ import annotations

import argparse
import shutil
import sys
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

from sqlalchemy import select

from rivalwatch import store
from rivalwatch.schema import PricingTier


def host(u: str) -> str:
    return urlsplit(u).netloc.lower().removeprefix("www.")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("db")
    ap.add_argument("--also-delete", nargs="*", default=[], help="company names to delete (unrelated companies)")
    ap.add_argument("--apply", action="store_true")
    a = ap.parse_args()
    path = Path(a.db)
    if not path.exists():
        print(f"no such db: {path}")
        return 1
    if a.apply:
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        for suf in ("", "-wal", "-shm"):
            src = Path(str(path) + suf)
            if src.exists():
                shutil.copy2(src, src.with_name(f"{src.name}.bak-{stamp}"))
        print(f"backup written next to {path} (*.bak-{stamp})")
    s = store.make_session_factory(f"sqlite:///{path.as_posix()}")()
    verb = "DELETE" if a.apply else "would delete"

    seen: dict[str, store.Company] = {}
    for c in s.scalars(select(store.Company).order_by(store.Company.id)):
        h = host(c.base_url)
        if h in seen:  # keep the first; the duplicate must have no tracked pages
            tracked = len(list(s.scalars(select(store.Page).where(store.Page.company_id == c.id, store.Page.tracked.is_(True)))))
            print(f"{verb} duplicate company #{c.id} {c.name} ({h}), duplicate of #{seen[h].id}; tracked pages: {tracked}")
            if a.apply and not tracked:
                s.delete(c)
        else:
            seen[h] = c
    for c in s.scalars(select(store.Company).where(store.Company.name.in_(a.also_delete))):
        print(f"{verb} company #{c.id} {c.name}")
        if a.apply:
            s.delete(c)
    for al in s.scalars(select(store.Alert).where(store.Alert.title.like("%[QA-TEST]%"))):
        print(f"{verb} alert #{al.id} {al.title}")
        if a.apply:
            s.delete(al)
    fixed = 0
    for sn in s.scalars(select(store.Snapshot).where(store.Snapshot.profile.is_not(None))):
        tiers = (sn.profile or {}).get("pricing_tiers") or []
        new = []
        for t in tiers:
            try:
                m = PricingTier.model_validate(t)
            except ValueError:
                new.append(t)
                continue
            if m.period != t.get("period") and m.billing_note:
                t = {**t, "period": m.period, "billing_note": m.billing_note}
                fixed += 1
            new.append(t)
        if new != tiers and a.apply:
            sn.profile = {**sn.profile, "pricing_tiers": new}
    print(f"{verb.replace('DELETE', 'UPDATE')} {fixed} pricing tier(s): period year -> month, billing_note 'billed annually'")
    if a.apply:
        s.commit()
    else:
        s.rollback()
        print("dry run: nothing changed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
