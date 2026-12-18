"""Intelligence layer: hybrid change detection between two profiles.

Rule layer (deterministic):
  * items equal if normalized value OR normalized evidence match -> no change (ordering is ignored)
  * pricing tiers keyed by normalized name; numeric price/period/currency compared; old -> new with %
  * unmatched items paired by token Jaccard >= 0.5 -> Modified, otherwise Removed / Added
Semantic layer (hybrid mode, Gemini embeddings), applied to items the rule layer could not match:
  * cosine >= reworded_threshold -> Reworded (same meaning; not a meaningful change)
  * pair_threshold <= cosine < reworded_threshold -> Modified
  * below pair_threshold -> Removed / Added
Open roles are identity items: only Added / Removed, never paired (job titles embed close together).
s4 pricing terms (prompt p5) are diffed as one `pricing_tiers.terms` Modified per tier, only when both snapshots carry
s4 terms (so the first p5 run after p4 reports nothing). An included item Removed from tier A and Added to tier B is
annotated "moved A -> B" in `detail`; the change types stay Added / Removed, so older ground truth still scores.
s3 fields (integrations, customers, compliance, trial) are compared only when the old profile already had them,
so the first s3 extraction after an upgrade never reports them all as Added. Custom watch answers are keyed by
their question: a different answer to the same question is Modified.
Strategic single fields (value_proposition, target_market) are never auto-hidden: a Reworded verdict there
still goes to human review at low priority (see STRATEGIC_FIELDS / review_routing).
If no item-level change is found the comparison yields a single "No meaningful change".

Every change also carries (any SourceType lane):
  * impact_severity low | medium | high | critical - deterministic rules over field + change type (SEVERITY below)
  * confidence_score - detection certainty x the extraction confidence of the item (when known). Detection
    certainty is 1.0 for exact numeric pricing diffs, 0.9 for Added / Removed (absence may be an extraction miss),
    and for similarity-paired items grows with the distance of the cosine/Jaccard from the Modified/Reworded
    boundary. Heuristic, NOT yet calibrated against labels (calibration needs the tuning split).
  * before_snippet / after_snippet / diff_type - views over old_evidence / new_evidence / change_type.
"""
from __future__ import annotations

import math
import re
from collections.abc import Callable
from dataclasses import asdict, dataclass

from .errors import Err, Result
from .schema import S4_TERMS, PricingTierS4, Profile
from .validator import norm

ADDED, REMOVED, MODIFIED, REWORDED, NO_CHANGE = "Added", "Removed", "Modified", "Reworded", "No meaningful change"
MEANINGFUL = {ADDED, REMOVED, MODIFIED}
STRATEGIC_FIELDS = {"value_proposition", "target_market"}


def review_routing(field: str, change_type: str) -> tuple[str, str]:
    """(review_status, priority) for a detected change."""
    if change_type in MEANINGFUL:
        return "pending", "normal"
    if change_type == REWORDED and field in STRATEGIC_FIELDS:
        return "pending", "low"  # semantic layer may mask a real repositioning -> a human decides
    return "auto", "normal"

Embedder = Callable[[list[str]], Result[list[list[float]]]]


@dataclass
class Change:
    field: str
    change_type: str
    item_key: str
    old_value: str | None = None
    new_value: str | None = None
    old_evidence: str | None = None
    new_evidence: str | None = None
    similarity: float | None = None
    price_old: float | None = None
    price_new: float | None = None
    price_pct: float | None = None
    detail: str | None = None
    source_type: str = "web_page"
    impact_severity: str | None = None
    confidence_score: float | None = None

    @property
    def before_snippet(self) -> str | None:
        return self.old_evidence

    @property
    def after_snippet(self) -> str | None:
        return self.new_evidence

    @property
    def diff_type(self) -> str:
        return DIFF_TYPE.get(self.change_type, "none")

    def to_dict(self) -> dict:
        return asdict(self)


DIFF_TYPE = {ADDED: "added", REMOVED: "removed", MODIFIED: "modified", REWORDED: "reworded"}
SEVERITIES = ("low", "medium", "high", "critical")


def impact_severity(ch: Change) -> str:
    f, t = ch.field, ch.change_type
    if t not in MEANINGFUL:
        return "medium" if t == REWORDED and f in STRATEGIC_FIELDS else "low"
    if f == "pricing_tiers":
        if t == REMOVED or abs(ch.price_pct or 0) >= 25:
            return "critical"
        return "high"
    if f in STRATEGIC_FIELDS:
        return "high"
    if f == "features":
        return "high" if t == REMOVED else "medium"
    if f == "pricing_tiers.included":
        return "medium" if t == REMOVED else "low"
    if f == "pricing_tiers.terms":
        return "high"  # minimum seats, discounts, overage and promotions move deals like a price does
    if f in ("watches", "trial"):
        return "high"  # the user asked to watch it / free-trial terms move deals
    if f in ("compliance", "integrations"):
        return "medium"
    return "low"  # open_roles: one role is weak alone; hiring moves aggregate them


