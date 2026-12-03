"""Classify supported table sections from inspected evidence; never assign write targets."""
from __future__ import annotations
from dataclasses import dataclass
from collections import defaultdict
from bisect import bisect_left, bisect_right
from hashlib import sha256
import re
import unicodedata

from .contracts import SourceLocation, ValidationState
from .destination_contracts import SectionKind, CellState
from .input_validation import InputRole
from .template_inspection import TemplateInspection, CellRange, _coordinate


def _norm(text: str) -> str:
    text = unicodedata.normalize('NFKC', text).casefold()
    text = re.sub(r'[-–—_/]+', ' ', text)
    return ' '.join(text.split())


ALIASES = {
    SectionKind.HEDONICS: ('hedonics', 'hedonics liking questions', 'hedonic scores', 'liking questions', 'summary table hedonics liking questions', 'hedonics summary table'),
    SectionKind.JUST_RIGHT: ('just right questions', 'just right', 'just right summary table', 'jar', 'jar summary', 'just about right', 'just about right summary'),
    SectionKind.PREFERENCE: ('preference', 'product preference', 'preference summary'),
    SectionKind.OVERALL_LIKING: ('overall liking', 'overall liking summary'),
    SectionKind.PURCHASE_INTENTION: ('purchase intention', 'purchase intent', 'pi', 'purchase intention summary'),
}
_ALIAS = {a:k for k, values in ALIASES.items() for a in values}
_TABLE = re.compile(r'table\s+([0-9]+)', re.I)
_PANEL = re.compile(r'panel\s+[0-9]+(?:\s*:.*)?', re.I)
_QUESTION = re.compile(r'[QP][0-9]+(?:\.[0-9]+)*\s*\.?\s+\S', re.I)
MAX_SECTIONS_PER_SHEET = 512
_FOOTER = _norm('90% lower case or +, 95% UPPER CASE or ++')
_HED = ({'top box','top box score'}, {'top 2 box','top 2 box score','top2 box','t2b'}, {'mean','mean score'})
_JAR = ({'much somewhat too strong (4 5)','too strong','much too strong somewhat too strong'}, {'just right (3)','just right','just about right'}, {'much somewhat too weak (1 2)','too weak','much too weak somewhat too weak'})
_PREF = ({'preferred'}, {'not preferred'})
_OL = ({'like extremely'}, {'like very much','like slightly'}, {'dislike extremely','dislike very much','dislike slightly'}, {'mean score','mean'}, {'standard deviation','sd'}, {'standard error','se'})
_PI = ({'i definitely would buy it','definitely would buy it'}, {'i probably would buy it','probably would buy it'}, {'i might or might not buy it','might or might not buy it'}, {'i probably would not buy it','probably would not buy it','i definitely would not buy it','definitely would not buy it'}, {'mean score','mean'}, {'standard deviation','sd'}, {'standard error','se'})


def _heading(text):
    # Only called for the row immediately preceding a table anchor, never arbitrary Q rows.
    label = re.sub(r'^[QP][0-9]+(?:\.[0-9]+)*\s*\.?\s+', '', text.strip(), flags=re.I)
    return _ALIAS.get(_norm(label), SectionKind.UNKNOWN)


@dataclass(frozen=True, slots=True)
class SectionEvidence:
    location: SourceLocation
    raw: str
    role: str


@dataclass(frozen=True, slots=True)
class SectionIssue:
    code: str
    worksheet: str | None = None
    coordinate: str | None = None


@dataclass(frozen=True, slots=True)
class TemplateSection:
    section_id: str
    worksheet: str
    kind: SectionKind
    status: ValidationState
    bounds: CellRange
    table_label: str | None
    table_location: SourceLocation | None
    heading: SectionEvidence | None
    evidence: tuple[SectionEvidence, ...]
    visibility: str
    issues: tuple[SectionIssue, ...]


@dataclass(frozen=True, slots=True)
class WorksheetSections:
    worksheet: str
    visibility: str
    name_hint: SectionKind
    sections: tuple[TemplateSection, ...]
    unassigned_occupied_rows: tuple[int, ...]
    issues: tuple[SectionIssue, ...]


@dataclass(frozen=True, slots=True)
class SectionCatalog:
    workbook_id: str
    status: ValidationState
    preservation_status: ValidationState
    worksheets: tuple[WorksheetSections, ...]
    issues: tuple[SectionIssue, ...]
    inspection: TemplateInspection

    @property
    def sections(self):
        return tuple(section for sheet in self.worksheets for section in sheet.sections)


