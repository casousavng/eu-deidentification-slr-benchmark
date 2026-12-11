import urllib.request
import urllib.parse
import json
import time

headers = {'User-Agent': 'SystematicReviewSLR/1.0 (mailto:academic-slr-study@univ.pt)'}

queries = [
    # RQ1: Anonymization, Pseudonymization, Identifiability in GDPR
    '("anonymization" OR "pseudonymization") GDPR "identifiability"',
    'GDPR "anonymization" "re-identification" risk',
    'pseudonymization "GDPR" "data protection" "technical measures"',
    '"test of identifiability" GDPR "Breyer"',
    
    # RQ2: Modern PETs, Differential Privacy, Synthetic Data & Legal alignment
    '"differential privacy" GDPR compliance legal',
    'synthetic data "anonymization" GDPR privacy',
    '"k-anonymity" "differential privacy" GDPR "de-identification"',
    '"ISO/IEC 20889" de-identification anonymization',
    
    # RQ3: EU AI Act & Data Governance (Art 10, Sandboxes)
    '"AI Act" GDPR anonymization pseudonymization',
    '"EU AI Act" "privacy-preserving" machine learning',
    '"AI Act" "synthetic data" "bias detection"',
    
    # RQ4: NIS2 & Cybersecurity Standards (ISO 27001 / 27701)
    '"NIS2" pseudonymization encryption cybersecurity',
    '"NIS2" "ISO/IEC 27001" "data protection"',
    '"ISO/IEC 27701" "GDPR" pseudonymization "privacy information management"',
    '"ISO/IEC 27559" de-identification privacy framework'
]

corpus = {}

print("Starting Crossref Systematic Search (2021-2026)...")

for q in queries:
    params = urllib.parse.urlencode({
        'query': q,
        'filter': 'from-pub-date:2021-01-01,type:journal-article',
        'rows': 15,
        'select': 'DOI,title,author,container-title,published,published-print,published-online,created,type,abstract,is-referenced-by-count,publisher'
    })
    url = f"https://api.crossref.org/works?{params}"
    try:
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=12) as resp:
            data = json.loads(resp.read().decode())
            items = data.get('message', {}).get('items', [])
            print(f"Query: [{q[:40]}...] -> Found {data.get('message', {}).get('total-results', 0)} total, fetched {len(items)}")
            for it in items:
                doi = it.get('DOI', '').lower().strip()
                if not doi:
                    continue
                
                # Check pub year
                year = None
                for yk in ['published-print', 'published-online', 'published', 'created']:
                    if yk in it and 'date-parts' in it[yk] and it[yk]['date-parts']:
                        year = it[yk]['date-parts'][0][0]
                        if year: break
                
                if not year or year < 2021 or year > 2026:
                    continue
                
                title = it.get('title', [''])[0].strip()
                journal = it.get('container-title', [''])[0].strip()
                authors = []
                for a in it.get('author', []):
                    given = a.get('given', '')
                    family = a.get('family', '')
                    if family:
                        authors.append(f"{given} {family}".strip())
                
                pub_type = it.get('type', '')
                cites = it.get('is-referenced-by-count', 0)
                publisher = it.get('publisher', '')
                
                if doi not in corpus:
                    corpus[doi] = {
                        'doi': doi,
                        'title': title,
                        'journal': journal,
                        'year': year,
                        'authors': authors,
                        'type': pub_type,
                        'cites': cites,
                        'publisher': publisher,
                        'matched_queries': [q]
                    }
                else:
                    corpus[doi]['matched_queries'].append(q)
        time.sleep(0.3)
    except Exception as e:
        print(f"Error on query {q}: {e}")

print(f"\nUnique articles harvested: {len(corpus)}")

# Save raw corpus
with open('raw_corpus.json', 'w', encoding='utf-8') as f:
    json.dump(corpus, f, indent=2, ensure_ascii=False)
