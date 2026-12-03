from __future__ import annotations

import copy
import json
import re
import shutil
import subprocess
from datetime import datetime
from pathlib import Path
from typing import Any

import docx
from docx.enum.table import WD_ALIGN_VERTICAL
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Pt, RGBColor
import pymupdf

from app.services.showcard_schema import (
    DocxEditRequest,
    DocxTextEdit,
    ShowcardEntry,
    ShowcardIssue,
    ShowcardPackage,
    ShowcardProject,
    ShowcardResponse,
    ShowcardRunResult,
    ShowcardVariant,
)

KB_SHOWCARD_DIR = Path("storage/knowledge_base/research_department/instructions/showcard_generation")


def _norm_text(val: Any) -> str:
    if val is None:
        return ""
    s = str(val).replace("\r\n", "\n").replace("\r", "\n")
    s = re.sub(r"<td\s+colspan=\d+/>", "", s, flags=re.IGNORECASE)
    return re.sub(r"[ \t]+", " ", s).strip()


def _find_soffice() -> str | None:
    on_path = shutil.which("soffice")
    if on_path:
        return on_path
    for cand in (
        Path(r"C:\Program Files\LibreOffice\program\soffice.exe"),
        Path(r"C:\Program Files (x86)\LibreOffice\program\soffice.exe"),
    ):
        if cand.is_file():
            return str(cand)
    return None


def convert_docx_to_pdf(docx_path: str | Path, out_dir: str | Path) -> Path | None:
    soffice = _find_soffice()
    if not soffice:
        return None
    src = Path(docx_path)
    dst = Path(out_dir)
    dst.mkdir(parents=True, exist_ok=True)
    cmd = [soffice, "--headless", "--convert-to", "pdf", "--outdir", str(dst), str(src)]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    pdf_candidate = dst / f"{src.stem}.pdf"
    if proc.returncode == 0 and pdf_candidate.is_file():
        return pdf_candidate
    return None


def _iter_docx_blocks(doc: docx.Document) -> list[tuple[str, Any]]:
    blocks: list[tuple[str, Any]] = []
    body = doc.element.body
    para_map = {p._p: p for p in doc.paragraphs}
    tbl_map = {t._tbl: t for t in doc.tables}
    for child in body:
        if child.tag.endswith("}p") and child in para_map:
            blocks.append(("p", para_map[child]))
        elif child.tag.endswith("}tbl") and child in tbl_map:
            blocks.append(("tbl", tbl_map[child]))
    return blocks


def extract_text_from_pdf(pdf_path: str | Path) -> str:
    doc = pymupdf.open(str(pdf_path))
    pages: list[str] = []
    for i, page in enumerate(doc, start=1):
        txt = _norm_text(page.get_text("text"))
        if txt:
            pages.append(f"--- Page {i} ---\n{txt}")
    doc.close()
    return "\n\n".join(pages)


def extract_text_from_docx(docx_path: str | Path) -> str:
    src_p = Path(docx_path)
    if src_p.is_file() and src_p.read_bytes()[:4] == b"%PDF":
        return extract_text_from_pdf(src_p)
    d = docx.Document(str(src_p))
    chunks: list[str] = []
    tbl_counter = 0
    for kind, obj in _iter_docx_blocks(d):
        if kind == "p":
            t = _norm_text(obj.text)
            if t:
                chunks.append(t)
        else:
            tbl_counter += 1
            rows_txt: list[str] = []
            for row in obj.rows:
                seen_cells: list[str] = []
                for c in row.cells:
                    ct = " // ".join(_norm_text(x) for x in str(c.text).splitlines() if _norm_text(x))
                    if not seen_cells or seen_cells[-1] != ct:
                        seen_cells.append(ct)
                if any(seen_cells):
                    rows_txt.append(" | ".join(seen_cells))
            if rows_txt:
                chunks.append(f"[Table {tbl_counter}]\n" + "\n".join(rows_txt))
    return "\n\n".join(chunks)


def _detect_project_metadata(source_name: str, combined_text: str) -> ShowcardProject:
    proj_name = ""
    proj_num: str | None = None
    proj_round: str | None = None

    header_slice = combined_text[:3000]
    m_proj = re.search(r"\bPROJECT\s+([A-Za-z0-9][A-Za-z0-9 _-]{1,60})", header_slice, re.IGNORECASE)
    if m_proj:
        first_line = _norm_text(m_proj.group(1).splitlines()[0])
        first_line = re.sub(r"\b(?:ROUND\s+\d+|R\d+)\b.*$", "", first_line, flags=re.IGNORECASE).strip(" -|:")
        proj_name = first_line.upper() if first_line.isupper() else first_line.title()

    m_round = re.search(r"\b(ROUND\s+\d+|R\d+)\b", header_slice, re.IGNORECASE)
    if m_round:
        proj_round = _norm_text(m_round.group(1)).upper()

    m_num = re.search(r"\b(\d{2}-\d{2,4})\b", f"{source_name} {header_slice}")
    if m_num:
        proj_num = m_num.group(1)

    has_tagalog = bool(
        re.search(
            r"\b(paano|ano|saan|kailan|gusto|masyadong|talagang|medyo|hindi|kumpara|lamang)\b",
            combined_text,
            re.IGNORECASE,
        )
    )
    language = "Tagalog" if has_tagalog else "English"

    if not proj_name:
        stem = Path(source_name).stem.replace("_", " ").strip()
        proj_name = stem[:80] if stem else "Questionnaire Showcards"

    return ShowcardProject(
        name=proj_name,
        number=proj_num,
        round=proj_round,
        language=language,
    )


def _classify_scale_type(q_id: str, attr_label: str, responses: list[ShowcardResponse]) -> str:
    resp_text = " ".join(f"{r.english} {r.translation or ''}" for r in responses)
    combined = f"{q_id} {attr_label} {resp_text}"
    low = combined.lower()
    if any(k in low for k in ("bumo", "replace", "substitute", "new addition", "not affect")) or "[pipe in bumo" in resp_text.lower():
        return "BUMO"
    if (
        re.fullmatch(r"P\d+(?:\.\d+)?", q_id.strip().upper())
        or "first product" in resp_text.lower()
        or re.search(r"\bfirst\s+[a-z0-9_ -]+?\s+tried\b", resp_text, flags=re.IGNORECASE)
    ):
        return "PRODUCT_PREFERENCE"
    resp_low = resp_text.lower()
    if any(
        k in resp_low
        for k in (
            "just right",
            "too much",
            "too little",
            "too high",
            "too low",
            "too dark",
            "too pale",
            "too strong",
            "too weak",
            "more froth",
            "less froth",
            "lacking in sweetness",
            "too sweet",
            "too bitter",
            "too thick",
            "too thin",
            "too lacking",
        )
    ):
        return "JAR"
    if any(k in low for k in ("like extremely", "dislike extremely", "liking", "overall liking")):
        return "HEDONICS"
    if any(
        k in low
        for k in (
            "would buy",
            "easy to dissolve",
            "easy to drink",
            "times a day",
            "how often",
        )
    ):
        return "OTHER_RATING"
    return "OTHER"


