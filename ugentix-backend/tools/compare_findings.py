"""Quality beside the call count: what a run found, against the recorded baseline for the same site.

Usage:  python tools/compare_findings.py <simulation_id> [--write-baseline]
"""
from __future__ import annotations

import json
import os
import sqlite3
import sys

DB = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "ugentix.db")
BASELINE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "reference_findings_baseline.json")
SITE = "www.saucedemo.com"


def load(sim_id: str) -> dict:
    con = sqlite3.connect(DB)
    row = con.execute("select report_summary, simulation_status from simulations where simulation_id=?", (sim_id,)).fetchone()
    if not row:
        raise SystemExit(f"no run {sim_id}")
    summary = json.loads(row[0] or "{}")
    codes: dict[str, int] = {}
    for finding in summary.get("findings") or []:
        code = finding.get("code") or finding.get("issue_type") or "unknown"
        codes[code] = codes.get(code, 0) + 1
    issues = list(con.execute("select issue_id, code, recommendation from issues where simulation_id=?", (sim_id,)))
    arabic = {iid: json.loads(p or "{}") for iid, p in con.execute("select issue_id, payload from issue_arabic")}
    specific = sum(1 for iid, _code, _rec in issues if (arabic.get(iid) or {}).get("what_to_change"))
    llm = summary.get("llm") or {}
    return {"sim": sim_id, "status": row[1], "findings": summary.get("finding_count"), "codes": codes,
            "issues": len(issues), "with_action": specific,
            "calls": llm.get("calls"), "cached": llm.get("cached"), "disk": llm.get("cached_from_disk"),
            "by_purpose": llm.get("by_purpose") or {}}


def main(argv):
    if not argv:
        print(__doc__)
        return 2
    run = load(argv[0])
    print(f"run {run['sim']}  status {run['status']}  findings {run['findings']}  issue rows {run['issues']}")
    print(f"  calls {run['calls']}  cached {run['cached']}  from disk {run['disk']}  by stage {run['by_purpose']}")
    print(f"  findings with a concrete Arabic action: {run['with_action']} of {run['issues']}")
    print("  by code: " + ", ".join(f"{k} x{v}" for k, v in sorted(run["codes"].items())))
    if "--write-baseline" in argv:
        json.dump({"site": SITE, "recorded_from": run["sim"], "codes": run["codes"], "findings": run["findings"]},
                  open(BASELINE, "w"), indent=2)
        print(f"  baseline written to {BASELINE}")
        return 0
    if not os.path.exists(BASELINE):
        print("  no baseline recorded yet")
        return 0
    base = json.load(open(BASELINE))
    lost = {k: v for k, v in base["codes"].items() if run["codes"].get(k, 0) < v}
    new = {k: v for k, v in run["codes"].items() if k not in base["codes"]}
    print(f"  baseline {base['recorded_from']}: {base['findings']} findings")
    print("  LOST against baseline: " + (", ".join(f"{k} {base['codes'][k]}->{run['codes'].get(k, 0)}" for k in lost) or "none"))
    print("  new since baseline: " + (", ".join(f"{k} x{v}" for k, v in new.items()) or "none"))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
