import hashlib
import re
from datetime import datetime
from io import BytesIO
from pathlib import Path
from typing import Any

import openpyxl
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

FILL_FALSE = PatternFill(start_color="FFC7CE", end_color="FFC7CE", fill_type="solid")
FONT_FALSE = Font(color="9C0006", bold=True)
FILL_REVIEW = PatternFill(start_color="FFEB9C", end_color="FFEB9C", fill_type="solid")
FONT_REVIEW = Font(color="9C6500", bold=True)
FILL_HEADER = PatternFill(start_color="1E293B", end_color="1E293B", fill_type="solid")
FONT_HEADER = Font(color="FFFFFF", bold=True)

Q_CODE_RE = re.compile(r"\b((?:Q|S|F|P|TQ|JAR)\s*\d+(?:[._-]\d+)?[A-Za-z]?)\b", re.IGNORECASE)
PANEL_RE = re.compile(r"\b(?:panel|pnl)\s*0*(\d+)\b", re.IGNORECASE)
PROD_CODE_RE = re.compile(r"\b(?:code\s*)?(\d{3,6})\b", re.IGNORECASE)
SIG_LETTER_RE = re.compile(r"^[A-Za-z+]{1,4}$")


def _norm_text(val: Any) -> str:
    if val is None:
        return ""
    return re.sub(r"\s+", " ", str(val).replace("\u00A0", " ").strip())


def _norm_key(val: Any) -> str:
    txt = _norm_text(val).lower()
    txt = re.sub(r"[^a-z0-9%]+", " ", txt)
    return re.sub(r"\s+", " ", txt).strip()


def _is_number(val: Any) -> bool:
    return isinstance(val, (int, float)) and not isinstance(val, bool)


def _extract_panel_num(text: str) -> int | None:
    m = PANEL_RE.search(text)
    return int(m.group(1)) if m else None


def _extract_product_code(text: str) -> str:
    m = PROD_CODE_RE.search(text)
    if m:
        return m.group(1)
    return _norm_key(text)


def _norm_stat_key(text: str) -> str:
    k = _norm_key(text)
    if not k:
        return ""
    if "top 2" in k or "top2" in k or "t2b" in k:
        return "top2box"
    if "top box" in k or "topbox" in k or k == "tb":
        return "topbox"
    if "bottom 2" in k or "b2b" in k:
        return "bottom2box"
    if "bottom box" in k:
        return "bottombox"
    if "mean" in k:
        return "mean"
    if "all respondent" in k or "total interview" in k or k == "base":
        return "base"
    if "just right" in k and "3" in k:
        return "jar_3"
    if ("too strong" in k or "too dark" in k or "too thick" in k or "too bitter" in k or "too sweet" in k or "too much" in k or "4 5" in k) and ("1 2" not in k):
        return "jar_4_5"
    if ("too weak" in k or "too light" in k or "too thin" in k or "too little" in k or "not enough" in k or "1 2" in k):
        return "jar_1_2"
    return k


def _classify_workbook_role(file_name: str, wb_val: openpyxl.Workbook) -> tuple[str, int | None]:
    low_name = file_name.lower()
    sheet_blob = " ".join(wb_val.sheetnames).lower()
    panel_match = re.search(r"(?:panel|pnl)[_\s-]*0*(\d+)", low_name) or re.search(r"(?:panel|pnl)[_\s-]*0*(\d+)", sheet_blob)
    if "topline" in low_name or "consolidated" in low_name:
        return "TOPLINE", None
    if panel_match:
        return "PANEL", int(panel_match.group(1))
    return "UNKNOWN", None


def _build_merged_anchor_map(ws: openpyxl.worksheet.worksheet.Worksheet) -> dict[tuple[int, int], Any]:
    anchors: dict[tuple[int, int], Any] = {}
    for m_range in ws.merged_cells.ranges:
        top_left = ws.cell(m_range.min_row, m_range.min_col).value
        for r in range(m_range.min_row, m_range.max_row + 1):
            for c in range(m_range.min_col, m_range.max_col + 1):
                anchors[(r, c)] = top_left
    return anchors


def _detect_topline_label_col(ws: openpyxl.worksheet.worksheet.Worksheet) -> int:
    """Return 1 if row labels are in Column A, or 2 if row labels are in Column B."""
    for r in range(1, min(ws.max_row + 1, 20)):
        a_txt = _norm_text(ws.cell(r, 1).value).lower()
        b_txt = _norm_text(ws.cell(r, 2).value).lower()
        if "all respondent" in a_txt or Q_CODE_RE.search(a_txt):
            return 1
        if "all respondent" in b_txt or Q_CODE_RE.search(b_txt):
            return 2
    return 1


