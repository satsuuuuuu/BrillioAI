from app.skills.showcard_engine import execute_showcard_skill
import os
import json
import re
from datetime import datetime
from io import BytesIO
from pathlib import Path
from typing import Any

import pandas as pd
from docx import Document as DocxDocument
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.file_reader import (
    _read_delimited_bytes,
    format_inspection_for_llm,
    inspect_uploaded_file,
)
from app.ai.ollama_client import generate_chat_response, get_embedding, stream_chat_response
from app.skills.qpsmr_engine import execute_qpsmr_preparation
from app.skills.topline_engine import execute_topline_reconciliation
from app.skills.zero_skip_engine import (
    build_document_manifest,
    iter_zero_skip_map_pass,
    run_zero_skip_on_bytes,
    run_zero_skip_reduce_pass,
)


def _clean_locator(val: str) -> str:
    s = str(val or "").strip()
    if not s:
        return ""
    s = re.sub(r"(:(?:[pt]_\d+|c\d+))\1+", r"\1", s)
    s = re.sub(r"(?::c\d+)+$", "", s)
    return s



def strip_thinking_blocks(text: str) -> str:
    if not text:
        return ""
    cleaned = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL | re.IGNORECASE)
    return cleaned.strip()


class StreamingThinkStripper:
    """Safely strips <think>...</think> blocks even when tags span chunks."""

    _OPEN = "<think>"
    _CLOSE = "</think>"

    def __init__(self) -> None:
        self._buf = ""
        self._in_think = False

    def feed(self, chunk: str) -> str:
        if not chunk:
            return ""
        self._buf += chunk
        out: list[str] = []

        while self._buf:
            if not self._in_think:
                idx = self._buf.lower().find(self._OPEN)
                if idx == -1:
                    # Hold back possible partial "<think>" prefix at tail
                    keep = min(len(self._buf), len(self._OPEN) - 1)
                    if keep > 0 and "<" in self._buf[-keep:]:
                        cut = self._buf.rfind("<")
                        out.append(self._buf[:cut])
                        self._buf = self._buf[cut:]
                        break
                    out.append(self._buf)
                    self._buf = ""
                    break
                out.append(self._buf[:idx])
                self._buf = self._buf[idx + len(self._OPEN):]
                self._in_think = True
            else:
                end_idx = self._buf.lower().find(self._CLOSE)
                if end_idx == -1:
                    keep = min(len(self._buf), len(self._CLOSE) - 1)
                    if keep > 0 and "<" in self._buf[-keep:]:
                        self._buf = self._buf[self._buf.rfind("<"):]
                    else:
                        self._buf = ""
                    break
                self._buf = self._buf[end_idx + len(self._CLOSE):]
                self._in_think = False

        return "".join(out)

    def flush(self) -> str:
        rem = "" if self._in_think else self._buf
        self._buf = ""
        self._in_think = False
        return strip_thinking_blocks(rem)


def is_context_length_error(err: Exception | str) -> bool:
    msg = str(err).lower()
    return any(k in msg for k in (
        "context length",
        "exceeds the available context",
        "num_ctx",
        "prompt too long",
        "400",
    ))


ZERO_SKIP_EXTS = {".docx", ".xlsx", ".xlsm", ".pdf"}

DEFAULT_SYSTEM_PROMPT = """You are Brillio AI Companion, the internal assistant for Brillio Research.
Follow these rules strictly on every response:
1. Ground answers in the attached file data and reference notes provided in the prompt.
2. Never invent or guess missing values, real respondent IDs, audited figures, or official SOP rules as if they came from source files. However, when the user explicitly asks for sample, mock, dummy, or illustrative data (such as a sample rotation table), generate a clear sample right away and note any placeholder assumptions in one brief line.
3. Speak naturally and directly as a helpful teammate?never say "Based on the provided reference notes", "Based on the provided Knowledge Base Context", or print "Source: [SOP: ...]" tags unless explicitly asked where a rule came from. Use **double asterisks** for bold emphasis.
4. Keep responses concise, structured, and actionable for Research, Data Processing (QPSMR), Field Operations, QC, IT, and Admin teams."""

DP_INSTRUCTIONS_ROOT = Path("storage/knowledge_base/data_processing/instructions")
OUTPUTS_DIR = Path("storage/outputs")
OUTPUTS_DIR.mkdir(parents=True, exist_ok=True)


def _load_dp_process_control() -> str:
    if not DP_INSTRUCTIONS_ROOT.exists():
        return ""
    for match in sorted(DP_INSTRUCTIONS_ROOT.rglob("00_PROCESS_CONTROL.md")):
        if match.is_file():
            return match.read_text(encoding="utf-8", errors="replace").strip()
    return ""


def _load_br_dp_002_bundle() -> dict[str, str]:
    bundle = {"trigger": "", "control": "", "full_sop": ""}
    if not DP_INSTRUCTIONS_ROOT.exists():
        return bundle
    trigger_file = None
    for match in sorted(DP_INSTRUCTIONS_ROOT.rglob("TRIGGER.md")):
        txt = match.read_text(encoding="utf-8", errors="replace").strip()
        if "BR-DP-002" in txt or "topline" in txt.lower():
            trigger_file = match
            bundle["trigger"] = txt
            break
    sop_dir = trigger_file.parent if trigger_file else DP_INSTRUCTIONS_ROOT
    parts: list[str] = []
    for fname in ("00_PROCESS_CONTROL.md", "01_HEDONICS.md", "02_JUST_RIGHT.md", "03_COMPARE_AND_REPORT.md"):
        fpath = sop_dir / fname
        if fpath.is_file():
            content = fpath.read_text(encoding="utf-8", errors="replace").strip()
            if fname == "00_PROCESS_CONTROL.md":
                bundle["control"] = content
            parts.append(f"[{fname}]\n{content}")
    bundle["full_sop"] = "\n\n---\n\n".join(parts)
    return bundle


def _is_explanation_only_request(user_request: str, has_files: bool) -> bool:
    if has_files:
        return False
    q = user_request.strip().lower()
    explain_cues = (
        "explain", "how does", "how do", "what is", "what are",
        "when to use", "rules for", "procedure for", "tell me about",
    )
    dp002_cues = ("br-dp-002", "topline", "panel table", "just right", "hedonic", "true/false checking")
    return any(c in q for c in explain_cues) and any(d in q for d in dp002_cues)


def _load_dataframe(file_name: str, raw_bytes: bytes, sheet_name: str | None = None) -> pd.DataFrame:
    ext = Path(file_name).suffix.lower()
    if ext in {".xlsx", ".xlsm", ".xls"}:
        return pd.read_excel(BytesIO(raw_bytes), sheet_name=sheet_name or 0, engine="openpyxl")
    if ext in {".csv", ".tsv"}:
        df, _, _ = _read_delimited_bytes(raw_bytes, default_sep="\t" if ext == ".tsv" else ",")
        return df
    raise ValueError(f"Tabular operations require CSV, TSV, or Excel files (got '{ext}').")


def _extract_json_block(raw_text: str) -> dict[str, Any]:
    cleaned = raw_text.strip()
    fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", cleaned, flags=re.DOTALL)
    if fence:
        cleaned = fence.group(1)
    else:
        brace = re.search(r"(\{.*\})", cleaned, flags=re.DOTALL)
        if brace:
            cleaned = brace.group(1)
    return json.loads(cleaned)


def _match_column(df: pd.DataFrame, col_name: str) -> str:
    if col_name in df.columns:
        return col_name
    lower_map = {str(c).strip().lower(): str(c) for c in df.columns}
    key = str(col_name).strip().lower()
    if key in lower_map:
        return lower_map[key]
    raise ValueError(f"Column '{col_name}' not found. Available columns: {list(df.columns)}")