def conf_key(ch: Change) -> tuple[str, str]:
    """(field, key) of the extracted item a change is about, as profile_confidence() keys its scores."""
    key = ch.item_key.split(": ")[0] if ch.field == "pricing_tiers.included" else ch.item_key
    return ch.field.split(".")[0], key


@dataclass
class _Item:
    key: str
    value: str
    evidence: str


def tokens(s: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", s.lower()))


def jaccard(a: str, b: str) -> float:
    ta, tb = tokens(a), tokens(b)
    return len(ta & tb) / len(ta | tb) if ta | tb else 1.0


def cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b, strict=False))
    na, nb = math.sqrt(sum(x * x for x in a)), math.sqrt(sum(y * y for y in b))
    return dot / (na * nb) if na and nb else 0.0


def _same(a: _Item, b: _Item) -> bool:
    return norm(a.value) == norm(b.value) or (bool(a.evidence) and norm(a.evidence) == norm(b.evidence))


def _by_evidence(field: str, items: list[_Item]) -> list[list[_Item]]:
    """Items quoting the same sentence (e.g. 'apparel, bags' in one line) are one change, not one each.
    Open roles stay separate: each role is its own hiring signal."""
    if field == "open_roles":
        return [[it] for it in items]
    groups: dict[tuple, list[_Item]] = {}
    for it in items:
        groups.setdefault(("ev", norm(it.evidence)) if it.evidence else ("key", it.key), []).append(it)
    return list(groups.values())


def _merged(field: str, kind: str, prefix: str, group: list[_Item], old: bool) -> Change:
    values = ", ".join(dict.fromkeys(it.value for it in group))
    key = (prefix + ", ".join(it.key for it in group))[:500]  # item_key is String(500)
    if old:
        return Change(field, kind, key, values, None, group[0].evidence, None)
    return Change(field, kind, key, None, values, None, group[0].evidence)


PARTIAL_SHARE = 0.75  # a copy below 75% of the other one's length is partial ...
PARTIAL_GAP = 2000  # ... but only when at least 2,000 characters are missing, so one new job on a short page still counts


def norm_tier(name: str) -> str:
    """Tier identity: "Free plan" and "Free" are the same tier (a manual summary and a pricing page name them differently)."""
    return re.sub(r"\s+(plan|tier|package)$", "", norm(name)).strip()


BASELINE_NOTE = "insufficient baseline: the previous copy was a short summary, not a full capture; comparison unverified"


def insufficient_baseline(prev_len: int, new_len: int, prev_source: str | None) -> bool:
    """The previous copy cannot support claims that something disappeared or changed: a manual / browser capture (often
    a hand-written summary) at under half the size of this full capture. Collected pages are never judged by size alone:
    a small page that gains a job listing is a real change (larger-gap partials are handled by is_partial)."""
    return str(prev_source) == "user_snapshot" and prev_len < new_len * 0.5


def apply_baseline_limit(changes: list[Change], conf_by: dict) -> list[Change]:
    """Drop Removed (absence from a full page proves nothing about a summary); keep the rest as unverified, with no
    alert-worthy severity, so the current extracted values stand but nothing is claimed as a change."""
    kept = [c for c in changes if c.change_type != REMOVED]
    for c in kept:
        if c.change_type in MEANINGFUL:
            c.detail = f"{BASELINE_NOTE}; {c.detail}" if c.detail else BASELINE_NOTE
            c.impact_severity = "low"
            c.confidence_score = min(c.confidence_score if c.confidence_score is not None else 1.0, UNVERIFIED_CAP)
            conf_by[conf_key(c)] = min(conf_by.get(conf_key(c), 1.0), UNVERIFIED_CAP)
    return kept


def is_partial(short_len: int, long_len: int) -> bool:
    return short_len < long_len * PARTIAL_SHARE and long_len - short_len >= PARTIAL_GAP


