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

## Open judgement calls (agree on these as a team)
- **Changelog pages:** release titles count as `features`. This is debatable, so the paper should say so.
- **Reworded traps:** "Basic reconciliation" → "Simple bank reconciliation" and "Log search" → "Lightning-fast log search"
  are labelled *same meaning*. If you disagree, move them to `expected_changes` as Modified.
- **Feature descriptions:** the short descriptions under feature names are *not* separate features.

## Sign-off
- [ ] Gunashreya S Budihal — date:
- [ ] Harsha S R — date:
- [ ] Jeevan Kumar H N — date:

If an entry changes after sign-off, re-run `python -m evaluation.evaluate --tune` and then `python -m evaluation.evaluate`.
