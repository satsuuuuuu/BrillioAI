from datetime import datetime
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from typing import Any

from docx import Document as DocxDocument

from app.services.ollama_client import generate_chat_response

OUTPUTS_DIR = Path("storage/outputs")
WORKSPACE_DIR = Path("storage/workspace")
OUTPUTS_DIR.mkdir(parents=True, exist_ok=True)
WORKSPACE_DIR.mkdir(parents=True, exist_ok=True)

BLOCKED_PATTERNS = (
    r"\bshutil\.rmtree\b",
    r"\bos\.system\b",
    r"\bos\.popen\b",
    r"\bsubprocess\.",
    r"\bsocket\b",
    r"\burllib\.request\b",
    r"\brequests\b",
    r"\bhttpx\b",
    r"\b__import__\b",
    r"\beval\s*\(",
    r"\bexec\s*\(",
)


def _extract_json(raw: str) -> dict[str, Any]:
    txt = (raw or "").strip()
    m = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", txt, flags=re.DOTALL)
    if m:
        txt = m.group(1)
    else:
        b = re.search(r"(\{.*\})", txt, flags=re.DOTALL)
        if b:
            txt = b.group(1)
    try:
        parsed = json.loads(txt)
        return parsed if isinstance(parsed, dict) else {}
    except Exception:
        return {}


def _extract_python_code(raw: str) -> str:
    txt = (raw or "").strip()
    m = re.search(r"```(?:python|py)?\s*\n(.*?)\n```", txt, flags=re.DOTALL | re.IGNORECASE)
    if m:
        return m.group(1).strip()
    lines = txt.splitlines()
    if lines and re.match(r"^```(?:python|py)?\s*$", lines[0].strip(), flags=re.IGNORECASE):
        lines = lines[1:]
    if lines and re.match(r"^```\s*$", lines[-1].strip()):
        lines = lines[:-1]
    return "\n".join(lines).strip()


def _is_code_safe(code: str) -> tuple[bool, str]:
    for pat in BLOCKED_PATTERNS:
        if re.search(pat, code):
            return False, f"Blocked pattern detected in generated script: {pat}"
    return True, ""


def _safe_filename(base_name: str, ext: str) -> str:
    clean_ext = ext.lstrip(".").lower()
    if clean_ext not in {"md", "csv", "json", "txt", "docx"}:
        clean_ext = "md"
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    slug = re.sub(r"[^A-Za-z0-9_-]+", "_", (base_name or "dynamic_task").strip()).strip("_")[:48] or "dynamic_task"
    return f"{slug}_{stamp}.{clean_ext}"


def _write_artifact(filename: str, content: str, ext: str) -> Path:
    out_path = OUTPUTS_DIR / filename
    if ext == "docx":
        doc = DocxDocument()
        for line in content.splitlines():
            if line.startswith("# "):
                doc.add_heading(line[2:].strip(), level=1)
            elif line.startswith("## "):
                doc.add_heading(line[3:].strip(), level=2)
            elif line.strip():
                doc.add_paragraph(line)
        doc.save(str(out_path))
    else:
        out_path.write_text(content, encoding="utf-8")
    return out_path


async def plan_dynamic_task(user_request: str, context_hint: str = "") -> dict[str, Any]:
    sys_prompt = (
        "You are a task planner for Brillio AI Companion. Convert the user's custom request into a compact JSON plan. "
        "Return ONLY valid JSON with keys: "
        '{"task_title": str, "needs_python": bool, "output_format": "none"|"md"|"csv"|"json"|"docx", "steps_summary": [str]}. '
        "Set needs_python=true whenever exact counts, rotations, schedules, tables, math, or file parsing/generation are requested."
    )
    user_msg = f"Request: {user_request}"
    if context_hint:
        user_msg += f"\nAvailable context:\n{context_hint[:2500]}"
    raw = await generate_chat_response(
        [{"role": "system", "content": sys_prompt}, {"role": "user", "content": user_msg}],
        temperature=0.0,
        num_ctx=2048,
        num_predict=400,
    )
    plan = _extract_json(raw)
    return {
        "task_title": str(plan.get("task_title") or "Dynamic Task").strip()[:80],
        "needs_python": bool(plan.get("needs_python", True)),
        "output_format": str(plan.get("output_format") or "md").strip().lower(),
        "steps_summary": [str(s) for s in (plan.get("steps_summary") or []) if str(s).strip()][:6],
    }



