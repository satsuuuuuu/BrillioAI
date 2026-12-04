# BR-DP-003 - TG-06.8 Output isolation and transactional handling

Status: development-only synthetic partial-preview publication. Not a reporting
approval, production write permit, or API. No live application routes added.

## Publication contract

- The existing statistical approvals and execution grant remain necessary.
- A separate HMAC-SHA256 publication permit binds the grant, actor, job, exact
  plan digest, canonical output path, expected staged byte digest, and validity
  window. Its signing domain explicitly denotes a synthetic partial preview.
  The trusted publication key must differ from both reviewer and issuer keys.
- The backend supplies all keys, actor context, local root, clock and ledger.
  Never accept these from a user request or model-generated output.
- Rebuild the plan using the accepted verification layer; require complete
  equality with the reviewed preview. Stage internally from verified template
  bytes using the existing numerical or mixed staging primitive. Reject empty
  modification scopes. No caller-supplied staged bytes are trusted.
- Unresolved destinations and omitted categories are NOT approved by this
  permit. The receipt is explicitly not reporting-ready. Production approval
  of omissions, all required destinations, and unselected comparison effects
  remains a separate gate. Positive tests use synthetic fixtures only.

## Isolated output

Require a pre-existing, trusted local directory with no symlink or reparse
point ancestors, distinct from input/ledger directories and not containing
input or ledger files. Only a conservative ASCII basename ending in .xlsx is
accepted; no traversal, alternate streams, reserved Windows names, or case
aliases of existing entries. No directory creation or path override is allowed.
The signed path binds the canonical root and filename. The output root must be
access-controlled by the backend: protection from privileged rename, file
replacement, directory races, network mounts and filesystem rollback is outside
this primitive. Local NTFS/POSIX hard-link support must be verified at deployment.

## Commit point and recovery

1. Revalidate permit, plan, original fingerprints, and exact staged digest.
2. Create a unique same-directory temporary file, write, flush, fsync, and
   verify the complete bytes. No final filename is visible yet.
3. Reverify statistical approval and reserve the grant/job atomically in the
   existing replay ledger. A reservation is never rolled back after failure.
4. Recheck input fingerprints, root identity, output collision, temporary bytes,
   and all approval/permit deadlines immediately before publication.
5. Publish by `os.link(temp, target)`. This is the no-overwrite commit point;
   no rename/replace fallback is allowed. An existing target is never removed.
6. Remove the temporary name. If cleanup fails after publication, the receipt
   reports cleanup pending; the fully verified published workbook remains.

Normal exceptions before publication remove the temporary artifact if cleanup
is possible. A process crash or cleanup failure can leave a temporary artifact;
protected startup recovery and operator reconciliation are required later.
The SQLite reservation and filesystem publication are NOT a distributed atomic
transaction. Crash durability of the directory entry and recovery after a lost
receipt are not established; never claim exactly-once delivery. An input or
approval may change after the final check if trusted backend isolation fails.
Production deployment must enforce directory permissions, stable input snapshots,
credential revocation, ledger durability and controlled job ownership.

## Acceptance

Synthetic numerical and mixed preview publication; immutable originals; exact
output bytes; rejection of invalid, expired, mismatched and tampered permits;
path and collision protection; no-grant rejection; concurrent single-use
reservation; cleanup on simulated failures before and after reservation;
reference input independent XML and fingerprint verification without publication.
No new dependencies or production activation.
