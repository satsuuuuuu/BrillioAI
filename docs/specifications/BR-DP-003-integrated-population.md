# BR-DP-003 - Integrated population and compact audit (TG-06.10)

## Scope

- `preview_workbooks` executes mapping once per request and delegates to the accepted preview path.
- `preview_mapped` reuses trusted in-process mapping results. It does not bypass the existing policy, approval, authorization or fingerprint checks.
- The private synthetic publication wrapper invokes the original transaction and then independently audits the committed receipt. It never treats an audit error after commit as a rollback. `PublishedAuditError.receipt` is available for operator recovery. No atomic workbook-plus-manifest publication is implemented.
- No live routing, production activation, credential provisioning or approved omission resolution is introduced.

## Compact evidence

The existing typed JSON manifest remains unchanged. The compact v2 envelope is a deterministic gzip-compressed JSON array containing the schema identifier, original audit digest, root index and an interned list-node catalog. Scalar types, field order, Decimal strings, Unicode and reference occurrence order are preserved. Each list-valued child is represented by a one-element integer reference to a preceding node. Repeated canonical evidence shares a single node. All nodes must be reachable from the root, and forward/cyclic references are rejected. Expanded output is exactly the original canonical manifest bytes, including the original audit digest. No Python objects are deserialized from the compact data.

Compressed input, decompressed JSON, expanded bytes, node count and depth have explicit limits. Compression uses a zero timestamp and no filename. The compact format is intended for trusted internal evidence and is not a public untrusted upload parser. A matching externally trusted digest is needed to establish identity with known evidence; an embedded digest alone does not authenticate evidence. Confidential audit data remains subject to protected storage. No key material or signatures are added.

## Acceptance

- Existing regression suite passes, except documented platform skip.
- Complete plan and audit equality with accepted execution path.
- Exact reconstruction of the legacy manifest, including all candidate and omission evidence.
- At least 80 percent reference manifest size reduction.
- Report comparable single-mode processing durations; 50 percent time reduction is an optimization target, not permission to weaken any verification.
- No reference grants, writes, ledger creation or audit file export.
- Synthetic publication verifies receipt and compact audit; failures after commit are explicitly distinguished from pre-commit failures.

## Remaining limitations

Repeated security checks at boundaries remain intentionally intact. Resource scaling, sustained performance, Windows reparse coverage, production credentials and protected storage, crash recovery, authenticated reporting definitions, and final release readiness are outstanding. Compact audit encoding still temporarily materializes canonical expanded JSON to verify its digest; it is not a constant-memory serializer. The compact format is additive, not a migration of earlier audit records.