def _parse_topline_sheet(ws: openpyxl.worksheet.worksheet.Worksheet) -> dict[str, Any]:
    """Parse both Matrix Topline sheets (HEDONICS, JUST RIGHT) and Category Topline sheets (PREFERENCE, OVERALL LIKING, PURCHASE INTENTION)."""
    anchors = _build_merged_anchor_map(ws)
    label_col = _detect_topline_label_col(ws)
    data_start_col = label_col + 1

    excluded_count = 0
    records: list[dict[str, Any]] = []

    sheet_q_code = ""
    sheet_q_title = ""
    banner_rows: list[dict[int, str]] = []
    col_specs: dict[int, dict[str, Any]] = {}

    last_item: dict[str, Any] | None = None
    last_was_count_for_category = False

    for r in range(1, ws.max_row + 1):
        raw_row = [ws.cell(r, c).value for c in range(1, ws.max_column + 1)]
        eff_row = [anchors.get((r, c), raw_row[c - 1]) for c in range(1, ws.max_column + 1)]

        non_empty_raw = [(c, v) for c, v in enumerate(raw_row, start=1) if v is not None and str(v).strip() != ""]
        non_empty_eff = [(c, v) for c, v in enumerate(eff_row, start=1) if v is not None and str(v).strip() != ""]
        if not non_empty_eff:
            continue

        row_label = _norm_text(eff_row[label_col - 1])
        data_cells = [(c, raw_row[c - 1], eff_row[c - 1]) for c in range(data_start_col, ws.max_column + 1)]
        has_numeric = any(_is_number(rv) for _, rv, _ in data_cells)

        # Capture sheet-level Question title (e.g. Row 2: 'P1. PRODUCT PREFERENCE', 'Q15. OVERALL LIKING', 'Q39. PURCHASE INTENTION')
        if not has_numeric and row_label and not col_specs:
            qm = Q_CODE_RE.search(row_label)
            if qm and not sheet_q_code:
                sheet_q_code = re.sub(r"\s+", "", qm.group(1)).upper()
                sheet_q_title = row_label
                excluded_count += len(non_empty_raw)
                continue

        # Check for Significance Marker sub-row (blank label col, 1-4 letter markers in data columns)
        non_blank_sig = [
            (c, _norm_text(rv))
            for c, rv, _ in data_cells
            if rv is not None and str(rv).strip() != ""
        ]
        is_marker_subrow = (
            not row_label
            and not has_numeric
            and last_item is not None
            and bool(col_specs)
            and len(non_blank_sig) >= 1
            and all(SIG_LETTER_RE.match(txt) for _, txt in non_blank_sig)
        )
        if is_marker_subrow and last_item is not None:
            for c, spec in col_specs.items():
                raw_val = raw_row[c - 1]
                records.append(
                    {
                        "sheet": ws.title,
                        "row": r,
                        "col": c,
                        "coord": f"{get_column_letter(c)}{r}",
                        "q_code": last_item["q_code"],
                        "question_label": last_item["question_label"],
                        "cat_key": last_item["cat_key"],
                        "panel_num": spec["panel_num"],
                        "product_code": spec["product_code"],
                        "stat_key": spec["stat_key"] or last_item["stat_key"],
                        "measure_type": "sig",
                        "is_sig": True,
                        "banner_path": spec["banner_path"],
                        "value": raw_val,
                    }
                )
            continue

        # Banner / Header rows before numeric data
        if not has_numeric:
            excluded_count += len(non_empty_raw)
            banner_cols = {
                c: _norm_text(ev)
                for c, _, ev in data_cells
                if ev is not None and isinstance(ev, str) and _norm_text(ev) != ""
            }
            distinct_vals = set(banner_cols.values())
            if len(banner_cols) >= 2 and distinct_vals != {"%"}:
                if not all(re.match(r"^\([a-zA-Z]\)$", v) for v in distinct_vals):
                    banner_rows.append(banner_cols)
                    all_cols = sorted({c for bm in banner_rows for c in bm})
                    new_specs: dict[int, dict[str, Any]] = {}
                    for c in all_cols:
                        tokens = [bm[c] for bm in banner_rows if c in bm and bm[c]]
                        if not tokens:
                            continue
                        p_num = None
                        prod_code = ""
                        stat_k = ""
                        for tok in tokens:
                            dp = _extract_panel_num(tok)
                            if dp is not None:
                                p_num = dp
                            elif "CODE" in tok.upper() or re.search(r"\(\d{3,6}\)", tok):
                                prod_code = _extract_product_code(tok)
                            sk = _norm_stat_key(tok)
                            if sk in {"topbox", "top2box", "bottombox", "bottom2box", "mean", "jar_4_5", "jar_3", "jar_1_2"}:
                                stat_k = sk
                        new_specs[c] = {
                            "panel_num": p_num,
                            "product_code": prod_code,
                            "stat_key": stat_k,
                            "banner_path": " > ".join(tokens),
                        }
                    if new_specs:
                        col_specs = new_specs
            continue

        # Numeric Data Row
        is_matrix_sheet = any(spec.get("stat_key") for spec in col_specs.values())

        # Case A: Percent sub-row in a Category Topline sheet (blank label_col directly below a Count row)
        if not row_label and not is_matrix_sheet and last_item is not None and last_was_count_for_category:
            for c, spec in col_specs.items():
                raw_val = raw_row[c - 1]
                if raw_val is None or str(raw_val).strip() == "":
                    continue
                records.append(
                    {
                        "sheet": ws.title,
                        "row": r,
                        "col": c,
                        "coord": f"{get_column_letter(c)}{r}",
                        "q_code": last_item["q_code"],
                        "question_label": last_item["question_label"],
                        "cat_key": last_item["cat_key"],
                        "panel_num": spec["panel_num"],
                        "product_code": spec["product_code"],
                        "stat_key": last_item["stat_key"],
                        "measure_type": "pct",
                        "is_sig": False,
                        "banner_path": spec["banner_path"],
                        "value": raw_val,
                    }
                )
            last_was_count_for_category = False
            continue

        if not row_label:
            excluded_count += len(non_empty_raw)
            continue

        is_base = "all respondent" in row_label.lower() or "total interview" in row_label.lower()

        if is_matrix_sheet:
            qm = Q_CODE_RE.search(row_label)
            q_code = re.sub(r"\s+", "", qm.group(1)).upper() if qm else sheet_q_code
            cat_key = _norm_key(row_label)
            row_stat_default = "base" if is_base else ""
            measure_t = "base" if is_base else "pct"
            last_was_count_for_category = False
        else:
            q_code = sheet_q_code
            cat_key = _norm_key(row_label)
            row_stat_default = "base" if is_base else _norm_stat_key(row_label)
            is_summary_rs = any(k in cat_key for k in ["mean", "std dev", "standard deviation", "std err", "standard error"])
            if is_base:
                measure_t = "base"
                last_was_count_for_category = False
            elif is_summary_rs:
                measure_t = "pct"
                last_was_count_for_category = False
            else:
                measure_t = "count"
                last_was_count_for_category = True

        last_item = {
            "q_code": q_code,
            "question_label": row_label,
            "cat_key": cat_key,
            "stat_key": row_stat_default,
            "row": r,
        }

        for c, spec in col_specs.items():
            raw_val = raw_row[c - 1]
            if raw_val is None or str(raw_val).strip() == "":
                continue
            eff_stat = "base" if is_base else (spec.get("stat_key") or row_stat_default)
            records.append(
                {
                    "sheet": ws.title,
                    "row": r,
                    "col": c,
                    "coord": f"{get_column_letter(c)}{r}",
                    "q_code": q_code,
                    "question_label": row_label,
                    "cat_key": cat_key,
                    "panel_num": spec.get("panel_num"),
                    "product_code": spec.get("product_code", ""),
                    "stat_key": eff_stat,
                    "measure_type": measure_t,
                    "is_sig": False,
                    "banner_path": spec.get("banner_path", f"Col_{get_column_letter(c)}"),
                    "value": raw_val,
                }
            )

    return {"records": records, "excluded_count": excluded_count}


