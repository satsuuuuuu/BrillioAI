# BR-DP-003 - Controlled Numerical Cell Population (TG-06.5)

## Scope

A private in-memory staging primitive exercises numerical proposals from a
trusted, already verified TG-06.4 plan on synthetic XLSX fixtures. It returns
staged bytes and immutable cell observations; it never creates or writes a
file, consumes a grant, activates a skill or authorizes a production write.
Do not expose this function through an API. A plan digest is not a signature.
No final plan authorization, path approval, omission approval or production
preservation gate exists in this checkpoint.

## Preconditions

- Trusted in-process mapping execution and verified-scope preview only.
- Exact input SHA-256 and reviewed plan digest; complete destination coverage.
- Scope, candidate identity, snapshot, approval and numerical preview binding.
- Explicit numeric-only operations. A mixed significance scope is rejected,
  not partially executed. No changes to unscoped destinations.
- Blank fill or explicitly scoped existing-value replacement; no-op retains
  original bytes/tokens. Zero is a numerical value, not missing data.
- Known compatible storage unit, accepted numerical resolution, supported
  number format and finite Decimal with at most 15 significant digits and
  magnitude within the conservative TG-05.8 limits. Reject signed zero and
  unsupported precision rather than round. No arithmetic or rescaling in
  the writer: the verified numerical preview supplies the storage value.
- Refuse nonnumeric cells, formulas, merged/protected/hidden destinations,
  mismatched styles, missing physical cells and unsupported XML syntax.

## Staging and verification

Use the accepted bounded XLSX archive validator. Resolve sheet relationships,
patch only the existing numeric cell value element in its worksheet XML,
retain all other worksheet bytes, and copy all other ZIP part contents.
Do not run openpyxl save on a production workbook. Openpyxl is used as an
independent in-memory reader before and after staging; the XML audit verifies
exact Decimal tokens, expected cell attributes, unchanged unrelated worksheet
structure and identical contents of untouched package parts. No output bytes
are returned if any operation or post-stage audit fails. An all-no-op scope
returns the original bytes. ZIP compression and container metadata are not
promised byte-identical when a value changes.

## Acceptance and limitations

Synthetic signed fixture approvals exercise blank fill, replacement, exact
no-op, zero, percentage and proportion storage, tampering and failure paths.
The original research reference workbooks exercise no-grant rejection only.
No reference approvals or actual write permissions are issued. Formula
protection is exercised on isolated XML fixtures; full formula/cache,
formatting, workbook feature and Excel application acceptance are pending.
Python reader and XML round-trip equality is not proof of exact binary
representation or Microsoft Excel save/reopen behavior. Production writer
orchestration, authenticated final-plan and output binding, omission review,
marker handling, transactional file publication and audit remain pending.
