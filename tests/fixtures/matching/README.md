# Matcher fixtures

This directory holds the versioned, synthetic inputs and outputs of the
song-matching redesign:

- `corpus.v1.json` — held-out validation corpus: labels positive, negative,
  and ambiguous candidate sets. It never participates in calibration.
- `corpus.train.v1.json` — stratified training corpus used by the Phase 4
  calibration harness.
- `legacy-baseline.v1.json` — current decision of all six cross-provider
  routes on the validation corpus, with classification metrics, query
  derivation, and local decision latency.
- `calibration-report.v1.json` — the Phase 4 grid-search result: best
  policy, train metrics, and held-out validation metrics.

Regenerate the legacy report from the repository root with:

```powershell
python -m tools.legacy_matching_baseline `
  --latency-iterations 200 `
  --output tests\fixtures\matching\legacy-baseline.v1.json
```

Re-run the Phase 4 calibration (takes ~75 s locally) with:

```powershell
python -m tools.calibrate_matching `
  --train tests\fixtures\matching\corpus.train.v1.json `
  --validation tests\fixtures\matching\corpus.v1.json `
  --output tests\fixtures\matching\calibration-report.v1.json
```

The frozen policy lives in `PrecisionFirstPolicy` defaults and is verified
against the report by `tests/unit/domain/matching/test_v4_gates.py`. Only
re-run calibration when the corpus changes, and re-freeze the policy only
with a bump of `MATCHER_VERSION` in `src/spotify_to_tidal/domain/matching/v2.py`.

Precision and recall exclude cases labelled `ambiguous`. A wrong candidate on
a positive case counts as both a false positive and a false negative. The
not-found percentage includes every applicable corpus case.

Latency covers only local scoring, selection, and query derivation. It excludes
provider and network time, so the versioned values are descriptive rather than
an invariant. Tests compare decisions and metrics while only requiring latency
to have been measured.

`requests_per_track` is deliberately `null`: the pure scorer seam does not run
provider searches, and the legacy strategies have route-specific fallbacks and
caches. Reporting a number from this harness would conflate derived query count
with actual SDK requests.