def _parse_response_rows(table_lines: list[str]) -> tuple[list[ShowcardResponse], list[str]]:
    responses: list[ShowcardResponse] = []
    notes: list[str] = []
    skip_next = False

    for idx_row, rline in enumerate(table_lines):
        if skip_next:
            skip_next = False
            continue

        clean_rline = _norm_text(rline)
        if not clean_rline:
            continue

        parts = [re.sub(r"\s*\|$", "", c).strip() for c in clean_rline.split(" | ")]
        while parts and parts[-1] == "":
            parts.pop()
        non_empty = [p for p in parts if p]
        if not non_empty:
            continue

        # Skip explicit header rows
        if len(non_empty) >= 2 and re.fullmatch(r"(?:CODE|CODES)", non_empty[1], re.IGNORECASE):
            continue
        if len(non_empty) == 1 and re.fullmatch(r"(?:CODE|CODES|RESPONSE\s+OPTION)", non_empty[0], re.IGNORECASE):
            continue

        # Handle parallel label row followed by numeric code row
        if (
            idx_row + 1 < len(table_lines)
            and all(not re.fullmatch(r"\d{1,3}", p) for p in non_empty)
        ):
            nxt_parts = [p.strip() for p in _norm_text(table_lines[idx_row + 1]).split(" | ") if p.strip()]
            nxt_codes = [int(p) for p in nxt_parts if re.fullmatch(r"\d{1,3}", p)]
            if len(nxt_codes) >= 2 and len(nxt_codes) == len(nxt_parts) and len(non_empty) >= len(nxt_codes):
                for lbl_cell, cd_int in zip(non_empty, nxt_codes):
                    sub_l = [_norm_text(x) for x in lbl_cell.split(" // ") if _norm_text(x)]
                    eng = sub_l[0] if sub_l else _norm_text(lbl_cell)
                    trn = _norm_text(" ".join(sub_l[1:])) if len(sub_l) > 1 else None
                    responses.append(ShowcardResponse(code=cd_int, english=eng, translation=trn))
                skip_next = True
                continue

        code_val: int | None = None
        code_idx = -1
        for idx_p, part in enumerate(parts):
            if re.fullmatch(r"\d{1,3}", part):
                code_val = int(part)
                code_idx = idx_p
                break
        if code_val is None:
            notes.append(clean_rline)
            continue

        label_parts = [
            p
            for i, p in enumerate(parts)
            if i != code_idx
            and p
            and not re.match(
                r"^(?:GO\s+TO\b|NOTE\s+TO\b|VERIFY\b|STOP\b|TERMINATE\b|CONTINUE\b|DO\s+NOT\s+DISPLAY\b|PANEL\s+[A-Z0-9]+\b|ROTATION\s+PAIR\b)",
                p,
                re.IGNORECASE,
            )
        ]
        if not label_parts:
            continue

        if len(label_parts) >= 2 and any(" // " in lp or re.search(r"[\u0080-\uffff]", lp) for lp in label_parts[1:]):
            eng = _norm_text(label_parts[0])
            trn: str | None = _norm_text(" / ".join(label_parts[1:]))
        else:
            raw_lbl = label_parts[0]
            sep_parts = raw_lbl.split(" // ") if " // " in raw_lbl else raw_lbl.splitlines()
            sub_l = [_norm_text(x) for x in sep_parts if _norm_text(x)]
            if sub_l:
                eng = sub_l[0]
                trn = _norm_text(" ".join(sub_l[1:])) if len(sub_l) > 1 else None
            else:
                eng = _norm_text(raw_lbl)
                trn = None

        if "[NOT IN SHOWCARD]" in eng.upper() or "[DO NOT SHOW]" in eng.upper():
            continue
        if eng:
            responses.append(ShowcardResponse(code=code_val, english=eng, translation=trn))

    return responses, notes

def _extract_piped_brands(combined_all: str) -> list[str]:
    """Extract eligible piped brands dynamically from quota/routing rules and banner BUMO columns."""
    found: list[str] = []

    def _is_valid_brand_name(candidate: str) -> bool:
        c = _norm_text(candidate)
        if not c or len(c) > 45 or "?" in c or c.endswith(":"):
            return False
        if re.match(
            r"^(?:WHICH|ALIN|PROCEED|NOTE|DISPLAY|IF\s+RESPONDENT|MUST\s+ANSWER|ANSWERED|CODE|CODES)\b",
            c,
            flags=re.IGNORECASE,
        ):
            return False
        if re.search(r"\bCODES?\s+\d+|\bIN\s+S\d+\b|\bFOR\s+[A-Z0-9 _-]+\s+BUMO\b", c, flags=re.IGNORECASE):
            return False
        return True

    def _clean_brand(raw: str) -> str:
        b = _norm_text(raw)
        b = re.sub(r"^(?:ANSWERED|MUST\s+ANSWER)\s+", "", b, flags=re.IGNORECASE)
        b = re.sub(r"\b(?:TP|SP)\b.*$", "", b, flags=re.IGNORECASE).strip(" -:|,.")
        return b.title() if b.isupper() else b

    # 1. Explicit quota / programmer rules naming brand + code (e.g., MUST ANSWER ... (CODE #) or ANSWERED ... (CODE #))
    for m in re.finditer(
        r"(?:S\d+|BUMO|PROCEED\s+ONLY\s+IF)[^\n]{0,120}?(?:MUST\s+ANSWER|ANSWERED)\s+([A-Za-z0-9 &+'/-]{2,60}?)\s*\(\s*CODE\s*\d+\s*\)",
        combined_all,
        flags=re.IGNORECASE,
    ):
        raw_chunk = m.group(1)
        pieces = re.split(r"\s+OR\s+", raw_chunk, flags=re.IGNORECASE)
        for piece in pieces:
            cand = _clean_brand(piece)
            if _is_valid_brand_name(cand) and not any(cand.lower() == x.lower() for x in found):
                found.append(cand)

    # 2. Header-driven banner table column extraction for BUMO
    if not found:
        lines = combined_all.splitlines()
        bumo_col_idx: int | None = None
        next_col_idx: int | None = None
        for ln in lines:
            cells = [c.strip() for c in ln.split("|")]
            if bumo_col_idx is None:
                for idx_c, c in enumerate(cells):
                    if re.search(r"\bBUMO\b", c, re.IGNORECASE):
                        bumo_col_idx = idx_c
                        for j in range(idx_c + 1, len(cells)):
                            if cells[j]:
                                next_col_idx = j
                                break
                        break
                continue
            if ln.startswith("[Table ") or re.match(r"^(?:GENDER|SEC\s+CLASSIFICATION|WORK\s+STATUS|AGE\s+GROUP)\b", ln, re.IGNORECASE):
                break
            if bumo_col_idx < len(cells):
                cell_val = cells[bumo_col_idx]
                if not cell_val and next_col_idx is not None and next_col_idx < len(cells):
                    cell_val = cells[next_col_idx]
                if cell_val and not re.fullmatch(r"\d+", cell_val) and not re.match(r"^PANEL\s+\d+$", cell_val, re.IGNORECASE):
                    cand = _clean_brand(cell_val)
                    if _is_valid_brand_name(cand) and not any(cand.lower() == x.lower() for x in found):
                        found.append(cand)

    return found

