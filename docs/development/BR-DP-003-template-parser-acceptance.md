# BR-DP-003 - Template Parser Acceptance

## 1. Acceptance baseline

- Milestone: TG-04.11
- Branch: feature/br-dp-003-topline-generation
- Implementation baseline: f4317756c83c
- Python: 3.12.10
- Procedure: Standard Topline Generation
- Extraction acceptance: PASS
- Reporting readiness: REVIEW_REQUIRED
- Production activation: Not authorized

## 2. Supported extraction scope

The template parser provides deterministic, read-only
extraction of supported XLSX reporting templates.

Accepted components:

- Canonical destination data contracts.
- Workbook structural inspection.
- Worksheet and section identification.
- Question and variable identification.
- Panel and product header extraction.
- Metric and response label extraction.
- Canonical destination identification.
- Existing-value and formula protection assessment.
- Significance and formatting inventory.
- Integrated parser and independent XML validation.

Public interface:

`app.skills.topline_generation.template_parser.parse_template`

## 3. Implementation integrity and regression tests

| Criterion | Result |
|---|---|
| Tracked implementation files | 43/43 PASS |
| Unit tests | 532/532 PASS |
| Integration tests | 44/44 PASS |
| Combined automated tests | 576/576 PASS |
| Unit test duration | 23.469 seconds |
| Integration test duration | 3.805 seconds |
| Dependency integrity | PASS |
| Initial working tree | Clean |
| Validator exit code | 0 |

## 4. Reference inventory

Reference profile: NERO R5 Instant Coffee CLT.

| Inventory | Count |
|---|---:|
| Reporting sections | 5 |
| Question occurrences | 39 |
| Unique question identifiers | 38 |
| Statistical column identities | 54 |
| Numerical destinations | 1050 |
| Significance destinations | 688 |
| Combined canonical destinations | 1738 |
| Blank numerical destinations | 756 |
| Existing numerical values | 294 |
| Explicit blank marker slots | 679 |
| Existing markers | 9 |
| Absent marker positions | 74 |
| Destination formatting records | 1738 |
| Workbook style definitions | 165 |
| Distinct destination styles | 61 |
| Workbook package parts | 18 |
| Remaining unassigned cells | 0 |
| Canonical review diagnostics | 30 |
| Authorized writes | 0 |

Reference counts are acceptance expectations, not
hardcoded production extraction limits.

## 5. Repeated execution acceptance

Five consecutive Windows executions passed.
Each execution completed eleven structural stages.

| XML audit | Per run | Five runs |
|---|---:|---:|
| Cell snapshots | 1738 | 8690 |
| Existing numbers | 294 | 1470 |
| Style associations | 1738 | 8690 |
| Existing markers | 9 | 45 |
| Occupied numerical coverage | 294 | 1470 |
| Package parts | 18 | 90 |
| Total checks | 4091 | 20455 |
| Mismatches | 0 | 0 |

Repeated checks are verification occurrences,
not additional unique destination records.

- Evidence repeatability: PASS.
- Final input fingerprint: PASS.
- Tracked-object release: PASS.
- Unauthorized writes: 0.

## 6. Performance observations

Measurements were obtained with allocation tracing enabled.

| Run | Parse seconds | With audit and digest seconds |
|---|---:|---:|
| 1 | 1.798 | 3.432 |
| 2 | 2.852 | 4.540 |
| 3 | 2.331 | 3.126 |
| 4 | 1.415 | 2.211 |
| 5 | 1.423 | 2.209 |

Average parser duration: 1.964 seconds.

| Run | Loaded MiB | Released MiB | Lifetime peak MiB |
|---|---:|---:|---:|
| Baseline | - | 45.23 | 74.90 |
| 1 | 55.43 | 54.98 | 87.65 |
| 2 | 56.66 | 55.88 | 88.73 |
| 3 | 57.23 | 56.30 | 89.23 |
| 4 | 56.50 | 56.07 | 89.23 |
| 5 | 57.41 | 56.16 | 90.02 |

Released RSS increase from Run 1 to Run 5: 1.18 MiB.
Traced allocation peak range: 37.01 to 37.11 MiB.
Traced retained allocations: 0.07 to 0.17 MiB.
Excess tracked parser objects: none detected.

Five sequential runs do not establish long-running
memory stability, complete leak detection, or concurrency
safety. Extended service profiling remains assigned to TG-09.

## 7. Outstanding reporting requirements

The canonical catalog retains 30 review diagnostics:

| Diagnostic | Count |
|---|---:|
| BASE_WEIGHTING_AND_ELIGIBILITY_REQUIRED | 5 |
| SCALE_AND_RESPONSE_DEFINITIONS_REQUIRED | 4 |
| STORAGE_UNIT_DEFINITION_REQUIRED | 5 |
| TOP_BOX_CATEGORY_OR_NET_REQUIRED | 1 |
| GENERIC_PERCENT_HEADER_ON_MEAN | 1 |
| CONDITIONAL_BASE_ASSOCIATION_REQUIRED | 2 |
| QUESTION_SPECIFIC_JAR_SEMANTICS_REQUIRED | 1 |
| SHARED_PREFERENCE_BASE_DEFINITION_REQUIRED | 1 |
| SOURCE_CATEGORY_AND_NET_MAPPING_REQUIRED | 3 |
| CATEGORY_INVENTORY_REQUIRES_REVIEW | 1 |
| MARKER_COMPARISON_DEFINITION_REQUIRED | 4 |
| MARKER_DESTINATION_ABSENCE_REVIEW | 2 |
| Total | 30 |

Four workbook inspection preservation diagnostics
remain separate from the canonical diagnostic count.

Additional outstanding requirements:

- Project, panel, product and population equivalence.
- Approved statistical scale and response definitions.
- Source-side malformed decimal identifier correction.
- Source reconciliation of 74 absent marker positions.
- Missing Purchase Intention category reporting decision.
- Fingerprint-bound mapping and replacement authorization.
- Actual workbook round-trip preservation.
- Independent completed-topline reporting acceptance.

## 8. Acceptance boundaries

TG-04 acceptance establishes supported structural
extraction and evidence integrity only.

It does not establish approved statistical mappings,
complete formula dependency analysis, significance
comparison equivalence, workbook round-trip preservation,
or authorization to populate any workbook.

Advanced formula protection was validated using synthetic
fixtures because the reference template contains no formulas.

Original research workbooks must remain outside version
control. No confidential research values are included here.

Existing BR-DP-001 and BR-DP-002 behavior must be preserved.
The generation skill remains inactive in the live application.

## 9. Acceptance decision

TG-04.1 through TG-04.11: Accepted within the supported
structural extraction scope.

Reporting readiness remains REVIEW_REQUIRED.

TG-05 may begin development using the accepted TG-03
source parser and TG-04 template parser interfaces.

All subsequent mappings must preserve original evidence,
explicit unresolved states and authorization boundaries.

This acceptance does not authorize production activation
or merging the incomplete BR-DP-003 feature into main.
