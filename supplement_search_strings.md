# Equivalent subscription-index search strings

These strings mirror the conceptual query used in OpenAlex/Crossref/PubMed and are provided so that the search can be repeated under institutional access.

## Scopus
```
TITLE-ABS-KEY( ( anonymization OR anonymisation OR pseudonymization OR pseudonymisation OR "de-identification" OR "differential privacy" OR "synthetic data" OR "k-anonymity" OR "membership inference" ) AND ( GDPR OR "AI Act" OR NIS2 OR "European Health Data Space" OR CJEU OR "Recital 26" OR "ISO/IEC 27701" OR "ISO/IEC 20889" OR "ISO/IEC 42001" ) ) AND PUBYEAR > 2020 AND PUBYEAR < 2027 AND ( LIMIT-TO(DOCTYPE,"ar") OR LIMIT-TO(DOCTYPE,"cp") )
```

## Web of Science (Core Collection)
```
TS=( (anonymization OR anonymisation OR pseudonymization OR pseudonymisation OR "de-identification" OR "differential privacy" OR "synthetic data" OR "k-anonymity" OR "membership inference") AND (GDPR OR "AI Act" OR NIS2 OR "European Health Data Space" OR CJEU OR "Recital 26" OR "ISO/IEC 27701" OR "ISO/IEC 20889" OR "ISO/IEC 42001") ) AND PY=2021-2026
```

## HeinOnline (Law Journal Library)
```
text:((anonymization OR anonymisation OR pseudonymization OR pseudonymisation) AND (GDPR OR "AI Act" OR "Recital 26" OR CJEU OR Breyer OR "EDPS"))
```
Date filter: 01/01/2021 – 03/11/2026.
