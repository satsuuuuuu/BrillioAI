# BR-DP-003 - Reference Acceptance Specification

Version: 1.0
Checkpoint: TG-01.10
Date: 2026-12-03
Status: Reference-design baseline; executable acceptance pending

## Objective

Consolidate the BR-DP-003 statistical requirements,
approved reporting policies, implementation boundaries
and acceptance gates.

This specification establishes readiness to develop
the deterministic topline generation capability.

It does not establish production workbook acceptance.

## Reference Documentation

- [BR-DP-003-template.md](BR-DP-003-template.md)
- [BR-DP-003-panel-extraction.md](BR-DP-003-panel-extraction.md)
- [BR-DP-003-hedonics.md](BR-DP-003-hedonics.md)
- [BR-DP-003-just-right.md](BR-DP-003-just-right.md)
- [BR-DP-003-preference.md](BR-DP-003-preference.md)
- [BR-DP-003-overall-liking.md](BR-DP-003-overall-liking.md)
- [BR-DP-003-purchase-intention.md](BR-DP-003-purchase-intention.md)
- [BR-DP-003-bases-significance.md](BR-DP-003-bases-significance.md)
- [BR-DP-003-generalized.md](BR-DP-003-generalized.md)
- [BR-DP-003-reporting-policies.md](BR-DP-003-reporting-policies.md)

## Documentation Audit Evidence

Ten preceding specification documents were inventoried.

The automated identifier audit identified:

- 217 statistical rule identifiers.
- Zero duplicate statistical rule identifiers.
- Zero broken checked specification links.
- Six approved governing reporting policies.

The existing dependency integrity check passed.

The existing question identifier regression
test passed.

These checks establish documentation integrity
and the existing limited regression baseline.

They do not establish executable compliance with
every statistical requirement.

## Reconciled Design Decisions

RD-001: BR-DP-003 is a capability of the existing
Brillio AI Companion application.

Do not establish an independent application,
model, database or deployment.

RD-002: Preserve the existing public
execute_topline_reconciliation interface.

Existing BR-DP-002 behavior must remain supported.

RD-003: Reuse existing functions only after
review and compatibility testing.

Do not assume that an existing implementation
satisfies the new statistical specifications.

RD-004: Use VALIDATE_ONLY as the initial
implementation default.

Generation must require an explicit mode selection.

RD-005: Use explicitly exported statistical
values as the primary source.

Missing exported values require review unless
a separately documented, approved and tested
fallback calculation exists.

RD-006: Every required destination must resolve
to exactly one eligible canonical source record.

One source record may serve multiple compatible
and independently validated destinations.

RD-007: Remove or replace stale significance
markers only when their source significance
state has been established and the change is
explicitly authorized.

An absent source marker row alone does not
authorize removal.

RD-008: Enforce governing reporting policies
RA-001 through RA-006 across all mapping types.

RD-009: Retain unresolved project-specific
statistical decisions as review requirements.

General policy approval is not authorization
for individual mappings, omissions or writes.

RD-010: Require an independently approved
completed reference topline for full
end-to-end acceptance under TG-10.

Do not treat existing populated template values
as verified numerical ground truth.

## Implementation Boundary

The inspected application contains the existing
app/skills/topline_engine.py module.

The current module exposes
execute_topline_reconciliation.

The task execution layer references that interface
at two identified call sites.

The module contains existing normalization,
identity extraction, workbook parsing,
statistical lookup and reconciliation functions.

Function inventory inspection is not a complete
behavioral or security audit.

Develop BR-DP-003 through modular components
within the existing app/skills structure.

The proposed module package is:

app/skills/topline_generation/

Keep deterministic processing independent
of the chat interface.

Preserve the existing reconciliation module
during initial generation development.

Shared function extraction or refactoring
requires separate compatibility tests.

Do not use archived implementations as
the authoritative execution path.

## Generation Modes

VALIDATE_ONLY:

- Discover and validate sources and destinations.
- Generate a mapping and discrepancy report.
- Do not populate a workbook.

FILL_BLANKS:

- Populate eligible blank statistical destinations.
- Preserve existing values and protected cells.
- Report unresolved required destinations.
- Do not represent incomplete results as accepted.

REFRESH_VALUES:

- Construct a proposed replacement plan.
- Require explicit authorization.
- Populate only eligible authorized destinations.
- Preserve original input workbooks.

Draft output with unresolved mappings requires
a separately approved draft-output policy.

