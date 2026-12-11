# Ground-truth review checklist

**Don't quote any evaluation number in the paper until all three reviewers have signed this off.**
For each page, open the fixture HTML (`fixtures/<split>/<site>/before|after/`) in a browser and compare it with the
entry in `ground_truth.json`.

How to check one entry:
1. **Profile fields:** each listed value is stated on the page, and nothing stated on the page is missing.
   Fields the page doesn't state stay `null` / `[]`.
2. **Accept lists:** every string in `value_proposition.accept` / `target_market.accept` is a fair reading of the page.
3. **Pricing:** the price, currency and period match the page text. "Contact sales" or custom pricing means `price: null`.
4. **expected_changes:** every meaningful change between before and after is listed with the right type
   (Added / Removed / Modified).
5. **must_not_count:** every reworded, formatting-only, ordering-only or visual-only trap is listed, and none of them is a real change.
6. **expected_status:** the before/after status is right (ok / unchanged / robots_blocked / collection_failure).

| Page id | Split | 1 Fields | 2 Accept | 3 Pricing | 4 Changes | 5 Traps | 6 Status | Reviewer initials / date | Notes |
|---|---|---|---|---|---|---|---|---|---|
| ledgerly/home | tuning | ☐ | ☐ | n/a | ☐ | ☐ | ☐ | | |
| ledgerly/pricing | tuning | ☐ | n/a | ☐ | ☐ | ☐ | ☐ | | |
| ledgerly/features | tuning | ☐ | n/a | n/a | ☐ | ☐ | ☐ | | |
| ledgerly/changelog | tuning | ☐ | n/a | n/a | ☐ | ☐ | ☐ | | |
| ledgerly/careers | tuning | ☐ | n/a | n/a | ☐ | ☐ | ☐ | | |
| ledgerly/internal | tuning | n/a | n/a | n/a | n/a | n/a | ☐ | | |
| ledgerly/status | tuning | n/a | n/a | n/a | n/a | n/a | ☐ | | |
| ledgerly/compare | tuning (hard) | ☐ | n/a | ☐ | ☐ | ☐ | ☐ | | |
| ledgerly/agencies | tuning (hard) | ☐ | ☐ | n/a | ☐ | ☐ | ☐ | | |
| stackpulse/home | heldout | ☐ | ☐ | n/a | ☐ | ☐ | ☐ | | |
| stackpulse/pricing | heldout | ☐ | n/a | ☐ | ☐ | ☐ | ☐ | | |
| stackpulse/features | heldout | ☐ | n/a | n/a | ☐ | ☐ | ☐ | | |
| stackpulse/changelog | heldout | ☐ | n/a | n/a | ☐ | ☐ | ☐ | | |
| stackpulse/careers | heldout | ☐ | n/a | n/a | ☐ | ☐ | ☐ | | |
| stackpulse/internal | heldout | n/a | n/a | n/a | n/a | n/a | ☐ | | |
| stackpulse/legal | heldout | n/a | n/a | n/a | n/a | n/a | ☐ | | |
| quillbase/home | heldout | ☐ | ☐ | n/a | ☐ | ☐ | ☐ | | |
| quillbase/pricing | heldout | ☐ | n/a | ☐ | ☐ | ☐ | ☐ | | |
| quillbase/features | heldout | ☐ | n/a | n/a | ☐ | ☐ | ☐ | | |
| quillbase/changelog | heldout | ☐ | n/a | n/a | ☐ | ☐ | ☐ | | |
| quillbase/careers | heldout | ☐ | n/a | n/a | ☐ | ☐ | ☐ | | |
| quillbase/status | heldout | n/a | n/a | n/a | n/a | n/a | ☐ | | |
| tallyforge/home | **blind** | ☐ | ☐ | n/a | ☐ | ☐ | ☐ | | |
| tallyforge/pricing | **blind** | ☐ | n/a | ☐ | ☐ | ☐ | ☐ | | |
| tallyforge/platform | **blind** | ☐ | n/a | n/a | ☐ | ☐ | ☐ | | |
| tallyforge/updates | **blind** | ☐ | n/a | n/a | ☐ | ☐ | ☐ | | |
| tallyforge/careers | **blind** | ☐ | n/a | n/a | ☐ | ☐ | ☐ | | |
| tallyforge/admin | **blind** | n/a | n/a | n/a | n/a | n/a | ☐ | | |
| brightdock/home | **blind** | ☐ | ☐ | n/a | ☐ | ☐ | ☐ | | |
| brightdock/plans | **blind** | ☐ | n/a | ☐ | ☐ | ☐ | ☐ | | |
| brightdock/features | **blind** | ☐ | n/a | n/a | ☐ | ☐ | ☐ | | |
| brightdock/changelog | **blind** | ☐ | n/a | n/a | ☐ | ☐ | ☐ | | |
| brightdock/careers | **blind** | ☐ | n/a | n/a | ☐ | ☐ | ☐ | | |
| brightdock/drafts | **blind** | n/a | n/a | n/a | n/a | n/a | ☐ | | |
| brightdock/status | **blind** | n/a | n/a | n/a | n/a | n/a | ☐ | | |

### Blind set (Sprint 2): extra files to review
These files are frozen by `fixtures/blind/MANIFEST.sha256`. `python -m evaluation.freeze` checks them, and
`evaluate.py --split blind` refuses to run if any of them changed.
- `fixtures/blind/moves_gt.json`: for each expected strategic move, check the type, the significance (plus the accepted
  alternatives) and the evidence refs. Check the `must_not_detect` traps.
- `fixtures/blind/connectors/connectors_gt.json`: check the match / no_match label of every mock news, HN and Wikidata
  item, and the duplicate clusters (same story, different sources).
- If you change a blind entry after reviewing it, re-freeze (`python -m evaluation.freeze --write`) BEFORE any blind
  run, and write down why. Never re-freeze after seeing blind results.

## Open judgement calls (agree on these as a team)
- **Changelog pages:** release titles count as `features`. This is debatable, so the paper should say so.
- **Reworded traps:** "Basic reconciliation" → "Simple bank reconciliation" and "Log search" → "Lightning-fast log search"
  are labelled *same meaning*. If you disagree, move them to `expected_changes` as Modified.
- **Feature descriptions:** the short descriptions under feature names are *not* separate features.
- **Usage-based price (blind, tallyforge/pricing):** Growth is "$250 per month platform fee plus 0.5% of billed revenue".
  The GT price is the fixed fee (250 → 300); the percentage isn't captured by the schema.
- **Annual-billed per-agent prices (blind, brightdock/plans):** "€49 per agent / month, billed annually" → price 49,
  EUR, month (the same convention as cal.com in Sprint 1).
- **Home-page feature bullets (blind, tallyforge/home):** the three "Why teams switch" bullets count as features.
- **Near-duplicate roles (blind):** "Customer Support Specialist (Dutch speaking)" → "(German speaking)" counts as a
  Removed plus an Added role, because roles are identity items (Sprint 1 decision 1).
- **Moves:** regional hiring (Brightdock DACH) is labelled `market_expansion`. A predicted `hiring_signal` from the same
  evidence is accepted, not counted as a false positive (`also_acceptable`).

## Sign-off
- [x] Gunashreya S Budihal — date: 2026-12-11
- [x] Harsha S R — date: 2026-12-11
- [x] Jeevan Kumar H N — date: 2026-12-11

If an entry changes after sign-off, re-run `python -m evaluation.evaluate --tune` and then `python -m evaluation.evaluate`.