def _apply_tabular_operations(
    df: pd.DataFrame,
    operations: list[dict[str, Any]],
) -> tuple[pd.DataFrame, list[str]]:
    working = df.copy()
    executed_steps: list[str] = []

    for step in operations:
        action = str(step.get("action", "")).strip().lower()
        if action == "drop_duplicates":
            subset_raw = step.get("columns")
            subset = [_match_column(working, c) for c in subset_raw] if subset_raw else None
            before = len(working)
            working = working.drop_duplicates(subset=subset)
            executed_steps.append(f"Removed {before - len(working)} duplicate rows ({len(working)} remaining).")
        elif action == "filter":
            col = _match_column(working, step["column"])
            op = str(step.get("op", "==")).strip().lower()
            val = step.get("value")
            series = working[col]
            if op in {"==", "equals"}:
                if pd.api.types.is_numeric_dtype(series):
                    working = working[series == float(val)]
                else:
                    working = working[series.astype(str).str.strip().str.lower() == str(val).strip().lower()]
            elif op == "contains":
                working = working[series.astype(str).str.contains(str(val), case=False, na=False)]
            elif op == "not_null":
                working = working[series.notna()]
            executed_steps.append(f"Filtered '{col}' ({op} {val!r}) -> {len(working)} rows.")
        elif action == "sort":
            col = _match_column(working, step["column"])
            ascending = bool(step.get("ascending", True))
            working = working.sort_values(by=col, ascending=ascending, na_position="last")
            executed_steps.append(f"Sorted by '{col}'.")
        elif action == "select_columns":
            cols = [_match_column(working, c) for c in step.get("columns", [])]
            if cols:
                working = working[cols]
                executed_steps.append(f"Selected columns: {', '.join(cols)}.")
        elif action == "drop_columns":
            cols = [_match_column(working, c) for c in step.get("columns", [])]
            if cols:
                working = working.drop(columns=cols)
                executed_steps.append(f"Dropped columns: {', '.join(cols)}.")

    return working.reset_index(drop=True), executed_steps


def _save_dataframe_artifact(df: pd.DataFrame, base_stem: str, fmt: str) -> str:
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    safe_stem = re.sub(r"[^A-Za-z0-9_-]+", "_", base_stem).strip("_") or "dataset"
    ext = "xlsx" if fmt in {"xlsx", "excel"} else "csv"
    out_name = f"{safe_stem}_{timestamp}.{ext}"
    out_path = OUTPUTS_DIR / out_name
    if ext == "xlsx":
        with pd.ExcelWriter(out_path, engine="openpyxl") as writer:
            df.to_excel(writer, sheet_name="Processed_Data", index=False)
    else:
        df.to_csv(out_path, index=False, encoding="utf-8-sig")
    return out_name


def _clean_generated_doc_markdown(text: str) -> str:
    if not text:
        return ""
    cleaned = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL | re.IGNORECASE)
    cleaned = re.sub(r"<thought>.*?</thought>", "", cleaned, flags=re.DOTALL | re.IGNORECASE)
    if "Thinking Process:" in cleaned:
        marker = re.search(r"(?im)^\s*(?:#+\s*)?(?:title:|brillio ai companion)\b", cleaned)
        if marker:
            cleaned = cleaned[marker.start():]
    return cleaned.strip()


def _save_document_artifact(title: str, body_markdown: str, fmt: str) -> str:
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    safe_stem = re.sub(r"[^A-Za-z0-9_-]+", "_", title).strip("_")[:40] or "brillio_doc"
    ext = "docx" if fmt in {"docx", "word"} else "md"
    out_name = f"{safe_stem}_{timestamp}.{ext}"
    out_path = OUTPUTS_DIR / out_name
    if ext == "docx":
        doc = DocxDocument()
        doc.add_heading(title, level=1)
        for line in body_markdown.splitlines():
            stripped = line.strip()
            if stripped:
                doc.add_paragraph(stripped)
        doc.save(out_path)
    else:
        out_path.write_text(f"# {title}\n\n{body_markdown}\n", encoding="utf-8")
    return out_name


async def _run_zero_skip_bundle(
    files_list: list[tuple[str, bytes]],
    user_request: str,
) -> tuple[list[dict[str, Any]], str]:
    results: list[dict[str, Any]] = []
    for fn, raw in files_list:
        if Path(fn).suffix.lower() not in ZERO_SKIP_EXTS:
            continue
        res = await run_zero_skip_on_bytes(
            file_name=fn,
            raw_bytes=raw,
            extraction_goal=user_request,
            synthesis_goal=f"Consolidate zero-skip findings for '{fn}' regarding: {user_request}",
        )
        results.append(res)

    if not results:
        return [], ""

    formatted = "\n\n---\n\n".join(
        f"[Zero-Skip Result: {r.get('file_name')}]\n{json.dumps({'coverage': r.get('coverage'), 'reduced': r.get('reduced'), 'review_flags': r.get('review_flags')}, ensure_ascii=False, default=str)[:8000]}"
        for r in results
    )
    return results, formatted


async def _retrieve_kb_context(
    db: AsyncSession,
    query_text: str,
    department_code: str | None = None,
    top_k: int = 5,
) -> tuple[str, list[str]]:
    q_vec = await get_embedding(query_text)
    vec_literal = "[" + ",".join(f"{x:.8f}" for x in q_vec) + "]"

    where_clauses = ["d.is_approved = TRUE"]
    params: dict[str, Any] = {"qvec": vec_literal, "k": top_k}
    if department_code:
        where_clauses.append("d.department_code = :dept")
        params["dept"] = department_code.strip().lower()

    where_sql = "WHERE " + " AND ".join(where_clauses)
    sql = text(
        f"""
        SELECT
            d.id AS document_id,
            d.title,
            d.department_code,
            c.content AS chunk_content,
            1 - (c.embedding <=> CAST(:qvec AS vector)) AS similarity
        FROM document_chunks c
        JOIN documents d ON d.id = c.document_id
        {where_sql}
        ORDER BY c.embedding <=> CAST(:qvec AS vector)
        LIMIT :k
        """
    )

    rows = (await db.execute(sql, params)).mappings().all()
    if not rows:
        return "", []

    blocks = []
    doc_ids: list[str] = []
    for r in rows:
        doc_ids.append(str(r["document_id"]))
        blocks.append(f"{r['chunk_content']}")
    return "\n\n---\n\n".join(blocks), sorted(set(doc_ids))


def _pick_primary_spreadsheet(
    input_files: list[tuple[str, bytes]],
    inspections: list[dict[str, Any]],
) -> tuple[str, bytes]:
    for (fn, raw), insp in zip(input_files, inspections):
        if insp.get("kind") == "spreadsheet":
            return fn, raw
    return input_files[0]


async def _plan_skill(
    user_request: str,
    inspections: list[dict[str, Any]],
) -> dict[str, Any]:
    lower_req = user_request.lower()
    has_spreadsheet = any(i.get("kind") == "spreadsheet" for i in inspections)
    trigger_cues = (
        "topline", "reconcil", "panel table", "individual table", "panel per panel",
        "onyx", "br-dp-002", "check results", "individual panel",
        "check the topline", "compare the panel", "true/false checking",
    )
    if _is_explanation_only_request(user_request, bool(inspections)):
        return {"skill": "br_dp_002_explain", "export_format": "", "document_title": "", "operations": []}
    if any(k in lower_req for k in ("showcard", "show card", "dp-sc-001", "showcards")):
        return {"skill": "showcard_docx", "export_format": "docx", "document_title": "", "operations": []}
    if any(k in lower_req for k in trigger_cues):
        return {"skill": "topline_reconcile", "export_format": "xlsx", "document_title": "", "operations": []}
    if has_spreadsheet:
        if any(k in lower_req for k in ("qpsmr", "prep 1", "prep 2", "prep1", "prep2", "stack block", "block stack", "served", "br-dp-001")):
            return {"skill": "qpsmr_prep", "export_format": "xlsx", "document_title": "", "operations": []}

    has_file = bool(inspections)
    files_desc = ", ".join(f"{i['file_name']} ({i.get('kind')})" for i in inspections) if inspections else "none"
    columns_hint = ""
    for i in inspections:
        if "table_summary" in i:
            columns_hint += f"Columns in {i['file_name']}: {i['table_summary'].get('column_names', [])}\n"

    planner_prompt = f"""Classify the user request into a skill and return a JSON execution plan.
Files attached ({len(inspections)}): {files_desc}
{columns_hint}User request: "{user_request}"

Skills:
- "qpsmr_prep": spreadsheet/CSV attached AND user wants QPSMR survey data preparation, Prep 1/Prep 2 format detection, block stacking, variable mapping, or binary Q conversion.
- "tabular_transform": spreadsheet/CSV attached AND user wants to filter, deduplicate, sort, select/drop columns, or export CSV/Excel.
- "document_generate": user wants to create/draft/export a Word (.docx) or Markdown (.md) report, memo, checklist, or SOP.
- "data_audit": one or more files attached AND user wants summary, comparison, cross-file check, stats, code review, or Q&A without modifying rows.
- "general_assistant": no file attached AND user wants a plain text response.

Return JSON with keys: "skill", "export_format", "document_title", "operations"."""

    raw_plan = strip_thinking_blocks(await generate_chat_response(
        [{"role": "user", "content": planner_prompt}],
        temperature=0.0,
        response_format="json",
    ))
    try:
        return _extract_json_block(raw_plan)
    except Exception:
        return {"skill": "data_audit" if has_file else "general_assistant"}