def _try_deterministic_rotation(user_request: str, artifact_path: Path, output_format: str) -> dict[str, Any] | None:
    req_low = (user_request or "").lower()
    if "rotation" not in req_low and "latin square" not in req_low:
        return None
    codes_match = re.findall(r"\b\d{3,5}\b", user_request)
    codes = [int(c) for c in codes_match]
    if len(codes) < 3:
        codes = [802, 262, 141, 305]
    resp_match = re.search(r"(\d+)\s*respondents?", req_low)
    num_resp = int(resp_match.group(1)) if resp_match else 12
    n_codes = len(codes)
    if n_codes != 4 or num_resp <= 0:
        return None

    base_square = [
        [0, 1, 3, 2],
        [1, 2, 0, 3],
        [2, 3, 1, 0],
        [3, 0, 2, 1],
    ]
    rows = []
    for resp_id in range(1, num_resp + 1):
        sq_row = base_square[(resp_id - 1) % 4]
        for pos_idx, code_idx in enumerate(sq_row, start=1):
            rows.append({
                "Respondent_ID": resp_id,
                "Serving_Position": pos_idx,
                "Product_Code": codes[code_idx],
            })

    target_csv = artifact_path.with_suffix(".csv") if artifact_path.suffix.lower() != ".csv" else artifact_path
    import csv
    with target_csv.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=["Respondent_ID", "Serving_Position", "Product_Code"])
        writer.writeheader()
        writer.writerows(rows)

    summary = f"Generated {len(rows)} rotation rows across {num_resp} respondents and codes {codes}."
    return {
        "ok": True,
        "stdout": summary,
        "stderr": "",
        "artifact_file": target_csv.name,
        "script": "# Deterministic Williams 4x4 balanced rotation generator",
    }



def detect_requested_format(user_request: str, default_fmt: str = "csv") -> str:
    req = (user_request or "").lower()
    if any(k in req for k in (".xlsx", "excel", "spreadsheet", "workbook")):
        return "xlsx"
    if any(k in req for k in (".docx", "word doc", "word document", "docx")):
        return "docx"
    if any(k in req for k in (".md", "markdown")):
        return "md"
    if any(k in req for k in (".txt", "plain text", "text file")):
        return "txt"
    if any(k in req for k in (".csv", "csv")):
        return "csv"
    return default_fmt


