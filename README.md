# OpenEvolve-Research

Research Project on Evaluating Island Populations in OpenEvolve

Special Topics in Computer Science: AI for Scientific Discovery

## Evaluating Island Populations in OpenEvolve:

A controlled replication and extension that tests whether the reported advantage of fewer islands in OpenEvolve also holds with a small local language model, one inexpensive optimization task (function_minimization), and a small budget of candidate attempts.

## Research Question:

Does one island outperform five islands under a small budget of 100 cadidate attempts in a resource-constrained setting?

| Design item        | Plan                                                                                             |
| ------------------ | ------------------------------------------------------------------------------------------------ |
| Conditions         | 1 island vs. 5 islands (everything else identical)                                               |
| Task               | One inexpensive OpenEvolve example, selected before the main runs: `function_minimization`     |
| Model              | Local Ollama model `qwen3:8b`                                                                  |
| Attempts           | 100 candidate attempts per run, including invalid candidates; the initial program is not counted |
| Seeds              | Five seeds per condition (10 main runs total)                                                    |
| Primary outcome    | Best valid score within 100 attempts                                                             |
| Secondary outcomes | Invalid candidate fraction, LLM tokens, elapsed time                                             |

## Folder Map

```
ai-discov-proj/
├── openevolve/                  # OpenEvolve checkout (installed editable into the study venv)
└── OpenEvolve-Research/            # this repo
    ├── configs/
    │   ├── one_island.yaml      # condition configs: identical except database.num_islands
    │   ├── five_islands.yaml
    │   └── study_plan.yaml      # task, budget, conditions, seeds; freeze before main runs
    ├── scripts/
    │   ├── run_study.py         # launch one run with checks + provenance (use this, not openevolve-run.py)
    │   ├── summarize_runs.py    # per-run budget check, invalid fraction, tokens, best score
    │   └── check_ollama.py      # one-request connectivity check
    ├── pdf/                     # holds project proposal, project report, and project poster 
    ├── results/                 # see results/README.md (layout + registry of earlier runs)
    └── README.md
```

## Setup (Windows Powershell)

```PowerShell
cd C:\Fall26\ai-discov-proj
git clone https://github.com/algorithmicsuperintelligence/openevolve.git
cd OpenEvolve-Research
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -e ..\openevolve    # editable install of the OpenEvolve checkout
```

Start Ollama before running (it serves `http://localhost:11434`; OpenEvolve uses the
OpenAI-compatible endpoint `http://localhost:11434/v1`). No API key is needed; the configs
use the placeholder `ollama`.

```powershell
ollama pull qwen3:8b
python scripts\check_ollama.py
```

## Running

Always launch through `scripts/run_study.py.`

```PowerShell
# check everything without calling the model
python scripts\run_study.py --condition one_island --seed 42 --phase pilot --run-name pilot_v2_budget5 --budget 5 --dry-run

# pilot (short budget)
python scripts\run_study.py --condition one_island   --seed 42 --phase pilot --run-name pilot_v2_budget5 --budget 5
python scripts\run_study.py --condition five_islands --seed 42 --phase pilot --run-name pilot_v2_budget5 --budget 5

# main runs: only after configs\study_plan.yaml has status: frozen (and is committed)
python scripts\run_study.py --condition one_island --seed 1 --phase main
```

Expect about 130–175 s per attempt with `qwen3:8b` (measured in the 20-attempt pilot), so
roughly 3.5–5 h per 100-attempt run and about 42 h for all ten. (Took forever!!)

Summaries of all runs: `python scripts\summarize_runs.py --all` →
`results\summaries\runs.csv` plus one JSON per run.
