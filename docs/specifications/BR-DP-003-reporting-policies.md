# BR-DP-003 - Approved Reporting Policies

Version: 1.0
Checkpoint: TG-01.10
Approval date: 2026-12-03
Status: Governing reporting policies approved

## Objective

Establish approved reporting policies for the
BR-DP-003 Topline Generation capability.

These policies apply across all supported
statistical mapping types.

## RA-001 - Nonstandard Just Right Scales

Allow positional statistical grouping only
through an explicitly approved semantic mapping.

Preserve original response meanings.

Do not automatically interpret a scale midpoint
as a conventional Just Right response.

Validate response categories, scale orientation
and the approved grouping definition.

Report misleading destination headers.

Unapproved project-specific mappings must
remain REVIEW_REQUIRED.

## RA-002 - Missing Response Categories

Preserve the approved template structure.

Retain omitted source records in the audit output.

Require approval for intentional category omissions.

Do not silently combine an omitted category
with another response category.

Do not automatically insert or delete rows.

A missing required destination must remain
REVIEW_REQUIRED until appropriately resolved.

## RA-003 - Missing Significance Destinations

Retain unmapped significance markers in
the audit output.

Never invent or automatically insert
destination cells.

Preserve original comparison identities,
confidence notation and source coordinates.

Report missing significance destinations.

Require approval for intentional reporting
omissions or alternative representations.

## RA-004 - Existing Destination Values

Replace conflicting numerical values or
significance markers only after explicit
authorization.

Do not assume prefilled values are placeholders.

Preserve matching existing values.

Report discrepancies before population.

Authorization must be scoped to the approved
project, input fingerprints and mapping plan.

Invalidate authorization when the relevant
inputs or approved mapping plan change.

## RA-005 - Unresolved Statistical Mappings

Return REVIEW_REQUIRED rather than publishing
incomplete results as fully accepted.

Retain actionable review reasons and
applicable rule identifiers.

Do not invent missing source values,
respondent bases or significance results.

A technically successful workbook save
does not establish statistical acceptance.

## RA-006 - Original Workbook Protection

Always generate a separate output workbook.

Preserve original source workbooks and
destination templates.

Verify original input fingerprints remain
unchanged after processing.

Write only eligible and authorized
destination cells.

Validate generated artifacts before publication.

## Authorization Boundary

Approval of these governing policies does not
constitute unrestricted authorization to:

- Approve a project-specific semantic mapping.
- Omit a required response category.
- Omit a required significance result.
- Replace conflicting destination values.
- Modify workbook structure.
- Publish unresolved results as accepted.

Project-specific decisions must remain
explicit, scoped and auditable.

## Integration Requirements

Apply these policies across:

- Hedonics
- Just Right
- Preference
- Overall Liking
- Purchase Intention

Use the existing BR-DP-003 statistical
and generalized specifications.

Resolve conflicting requirements explicitly.

Enforce these policies through deterministic
validation and authorization controls.

The language model must not override
these controls.

## Acceptance Boundary

The governing reporting policies have
been approved by the user.

Project-specific reporting decisions remain
subject to the applicable approval requirements.

Executable enforcement and automated tests
remain pending implementation.