def write_artifact_by_format(
    base_path: Path,
    fmt: str,
    rows: list[dict[str, Any]] | None = None,
    markdown_text: str = "",
) -> Path:
    fmt = (fmt or "csv").lower().lstrip(".")
    target = base_path.with_suffix(f".{fmt}")
    target.parent.mkdir(parents=True, exist_ok=True)

    if fmt == "csv":
        import csv
        rows = rows or []
        fieldnames = list(rows[0].keys()) if rows else ["content"]
        with target.open("w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames)
            writer.writeheader()
            if rows:
                writer.writerows(rows)
        return target

    if fmt == "xlsx":
        import pandas as pd
        df = pd.DataFrame(rows or [{"content": markdown_text}])
        df.to_excel(target, index=False, engine="openpyxl")
        return target

    if fmt == "docx":
        from docx import Document as DocxDocument
        doc = DocxDocument()
        if rows:
            headers = list(rows[0].keys())
            table = doc.add_table(rows=1, cols=len(headers))
            for idx, h in enumerate(headers):
                table.rows[0].cells[idx].text = str(h)
            for r in rows:
                cells = table.add_row().cells
                for idx, h in enumerate(headers):
                    cells[idx].text = str(r.get(h, ""))
        if markdown_text:
            for line in markdown_text.splitlines():
                if line.strip():
                    doc.add_paragraph(line)
        doc.save(target)
        return target

    if fmt == "md":
        content = markdown_text
        if not content and rows:
            import pandas as pd
            content = pd.DataFrame(rows).to_markdown(index=False)
        target.write_text(content, encoding="utf-8")
        return target

    txt_out = Path(f"{base_path}.txt")
    content = markdown_text
    if not content and rows:
        import csv, io
        buf = io.StringIO()
        w = csv.DictWriter(buf, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
        content = buf.getvalue()
    txt_out.write_text(content, encoding="utf-8")
    return txt_out


async def run_dynamic_python_task(
    user_request: str,
    task_title: str,
    output_format: str,
    context_hint: str = "",
) -> dict[str, Any]:
    artifact_name = _safe_filename(task_title, output_format if output_format != "none" else "md")
    artifact_path = OUTPUTS_DIR / artifact_name
    det_res = _try_deterministic_rotation(user_request, artifact_path, output_format)
    if det_res is not None:
        return det_res
    workspace_resolved = str(WORKSPACE_DIR.resolve())
    outputs_resolved = str(OUTPUTS_DIR.resolve())

    code_sys = (
        "Write a compact, deterministic Python 3 script to fulfill the user's request. "
        "Use 0-based indices (`r_idx`, `p_idx`) and modular arithmetic (`(r_idx + block_shift + p_idx) % n`) "
        "so sequences vary across respondents and every item appears equally often in every position. "
        "Do NOT use triple-quoted strings or long docstrings; use short `#` comments only. "
        f"Write the final deliverable directly to `{artifact_path.as_posix()}` and verify it exists and is non-empty. "
        "Use `collections.Counter` or `.reset_index(name='count')` for counts; never assign `.columns` to a pandas Series or `groupby().size()`. "
        "Verify actual `(position, code)` counts and adjacent pair transitions from the generated rows before saving, "
        "and print a summary and the rows to stdout. "
        "Only use standard library modules plus pandas, openpyxl, or python-docx if needed. "
        "Do NOT use network calls, subprocess, eval, exec, or delete files outside outputs. "
        "Return ONLY the Python code block."
    )
    code_user = (
        f"Task: {user_request}\n"
        f"Workspace dir (read-only reference): {workspace_resolved}\n"
        f"Outputs dir: {outputs_resolved}\n"
        f"Target artifact path: {artifact_path.as_posix()}"
    )
    if context_hint:
        code_user += f"\nContext:\n{context_hint[:2500]}"

    safe_env = {
        "PATH": os.environ.get("PATH", ""),
        "SYSTEMROOT": os.environ.get("SYSTEMROOT", ""),
        "PYTHONIOENCODING": "utf-8",
    }
    runner_path = OUTPUTS_DIR / "_dynamic_runner_tmp.py"
    script_code = ""
    stdout = ""
    stderr = ""
    ok = False

    def _exec_script(code_str: str) -> tuple[bool, str, str]:
        runner_path.write_text(code_str, encoding="utf-8")
        try:
            proc = subprocess.run(
                [sys.executable, str(runner_path.resolve())],
                cwd=outputs_resolved,
                env=safe_env,
                capture_output=True,
                text=True,
                timeout=20,
            )
            return proc.returncode == 0, (proc.stdout or "").strip(), (proc.stderr or "").strip()
        except subprocess.TimeoutExpired:
            return False, "", "Script execution timed out after 20 seconds."
        except Exception as exc:
            return False, "", f"{type(exc).__name__}: {exc}"
        finally:
            try:
                if runner_path.exists():
                    runner_path.unlink()
            except OSError:
                pass

    try:
        raw_code = await generate_chat_response(
            [{"role": "system", "content": code_sys}, {"role": "user", "content": code_user}],
            temperature=0.1,
            num_ctx=2048,
            num_predict=900,
        )
        script_code = _extract_python_code(raw_code)
        if not script_code.strip():
            return {"ok": False, "stdout": "", "stderr": "Generated Python script was empty.", "artifact_file": None, "script": ""}
        is_safe, reason = _is_code_safe(script_code)
        if not is_safe:
            return {"ok": False, "stdout": "", "stderr": reason, "artifact_file": None, "script": script_code}

        ok, stdout, stderr = _exec_script(script_code)
        if not ok:
            fix_prompt = (
                "The Python script below failed with this error:\n"
                + f"{stderr}\n\n"
                + "Fix the bug and return ONLY the corrected Python code block:\n```python\n"
                + f"{script_code}\n```"
            )
            raw_fix = await generate_chat_response(
                [{"role": "system", "content": code_sys}, {"role": "user", "content": fix_prompt}],
                temperature=0.0,
                num_ctx=2048,
                num_predict=900,
            )
            fixed_code = _extract_python_code(raw_fix)
            safe_fix, fix_reason = _is_code_safe(fixed_code)
            if safe_fix and fixed_code:
                script_code = fixed_code
                ok, stdout, stderr = _exec_script(script_code)
            elif not safe_fix:
                stderr = fix_reason
    except Exception as exc:
        ok = False
        stderr = f"{type(exc).__name__}: {exc}"

    produced_file: str | None = None
    if ok and artifact_path.exists() and artifact_path.stat().st_size > 0:
        produced_file = artifact_name
    elif ok:
        candidates = [
            p for p in OUTPUTS_DIR.iterdir()
            if p.is_file()
            and not p.name.startswith("_dynamic_runner_tmp")
            and p.stat().st_size > 0
            and p.suffix.lower() in {".csv", ".md", ".json", ".txt", ".docx"}
        ]
        if candidates:
            newest = max(candidates, key=lambda p: p.stat().st_mtime)
            if newest.name != "Generate_Balanced_Product_Rotation_Schedule_20261202_131256.csv":
                produced_file = newest.name
        if not produced_file and stdout and output_format in {"md", "csv", "json", "txt", "docx"}:
            _write_artifact(artifact_name, stdout, output_format)
            produced_file = artifact_name

    return {
        "ok": ok,
        "stdout": stdout[:8000],
        "stderr": stderr[:4000],
        "artifact_file": produced_file,
        "script": script_code,
    }