def _build_showcard_zero_card_reason(sc_out: dict, inspections: list[dict]) -> str:
    if sc_out.get("card_count", 0) > 0:
        return ""
    file_names = [i.get("file_name", "attached file") for i in inspections]
    has_spreadsheet = any(i.get("kind") == "spreadsheet" for i in inspections)
    reasons: list[str] = []
    if has_spreadsheet:
        reasons.append(
            f"Attached spreadsheet file(s) ({', '.join(file_names)}) contain tabular/topline data rather than questionnaire items or showcard prompts."
        )
    elif file_names:
        reasons.append(
            f"No valid showcard or questionnaire items were detected in {', '.join(file_names)}."
        )
    else:
        reasons.append("No questionnaire source content was provided for showcard generation.")

    for key in ("issues", "exclusions", "warnings", "errors"):
        val = sc_out.get(key)
        if isinstance(val, list) and val:
            reasons.append(f"{key.title()}: " + "; ".join(str(x) for x in val))
        elif isinstance(val, str) and val.strip():
            reasons.append(f"{key.title()}: {val.strip()}")

    reasons.append(
        "DP-SC-001 requires a structured questionnaire input containing showcard items/options; please attach the questionnaire document instead of a topline/data workbook."
    )
    return "\n\nReason / Diagnostics:\n- " + "\n- ".join(reasons)



def _finalize_showcard_output(sc_out: dict, inspections: list[dict], artifact_file: str | None) -> tuple[str, str | None, str | None]:
    card_count = int(sc_out.get("card_count", 0) or 0)
    if card_count > 0:
        dl_url = f"/tasks/download/{artifact_file}" if artifact_file else None
        return sc_out["report_text"], artifact_file, dl_url

    if artifact_file:
        out_file = OUTPUTS_DIR / artifact_file
        if out_file.is_file():
            try:
                out_file.unlink()
            except OSError:
                pass

    file_names = [i.get("file_name", "attached file") for i in inspections]
    has_spreadsheet = any(i.get("kind") == "spreadsheet" for i in inspections)
    if has_spreadsheet:
        source_note = (
            f"I cannot generate DP-SC-001 showcards from {', '.join(file_names)} because that file is a spreadsheet/topline table rather than a survey questionnaire."
        )
    elif file_names:
        source_note = (
            f"I cannot generate DP-SC-001 showcards from {', '.join(file_names)} because no valid questionnaire showcard items were found."
        )
    else:
        source_note = "I cannot generate DP-SC-001 showcards because no questionnaire content was provided."

    extra_lines = []
    for key in ("issues", "exclusions", "warnings", "errors"):
        val = sc_out.get(key)
        if isinstance(val, list) and val:
            extra_lines.append(f"{key.title()}: " + "; ".join(str(x) for x in val))
        elif isinstance(val, str) and val.strip():
            extra_lines.append(f"{key.title()}: {val.strip()}")

    msg = (
        f"{source_note} No showcard DOCX, PDF, QA report, or JSON files were created because 0 cards could be built. "
        "Please attach the questionnaire document containing the showcard items so I can generate the showcards."
    )
    if extra_lines:
        msg += "\n\nDetails:\n- " + "\n- ".join(extra_lines)
    return msg, None, None

