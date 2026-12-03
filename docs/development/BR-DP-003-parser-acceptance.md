# BR-DP-003 - Panel Parser Acceptance

Date: 2026-12-03
Milestone: TG-03
Implementation baseline: ede698e
Status: ACCEPTED FOR SUPPORTED EXTRACTION SCOPE
Reporting status: REVIEW_REQUIRED
Production activation: NOT AUTHORIZED

## 1. Purpose

Establish the accepted implementation baseline of the
deterministic QPSMR panel extraction engine.

This acceptance applies to source extraction and
canonical record construction, not final topline
generation or production reporting authorization.

## 2. Implementation evidence

- Implementation source integrity: 22/22 verified.
- Unit tests: 264/264 passed.
- Integration tests: 22/22 passed.
- Combined automated tests: 286/286 passed.
- Python environment: 3.12.10 on Windows.
- Dependency validation: no broken requirements.
- Extended reference executions: 5/5 passed.
- Individual panel executions: 15/15 passed.
- Original input fingerprints: verified.
- Canonical record repeatability: PASS.
- Source mismatches: zero detected.
- Excess tracked parser objects after release: zero.
- Acceptance validator exit code: 0.

## 3. Parser acceptance criteria

| ID | Requirement | Status |
|---|---|---|
| PA-001 | Read-only XLSX processing | PASS |
| PA-002 | Contents and structural discovery | PASS |
| PA-003 | Table boundaries | PASS |
| PA-004 | Complete question identifiers | PASS |
| PA-005 | Panel, product and banner identities | PASS |
| PA-006 | Bases and eligibility conditions | CONDITIONAL |
| PA-007 | Independent frequencies and percentages | PASS |
| PA-008 | Mean, SD and SE extraction | PASS |
| PA-009 | Significance and comparison definitions | CONDITIONAL |
| PA-010 | Numerical availability states | PASS |
| PA-011 | Deduplication and conflict detection | PASS within scope |
| PA-012 | Source provenance | PASS |
| PA-013 | Reordered columns and supported layouts | PASS |
| PA-014 | Structured error handling | PASS |
| PA-015 | Synthetic and regression testing | PASS |
| PA-016 | Input fingerprint protection | PASS |

Summary: 14 passed within supported scope,
2 conditional on project-specific metadata.

Conditional criteria are not waived.

## 4. Extended validation evidence

Per reference batch:

- Panels: 3.
- Canonical record occurrences: 132213.
- Numerical source checks: 85845.
- Marker source checks: 29632.
- Detected source mismatches: 0.

Across five repeated batches:

- Canonical record occurrences: 661065.
- Source verification checks: 577385.

These are repeated processing counts, not unique records.

## 5. Operational performance baseline

- Average batch parsing duration: 25.172 seconds.
- Peak process memory: 353.5 MiB.
- Initial process memory: 46.3 MiB.
- Final memory after release: 235.6 MiB.
- Released memory increase across runs: 79.1 MiB.
- Excess tracked parser objects: zero.

Memory retention remains observable.

The measurements do not establish the absence of
memory leaks, indefinite memory stability or
concurrent processing capacity.

No formal performance SLA has been established.

## 6. Supported operational scope

- Validated QPSMR XLSX panel exports.
- Supported table and banner layouts.
- Independent panel populations.
- Complete Q/P statistical identifiers.
- Conditional respondent base evidence.
- Explicit shared-population definitions.
- Exported frequencies, percentages and scores.
- Original significance evidence.
- Canonical consolidation with source provenance.
- Deterministic offline sequential execution.
- Read-only processing and fingerprint protection.

S/F numerical statistics and unsupported layouts
are outside the current numerical extraction scope.

## 7. Outstanding reporting requirements

- Respondent eligibility and weighting metadata.
- Scale and response category definitions.
- Cross-table semantic equivalence.
- Significance comparison target definitions.
- CF flag interpretation.
- Project-specific mapping authorization.
- Independent mathematical and statistical QA.
- Approved completed reference topline.

Extraction PASS must not override reporting
REVIEW_REQUIRED.

## 8. Deferred operational acceptance gates

TG-09 application integration must address:

- Long-running memory profiling.
- Concurrent job resource limits.
- Job cancellation and failure isolation.
- Catalog lifecycle management.
- Controlled worker isolation, if justified.
- Local-only execution and authorization.
- Existing skill routing regression protection.

TG-10 must establish:

- Project-specific reporting metadata.
- Independent reference topline verification.
- Authorized statistical mapping.
- Formatting and workbook preservation.
- End-to-end reporting acceptance.

## 9. Acceptance decision

The panel parser is accepted as the development
baseline for supported source extraction.

Proceed to TG-04 topline template parsing.

This decision does not authorize production use,
automatic workbook population, unresolved
significance transformation or final reporting.

Existing BR-DP-001 and BR-DP-002 behavior and
live application routing must remain protected.
