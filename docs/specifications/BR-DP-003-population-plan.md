# BR-DP-003 - Population planning and dry-run preview

TG-06.4; accepted baseline f470b54. Supplements TG-W-001 through
TG-W-014 and the statistical approval and execution-scope contracts.

## API and trust boundary

`build_population_plan` takes the original workbook inputs, trusted
in-process MappingExecution, statistical review batches, ProcessingMode,
and optionally a signed ExecutionGrant and backend-owned trust context.
It invokes TG-06.3 authorization verification with reserve=False. It
never accepts a previously constructed authorization assessment from an
untrusted caller. No user-supplied keys, clock, actor, or ledger paths are
trusted. No workbook, ledger reservation, output artifact or application
route is created by planning. The existing ledger may be read if a grant
is supplied. Default mode is VALIDATE_ONLY.

One immutable PlanEntry is retained for every physical destination. It
contains the original destination and CellSnapshot (including raw token,
Decimal, style and protection evidence), candidate references, original
and resolved mapping status, structural policy, approved selection if
present, exact proposed content if supported, signed operation binding if
in scope, and separate upstream and plan-specific diagnostics. A preview
value is not a write payload; it may be displayed even for a preserved or
inspection-only cell if the statistic has been approved. Unapproved
candidates never produce a proposed value. No arithmetic or rounding
is performed. Missing, suppressed and absent markers are not converted to
empty text or zero. The exact marker case is preserved.

| Action | Meaning |
|---|---|
| INSPECT_ONLY | No modification considered in validate-only mode |
| PRESERVE | Existing content retained by fill-blanks policy |
| BLOCKED | Structural protection or mapping conflict |
| UNRESOLVED | No authenticated statistical selection |
| SCOPE_REQUIRED | Approved value lacks a verified operation binding |
| NO_CHANGE | Scoped numeric value equals existing Decimal, or exact marker text equals existing text; retain original token |
| PROPOSED_FILL | Scoped candidate for an explicitly blank physical cell |
| PROPOSED_REPLACEMENT | Scoped candidate for explicitly permitted occupied content |

The last two actions are proposals only. Structural policy takes
precedence over statistical selection and scope. The plan retains all
response omissions and absent/ambiguous marker assessments in full; none
are approved or converted into physical destinations. Marker operations
require the corresponding numerical parent and comparison peers in scope
under TG-06.3. Later execution must verify final numeric values, including
no-change peers, before any marker transfer.

## Binding and lifecycle

The SHA-256 plan digest uses the existing typed canonical serializer,
domain-separated by BR-DP-003/population-plan/v1. It covers input and
mapping digests, mode, all entries in destination-ID order, full approval
batches, grant and operation bindings, exact Decimal/text values,
original snapshots, omissions, absent/ambiguous slots and diagnostics.
Execution durations, secrets and ledger paths are not included. The grant
binds the actor, job and logical output intent. A digest is not a signature
and does not independently authenticate a caller-created plan. The writer
must rederive and compare the plan using trusted inputs and final signed
plan authorization; never trust an externally constructed plan alone.

Original fingerprints, approval validity and unconsumed grant state are
rechecked before returning the preview. No replay reservation occurs.
The preview is not a lock, so concurrent reservations or subsequent input
changes can invalidate it; revalidation is mandatory before execution.
The plan does not bind a final output path yet. All plans report
REVIEW_REQUIRED and write_authorized=False, even with a verified grant.

## Outstanding gates

Final signed plan/output binding, approved omission decisions, preservation
and precision round-trip review, transactional output and cell-level audit
remain mandatory before actual output. The default is no output on
unresolved reporting requirements. The new skill remains inactive.
Production credential provisioning and ledger protection are separate
integration requirements. Do not persist or expose sensitive plan content
outside the authorized research context.

Reference validation exercises no-approval/no-grant behavior across three
modes and repeats the refresh plan for digest equality. Reference counts
are acceptance fixtures, not production limits. Synthetic tests exercise
positive approvals and scopes, no-op decisions, stale/tampered grants,
replay state, marker peers, protection and digest changes.
