# BR-DP-003 - Execution authorization scope

TG-06.3; accepted statistical-equivalence baseline fe905af. This specification
extends the population and equivalence-approval specifications without relaxing
any existing reporting or preservation gate. It establishes signed scope
verification and a single-use reservation, not final workbook execution rights.

## Trusted caller boundary

`prepare_execution_scope` recomputes an exact proposed scope from the accepted
mapping execution, original inputs, signed review batches and requested mode.
`assess_execution_authorization` independently re-verifies all review batches,
source memberships, policy classifications and scope bindings. It never accepts
an externally constructed EquivalenceResolution as proof. Without an execution
grant, the result is NO_GRANT, even when review batches resolve statistics.
VALIDATE_ONLY remains the default and rejects any grant or reservation.

HMAC-SHA256 uses a separate domain from statistical review and a separate
backend-controlled issuer key (at least 32 bytes). The verifier rejects issuer
keys equal to any configured reviewer key. The backend must authenticate the
request actor, check issuer roles and supply trusted clock, actor identity,
job ID, output-intent ID and keys. No request may override these trust inputs.
No signing endpoint, account authorization, key provisioning or role service
is included. The trusted issuance system must enforce current actor eligibility,
revocation, review roles and issuer separation. HMAC is shared-secret
attestation, not nonrepudiation or an independently verified scientific review.

## Signed scope contract

A grant binds issuer, actor, job, output intent, grant ID and validity interval
(maximum 900 seconds, exclusive expiration). It binds original template and
sorted panel fingerprints, original mapping decision digest, resolved catalog
and approval evidence digest, omission and absent-slot evidence, mode and a
sorted unique set of destination operations. Each operation binds the exact
source reference, signed review evidence, original cell snapshot, proposed
Decimal/unit claim or original marker/comparison evidence, and whether existing
content would be replaced. Caller-provided numeric or marker values cannot
substitute for canonical candidate evidence.

Only approved physical destinations with conditional fill or explicitly signed
replacement scope are eligible. FILL_BLANKS rejects occupied destinations,
including zero. REFRESH_VALUES requires the exact replacement flag in each
occupied-cell binding. No formula or structurally blocked destination is
permitted. Marker scope conservatively requires the receiving numerical
statistic and every comparison peer in the same signed scope. The later marker
writer must verify the final actual numerical contents; marker deletion or
insertion into absent slots is not supported. A partial scope is not a permission
to publish a partial topline. Omission evidence is bound but not approved here.

Original workbook hashes are checked by the underlying policy/approval resolvers
and again before final scope verification. Grant and review expiration are
checked before reservation and inside the ledger transaction. Any scope mismatch
or invalid review rejects the whole grant. A verified scope still requires final
plan digest, actual output identity, explicit approved omission decisions,
formatting preservation, precision verification and reporting acceptance before
any workbook write. All results have write_authorized=False and REVIEW_REQUIRED.

## Replay ledger

The trusted backend provisions one SQLite ledger at a protected local path using
ReplayLedger.initialize; existing paths cannot be overwritten. Every verified
grant requires an existing ledger. Preview verification does not consume the
grant. An explicit reservation uses BEGIN IMMEDIATE and a unique grant ID plus
unique job ID in one transaction. Successful reservation burns both IDs even if
later processing fails. The ledger is reopened without creating a missing file;
missing, corrupted, locked or incompatible storage fails closed. Concurrent
reservations of the same grant/job produce at most one successful reservation
under the same intact ledger. A replacement grant requires a fresh job ID.

Do not deploy this local ledger independently on multiple workers with separate
files. A production backend must control its path and permissions, protect its
journal, ensure durable storage and prevent deletion, rollback or restoration
of stale backups. SQLite does not provide tamper resistance against a privileged
filesystem actor. No ledger is created in the project repository or in reference
validation. No real grant or credentials are issued in tests. Reservation is
exercised with temporary synthetic ledgers only. Defer actual consumption to the
final execution boundary when TG-06.4 and later gates are implemented.

## Acceptance boundary

TG-W-002/003/004/005/006/008 receive partial technical coverage. TG-W-004 is not
fully accepted: a logical output-intent ID is not an actual output path or final
plan digest; omission approval and production authentication remain unresolved.
No output writer, draft publishing mode, application routing, new dependency or
production activation is introduced. Reference validation deliberately uses no
statistical approvals, no grant and no ledger, retaining the entire inventory.
