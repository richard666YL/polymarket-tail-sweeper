# Research protocol and AI-assistance disclosure

This repository is an AI-assisted research and paper-trading project. AI tools have
helped draft and review code, tests, and documentation. A commit in this repository
must not be interpreted as evidence that any applicant completed the work without
assistance. The researcher remains responsible for the research question, data
provenance, pre-analysis choices, independent review of the implementation, and the
claims made from any results.

The software does not place real-money orders. Its execution model replays observed
order-book snapshots and cannot establish that a live order would have filled at the
same price or size.

## Pre-analysis record

Before inspecting an experiment's outcome, create a dated record outside the raw-data
directory containing at least the fields below. This is an empty template, not an
experiment result.

```yaml
research_question: ""
hypothesis: ""
primary_endpoint: ""
secondary_endpoints: []
data_collection_start_utc: ""
data_collection_end_utc: ""
database_sha256: ""
code_commit_sha: ""
reference_sources: []
cutoffs_seconds: []
paper_stakes_usdc: []
latencies_ms: []
opening_offset_filter_ms: null
reference_age_filter_ms: null
bootstrap_samples: 5000
bootstrap_block_sizes: [1, 3, 6, 12]
random_seed: 1729
practical_effect_hurdles: {}
exclusion_rules: []
stopping_rule: ""
```

Use `null` only when no additional filter is intentionally applied. Do not fill a
missing choice after looking at the result without recording it as a deviation.

## Execution and provenance

For every reported run:

1. Preserve the exact code commit SHA and SQLite SHA-256.
2. Save the full command and software version.
3. Keep official and proxy reference sources separate.
4. Export deterministic CSV/SVG artifacts and run the matching verifier.
5. Report all predeclared parameter values, including unfavorable results and empty
   groups; do not replace missing observations with simulated values.
6. Label synthetic fixtures and tests as synthetic. They validate implementation, not
   empirical profitability.

Raw databases, collected order books, credentials, `.env` files, and account data must
not be committed. Aggregated exports do not replace the private, immutable input
snapshot used to produce them.

## Deviations and interpretation

Any change made after results are viewed must be logged with the original choice, new
choice, timestamp, reason, and whether the changed analysis is exploratory. A later
confirmatory claim requires a new, non-overlapping data period or another genuinely
independent sample.

Reports must distinguish point estimates, bootstrap intervals, descriptive support
ratios, and causal claims. Bootstrap support is not a posterior probability or a
traditional p-value. Common-support filtering, proxy TWAP error, missing snapshots,
market dependence, static-book replay, hidden liquidity, queue position, cancellation,
and market impact remain limitations even when an interval excludes zero.

AI-generated suggestions may identify candidate tests or methods, but they do not
validate data quality or statistical assumptions. Material claims should be checked
against the implementation, exported provenance, and appropriate primary sources by
the researcher before being used in an application, paper, or presentation.