def _parse_qpsmr_panel_sheet(ws: openpyxl.worksheet.worksheet.Worksheet, panel_num: int, sheet_role: str) -> list[dict[str, Any]]:
    """
    Parse QPSMR Panel sheets ('Tables', 'Percents', 'Markers') using Col A record tags:
      VT = Question header (Col B)
      CT = Table / Banner header
      CI / CH = Column group header ('TOTAL PRODUCT TRIED', 'TOTAL', 'PRODUCT TRIED')
      CL = Product code columns ('Kopiko Black Prototype (Code 202)', etc.)
      RT = Base ('Total Interviews')
      RW = Raw count row (in 'Tables')
      PV = Percentage row
      RS = Rating summary row ('Mean score', etc.)
      MK = Significance marker row immediately following PV or RS
    """
    records: list[dict[str, Any]] = []

    current_q_code = ""
    current_q_title = ""
    current_banner = ""
    in_product_banner = False
    col_groups: dict[int, str] = {}
    total_prod_cols: dict[int, str] = {}
    last_data_row_info: dict[str, Any] | None = None

    for r in range(1, ws.max_row + 1):
        tag = _norm_text(ws.cell(r, 1).value).upper()
        b_label = _norm_text(ws.cell(r, 2).value)

        if tag == "VT":
            qm = Q_CODE_RE.search(b_label)
            current_q_code = re.sub(r"\s+", "", qm.group(1)).upper() if qm else ""
            current_q_title = b_label
            current_banner = ""
            in_product_banner = False
            col_groups = {}
            total_prod_cols = {}
            last_data_row_info = None
            continue

        if tag == "CT":
            c_banner = _norm_text(ws.cell(r, 3).value) or _norm_text(ws.cell(r, 4).value)
            current_banner = c_banner
            in_product_banner = "BANNER B" in c_banner.upper() or "PRODUCT TRIED" in c_banner.upper()
            continue

        if tag in {"CI", "CH"}:
            active_grp = ""
            for c in range(3, ws.max_column + 1):
                v = _norm_text(ws.cell(r, c).value)
                if v:
                    active_grp = v
                if active_grp:
                    prev = col_groups.get(c, "")
                    col_groups[c] = f"{prev} {active_grp}".strip()
            continue

        if tag == "CL":
            total_prod_cols = {}
            for c in range(3, ws.max_column + 1):
                v = _norm_text(ws.cell(r, c).value)
                if not v:
                    continue
                grp = col_groups.get(c, "").upper()
                # Keep only main Total Product Tried columns (Cols C & D), skip subgroup splits ('FIRST', 'PREFERRED', 'NOT PREFERRED')
                is_subgroup = any(bad in grp for bad in ["FIRST", "PREFERRED", "NOT PREFERRED", "AMOUNT", "WATER"])
                if not is_subgroup and ("CODE" in v.upper() or re.search(r"\(\d{3,6}\)", v)):
                    total_prod_cols[c] = _extract_product_code(v)
            continue

        if not current_q_code or not in_product_banner or not total_prod_cols:
            continue

        if tag == "RT":
            for c, prod_code in total_prod_cols.items():
                val = ws.cell(r, c).value
                if val is not None and str(val).strip() != "":
                    records.append(
                        {
                            "sheet": ws.title,
                            "row": r,
                            "col": c,
                            "coord": f"{get_column_letter(c)}{r}",
                            "panel_num": panel_num,
                            "q_code": current_q_code,
                            "q_title": current_q_title,
                            "cat_key": "all respondents",
                            "stat_key": "base",
                            "measure_type": "base",
                            "product_code": prod_code,
                            "is_sig": False,
                            "value": val,
                        }
                    )
            continue

        if tag == "RW":
            # Raw counts row in 'Tables'
            cat_k = _norm_key(b_label)
            stat_k = _norm_stat_key(b_label)
            last_data_row_info = {"cat_key": cat_k, "stat_key": stat_k, "b_label": b_label}
            for c, prod_code in total_prod_cols.items():
                val = ws.cell(r, c).value
                if val is not None and str(val).strip() != "":
                    records.append(
                        {
                            "sheet": ws.title,
                            "row": r,
                            "col": c,
                            "coord": f"{get_column_letter(c)}{r}",
                            "panel_num": panel_num,
                            "q_code": current_q_code,
                            "q_title": current_q_title,
                            "cat_key": cat_k,
                            "stat_key": stat_k,
                            "measure_type": "count",
                            "product_code": prod_code,
                            "is_sig": False,
                            "value": val,
                        }
                    )
            continue

        if tag in {"PV", "RS"}:
            # In 'Tables', PV immediately follows RW and inherits b_label; in 'Percents'/'Markers', PV/RS has b_label in Col B
            eff_label = b_label if b_label else (last_data_row_info["b_label"] if last_data_row_info else "")
            cat_k = _norm_key(eff_label)
            stat_k = _norm_stat_key(eff_label)
            last_data_row_info = {"cat_key": cat_k, "stat_key": stat_k, "b_label": eff_label}
            for c, prod_code in total_prod_cols.items():
                val = ws.cell(r, c).value
                if val is not None and str(val).strip() != "":
                    records.append(
                        {
                            "sheet": ws.title,
                            "row": r,
                            "col": c,
                            "coord": f"{get_column_letter(c)}{r}",
                            "panel_num": panel_num,
                            "q_code": current_q_code,
                            "q_title": current_q_title,
                            "banner_label": current_banner,
                            "in_product_banner": in_product_banner,
                            "cat_key": cat_k,
                            "stat_key": stat_k,
                            "measure_type": "pct",
                            "product_code": prod_code,
                            "is_sig": False,
                            "value": val,
                        }
                    )
            continue

        if tag == "MK" and last_data_row_info is not None:
            cat_k = last_data_row_info["cat_key"]
            stat_k = last_data_row_info["stat_key"]
            for c, prod_code in total_prod_cols.items():
                val = ws.cell(r, c).value
                records.append(
                    {
                        "sheet": ws.title,
                        "row": r,
                        "col": c,
                        "coord": f"{get_column_letter(c)}{r}",
                        "panel_num": panel_num,
                        "q_code": current_q_code,
                        "q_title": current_q_title,
                        "cat_key": cat_k,
                        "stat_key": stat_k,
                        "measure_type": "sig",
                        "product_code": prod_code,
                        "is_sig": True,
                        "value": val,
                    }
                )
            continue

    return records


