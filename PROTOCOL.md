# Review protocol (retrospective archive)

**Title:** De-identification after *EDPS v. SRB*: A Systematic Review of EU Law, Standards and Privacy Engineering, with an Empirical Test of the AI Act's Bias-Data Necessity Condition

**Protocol status:** Specified a priori relative to the v2 update search (research questions, sources, queries, eligibility, appraisal, synthesis). Not prospectively registered on PROSPERO or OSF. This file is the archival record released with the replication package.

## Research questions
- RQ1 (Identifiability): How do *Breyer*, *EDPS v. SRB* and current supervisory guidance define identifiability, and where does that place the line between pseudonymisation and anonymisation?
- RQ2 (Technical guarantees): What protection do syntactic models, differential privacy, synthetic data and cryptographic PETs provide, and how does it relate to Recital 26?
- RQ3 (Regulatory convergence): What do the amended AI Act (Article 4a), NIS2 and the EHDS require of de-identified data?
- RQ4 (Standards): How do ISO/IEC 20889, 27001, 27701 and 42001 operationalise these requirements?

## Sources and window
- Crossref REST API (journal articles; cursor pagination; no relevance cap within a 1,000-hit per-pair ceiling)
- OpenAlex (journals and conference proceedings; anonymous deep pagination may truncate)
- PubMed / NCBI E-utilities (uncapped)
- Window: 1 January 2021 – 3 November 2026
- Other methods: re-screen of the 29 studies from the capped v1 search

## Conceptual query
(T ∧ R) ∨ (T ∧ S) ∨ (R ∧ S), decomposed into term-pair queries (lists in `slr_search_v2.py`).

## Eligibility
Inclusion IC1–IC5 and exclusion EC1–EC5 as stated in Section II of the manuscript.

## Appraisal
Design-specific 0–2 scores on three criteria (doctrinal or technical); totals 5–6 high, 3–4 moderate, 0–2 low.

## Synthesis
Narrative and thematic by research question; no meta-analysis.

## Subscription indexes
Equivalent Scopus, Web of Science and HeinOnline strings are listed in `supplement_search_strings.md`. They were not executed at the time of the search because institutional access was unavailable.