async def execute_user_task(
    db: AsyncSession,
    user_request: str,
    input_files: list[tuple[str, bytes]] | None = None,
    sheet_name: str | None = None,
    use_knowledge_base: bool = False,
    department_code: str | None = None,
) -> dict[str, Any]:
    files_list = input_files or []
    inspections = [
        inspect_uploaded_file(file_name=fn, raw_bytes=raw, sheet_name=sheet_name)
        for fn, raw in files_list
    ]

    kb_context = ""
    referenced_doc_ids: list[str] = []
    if use_knowledge_base:
        kb_context, referenced_doc_ids = await _retrieve_kb_context(
            db=db,
            query_text=user_request,
            department_code=department_code,
        )

    plan = await _plan_skill(user_request, inspections)
    skill = str(plan.get("skill", "general_assistant")).strip().lower()

    if skill == "br_dp_002_explain":
        dp002 = _load_br_dp_002_bundle()
        sop_text = dp002["full_sop"] or "BR-DP-002 SOP files were not found under storage/knowledge_base."
        ans = strip_thinking_blocks(await generate_chat_response(
            [
                {"role": "system", "content": DEFAULT_SYSTEM_PROMPT},
                {"role": "user", "content": f"Explain BR-DP-002 clearly using only these SOP instructions:\n\n{sop_text}\n\nQuestion: {user_request}"},
            ],
            temperature=0.1,
        ))
        return {
            "skill_used": "br_dp_002_explain",
            "answer": ans,
            "executed_steps": ["Triggered BR-DP-002 explanation mode via TRIGGER.md."],
            "artifact_file": None,
            "download_url": None,
            "referenced_doc_ids": referenced_doc_ids,
            "file_inspections": inspections,
        }

    if skill == "showcard_docx":
        sc_out = execute_showcard_skill(
            user_request=user_request,
            input_files=files_list,
            output_dir=OUTPUTS_DIR,
        )
        out_p = Path(sc_out["output_path"]) if sc_out.get("output_path") else None
        raw_artifact = out_p.name if out_p and out_p.is_file() else sc_out.get("artifact_file")
        sc_report_text, artifact_file, dl_url = _finalize_showcard_output(sc_out, inspections, raw_artifact)
        steps = [
            f"Inspected {len(inspections)} attached file(s).",
            "Selected skill: showcard_docx",
            f"Executed DP-SC-001 ({sc_out.get('card_count', 0)} cards generated).",
        ]
        return {
            "skill_used": "showcard_docx",
            "answer": sc_report_text,
            "executed_steps": steps,
            "artifact_file": artifact_file,
            "download_url": dl_url,
            "referenced_doc_ids": referenced_doc_ids,
            "file_inspections": inspections,
        }

    if skill == "topline_reconcile":
        xlsx_count = sum(1 for i in inspections if i.get("kind") == "spreadsheet")
        if xlsx_count < 2:
            msg = (
                "BR-DP-002 requires both the consolidated Topline workbook and at least one individual Panel workbook (.xlsx). "
                "Please attach the missing workbook(s) and run again."
            )
            return {
                "skill_used": "topline_reconcile",
                "answer": msg,
                "executed_steps": ["TRIGGER.md gate: requested missing Topline or Panel workbook(s)."],
                "artifact_file": None,
                "download_url": None,
                "referenced_doc_ids": referenced_doc_ids,
                "file_inspections": inspections,
            }
        rec_out = execute_topline_reconciliation(input_files=files_list, output_dir=OUTPUTS_DIR)
        qa = rec_out["qa"]
        artifact_file = rec_out["artifact_file"]
        steps = [
            "Enforced BR-DP-002 v1.3 (00_PROCESS_CONTROL_2.md -> 01..03)",
            f"Run Mode: {qa.get('run_mode')} | Procedure QA: {qa.get('procedure_qa')}",
            f"Counts: R={qa.get('required', 0)}, T={qa.get('true', 0)}, F={qa.get('false', 0)}, U={qa.get('unresolved', 0)}",
            f"Topline Match Status: {qa.get('match_status')}",
        ]
        return {
            "skill_used": "topline_reconcile",
            "answer": rec_out["report_text"],
            "executed_steps": steps,
            "artifact_file": artifact_file,
            "download_url": f"/tasks/download/{artifact_file}" if artifact_file else None,
            "referenced_doc_ids": referenced_doc_ids,
            "file_inspections": inspections,
        }

    if skill == "qpsmr_prep":
        if not files_list:
            raise ValueError("qpsmr_prep requires an attached or workspace CSV/Excel dataset.")
        target_name, target_bytes = _pick_primary_spreadsheet(files_list, inspections)
        qpsmr_out = execute_qpsmr_preparation(file_name=target_name, raw_bytes=target_bytes, sheet_name=sheet_name, output_dir=OUTPUTS_DIR)
        artifact_file = qpsmr_out["artifact_file"]
        qa = qpsmr_out["qa"]
        steps = [
            f"Target dataset: {target_name}",
            "Enforced BR-DP-001 v1.2-draft (00_PROCESS_CONTROL.md -> 01..09)",
            f"Detected QPSMR Pipeline: {qa['process']} | Blocks: {qa['detected_blocks']}",
            f"MAIN Dimensions: {qa['main_rows']} rows x {qa['main_columns']} columns | First 3: {qa.get('first_three_columns')}",
            f"QA Status: {qa['qa_status']}",
        ]
        return {
            "skill_used": "qpsmr_prep",
            "answer": qpsmr_out["report_text"],
            "executed_steps": steps,
            "artifact_file": artifact_file,
            "download_url": f"/tasks/download/{artifact_file}" if artifact_file else None,
            "referenced_doc_ids": referenced_doc_ids,
            "file_inspections": inspections,
        }

    if skill == "tabular_transform" and not files_list:
        req_low_early = (user_request or "").lower()
        if any(k in req_low_early for k in ("rotation", "latin square")):
            skill = "dynamic_task"
        else:
            raise ValueError("tabular_transform requires an attached spreadsheet or CSV file.")

    if skill == "tabular_transform":
        target_name, target_bytes = _pick_primary_spreadsheet(files_list, inspections)
        df = _load_dataframe(target_name, target_bytes, sheet_name=sheet_name)
        transformed_df, steps = _apply_tabular_operations(df, plan.get("operations") or [])
        export_fmt = str(plan.get("export_format") or ("xlsx" if "excel" in user_request.lower() else "csv")).lower()
        artifact_file = _save_dataframe_artifact(transformed_df, f"{Path(target_name).stem}_processed", export_fmt)
        answer = strip_thinking_blocks(await generate_chat_response(
            [{"role": "system", "content": DEFAULT_SYSTEM_PROMPT}, {"role": "user", "content": f"Summarize these completed data steps on '{target_name}' concisely:\n{steps}"}],
            temperature=0.1,
        ))
        return {
            "skill_used": "tabular_transform",
            "answer": answer,
            "executed_steps": steps,
            "artifact_file": artifact_file,
            "download_url": f"/tasks/download/{artifact_file}",
            "referenced_doc_ids": referenced_doc_ids,
            "file_inspections": inspections,
        }

    zs_results, zs_formatted = await _run_zero_skip_bundle(files_list, user_request)


    if skill == "document_generate":
        export_fmt = str(plan.get("export_format") or ("md" if ".md" in user_request.lower() else "docx")).lower()
        doc_title = str(plan.get("document_title") or "Brillio AI Generated Document").strip()
        files_text = zs_formatted or "\n\n---\n\n".join(format_inspection_for_llm(i) for i in inspections)
        prompt_parts = [f"Write a structured document for: {user_request}"]
        if files_text:
            prompt_parts.append(f"Zero-Skip / Attached File Findings ({len(inspections)}):\n{files_text}")
        if kb_context:
            prompt_parts.append(kb_context)
        raw_body_md = strip_thinking_blocks(await generate_chat_response(
            [{"role": "system", "content": DEFAULT_SYSTEM_PROMPT}, {"role": "user", "content": "\n\n".join(prompt_parts)}],
            temperature=0.2,
        ))
        body_md = _clean_generated_doc_markdown(raw_body_md)
        artifact_file = _save_document_artifact(doc_title, body_md, export_fmt)
        steps = [f"Generated {export_fmt.upper()} document '{artifact_file}'."]
        if zs_results:
            steps.append(f"Executed Plan 1 zero-skip map-reduce across {len(zs_results)} document(s).")
        return {
            "skill_used": "document_generate",
            "answer": body_md,
            "executed_steps": steps,
            "artifact_file": artifact_file,
            "download_url": f"/tasks/download/{artifact_file}",
            "referenced_doc_ids": referenced_doc_ids,
            "file_inspections": inspections,
        }

    context_sections: list[str] = []
    if (department_code or "").strip().lower() == "dp":
        dp_ctrl = _load_dp_process_control()
        if dp_ctrl:
            context_sections.append(f"DP Process Control Contract:\n{dp_ctrl}")
    if zs_formatted:
        context_sections.append(f"Zero-Skip Map-Reduce Results:\n{zs_formatted}")
    if inspections:
        formatted_files = "\n\n---\n\n".join(
            f"[Attached File {idx + 1} of {len(inspections)}]\n{format_inspection_for_llm(insp)}"
            for idx, insp in enumerate(inspections)
        )
        context_sections.append(f"Attached Files Inspection:\n{formatted_files}")
    if kb_context:
        context_sections.append(f"{kb_context}")
    context_sections.append(f"User Request:\n{user_request}")

    answer = strip_thinking_blocks(await generate_chat_response(
        [{"role": "system", "content": DEFAULT_SYSTEM_PROMPT}, {"role": "user", "content": "\n\n".join(context_sections)}],
        temperature=0.1,
    ))
    steps = [f"Inspected {len(inspections)} attached file(s) and generated grounded response."] if inspections else []
    if zs_results:
        steps.append(f"Executed Plan 1 zero-skip map-reduce across {len(zs_results)} document(s).")
    return {
        "skill_used": "data_audit" if inspections else "general_assistant",
        "answer": answer,
        "executed_steps": steps,
        "artifact_file": None,
        "download_url": None,
        "referenced_doc_ids": referenced_doc_ids,
        "file_inspections": inspections,
    }