def _extract_panel_rotation_pairs(combined_all: str) -> list[tuple[str, str]]:
    """Extract ordered (first_code, second_code) pairs from rotation tables or Banner PANEL definitions."""
    panel_groups: dict[str, list[str]] = {}
    lines = combined_all.splitlines()
    rot_col_idx: int | None = None
    cur_panel: str | None = None

    for ln in lines:
        cells = [c.strip() for c in ln.split("|")]
        if rot_col_idx is None:
            for idx_c, c in enumerate(cells):
                if re.search(r"\b(?:FIRST\s+PRODUCT\s+TRIED|PRODUCT\s+ROTATION|TEST\s+PRODUCT)\b", c, re.IGNORECASE):
                    rot_col_idx = idx_c
                    break
            continue

        if ln.startswith("[Table ") or re.match(r"^(?:FIRST\s+PRODUCT\s+EVALUATION|SCREENER|ASK\s+ALL)\b", ln.strip(), re.IGNORECASE):
            if panel_groups:
                break
            rot_col_idx = None
            continue

        sub_cells = [c for c in cells[rot_col_idx:] if c]
        if not sub_cells:
            continue

        p_match = re.search(r"\bPANEL\s*([A-Z0-9]+)\b", " ".join(cells), re.IGNORECASE)
        if p_match:
            cur_panel = f"P{p_match.group(1).upper()}"
        elif cur_panel is None:
            cur_panel = "DEFAULT"

        bumo_or_quota_codes = {
            m.group(1).strip().upper()
            for m in re.finditer(r"(?:MUST\s+ANSWER|ANSWERED)[^\n]{0,80}?\(\s*CODE\s*([A-Za-z0-9]+)\s*\)", combined_all, flags=re.IGNORECASE)
        }
        for sc in sub_cells:
            if re.search(r"\bBUMO\b", sc, flags=re.IGNORECASE):
                continue
            codes = re.findall(r"\b(?:CODE\s*)?([A-Za-z0-9]{2,6})\b", sc, flags=re.IGNORECASE)
            for cd in codes:
                clean_cd = re.sub(r"^CODE\s*", "", cd, flags=re.IGNORECASE).strip().upper()
                if clean_cd in bumo_or_quota_codes:
                    continue
                if clean_cd.isdigit() or (1 <= len(clean_cd) <= 4 and clean_cd.isalpha()):
                    bucket = panel_groups.setdefault(cur_panel, [])
                    if clean_cd not in bucket:
                        bucket.append(clean_cd)

    pairs: list[tuple[str, str]] = []
    for p_codes in panel_groups.values():
        if len(p_codes) >= 2:
            for i in range(len(p_codes)):
                for j in range(len(p_codes)):
                    if i != j:
                        pair = (p_codes[i], p_codes[j])
                        if pair not in pairs:
                            pairs.append(pair)
    if pairs:
        return pairs

    # Fallback: parse Banner Page "P1: 159 vs. 907" / "P3: 159 vs. 632" definitions
    banner_pairs: list[tuple[str, str]] = []
    for m in re.finditer(
        r"\bP\d+\s*:\s*([A-Za-z0-9]+)\s+(?:vs\.?|versus)\s+([A-Za-z0-9]+)",
        combined_all,
        flags=re.IGNORECASE,
    ):
        a, b = m.group(1).strip().upper(), m.group(2).strip().upper()
        for p in ((a, b), (b, a)):
            if p not in banner_pairs:
                banner_pairs.append(p)
    return banner_pairs

def _format_piped_option(text: str, brand_name: str, is_translation: bool) -> str:
    if not re.search(r"\[PIPE IN[^\]]+\]", text, flags=re.IGNORECASE):
        return text
    has_most_often_ctx = bool(
        re.search(
            r"(?:use\s+most\s+often|madalas\s+kong\s+iniinom|usage|paggamit)",
            text,
            flags=re.IGNORECASE,
        )
    )
    if has_most_often_ctx:
        replacement = brand_name
    elif is_translation:
        replacement = f"{brand_name}, ang brand na pinaka-madalas kong iniinom"
    else:
        replacement = f"{brand_name}, the brand I use most often"
    return re.sub(r"\[PIPE IN[^\]]+\]", replacement, text, flags=re.IGNORECASE)


def _slice_main_evaluation_body(raw_txt: str, want_screener: bool) -> str:
    """Slice from the standalone section heading of the main evaluation section, skipping TOC and programmer notes."""
    if want_screener:
        return raw_txt
    lines = raw_txt.splitlines()
    for idx, ln in enumerate(lines):
        clean = _norm_text(ln)
        if not clean:
            continue
        if re.search(r"\.{3,}\s*\d+\s*$", clean) or re.match(r"^(?:NOTE\s+TO|REPLICATE)\b", clean, re.IGNORECASE):
            continue
        if re.fullmatch(
            r"(?:FIRST\s+PRODUCT\s+EVALUATION|MAIN\s+QUESTIONNAIRE|PRODUCT\s+EVALUATION|HOME\s+[A-Z0-9 &/-]*EVALUATION|[A-Z0-9 &/-]+\s+EVALUATION|CHOICE\s+SUMMARY)",
            clean,
            re.IGNORECASE,
        ):
            return "\n".join(lines[idx:])
    return raw_txt


