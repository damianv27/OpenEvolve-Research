"""Summarize OpenEvolve runs from their logs.

  python scripts/summarize_runs.py RUN_DIR [RUN_DIR ...]
  python scripts/summarize_runs.py --all

Writes one JSON per run to results/summaries/ (and runs.csv with --all). Run folders
are only read. Definitions of attempts, valid candidates and tokens are in
docs/experiment_protocol.md.
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import re
import sys
from pathlib import Path

STUDY_ROOT = Path(__file__).resolve().parents[1]
RESULTS = STUDY_ROOT / "results"
SUMMARIES = RESULTS / "summaries"

TS = r"^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}),\d+ - \S+ - \w+ - "
TOK = r"(?: \| tokens: (\d+) \(prompt: (\d+), completion: (\d+)\))?"
RE_LINE_TS = re.compile(TS)
RE_START = re.compile(TS + r"Starting process-based evolution from iteration (\d+) for (\d+) iterations")
RE_ISLANDS = re.compile(TS + r"Using island-based evolution with (\d+) islands")
RE_SEED = re.compile(TS + r"Set random seed to (\d+)")
RE_INITIAL = re.compile(TS + r"Evaluated program (\S+) in [\d.]+s: (.*)$")
RE_OK = re.compile(TS + r"Iteration (\d+): Program (\S+) \(parent: (\S+)\) completed in ([\d.]+)s" + TOK + r"\s*$")
RE_METRICS = re.compile(TS + r"Metrics: (.*)$")
RE_ERR = re.compile(TS + r"Iteration (\d+) error(?: \[([\w_]+)\])?: (.*?)" + TOK + r"\s*$")
RE_TIMEOUT = re.compile(TS + r".*Iteration (\d+) timed out after")
RE_PROC_ERR = re.compile(TS + r"Error processing result from iteration (\d+): (.*)$")
RE_REJECTED = re.compile(TS + r"Database rejected program (\S+)")
RE_TOTAL_TOK = re.compile(TS + r".*Total LLM Token Usage \((\d+) calls\): total_tokens=(\d+)")


def parse_metrics(text: str) -> dict:
    metrics = {}
    err = None
    if ", error=" in text or text.startswith("error="):
        text, err = (text.split(", error=", 1) if ", error=" in text else ("", text[len("error="):]))
    for part in filter(None, (p.strip() for p in text.split(", "))):
        if "=" in part:
            k, v = part.split("=", 1)
            try:
                metrics[k] = float(v)
            except ValueError:
                metrics[k] = v
    if err is not None:
        metrics["error"] = err
    return metrics


def is_valid(metrics: dict | None) -> bool:
    if not metrics or "error" in metrics:
        return False
    rs = metrics.get("runs_successfully")
    return not (isinstance(rs, float) and rs <= 0)


def score(metrics: dict | None):
    v = (metrics or {}).get("combined_score")
    return v if isinstance(v, float) else None


def parse_log(log: Path) -> dict:
    lines = log.read_text(encoding="utf-8", errors="replace").splitlines()
    attempts: dict[int, dict] = {}
    info = {"log": str(log.relative_to(STUDY_ROOT)) if log.is_relative_to(STUDY_ROOT) else str(log),
            "requested_attempts": None, "num_islands": None, "seed_in_log": None,
            "initial_program_score": None, "rejected_programs": 0, "logged_total_tokens": None,
            "first_ts": None, "last_ts": None}
    pending_ok = None
    for line in lines:
        m = RE_LINE_TS.match(line)
        if m:
            info["first_ts"] = info["first_ts"] or m.group(1)
            info["last_ts"] = m.group(1)
        if (m := RE_START.match(line)):
            info["requested_attempts"] = int(m.group(3))
        elif (m := RE_ISLANDS.match(line)):
            info["num_islands"] = int(m.group(2))
        elif (m := RE_SEED.match(line)):
            info["seed_in_log"] = int(m.group(2))
        elif (m := RE_INITIAL.match(line)) and info["initial_program_score"] is None:
            info["initial_program_score"] = score(parse_metrics(m.group(3)))
        elif (m := RE_OK.match(line)):
            it = int(m.group(2))
            pending_ok = attempts[it] = {
                "iteration": it, "outcome": "program", "program_id": m.group(3), "parent_id": m.group(4),
                "seconds": float(m.group(5)), "tokens": int(m.group(6)) if m.group(6) else None,
                "prompt_tokens": int(m.group(7)) if m.group(7) else None,
                "completion_tokens": int(m.group(8)) if m.group(8) else None, "metrics": None}
            continue
        elif (m := RE_METRICS.match(line)) and pending_ok is not None:
            pending_ok["metrics"] = parse_metrics(m.group(2))
        elif (m := RE_ERR.match(line)):
            it = int(m.group(2))
            attempts[it] = {"iteration": it, "outcome": "no_program", "mode": m.group(3), "error": m.group(4),
                            "tokens": int(m.group(5)) if m.group(5) else None,
                            "prompt_tokens": int(m.group(6)) if m.group(6) else None,
                            "completion_tokens": int(m.group(7)) if m.group(7) else None}
        elif (m := RE_TIMEOUT.match(line)):
            it = int(m.group(2))
            attempts[it] = {"iteration": it, "outcome": "no_program", "error": "iteration timed out", "tokens": None}
        elif (m := RE_PROC_ERR.match(line)):
            it = int(m.group(2))
            attempts.setdefault(it, {"iteration": it, "outcome": "no_program", "error": m.group(3), "tokens": None})
        elif RE_REJECTED.match(line):
            info["rejected_programs"] += 1
        elif (m := RE_TOTAL_TOK.match(line)):
            info["logged_total_tokens"] = int(m.group(3))
        pending_ok = None
    return {"info": info, "attempts": attempts}


def trace_counts(run_dir: Path) -> dict | None:
    ok, fail = run_dir / "evolution_trace.jsonl", run_dir / "evolution_trace_failures.jsonl"
    if not ok.exists() and not fail.exists():
        return None
    count = lambda p: sum(1 for l in p.read_text(encoding="utf-8").splitlines() if l.strip()) if p.exists() else 0
    return {"trace_programs": count(ok), "trace_failures": count(fail)}


def summarize(run_dir: Path) -> dict:
    logs = sorted((run_dir / "logs").glob("openevolve_*.log"))
    if not logs:
        raise FileNotFoundError(f"no logs/openevolve_*.log in {run_dir}")
    if len(logs) > 1:
        print(f"WARNING: {run_dir} has {len(logs)} logs (resumed or repeated run?); using the last one",
              file=sys.stderr)
    parsed = parse_log(logs[-1])
    info, attempts = parsed["info"], parsed["attempts"]
    its = sorted(attempts)
    n = len(its)
    valid = [attempts[i] for i in its if attempts[i]["outcome"] == "program" and is_valid(attempts[i]["metrics"])]
    no_prog = sum(1 for i in its if attempts[i]["outcome"] == "no_program")
    eval_invalid = n - len(valid) - no_prog
    best_gen, best_it = None, None
    for a in valid:
        s = score(a["metrics"])
        if s is not None and (best_gen is None or s > best_gen):
            best_gen, best_it = s, a["iteration"]
    init = info["initial_program_score"]
    tok = [attempts[i].get("tokens") for i in its]
    manifest_path = run_dir / "run_manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.exists() else {}
    fmt = "%Y-%m-%d %H:%M:%S"
    log_elapsed = ((dt.datetime.strptime(info["last_ts"], fmt) - dt.datetime.strptime(info["first_ts"], fmt))
                   .total_seconds() if info["first_ts"] else None)
    expected = list(range(1, (info["requested_attempts"] or 0) + 1))
    rec = {
        "run_dir": str(run_dir.relative_to(STUDY_ROOT)) if run_dir.is_relative_to(STUDY_ROOT) else str(run_dir),
        "condition": manifest.get("condition"), "phase": manifest.get("phase"),
        "num_islands": info["num_islands"], "seed": info["seed_in_log"],
        "budget_requested": info["requested_attempts"], "attempts_logged": n,
        "budget_met_exactly": n == info["requested_attempts"] and its == expected,
        "missing_iterations": sorted(set(expected) - set(its)),
        "valid_candidates": len(valid), "invalid_no_program": no_prog, "invalid_evaluation": eval_invalid,
        "invalid_fraction": round((n - len(valid)) / n, 4) if n else None,
        "initial_program_score": init,
        "best_valid_score_generated": best_gen, "best_valid_iteration": best_it,
        "best_valid_score_incl_initial": max([s for s in (init, best_gen) if s is not None], default=None),
        "tokens_total": sum(t for t in tok if t) if n else 0,
        "tokens_prompt": sum(attempts[i].get("prompt_tokens") or 0 for i in its),
        "tokens_completion": sum(attempts[i].get("completion_tokens") or 0 for i in its),
        "attempts_without_token_usage": sum(1 for t in tok if t is None),
        "logged_total_tokens": info["logged_total_tokens"],
        "elapsed_s_log": log_elapsed, "wall_time_s_manifest": manifest.get("wall_time_s"),
        "rejected_programs": info["rejected_programs"],
        "log": info["log"],
    }
    tc = trace_counts(run_dir)
    if tc:
        rec.update(tc)
        rec["trace_matches_log"] = (tc["trace_programs"] + tc["trace_failures"] == n)
    rec["attempts"] = [attempts[i] for i in its]
    return rec


def find_run_dirs() -> list[Path]:
    return sorted({p.parent.parent for p in RESULTS.rglob("logs/openevolve_*.log")})


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("run_dirs", nargs="*", type=Path)
    ap.add_argument("--all", action="store_true")
    args = ap.parse_args()
    dirs = find_run_dirs() if args.all else [d.resolve() for d in args.run_dirs]
    if not dirs:
        ap.error("give run dirs or --all")
    SUMMARIES.mkdir(parents=True, exist_ok=True)
    rows = []
    for d in dirs:
        rec = summarize(d)
        rel = Path(rec["run_dir"])
        out = SUMMARIES / (rel.relative_to("results") if rel.parts[0] == "results" else Path(rel.name))
        out = out.with_suffix(".json") if out.suffix == "" else out.parent / (out.name + ".json")
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(rec, indent=2), encoding="utf-8")
        rows.append({k: v for k, v in rec.items() if k != "attempts"})
        flag = "OK" if rec["budget_met_exactly"] else "BUDGET MISMATCH"
        print(f"{rec['run_dir']}: islands={rec['num_islands']} attempts={rec['attempts_logged']}/"
              f"{rec['budget_requested']} [{flag}] valid={rec['valid_candidates']} "
              f"invalid_frac={rec['invalid_fraction']} best_gen={rec['best_valid_score_generated']} "
              f"tokens={rec['tokens_total']} elapsed={rec['elapsed_s_log']}s")
    if args.all:
        with open(SUMMARIES / "runs.csv", "w", newline="", encoding="utf-8") as f:
            fieldnames = list(dict.fromkeys(k for r in rows for k in r))
            w = csv.DictWriter(f, fieldnames=fieldnames, restval="")
            w.writeheader()
            for r in rows:
                w.writerow({k: (json.dumps(v) if isinstance(v, list) else v) for k, v in r.items()})


if __name__ == "__main__":
    main()