async def execute_user_task_stream(
    db: AsyncSession,
    user_request: str,
    input_files: list[tuple[str, bytes]] | None = None,
    sheet_name: str | None = None,
    use_knowledge_base: bool = False,
    department_code: str | None = None,
):
    files_list = input_files or []
    yield {"event": "thinking", "data": f"[Stage 1/4] Analyzing request ({len(files_list)} file(s) attached)...\n"}

    inspections: list[dict[str, Any]] = []
    for idx, (fn, raw) in enumerate(files_list, start=1):
        yield {"event": "thinking", "data": f"[Stage 1/4] Inspecting file {idx}/{len(files_list)}: '{fn}'...\n"}
        insp = inspect_uploaded_file(file_name=fn, raw_bytes=raw, sheet_name=sheet_name)
        inspections.append(insp)
        if insp.get("kind") == "spreadsheet":
            ts = insp["table_summary"]
            yield {
                "event": "thinking",
                "data": f" -> Detected spreadsheet '{fn}': {ts['rows']} rows x {ts['columns']} columns.\n",
            }
        else:
            yield {
                "event": "thinking",
                "data": f" -> Read text/document '{fn}': {insp.get('char_count', 0)} characters.\n",
            }

    kb_context = ""
    referenced_doc_ids: list[str] = []
    if use_knowledge_base:
        dept_label = department_code or "all departments"
        yield {"event": "thinking", "data": f"[Stage 2/4] Searching Knowledge Base SOPs ({dept_label})...\n"}
        kb_context, referenced_doc_ids = await _retrieve_kb_context(
            db=db,
            query_text=user_request,
            department_code=department_code,
        )
        yield {
            "event": "thinking",
            "data": f" -> Retrieved {len(referenced_doc_ids)} matching SOP document(s).\n",
        }
    else:
        yield {"event": "thinking", "data": "[Stage 2/4] Knowledge Base SOP lookup skipped (unchecked).\n"}

    yield {"event": "thinking", "data": "[Stage 3/4] Selecting execution skill...\n"}
    plan = await _plan_skill(user_request, inspections)
    skill = str(plan.get("skill", "general_assistant")).strip().lower()
    yield {"event": "thinking", "data": f" -> Selected skill: {skill}\n"}

    if skill == "br_dp_002_explain":
        dp002 = _load_br_dp_002_bundle()
        sop_text = dp002["full_sop"] or "BR-DP-002 SOP files were not found under storage/knowledge_base."
        yield {"event": "thinking", "data": "[Stage 4/4] TRIGGER.md matched explanation-only request. Answering from BR-DP-002 SOPs...\n"}
        full_explain: list[str] = []
        _think_stripper = StreamingThinkStripper()
        async for chunk in stream_chat_response(
            [
                {"role": "system", "content": DEFAULT_SYSTEM_PROMPT},
                {"role": "user", "content": f"Explain BR-DP-002 clearly using only these SOP instructions:\n\n{sop_text}\n\nQuestion: {user_request}"},
            ],
            temperature=0.1,
            think=True,
        ):
            if chunk["type"] == "thinking":
                yield {"event": "thinking", "data": chunk["text"]}
            else:
                full_explain.append(chunk["text"])
                yield {"event": "answer", "data": chunk["text"]}
        yield {
            "event": "done",
            "data": {
                "skill_used": "br_dp_002_explain",
                "answer": "".join(full_explain).strip(),
                "executed_steps": ["Triggered BR-DP-002 explanation mode via TRIGGER.md."],
                "artifact_file": None,
                "download_url": None,
                "referenced_doc_ids": referenced_doc_ids,
                "file_inspections": inspections,
            },
        }
        return

    if skill == "showcard_docx":
        yield {"event": "thinking", "data": "[Stage 4/4] Generating showcards via showcard_docx (DP-SC-001)...\n"}
        sc_out = execute_showcard_skill(
            user_request=user_request,
            input_files=files_list,
            output_dir=OUTPUTS_DIR,
        )
        out_p = Path(sc_out["output_path"]) if sc_out.get("output_path") else None
        raw_artifact = out_p.name if out_p and out_p.is_file() else sc_out.get("artifact_file")
        sc_report_text, artifact_file, dl_url = _finalize_showcard_output(sc_out, inspections, raw_artifact)
        steps = [
            f"Inspected {len(inspections)} attached file(s).",
            "Selected skill: showcard_docx",
            f"Executed DP-SC-001 ({sc_out.get('card_count', 0)} cards generated).",
        ]
        yield {"event": "answer", "data": sc_report_text}
        yield {
            "event": "done",
            "data": {
                "skill_used": "showcard_docx",
                "answer": sc_report_text,
                "executed_steps": steps,
                "artifact_file": artifact_file,
                "download_url": dl_url,
                "referenced_doc_ids": referenced_doc_ids,
                "file_inspections": inspections,
            },
        }
        return

    if skill == "topline_reconcile":
        xlsx_count = sum(1 for i in inspections if i.get("kind") == "spreadsheet")
        if xlsx_count < 2:
            msg = (
                "BR-DP-002 requires both the consolidated Topline workbook and at least one individual Panel workbook (.xlsx). "
                "Please attach the missing workbook(s) and run again."
            )
            yield {"event": "thinking", "data": "[Stage 4/4] TRIGGER.md gate: missing required Topline or Panel workbook(s).\n"}
            yield {"event": "answer", "data": msg}
            yield {
                "event": "done",
                "data": {
                    "skill_used": "topline_reconcile",
                    "answer": msg,
                    "executed_steps": ["TRIGGER.md gate: requested missing Topline or Panel workbook(s)."],
                    "artifact_file": None,
                    "download_url": None,
                    "referenced_doc_ids": referenced_doc_ids,
                    "file_inspections": inspections,
                },
            }
            return
        yield {"event": "thinking", "data": "[Stage 4/4] Streaming AI reasoning on workbook structures & BR-DP-002 gates...\n\n"}
        schema_lines = []
        for i in inspections:
            ts = i.get("table_summary", {})
            cols = ts.get("column_names", [])
            rows_preview = ts.get("sample_rows", [])[:8]
            schema_lines.append(
                f"- {i['file_name']} | sheets={i.get('sheets', [])} | shape={ts.get('rows')}x{ts.get('columns')} | cols={cols}\n  sample_rows={rows_preview}"
            )
        schema_brief = "\n".join(schema_lines)[:4500]
        dp002_ctrl = _load_br_dp_002_bundle().get("control", "")
        reason_prompt = (
            f"BR-DP-002 Process Control Contract:\n{dp002_ctrl}\n\n"
            "Review the inspected Topline and Panel workbook schemas below for BR-DP-002 structural context "
            "(file roles, sheet names, banner/product headers, and initial table previews). "
            "Note that sample_rows only previews initial rows/tables; full cell-by-cell reconciliation across "
            "all target sheets and Panel Percents/Markers/Tables is performed by the deterministic BR-DP-002 engine "
            "immediately after this step. Do not treat truncated sample_rows as missing workbook data.\n\n"
            f"{schema_brief}\n\nUser request: {user_request}"
        )
        try:
            _think_stripper = StreamingThinkStripper()
            async for chunk in stream_chat_response(
                [{"role": "system", "content": DEFAULT_SYSTEM_PROMPT}, {"role": "user", "content": reason_prompt}],
                temperature=0.1,
                think=True,
            ):
                if chunk["type"] == "thinking":
                    yield {"event": "thinking", "data": chunk["text"]}
        except Exception as llm_exc:
            yield {"event": "thinking", "data": f"[Reasoning Stream Note: {llm_exc}]\n"}
        yield {"event": "thinking", "data": "\n\n[Deterministic Engine] Executing BR-DP-002 stages 01..09...\n"}
        rec_out = execute_topline_reconciliation(input_files=files_list, output_dir=OUTPUTS_DIR)
        qa = rec_out["qa"]
        artifact_file = rec_out["artifact_file"]
        yield {"event": "thinking", "data": f" -> Scope R={qa.get('required', 0)} | TRUE={qa.get('true', 0)} | FALSE={qa.get('false', 0)} | UNRESOLVED={qa.get('unresolved', 0)}\n"}
        yield {"event": "thinking", "data": f" -> Topline Match Status: {qa.get('match_status')} | Export: {qa.get('export_status')}\n"}
        steps = [
            "Enforced BR-DP-002 v1.3 (00_PROCESS_CONTROL_2.md -> 01..03)",
            f"Run Mode: {qa.get('run_mode')} | Procedure QA: {qa.get('procedure_qa')}",
            f"Counts: R={qa.get('required', 0)}, T={qa.get('true', 0)}, F={qa.get('false', 0)}, U={qa.get('unresolved', 0)}",
            f"Topline Match Status: {qa.get('match_status')}",
        ]
        report_text = rec_out["report_text"]
        yield {"event": "answer", "data": report_text}
        yield {
            "event": "done",
            "data": {
                "skill_used": "topline_reconcile",
                "answer": report_text,
                "executed_steps": steps,
                "artifact_file": artifact_file,
                "download_url": f"/tasks/download/{artifact_file}" if artifact_file else None,
                "referenced_doc_ids": referenced_doc_ids,
                "file_inspections": inspections,
            },
        }
        return

    if skill == "qpsmr_prep":
        if not files_list:
            raise ValueError("qpsmr_prep requires an attached or workspace CSV/Excel dataset.")
        target_name, target_bytes = _pick_primary_spreadsheet(files_list, inspections)
        dp_ctrl = _load_dp_process_control()
        ctrl_note = "Loaded 00_PROCESS_CONTROL.md" if dp_ctrl else "Using built-in BR-DP-001 v1.2-draft contract"
        yield {"event": "thinking", "data": f"[Stage 4/4] {ctrl_note}. Streaming AI reasoning on '{target_name}'...\n\n"}
        schema_lines = []
        for i in inspections:
            ts = i.get("table_summary", {})
            cols = ts.get("column_names", [])[:8]
            schema_lines.append(f"- {i['file_name']} | sheets={i.get('sheets', [])} | shape={ts.get('rows')}x{ts.get('columns')} | sample_cols={cols}")
        schema_brief = "\n".join(schema_lines)
        reason_prompt = (
            "Analyze the attached raw dataset schema under BR-DP-001 (QPSMR Data Prep). "
            "Identify the detected Q blocks, product columns, metadata/helper columns to drop, and expected MAIN layout before deterministic execution.\n\n"
            f"{schema_brief}\n\nUser request: {user_request}"
        )
        try:
            _think_stripper = StreamingThinkStripper()
            async for chunk in stream_chat_response(
                [{"role": "system", "content": DEFAULT_SYSTEM_PROMPT}, {"role": "user", "content": reason_prompt}],
                temperature=0.1,
                think=True,
            ):
                if chunk["type"] == "thinking":
                    yield {"event": "thinking", "data": chunk["text"]}
        except Exception as llm_exc:
            yield {"event": "thinking", "data": f"[Reasoning Stream Note: {llm_exc}]\n"}
        yield {"event": "thinking", "data": f"\n\n[Deterministic Engine] Running BR-DP-001 stages 01..09 on '{target_name}'...\n"}
        qpsmr_out = execute_qpsmr_preparation(file_name=target_name, raw_bytes=target_bytes, sheet_name=sheet_name, output_dir=OUTPUTS_DIR)
        artifact_file = qpsmr_out["artifact_file"]
        qa = qpsmr_out["qa"]
        for chk in qa.get("checks", []):
            yield {"event": "thinking", "data": f" -> {chk['id']}: {chk['status']} ({chk['actual']})\n"}
        yield {"event": "thinking", "data": f" -> Final QA Status: {qa['qa_status']}\n"}

        steps = [
            f"Target dataset: {target_name}",
            "Enforced BR-DP-001 v1.2-draft (00_PROCESS_CONTROL.md -> 01..09)",
            f"Detected QPSMR Pipeline: {qa['process']} | Blocks: {qa['detected_blocks']}",
            f"MAIN Dimensions: {qa['main_rows']} rows x {qa['main_columns']} columns | First 3: {qa.get('first_three_columns')}",
            f"QA Status: {qa['qa_status']}",
        ]
        report_text = qpsmr_out["report_text"]
        yield {"event": "answer", "data": report_text}
        yield {
            "event": "done",
            "data": {
                "skill_used": "qpsmr_prep",
                "answer": report_text,
                "executed_steps": steps,
                "artifact_file": artifact_file,
                "download_url": f"/tasks/download/{artifact_file}",
                "referenced_doc_ids": referenced_doc_ids,
                "file_inspections": inspections,
            },
        }
        return

    if skill == "tabular_transform" and not files_list:
        req_low_rot = (user_request or "").lower()
        if any(k in req_low_rot for k in ("rotation", "latin square")):
            skill = "dynamic_task"

    if skill == "tabular_transform":
        if not files_list:
            raise ValueError("tabular_transform requires an attached spreadsheet or CSV file.")
        target_name, target_bytes = _pick_primary_spreadsheet(files_list, inspections)
        yield {"event": "thinking", "data": f"[Stage 4/4] Executing tabular transformations on '{target_name}'...\n"}
        df = _load_dataframe(target_name, target_bytes, sheet_name=sheet_name)
        transformed_df, steps = _apply_tabular_operations(df, plan.get("operations") or [])
        export_fmt = str(plan.get("export_format") or ("xlsx" if "excel" in user_request.lower() else "csv")).lower()
        artifact_file = _save_dataframe_artifact(transformed_df, f"{Path(target_name).stem}_processed", export_fmt)
        yield {"event": "thinking", "data": f" -> Saved '{artifact_file}'. Summarizing results...\n"}

        full_answer: list[str] = []
        _think_stripper = StreamingThinkStripper()
        async for chunk in stream_chat_response(
            [{"role": "system", "content": DEFAULT_SYSTEM_PROMPT}, {"role": "user", "content": f"Summarize these completed data steps on '{target_name}' concisely:\n{steps}"}],
            temperature=0.1,
            think=True,
        ):
            if chunk["type"] == "thinking":
                yield {"event": "thinking", "data": chunk["text"]}
            else:
                text_part = chunk.get("text") or chunk.get("content") or ""
            if not text_part:
                if chunk.get("error"):
                    raise RuntimeError(str(chunk["error"]))
                continue
            full_answer.append(text_part)
            yield {"event": "answer", "data": chunk["text"]}

        yield {
            "event": "done",
            "data": {
                "skill_used": "tabular_transform",
                "answer": "".join(full_answer).strip(),
                "executed_steps": steps,
                "artifact_file": artifact_file,
                "download_url": f"/tasks/download/{artifact_file}",
                "referenced_doc_ids": referenced_doc_ids,
                "file_inspections": inspections,
            },
        }
        return

    zs_results: list[dict[str, Any]] = []
    zs_formatted = ""
    zs_files = [(fn, raw) for fn, raw in files_list if Path(fn).suffix.lower() in ZERO_SKIP_EXTS]
    if zs_files:
        yield {"event": "thinking", "data": f"[Stage 4/4] Running Plan 1 zero-skip map-reduce on {len(zs_files)} document(s)...\n"}
        tmp_dir = Path("storage/workspace/.zero_skip_tmp")
        tmp_dir.mkdir(parents=True, exist_ok=True)
        formatted_parts: list[str] = []
        for fn, raw in zs_files:
            safe_name = Path(fn).name
            tmp_path = tmp_dir / safe_name
            tmp_path.write_bytes(raw)
            try:
                _, m_stats = build_document_manifest(
                    tmp_path,
                    max_chunk_chars=int(os.getenv("ZERO_SKIP_MAX_CHUNK_CHARS", "5200")),
                )
                yield {
                    "event": "thinking",
                    "data": (
                        f" -> '{safe_name}': {m_stats.get('total_units', 0)} units across "
                        f"{m_stats.get('manifest_chunks', 0)} manifest batch(es). Mapping...\n"
                    ),
                }
                final_map: dict[str, Any] = {"coverage": {}, "mapped_chunks": [], "review_flags": []}
                async for ev in iter_zero_skip_map_pass(
                    file_path=tmp_path,
                    extraction_goal=user_request,
                ):
                    etype = ev.get("type")
                    if etype == "batch_done":
                        u = ev.get("usage") or {}
                        mc = ev.get("mapped_chunk") or {}
                        locs = mc.get("locators") or ev.get("locators") or []
                        loc_span = f"{locs[0]} .. {locs[-1]}" if len(locs) > 1 else (locs[0] if locs else "n/a")
                        ext_obj = mc.get("extracted") if isinstance(mc.get("extracted"), dict) else {}
                        ext_items = ext_obj.get("items") if isinstance(ext_obj.get("items"), list) else []
                        parts_preview = []
                        for it in ext_items[:6]:
                            if isinstance(it, dict):
                                lbl = it.get("id") or it.get("question_id") or it.get("section") or it.get("type") or it.get("label") or ""
                                val = it.get("summary") or it.get("title") or it.get("text") or it.get("value") or str(it)
                                loc_i = it.get("locator") or ""
                                parts_preview.append(f"{lbl}: {str(val)[:70]}" + (f" [{loc_i}]" if loc_i else ""))
                            else:
                                parts_preview.append(str(it)[:80])
                        parts_str = (" | Parts: " + "; ".join(parts_preview)) if parts_preview else ""
                        yield {
                            "event": "thinking",
                            "data": (
                                f"    [{safe_name}] Batch {ev['batch_index']}/{ev['total_batches']} "
                                f"({ev['chunk_id']} | {loc_span} | {len(locs)} units, ~{ev['est_tokens']} tok) mapped | "
                                f"items={len(ext_items)} (tbl_added={ext_obj.get('table_items_added', 0)}), unmapped={ev['unmapped_count']} | "
                                f"in/out={u.get('prompt_tokens', 0)}/{u.get('completion_tokens', 0)} tok "
                                f"({u.get('tokens_per_sec', 0)} tok/s){parts_str}\n"
                            ),
                        }
                    elif etype == "batch_rescue":
                        yield {
                            "event": "thinking",
                            "data": (
                                f"    [{safe_name}] Batch {ev['batch_index']}/{ev['total_batches']} "
                                f"({ev['chunk_id']}) ISSUE: {ev['reason']} -> Calling helper '{ev['rescue_model']}'...\n"
                            ),
                        }
                    elif etype == "batch_rescued":
                        u = ev.get("usage") or {}
                        conv = ev.get("conversation") or {}
                        yield {
                            "event": "thinking",
                            "data": (
                                f"    [{safe_name}] [{ev['helper_model']} -> {ev['chunk_id']}] "
                                f"Rescued (unmapped={ev['unmapped_after']}, "
                                f"out={u.get('completion_tokens', 0)} tok, {u.get('tokens_per_sec', 0)} tok/s) | "
                                f"Reply: {conv.get('helper_reply_preview', '')}\n"
                            ),
                        }
                    elif etype == "batch_error":
                        yield {
                            "event": "thinking",
                            "data": (
                                f"    [{safe_name}] Batch {ev['batch_index']}/{ev['total_batches']} "
                                f"({ev['chunk_id']}) FLAG: {ev['error']}\n"
                            ),
                        }
                    elif etype == "complete":
                        final_map = ev.get("result") or final_map

                yield {"event": "thinking", "data": f"    [{safe_name}] Reducing mapped batches...\n"}
                reduced_res = await run_zero_skip_reduce_pass(
                    map_result=final_map,
                    synthesis_goal=f"Consolidate zero-skip findings for '{safe_name}' regarding: {user_request}",
                )
                batch_breakdown = []
                for mc in final_map.get("mapped_chunks", []):
                    locs = mc.get("locators") or []
                    ext_obj = mc.get("extracted") if isinstance(mc.get("extracted"), dict) else {}
                    compact_items = []
                    for it in (ext_obj.get("items") or [])[:18]:
                        if isinstance(it, dict):
                            compact_items.append({k: v for k, v in it.items() if v not in (None, "", [])})
                        else:
                            compact_items.append(it)
                    batch_breakdown.append({
                        "chunk_id": mc.get("chunk_id"),
                        "locator_start": locs[0] if locs else None,
                        "locator_end": locs[-1] if locs else None,
                        "unit_count": len(locs),
                        "items": compact_items,
                        "unmapped": ext_obj.get("unmapped", []),
                    })
                reduced_res["file_name"] = safe_name
                reduced_res["mapped_chunks_count"] = len(final_map.get("mapped_chunks", []))
                reduced_res["batch_breakdown"] = batch_breakdown
                zs_results.append(reduced_res)

                cov = reduced_res.get("coverage", {})
                tc = reduced_res.get("token_consumption") or cov.get("token_consumption") or {}
                yield {
                    "event": "thinking",
                    "data": (
                        f" -> {safe_name}: pieces={cov.get('covered_pieces')}/{cov.get('expected_pieces')} "
                        f"| zero_skip_complete={cov.get('zero_skip_complete')} "
                        f"| rescued={cov.get('rescued_batches_count', 0)} "
                        f"| flagged_batches={cov.get('flagged_batches_count', 0)} "
                        f"| tokens={tc.get('total_tokens', 0)} "
                        f"(in={tc.get('prompt_tokens', 0)}, out={tc.get('completion_tokens', 0)}) "
                        f"| time={tc.get('duration_ms', 0)} ms\n"
                    ),
                }
                all_batches_compact = []
                for b in batch_breakdown:
                    b_items = []
                    for bi in (b.get("items") or [])[:3]:
                        if isinstance(bi, dict):
                            clean_loc = _clean_locator(bi.get("locator") or "")
                            b_items.append({
                                "loc": clean_loc,
                                "id": str(bi.get("code_or_id") or "")[:28],
                                "sum": str(bi.get("summary", ""))[:45],
                            })
                        else:
                            b_items.append(str(bi)[:45])
                    start_loc = _clean_locator(b.get("locator_start") or "") or "?"
                    end_loc = _clean_locator(b.get("locator_end") or "") or "?"
                    all_batches_compact.append({
                        "batch": b.get("chunk_id"),
                        "span": f"{start_loc}..{end_loc}",
                        "units": b.get("unit_count", 0),
                        "items": b_items,
                        "unmapped": len(b.get("unmapped") or []),
                    })

                payload_for_llm = {
                    "coverage": {
                        "total_units": cov.get("parse_stats", {}).get("total_units"),
                        "estimated_pages": cov.get("parse_stats", {}).get("estimated_pages"),
                        "non_empty_paragraphs": cov.get("parse_stats", {}).get("non_empty_paragraphs"),
                        "tables": cov.get("parse_stats", {}).get("tables"),
                        "total_batches": len(all_batches_compact),
                        "covered_pieces": cov.get("covered_pieces"),
                        "expected_pieces": cov.get("expected_pieces"),
                        "missing_pieces": cov.get("missing_pieces"),
                        "flagged_batches_count": cov.get("flagged_batches_count"),
                        "rescued_batches_count": cov.get("rescued_batches_count"),
                        "zero_skip_complete": cov.get("zero_skip_complete"),
                    },
                    "reduced": reduced_res.get("reduced"),
                    "all_batches": all_batches_compact,
                    "review_flags": reduced_res.get("review_flags"),
                }
                formatted_parts.append(
                    f"[Zero-Skip Result: {safe_name}]\n"
                    + json.dumps(payload_for_llm, ensure_ascii=False, default=str)[:24000]
                )
            finally:
                if tmp_path.exists():
                    try:
                        tmp_path.unlink()
                    except OSError:
                        pass
        zs_formatted = "\n\n---\n\n".join(formatted_parts)

    custom_task_cues = (
        "generate", "create", "build", "schedule", "rotation", "matrix",
        "assign", "calculate", "compute", "script", "parse", "transform",
    )
    req_low = (user_request or "").lower()
    is_custom_executable_task = (
        skill == "dynamic_task"
        or (
            skill == "general_assistant"
            and any(cue in req_low for cue in custom_task_cues)
            and not req_low.strip().startswith(("hi", "hello", "hey", "thanks", "thank you"))
        )
    )

    if is_custom_executable_task:
        from app.services.dynamic_task_engine import plan_dynamic_task, run_dynamic_python_task

        yield {"event": "thinking", "data": "[Dynamic Task] Planning custom execution steps...\n"}
        hint_parts = []
        if zs_formatted:
            hint_parts.append(zs_formatted[:2000])
        if inspections:
            hint_parts.append("\n".join(format_inspection_for_llm(i)[:1200] for i in inspections[:2]))
        if kb_context:
            hint_parts.append(kb_context[:1500])
        hint_txt = "\n---\n".join(hint_parts)

        dyn_plan = await plan_dynamic_task(user_request, context_hint=hint_txt)
        steps = list(dyn_plan.get("steps_summary") or [f"Planned dynamic task: {dyn_plan['task_title']}"])
        exec_res = None

        if dyn_plan.get("needs_python", True):
            yield {"event": "thinking", "data": f"[Dynamic Task] Running Python logic for '{dyn_plan['task_title']}'...\n"}
            exec_res = await run_dynamic_python_task(
                user_request=user_request,
                task_title=dyn_plan["task_title"],
                output_format=dyn_plan["output_format"],
                context_hint=hint_txt,
            )
            if exec_res["ok"]:
                steps.append("Executed generated Python script cleanly.")
            else:
                steps.append(f"Python execution note: {exec_res['stderr'][:200]}")

        synth_prompt = [
            f"User Request: {user_request}",
            f"Task Title: {dyn_plan['task_title']}",
        ]
        if exec_res:
            synth_prompt.append(f"Script Output (stdout):\n{exec_res['stdout'] or '(none)'}")
            if exec_res["stderr"]:
                synth_prompt.append(f"Script Notes/Errors:\n{exec_res['stderr']}")
            if exec_res["artifact_file"]:
                synth_prompt.append(f"Saved Artifact: storage/outputs/{exec_res['artifact_file']}")
        if hint_txt:
            synth_prompt.append(f"Context:\n{hint_txt[:2000]}")

        full_answer = []
        _think_stripper = StreamingThinkStripper()
        async for chunk in stream_chat_response(
            [
                {"role": "system", "content": DEFAULT_SYSTEM_PROMPT},
                {"role": "user", "content": "\n\n".join(synth_prompt)},
            ],
            temperature=0.1,
            think=False,
            num_ctx=4096,
            num_predict=2048,
        ):
            ctype = chunk.get("type")
            if ctype == "thinking":
                if chunk.get("text"):
                    yield {"event": "thinking", "data": chunk["text"]}
            elif ctype == "usage":
                continue
            else:
                t_val = chunk.get("text") or chunk.get("content") or ""
                if t_val:
                    full_answer.append(t_val)
                    yield {"event": "answer", "data": t_val}

        art_file = exec_res["artifact_file"] if exec_res else None
        yield {
            "event": "done",
            "data": {
                "skill_used": "dynamic_task",
                "answer": "".join(full_answer).strip(),
                "executed_steps": steps,
                "artifact_file": art_file,
                "download_url": f"/tasks/download/{art_file}" if art_file else None,
                "referenced_doc_ids": referenced_doc_ids,
                "file_inspections": inspections,
            },
        }
        return

    if skill == "document_generate":
        export_fmt = str(plan.get("export_format") or ("md" if ".md" in user_request.lower() else "docx")).lower()
        doc_title = str(plan.get("document_title") or "Brillio AI Generated Document").strip()
        yield {"event": "thinking", "data": f"[Stage 4/4] Drafting {export_fmt.upper()} document '{doc_title}'...\n"}

        files_text = zs_formatted or "\n\n---\n\n".join(format_inspection_for_llm(i) for i in inspections)
        prompt_parts = [f"Write a structured document for: {user_request}"]
        if files_text:
            prompt_parts.append(f"Zero-Skip / Attached File Findings ({len(inspections)}):\n{files_text}")
        if kb_context:
            prompt_parts.append(kb_context)

        raw_answer = []
        _think_stripper = StreamingThinkStripper()
        async for chunk in stream_chat_response(
            [{"role": "system", "content": "You are Brillio AI Companion. Write clear, concise, structured markdown directly without long preambles."}, {"role": "user", "content": "\n\n".join(prompt_parts)[:6000]}],
            temperature=0.2,
            think=False,
            num_ctx=int(os.getenv("DOCGEN_NUM_CTX", "3072")),
            num_predict=int(os.getenv("DOCGEN_NUM_PREDICT", "1200")),
        ):
            if not isinstance(chunk, dict):
                continue
            if chunk.get("error"):
                raise RuntimeError(str(chunk["error"]))
            c_type = chunk.get("type") or chunk.get("event") or ""
            c_text = (
                chunk.get("text")
                if chunk.get("text") is not None
                else (chunk.get("content") if chunk.get("content") is not None else (chunk.get("delta") or ""))
            )
            c_text = str(c_text)
            if c_type == "thinking":
                cleaned_t = _think_stripper.feed(c_text) if c_text else ""
                if cleaned_t:
                    yield {"event": "thinking", "data": cleaned_t}
            else:
                if c_text:
                    cleaned_a = _think_stripper.feed(c_text)
                    raw_answer.append(c_text)
                    if cleaned_a:
                        yield {"event": "answer", "data": cleaned_a}

        flushed_tail = _think_stripper.flush()
        if flushed_tail:
            yield {"event": "answer", "data": flushed_tail}

        joined_raw = "".join(raw_answer).strip()
        body_md = _clean_generated_doc_markdown(joined_raw) or joined_raw or f"# {doc_title}\n\nSummary generated for: {user_request}"
        artifact_file = _save_document_artifact(doc_title, body_md, export_fmt)
        steps = [f"Generated {export_fmt.upper()} document '{artifact_file}'."]
        if zs_results:
            steps.append(f"Executed Plan 1 zero-skip map-reduce across {len(zs_results)} document(s).")
        yield {
            "event": "done",
            "data": {
                "skill_used": "document_generate",
                "answer": body_md,
                "executed_steps": steps,
                "artifact_file": artifact_file,
                "download_url": f"/tasks/download/{artifact_file}",
                "referenced_doc_ids": referenced_doc_ids,
                "file_inspections": inspections,
            },
        }
        return

    is_casual_chat = (
        not inspections
        and not use_knowledge_base
        and skill == "general_assistant"
    )
    casual_sys = (
        "You are Brillio AI Companion, a helpful, natural, and clear AI assistant for Brillio Research. "
        "For casual conversation, greetings, and general questions without attached files or SOP requests, "
        "reply warmly, concisely, and naturally without forcing data-audit or SOP acceptance contracts."
    )
    final_skill = "data_audit" if inspections else skill
    yield {"event": "thinking", "data": f"[Stage 4/4] Generating grounded response across {len(inspections)} file(s) via {final_skill}...\n"}

    context_sections: list[str] = []
    if not is_casual_chat and (department_code or "").strip().lower() == "dp":
        dp_ctrl = _load_dp_process_control()
        if dp_ctrl:
            context_sections.append(f"[DP Process Control]\n{dp_ctrl}")
    zs_file_names = {r.get("file_name") for r in zs_results if r.get("file_name")}
    if zs_formatted:
        context_sections.append(f"Zero-Skip Map-Reduce Results:\n{zs_formatted[:13500]}")
    if inspections:
        insp_parts = []
        for idx, insp in enumerate(inspections):
            fname = insp.get("file_name", "")
            if fname in zs_file_names:
                compact_insp = {k: v for k, v in insp.items() if k != "preview"}
                insp_parts.append(f"[Attached File {idx + 1} of {len(inspections)} (Zero-Skip Audited)]\n{json.dumps(compact_insp, ensure_ascii=False, default=str)[:1500]}")
            else:
                insp_parts.append(f"[Attached File {idx + 1} of {len(inspections)}]\n{format_inspection_for_llm(insp)[:3500]}")
        context_sections.append("Attached Files Inspection:\n" + "\n\n---\n\n".join(insp_parts))
    if kb_context:
        context_sections.append(f"{kb_context[:2500]}")
    context_sections.append(f"User Request:\n{user_request}")

    grounding_sys = (
        (casual_sys if is_casual_chat else DEFAULT_SYSTEM_PROMPT)
        + "\n4. STRICT GROUNDING & EXHAUSTIVE LISTING FOR AUDITS: Report ONLY identifiers, codes, locators, rules, and counts "
        "that explicitly appear in the provided Zero-Skip / inspection context unless the user explicitly asks for sample/mock data. Never pass off sample or placeholder IDs/numbers as real audited data, "
        "and do NOT label section headers (e.g. 'SURVEY OFFICER INFO') as a Study Identifier if no explicit Study ID exists. "
        "When listing screener sections, question IDs, panel rules, quotas, brand lists/codes, or routing/termination rules, "
        "enumerate ALL distinct IDs, ranges, codes, and rules found across ALL batches with their locators?never give just one "
        "example per category. If a batch had a JSON/rescue parse error, state that it was an extraction parse flag?do NOT claim "
        "the underlying document text is empty or missing unless explicitly noted as blank. "
        "Keep question IDs and locators strictly faithful to the provided batch summaries without shifting question numbers, "
        "and keep bullets concise (at most 1-2 primary locators each) so all sections and the closing summary complete cleanly."
        + " OMIT any question ID, rule, or locator not explicitly present in the provided batch/inspection context; never substitute KB SOP examples or shift question numbers across sections, and finish all sections cleanly with a complete closing line."
    )

    full_answer = []
    _think_stripper = StreamingThinkStripper()
    async for chunk in stream_chat_response(
        [{"role": "system", "content": grounding_sys}, {"role": "user", "content": "\n\n".join(context_sections)[:22000]}],
        temperature=0.0,
        think=False,
        num_ctx=8192,
        num_predict=int(os.getenv("SYNTHESIS_NUM_PREDICT", "5120")),
    ):
        ctype = chunk.get("type")
        if ctype == "thinking":
            if chunk.get("text"):
                yield {"event": "thinking", "data": chunk["text"]}
        elif ctype == "usage":
            continue
        else:
            text_val = chunk.get("text") or chunk.get("content") or ""
            if text_val:
                full_answer.append(text_val)
                yield {"event": "answer", "data": text_val}

    steps = [f"Inspected {len(inspections)} attached file(s) and generated grounded response."] if inspections else []
    if zs_results:
        steps.append(f"Executed Plan 1 zero-skip map-reduce across {len(zs_results)} document(s).")
    yield {
        "event": "done",
        "data": {
            "skill_used": final_skill,
            "answer": "".join(full_answer).strip(),
            "executed_steps": steps,
            "artifact_file": None,
            "download_url": None,
            "referenced_doc_ids": referenced_doc_ids,
            "file_inspections": inspections,
        },
    }