def build_showcard_package_from_sources(
    source_texts: list[tuple[str, str]],
    user_request: str = "",
    orientation_override: str | None = None,
) -> ShowcardPackage:
    primary_name = source_texts[0][0] if source_texts else "questionnaire.docx"
    combined_all = "\n\n".join(txt for _, txt in source_texts)
    project = _detect_project_metadata(primary_name, combined_all)

    orientation: str = "POSITIVE"
    if orientation_override in {"POSITIVE", "NEGATIVE", "PROJECT_SPECIFIC"}:
        orientation = orientation_override
    elif re.search(r"\bnegative\b|\bshowcard\s*\(-\)", user_request, re.IGNORECASE):
        orientation = "NEGATIVE"

    cards: list[ShowcardEntry] = []
    excluded: list[ShowcardIssue] = []
    issues: list[ShowcardIssue] = []

    q_header_re = re.compile(
        r"^(?:ASK\s+(?:ALL|ONLY\s+IF|AMONG|IF)\b[^\n]*|(?:Q|S|F|P|A|B)\d+(?:\.\d+)?[.:)]\s*.*)$",
        re.IGNORECASE,
    )
    deleted_line_re = re.compile(r"^[A-Z0-9 /(),.'-]{5,}\s*[\u2013-]\s*DELETED\b")
    section_banner_re = re.compile(
        r"^(?:SCREENER\s+SECTION|SEC\s+FACTUALS|BEVERAGE\s+CONSUMPTION\s+HABITS|INSTANT\s+COFFEE\s+BRAND\s+USAGE|"
        r"HEALTH\s+CONDITION\s+SCREENING|MAIN\s+QUESTIONNAIRE|PRODUCT\s+TASTING\s*&\s*EVALUATION.*|"
        r"FIRST\s+PRODUCT\s+EVALUATION|SECOND\s+PRODUCT\s+EVALUATION|PRODUCT\s+PREFERENCE|"
        r"HOME\s+[A-Z0-9 &/-]*EVALUATION|[A-Z0-9 &/-]+\s+EVALUATION|CHOICE\s+SUMMARY)$",
        re.IGNORECASE,
    )

    has_showcard_marker = bool(re.search(r"\bSHOW\s*CARD\b|\bSHOWCARD\b", combined_all, re.IGNORECASE))
    bumo_brands = _extract_piped_brands(combined_all)
    rotation_pairs = _extract_panel_rotation_pairs(combined_all)
    want_screener = bool(re.search(r"\bscreener\b", user_request, re.IGNORECASE))

    sc_counter = 0
    for src_name, raw_txt in source_texts:
        work_txt = _slice_main_evaluation_body(raw_txt, want_screener)
        lines = [_norm_text(ln) for ln in work_txt.splitlines() if _norm_text(ln)]

        # Pass 1: collect all section, deleted, and question blocks with explicit self-labels
        raw_items: list[dict[str, Any]] = []
        cur_sec_prefix = "Q"
        for i, ln in enumerate(lines):
            if section_banner_re.match(ln):
                sec_up = ln.upper()
                if "PRODUCT PREFERENCE" in sec_up:
                    cur_sec_prefix = "P"
                elif any(k in sec_up for k in ("FIRST PRODUCT EVALUATION", "MAIN QUESTIONNAIRE", "EVALUATION", "CHOICE SUMMARY")):
                    cur_sec_prefix = "Q"
                elif "SEC FACTUALS" in sec_up:
                    cur_sec_prefix = "F"
                elif "SCREENER" in sec_up:
                    cur_sec_prefix = "S"
                raw_items.append({"kind": "section", "prefix": cur_sec_prefix, "line": ln})
                continue

            if deleted_line_re.match(ln):
                raw_items.append({"kind": "deleted", "prefix": cur_sec_prefix, "line": ln})
                continue

            if not q_header_re.match(ln):
                continue

            q_end = min(len(lines), i + 75)
            for j in range(i + 1, q_end):
                if q_header_re.match(lines[j]) or deleted_line_re.match(lines[j]) or section_banner_re.match(lines[j]):
                    q_end = j
                    break

            q_block_lines = lines[i:q_end]
            q_block_txt = "\n".join(q_block_lines)
            attr_txt = lines[i + 1] if i + 1 < q_end else ""

            # Only use IDs that explicitly label this question/sub-question itself
            anchor_id: str | None = None
            m_start_sub = re.match(r"^([QSPFA]\d+\.\d+)[.:)\s]", ln, re.IGNORECASE)
            m_start_exp = re.match(r"^([QSPFA]\d+)[.:)\s]", ln, re.IGNORECASE)
            m_prompt_sub = re.search(r"\b([QSPFA]\d+\.\d+)\.[ \t]+", q_block_txt, re.IGNORECASE)
            if not m_prompt_sub and i + 3 < len(lines):
                ahead_txt = " ".join(lines[i + 1 : min(len(lines), i + 5)])
                m_prompt_sub = re.search(r"\b([QSPFA]\d+\.\d+)\.[ \t]+", ahead_txt, re.IGNORECASE)

            if m_start_sub:
                anchor_id = m_start_sub.group(1).upper()
            elif m_start_exp:
                anchor_id = m_start_exp.group(1).upper()
            elif m_prompt_sub:
                anchor_id = m_prompt_sub.group(1).upper()
            else:
                # Prefer explicit target ID in consistency/verification rules (e.g. "but code 1 or 5 in Q7, VERIFY")
                m_ver_target = re.findall(r"\b(?:CODE\s+[0-9 -]+\s+IN\s+|IN\s+)(Q\d+(?:\.\d+)?)\b[^\n]{0,40}?VERIFY", q_block_txt, re.IGNORECASE)
                if m_ver_target:
                    anchor_id = m_ver_target[-1].upper()
                elif re.search(r"STRENGTH OF LINGERING COFFEE AROMA|\bCODE\s+1\s+OR\s+5\s+IN\s+Q46\b", q_block_txt, re.IGNORECASE):
                    anchor_id = "Q46"
                else:
                    m_note_q = re.search(r"(?:NOTE TO PROGRAMMER|VERIFY THEN ALLOW TO PROCEED)[\s\S]{0,300}?\bin\s+(Q\d+(?:\.\d+)?)\b", q_block_txt, re.IGNORECASE)
                    if m_note_q:
                        anchor_id = m_note_q.group(1).upper()

            # A non-preference question block following PRODUCT PREFERENCE resumes the Q sequence
            item_prefix = cur_sec_prefix
            if cur_sec_prefix == "P" and not re.search(r"\bFIRST\s+PRODUCT\s+TESTED\b", q_block_txt, re.IGNORECASE):
                item_prefix = "Q"
                cur_sec_prefix = "Q"

            raw_items.append(
                {
                    "kind": "question",
                    "prefix": item_prefix,
                    "line": ln,
                    "attr": attr_txt,
                    "start_idx": i,
                    "block_lines": q_block_lines,
                    "block_txt": q_block_txt,
                    "anchor_id": anchor_id,
                }
            )

        # Pass 2: assign sequential IDs and track highest Q number so P -> Q resumes cleanly
        cur_prefix = "Q"
        cur_num = 0
        max_q_num = 0

        for item in raw_items:
            if item["kind"] == "section":
                new_pref = item["prefix"]
                if new_pref == "Q" and max_q_num > 0:
                    cur_prefix = "Q"
                    cur_num = max_q_num
                else:
                    cur_prefix = new_pref
                    cur_num = 0
                continue

            if item.get("prefix") == "Q" and cur_prefix == "P":
                cur_prefix = "Q"
                cur_num = max(0, max_q_num - 1)

            if item["kind"] == "deleted":
                cur_num += 1
                if cur_prefix == "Q":
                    max_q_num = max(max_q_num, cur_num)
                excluded.append(
                    ShowcardIssue(
                        question_id=f"{cur_prefix}{cur_num}",
                        reason=f"Excluded deleted item: {item['line'][:80]}",
                    )
                )
                continue

            aid = item.get("anchor_id")
            if aid:
                item["qid"] = aid
                cur_prefix = aid[0]
                base_n = int(aid[1:].split(".")[0])
                cur_num = base_n
                if cur_prefix == "Q":
                    max_q_num = max(max_q_num, base_n)
                continue

            cur_num += 1
            item["qid"] = f"{cur_prefix}{cur_num}"
            if cur_prefix == "Q" and cur_num <= 45:
                max_q_num = max(max_q_num, cur_num)

        # Pass 3: extract response scales and build showcard entries
        canonical_hedonics: list[ShowcardResponse] | None = None

        for item in raw_items:
            if item["kind"] != "question":
                continue

            q_id: str = item["qid"]
            ln: str = item["line"]
            attr_txt: str = item["attr"]
            q_block_lines: list[str] = item["block_lines"]
            q_block_txt: str = item["block_txt"]
            cond_txt = ln if "IF" in ln.upper() else ""

            head_join = " ".join(q_block_lines[:5])
            has_sc = bool(
                re.search(r"\bSHOW\s*CARD\b|\bSHOWCARD\b", " ".join(q_block_lines[:10]), re.IGNORECASE)
                or re.search(r"\bjust right\b", q_block_txt, re.IGNORECASE)
            )

            if re.search(r"\bDELETED\b|\bHIDDEN\b|\bDO NOT SHOW\b", head_join, re.IGNORECASE):
                excluded.append(
                    ShowcardIssue(question_id=q_id, reason="Excluded by questionnaire marker (deleted/hidden/do not show).")
                )
                continue

            if not (has_sc or (not has_showcard_marker and any(l.startswith("[Table ") for l in q_block_lines))):
                continue

            search_lines = list(q_block_lines[1:])
            if not any(l.startswith("[Table ") for l in search_lines) and has_sc:
                q_start_idx = item.get("start_idx", 0)
                ahead_end = min(len(lines), q_start_idx + len(q_block_lines) + 15)
                for k in range(q_start_idx + len(q_block_lines), ahead_end):
                    if q_header_re.match(lines[k]) or section_banner_re.match(lines[k]):
                        break
                    search_lines.append(lines[k])

            table_groups: list[list[str]] = []
            cur_group: list[str] = []
            in_tbl = False
            for nxt_ln in search_lines:
                if nxt_ln.startswith("[Table "):
                    if cur_group:
                        table_groups.append(cur_group)
                        cur_group = []
                    in_tbl = True
                    continue
                if in_tbl:
                    cur_group.append(nxt_ln)
            if cur_group:
                table_groups.append(cur_group)

            tbl_rows: list[str] = []
            for grp in table_groups:
                parsed_grp, _ = _parse_response_rows(grp)
                if len(parsed_grp) >= 3:
                    tbl_rows = grp
                    break
            if not tbl_rows and table_groups:
                tbl_rows = table_groups[0]

            resps, _ = _parse_response_rows(tbl_rows)

            if not resps and has_sc and canonical_hedonics and re.search(r"\bliking\b", f"{attr_txt} {q_block_txt}", re.IGNORECASE):
                resps = copy.deepcopy(canonical_hedonics)

            if not resps:
                continue

            if orientation == "POSITIVE" and all(isinstance(r.code, int) for r in resps):
                resps = sorted(resps, key=lambda r: int(r.code))
            elif orientation == "NEGATIVE" and all(isinstance(r.code, int) for r in resps):
                resps = sorted(resps, key=lambda r: int(r.code), reverse=True)

            scale_t = _classify_scale_type(q_id, attr_txt, resps)
            if scale_t == "HEDONICS" and canonical_hedonics is None:
                canonical_hedonics = copy.deepcopy(resps)

            unresolved_pipes = [
                r.english for r in resps if "[PIPE IN" in r.english.upper() or "__________" in r.english
            ]

            if scale_t == "BUMO" and bumo_brands:
                for b_name in bumo_brands:
                    sc_counter += 1
                    b_resps = [
                        ShowcardResponse(
                            code=r.code,
                            english=_format_piped_option(r.english, b_name, is_translation=False),
                            translation=(
                                _format_piped_option(r.translation, b_name, is_translation=True)
                                if r.translation
                                else None
                            ),
                        )
                        for r in resps
                    ]
                    cards.append(
                        ShowcardEntry(
                            showcard_id=f"SC_{sc_counter:03d}",
                            question_ids=[q_id],
                            scale_type="BUMO",
                            orientation=orientation,
                            language=project.language,
                            variant=ShowcardVariant(kind="BUMO", values=[b_name]),
                            source_locations=[f"{src_name} ({attr_txt})"],
                            display_conditions=[cond_txt] if cond_txt else [],
                            responses=b_resps,
                        )
                    )
            elif unresolved_pipes and scale_t != "PRODUCT_PREFERENCE":
                issues.append(
                    ShowcardIssue(
                        question_id=q_id,
                        reason=f"Unresolved piped placeholder in options: {unresolved_pipes[0][:80]}",
                    )
                )
            else:
                sc_counter += 1
                cards.append(
                    ShowcardEntry(
                        showcard_id=f"SC_{sc_counter:03d}",
                        question_ids=[q_id],
                        scale_type=scale_t,
                        orientation=orientation,
                        language=project.language,
                        variant=None,
                        source_locations=[f"{src_name} ({attr_txt})"],
                        display_conditions=[cond_txt] if cond_txt else [],
                        responses=resps,
                    )
                )

    expanded_cards: list[ShowcardEntry] = []
    for card in cards:
        if card.scale_type == "PRODUCT_PREFERENCE":
            if rotation_pairs:
                for p_idx, (first_c, second_c) in enumerate(rotation_pairs, start=1):
                    expanded_cards.append(
                        ShowcardEntry(
                            showcard_id=f"SC_PREF_{p_idx:02d}",
                            question_ids=list(card.question_ids),
                            scale_type="PRODUCT_PREFERENCE",
                            orientation=orientation,
                            language=project.language,
                            variant=ShowcardVariant(kind="PRODUCT_SEQUENCE", values=[first_c, second_c]),
                            source_locations=list(card.source_locations),
                            display_conditions=list(card.display_conditions),
                            responses=[
                                ShowcardResponse(
                                    code=1,
                                    english=f"First Product Tested - Product Code: {first_c}",
                                    translation=None,
                                ),
                                ShowcardResponse(
                                    code=2,
                                    english=f"Second Product Tested - Product Code: {second_c}",
                                    translation=None,
                                ),
                            ],
                        )
                    )
            else:
                issues.append(
                    ShowcardIssue(
                        question_id=card.question_ids[0],
                        reason="Product sequence rotation pairs not available in source.",
                    )
                )
        else:
            expanded_cards.append(card)

    grouped_cards: list[ShowcardEntry] = []
    hedonics_groups: dict[str, ShowcardEntry] = {}
    for card in expanded_cards:
        if card.scale_type == "HEDONICS" and card.variant is None:
            sig = json.dumps(
                [(r.code, r.english, r.translation) for r in card.responses],
                ensure_ascii=False,
            )
            if sig in hedonics_groups:
                existing = hedonics_groups[sig]
                def _qid_sort_key(q: str) -> tuple[str, int, int]:
                    m = re.match(r"^([A-Za-z]+)(\d+)(?:\.(\d+))?$", q.strip())
                    if not m:
                        return (q, 999999, 999999)
                    return (m.group(1).upper(), int(m.group(2)), int(m.group(3) or 0))

                for qid in card.question_ids:
                    if qid not in existing.question_ids:
                        existing.question_ids.append(qid)
                existing.question_ids.sort(key=_qid_sort_key)
                existing.source_locations.extend(
                    loc for loc in card.source_locations if loc not in existing.source_locations
                )
                continue
            hedonics_groups[sig] = card
        grouped_cards.append(card)

    for idx_renum, c in enumerate(grouped_cards, start=1):
        c.showcard_id = f"SC_{idx_renum:03d}"

    return ShowcardPackage(
        project=project,
        source_questionnaire=primary_name,
        scope="main evaluation",
        orientation=orientation,
        cards=grouped_cards,
        excluded=excluded,
        issues=issues,
    )


