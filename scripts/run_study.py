"""Run one OpenEvolve experiment for the island study.

Checks the configs, writes a per-run config with the seed and budget, runs OpenEvolve
in UTF-8 mode, and saves a manifest next to the results.

Examples:
  python scripts/run_study.py --condition one_island --seed 42 --phase pilot --run-name test --budget 5 --dry-run
  python scripts/run_study.py --condition five_islands --seed 1 --phase main
"""

from __future__ import annotations

import argparse
import copy
import dataclasses
import datetime as dt
import hashlib
import json
import os
import platform
import subprocess
import sys
import time
import typing
import urllib.request
from pathlib import Path

import yaml

STUDY_ROOT = Path(__file__).resolve().parents[1]
CONFIG_DIR = STUDY_ROOT / "configs"
PLAN_PATH = CONFIG_DIR / "study_plan.yaml"
RESULTS_DIR = STUDY_ROOT / "results"
PHASES = ("smoke", "pilot", "main")


def fail(msg: str) -> typing.NoReturn:
    print(f"ERROR: {msg}", file=sys.stderr)
    sys.exit(2)


def load_yaml(path: Path) -> dict:
    if not path.is_file():
        fail(f"config file not found: {path}")
    with open(path, "r", encoding="utf-8") as f:
        data = yaml.safe_load(f)
    if not isinstance(data, dict):
        fail(f"{path} is not a YAML mapping")
    return data


def openevolve_root() -> Path:
    try:
        import openevolve  # noqa: F401
    except ImportError:
        fail("openevolve is not importable; activate the study venv (.venv)")
    import openevolve as oe

    root = Path(oe.__file__).resolve().parents[1]
    if not (root / "openevolve-run.py").is_file():
        fail(f"openevolve-run.py not found next to the installed package ({root})")
    return root


def _dataclass_of(tp):
    if dataclasses.is_dataclass(tp):
        return tp, False
    origin = typing.get_origin(tp)
    args = [a for a in typing.get_args(tp) if a is not type(None)]
    if origin in (list, typing.List) and args and dataclasses.is_dataclass(args[0]):
        return args[0], True
    if args and len(args) == 1 and dataclasses.is_dataclass(args[0]):
        return args[0], False
    return None, False


def unknown_keys(data: dict, cls, prefix: str = "") -> list[str]:
    # OpenEvolve silently ignores misspelled keys, so look for them ourselves.
    hints = typing.get_type_hints(cls, globalns=vars(sys.modules[cls.__module__]),
                                  localns={"LLMInterface": typing.Any})
    names = {f.name for f in dataclasses.fields(cls)}
    bad = []
    for key, value in data.items():
        path = f"{prefix}{key}"
        if key not in names:
            bad.append(path)
            continue
        sub, is_list = _dataclass_of(hints.get(key))
        if sub is None:
            continue
        if is_list and isinstance(value, list):
            for i, item in enumerate(value):
                if isinstance(item, dict):
                    bad += unknown_keys(item, sub, f"{path}[{i}].")
        elif isinstance(value, dict):
            bad += unknown_keys(value, sub, f"{path}.")
    return bad


def without_islands(cfg: dict) -> dict:
    c = copy.deepcopy(cfg)
    c.get("database", {}).pop("num_islands", None)
    return c


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def git_info(repo: Path) -> dict:
    def run(*args):
        try:
            return subprocess.run(["git", "-C", str(repo), *args], capture_output=True,
                                  text=True, timeout=20).stdout.strip()
        except Exception as e:
            return f"unavailable: {e}"

    return {"commit": run("rev-parse", "HEAD"), "describe": run("describe", "--tags", "--always"),
            "dirty_files": [l for l in run("status", "--porcelain").splitlines() if l]}


