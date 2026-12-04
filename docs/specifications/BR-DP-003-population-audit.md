# BR-DP-003 - Population audit evidence (TG-06.9)

## Scope

Read-only audit manifests for fresh population previews and historical synthetic
partial-preview publications. No report approval, output publication, signing,
reservation, or file export is introduced. Trusted backend objects only.

## Evidence requirements

- Exactly one entry per canonical physical destination. Reject duplicate IDs,
  duplicate locations, unknown destinations, and inconsistent source references.
- Preserve the original destination snapshot, mapping status, resolved status,
  protection decisions through the plan digest, all candidate locators, selected
  canonical source and review evidence when approved, and exact proposed value.
- Distinguish preview (stored_observed false) from verified output. A blank
  stored token is not evidence of an observed blank unless stored_observed is true.
- Preserve all response omission and absent/ambiguous marker slot evidence.
- Bind input fingerprints, mapping and plan digests, approval batch identifiers
  and digests, grant digest and per-operation digests. Never serialize keys.
- Historical audit checks receipt fields, signed permit, execution signature,
  exact reviewed scope, ledger consumption, input hashes and exact restaged
  output bytes. The recorded reservation time is not a publication timestamp.
- All changed cells must agree with the verified staging records; unchanged
  cells retain original snapshot content under exact package preservation.
- Serialize deterministic typed JSON with schema/version and SHA-256 audit
  digest. This digest is not an independent signature or immutable log.
- No audit grants permission or establishes statistical reporting readiness.

## Boundaries

Publication verification requires trusted original receipt, intact original
inputs, historical verification keys and protected ledger. Verification uses
reservation time rather than current grant validity and cannot renew a grant.
This is a point-in-time file comparison, not a crash recovery or a durable
append-only event system. Restaging requires the accepted implementation and
reproducible ZIP encoding. Trusted local paths and access control remain required.
Audit manifests contain research values and identifiers; do not log them to
public consoles, commit them to Git or export without access controls.
Atomic workbook-plus-manifest publication, external authentication, approved
omission decisions, stale comparison review and production integration remain
outstanding. Microsoft Excel recalculation and application round-trip are not
established by this audit.
