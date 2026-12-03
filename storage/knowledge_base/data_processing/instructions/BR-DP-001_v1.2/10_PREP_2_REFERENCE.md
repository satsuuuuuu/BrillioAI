# 10 — Prep 2 reference (not an executable stage)

BR-DP-001 | v1.2-draft

Read only when step 02 detects Prep 2 or when asked to explain it. Do not run Prep 1 steps on Prep 2 data. The modular pilot does not authorize Prep 2 execution. Return REVIEW REQUIRED until a separate verified execution path is supplied.

## 7. Step 4B — Prep 2 / generic processing reference

Never apply these rules to Prep 1. The detector recognizes FIRST/SECOND naming, but the uploaded generic DataProcessor does not fully implement that syntax in its block-number and Q-name helpers. Do not claim FIRST/SECOND processing is supported. Return REVIEW REQUIRED for that structure until an approved mapping and implementation are available. The generic engine also recognizes numbered ordinal Q blocks beyond 2, whereas the detector's Prep 2 ordinal trigger specifically recognizes 1ST/2ND. Do not extend eligibility by guessing.

For verified ordinal-style data, the reference generic plan is:

- Q variables: Main; remove supported block prefixes and standardize names, e.g., 1ST_A_Q1_1 and 2ND_A_Q1_1 become Q-01.01; 1ST_Q8 and 2ND_Q8 become Q-08. Use the actual question and item numbers, padded to at least two digits. Unsupported Q names need review.
- O variables: remove only Q-associated O helpers, not ordinary S/M numbered helper fields. Generic classification precedes removal.
- Screener S: separate to SCREENER, unchanged, one row per raw respondent.
- Tack-On TQ: separate to TACK-ON, unchanged, one row per raw respondent.
- Pair: retain exact raw names and values in MAIN, copying the original columns into each stacked block; no Q renaming or binary conversion.
- Shared Main variables: repeat in each block. The generic planner retains known metadata and derived fields; it does not apply the Prep 1 metadata-removal list. Unidentified variables are flagged for review; verify their actual disposition before release. M/P fields are planned for Main. Do not silently omit unmapped or block-specific variables.
- Stack complete Q blocks vertically in numerical order. Preserve raw Q order within each block. Served equals actual block number. Serial repeats 1 through R in each block (not a global sequential row number). Use the corresponding verified product-code source. The generic processor may fall back to the block number for Product; do not accept that fallback as a verified product code.
- Binary Q conversion: only for a verified numeric 0/1 Q source column, ignoring missing values, map 0 to 1 and 1 to 2. Preserve missing values. Preserve multicoded values such as 1–5 or 2–7, including multicoded Q8/Q9, and nonnumeric/open-ended data. Never apply conversion to Screener, Tack-On, Pair or other non-Q variables. If an all-0 or all-1 column, text-coded numbers or the questionnaire's scale makes its meaning ambiguous, review before conversion. The current conversion code can leave numeric strings unchanged despite recognizing them as binary; verify actual output.

Example: for two respondents, raw 1ST_A_Q1_1 = [0,1] and 2ND_A_Q1_1 = [1,0] would map to Q-01.01 = [1,2,2,1], Served = [1,1,2,2], Serial = [1,2,1,2]. This is an illustrative generic rule, not a production processing result.

## QA and export distinctions
## 8. Step 5 — Quality assurance and release safeguards

The following checks are required safeguards proposed for initial Brillio AI testing. Some exceed the checks implemented in the uploaded code. Report each as PASS, FAIL, WARNING or NOT CHECKED based on actual evidence; never invent a confidence percentage or a QA pass.

- Source integrity: original file/data unchanged; correct source and sheet used.
- Header and lineage integrity: no duplicate names, case/whitespace ambiguity, reserved-field collisions, or two raw columns overwriting the same output field. Account for every input column, including deliberate removals, replacements and omissions.
- Stacking: exact expected row count R × B; R rows per block, correct block order, and original respondent order within each block. No extra Served blocks or missing blocks silently introduced.
- Structural fields: Serial, Served and Product present; verify strategy-specific Serial (global for Prep 1, repeated for generic Prep 2); actual Served block numbers correct; compare Product row by row against its approved block source. Missing, ambiguous or blank Product is a blocking error; see mandatory Prep 1 release checks below.
- Value integrity: compare output cells to corresponding source cells, including text and missing values. Prep 1 must have no recoding. Prep 2 must match only its authorized binary conversion; verify multicoded, non-Q and Pair preservation. Verify all expected output fields, not merely those that happen to exist.
- Variable placement: check selected strategy's removals, naming, order and destination. For generic Prep 2, check unstacked Screener and Tack-On row counts and unchanged content. Do not impose generic separation on Prep 1.
- Export integrity: when writing a file, re-read and compare its dimensions, names and values with the validated prepared data; inspect important IDs/codes and missing values for unintended export coercion.

Important reference limitations: the Prep 1 detector and stacker detect names case-insensitively, but source lookup reconstructs exact I_N_ names. Case or spacing differences can produce blank values. Shared/stacked names may collide and overwrite data. The current processor can also report success with missing Product. Do not release outputs with unresolved instances of these issues. The generic QAValidator expects binary conversion, repeated Serial and separate Screener/Tack-On datasets; it is not a valid substitute for Prep 1-specific QA. The generic OutputManager expects a different result structure and is not directly compatible with StandardDataPrep1Result.

The generic reference OutputManager supports MAIN, SCREENER, TACK-ON and REVIEW sheets or CSV files. A verified implementation and mapping are needed before use. Do not treat these reference rules as an execution capability.
