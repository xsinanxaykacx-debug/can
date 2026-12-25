# Stage 5 — Analysis engine

## Analysis contract

- The comparison anchor is the selected minute slot and its score. Historical candidates must have the same score at their matched minute.
- The fixed, ordered tolerance windows are `0.01`, `0.03`, `0.05`, `0.10`, `0.20`. The boundary is inclusive and evaluated with decimal arithmetic, not binary-float subtraction.
- Market order is canonical and stable: `MS1`, `MSX`, `MS2`, `KGV`, `KGY`, `0,5A`, `0,5Ü`, `1,5A`, `1,5Ü`, `2,5A`, `2,5Ü`, `3,5A`, `3,5Ü`.
- Historical odds similarity and movement similarity use only the selected minute and earlier recorded slots. Future-minute odds are context-only and are never fed into the similarity score.
- Previous/current and current/next observed minute comparisons are returned separately. The response explicitly marks the next-minute side as excluded from similarity scoring.
- Final-result frequencies, next-goal windows (5/10/15 minutes), and Wilson 95% intervals are descriptive historical statistics. An observation enters a goal-window denominator only when the relevant time window is observable.
- The server-side batch endpoint executes the five tolerances in fixed order, each for exact minute and bounded ±5-minute search: ten deterministic analyses in one request.

## API

`GET /api/auto-analysis?key=<match_key>&minute=<minute>&markets=MS1|MSX`

Returns:
- `tolerance_windows` and `analysis_count`;
- ordered `analyses` entries with `mode`, `tolerance`, minute bounds and full analysis result;
- selected match's previous/current/next minute context, with next odds excluded from similarity scoring.

The existing `/api/similar-matches` endpoint remains available for manual one-tolerance exact/range analysis. Bot-Ex automatic analysis now calls the batch endpoint once instead of issuing ten serial requests.

## Regression coverage

`tests/test_stage5_analysis.py` covers:
- all five tolerance boundaries, including inclusive equality and just-outside values;
- stable market/tolerance order;
- Wilson interval reference values and invalid sample counts;
- previous/current/next minute context;
- future-minute odds mutation not changing the same-minute similarity score;
- ten-run batch ordering and repeated-run deterministic output;
- exact-minute and ±5-minute bounds.

## Verification

The tests are committed, but this stage is not accepted until the local full regression suite and CI complete successfully. No live database or `KAYITLAR` data files are modified by the analysis code changes.