## Project-Specific Reference Exceptions

### Just Right

The numerical source analysis is complete.

The governing exception handling policy
RA-001 is approved.

The specific nonstandard response-scale mapping
remains subject to project-level authorization.

Do not treat a non-JAR midpoint as a genuine
Just Right response without an approved mapping
and reporting definition.

### Purchase Intention

The numerical source analysis is complete.

The governing exception handling policies
RA-002 and RA-003 are approved.

Intentional omission of response categories
or significance results remains subject to
project-level authorization.

Retain unmapped statistical records.

Preserve the approved template structure.

### Existing Destination Values

RA-004 establishes the authorization requirement.

No blanket numerical or significance replacement
authorization has been granted.

Validate the relevant input fingerprints and
mapping plan before authorized population.

## Specification Interpretation

Earlier pending-reference statements describe
their respective analysis checkpoints.

The later statistical specifications establish
the consolidated extraction and mapping requirements.

The reconciled design decisions in this document
clarify the previously identified ambiguities.

The approved reporting policies govern exception
handling and authorization.

Any newly identified contradiction requires
explicit reconciliation before implementation.

## Panel Parser Acceptance Criteria

PA-001: Read supported XLSX workbooks without
modifying original inputs.

PA-002: Discover statistical tables through
Contents and validated structural identifiers.

PA-003: Resolve table boundaries correctly.

PA-004: Preserve complete question identifiers,
including decimal subcodes and supported
P-prefixed preference identifiers.

PA-005: Resolve panel, product and complete
banner identities without silent assumptions.

PA-006: Extract applicable respondent bases
and their eligibility conditions.

PA-007: Extract exported frequencies and
percentages independently.

PA-008: Extract explicitly labeled Mean,
Standard deviation and Standard error records
without substituting one metric for another.

PA-009: Extract significance markers,
comparison identities and confidence legends.

PA-010: Distinguish legitimate zero, missing,
suppressed and unavailable values.

PA-011: Detect conflicting source records
and deduplicate equivalent observations
while retaining source provenance.

PA-012: Preserve source workbook identifiers,
worksheet names and cell coordinates.

PA-013: Support reordered product columns
and validated variable table layouts.

PA-014: Return structured errors for malformed,
ambiguous and unsupported inputs.

PA-015: Pass applicable synthetic fixture tests
and existing regression tests.

PA-016: Verify original input fingerprints
remain unchanged after processing.

## Implementation Test Strategy

Use synthetic fixtures in version-controlled tests.

Cover successful extraction and negative cases.

Do not rely solely on the supplied reference layout.

Include different panel counts, reordered products,
decimal subcodes and P-prefixed identifiers.

Test conditional and shared respondent bases.

Test frequency and percentage unit distinctions.

Test missing, suppressed and zero values.

Test repeated comparison identifiers and
significance notation.

Test inconsistent cross-worksheet records.

Test absence of unauthorized statistical synthesis.

Test original workbook integrity.

Expand BR-DP-002 regression coverage before
refactoring existing shared functionality.

## Reference-Design Acceptance Boundary

The following requirements are established:

- Reference statistical mapping specifications.
- Shared statistical validation requirements.
- Approved governing reporting policies.
- Consolidated processing architecture.
- Canonical processing contracts.
- Proposed generation modes.
- Implementation acceptance criteria.
- Existing reconciliation compatibility boundary.

The reference-design checkpoint may be closed
without authorizing unresolved project-specific
reporting decisions.

Affected workbook results must remain
REVIEW_REQUIRED until those decisions are resolved.

## Deferred Acceptance Gates

Before full TG-10 end-to-end acceptance:

- Resolve applicable project-specific scale mappings.
- Resolve intentional category omissions.
- Resolve significance reporting destinations.
- Obtain applicable replacement authorization.
- Establish an independently approved completed topline.
- Verify generated values against approved references.
- Validate workbook structure and formatting.
- Validate application integration and access controls.
- Confirm comprehensive regression test results.

## Next Development Stage

TG-02: Processing instructions.

Translate the accepted requirements into a concise
skill procedure, trigger definitions, input contracts,
generation modes, review behavior and output requirements.

TG-03 begins executable panel parser development
after TG-02 acceptance.

## Data Protection

Commit generalized requirements and synthetic
fixtures only.

Keep actual client workbooks, statistical values,
approval evidence and project-specific audit
records within authorized local storage.

Do not commit credentials or respondent data.