def text_backed_only(changes: list[Change], old_text: str, new_text: str) -> tuple[list[Change], int]:
    """An item is Removed only if its text is gone from the new page, and Added only if it was missing from the old page.
    An item still on the page word for word was missed by extraction, not removed, so it is not reported."""
    def on_page(text: str, s: str | None) -> bool:
        return bool(s) and norm(s) in norm(text)
    kept, dropped = [], 0
    for c in changes:
        if (c.change_type == REMOVED and on_page(new_text, c.old_value or c.old_evidence)) or \
                (c.change_type == ADDED and on_page(old_text, c.new_value or c.new_evidence)):
            dropped += 1
            continue
        kept.append(c)
    return kept, dropped


CUSTOM_PRICING_RE = re.compile(r"contact (us|sales)|talk to (sales|us)|custom (pricing|quote|plan)|"
                               r"(request|get) (a )?(quote|demo)|"
                               r"let'?s talk|speak (to|with) sales", re.I)
UNVERIFIED_CAP = 0.3  # below the 0.6 low-confidence threshold


def unsupported_custom_pricing(changes: list[Change], new_text: str, conf_by: dict) -> int:
    """A tier whose number vanished while the new page never says "contact sales" / "custom" is most likely a capture that
    lost the price, not a move to custom pricing. Keep it for the reviewer, but mark it unverified so it raises no alert."""
    if CUSTOM_PRICING_RE.search(new_text):
        return 0
    n = 0
    for c in changes:
        if c.field == "pricing_tiers" and c.change_type == MODIFIED and c.price_old is not None and c.price_new is None:
            c.detail = f"{c.detail or ''}; price not found in this capture, unverified".lstrip("; ")
            c.impact_severity = "medium"
            c.confidence_score = min(c.confidence_score if c.confidence_score is not None else 1.0, UNVERIFIED_CAP)
            k = conf_key(c)
            conf_by[k] = min(conf_by.get(k, 1.0), UNVERIFIED_CAP)
            n += 1
    return n


def drop_partial_capture_artifacts(changes: list[Change], old_len: int, new_len: int) -> tuple[list[Change], int]:
    """A copy that is much shorter only part of the page, so items missing from it are not really Removed, and items the
    other copy lacks are not really Added. Drop those; Modified / Reworded (matched on both sides) stay."""
    drop = set()
    if is_partial(new_len, old_len):  # the new copy covers much less of the page
        drop.add(REMOVED)
    if is_partial(old_len, new_len):  # the previous copy covered much less of the page
        drop.add(ADDED)
    if not drop:
        return changes, 0
    kept = [c for c in changes if c.change_type not in drop]
    return kept, len(changes) - len(kept)


