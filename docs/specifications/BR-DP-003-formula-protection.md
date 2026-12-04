# BR-DP-003 - Existing content and formula protection

## Scope (TG-06.6)

The private TG-06.5 numerical staging primitive must invoke a formula-range
preflight and an independent exact-content audit. No production authorization,
publication, marker writer, recalculation or routing is introduced.

## Protection requirements

- Inventory every physical formula cell with its original type, attributes,
  expression and cache presence/token. Empty, absent and zero caches differ.
- Protect the physical formula cell and explicit shared, array or data-table
  ranges, including members with no formula child. Validate shared anchors and
  followers. Invalid or unsupported range/metadata blocks the targeted sheet.
- Conservatively block staging when workbook metadata or targeted-sheet
  extensions/cell metadata indicate potentially unsupported spill semantics.
- Reject all scoped operations (including no-ops) in protected formula ranges,
  merged ranges and protected sheets. Existing structural, style, snapshot,
  replacement and mode checks remain in force.
- Use independent Expat cell spans to verify the exact XML bytes outside
  intended cells, including comments and processing instructions. Only the
  supported numeric value payload change is permitted inside targeted cells.
- All untargeted ZIP part contents must remain identical; compare formula
  inventories across all sheets. The previous parsed-tree and independent
  reader checks remain in force. Return no staged bytes on audit failure.

## Acceptance boundary

These guards operate on trusted in-process objects, not external permissions.
No production publication is permitted. Retaining cached results does not
ensure they remain mathematically current when inputs change. No calculation
engine or Excel recalculation has been implemented. Formula references outside
explicit protected ranges are not a dependency graph. Unsupported modern Excel
spill/extension semantics and package preservation remain subject to TG-07.
Archive compression and ZIP metadata may differ; package-part content equality
is checked, not byte-for-byte ZIP container equality after a permitted change.
Reference validation is read-only; formula-bearing and tampering scenarios use
synthetic XML/workbooks. No actual research approvals or writes are exercised.
