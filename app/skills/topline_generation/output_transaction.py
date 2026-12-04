"""TG-06.8 private synthetic partial-preview publication; not a reporting API.

Trusted backend owns root, ledger, keys and clock. No user-controlled directory,
credential, or fabricated mapping execution may enter this boundary. Local
hard-link publication is fail-closed on filesystems without that capability.
"""
from __future__ import annotations
from dataclasses import dataclass
from hashlib import sha256
import hmac
import os
from pathlib import Path
import re
import stat
import tempfile

from .equivalence_resolution import _bytes, _sha, _text
from .execution_authorization import (AuthorizationState, ReplayLedger, _clock,
    assess_execution_authorization)
from .input_validation import DEFAULT_LIMITS, inspect_workbook, read_verified_snapshot
from .population_plan import PopulationPlan, build_population_plan
from .destination_contracts import ValueKind
from .numerical_population import _stage_numeric_preview
from .significance_population import _stage_mixed_preview


@dataclass(frozen=True, slots=True)
class PublicationPermit:
    issuer_id: str
    grant_id: str
    actor_id: str
    job_id: str
    plan_digest: str
    output_path: str
    staged_sha256: str
    issued_at: int
    expires_at: int
    signature: str

    def __post_init__(self):
        if (not all(_text(v) for v in (self.issuer_id,self.grant_id,self.actor_id,self.job_id,self.output_path))
                or not all(_sha(v) for v in (self.plan_digest,self.staged_sha256,self.signature))
                or type(self.issued_at) is not int or type(self.expires_at) is not int
                or not 0<=self.issued_at<self.expires_at or self.expires_at-self.issued_at>900):
            raise ValueError('PUBLICATION_PERMIT_INVALID')


def publication_message(permit: PublicationPermit) -> bytes:
    return _bytes(('BR-DP-003/synthetic-partial-preview-publication/v1',permit.issuer_id,
        permit.grant_id,permit.actor_id,permit.job_id,permit.plan_digest,permit.output_path,
        permit.staged_sha256,permit.issued_at,permit.expires_at))


@dataclass(frozen=True, slots=True)
class PublicationReceipt:
    path: Path
    plan_digest: str
    staged_sha256: str
    grant_id: str
    job_id: str
    modifications: int
    cleanup_pending: bool

    @property
    def reporting_ready(self): return False

    @property
    def write_authorized(self): return False


def _plain(path: Path):
    s=path.lstat()
    if stat.S_ISLNK(s.st_mode) or getattr(s,'st_file_attributes',0)&0x400:
        raise ValueError('OUTPUT_PATH_REPARSE_POINT')
    return s


def _root_identity(root: Path):
    if not isinstance(root,Path) or not root.is_absolute() or '..' in root.parts:
        raise ValueError('OUTPUT_ROOT_INVALID')
    # Require local absolute path, not UNC or device namespace on Windows.
    if os.name=='nt' and not re.fullmatch(r'[A-Za-z]:\\',root.anchor):
        raise ValueError('OUTPUT_ROOT_INVALID')
    for p in (*reversed(root.parents),root):
        if not stat.S_ISDIR(_plain(p).st_mode): raise ValueError('OUTPUT_ROOT_INVALID')
    if root.resolve(strict=True)!=root: raise ValueError('OUTPUT_ROOT_ALIAS')
    s=root.stat()
    return s.st_dev,s.st_ino


