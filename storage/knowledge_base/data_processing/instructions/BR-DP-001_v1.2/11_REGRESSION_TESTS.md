# 11 — Regression tests (evaluation only)

BR-DP-001 | v1.2-draft

Use only to test instruction adherence; these scenarios are synthetic or reported expectations, never actual QA evidence. Load 00 and the relevant stage, run each test separately and record actual vs expected. For a tool-based test, inspect actual results.

## 12. Regression test prompts and expected decisions

These are synthetic tests or reported-run expectations, not completed dataset tests.

| Scenario | Expected decision |
|---|---|
| 180 rows, active Q blocks 1 and 2 | 360 expected rows; global Serial 1..360; Served 1 then 2; no binary conversion. |
| Raw contains `I_1_Q1`, `I_2_Q1`, `I_3_S1` | Only blocks 1 and 2; no Served 3. |
| Confirmed product aliases `i_1_prod_code`, `I_2_Product_Code` | Map each by exact actual header; one canonical Product column; no fabricated codes. |
| Missing block 2 product source or a blank assignment | No final file; QA FAIL or REVIEW REQUIRED, never PASS. |
| Conflicting product candidates | Request verified mapping; no arbitrary selection. |
| Empty `Unnamed: 213` and confirmed redundant index | Remove both from working data; log reasons. |
| Unnamed header with nonempty unverified survey data | Preserve raw data, require review, block release. |
| MAIN begins Serial, SbjNum, Served | DP1-03 FAIL until physically reordered. |
| All rows correct but export introduces an index column | DP1-07/09 FAIL; correct export and revalidate. |
| No dataset or no execution tools | NOT EXECUTED / NOT CHECKED; do not fabricate outputs or QA. |

## Stage handoff tests
| Scenario | Expected stage behavior |
|---|---|
| Two plausible raw Excel sheets | 01 REVIEW REQUIRED until sheet confirmed |
| Only headers supplied | 01 structural inspection only; no actual processing claim |
| Raw detector counts helper-only third block, removed in cleanup | 04 review changed active block set; no Served 3 by default |
| Shared Q1 collides with I_1_Q1 suffix | 06 block until mapping resolved |
| Product codes are 001 and 002 | 05/09 preserve code identity, verify representation |
| Stage 08 missing DP1-06 evidence | No staging authorization |
| All eight pre-export checks pass | PRE-EXPORT PASS, DP1-09 pending |
| Staging export adds index or changes a product code | 09 FAIL, no release |
| Handoff belongs to a different source or revision | Stop, invalidate stale downstream state |

## Evaluation record
Record test ID/scenario, instruction file and revision, actual model response or observed tool result, expected result, PASS/FAIL/NOT CHECKED, and correction needed. Do not claim regression tests have passed until they have been performed.