def ollama_model_info(api_base: str, model: str) -> dict:
    base = api_base.rstrip("/")
    if base.endswith("/v1"):
        base = base[:-3]
    if not any(h in base for h in ("localhost", "127.0.0.1", "[::1]")):
        return {"checked": False, "reason": "non-local endpoint"}
    try:
        with urllib.request.urlopen(f"{base}/api/tags", timeout=5) as r:
            tags = json.load(r)
    except Exception as e:
        return {"checked": True, "reachable": False, "error": str(e)}
    for m in tags.get("models", []):
        if m.get("name") == model or m.get("model") == model:
            return {"checked": True, "reachable": True, "found": True, "name": m.get("name"),
                    "digest": m.get("digest"), "size": m.get("size"),
                    "details": m.get("details")}
    return {"checked": True, "reachable": True, "found": False,
            "available": [m.get("name") for m in tags.get("models", [])]}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--condition", required=True)
    ap.add_argument("--seed", type=int, required=True)
    ap.add_argument("--phase", choices=PHASES, required=True)
    ap.add_argument("--budget", type=int, default=None,
                    help="candidate attempts; smoke/pilot only (main always uses the plan's budget)")
    ap.add_argument("--run-name", default=None,
                    help="pilot/smoke only: subfolder name grouping runs, e.g. pilot_v2")
    ap.add_argument("--dry-run", action="store_true",
                    help="validate and print the command without creating files or calling the LLM")
    ap.add_argument("--skip-ollama-check", action="store_true")
    args = ap.parse_args()

    plan = load_yaml(PLAN_PATH)
    conditions = plan.get("conditions", {})
    if args.condition not in conditions:
        fail(f"unknown condition {args.condition!r}; choose from {sorted(conditions)}")
    if len(conditions) != 2:
        fail("study_plan.yaml must define exactly the two study conditions")

    budget = plan["budget"]
    if args.phase == "main":
        if plan.get("status") != "frozen":
            fail("main runs require configs/study_plan.yaml status: frozen (commit it first)")
        if args.budget not in (None, budget):
            fail(f"main runs must use the frozen budget ({budget})")
        if args.seed not in plan["main_seeds"]:
            fail(f"seed {args.seed} is not in main_seeds {plan['main_seeds']}")
        if args.run_name:
            fail("--run-name is not used for main runs")
    elif args.budget is not None:
        budget = args.budget
    if budget < 1:
        fail("budget must be >= 1")

    oe_root = openevolve_root()
    from openevolve.config import Config

    cfgs = {name: load_yaml(CONFIG_DIR / c["config"]) for name, c in conditions.items()}
    for name, cfg in cfgs.items():
        bad = unknown_keys(cfg, Config)
        if bad:
            fail(f"{conditions[name]['config']}: unknown config keys (OpenEvolve would silently ignore them): {bad}")
        got = cfg.get("database", {}).get("num_islands")
        if got != conditions[name]["num_islands"]:
            fail(f"{conditions[name]['config']}: database.num_islands={got}, plan says {conditions[name]['num_islands']}")
    a, b = (without_islands(c) for c in cfgs.values())
    if a != b:
        fail("the two condition configs differ in more than database.num_islands; fix before running")

    cond_cfg_path = CONFIG_DIR / conditions[args.condition]["config"]
    run_cfg = copy.deepcopy(cfgs[args.condition])
    run_cfg["random_seed"] = args.seed
    run_cfg["max_iterations"] = budget
    tdir = run_cfg.get("prompt", {}).get("template_dir")
    if tdir and not Path(tdir).is_absolute():
        run_cfg["prompt"]["template_dir"] = str((cond_cfg_path.parent / tdir).resolve())
    if tdir and not Path(run_cfg["prompt"]["template_dir"]).is_dir():
        fail(f"prompt.template_dir does not exist: {run_cfg['prompt']['template_dir']}")

    resolved = Config.from_dict(copy.deepcopy(run_cfg))
    assert resolved.database.num_islands == conditions[args.condition]["num_islands"]
    assert resolved.max_iterations == budget and resolved.random_seed == args.seed

    task = plan["task"]
    initial = (oe_root / task["initial_program"]).resolve()
    evaluator = (oe_root / task["evaluator"]).resolve()
    for p in (initial, evaluator):
        if not p.is_file():
            fail(f"task file not found: {p}")

    leaf = f"{args.condition}_seed{args.seed}"
    out_dir = RESULTS_DIR / args.phase / (args.run_name or "") / leaf if args.phase != "main" \
        else RESULTS_DIR / "main" / leaf
    if args.phase != "main" and not args.run_name:
        fail("--run-name is required for smoke/pilot runs (e.g. --run-name pilot_v2_budget5)")
    if out_dir.exists():
        fail(f"output directory already exists, refusing to overwrite: {out_dir}")

    run_cfg_path = out_dir / "run_config.yaml"
    cmd = [sys.executable, "-X", "utf8", str(oe_root / "openevolve-run.py"), str(initial),
           str(evaluator), "--config", str(run_cfg_path), "--iterations", str(budget),
           "--output", str(out_dir)]

    print(f"condition={args.condition} islands={resolved.database.num_islands} seed={args.seed} "
          f"budget={budget} phase={args.phase}")
    print(f"population_size={resolved.database.population_size} archive_size={resolved.database.archive_size} "
          f"migration_interval={resolved.database.migration_interval} migration_rate={resolved.database.migration_rate} "
          f"parallel_evaluations={resolved.evaluator.parallel_evaluations} "
          f"diff_based_evolution={resolved.diff_based_evolution}")
    print(f"model={[m.name for m in resolved.llm.models]} api_base={resolved.llm.api_base} "
          f"timeout={resolved.llm.timeout}s retries={resolved.llm.retries} max_tokens={resolved.llm.max_tokens}")
    print(f"output={out_dir}")
    print("command:", " ".join(f'"{c}"' if " " in c else c for c in cmd))

    model_name = resolved.llm.models[0].name if resolved.llm.models else None
    ollama = {"checked": False, "reason": "--skip-ollama-check"}
    if not args.skip_ollama_check:
        ollama = ollama_model_info(resolved.llm.api_base, model_name)
        print(f"ollama: {ollama}")
        if not ollama.get("found", not ollama.get("checked", False)):
            fail("Ollama is not reachable or the model is not pulled (use --skip-ollama-check to override)")

    if args.dry_run:
        print("dry run: nothing written, nothing launched")
        return

    out_dir.mkdir(parents=True)
    with open(run_cfg_path, "w", encoding="utf-8") as f:
        f.write(f"# Generated by scripts/run_study.py from configs/{cond_cfg_path.name}; do not edit.\n")
        yaml.safe_dump(run_cfg, f, sort_keys=False, allow_unicode=True)

    manifest = {
        "study": "Evaluating Island Populations in OpenEvolve",
        "phase": args.phase, "run_name": args.run_name, "condition": args.condition,
        "num_islands": resolved.database.num_islands, "seed": args.seed, "budget": budget,
        "plan_status": plan.get("status"),
        "base_config": str(cond_cfg_path.relative_to(STUDY_ROOT)
                           if cond_cfg_path.is_relative_to(STUDY_ROOT) else cond_cfg_path),
        "base_config_sha256": sha256(cond_cfg_path),
        "study_plan_sha256": sha256(PLAN_PATH),
        "prompt_templates": {p.name: sha256(p) for p in sorted(Path(run_cfg["prompt"]["template_dir"]).glob("*.txt"))}
        if tdir else {},
        "task": {"name": task["name"], "initial_program": str(initial), "initial_program_sha256": sha256(initial),
                 "evaluator": str(evaluator), "evaluator_sha256": sha256(evaluator)},
        "openevolve": {"root": str(oe_root), **git_info(oe_root),
                       "version": __import__("openevolve").__version__},
        "study_repo": git_info(STUDY_ROOT),
        "ollama": ollama,
        "python": sys.version, "platform": platform.platform(),
        "command": cmd,
        "started_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
    }
    manifest_path = out_dir / "run_manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")

    # Without UTF-8 mode, Windows drops every log line that contains an emoji.
    env = dict(os.environ, PYTHONUTF8="1", PYTHONIOENCODING="utf-8")
    t0 = time.perf_counter()
    try:
        rc = subprocess.call(cmd, cwd=str(oe_root), env=env)
    except KeyboardInterrupt:
        rc = -2
    manifest["finished_utc"] = dt.datetime.now(dt.timezone.utc).isoformat()
    manifest["wall_time_s"] = round(time.perf_counter() - t0, 2)
    manifest["exit_code"] = rc
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(f"exit code {rc}; wall time {manifest['wall_time_s']} s")

    subprocess.call([sys.executable, "-X", "utf8", str(STUDY_ROOT / "scripts" / "summarize_runs.py"), str(out_dir)])
    sys.exit(rc)


if __name__ == "__main__":
    main()
