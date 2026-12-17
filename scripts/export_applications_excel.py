"""Export tracked job applications from career_agent.db into a styled .xlsx workbook."""

from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR / "src"))

from career_agent.services.xlsx_io import write_xlsx_atomic

DB_PATH = ROOT_DIR / "career_agent.db"
DEFAULT_XLSX_PATH = ROOT_DIR / "applied_jobs_tracker.xlsx"


def _detect_ats(job_url: str | None, apply_url: str | None) -> str:
    combined = f"{job_url or ''} {apply_url or ''}".lower()
    if "greenhouse" in combined or "gh_jid=" in combined:
        return "Greenhouse"
    if "lever.co" in combined:
        return "Lever"
    if "ashbyhq.com" in combined:
        return "Ashby"
    if "workday" in combined:
        return "Workday"
    if "smartrecruiters" in combined:
        return "SmartRecruiters"
    return "Other"


def _friendly_status(status: str, submitted_at: str | None) -> str:
    if status == "SUBMITTED" or (submitted_at and status == "SUBMITTED"):
        return "Submitted"
    if status == "WAITING_FOR_HUMAN":
        return "Pending Security Code (Human Check)"
    if submitted_at:
        return f"Recorded ({status})"
    return status


def export_tracker(db_path: Path = DB_PATH, output_path: Path = DEFAULT_XLSX_PATH) -> Path:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        applied_rows_raw = conn.execute(
            """
            SELECT a.id, c.name AS company, j.title, j.location,
                   j.job_url, j.apply_url, a.status, a.match_score,
                   a.submitted_at, a.created_at, a.form_answers_json,
                   gr.pdf_blob_path
            FROM applications a
            JOIN job_postings j ON a.job_id = j.id
            JOIN companies c ON j.company_id = c.id
            LEFT JOIN generated_resumes gr ON a.generated_resume_id = gr.id
            WHERE a.status IN ('SUBMITTED', 'WAITING_FOR_HUMAN', 'INTERVIEWING', 'REJECTED', 'OFFER')
               OR a.submitted_at IS NOT NULL
            ORDER BY COALESCE(a.submitted_at, a.created_at) DESC
            """
        ).fetchall()

        applied_rows: list[list[Any]] = []
        for r in applied_rows_raw:
            notes = ""
            if r["form_answers_json"]:
                try:
                    parsed = json.loads(r["form_answers_json"])
                    if isinstance(parsed, dict) and parsed.get("note"):
                        notes = str(parsed["note"])
                except json.JSONDecodeError:
                    pass
            if r["status"] == "WAITING_FOR_HUMAN" and not notes:
                notes = (
                    "All form fields & tailored resume uploaded on Greenhouse; "
                    "waiting for 8-character security code sent to bitrasrinivaspavan@gmail.com."
                )
            elif r["submitted_at"] and r["status"] != "SUBMITTED" and not notes:
                notes = f"Historical record in DB with status={r['status']}."

            applied_rows.append([
                r["company"],
                r["title"],
                r["location"] or "",
                _detect_ats(r["job_url"], r["apply_url"]),
                _friendly_status(r["status"], r["submitted_at"]),
                round(float(r["match_score"]), 2) if r["match_score"] is not None else "",
                r["submitted_at"] or r["created_at"] or "",
                r["job_url"] or "",
                r["apply_url"] or "",
                r["pdf_blob_path"] or "",
                notes,
                r["id"],
            ])

        queue_rows_raw = conn.execute(
            """
            SELECT a.id, c.name AS company, j.title, j.location,
                   j.job_url, j.apply_url, a.status, a.match_score, a.created_at
            FROM applications a
            JOIN job_postings j ON a.job_id = j.id
            JOIN companies c ON j.company_id = c.id
            WHERE a.status IN ('MATCHED', 'RESUME_GENERATED', 'FORM_PREPARING')
              AND a.submitted_at IS NULL
              AND a.created_at >= '2026-12-13'
            ORDER BY a.match_score DESC, a.created_at DESC
            """
        ).fetchall()

        queue_rows: list[list[Any]] = [
            [
                r["company"],
                r["title"],
                r["location"] or "",
                _detect_ats(r["job_url"], r["apply_url"]),
                r["status"],
                round(float(r["match_score"]), 2) if r["match_score"] is not None else "",
                r["created_at"] or "",
                r["job_url"] or "",
                r["apply_url"] or "",
                r["id"],
            ]
            for r in queue_rows_raw
        ]
    finally:
        conn.close()

    sheets = [
        {
            "name": "Applied Jobs",
            "headers": [
                "Company",
                "Job Title",
                "Location",
                "ATS Platform",
                "Application Status",
                "Match Score",
                "Date / Timestamp",
                "Job URL",
                "Apply URL",
                "Resume PDF",
                "Notes / Next Action",
                "Application ID",
            ],
            "widths": [16, 30, 18, 14, 28, 12, 22, 42, 42, 46, 52, 38],
            "rows": applied_rows,
        },
        {
            "name": "Matched Queue",
            "headers": [
                "Company",
                "Job Title",
                "Location",
                "ATS Platform",
                "Pipeline Status",
                "Match Score",
                "Discovered At",
                "Job URL",
                "Apply URL",
                "Application ID",
            ],
            "widths": [16, 36, 20, 14, 18, 12, 22, 42, 42, 38],
            "rows": queue_rows,
        },
    ]
    return write_xlsx_atomic(output_path, sheets)


if __name__ == "__main__":
    out = export_tracker()
    print(f"Exported Excel tracker to: {out}")
