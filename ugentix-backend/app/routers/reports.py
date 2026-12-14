import json

from fastapi import APIRouter, Depends, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..database import get_db
from ..deps import current_user
from ..errors import not_found
from ..models import Application, Issue, User
from ..services.data import (get_sim, has_report, ser_issue, ser_report_details, ser_report_item, ser_sim_item,
                             simulation_id_from_report, user_issues, user_sims)

router = APIRouter(prefix="/api", tags=["reports-and-issues"])


def _issues_by_sim(db: Session, user: User) -> dict[str, list[Issue]]:
    out: dict[str, list[Issue]] = {}
    for i in sorted(user_issues(db, user), key=lambda i: i.detected_at):
        out.setdefault(i.simulation_id, []).append(i)
    return out


@router.get("/reports")
def list_reports(user: User = Depends(current_user), db: Session = Depends(get_db)):
    apps = {a.application_id: a for a in db.scalars(select(Application).where(Application.user_id == user.user_id))}
    by_sim = _issues_by_sim(db, user)
    rows = [ser_report_item(s, apps[s.application_id], by_sim.get(s.simulation_id, []))
            for s in user_sims(db, user) if has_report(s) and s.application_id in apps]
    return sorted(rows, key=lambda r: r["generated_at"], reverse=True)


@router.get("/reports/{report_id}")
def get_report(report_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    sim_id = simulation_id_from_report(report_id)
    if not sim_id:
        raise not_found("This report does not exist.")
    sim = get_sim(db, user, sim_id)
    if not has_report(sim):
        raise not_found("This report does not exist.")
    issues = list(db.scalars(select(Issue).where(Issue.simulation_id == sim_id).order_by(Issue.detected_at)))
    return ser_report_details(sim, db.get(Application, sim.application_id), issues)


@router.get("/issues")
def list_issues(user: User = Depends(current_user), db: Session = Depends(get_db)):
    names = {a.application_id: a.application_name for a in db.scalars(select(Application).where(Application.user_id == user.user_id))}
    return [{**ser_issue(i), "application_name": names.get(i.application_id, "")} for i in user_issues(db, user)]


@router.get("/reports/{report_id}/evaluation/export")
def export_evaluation(report_id: str, format: str = "json", user: User = Depends(current_user),
                     db: Session = Depends(get_db)):
    """Download the evaluation for one report as JSON or CSV.

    The rows are exactly what the evaluation screen shows: one line per configuration with the metrics that were
    actually computed for this run. A number the run could not establish is left empty rather than written as a
    zero, and the method note travels with the file so a reader knows what was and was not measured.
    """
    from .intelligence import report_intelligence
    bundle = report_intelligence(report_id, market=False, query="", budget_hours=40.0, user=user, db=db)
    evaluation = (bundle or {}).get("evaluation") or {}
    configs = evaluation.get("configurations") or evaluation.get("configs") or []
    if not configs:
        raise not_found("This report has no evaluation to export yet.")
    stamp = (evaluation.get("generated_at") or "").replace(":", "-")
    if format == "csv":
        import csv
        import io
        columns = ["configuration", "description"]
        for row in configs:
            for key in (row.get("metrics") or {}):
                if key not in columns:
                    columns.append(key)
        for row in configs:
            for key in (row.get("plan") or {}):
                name = f"plan_{key}"
                if name not in columns:
                    columns.append(name)
        buf = io.StringIO()
        writer = csv.DictWriter(buf, fieldnames=columns)
        writer.writeheader()
        for row in configs:
            flat = {"configuration": row.get("name"), "description": row.get("description")}
            flat.update({k: v for k, v in (row.get("metrics") or {}).items()})
            flat.update({f"plan_{k}": v for k, v in (row.get("plan") or {}).items()})
            writer.writerow({k: ("" if flat.get(k) is None else flat.get(k)) for k in columns})
        body = buf.getvalue()
        return Response(content=body, media_type="text/csv",
                        headers={"Content-Disposition": f'attachment; filename="ugentix-evaluation-{report_id}.csv"'})
    payload = {"report_id": report_id, "evaluation": evaluation,
               "limitations": evaluation.get("limitations"), "method": evaluation.get("method")}
    return Response(content=json.dumps(payload, ensure_ascii=False, indent=2), media_type="application/json",
                    headers={"Content-Disposition": f'attachment; filename="ugentix-evaluation-{report_id}.json"'})


@router.get("/issues/{issue_id}")
def get_issue(issue_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    issue = db.scalar(select(Issue).where(Issue.issue_id == issue_id, Issue.user_id == user.user_id))
    if not issue:
        raise not_found("This issue does not exist.")
    sim = get_sim(db, user, issue.simulation_id)
    app = db.get(Application, issue.application_id)
    return {"issue": ser_issue(issue), "application_name": app.application_name, "target_url": app.target_url,
        "simulation": ser_sim_item(sim, app),
        "evidence": [{"type": item.get("type"), "file": item.get("file"), "url": f"/api/issues/{issue_id}/evidence/{item.get('file')}",
                      "page_url": item.get("page_url"), "captured_at": item.get("captured_at"), "label": item.get("label"), "highlighted": item.get("highlighted"), "recommendation_error": item.get("recommendation_error")}
                     for item in (issue.evidence or []) if item.get("file")],
        "related_steps": [s for s in sim.journey_steps if s["agent_id"] == issue.related_agent],
        "recommendation": issue.recommendation,
    }


@router.get("/issues/{issue_id}/visual/{kind}")
def issue_visual(issue_id: str, kind: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """The two pictures a finding carries: the marked problem, and the marked place to change."""
    from fastapi.responses import Response
    from ..services.visuals import _shot_for, render
    if kind not in ("evidence", "fix"):
        raise not_found("That picture does not exist.")
    issue = db.scalar(select(Issue).where(Issue.issue_id == issue_id, Issue.user_id == user.user_id))
    if not issue:
        raise not_found("This issue does not exist.")
    try:
        data = render(issue, kind)
    except (OSError, MemoryError):
        if kind == "evidence":
            original = next((item.get("file") for item in (issue.evidence or [])
                             if item.get("file") and not item.get("preview") and item.get("type") != "fix_preview"), None)
            if original:
                return issue_evidence(issue_id, original, user, db)
        data = None
    if not data:
        raise not_found("No marked picture was stored for this finding.")
    preview_item = _shot_for(issue, "fix") if kind == "fix" else None
    return Response(content=data, media_type="image/png",
                    headers={"Cache-Control": "private, max-age=3600",
                             "X-Visual-Kind": "preview" if preview_item else "annotation",
                             "X-Visual-Paired": "true" if preview_item else "false",
                             "X-Visual-Change": str((preview_item or {}).get("change_code") or "")})


@router.get("/issues/{issue_id}/evidence/{filename}")
def issue_evidence(issue_id: str, filename: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    from pathlib import Path
    from fastapi.responses import FileResponse
    import re
    issue = db.scalar(select(Issue).where(Issue.issue_id == issue_id, Issue.user_id == user.user_id))
    if not issue or not re.fullmatch(r"[0-9a-f]{32}\.png", filename):
        raise not_found("This evidence does not exist.")
    from ..config import settings
    root = Path(__import__("os").environ.get("UGENTIX_EVIDENCE_DIR") or ".ugentix-evidence").resolve()
    allowed = {item.get("file") for item in (issue.evidence or [])}
    target = (root / filename).resolve()
    if filename not in allowed or target.parent != root or not target.is_file():
        raise not_found("This evidence does not exist.")
    return FileResponse(target, media_type="image/png", filename=filename)
