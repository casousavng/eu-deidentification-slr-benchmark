# De-identification in Modern European Data Governance (2021–2026) — Replication Package

Replication package for the systematic literature review and empirical clinical privacy benchmark:

> **De-identification in Modern European Data Governance: A Systematic Literature Review (2021–2026)**
> Carlos André Sousa, Miguel Ângelo Magalhães, and Pedro Carneiro
> Polytechnic Institute Gaya (ISPGAYA), Vila Nova de Gaia, Portugal

## Contents

| File | Description |
| :--- | :--- |
| `multi_source_slr_search.py` | PRISMA 2020 multi-database retrieval script querying **Crossref REST API**, **OpenAlex REST API**, and **PubMed E-utilities** (15 structured queries + 3 clinical/EHDS queries, 2021-01-01 to 2026-11-03). |
| `multi_source_slr_results.json` | Exact multi-database retrieval snapshot ($n = 786$ raw records: 375 Crossref, 321 OpenAlex, 90 PubMed; $n = 607$ unique DOIs after deduplication). |
| `clinical_privacy_benchmark.py` | Zero-dependency Python 3 empirical privacy benchmark over a deterministic EHDS-style clinical cohort ($N = 4{,}000$, 12% underrepresented minority subgroup, 242 EHR features, 5 seeds), implementing (1) quasi-identifier linkage ($\xi_{\text{QI}}$) & syntactic $k$-anonymity collapse, and (2) Poisson-subsampled DP-SGD with exact numerical subsampled Gaussian Rényi Differential Privacy (RDP) accounting ($\delta = 10^{-4} \ll 1/N_{\text{train}}$). |
| `clinical_privacy_benchmark_results.json` | Exact numerical outputs reported in Table IV and Fig. 3 of the paper. |
| `references.bib` | Complete 55-entry BibTeX database (29 EU-aligned SLR corpus studies with verified DOIs, 8 foundational mathematical works, and 18 primary EU legislative, judicial, supervisory, and ISO/IEC sources). |

## Reproduction

Requires only Python 3.9+ standard library (zero external dependencies):

```bash
# 1. Reproduce Section VIII.A empirical privacy benchmark (Table IV & Fig. 3)
python3 clinical_privacy_benchmark.py

# 2. Re-run PRISMA 2020 multi-database metadata harvest (Crossref, OpenAlex, PubMed)
python3 multi_source_slr_search.py
```

## Summary of Empirical Results (Table IV)

| Regime | $\sigma$ | Test AUROC | Majority | Minority (12%) | Gap ($\Delta$) | MIA AUROC |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| Non-DP ($\epsilon = \infty$) | 0.00 | $0.777 \pm 0.004$ | 0.755 | 0.897 | $-0.141$ | 0.534 |
| $\epsilon = 10.0$ | 0.70 | $0.785 \pm 0.002$ | 0.798 | 0.691 | $+0.107$ | 0.526 |
| $\epsilon = 3.0$ | 1.19 | $0.780 \pm 0.004$ | 0.794 | 0.680 | $+0.114$ | 0.525 |
| $\epsilon = 1.0$ | 2.65 | $0.756 \pm 0.008$ | 0.771 | 0.644 | $+0.127$ | 0.521 |
| $\epsilon = 0.5$ | 4.99 | $0.711 \pm 0.014$ | 0.727 | 0.602 | $+0.125$ | 0.517 |
| $\epsilon = 0.2$ | 12.11 | $0.617 \pm 0.023$ | 0.629 | 0.538 | $+0.090$ | 0.509 |

## License

Released under the [MIT License](LICENSE).
