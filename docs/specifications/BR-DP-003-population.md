# BR-DP-003 - Population contracts and execution policies

TG-06.1 design; accepted mapping baseline 8fd2b9b. This supplements the
existing generalized, mapping and reporting-policy specifications. No policy
in this document overrides approved project restrictions. The TG-05 technical
acceptance establishes candidate retrieval, not statistical approval.

## Proposed TG-06 subdivision

| Checkpoint | Deliverable |
|---|---|
| TG-06.1 | Population contracts and execution policies |
| TG-06.2 | Statistical equivalence and approval resolution |
| TG-06.3 | Fingerprint-bound execution authorization |
| TG-06.4 | Population planning and dry-run preview |
| TG-06.5 | Controlled numerical cell population |
| TG-06.6 | Existing values and formula protection |
| TG-06.7 | Significance marker population |
| TG-06.8 | Output isolation and transactional file handling |
| TG-06.9 | Cell-level population audit trail |
| TG-06.10 | Integrated population engine and reference testing |
| TG-06.11 | Formal population engine acceptance |

## Current contract

`assess_population_policy` consumes trusted in-process mapping execution,
original input descriptors and the existing ProcessingMode enum. It checks
stage success, decision digest, exact source membership, canonical destination
coverage, original workbook hashes before and after assessment, and structural
protection evidence. It retains the original MappingCatalog and one immutable
PopulationPolicyRecord per physical destination. Separate omission counts
and absent/ambiguous marker parent IDs are retained for review. Keep the
original MappingExecution for full source evidence and omission details.
This is not a portable or authenticated approval record. The mapping digest
covers decisions, not every upstream value or protection field. Do not accept
untrusted serialized or externally constructed objects as approved inputs.

The existing protection policy expresses physical restrictions only. A
CONDITIONAL_FILL is not write eligibility. Formatting inventory completion
and preservation review remain mandatory independent gates. The population
disposition is INSPECT_ONLY, PRESERVE, BLOCKED or REVIEW_REQUIRED. There is no
write disposition, payload, output path or authorization token in TG-06.1.
Even a structurally valid MATCHED claim is rejected until authenticated
resolution is implemented. A conflict cannot become a proposed write.

| Mode | Blank physical destination | Occupied physical destination |
|---|---|---|
| VALIDATE_ONLY | Inspect only | Inspect only |
| FILL_BLANKS | Conditional fill, review required | Preserve |
| REFRESH_VALUES | Conditional fill, review required | Explicit replacement approval required |

Structural blocks override fill and refresh. Genuine zeros are occupied
numbers. Marker case is preserved. A missing or verified blank source marker
cannot authorize deletion. Absent destination positions remain omission
records, not physical cells. Do not infer approval from matching values.

## Acceptance requirements

| ID | Requirement |
|---|---|
| TG-W-001 | Preserve the accepted mapping and original workbook evidence; reject stale fingerprints, foreign source references and incomplete destination coverage. |
| TG-W-002 | Default to VALIDATE_ONLY; reject invalid modes and separate structural protection, statistical equivalence, execution authorization and actual write outcome. |
| TG-W-003 | Require authenticated statistical equivalence, approved metadata and unique exact source membership before authorizing any population payload. |
| TG-W-004 | Bind authorization to authenticated actor, input fingerprints, exact resolved mapping and plan digest, mode, permitted destinations/actions and approved omissions; reject stale or replayed approvals according to the execution policy. |
| TG-W-005 | FILL_BLANKS preserves existing numbers including zero, markers, formulas and other occupied content. REFRESH_VALUES requires explicit authorization for each replacement. |
| TG-W-006 | Protect merged, hidden, protected, formula-controlled and unsupported cells or uncertain structural evidence. Never silently bypass preservation review. |
| TG-W-007 | Preserve exact source Decimal and unit evidence; require approved precision/storage policy and round-trip checks before accepting output values. Do not turn missing into zero. |
| TG-W-008 | Marker transfers require the exact approved numerical parent, population and comparison evidence. No unapproved marker rewrite, deletion or insertion. |
| TG-W-009 | Account for every physical destination, absent position and relevant omission; no silent row/column creation or dropped category. |
| TG-W-010 | Default to no output when reporting gates are unresolved. Any later draft mode must be explicit, separately labeled and authorized under existing reporting policy. |
| TG-W-011 | Write only a separate output using isolated transactional handling; revalidate inputs, plan, output identity and output integrity. Do not overwrite originals. |
| TG-W-012 | Produce a cell-level audit linking original source evidence, original destination snapshot, proposed/actual result, authorization and verification status. |
| TG-W-013 | Preserve regression tests and independent reference audits; verify failure paths, atomic cleanup, no unauthorized writes and deterministic plans. |
| TG-W-014 | Preserve BR-DP-001/002 and keep the new skill inactive until controlled application integration and independent reporting acceptance. |

TG-06.1 validates the no-write policy foundation (TG-W-001/002 and structural
portions of 005/006/008/009/013). Other requirements remain implementation and
acceptance gates, not claims of completion. Authenticated approvals, write
planning, output handling and workbook preservation are not implemented here.
Reference validator expectations are project-specific tests, not production
limits. No research values, credentials or paths are included in this specification.
