# Results Directory 

Layout for experiment runs:

```
results/
├── analysis   								# results for main experiment runs (used Colab)
├── pilot/<run_name>/<condition>_seed<k>/   # feasibility pilot (not used to pick a task)
├── main/<condition>_seed<k>/               # the 10 main runs (requires a frozen plan)
└── summaries/                              # compact per-run records (committed)
    ├── <same relative path>.json           # per-run summary + per-attempt table
    └── runs.csv                            # one row per run (summarize_runs.py --all)
```
