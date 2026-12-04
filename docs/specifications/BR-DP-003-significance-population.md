# BR-DP-003 - Significance population (TG-06.7)

## Scope

Private, synthetic, in-memory mixed numerical and significance staging only.
No production execution, file publication, approval issuance or grant reservation.
The trusted verified preview is an upstream contract; its digest is not a signature.
The numerical-only staging entry point still rejects mixed scopes.

## Required behavior

1. Reuse numerical preview validation without relaxing its existing checks.
2. Require a physical, explicit blank or present significance destination, a
   PRESENT source marker, an exact comparison claim and recognized confidence
   notation. Preserve raw case, punctuation and supported whitespace; never infer
   or translate marker letters or confidence symbols.
3. Require the receiving and all compared numerical source references and
   destination operations in the same verified scope. Independently verify every
   numerical proposal before returning a combined staged result.
4. A verified blank or absent source never supplies a deletion payload. Do not
   create cells, insert absent slots, or remove existing values or markers.
5. FILL_BLANKS may not replace occupied markers. REFRESH_VALUES must bind the
   original snapshot and replacement permission. Equal content is NO_CHANGE.
6. Support ordinary physical blank cells and simple inline strings. For an
   existing plain shared-string cell, reuse its index for a no-op; otherwise
   require one unique existing simple entry with the exact approved text. Never
   edit the shared-string table. Unsupported, rich-text or ambiguous storage and
   missing replacement entries fail closed. Only supported ASCII marker tokens
   (letters, +, ++, spaces, comma and semicolon separators) are staged.
7. Enforce formula-range, merged-cell, hidden-cell and worksheet protection;
   retain all unrelated worksheet bytes and package-part contents. Verify
   marker payloads and restore only those lexical spans for the independent
   numerical audit. Reopen with openpyxl to check actual cell values and styles.
8. Return immutable in-memory bytes and separate numerical and marker change
   records only after all checks pass. No-op scopes retain original bytes.

## Acceptance boundaries

- Existing shared-string replacement is restricted to exact entry reuse; adding
  or editing strings and advanced formatting remain future preservation work.
- The staging contract depends on trusted in-process objects. Final signed plan
  verification, authenticated actor context, reservation and isolated output
  publication must be enforced outside this primitive before production use.
- Unapproved omissions, stale unselected comparisons, Excel recalculation and
  full Excel application round-trip behavior are not resolved by staging.
- No real research approvals or grants are used by the reference validator.
- Synthetic tests verify positive operations; actual reference validation verifies
  no-grant rejection, package preservation and independent input evidence.