def _lookup_panel_source(pb: dict[str, Any], rec: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
    """Match a Topline cell record to its exact QPSMR Panel cell across Percents, Markers, and Tables."""
    q_code = rec["q_code"]
    prod_c = rec["product_code"]
    stat_k = rec["stat_key"]
    cat_k = rec["cat_key"]
    m_type = rec["measure_type"]
    is_sig = rec["is_sig"]
    q_label_low = str(rec.get("question_label") or "").lower()

    idx_cat = pb["by_q_cat_prod_type"]
    idx_stat = pb["by_q_stat_prod_type"]

    # Conditional/aftertaste subgroup rows should not falsely match unconditioned main rows
    is_aftertaste_row = ("aftertaste" in q_label_low) or ("aftertaste" in cat_k)

    # 1. Base check ('All respondents' vs 'Total Interviews')
    if stat_k == "base" or m_type == "base":
        if (q_code, "all respondents", prod_c, "base") in idx_cat:
            return idx_cat[(q_code, "all respondents", prod_c, "base")], f"Matched {q_code} Base | Code {prod_c}"
        if pb["any_base_by_prod"].get(prod_c):
            return pb["any_base_by_prod"][prod_c], f"Matched Panel Base | Code {prod_c}"
        return None, ""

    # 2. Exact category match (used for Category Topline sheets: PREFERENCE, OVERALL LIKING, PURCHASE INTENTION)
    wants_product_tried = "product tried" in str(rec.get("banner_path") or "").lower()
    all_cat_map = pb.get("by_q_cat_prod_type_all") or {k: [v] for k, v in idx_cat.items()}

    def _pick_banner_aligned(cands: list[dict[str, Any]]) -> dict[str, Any]:
        if not cands:
            return {}
        if wants_product_tried:
            pt = [x for x in cands if x.get("in_product_banner")]
            if pt:
                return pt[0]
        return cands[0]

    # 2. Exact category match (used for Category Topline sheets: PREFERENCE, OVERALL LIKING, PURCHASE INTENTION)
    if cat_k and (q_code, cat_k, prod_c, m_type) in all_cat_map:
        chosen = _pick_banner_aligned(all_cat_map[(q_code, cat_k, prod_c, m_type)])
        if chosen:
            return chosen, f"Matched {q_code} | {cat_k} | Code {prod_c}"

    # 3. Map Matrix summary stats (topbox, top2box, mean, jar buckets) to Panel category/summary rows
    stat_aliases: dict[str, list[str]] = {
        "topbox": ["like extremely", "definitely would buy", "very much", "top box"],
        "top2box": ["top 2 box net", "top 2 box", "top2box"],
        "bottom2box": ["bottom 2 box net", "bottom 2 box", "bottom2box"],
        "mean": ["mean score", "mean"],
        "jar_4_5": ["much somewhat too strong 4 5", "much somewhat too much 4 5", "much somewhat too dark 4 5", "too strong 4 5", "4 5", "4-5"],
        "jar_3": ["just right 3", "just right"],
        "jar_1_2": ["much somewhat too weak 1 2", "much somewhat too little 1 2", "much somewhat too light 1 2", "too weak 1 2", "1 2", "1-2"],
    }

    target_type = "sig" if is_sig else m_type
    if stat_k in stat_aliases:
        for alias in stat_aliases[stat_k]:
            norm_alias = _norm_key(alias)
            if (q_code, norm_alias, prod_c, target_type) in idx_cat:
                return idx_cat[(q_code, norm_alias, prod_c, target_type)], f"Matched {q_code} | {stat_k} ({alias}) | Code {prod_c}"

        # Collect scored candidates across all records for the same question, product, and measure type
        jar_matches: list[tuple[int, dict[str, Any], str]] = []
        for (k_q, k_cat, k_prod, k_mt), cands in all_cat_map.items():
          for cand in cands:
            if k_q != q_code or k_prod != prod_c or k_mt != target_type:
                continue
            k_cat_sp = f" {k_cat} "
            banner_bonus = 2 if (wants_product_tried and cand.get("in_product_banner")) else 0
            try:
                nz_bonus = 1 if abs(float(cand.get("value") or 0)) > 1e-9 else 0
            except (TypeError, ValueError):
                nz_bonus = 0
            if stat_k == "jar_4_5" and (" 4 5 " in k_cat_sp or "4-5" in k_cat or "too strong" in k_cat or "too much" in k_cat):
                score = 2 if (" 4 5 " in k_cat_sp or "4-5" in k_cat) else 1
                jar_matches.append((score * 10 + banner_bonus + nz_bonus, cand, f"Matched {q_code} | JAR (4-5) [{k_cat}] | Code {prod_c}"))
            elif stat_k == "jar_3" and ("just right" in k_cat or k_cat == "3" or " 3 " in k_cat_sp):
                score = 2 if "just right" in k_cat else 1
                jar_matches.append((score * 10 + banner_bonus + nz_bonus, cand, f"Matched {q_code} | JAR (3) [{k_cat}] | Code {prod_c}"))
            elif stat_k == "jar_1_2" and (" 1 2 " in k_cat_sp or "1-2" in k_cat or "too weak" in k_cat or "too little" in k_cat):
                score = 2 if (" 1 2 " in k_cat_sp or "1-2" in k_cat) else 1
                jar_matches.append((score * 10 + banner_bonus + nz_bonus, cand, f"Matched {q_code} | JAR (1-2) [{k_cat}] | Code {prod_c}"))

        if jar_matches:
            jar_matches.sort(key=lambda item: item[0], reverse=True)
            top_score, best_cand, best_basis = jar_matches[0]
            raw_t = rec.get("value")
            if _is_number(raw_t) and _is_number(best_cand.get("value")):
                diff_best = abs(float(raw_t) - float(best_cand["value"]))
                if diff_best > 1e-8:
                    same_tier = [c for sc, c, _ in jar_matches if sc == top_score]
                    if len(same_tier) >= 2:
                        try:
                            summed = sum(float(c["value"]) for c in same_tier if _is_number(c.get("value")))
                            if abs(float(raw_t) - summed) <= 1e-8:
                                coords = "+".join(c["coord"] for c in same_tier)
                                summed_cand = dict(best_cand)
                                summed_cand["value"] = summed
                                summed_cand["coord"] = coords
                                return summed_cand, f"{best_basis} [summed {coords}]"
                        except (TypeError, ValueError):
                            pass
            return best_cand, best_basis

    if (q_code, stat_k, prod_c, target_type) in idx_stat:
        return idx_stat[(q_code, stat_k, prod_c, target_type)], f"Matched {q_code} | {stat_k} | Code {prod_c}"

    # Fallback when q_code is blank: only for non-aftertaste category/subgroup rows with exact/strong match
    if cat_k and not is_aftertaste_row:
        for mt_try in (target_type, m_type):
            for (k_q, k_cat, k_prod, k_mt), cand in idx_cat.items():
                if k_prod == prod_c and k_mt == mt_try and k_cat == cat_k:
                    return cand, f"Matched Subgroup/Cat {k_q or '?'} | {k_cat} ({mt_try}) | Code {prod_c}"

    return None, ""


ALLOWED_HEDONIC_STATS = {"topbox", "top2box", "mean"}
ALLOWED_JAR_STATS = {"jar_4_5", "jar_3", "jar_1_2"}
ALLOWED_V13_STATS = ALLOWED_HEDONIC_STATS | ALLOWED_JAR_STATS

def _is_v13_in_scope(sheet_name: str, q_code: str, cat_key: str, stat_key: str, measure_type: str) -> bool:
    """Enforce BR-DP-002 v1.3: ONLY Hedonics (Top Box, Top 2 Box, Mean) and Just Right (4-5, 3, 1-2)."""
    if measure_type != "pct":
        return False
    s_norm = (sheet_name or "").strip().lower()
    # Exclude Preference and Purchase Intention sheets
    if any(excl in s_norm for excl in ["preference", "purchase"]):
        return False
    # Standalone Overall Liking sheet or Hedonics / Just Right sheets
    if "just right" in s_norm or "jar" in s_norm:
        return stat_key in ALLOWED_JAR_STATS
    if "hedonic" in s_norm or "liking" in s_norm:
        return stat_key in ALLOWED_HEDONIC_STATS
    return stat_key in ALLOWED_V13_STATS


def execute_topline_reconciliation(
    input_files: list[tuple[str, bytes]],
    output_dir: Path | None = None,
) -> dict[str, Any]:
    out_base = output_dir or Path("storage/outputs")
    out_base.mkdir(parents=True, exist_ok=True)

    xlsx_files = [(fn, raw) for fn, raw in input_files if Path(fn).suffix.lower() in {".xlsx", ".xlsm"}]
    if not xlsx_files:
        raise ValueError("BR-DP-002 requires XLSX workbooks.")

    manifest: list[dict[str, Any]] = []
    topline_entry: dict[str, Any] | None = None
    panel_entries: list[dict[str, Any]] = []

    for fn, raw in xlsx_files:
        sha = hashlib.sha256(raw).hexdigest()[:16]
        wb_val = openpyxl.load_workbook(BytesIO(raw), data_only=True)
        role, panel_num = _classify_workbook_role(fn, wb_val)
        entry = {
            "file_name": fn,
            "raw_bytes": raw,
            "sha256_prefix": sha,
            "role": role,
            "panel_num": panel_num,
            "sheets": wb_val.sheetnames,
            "wb_val": wb_val,
        }
        manifest.append(entry)
        if role == "TOPLINE" and topline_entry is None:
            topline_entry = entry
        elif role == "PANEL":
            panel_entries.append(entry)

    if topline_entry is None and len(manifest) >= 2:
        topline_entry = manifest[0]
        panel_entries = manifest[1:]

    if topline_entry is None or not panel_entries:
        raise ValueError("BR-DP-002 requires 1 Topline XLSX and at least 1 Panel XLSX workbook.")

    panel_entries.sort(key=lambda p: (p["panel_num"] or 999, p["file_name"]))
    panel_by_num: dict[int, dict[str, Any]] = {}

    for idx_p, p in enumerate(panel_entries, start=1):
        p_num = p["panel_num"] if p["panel_num"] is not None else idx_p
        p["panel_num"] = p_num

        by_q_cat_prod_type: dict[tuple[str, str, str, str], dict[str, Any]] = {}
        by_q_cat_prod_type_all: dict[tuple[str, str, str, str], list[dict[str, Any]]] = {}
        by_q_stat_prod_type: dict[tuple[str, str, str, str], dict[str, Any]] = {}
        any_base_by_prod: dict[str, dict[str, Any]] = {}

        # Priority: Percents (pct) -> Markers (sig) -> Tables (count + fallback pct/sig)
        ordered_sheets = [s for s in p["sheets"] if s.strip().lower() != "contents"]
        ordered_sheets.sort(
            key=lambda s: 0 if s.strip().lower() == "percents" else (1 if s.strip().lower() == "markers" else 2)
        )

        for s_name in ordered_sheets:
            recs = _parse_qpsmr_panel_sheet(p["wb_val"][s_name], panel_num=p_num, sheet_role=s_name.strip().lower())
            for rec in recs:
                k_cat = (rec["q_code"], rec["cat_key"], rec["product_code"], rec["measure_type"])
                by_q_cat_prod_type_all.setdefault(k_cat, []).append(rec)
                if k_cat not in by_q_cat_prod_type:
                    by_q_cat_prod_type[k_cat] = rec
                k_stat = (rec["q_code"], rec["stat_key"], rec["product_code"], rec["measure_type"])
                if k_stat not in by_q_stat_prod_type:
                    by_q_stat_prod_type[k_stat] = rec
                if rec["measure_type"] == "base" and rec["product_code"] not in any_base_by_prod:
                    any_base_by_prod[rec["product_code"]] = rec

        panel_by_num[p_num] = {
            "entry": p,
            "by_q_cat_prod_type": by_q_cat_prod_type,
            "by_q_cat_prod_type_all": by_q_cat_prod_type_all,
            "by_q_stat_prod_type": by_q_stat_prod_type,
            "any_base_by_prod": any_base_by_prod,
        }

    wb_out = openpyxl.load_workbook(BytesIO(topline_entry["raw_bytes"]), data_only=False)
    wb_top_val = topline_entry["wb_val"]

    ledger: list[dict[str, Any]] = []
    check_seq = 0
    sheets_checked: list[str] = []
    total_excluded = 0

    for s_name in wb_top_val.sheetnames:
        ws_val = wb_top_val[s_name]
        ws_out = wb_out[s_name]
        parsed_top = _parse_topline_sheet(ws_val)
        total_excluded += parsed_top["excluded_count"]
        if not parsed_top["records"]:
            continue
        sheets_checked.append(s_name)

        max_col = ws_out.max_column
        for m_range in ws_out.merged_cells.ranges:
            if m_range.max_col > max_col:
                max_col = m_range.max_col
        append_col = max_col + 2

        col_groups: list[tuple[int | None, str, str]] = []
        seen_groups: set[tuple[int | None, str, str]] = set()
        for rec in parsed_top["records"]:
            grp = (rec["panel_num"], rec["product_code"], rec["stat_key"])
            if grp not in seen_groups:
                seen_groups.add(grp)
                col_groups.append(grp)

        group_offsets: dict[tuple[int | None, str, str], tuple[int, int]] = {}
        for g_idx, grp in enumerate(col_groups):
            p_num, prod_c, stat_k = grp
            snap_c = append_col + (g_idx * 2)
            chk_c = snap_c + 1
            group_offsets[grp] = (snap_c, chk_c)

            p_lbl = f"Panel {p_num}" if p_num is not None else "Panel ?"
            stat_lbl = stat_k if stat_k else "Category"
            h1 = ws_out.cell(1, snap_c, f"{p_lbl} | Code {prod_c} | {stat_lbl} Snapshot")
            h2 = ws_out.cell(1, chk_c, f"{p_lbl} | Code {prod_c} | {stat_lbl} Check")
            for hc in (h1, h2):
                hc.fill = FILL_HEADER
                hc.font = FONT_HEADER
                hc.alignment = Alignment(wrap_text=True)
            ws_out.column_dimensions[get_column_letter(snap_c)].width = 18
            ws_out.column_dimensions[get_column_letter(chk_c)].width = 18

        for rec in parsed_top["records"]:
            if not _is_v13_in_scope(
                s_name,
                rec.get("q_code", ""),
                rec.get("cat_key", ""),
                rec.get("stat_key", ""),
                rec.get("measure_type", ""),
            ):
                total_excluded += 1
                continue
            check_seq += 1
            check_id = f"CHK-{check_seq:04d}"
            t_val = rec["value"]
            t_coord = rec["coord"]
            t_row = rec["row"]
            p_num = rec["panel_num"]
            prod_c = rec["product_code"]
            stat_k = rec["stat_key"]
            is_sig = rec["is_sig"]

            snap_c, chk_c = group_offsets[(p_num, prod_c, stat_k)]
            snap_coord = f"{get_column_letter(snap_c)}{t_row}"
            chk_coord = f"{get_column_letter(chk_c)}{t_row}"

            matched_src: dict[str, Any] | None = None
            matched_file = ""
            match_basis = ""

            if p_num in panel_by_num:
                pb = panel_by_num[p_num]
                matched_file = pb["entry"]["file_name"]
                matched_src, match_basis = _lookup_panel_source(pb, rec)

            if matched_src is None:
                outcome = "REVIEW REQUIRED"
                diff_val = None
                rule = "UNMAPPED_ROUTE"
                reason = f"No unique source cell in Panel {p_num} for [Q={rec['q_code']} | Cat={rec['cat_key']} | Stat={stat_k} | Type={rec['measure_type']} | Code={prod_c}]"
                ws_out.cell(t_row, snap_c, "UNMAPPED")
                c_cell = ws_out.cell(t_row, chk_c, "REVIEW REQUIRED")
                c_cell.fill = FILL_REVIEW
                c_cell.font = FONT_REVIEW
                src_sheet = ""
                src_coord = ""
                s_val = None
            else:
                s_val = matched_src["value"]
                src_sheet = matched_src["sheet"]
                src_coord = matched_src["coord"]
                ws_out.cell(t_row, snap_c, s_val)

                t_blank = t_val is None or str(t_val).strip() == ""
                s_blank = s_val is None or str(s_val).strip() == ""

                if is_sig and t_blank and s_blank:
                    diff_val = None
                    outcome = "TRUE"
                    rule = "OPTIONAL_MARKER_BOTH_BLANK"
                    reason = f"{match_basis} (both markers empty)"
                    ws_out.cell(t_row, chk_c, f'=IF(AND(ISBLANK({t_coord}),ISBLANK({snap_coord})),TRUE,IF(OR(ISBLANK({t_coord}),ISBLANK({snap_coord})),FALSE,EXACT({t_coord},{snap_coord})))')
                elif is_sig and (t_blank != s_blank):
                    diff_val = None
                    outcome = "FALSE"
                    rule = "OPTIONAL_MARKER_MISMATCH"
                    reason = f"Significance marker mismatch: {t_val!r} vs {s_val!r}"
                    chk_cell = ws_out.cell(t_row, chk_c, f'=IF(AND(ISBLANK({t_coord}),ISBLANK({snap_coord})),TRUE,IF(OR(ISBLANK({t_coord}),ISBLANK({snap_coord})),FALSE,EXACT({t_coord},{snap_coord})))')
                    chk_cell.fill = FILL_FALSE
                    chk_cell.font = FONT_FALSE
                elif _is_number(t_val) and _is_number(s_val):
                    diff_val = float(t_val) - float(s_val)
                    is_true = abs(diff_val) <= 1e-8
                    outcome = "TRUE" if is_true else "FALSE"
                    rule = "NUMERIC_ABS_1E-8"
                    reason = match_basis if is_true else f"Numeric mismatch: diff={diff_val:.10g} ({t_val} vs {s_val})"
                    chk_cell = ws_out.cell(t_row, chk_c, f"=IF(AND(ISNUMBER({t_coord}),ISNUMBER({snap_coord})),ABS({t_coord}-{snap_coord})<=1E-8,FALSE)")
                    if not is_true:
                        chk_cell.fill = FILL_FALSE
                        chk_cell.font = FONT_FALSE
                elif isinstance(t_val, str) and isinstance(s_val, str):
                    diff_val = None
                    is_true = (t_val == s_val) if is_sig else (t_val.strip() == s_val.strip())
                    outcome = "TRUE" if is_true else "FALSE"
                    rule = "EXACT_CASE_SENSITIVE"
                    reason = match_basis if is_true else f"Case-sensitive mismatch: {t_val!r} != {s_val!r}"
                    chk_cell = ws_out.cell(t_row, chk_c, f"=IF(AND(ISTEXT({t_coord}),ISTEXT({snap_coord})),EXACT({t_coord},{snap_coord}),FALSE)")
                    if not is_true:
                        chk_cell.fill = FILL_FALSE
                        chk_cell.font = FONT_FALSE
                else:
                    diff_val = None
                    outcome = "FALSE"
                    rule = "TYPE_OR_MISSING_MISMATCH"
                    reason = f"Type mismatch: {t_val!r} vs {s_val!r}"
                    chk_cell = ws_out.cell(t_row, chk_c, f'=EXACT(TEXT({t_coord},"@"),TEXT({snap_coord},"@"))')
                    chk_cell.fill = FILL_FALSE
                    chk_cell.font = FONT_FALSE

            ledger.append(
                {
                    "check_id": check_id,
                    "target_file": topline_entry["file_name"],
                    "target_sheet": s_name,
                    "target_cell": t_coord,
                    "question": rec["q_code"] or rec["question_label"],
                    "panel": p_num if p_num is not None else "UNKNOWN",
                    "product_code": prod_c,
                    "stat_key": stat_k or rec["cat_key"],
                    "measure_type": rec["measure_type"],
                    "is_sig": is_sig,
                    "banner_path": rec["banner_path"],
                    "source_file": matched_file,
                    "source_sheet": src_sheet,
                    "source_cell": src_coord,
                    "raw_target": t_val,
                    "raw_source": s_val,
                    "difference": diff_val,
                    "rule": rule,
                    "snapshot_cell": snap_coord,
                    "check_cell": chk_coord,
                    "outcome": outcome,
                    "reason": reason,
                }
            )

    total_r = len(ledger)
    count_t = sum(1 for x in ledger if x["outcome"] == "TRUE")
    count_f = sum(1 for x in ledger if x["outcome"] == "FALSE")
    count_u = sum(1 for x in ledger if x["outcome"] == "REVIEW REQUIRED")
    count_n = sum(1 for x in ledger if x["outcome"] == "NOT EXECUTED")

    if total_r == 0:
        match_status = "NOT EXECUTED"
        run_mode = "DIAGNOSTIC"
    elif count_f > 0:
        match_status = "FAIL"
        run_mode = "FULL" if count_u == 0 else "DIAGNOSTIC"
    elif count_u > 0 or count_n > 0:
        match_status = "REVIEW REQUIRED"
        run_mode = "DIAGNOSTIC"
    else:
        match_status = "PASS"
        run_mode = "FULL"

    for existing_name in ("CHECK RESULTS", "CHECK DETAIL", "CHECK RESULTS_BR_DP_002", "CHECK DETAIL_BR_DP_002"):
        if existing_name in wb_out.sheetnames:
            del wb_out[existing_name]
    results_sheet_name = "CHECK RESULTS"
    detail_sheet_name = "CHECK DETAIL"

    ws_res = wb_out.create_sheet(title=results_sheet_name)
    summary_rows = [
        ("Process", "BR-DP-002 (v1.3)"),
        ("Run Timestamp", datetime.now().isoformat(timespec="seconds")),
        ("Run Mode", run_mode),
        ("Topline Match Status", match_status),
        ("Topline Workbook", f"{topline_entry['file_name']} (sha256:{topline_entry['sha256_prefix']})"),
        ("Panel Workbooks", ", ".join(f"{p['file_name']} (sha256:{p['sha256_prefix']})" for p in panel_entries)),
        ("Sheets Checked", ", ".join(sheets_checked)),
        ("Required Checks (R)", total_r),
        ("Evaluated (T + F)", count_t + count_f),
        ("TRUE (T)", count_t),
        ("FALSE (F)", count_f),
        ("Unresolved / Review Required (U)", count_u),
        ("Not Executed (N)", count_n),
        ("Excluded Non-Data (E)", total_excluded),
        ("Formula Cache Note", "Snapshot outcomes computed deterministically in Python; Excel live formulas written for workbook recalculation."),
    ]
    for r_i, (k, v) in enumerate(summary_rows, start=1):
        c1 = ws_res.cell(r_i, 1, k)
        c1.font = Font(bold=True)
        ws_res.cell(r_i, 2, str(v))
    ws_res.column_dimensions["A"].width = 34
    ws_res.column_dimensions["B"].width = 72

    ws_det = wb_out.create_sheet(title=detail_sheet_name)
    if ledger:
        det_headers = list(ledger[0].keys())
        for c_i, h in enumerate(det_headers, start=1):
            hc = ws_det.cell(1, c_i, h)
            hc.fill = FILL_HEADER
            hc.font = FONT_HEADER
            ws_det.column_dimensions[get_column_letter(c_i)].width = 20
        for r_i, item in enumerate(ledger, start=2):
            for c_i, h in enumerate(det_headers, start=1):
                cell = ws_det.cell(r_i, c_i, item[h])
                if h == "outcome":
                    if item[h] == "FALSE":
                        cell.fill = FILL_FALSE
                        cell.font = FONT_FALSE
                    elif item[h] == "REVIEW REQUIRED":
                        cell.fill = FILL_REVIEW
                        cell.font = FONT_REVIEW

    run_stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    proj_stem = re.sub(r"[^A-Za-z0-9_-]+", "_", Path(topline_entry["file_name"]).stem).strip("_") or "Project"
    out_file_name = f"{proj_stem}_Topline_Checking_{run_stamp}.xlsx"
    run_dir = out_base / f"RUN_DP002_{run_stamp}"
    run_dir.mkdir(parents=True, exist_ok=True)
    run_out_path = run_dir / out_file_name
    flat_out_path = out_base / out_file_name

    wb_out.save(run_out_path)
    wb_out.save(flat_out_path)

    wb_verify = openpyxl.load_workbook(run_out_path, data_only=False)
    qc09_ok = (
        all(orig in wb_verify.sheetnames for orig in wb_top_val.sheetnames)
        and results_sheet_name in wb_verify.sheetnames
        and detail_sheet_name in wb_verify.sheetnames
    )
    export_status = "VERIFIED" if qc09_ok else "FAILED"
    proc_qa = "PASS" if (qc09_ok and total_r == (count_t + count_f + count_u + count_n) and total_r > 0) else "REVIEW REQUIRED"

    discrepancies = [x for x in ledger if x["outcome"] in {"FALSE", "REVIEW REQUIRED"}]
    disc_lines = [
        f"{d['check_id']} [{d['outcome']}] {d['target_sheet']}!{d['target_cell']} vs {d['source_file']}!{d['source_sheet']}!{d['source_cell']}: {d['reason']}"
        for d in discrepancies[:20]
    ]
    if len(discrepancies) > 20:
        disc_lines.append(f"... plus {len(discrepancies) - 20} additional discrepancy/review item(s) in '{detail_sheet_name}'.")

    report_text = "\n".join(
        [
            "Process: BR-DP-002",
            f"Run mode: {run_mode}",
            f"Procedure QA: {proc_qa}",
            f"Topline match status: {match_status}",
            f"Export status: {export_status}",
            f"Topline: {topline_entry['file_name']}",
            f"Individual panels: {', '.join(p['file_name'] for p in panel_entries)}",
            f"Sheets checked: {len(sheets_checked)} ({', '.join(sheets_checked)})",
            f"Required checks: {total_r}",
            f"Evaluated: {count_t + count_f}",
            f"TRUE: {count_t}",
            f"FALSE: {count_f}",
            f"Unresolved: {count_u}",
            f"Not executed: {count_n}",
            f"Excluded non-data: {total_excluded}",
            "Formula calculation: independently computed (Excel formula cache pending desktop Excel open)",
            f"Key discrepancies: {'; '.join(disc_lines) if disc_lines else 'None'}",
            f"Output: {str(run_out_path)}",
        ]
    )

    (run_dir / "PROCESSING_LOG.txt").write_text(report_text + "\n", encoding="utf-8")

    return {
        "artifact_file": out_file_name,
        "qa": {
            "process": "BR-DP-002",
            "run_mode": run_mode,
            "procedure_qa": proc_qa,
            "match_status": match_status,
            "export_status": export_status,
            "required": total_r,
            "true": count_t,
            "false": count_f,
            "unresolved": count_u,
            "not_executed": count_n,
            "excluded": total_excluded,
        },
        "report_text": report_text,
    }