def _output_target(root: Path, filename: str, inputs: tuple[Path,...], ledger: ReplayLedger):
    identity=_root_identity(root)
    if (not isinstance(filename,str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{0,95}\.xlsx',filename)
            or filename[:-5].upper() in {'CON','PRN','AUX','NUL',*(f'COM{i}' for i in range(1,10)),*(f'LPT{i}' for i in range(1,10))}):
        raise ValueError('OUTPUT_FILENAME_INVALID')
    # The approved output directory may not contain input or ledger files, nor
    # be their immediate directories. No output parent is made.
    for path in (*inputs,ledger.path):
        p=path.resolve(strict=True)
        if p.is_relative_to(root) or root==p.parent:
            raise ValueError('OUTPUT_INPUT_ISOLATION_REQUIRED')
    target=root/filename
    if any(p.name.casefold()==filename.casefold() for p in root.iterdir()):
        raise FileExistsError('OUTPUT_ALREADY_EXISTS')
    return target,identity


def _path_binding(path: Path): return os.path.normcase(str(path))


def _permit(permit,plan,target,reviewer_keys,issuer_keys,publication_keys,now):
    if (not isinstance(plan,PopulationPlan) or plan.grant is None
            or plan.authorization_state is not AuthorizationState.VERIFIED_SCOPE):
        raise ValueError('PUBLICATION_VERIFIED_SCOPE_REQUIRED')
    g=plan.grant
    if not isinstance(permit,PublicationPermit):raise ValueError('PUBLICATION_PERMIT_REQUIRED')
    if (permit.grant_id,permit.actor_id,permit.job_id,permit.plan_digest,permit.output_path)!=(g.grant_id,g.actor_id,g.job_id,plan.digest,_path_binding(target)):
        raise ValueError('PUBLICATION_BINDING_CONFLICT')
    key=publication_keys.get(permit.issuer_id)
    if (not isinstance(key,bytes) or len(key)<32
            or any(isinstance(k,bytes) and hmac.compare_digest(k,key) for k in (*reviewer_keys.values(),*issuer_keys.values()))
            or not hmac.compare_digest(hmac.new(key,publication_message(permit),'sha256').hexdigest(),permit.signature)):
        raise ValueError('PUBLICATION_SIGNATURE_INVALID')
    clock=_clock(now)
    if not (permit.issued_at<=clock<permit.expires_at and g.issued_at<=clock<g.expires_at
            and all(b.issued_at<=clock<b.expires_at for b in plan.batches)):
        raise ValueError('PUBLICATION_NOT_CURRENT')


def _publish_synthetic_preview(template_item,panel_items,execution,plan,permit,*,output_root,filename,
        trusted_reviewer_keys,trusted_issuer_keys,trusted_publication_keys,actor_id,job_id,output_intent_id,
        ledger,now=None,limits=DEFAULT_LIMITS):
    """Publish a separately signed synthetic preview, not an approved topline.

    Commit point is a same-directory hard link. No replace/rename fallback.
    Grant/job reservation is consumed on downstream failure, not rolled back.
    Caller must provision a protected local directory and intact ledger.
    """
    if not isinstance(plan,PopulationPlan) or plan.grant is None:
        raise ValueError('PUBLICATION_VERIFIED_SCOPE_REQUIRED')
    if not isinstance(ledger,ReplayLedger):raise ValueError('PUBLICATION_LEDGER_REQUIRED')
    if not plan.proposed_change_count:raise ValueError('PUBLICATION_NO_CHANGES')
    inputs=tuple(i.path for i in (template_item,*panel_items))
    target,identity=_output_target(output_root,filename,inputs,ledger)
    _permit(permit,plan,target,trusted_reviewer_keys,trusted_issuer_keys,trusted_publication_keys,now)
    kwargs=dict(trusted_reviewer_keys=trusted_reviewer_keys,trusted_issuer_keys=trusted_issuer_keys,
        actor_id=actor_id,job_id=job_id,output_intent_id=output_intent_id,ledger=ledger,now=now,limits=limits)
    rebuilt=build_population_plan(template_item,panel_items,execution,plan.batches,plan.mode,plan.grant,**kwargs)
    if rebuilt!=plan:raise ValueError('PUBLICATION_PLAN_CHANGED')
    manifests=tuple(inspect_workbook(i,limits) for i in (template_item,*panel_items))
    if (manifests[0].sha256!=plan.template_sha256 or tuple(sorted(m.sha256 for m in manifests[1:]))!=plan.panel_sha256):
        raise ValueError('PUBLICATION_INPUT_CHANGED')
    source=read_verified_snapshot(template_item,manifests[0],limits)
    mixed=any(e.operation is not None and e.destination.value_kind is ValueKind.SIGNIFICANCE for e in plan.entries)
    stage=(_stage_mixed_preview if mixed else _stage_numeric_preview)(source,execution,plan,plan.digest)
    data=stage.staged_bytes
    if (stage.source_sha256!=plan.template_sha256 or stage.plan_digest!=plan.digest
            or stage.staged_sha256!=permit.staged_sha256 or sha256(data).hexdigest()!=permit.staged_sha256
            or len(data)>limits.max_file_bytes):raise ValueError('PUBLICATION_STAGE_CONFLICT')
    if _root_identity(output_root)!=identity:raise ValueError('OUTPUT_ROOT_CHANGED')
    fd,temp_name=tempfile.mkstemp(prefix='.brdp-preview-',suffix='.tmp',dir=output_root)
    temp=Path(temp_name);published=False;cleanup_pending=False
    try:
        with os.fdopen(fd,'wb') as stream:
            stream.write(data);stream.flush();os.fsync(stream.fileno())
        if temp.read_bytes()!=data:raise ValueError('PUBLICATION_TEMP_VERIFICATION_FAILED')
        _permit(permit,plan,target,trusted_reviewer_keys,trusted_issuer_keys,trusted_publication_keys,now)
        auth=assess_execution_authorization(template_item,panel_items,execution,plan.batches,plan.mode,plan.grant,reserve=True,**kwargs)
        if auth.state is not AuthorizationState.RESERVED_SCOPE:raise ValueError('PUBLICATION_RESERVATION_REQUIRED')
        for i,m in zip((template_item,*panel_items),manifests):read_verified_snapshot(i,m,limits)
        if _output_target(output_root,filename,inputs,ledger)!=(target,identity):raise ValueError('OUTPUT_ROOT_CHANGED')
        if temp.read_bytes()!=data:raise ValueError('PUBLICATION_TEMP_VERIFICATION_FAILED')
        _permit(permit,plan,target,trusted_reviewer_keys,trusted_issuer_keys,trusted_publication_keys,now)
        # Atomic no-overwrite link; same-directory temporary file, no fallback.
        os.link(temp,target)
        published=True
    finally:
        try:temp.unlink(missing_ok=True)
        except OSError:
            if not published:raise
            cleanup_pending=True
    return PublicationReceipt(target,plan.digest,permit.staged_sha256,plan.grant.grant_id,
        plan.grant.job_id,plan.proposed_change_count,cleanup_pending)
