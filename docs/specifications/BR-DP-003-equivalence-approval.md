# BR-DP-003 - Statistical equivalence and approval resolution

TG-06.2 supplements the accepted population and mapping specifications.
It implements a read-only verifier and resolver, not a signing service or
an execution authorization mechanism. No production reviewer credentials,
research approvals or write permits are included.

## 1. Trust boundary

The trusted application service must construct the mapping execution using
accepted parsers and verify original workbook fingerprints. This component
accepts only trusted in-process results; dataclass construction or a digest
alone is not an authenticity boundary. Do not deserialize externally supplied
MappingExecution, MappingCatalog or EquivalenceResolution objects as trusted.

The authority is a backend-controlled, project-scoped mapping of reviewer IDs
to HMAC-SHA256 verification keys. Keys must be high-entropy, unique per reviewer,
secret, at least 32 bytes, and provisioned outside the repository. The backend
must authenticate the reviewer, authorize their scope, store evidence and issue
signed batches only after actual review. No API, identity provider, key store,
key rotation, revocation ledger or signing workflow is implemented here.
The same symmetric key can sign and verify; the service must protect it.
Never expose the keyring or trusted clock as client request fields. An absent
keyring rejects every supplied approval; no default authority exists.

## 2. Approval format and review

`ReviewSelection` contains a destination ID, exact source reference, typed
selected-evidence digest, required MatchCheck attestations, and for numeric
records a PopulationAttestation. Each applicable dimension must be covered
exactly once with explicit evidence identifiers. `review_evidence_digest`
prepares a review binding but does not authenticate or approve it. Reviewers
must inspect the underlying source and template records, not just their IDs.
Evidence identifiers reference reviewed methodology, not self-proving facts.

The selected-evidence digest binds the mapping record, exact source, selected
candidate group, base observations, identity and context evidence, scale or JAR
claim where applicable, numerical resolution including exact original token
and storage unit claim, and attested population metadata. Marker selections
bind the exact receiving statistic, marker candidate, slot and comparison claim.
Typed JSON serialization is domain-versioned and preserves Decimal strings.
It does not use executable serialization, ambient hashes or inferred floats.

`ApprovalBatch` binds the exact template and sorted panel SHA-256 set, mapping
decision digest, reviewer, batch ID, issue and expiry timestamps and immutable
selections. The HMAC covers every field except the signature itself using
`approval_message`. Lifetime is at most 24 hours; expiration and duplicate
IDs/destinations are checked. One batch can approve multiple explicit
selections and reuse evidence IDs; it does not automatically propagate a
project-level statement to unreviewed cells. Rule expansion and review UI
remain separate work. Statistical attestations can be reverified while current;
there is no single-use write token here. Execution replay protection is TG-06.3.

## 3. Selection rules

- A source must be an exact original physical candidate, with one candidate
  in its selected population group. An alternative group is selectable only
  with signed evidence; equal values or counts do not choose the source.
- Conflicts are not overridden. Numeric candidates require explicit compatible
  unit claims, exact present Decimal previews and no outstanding numerical
  precision flags. Precision reduction is not implemented.
- Population attestations require exact denominator reference and an existing
  template context, known base kind, count unit, eligibility definition and
  weighting identity where applicable. Unknown extracted metadata can be
  supplied by the trusted signed reviewer; known contradictions are rejected.
  All selections using one exact base or template context must agree.
- Hedonics and JAR require consistent explicit scale/group hypotheses already
  present in the mapping result. Distribution/net definitions are attested
  through required dimension evidence. Authentication proves the attestation,
  not the scientific truth or independent verification of the evidence IDs.
- Present marker selections require a consistent existing comparison claim,
  exact approved numerical receiving statistic and every referenced numerical
  peer, compatible population metadata and existing physical template slot.
  No translation, missing-to-zero conversion, blank marker deletion or absent
  slot insertion is supported. The marker is never a payload at this stage.
- Unsupported or absent candidates, including questionless matrix bases,
  remain unresolved. This checkpoint does not generate those candidates or
  resolve cross-question population associations. Omission approvals and
  workbook preservation remain separate gates.

## 4. Result and acceptance boundary

`resolve_equivalence` revalidates the original population policy before and
after processing. No supplied approvals preserves the entire original catalog.
Invalid, stale, contradictory or duplicate approvals fail the whole call.
Successful exact selections become MATCHED in a separate MappingCatalog;
all other records and the original mapping remain unchanged. The result
retains signed batches and selected approval identities/digests, plus omission
counts; keep the original mapping execution for complete evidence. The result
and the mapping catalog always remain REVIEW_REQUIRED and write_authorized=False.
No output file, overwrite approval, protected-cell exception or execution
permit is produced. A later consumer must reverify the signed batches and
trusted authority, not trust a resolved dataclass or MATCHED status alone.

Reference workbooks are validated without issuing any approvals. Positive and
negative authentication and selection tests use synthetic data and a public
synthetic test key only. Full production approval provisioning, persistent
review workflow, real statistical definitions, remaining unsupported mappings,
output authorization and independent reporting acceptance remain outstanding.
