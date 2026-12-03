"""Identify explicit section-bound Q/P variables without inferring reporting semantics."""
from __future__ import annotations

from collections import Counter
from bisect import bisect_left, bisect_right
from dataclasses import dataclass, replace
from hashlib import sha256
import re

from .contracts import SourceLocation, ValidationState
from .destination_contracts import CellState, SectionKind
from .identity_extraction import question_identifier
from .section_identification import SectionCatalog, identify_sections
from .template_inspection import _coordinate

_MATRIX = frozenset((SectionKind.HEDONICS, SectionKind.JUST_RIGHT))
_DISTRIBUTION = frozenset((SectionKind.PREFERENCE, SectionKind.OVERALL_LIKING,
                           SectionKind.PURCHASE_INTENTION))
_CODE = re.compile(r'[QP][0-9]+(?:\.[0-9]+)*', re.ASCII)
_PREFIX = re.compile(r'^([QP][0-9]+(?:\.[0-9]+)*)(?:\.(?=\s|$))?(?=\s|$)', re.I | re.ASCII)
_COMPOUND = re.compile(r'^(?:(?:[-/&+,;]|and\b|or\b|to\b)\s*)?[QPSF][0-9]+(?:\.[0-9]+)*(?:\b|\.)', re.I | re.ASCII)
_QUESTION_LIKE = re.compile(r'^[QP]\s*[0-9]', re.I | re.ASCII)
_FOOTER = '90% lower case or +, 95% upper case or ++'


def _norm(raw):
    return ' '.join(raw.split()).casefold()


def parse_question_label(raw: str) -> tuple[str, str] | None:
    """Reuse the source identifier parser, but accept only single Q/P codes and labels."""
    if not isinstance(raw, str):
        return None
    text = raw.strip()
    # The source parser accepts a trailing dot as a separator. A digit after
    # that separator is ambiguous with a spaced decimal subcode. Fail closed.
    if re.match(r"^[QP][0-9]+(?:\.[0-9]+)*\.\s+[0-9]", text, re.I | re.ASCII):
        return None
    code = question_identifier(text)
    prefix = _PREFIX.match(text)
    if not code or not _CODE.fullmatch(code) or not prefix or prefix[1].upper() != code:
        return None
    label = text[prefix.end():].strip()
    if not label or label.startswith(('.', ':', '-', '/', '&', '+', ',', ';')) or _COMPOUND.match(label):
        return None
    return code, label


@dataclass(frozen=True, slots=True)
class QuestionIssue:
    code: str
    section_id: str
    location: SourceLocation | None = None


@dataclass(frozen=True, slots=True)
class QuestionOccurrence:
    occurrence_id: str
    section_id: str
    section_kind: SectionKind
    location: SourceLocation
    raw_label: str | None
    question_id: str | None
    question_label: str | None
    status: ValidationState
    # Only the label row, not an inferred statistical or marker destination range.
    row: int


@dataclass(frozen=True, slots=True)
class ContextLabel:
    section_id: str
    location: SourceLocation
    raw: str


@dataclass(frozen=True, slots=True)
class SectionQuestions:
    section_id: str
    section_kind: SectionKind
    worksheet: str
    status: ValidationState
    questions: tuple[QuestionOccurrence, ...]
    context_labels: tuple[ContextLabel, ...]
    issues: tuple[QuestionIssue, ...]


@dataclass(frozen=True, slots=True)
class QuestionCatalog:
    workbook_id: str
    status: ValidationState
    preservation_status: ValidationState
    sections: tuple[SectionQuestions, ...]
    issues: tuple[QuestionIssue, ...]
    source: SectionCatalog

    @property
    def questions(self):
        return tuple(q for s in self.sections for q in s.questions)