class ChangeDetector:
    def __init__(self, mode: str = "hybrid", embed: Embedder | None = None,
                 reworded_threshold: float = 0.88, pair_threshold: float = 0.70):
        self.mode = mode if embed else "rule"
        self.requested_mode = mode
        self.embed = embed
        self.rt = reworded_threshold
        self.pt = pair_threshold
        self._vecs: dict[str, list[float]] = {}
        self.semantic_error: str | None = None

    # -- semantic layer -------------------------------------------------------------------------
    def _prepare(self, texts: list[str]) -> None:
        todo = sorted({t for t in texts if t and t not in self._vecs})
        if self.mode != "hybrid" or not todo:
            return
        res = self.embed(todo)
        if isinstance(res, Err):
            self.semantic_error = res.reason  # degrade to rule-only for this comparison, recorded
            self.mode = "rule"
            return
        self._vecs.update(zip(todo, res.value, strict=True))

    def _sim(self, a: str, b: str) -> float:
        if self.mode == "hybrid" and a in self._vecs and b in self._vecs:
            return round(cosine(self._vecs[a], self._vecs[b]), 4)
        return round(jaccard(a, b), 4)

    def _certainty(self, ch: Change) -> float | None:
        if ch.change_type == NO_CHANGE:
            return None
        if ch.change_type in (ADDED, REMOVED):
            return 0.9
        if ch.similarity is None:  # rule-keyed diff (pricing price/period/currency): exact
            return 1.0
        lo, hi = (self.pt, self.rt) if self.mode == "hybrid" else (0.5, 1.0)
        if ch.change_type == REWORDED:
            margin = (ch.similarity - hi) / max(1e-6, 1 - hi)
        else:  # Modified: most certain far below the Reworded boundary, least right at it
            margin = (hi - ch.similarity) / max(1e-6, hi - lo)
        return round(0.5 + 0.5 * min(1.0, max(0.0, margin)), 4)

    def annotate(self, changes: list[Change], source_type: str = "web_page",
                 item_conf: dict[tuple[str, str], float] | None = None) -> list[Change]:
        for ch in changes:
            ch.source_type = str(source_type)
            ch.impact_severity = impact_severity(ch)
            cert = self._certainty(ch)
            ic = (item_conf or {}).get(conf_key(ch))
            ch.confidence_score = None if cert is None else round(cert * (ic if ic is not None else 1.0), 4)
        return changes

    # -- diff primitives ------------------------------------------------------------------------
    def _single(self, field: str, old, new) -> list[Change]:
        if not old and not new:
            return []
        if old and not new:
            return [Change(field, REMOVED, field, old.value, None, old.evidence, None)]
        if new and not old:
            return [Change(field, ADDED, field, None, new.value, None, new.evidence)]
        o, n = _Item(field, old.value, old.evidence), _Item(field, new.value, new.evidence)
        if _same(o, n):
            return []
        sim = self._sim(o.value, n.value)
        kind = REWORDED if self.mode == "hybrid" and sim >= self.rt else MODIFIED
        return [Change(field, kind, field, o.value, n.value, o.evidence, n.evidence, sim)]

    def _items(self, field: str, olds: list[_Item], news: list[_Item], key_prefix: str = "",
               pair: bool = True) -> list[Change]:
        olds, news = list(olds), list(news)
        for o in list(olds):
            match = next((n for n in news if _same(o, n)), None)
            if match:
                olds.remove(o)
                news.remove(match)
        pairs = sorted(((self._sim(o.value, n.value), i, j) for i, o in enumerate(olds)
                        for j, n in enumerate(news)), reverse=True) if pair else []
        pair_min = self.pt if self.mode == "hybrid" else 0.5
        used_o: set[int] = set()
        used_n: set[int] = set()
        out: list[Change] = []
        for sim, i, j in pairs:
            if sim < pair_min:
                break
            if i in used_o or j in used_n:
                continue
            used_o.add(i)
            used_n.add(j)
            o, n = olds[i], news[j]
            kind = REWORDED if self.mode == "hybrid" and sim >= self.rt else MODIFIED
            out.append(Change(field, kind, key_prefix + n.key, o.value, n.value, o.evidence, n.evidence, sim))
        left_o = [o for i, o in enumerate(olds) if i not in used_o]
        left_n = [n for j, n in enumerate(news) if j not in used_n]
        out += [_merged(field, REMOVED, key_prefix, g, old=True) for g in _by_evidence(field, left_o)]
        out += [_merged(field, ADDED, key_prefix, g, old=False) for g in _by_evidence(field, left_n)]
        return out

    def _tiers(self, old: Profile, new: Profile) -> list[Change]:
        out: list[Change] = []
        new_by = {norm_tier(t.name): t for t in new.pricing_tiers}
        old_by = {norm_tier(t.name): t for t in old.pricing_tiers}
        for k, o in old_by.items():
            n = new_by.get(k)
            if n is None:
                out.append(Change("pricing_tiers", REMOVED, o.name, _tier_str(o), None, o.evidence, None))
                continue
            diffs = []
            pct = None
            if o.price != n.price:
                if o.price and n.price is not None:
                    pct = round((n.price - o.price) / o.price * 100, 1)
                diffs.append(f"price {_fmt(o.price)} -> {_fmt(n.price)}" + (f" ({pct:+.1f}%)" if pct is not None else ""))
            if norm(o.period or "") != norm(n.period or ""):
                diffs.append(f"period {o.period} -> {n.period}")
            if (o.currency or "") != (n.currency or ""):
                diffs.append(f"currency {o.currency} -> {n.currency}")
            for q in ("usage_unit", "target_segment"):  # s2 qualifiers: compared only when both snapshots state
                a, b = getattr(o, q), getattr(n, q)       # them, so pre-s2 snapshots never yield false changes
                if a and b and norm(a) != norm(b):
                    diffs.append(f"{q} {a} -> {b}")
            if diffs:
                out.append(Change("pricing_tiers", MODIFIED, n.name, _tier_str(o), _tier_str(n), o.evidence,
                                  n.evidence, None, o.price, n.price, pct, "; ".join(diffs)))
            if (terms := _terms_change(o, n)) is not None:
                out.append(terms)
            out += self._items("pricing_tiers.included",
                               [_Item(x, x, x) for x in o.included], [_Item(x, x, x) for x in n.included],
                               key_prefix=f"{n.name}: ")
        out += [Change("pricing_tiers", ADDED, n.name, None, _tier_str(n), None, n.evidence)
                for k, n in new_by.items() if k not in old_by]
        _annotate_moves(out)
        return out

    # -- entry point ----------------------------------------------------------------------------
    def detect(self, old: Profile, new: Profile, source_type: str = "web_page",
               item_conf: dict[tuple[str, str], float] | None = None) -> list[Change]:
        self.mode = self.requested_mode if self.embed else "rule"
        self.semantic_error = None
        texts = [x.value for p in (old, new) for x in (p.value_proposition, p.target_market) if x]
        texts += [f.value for p in (old, new) for f in p.features]
        texts += [i for p in (old, new) for t in p.pricing_tiers for i in t.included]
        texts += [r.title for p in (old, new) for r in p.open_roles]
        s3 = [f for f in S3_LISTS if f in old.model_fields_set]
        texts += [x.value for p in (old, new) for f in s3 for x in getattr(p, f)]
        self._prepare(texts)

        changes = self._single("value_proposition", old.value_proposition, new.value_proposition)
        changes += self._single("target_market", old.target_market, new.target_market)
        changes += self._items("features", [_Item(f.value, f.value, f.evidence) for f in old.features],
                               [_Item(f.value, f.value, f.evidence) for f in new.features])
        changes += self._tiers(old, new)
        changes += self._items("open_roles", [_Item(r.title, r.title, r.evidence) for r in old.open_roles],
                               [_Item(r.title, r.title, r.evidence) for r in new.open_roles], pair=False)
        for f in s3:
            changes += self._items(f, [_Item(x.value, x.value, x.evidence) for x in getattr(old, f)],
                                   [_Item(x.value, x.value, x.evidence) for x in getattr(new, f)], pair=f != "customers")
        if "trial" in old.model_fields_set:
            changes += self._single("trial", old.trial, new.trial)
        changes += self._watches(old, new)
        if not changes:
            changes = [Change("*", NO_CHANGE, "*", detail="text changed (formatting/ordering) but no profile change")]
        return self.annotate(changes, source_type, item_conf)


    def _watches(self, old: Profile, new: Profile) -> list[Change]:
        olds, news = {norm(w.question): w for w in old.watches}, {norm(w.question): w for w in new.watches}
        out: list[Change] = []
        for k, o in olds.items():
            n = news.get(k)
            if n is None:
                out.append(Change("watches", REMOVED, o.question, o.value, None, o.evidence, None))
            elif not _same(_Item(k, o.value, o.evidence), _Item(k, n.value, n.evidence)):
                out.append(Change("watches", MODIFIED, n.question, o.value, n.value, o.evidence, n.evidence,
                                  round(jaccard(o.value, n.value), 4)))
        out += [Change("watches", ADDED, n.question, None, n.value, None, n.evidence)
                for k, n in news.items() if k not in olds]
        return out