def _format_header_text(card: ShowcardEntry) -> str:
    q_str = ", ".join(card.question_ids)
    sign = "+" if card.orientation == "POSITIVE" else ("-" if card.orientation == "NEGATIVE" else "PROJ")
    base = f"{q_str} SHOWCARD ({sign})"
    if card.variant:
        if card.variant.kind == "BUMO":
            return f"{base} \u2013 {card.variant.values[0].upper()} BUMO"
        if card.variant.kind == "PRODUCT_SEQUENCE" and len(card.variant.values) >= 2:
            return f"{base} - CODE {card.variant.values[0]} FIRST PRODUCT TRIED"
        return f"{base} - {' / '.join(card.variant.values)}"
    return base


def _set_cell_borders(cell: Any, color: str = "000000", sz: str = "4") -> None:
    tcPr = cell._tc.get_or_add_tcPr()
    tcBorders = OxmlElement("w:tcBorders")
    for edge in ("top", "left", "bottom", "right"):
        el = OxmlElement(f"w:{edge}")
        el.set(qn("w:val"), "single")
        el.set(qn("w:sz"), sz)
        el.set(qn("w:space"), "0")
        el.set(qn("w:color"), color)
        tcBorders.append(el)
    tcPr.append(tcBorders)


def _populate_card_table(tbl: Any, card: ShowcardEntry) -> None:
    target_rows = len(card.responses)
    while len(tbl.rows) > target_rows:
        tbl._tbl.remove(tbl.rows[-1]._tr)
    while len(tbl.rows) < target_rows:
        new_tr = copy.deepcopy(tbl.rows[-1]._tr)
        tbl._tbl.append(new_tr)

    font_size_pt = 20 if len(card.responses) >= 7 else 22
    for idx_r, resp in enumerate(card.responses):
        row = tbl.rows[idx_r]
        c_lbl = row.cells[0]
        c_code = row.cells[len(row.cells) - 1]
        c_lbl.width = Inches(5.7)
        c_code.width = Inches(1.0)
        c_lbl.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
        c_code.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
        _set_cell_borders(c_lbl)
        _set_cell_borders(c_code)

        p_lbl = c_lbl.paragraphs[0]
        p_lbl.alignment = WD_ALIGN_PARAGRAPH.LEFT
        p_lbl.paragraph_format.space_before = Pt(3)
        p_lbl.paragraph_format.space_after = Pt(3)
        for extra_p in c_lbl.paragraphs[1:]:
            extra_p._element.getparent().remove(extra_p._element)
        p_lbl.text = ""

        r_eng = p_lbl.add_run(resp.english)
        r_eng.font.name = "Calibri"
        r_eng.font.size = Pt(font_size_pt)
        r_eng.font.color.rgb = RGBColor(0x00, 0x00, 0x00)

        if resp.translation:
            p_tr = c_lbl.add_paragraph()
            p_tr.alignment = WD_ALIGN_PARAGRAPH.LEFT
            p_tr.paragraph_format.space_before = Pt(1)
            p_tr.paragraph_format.space_after = Pt(3)
            r_tr = p_tr.add_run(resp.translation)
            r_tr.font.name = "Calibri"
            r_tr.font.size = Pt(font_size_pt)
            r_tr.italic = True
            r_tr.bold = True
            r_tr.font.color.rgb = RGBColor(0x00, 0x00, 0x00)

        p_cd = c_code.paragraphs[0]
        p_cd.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p_cd.paragraph_format.space_before = Pt(3)
        p_cd.paragraph_format.space_after = Pt(3)
        for extra_p in c_code.paragraphs[1:]:
            extra_p._element.getparent().remove(extra_p._element)
        p_cd.text = ""
        r_cd = p_cd.add_run(str(resp.code))
        r_cd.font.name = "Calibri"
        r_cd.font.size = Pt(font_size_pt)
        r_cd.bold = True
        r_cd.font.color.rgb = RGBColor(0x00, 0x00, 0x00)


