"""Read-only numerical unit compatibility and exact Decimal previews.

Input catalogs must be accepted, trusted in-process evidence. Claims are not
approval, and a preview is never a population payload or a verified match.
"""
from __future__ import annotations
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from enum import StrEnum
import re
from .contracts import Metric, NumericValue, RespondentBase, SourceStatisticalRecord, Unit, ValidationState, ValueState
from .destination_contracts import CellState, DestinationCatalog, DestinationRecord, ValueKind
from .mapping_contracts import SourceKind, SourceReference
from .source_index import SourceIndex

class FormatKind(StrEnum):
    NUMBER = 'NUMBER'
    PERCENT = 'PERCENT'
    UNSUPPORTED = 'UNSUPPORTED'


def classify_format(fmt: str | None) -> FormatKind:
    # Deliberately limited grammar: no dates, scaling commas, conditions,
    # quoted/escaped percents, scientific or multi-section custom formats.
    if fmt == 'General': return FormatKind.NUMBER
    if not isinstance(fmt,str): return FormatKind.UNSUPPORTED
    if re.fullmatch(r'(?:0|#,##0)(?:\.0+)?%?',fmt):
        return FormatKind.PERCENT if fmt.endswith('%') else FormatKind.NUMBER
    return FormatKind.UNSUPPORTED


ALLOWED = {Metric.BASE:(Unit.COUNT,Unit.WEIGHTED_COUNT),
           Metric.FREQUENCY:(Unit.COUNT,Unit.WEIGHTED_COUNT),
           Metric.PERCENTAGE:(Unit.PERCENT,Unit.PROPORTION),
           Metric.MEAN:(Unit.SCALE_POINT,),Metric.STANDARD_DEVIATION:(Unit.SCALE_POINT,),
           Metric.STANDARD_ERROR:(Unit.SCALE_POINT,)}

@dataclass(frozen=True, slots=True)
class UnitClaim:
    template_sha256: str
    destination_id: str
    source: SourceReference
    source_unit: Unit
    destination_unit: Unit
    evidence_ids: tuple[str,...]

    def __post_init__(self):
        if (not isinstance(self.template_sha256,str) or not re.fullmatch('[0-9a-f]{64}',self.template_sha256)
            or not isinstance(self.destination_id,str) or not self.destination_id.strip()
            or not isinstance(self.source,SourceReference)
            or not isinstance(self.source_unit,Unit) or not isinstance(self.destination_unit,Unit)
            or Unit.UNKNOWN in (self.source_unit,self.destination_unit)
            or not isinstance(self.evidence_ids,tuple) or not self.evidence_ids
            or not all(isinstance(e,str) and e.strip() for e in self.evidence_ids)):
            raise ValueError('INVALID_UNIT_CLAIM')

    @property
    def key(self): return self.destination_id,self.source.key

@dataclass(frozen=True, slots=True)
class NumericalResolution:
    destination: DestinationRecord
    source: SourceReference
    original: NumericValue
    claim: UnitClaim | None
    format_kind: FormatKind
    preview: Decimal | None
    compatibility: ValidationState
    diagnostics: tuple[str,...]

    @property
    def status(self) -> ValidationState:
        return ValidationState.FAILED if self.compatibility is ValidationState.FAILED else ValidationState.REVIEW_REQUIRED

    @property
    def write_authorized(self) -> bool: return False


def _shift_exact(n: Decimal, places: int) -> Decimal:
    # Decimal.scaleb/multiplication can round under the ambient context.
    sign,digits,exponent=n.as_tuple()
    if not isinstance(exponent,int): raise ValueError('NONFINITE_DECIMAL')
    return Decimal((sign,digits,exponent+places))


def _valid(n: Decimal, unit: Unit, metric: Metric) -> bool:
    if not n.is_finite(): return False
    if unit is Unit.COUNT: return n>=0 and n==n.to_integral_value()
    if unit is Unit.WEIGHTED_COUNT: return n>=0
    if unit is Unit.PERCENT: return 0<=n<=100
    if unit is Unit.PROPORTION: return 0<=n<=1
    if metric in (Metric.STANDARD_DEVIATION,Metric.STANDARD_ERROR): return n>=0
    return unit is Unit.SCALE_POINT


def _precision_flags(n: Decimal) -> tuple[str,...]:
    digits=n.as_tuple().digits
    significant=len(digits)
    while significant>1 and digits[significant-1]==0: significant-=1
    flags=[]
    if significant>15: flags.append('EXCEL_SIGNIFICANT_DIGIT_REVIEW')
    if n and not -307<=n.adjusted()<=307: flags.append('EXCEL_MAGNITUDE_REVIEW')
    return tuple(flags)