def _identify_section(section, sheet, indexed_cells, row_numbers):
    issues = []
    questions = []
    contexts = []
    def issue(code, location=None):
        issues.append(QuestionIssue(code, section.section_id, location))
    if section.status is not ValidationState.PASS or section.table_location is None:
        issue('SECTION_NOT_ACCEPTED', section.table_location)
        return SectionQuestions(section.section_id, section.kind, section.worksheet,
                                ValidationState.REVIEW_REQUIRED, (), (), tuple(issues))
    anchor_row, label_col = _coordinate(section.table_location.coordinate)
    cells = indexed_cells[bisect_left(row_numbers, section.bounds.min_row):
                          bisect_right(row_numbers, section.bounds.max_row)]
    def add(cell):
        snap = cell.snapshot
        parsed = parse_question_label(snap.raw) if snap.state is CellState.TEXT else None
        before = len(issues)
        if not parsed:
            issue('QUESTION_IDENTIFIER_UNRESOLVED', snap.location)
        elif (section.kind is SectionKind.PREFERENCE and not parsed[0].startswith('P')) or (section.kind is not SectionKind.PREFERENCE and not parsed[0].startswith('Q')):
            issue('QUESTION_PREFIX_SECTION_CONFLICT', snap.location)
        if snap.hidden is not False or cell.merge_role == 'CHILD':
            issue('QUESTION_EVIDENCE_PROTECTED_OR_HIDDEN', snap.location)
        qid, label = parsed or (None, None)
        occurrence_id = sha256(f'{section.section_id}\0{snap.location.coordinate}'.encode()).hexdigest()
        questions.append(QuestionOccurrence(occurrence_id, section.section_id, section.kind,
                         snap.location, snap.raw if isinstance(snap.raw,str) else None,
                         qid, label, ValidationState.REVIEW_REQUIRED if len(issues)>before else ValidationState.PASS,
                         _coordinate(snap.location.coordinate)[0]))
    if section.kind in _MATRIX:
        for (r,c),cell in cells:
            if r <= anchor_row or not section.bounds.contains(r,c):
                continue
            snap=cell.snapshot
            if snap.state is CellState.BLANK:
                continue
            if c != label_col:
                if snap.state is CellState.TEXT and _QUESTION_LIKE.match(snap.raw.strip()):
                    issue('QUESTION_OUTSIDE_LABEL_COLUMN',snap.location)
                continue
            if snap.state is CellState.TEXT:
                normalized = _norm(snap.raw)
                if normalized == _FOOTER:
                    continue
                if normalized == 'all respondents' or normalized.startswith('total who '):
                    contexts.append(ContextLabel(section.section_id,snap.location,snap.raw))
                    if snap.hidden is not False or cell.merge_role == 'CHILD':
                        issue('CONTEXT_EVIDENCE_HIDDEN_OR_UNRESOLVED',snap.location)
                    continue
            # Do not discard a missing/invalid identifier merely because the earlier
            # section classifier did not recognize it as a question row.
            add(cell)
    elif section.kind in _DISTRIBUTION:
        if section.heading is None:
            issue('QUESTION_HEADING_MISSING', section.table_location)
        else:
            add(sheet.cell_at(section.heading.location.coordinate))
        for (r,c),cell in cells:
            if r <= anchor_row or not section.bounds.contains(r,c):
                continue
            snap=cell.snapshot
            if snap.state is CellState.TEXT and _QUESTION_LIKE.match(snap.raw.strip()):
                issue('UNEXPECTED_ADDITIONAL_QUESTION',snap.location)
    else:
        issue('UNSUPPORTED_QUESTION_SECTION',section.table_location)
    if not questions:
        issue('NO_QUESTION_OCCURRENCES',section.table_location)
    counts=Counter(q.question_id for q in questions if q.question_id is not None)
    for idx,q in enumerate(questions):
        if q.question_id is not None and counts[q.question_id]>1:
            issue('DUPLICATE_QUESTION_IN_SECTION',q.location)
            questions[idx]=replace(q,status=ValidationState.REVIEW_REQUIRED)
    return SectionQuestions(section.section_id,section.kind,section.worksheet,
                            ValidationState.REVIEW_REQUIRED if issues else ValidationState.PASS,
                            tuple(questions),tuple(contexts),tuple(issues))


def identify_questions(catalog: SectionCatalog) -> QuestionCatalog:
    """Return immutable occurrence evidence; no base, scale, mapping or write inference.

    A reviewed/failed upstream catalog must be resolved before question identification.
    Revalidate the derived section catalog against the original inspected evidence.
    Physical source fingerprint verification remains an orchestration responsibility.
    """
    if not isinstance(catalog,SectionCatalog) or catalog.status is not ValidationState.PASS:
        raise ValueError('Accepted section catalog required')
    if catalog != identify_sections(catalog.inspection):
        raise ValueError('Section catalog differs from inspected evidence')
    sheets={s.name:s for s in catalog.inspection.sheets}
    indices={}
    for name,sheet in sheets.items():
        cells=sorted(((_coordinate(c.snapshot.location.coordinate),c) for c in sheet.cells.values()),key=lambda x:x[0])
        indices[name]=(cells,[pos[0] for pos,_ in cells])
    sections=tuple(_identify_section(s,sheets[s.worksheet],*indices[s.worksheet]) for s in catalog.sections)
    issues=tuple(x for s in sections for x in s.issues)
    return QuestionCatalog(catalog.workbook_id,ValidationState.REVIEW_REQUIRED if issues else ValidationState.PASS,
                           catalog.preservation_status,sections,issues,catalog)