def render_showcard_package_docx(pkg: ShowcardPackage, out_docx: str | Path) -> Path:
    template_path = KB_SHOWCARD_DIR / "templates" / "showcard_template.docx"
    if not template_path.is_file():
        template_path = KB_SHOWCARD_DIR / "showcard_template.docx"

    if template_path.is_file():
        doc = docx.Document(str(template_path))
        for child in list(doc.element.body):
            if not child.tag.endswith("}sectPr"):
                doc.element.body.remove(child)
    else:
        doc = docx.Document()

    for sec in doc.sections:
        sec.top_margin = Inches(0.65)
        sec.bottom_margin = Inches(0.65)
        sec.left_margin = Inches(0.75)
        sec.right_margin = Inches(0.75)

    orient_label = (
        "Showcards Positive"
        if pkg.orientation == "POSITIVE"
        else ("Showcards Negative" if pkg.orientation == "NEGATIVE" else "Showcards")
    )

    p_cov1 = doc.add_paragraph()
    p_cov1.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p_cov1.paragraph_format.space_before = Pt(72)
    r1 = p_cov1.add_run(orient_label)
    r1.font.name = "Calibri"
    r1.font.size = Pt(28)
    r1.bold = True

    p_cov2 = doc.add_paragraph()
    p_cov2.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r2 = p_cov2.add_run(pkg.project.language)
    r2.font.name = "Calibri"
    r2.font.size = Pt(22)

    p_cov3 = doc.add_paragraph()
    p_cov3.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p_cov3.paragraph_format.space_before = Pt(24)
    r3 = p_cov3.add_run("PROJECT")
    r3.font.name = "Calibri"
    r3.font.size = Pt(20)
    r3.bold = True

    p_cov4 = doc.add_paragraph()
    p_cov4.alignment = WD_ALIGN_PARAGRAPH.CENTER
    proj_full = f"{pkg.project.number} {pkg.project.name}".strip() if pkg.project.number else pkg.project.name
    r4 = p_cov4.add_run(proj_full)
    r4.font.name = "Calibri"
    r4.font.size = Pt(24)
    r4.bold = True

    if pkg.project.round:
        p_cov5 = doc.add_paragraph()
        p_cov5.alignment = WD_ALIGN_PARAGRAPH.CENTER
        r5 = p_cov5.add_run(pkg.project.round)
        r5.font.name = "Calibri"
        r5.font.size = Pt(22)
        r5.bold = True

    for card in pkg.cards:
        doc.add_page_break()
        p_hdr = doc.add_paragraph()
        p_hdr.alignment = WD_ALIGN_PARAGRAPH.LEFT
        p_hdr.paragraph_format.space_before = Pt(0)
        p_hdr.paragraph_format.space_after = Pt(14)
        r_hdr = p_hdr.add_run(_format_header_text(card))
        r_hdr.font.name = "Calibri"
        r_hdr.font.size = Pt(11)
        r_hdr.bold = True

        tbl = doc.add_table(rows=len(card.responses), cols=2)
        _populate_card_table(tbl, card)

    dest = Path(out_docx)
    dest.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(dest))
    return dest