def _identify_sheet(sheet):
    rows = defaultdict(list)
    occupied = defaultdict(list)
    for cell in sheet.cells.values():
        snap = cell.snapshot
        if snap.state is CellState.BLANK:
            continue
        r,c = _coordinate(snap.location.coordinate)
        occupied[r].append(c)
        if snap.state is CellState.TEXT and isinstance(snap.raw,str):
            rows[r].append((c, SectionEvidence(snap.location,snap.raw,'TEXT')))
    for values in rows.values(): values.sort(key=lambda p:p[0])
    active = sorted(occupied)
    anchors = []
    sheet_issues = []
    hint = _ALIAS.get(_norm(sheet.name),SectionKind.UNKNOWN)
    for r in active:
        matches = [(c,e) for c,e in rows[r] if _TABLE.fullmatch(e.raw.strip())]
        if matches:
            # Keep ambiguous rows as a single unresolved section instead of guessing.
            anchors.append((r,matches))
    if len(anchors)>MAX_SECTIONS_PER_SHEET:
        return WorksheetSections(sheet.name,sheet.visibility,hint,(),tuple(active),(SectionIssue('SECTION_COMPLEXITY_LIMIT',sheet.name),))
    starts = []
    for r,matches in anchors:
        c,e = matches[0]
        # The heading must be immediately before the anchor, allowing blank separator rows.
        idx = bisect_left(active,r)
        previous = active[idx-1] if idx else 0
        headings = [x for col,x in rows[previous] if col==c and _heading(x.raw) is not SectionKind.UNKNOWN]
        heading = headings[0] if len(headings)==1 else None
        starts.append((previous if heading else r,r,matches,heading))
    sections=[]; assigned=set()
    for i,(start,r,matches,heading) in enumerate(starts):
        col,anchor = matches[0]
        upper = starts[i+1][0]-1 if i+1<len(starts) else active[-1]
        issues=[]
        def issue(code,coord=None): issues.append(SectionIssue(code,sheet.name,coord))
        if len(matches)!=1: issue('AMBIGUOUS_TABLE_ANCHOR',anchor.location.coordinate)
        if start>upper or r>upper:
            issue('OVERLAPPING_SECTION_BOUNDARIES',anchor.location.coordinate)
            upper=max(r,upper)
        footers=[(rr,e) for rr in active[bisect_right(active,r):bisect_right(active,upper)] for c,e in rows[rr] if c==col and _norm(e.raw)==_FOOTER]
        end=footers[0][0] if footers else upper
        if len(footers)>1: issue('MULTIPLE_SECTION_FOOTERS',anchor.location.coordinate)
        # Without a footer, last occupied row is a provisional boundary.
        if not footers: issue('SECTION_END_UNVERIFIED',anchor.location.coordinate)
        band=active[bisect_left(active,start):bisect_right(active,end)]
        usedcols=[c for rr in band for c in occupied[rr]]
        merges=[m for m in sheet.merges if m.min_row<=end and m.max_row>=start]
        for m in merges:
            if m.min_row<start or m.max_row>end: issue('MERGE_CROSSES_SECTION',anchor.location.coordinate)
            else: usedcols.extend((m.min_col,m.max_col))
        bounds=CellRange(start,min(usedcols),end,max(usedcols))
        assigned.update(band)
        evidence=[SectionEvidence(e.location,e.raw,'TABLE') for _,e in matches]
        if heading: evidence.append(SectionEvidence(heading.location,heading.raw,'HEADING'))
        else: issue('SECTION_HEADING_UNRESOLVED',anchor.location.coordinate)
        if footers:
            e=footers[0][1]; evidence.append(SectionEvidence(e.location,e.raw,'FOOTER'))
        # Headers must precede the first identifiable body response/question row.
        body_terms=set().union(*_PREF,*_OL,*_PI,{'top 2 box (net)','bottom 2 box (net)'})
        body=[rr for rr in band if rr>r and any(c==col and (_QUESTION.match(e.raw.strip()) or _norm(e.raw) in body_terms) for c,e in rows[rr])]
        evidence.extend(SectionEvidence(e.location,e.raw,'QUESTION_ROW') for rr in body for c,e in rows[rr] if c==col and _QUESTION.match(e.raw.strip()))
        first_body=min(body,default=end+1)
        headers=[(rr,c,e) for rr in band if r<=rr<first_body for c,e in rows[rr] if c>col]
        panels=[e for rr,c,e in headers if _PANEL.fullmatch(e.raw.strip())]
        if not panels: issue('PANEL_HEADER_MISSING',anchor.location.coordinate)
        evidence.extend(SectionEvidence(e.location,e.raw,'PANEL_HEADER') for e in panels)
        # Matrix headers must have all three metrics on one row; response distributions
        # require explicit row labels in the table's label column plus PRODUCT TRIED.
        signatures=[]
        def matrix(groups,kind):
            for rr in sorted({x[0] for x in headers}):
                hits=[e for hr,c,e in headers if hr==rr and _norm(e.raw) in set().union(*groups)]
                if all(any(_norm(e.raw) in group for e in hits) for group in groups):
                    if any(c==col and _QUESTION.match(e.raw.strip()) for br in body for c,e in rows[br]):
                        signatures.append(kind)
                        evidence.extend(SectionEvidence(e.location,e.raw,'METRIC_HEADER') for e in hits)
                    return
        matrix(_HED,SectionKind.HEDONICS); matrix(_JAR,SectionKind.JUST_RIGHT)
        product_tried=[e for rr,c,e in headers if _norm(e.raw) in ('product tried','total product tried')]
        labels=[e for rr in band if first_body<=rr<=end for c,e in rows[rr] if c==col]
        for groups,kind in ((_PREF,SectionKind.PREFERENCE),(_OL,SectionKind.OVERALL_LIKING),(_PI,SectionKind.PURCHASE_INTENTION)):
            if product_tried and all(any(_norm(e.raw) in g for e in labels) for g in groups):
                signatures.append(kind)
                evidence.extend(SectionEvidence(e.location,e.raw,'BANNER_HEADER') for e in product_tried)
                evidence.extend(SectionEvidence(e.location,e.raw,'RESPONSE_OR_STATISTIC_LABEL') for e in labels if _norm(e.raw) in set().union(*groups))
        kind=SectionKind.UNKNOWN
        if len(signatures)!=1:
            issue('CONFLICTING_SECTION_SIGNATURES' if signatures else 'SECTION_SIGNATURE_UNRESOLVED',anchor.location.coordinate)
        elif heading and _heading(heading.raw)!=signatures[0]:
            issue('HEADING_SIGNATURE_CONFLICT',heading.location.coordinate)
        else: kind=signatures[0]
        if sheet.visibility!='visible': issue('NONVISIBLE_WORKSHEET',anchor.location.coordinate)
        if any(sheet.cell_at(e.location.coordinate).snapshot.hidden is not False for e in evidence):
            issue('HIDDEN_OR_UNRESOLVED_SECTION_EVIDENCE',anchor.location.coordinate)
        if any(x.code=='AMBIGUOUS_TABLE_ANCHOR' for x in issues): kind=SectionKind.UNKNOWN
        sid=sha256(f'{sheet.workbook_id}\0{sheet.name}\0{anchor.location.coordinate}'.encode()).hexdigest()
        sections.append(TemplateSection(sid,sheet.name,kind,ValidationState.REVIEW_REQUIRED if issues else ValidationState.PASS,bounds,anchor.raw,anchor.location,heading,tuple(dict.fromkeys(evidence)),sheet.visibility,tuple(issues)))
    if not sections: sheet_issues.append(SectionIssue('NO_SUPPORTED_TABLE_ANCHOR',sheet.name))
    kinds={s.kind for s in sections if s.kind is not SectionKind.UNKNOWN}
    if hint is not SectionKind.UNKNOWN and kinds and hint not in kinds:
        sheet_issues.append(SectionIssue('WORKSHEET_NAME_CONTENT_CONFLICT',sheet.name))
    unassigned=tuple(r for r in active if r not in assigned)
    # Preamble is retained as unassigned evidence for project-identity extraction.
    # Unassigned content after the first identified section needs review.
    if starts and any(r>=starts[0][0] for r in unassigned):
        sheet_issues.append(SectionIssue('UNASSIGNED_SECTION_CONTENT',sheet.name))
    return WorksheetSections(sheet.name,sheet.visibility,hint,tuple(sections),unassigned,tuple(sheet_issues))


def identify_sections(inspection: TemplateInspection) -> SectionCatalog:
    """Use inspected immutable evidence; physical fingerprint recheck belongs to orchestration."""
    if (not isinstance(inspection,TemplateInspection) or inspection.manifest.role is not InputRole.TEMPLATE
            or not inspection.fingerprint_verified or inspection.status is not ValidationState.PASS):
        raise ValueError('Accepted fingerprint-verified template inspection required')
    if (tuple(s.name for s in inspection.sheets)!=inspection.manifest.sheet_names
            or any(s.workbook_id!=inspection.manifest.file_id for s in inspection.sheets)):
        raise ValueError('Inspection workbook identity mismatch')
    sheets=tuple(_identify_sheet(s) for s in inspection.sheets)
    issues=tuple(x for s in sheets for x in (*s.issues,*(issue for section in s.sections for issue in section.issues)))
    if not sheets: issues+=(SectionIssue('NO_WORKSHEETS'),)
    return SectionCatalog(inspection.manifest.file_id,ValidationState.REVIEW_REQUIRED if issues else ValidationState.PASS,inspection.preservation_status,sheets,issues,inspection)