def _assess(destination: DestinationRecord, ref: SourceReference, original: NumericValue,
            metric: Metric, claim: UnitClaim | None) -> NumericalResolution:
    fmt=classify_format(destination.cell.number_format)
    def result(state, codes, preview=None):
        return NumericalResolution(destination,ref,original,claim,fmt,preview,state,tuple(codes))
    failed,review,passed=ValidationState.FAILED,ValidationState.REVIEW_REQUIRED,ValidationState.PASS
    if destination.value_kind is not ValueKind.NUMERIC or destination.metric is not metric:
        return result(failed,('NUMERICAL_METRIC_OR_KIND_CONFLICT',))
    if claim is not None and (claim.template_sha256!=destination.workbook_sha256 or claim.destination_id!=destination.destination_id or claim.source!=ref):
        return result(failed,('UNIT_CLAIM_BINDING_CONFLICT',))
    if original.state is not ValueState.PRESENT:
        return result(review,('SOURCE_VALUE_'+original.state.value,))
    n=original.normalized
    # Require the exact source token, not a float reconstruction.
    try:
        if not isinstance(original.raw,(str,int,Decimal)) or isinstance(original.raw,bool) or n is None or Decimal(original.raw)!=n:
            return result(failed,('SOURCE_TOKEN_CONFLICT',))
    except (InvalidOperation,ValueError):
        return result(failed,('SOURCE_TOKEN_CONFLICT',))
    if original.unit is not Unit.UNKNOWN and (original.unit not in ALLOWED[metric] or not _valid(n,original.unit,metric)):
        return result(failed,('SOURCE_UNIT_OR_RANGE_CONFLICT',))
    if destination.cell.state not in (CellState.NUMBER,CellState.BLANK):
        return result(review,('DESTINATION_NOT_NUMERIC_OR_BLANK',))
    if claim is None:
        codes=['UNIT_CLAIM_REQUIRED']
        if original.unit is Unit.UNKNOWN: codes.append('SOURCE_UNIT_REQUIRED')
        if destination.unit is Unit.UNKNOWN: codes.append('DESTINATION_UNIT_REQUIRED')
        if fmt is FormatKind.UNSUPPORTED: codes.append('DESTINATION_FORMAT_REVIEW')
        return result(review,codes)
    src,dst=claim.source_unit,claim.destination_unit
    if (src not in ALLOWED[metric] or dst not in ALLOWED[metric]
        or original.unit not in (Unit.UNKNOWN,src) or destination.unit not in (Unit.UNKNOWN,dst)
        or not _valid(n,src,metric)):
        return result(failed,('UNIT_OR_RANGE_CONFLICT',))
    if fmt is FormatKind.UNSUPPORTED: return result(review,('DESTINATION_FORMAT_REVIEW',))
    if fmt is FormatKind.PERCENT and dst is not Unit.PROPORTION:
        return result(failed,('PERCENT_FORMAT_STORAGE_CONFLICT',))
    if src is dst: preview=n
    elif (src,dst)==(Unit.PERCENT,Unit.PROPORTION): preview=_shift_exact(n,-2)
    elif (src,dst)==(Unit.PROPORTION,Unit.PERCENT): preview=_shift_exact(n,2)
    else: return result(failed,('UNSUPPORTED_UNIT_CONVERSION',))
    if not _valid(preview,dst,metric): return result(failed,('DESTINATION_RANGE_CONFLICT',))
    codes=['UNIT_CLAIM_APPROVAL_REQUIRED',*_precision_flags(preview)]
    return result(review if len(codes)>1 else passed,codes,preview)


def assess_numerical_units(catalog: DestinationCatalog,index: SourceIndex,
        pairs: tuple[tuple[str,SourceReference],...],claims: tuple[UnitClaim,...]=()) -> tuple[NumericalResolution,...]:
    """Resolve exact membership and assess each supplied candidate independently.

    No candidate selection, scope equivalence, metadata authentication, Excel
    round-trip guarantee or write authorization is performed here.
    """
    dests={d.destination_id:d for d in catalog.records}
    supplied={}
    for c in claims:
        if not isinstance(c,UnitClaim) or c.template_sha256!=catalog.workbook_sha256 or c.key in supplied:
            raise ValueError('FOREIGN_OR_DUPLICATE_UNIT_CLAIM')
        supplied[c.key]=c
    seen=set();out=[]
    for did,ref in pairs:
        d=dests.get(did)
        if d is None: raise ValueError('UNKNOWN_DESTINATION')
        e=index.resolve(ref); key=(did,ref.key)
        if key in seen: raise ValueError('DUPLICATE_NUMERICAL_CANDIDATE')
        seen.add(key)
        if not isinstance(e.record,(RespondentBase,SourceStatisticalRecord)) or ref.kind not in (SourceKind.BASE,SourceKind.STATISTIC):
            raise ValueError('NUMERICAL_SOURCE_REQUIRED')
        out.append(_assess(d,ref,e.record.value,e.metric,supplied.get(key)))
    if not supplied.keys()<=seen: raise ValueError('UNUSED_UNIT_CLAIM')
    return tuple(out)