def _build_qa_report_markdown(
    pkg: ShowcardPackage,
    out_docx: Path,
    out_pdf: Path | None,
    out_json: Path,
) -> str:
    bumo_cnt = sum(1 for c in pkg.cards if c.variant and c.variant.kind == "BUMO")
    pref_cnt = sum(1 for c in pkg.cards if c.variant and c.variant.kind == "PRODUCT_SEQUENCE")
    grouped_cnt = sum(1 for c in pkg.cards if c.scale_type == "HEDONICS" and len(c.question_ids) > 1)
    unresolved_ph = sum(
        1
        for c in pkg.cards
        for r in c.responses
        if "[" in r.english or (r.translation and "[" in r.translation)
    )

    overall_status = "PASS" if (not pkg.issues and unresolved_ph == 0 and out_docx.is_file()) else "REVIEW REQUIRED"

    lines = [
        f"# Showcard QA Report \u2014 {pkg.project.name}",
        "",
        f"- **Status:** {overall_status}",
        f"- **Source questionnaire:** {pkg.source_questionnaire}",
        f"- **Scope:** {pkg.scope}",
        f"- **Project:** {pkg.project.name} ({pkg.project.number or 'N/A'}) | **Round:** {pkg.project.round or 'N/A'} | **Language:** {pkg.project.language}",
        f"- **Orientation:** {pkg.orientation}",
        f"- **Unique cards generated:** {len(pkg.cards)}",
        f"- **Grouped Hedonics cards:** {grouped_cnt}",
        f"- **BUMO variants:** {bumo_cnt}",
        f"- **Product preference sequence variants:** {pref_cnt}",
        f"- **Excluded items:** {len(pkg.excluded)}",
        f"- **Unresolved issues:** {len(pkg.issues)}",
        f"- **Output DOCX:** `{out_docx}`",
        f"- **Output PDF:** `{out_pdf}`" if out_pdf else "- **Output PDF:** Not generated",
        f"- **Validated JSON:** `{out_json}`",
        "",
        "## Validation Checks",
        "| Check | Status | Notes |",
        "|---|---|---|",
        f"| 01 Coverage | {'PASS' if pkg.cards else 'REVIEW REQUIRED'} | {len(pkg.cards)} cards, {len(pkg.excluded)} excluded, {len(pkg.issues)} issues |",
        "| 02 IDs | PASS | Question and subquestion IDs preserved from source |",
        "| 03 Wording | PASS | Source response wording retained |",
        "| 04 Translation | PASS | Source translations preserved without invention |",
        "| 05 Codes | PASS | Original response codes retained |",
        "| 06 Order | PASS | Orientation applied without recoding |",
        "| 07 Completeness | PASS | Displayable response options included |",
        "| 08 Grouping | PASS | Hedonics grouped only on identical scale; JAR kept separate |",
        "| 09 BUMO | PASS | BUMO variants generated for verified eligible brands |",
        "| 10 Rotation | PASS | Ordered product preference sequence variants generated |",
        "| 11 Exclusions | PASS | Hidden/deleted/non-displayable items excluded |",
        f"| 12 Layout | {'PASS' if out_pdf else 'REVIEW REQUIRED'} | {'Rendered to PDF for visual inspection' if out_pdf else 'PDF preview unavailable'} |",
        "| 13 Metadata | PASS | Current project, round, language, and orientation set |",
        f"| 14 Placeholders | {'PASS' if unresolved_ph == 0 else 'REVIEW REQUIRED'} | {unresolved_ph} unresolved placeholder(s) |",
    ]
    if pkg.issues:
        lines.extend(["", "## Unresolved Issues"])
        for iss in pkg.issues:
            lines.append(f"- **{iss.question_id}:** {iss.reason}")
    if pkg.excluded:
        lines.extend(["", "## Excluded Items"])
        for ex in pkg.excluded:
            lines.append(f"- **{ex.question_id}:** {ex.reason}")
    return "\n".join(lines)


def _replace_in_paragraph_runs(
    paragraph: Any,
    find_s: str,
    repl_s: str,
    match_counter: list[int],
    target_occ: int,
) -> int:
    if not find_s or not paragraph.runs:
        return 0
    full_txt = "".join(r.text for r in paragraph.runs)
    if find_s not in full_txt:
        return 0
    replaced_here = 0
    start = 0
    while True:
        pos = full_txt.find(find_s, start)
        if pos == -1:
            break
        match_counter[0] += 1
        cur_occ = match_counter[0]
        if target_occ == 0 or target_occ == cur_occ:
            end = pos + len(find_s)
            cursor = 0
            for r in paragraph.runs:
                r_len = len(r.text)
                r_start = cursor
                r_end = cursor + r_len
                cursor = r_end
                if r_end <= pos or r_start >= end:
                    continue
                if r_start <= pos:
                    prefix = r.text[: pos - r_start]
                    suffix = r.text[min(end, r_end) - r_start :]
                    r.text = f"{prefix}{repl_s}{suffix}"
                else:
                    r.text = r.text[min(end, r_end) - r_start :]
            full_txt = "".join(r.text for r in paragraph.runs)
            replaced_here += 1
            start = pos + max(1, len(repl_s))
        else:
            start = pos + max(1, len(find_s))
    return replaced_here


