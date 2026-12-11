# Remaining steps before camera-ready / journal submission

The manuscript has been rewritten to publication structure (14 pp. IEEE). The items below are still running or need a short human lock.

## Running now (do not interrupt)
1. **E3** (`privacy_benchmark_v2.py --stage e3`): Art. 4a synthetic-audit on Cohorts B and C, 10 seeds × MST/AIM/DP-CTGAN. Resume-safe. Log: `results/log_e3.txt`.
2. **SLR retrieval** (`slr_search_v2.py`): 118 Crossref+OpenAlex term pairs + PubMed. Resume-safe via `results/slr_v2_checkpoint.json`. Log: `results/log_search.txt`.

## After those finish
```bash
.venv/bin/python slr_screen_v2.py
MPLCONFIGDIR=/tmp/mpl .venv/bin/python make_tables.py
# dual human screen of rule-based includes + 20% excludes → record Cohen's κ
tectonic main.tex
python3 "/Users/andresousa/Documents/Faculdade/Mestrado/sync_to_icloud.py"
```

## Human / institutional
- Run Scopus / WoS / HeinOnline strings in `supplement_search_strings.md` if access exists; merge unique hits and re-screen.
- Confirm ISO/IEC 27701:2025 Annex A control wording against a licensed copy.
- Deposit replication package on Zenodo; paste DOI into Declarations.
- Optional: retrospective OSF registration of `PROTOCOL.md`.

## Already done in this pass
- Legal fact-check fixes (Breyer chronology, WP216, NIS2 size, EHDS dates, Deloitte as recipient, Art. 4a wording, ISO 20889/42001).
- Canonical literature (Cohen/Nissim, Finck/Pallas, Mourby, Purtova, Stadler, Anonymeter, Rocher, Tran, Esipova).
- Union-bound risk model; Cohort B primary; public-proxy hyperparameter tuning; LiRA complete on A/B/C.
- Abstract with results; AI-use declaration; CRediT; protocol archive.
