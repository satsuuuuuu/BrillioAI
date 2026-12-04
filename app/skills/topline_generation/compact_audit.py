"""Lossless compressed, interned canonical audit manifest. No approval or write authority.

References are local backward-only integer indexes into a canonical list DAG.
The expanded representation is exactly the existing typed JSON v1 envelope.
The digest is an integrity check, not an authentication mechanism.
"""
from __future__ import annotations
from dataclasses import fields, is_dataclass
from decimal import Decimal
from enum import Enum
from hashlib import sha256
import json
import gzip
from io import BytesIO
from .population_audit import PopulationAudit

SCHEMA='BR-DP-003/compact-population-audit/v2'
AUDIT_TAG='BR-DP-003/population-audit/v1'
MANIFEST_TAG='BR-DP-003/population-audit-manifest/v1'
MAX_BYTES=128*1024*1024
MAX_NODES=1_000_000
MAX_DEPTH=128

def _json(value):
    return json.dumps(value,ensure_ascii=False,separators=(',',':'),allow_nan=False).encode('utf-8')

class _Intern:
    def __init__(self):
        self.nodes=[];self.keys={};self.memo={}
    def node(self,values):
        # Tuple means a reference internally; scalars retain exact JSON types.
        key=tuple((type(v),v) for v in values)
        if key in self.keys:return (self.keys[key],)
        if len(self.nodes)>=MAX_NODES:raise ValueError('COMPACT_NODE_LIMIT')
        i=len(self.nodes);self.keys[key]=i
        self.nodes.append([list(v) if isinstance(v,tuple) else v for v in values])
        return (i,)
    def encode(self,x):
        if x is None or type(x) in (str,int,bool):return x
        found=self.memo.get(id(x))
        if found is not None and found[0] is x:return found[1]
        if isinstance(x,Enum):out=self.node(['enum',type(x).__name__,self.encode(x.value)])
        elif isinstance(x,Decimal):out=self.node(['decimal',str(x)])
        elif is_dataclass(x) and not isinstance(x,type):
            out=self.node(['record',type(x).__name__,self.node([self.node([f.name,self.encode(getattr(x,f.name))]) for f in fields(x)])])
        elif isinstance(x,tuple):out=self.node(['tuple',self.node([self.encode(v) for v in x])])
        else:raise ValueError('UNSUPPORTED_APPROVAL_EVIDENCE_TYPE')
        # Retain identity references for this one invocation only.
        self.memo[id(x)]=(x,out);return out


def _expand(nodes,root):
    if type(nodes) is not list or not nodes or len(nodes)>MAX_NODES or type(root) is not int or root!=len(nodes)-1:
        raise ValueError('COMPACT_GRAPH_INVALID')
    expanded=[];sizes=[];depths=[];edges=[]
    for i,node in enumerate(nodes):
        if type(node) is not list:raise ValueError('COMPACT_NODE_INVALID')
        out=[];size=2+max(0,len(node)-1);depth=1;refs=[]
        for v in node:
            if type(v) is list:
                if len(v)!=1 or type(v[0]) is not int or not 0<=v[0]<i:raise ValueError('COMPACT_REFERENCE_INVALID')
                j=v[0];out.append(expanded[j]);size+=sizes[j];depth=max(depth,1+depths[j]);refs.append(j)
            elif v is None or type(v) in (str,int,bool):out.append(v);size+=len(_json(v))
            else:raise ValueError('COMPACT_SCALAR_INVALID')
            if size>MAX_BYTES or depth>MAX_DEPTH:raise ValueError('COMPACT_EXPANSION_LIMIT')
        expanded.append(out);sizes.append(size);depths.append(depth);edges.append(refs)
    reachable=set();todo=[root]
    while todo:
        i=todo.pop()
        if i in reachable:continue
        reachable.add(i);todo.extend(edges[i])
    if len(reachable)!=len(nodes):raise ValueError('COMPACT_UNREACHABLE_NODE')
    audit=expanded[root]
    if len(audit)!=3 or audit[:2]!=['record','PopulationAudit'] or type(audit[2]) is not list:
        raise ValueError('COMPACT_AUDIT_INVALID')
    return audit


def _envelope(audit):
    # Serialize the large canonical audit only once. Preserve exact legacy JSON.
    body=_json(audit)
    digest=sha256(b'["tuple",['+_json(AUDIT_TAG)+b','+body+b']]').hexdigest()
    manifest=b'["tuple",['+_json(MANIFEST_TAG)+b','+_json(digest)+b','+body+b']]'
    if len(manifest)>MAX_BYTES:raise ValueError('COMPACT_EXPANSION_LIMIT')
    return digest,manifest


def _pack_graph(obj):
    raw=_json(obj)
    if len(raw)>MAX_BYTES:raise ValueError('COMPACT_INPUT_LIMIT')
    buffer=BytesIO()
    with gzip.GzipFile(fileobj=buffer,mode='wb',filename='',mtime=0,compresslevel=6) as stream:
        stream.write(raw)
    return buffer.getvalue()


def _unpack_graph(payload):
    if type(payload) is not bytes or len(payload)>MAX_BYTES:raise ValueError('COMPACT_INPUT_LIMIT')
    try:
        with gzip.GzipFile(fileobj=BytesIO(payload),mode='rb') as stream:
            raw=stream.read(MAX_BYTES+1)
        if len(raw)>MAX_BYTES:raise ValueError('COMPACT_INPUT_LIMIT')
        return json.loads(raw)
    except (OSError,EOFError,UnicodeError,RecursionError) as exc:raise ValueError('COMPACT_COMPRESSION_INVALID') from exc


def compact_audit_bytes(audit:PopulationAudit)->bytes:
    if not isinstance(audit,PopulationAudit):raise ValueError('AUDIT_REQUIRED')
    intern=_Intern();root=intern.encode(audit)[0]
    digest,_=_envelope(_expand(intern.nodes,root))
    data=_pack_graph([SCHEMA,digest,root,intern.nodes])
    if len(data)>MAX_BYTES:raise ValueError('COMPACT_INPUT_LIMIT')
    return data


def expand_audit_bytes(payload:bytes,*,expected_digest:str|None=None)->bytes:
    """Reconstruct canonical legacy bytes, not executable Python objects.

    Caller must supply a trusted digest to establish identity with prior evidence.
    The embedded digest alone cannot authenticate an attacker-controlled manifest.
    """
    if type(payload) is not bytes or len(payload)>MAX_BYTES:raise ValueError('COMPACT_INPUT_LIMIT')
    obj=_unpack_graph(payload)
    if type(obj) is not list or len(obj)!=4 or obj[0]!=SCHEMA:raise ValueError('COMPACT_SCHEMA_INVALID')
    _,claimed,root,nodes=obj
    if type(claimed) is not str or len(claimed)!=64 or any(c not in '0123456789abcdef' for c in claimed):raise ValueError('COMPACT_DIGEST_INVALID')
    digest,manifest=_envelope(_expand(nodes,root))
    if digest!=claimed or (expected_digest is not None and digest!=expected_digest):raise ValueError('COMPACT_DIGEST_CONFLICT')
    return manifest