S3_LISTS = ("integrations", "customers", "compliance")


def _has_terms(t) -> bool:
    return isinstance(t, PricingTierS4) and bool(set(S4_TERMS) & t.model_fields_set)


def _term(v) -> str:
    return "none" if v is None else _fmt(v) if isinstance(v, (int, float)) else str(v)


def _terms_change(o, n) -> Change | None:
    if not (_has_terms(o) and _has_terms(n)):
        return None
    diff = [k for k in S4_TERMS if (norm(v) if isinstance(v := getattr(o, k), str) else v)
            != (norm(w) if isinstance(w := getattr(n, k), str) else w)]
    if not diff:
        return None
    old = "; ".join(f"{k} {_term(getattr(o, k))}" for k in diff)
    new = "; ".join(f"{k} {_term(getattr(n, k))}" for k in diff)
    detail = "; ".join(f"{k} {_term(getattr(o, k))} -> {_term(getattr(n, k))}" for k in diff)
    return Change("pricing_tiers.terms", MODIFIED, n.name, old, new, " | ".join(o.terms_evidence) or o.evidence,
                  " | ".join(n.terms_evidence) or n.evidence, None, detail=detail)


def _annotate_moves(changes: list[Change]) -> None:
    """Included item Removed from tier A and Added to tier B (same text) -> detail "moved A -> B" on both."""
    inc = [c for c in changes if c.field == "pricing_tiers.included"]
    for r in (c for c in inc if c.change_type == REMOVED):
        a_tier, _, item = r.item_key.partition(": ")
        add = next((c for c in inc if c.change_type == ADDED and c.detail is None and
                    norm(c.item_key.partition(": ")[2]) == norm(item) and c.item_key.partition(": ")[0] != a_tier), None)
        if add is not None:
            r.detail = add.detail = f"moved {a_tier} -> {add.item_key.partition(': ')[0]}"


def _fmt(p: float | None) -> str:
    return "n/a" if p is None else (f"{p:g}")


def _tier_str(t) -> str:
    price = "custom" if t.price is None else f"{t.currency or ''} {_fmt(t.price)}/{t.period or '?'}".strip()
    return f"{t.name}: {price}"