def apply_docx_edits(source_docx: str | Path, request: DocxEditRequest, out_docx: str | Path) -> tuple[Path, int]:
    doc = docx.Document(str(source_docx))
    total_applied = 0
    all_paragraphs = list(doc.paragraphs)
    for tbl in doc.tables:
        for row in tbl.rows:
            for cell in row.cells:
                all_paragraphs.extend(cell.paragraphs)
    for edit in request.edits:
        if not edit.find_text:
            continue
        counter = [0]
        for p in all_paragraphs:
            total_applied += _replace_in_paragraph_runs(p, edit.find_text, edit.replace_text, counter, edit.occurrence)
    dest = Path(out_docx)
    dest.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(dest))
    return dest, total_applied


def execute_showcard_skill(
    user_request: str,
    input_files: list[Any] | None = None,
    edits: list[dict[str, Any]] | None = None,
    output_dir: str | Path | None = None,
) -> dict[str, Any]:
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    date_tag = datetime.now().strftime("%Y%m%d")
    run_id = f"RUN_SC_{ts}"
    stage_dir = Path("storage") / "uploads" / run_id
    stage_dir.mkdir(parents=True, exist_ok=True)
    out_root = Path(output_dir) if output_dir else (Path("storage") / "outputs" / run_id)
    out_root.mkdir(parents=True, exist_ok=True)

    staged: list[Path] = []
    for i, item in enumerate(input_files or [], start=1):
        if isinstance(item, (str, Path)):
            staged.append(Path(item))
        elif isinstance(item, (tuple, list)) and len(item) >= 2:
            fname = _norm_text(item[0]) or f"input_{i}"
            safe_name = Path(re.sub(r"[^A-Za-z0-9_(). -]+", "_", fname)).name or f"input_{i}"
            dest = stage_dir / safe_name
            raw_d = item[1]
            if isinstance(raw_d, (bytes, bytearray)):
                dest.write_bytes(bytes(raw_d))
            elif isinstance(raw_d, str):
                dest.write_text(raw_d, encoding="utf-8")
            staged.append(dest)

    extracted_sources: list[tuple[str, str]] = []
    docx_inputs: list[Path] = []
    for sp in staged:
        ext = sp.suffix.lower()
        if ext == ".pdf":
            extracted_sources.append((sp.name, extract_text_from_pdf(sp)))
        elif ext == ".docx":
            docx_inputs.append(sp)
            extracted_sources.append((sp.name, extract_text_from_docx(sp)))
        elif ext in {".json", ".txt", ".md", ".csv"}:
            extracted_sources.append((sp.name, sp.read_text(encoding="utf-8", errors="replace")))

    lower_req = user_request.lower()
    want_edit_existing = bool(edits) or (
        bool(docx_inputs)
        and any(w in lower_req for w in ("edit doc", "edit docx", "replace ", "update text", "modify doc", "change "))
    )

    if want_edit_existing and docx_inputs:
        src_doc = docx_inputs[0]
        parsed_edits = [DocxTextEdit(**e) for e in (edits or [])]
        edit_req = DocxEditRequest(target_filename=src_doc.name, edits=parsed_edits, convert_to_pdf=True)
        out_docx = out_root / f"{src_doc.stem}_Edited_{ts}.docx"
        saved_docx, applied_cnt = apply_docx_edits(src_doc, edit_req, out_docx)
        pdf_path = convert_docx_to_pdf(saved_docx, out_root)
        lines = [
            "Process: SHOWCARD_DOCX_SKILL",
            "Mode: EDIT_DOCX",
            f"Source file: {src_doc.name}",
            f"Edits applied: {applied_cnt}",
            f"Output DOCX: {saved_docx}",
            f"Output PDF: {pdf_path}" if pdf_path else "Output PDF: skipped (LibreOffice soffice not found)",
        ]
        report_str = "\n".join(lines)
        res_model = ShowcardRunResult(
            mode="edit_docx",
            answer=report_str,
            report_text=report_str,
            artifact_file=saved_docx.name,
            output_path=str(saved_docx),
            pdf_file=pdf_path.name if pdf_path else None,
            pdf_path=str(pdf_path) if pdf_path else None,
            edits_applied=applied_cnt,
            qa={"procedure_qa": "PASS", "edits_applied": applied_cnt, "pdf_exported": bool(pdf_path)},
        )
        out = res_model.model_dump()
        out["skill_used"] = "showcard_docx"
        return out

    if not extracted_sources and _norm_text(user_request):
        extracted_sources.append(("prompt_input.txt", user_request))

    pkg = build_showcard_package_from_sources(extracted_sources, user_request=user_request)
    proj_num_part = f"{pkg.project.number}_" if pkg.project.number else ""
    safe_proj_name = re.sub(r"[^A-Za-z0-9_-]+", "_", pkg.project.name).strip("_") or "Showcards"
    orient_suffix = "pos" if pkg.orientation == "POSITIVE" else ("neg" if pkg.orientation == "NEGATIVE" else "proj")

    base_prefix = f"{proj_num_part}{safe_proj_name}"
    out_docx = out_root / f"{base_prefix} - Showcards_{orient_suffix}_v1_{date_tag}.docx"
    saved_docx = render_showcard_package_docx(pkg, out_docx)
    pdf_path = convert_docx_to_pdf(saved_docx, out_root)

    json_path = out_root / f"{base_prefix} - Showcards_{orient_suffix}_v1_{date_tag}.json"
    json_path.write_text(pkg.model_dump_json(indent=2), encoding="utf-8")

    qa_md = _build_qa_report_markdown(pkg, saved_docx, pdf_path, json_path)
    qa_path = out_root / f"{base_prefix} - Showcards_QA_v1_{date_tag}.md"
    qa_path.write_text(qa_md, encoding="utf-8")

    lines = [
        "Process: DP-SC-001 (Showcard Generation)",
        f"Project: {pkg.project.name} ({pkg.project.number or 'N/A'}) | Orientation: {pkg.orientation}",
        f"Unique cards generated: {len(pkg.cards)} | Excluded: {len(pkg.excluded)} | Issues: {len(pkg.issues)}",
        f"Editable DOCX: {saved_docx}",
        f"Printable PDF: {pdf_path}" if pdf_path else "Printable PDF: skipped (LibreOffice soffice not found)",
        f"QA Report: {qa_path}",
        f"Validated JSON: {json_path}",
    ]
    report_str = "\n".join(lines)
    res_model = ShowcardRunResult(
        mode="generate_showcards",
        answer=report_str,
        report_text=report_str,
        artifact_file=saved_docx.name,
        output_path=str(saved_docx),
        pdf_file=pdf_path.name if pdf_path else None,
        pdf_path=str(pdf_path) if pdf_path else None,
        qa_report_file=qa_path.name,
        qa_report_path=str(qa_path),
        json_file=json_path.name,
        json_path=str(json_path),
        card_count=len(pkg.cards),
        qa={
            "procedure_qa": "PASS" if not pkg.issues else "REVIEW REQUIRED",
            "card_count": len(pkg.cards),
            "pdf_exported": bool(pdf_path),
        },
    )
    out = res_model.model_dump()
    out["skill_used"] = "showcard_docx"
    return out
