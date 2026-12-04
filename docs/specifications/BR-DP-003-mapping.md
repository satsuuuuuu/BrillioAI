# BR-DP-003 - Mapping contracts and acceptance requirements

## Scope and baseline

TG-05.1 design; accepted implementation baseline e2582a25a845.
TG-03 and TG-04 are accepted for supported structural extraction, not
reporting approval. This specification supplements the existing generalized,
reporting-policy and reference-acceptance specifications; it does not replace
or authorize exceptions to them. Resolve any discrepancy before integration.
The following subdivision of TG-05 is proposed for adoption at this checkpoint.

| Checkpoint | Deliverable |
|---|---|
| TG-05.1 | Canonical mapping contracts and acceptance requirements |
| TG-05.2 | Source identifier hardening and catalog indexing |
| TG-05.3 | Project, panel and product equivalence |
| TG-05.4 | Banner, condition and respondent base matching |
| TG-05.5 | Hedonics metric and scale mapping |
| TG-05.6 | Just Right response group mapping |
| TG-05.7 | Preference, Overall Liking and Purchase Intention mapping |
| TG-05.8 | Numerical unit and precision resolution |
| TG-05.9 | Significance and comparison mapping |
| TG-05.10 | Conflict, ambiguity and omission reconciliation |
| TG-05.11 | Integrated mapping engine and reference testing |
| TG-05.12 | Formal mapping engine acceptance |

## Contract boundaries

`MappingCatalog` retains the original destination catalog, the ordered
set of panel workbook SHA-256 fingerprints and exactly one `MappingRecord`
per physical destination. Original destination snapshots and identifiers
cannot be substituted. `SourceReference` identifies a source by workbook
fingerprint, kind and canonical record ID, with distinct original cell
locations. The existing parsers use the SHA-256 as workbook ID. A significance
reference uses its associated canonical statistical record ID, within the
SIGNIFICANCE kind. Source IDs may recur across destinations; this does not
imply statistical equivalence. `MatchCheck` records a dimension, validation
state and opaque evidence identifiers. Evidence identifiers are not proof,
verified approvals or permission to write. The subsequent engine must
resolve every reference against accepted catalogs and authenticated metadata.

`MATCHED` is a structurally well-formed direct match claim: exactly one
source, passing checks with evidence references for all applicable dimensions,
and no outstanding row diagnostics. It is not a verified match at TG-05.1.
`UNMATCHED` means no established validated source, and may retain candidates.
`AMBIGUOUS` requires two or more distinct candidates; `CONFLICT` records
incompatible evidence. Nonmatched outcomes require explicit diagnostics.
Mapping state is independent of protection and population state. The mapping
catalog always reports REVIEW_REQUIRED at this milestone, with no write
authorization. No numeric or marker transfer payload is generated.

For a supported marker match, the matched numerical parent must refer to
the same source workbook and canonical statistic ID. Absent source markers
have no physical reference and must be considered by the omission audit.
Blank marker observations must not be treated as permission to delete an
existing marker. Multi-source derived values and marker transformations
require separate reviewed contracts; neither is implemented here.

## Acceptance requirements

| ID | Requirement |
|---|---|
| TG-M-001 | Consume only structurally accepted, fingerprint-verified parser outputs; revalidate fingerprints at mapping boundaries. |
| TG-M-002 | Preserve original source and destination records and all extraction diagnostics. Never mutate the workbooks. |
| TG-M-003 | Use workbook fingerprint, canonical identity and source cell evidence; validate source membership, source kind and exact evidence independently. |
| TG-M-004 | Preserve full Q/P identifiers, decimal subcodes and product codes including leading zeroes. Reject malformed identifiers rather than truncating them. |
| TG-M-005 | Establish explicit project, panel, product or shared-subject, complete banner and condition equivalence. No default column, fuzzy-label acceptance or filename-only identity. |
| TG-M-006 | Resolve respondent eligibility, base kind, weighting and question-specific conditional populations; equal base values are not proof of equivalent populations. |
| TG-M-007 | Establish metric, scale and response/category/net equivalence; distinguish categories from nets. Use exported statistics first. Any fallback requires documented approval and independent tests. |
| TG-M-008 | Resolve source and destination units, storage representation and precision without premature rounding or inferring counts from rounded percentages. Retain exact Decimal tokens. |
| TG-M-009 | Preserve genuine zero, missing, suppressed, invalid and unavailable values as distinct states. Do not invent data or promote unavailable values to present. |
| TG-M-010 | Establish significance receiving subject, referenced comparison targets, group and confidence legend. Preserve raw case; absent slots and blank slots differ. No inferred marker rewrite or deletion. |
| TG-M-011 | Require unique validated source selection per direct destination; do not pick the first candidate or silently merge cross-table identities. Retain candidate and conflict evidence. |
| TG-M-012 | Account for every physical destination exactly once, with additional source-omission and absent-slot audit. Preserve template structure; intentional omissions require project-specific approval. |
| TG-M-013 | Treat reused sources independently for each destination; repeated Q15 or base cells are not evidence of reporting equivalence. |
| TG-M-014 | Preserve original protection inventory and separate match outcomes from population eligibility, execution authorization and replacement approval. VALIDATE_ONLY is default. |
| TG-M-015 | Maintain deterministic results and evidence digests independent of input ordering where semantically equivalent; reject stale or tampered catalogs and approval bindings. |
| TG-M-016 | Keep no-write diagnostics and counts auditable. No LLM-generated statistical values or automatic equivalence approvals. |
| TG-M-017 | Test synthetic success, conflict, ambiguity, omissions, unit differences, malformed identifiers and stale evidence. Preserve existing regression suites and separate project-specific reference validators. |
| TG-M-018 | Require independent reporting acceptance and fingerprint-bound project approvals before population or release. Structural matching alone cannot establish readiness. |

## Reference targets and unresolved conditions

The accepted reference has 132213 canonical source record occurrences across
three distinct panels, and 1738 template destinations (1050 numerical, 688
marker). It has 74 assessed absent marker positions, 30 canonical template
review diagnostics and four separate workbook preservation diagnostics.
These are reference counts, not production limits or target match counts.
The source-side malformed decimal identifier defect must be corrected before
mapping acceptance. Missing Purchase Intention category positions require a
project-specific reporting decision. Unresolved bases, scales, storage units,
comparison definitions, omission decisions and workbook preservation must
remain visible; no target of 100 percent matched is imposed by filling gaps.

The next milestone establishes strict source identifiers and an index of
canonical records. Production activation, workbook population, metadata
approval, arithmetic fallback, mapping validation and output QA are outside
TG-05.1. The source and destination parsers and existing BR-DP-001/002
behavior must remain unchanged at this checkpoint.
