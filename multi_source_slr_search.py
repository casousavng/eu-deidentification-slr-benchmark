import json
import time
import urllib.parse
import urllib.request

HEADERS = {'User-Agent': 'SystematicReviewSLR/3.0 (mailto:carlos@ispgaya.pt)'}

QUERIES = [
    # RQ1
    '("anonymization" OR "pseudonymization") GDPR "identifiability"',
    'GDPR "anonymization" "re-identification" risk',
    'pseudonymization "GDPR" "data protection" "technical measures"',
    '"test of identifiability" GDPR "Breyer"',
    # RQ2
    '"differential privacy" GDPR compliance legal',
    'synthetic data "anonymization" GDPR privacy',
    '"k-anonymity" "differential privacy" GDPR "de-identification"',
    '"ISO/IEC 20889" de-identification anonymization',
    # RQ3
    '"AI Act" GDPR anonymization pseudonymization',
    '"EU AI Act" "privacy-preserving" machine learning',
    '"AI Act" "synthetic data" "bias detection"',
    # RQ4
    '"NIS2" pseudonymization encryption cybersecurity',
    '"NIS2" "ISO/IEC 27001" "data protection"',
    '"ISO/IEC 27701" "GDPR" pseudonymization "privacy information management"',
    '"ISO/IEC 27559" de-identification privacy framework',
]

PUBMED_QUERIES = [
    '("GDPR"[Title/Abstract] OR "EHDS"[Title/Abstract] OR "European Health Data Space"[Title/Abstract]) AND ("anonymization"[Title/Abstract] OR "pseudonymization"[Title/Abstract] OR "de-identification"[Title/Abstract])',
    '("differential privacy"[Title/Abstract] OR "synthetic data"[Title/Abstract]) AND ("clinical"[Title/Abstract] OR "healthcare"[Title/Abstract]) AND ("GDPR"[Title/Abstract] OR "re-identification"[Title/Abstract])',
    '("EU AI Act"[Title/Abstract] OR "AI Act"[Title/Abstract]) AND ("healthcare"[Title/Abstract] OR "medical"[Title/Abstract]) AND ("privacy"[Title/Abstract] OR "GDPR"[Title/Abstract])',
]


def fetch_json(url, timeout=15, retries=4):
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers=HEADERS)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode('utf-8'))
        except urllib.error.HTTPError as e:
            if e.code == 429 and attempt < retries - 1:
                time.sleep(1.5 * (attempt + 1))
                continue
            raise
        except Exception:
            if attempt < retries - 1:
                time.sleep(1.0 * (attempt + 1))
                continue
            raise


def run_search():
    counts = {'crossref_raw': 0, 'openalex_raw': 0, 'pubmed_raw': 0}
    records = {}

    def add_record(doi, source, meta):
        d = doi.lower().strip()
        if d.startswith('https://doi.org/'):
            d = d[len('https://doi.org/'):]
        elif d.startswith('http://dx.doi.org/'):
            d = d[len('http://dx.doi.org/'):]
        if not d or '/' not in d:
            return
        if d not in records:
            records[d] = {
                'doi': d,
                'sources': [source],
                'title': meta.get('title', ''),
                'journal': meta.get('journal', ''),
                'publisher': meta.get('publisher', ''),
                'year': meta.get('year'),
                'cites': meta.get('cites', 0),
                'pages': meta.get('pages', ''),
                'volume': meta.get('volume', ''),
                'issue': meta.get('issue', ''),
                'authors': meta.get('authors', []),
            }
        else:
            if source not in records[d]['sources']:
                records[d]['sources'].append(source)
            if meta.get('cites', 0) > records[d]['cites']:
                records[d]['cites'] = meta.get('cites', 0)
            for k in ['pages', 'volume', 'issue', 'publisher', 'journal']:
                if not records[d].get(k) and meta.get(k):
                    records[d][k] = meta[k]

    # 1. Crossref REST API (rows=25 per query)
    print('=== 1. Crossref REST API ===')
    for idx, q in enumerate(QUERIES, 1):
        params = urllib.parse.urlencode({
            'query': q,
            'filter': 'from-pub-date:2021-01-01,until-pub-date:2026-11-03,type:journal-article',
            'rows': 25,
            'select': 'DOI,title,author,container-title,published,published-print,published-online,created,type,is-referenced-by-count,publisher,volume,issue,page,article-number'
        })
        try:
            data = fetch_json(f'https://api.crossref.org/works?{params}')
            items = data.get('message', {}).get('items', [])
            counts['crossref_raw'] += len(items)
            for it in items:
                doi = it.get('DOI', '')
                year = None
                for yk in ['published-print', 'published-online', 'published', 'created']:
                    if yk in it and 'date-parts' in it[yk] and it[yk]['date-parts']:
                        year = it[yk]['date-parts'][0][0]
                        if year:
                            break
                if not year or year < 2021 or year > 2026:
                    continue
                authors = [f"{a.get('family', '')}, {a.get('given', '')}".strip(', ')
                           for a in it.get('author', []) if a.get('family')]
                pages = it.get('page') or it.get('article-number') or ''
                add_record(doi, 'Crossref', {
                    'title': (it.get('title') or [''])[0],
                    'journal': (it.get('container-title') or [''])[0],
                    'publisher': it.get('publisher', ''),
                    'year': year,
                    'cites': it.get('is-referenced-by-count', 0),
                    'pages': pages,
                    'volume': it.get('volume', ''),
                    'issue': it.get('issue', ''),
                    'authors': authors,
                })
        except Exception as e:
            print(f'  Crossref Q{idx} err: {e}')
        time.sleep(0.45)
    print(f"Crossref raw hits: {counts['crossref_raw']} | Unique so far: {len(records)}")

    # 2. OpenAlex REST API (per-page=25 per query)
    print('=== 2. OpenAlex REST API ===')
    for idx, q in enumerate(QUERIES, 1):
        clean_q = q.replace('"', '').replace('(', '').replace(')', '').replace(' OR ', ' ')
        params = urllib.parse.urlencode({
            'search': clean_q,
            'filter': 'from_publication_date:2021-01-01,to_publication_date:2026-11-03,type:article',
            'per-page': 25,
            'mailto': 'carlos@ispgaya.pt',
        })
        try:
            data = fetch_json(f'https://api.openalex.org/works?{params}')
            items = data.get('results', [])
            counts['openalex_raw'] += len(items)
            for it in items:
                doi = it.get('doi') or ''
                if not doi:
                    continue
                yr = it.get('publication_year')
                if not yr or yr < 2021 or yr > 2026:
                    continue
                loc = (it.get('primary_location') or {}).get('source') or {}
                bib = it.get('biblio') or {}
                fp, lp = bib.get('first_page') or '', bib.get('last_page') or ''
                pages = f'{fp}-{lp}' if fp and lp and fp != lp else (fp or '')
                authors = [a.get('author', {}).get('display_name', '')
                           for a in it.get('authorships', []) if a.get('author', {}).get('display_name')]
                add_record(doi, 'OpenAlex', {
                    'title': it.get('title') or '',
                    'journal': loc.get('display_name') or '',
                    'publisher': loc.get('host_organization_name') or '',
                    'year': yr,
                    'cites': it.get('cited_by_count', 0),
                    'pages': pages,
                    'volume': bib.get('volume') or '',
                    'issue': bib.get('issue') or '',
                    'authors': authors,
                })
        except Exception as e:
            print(f'  OpenAlex Q{idx} err: {e}')
        time.sleep(0.55)
    print(f"OpenAlex raw hits: {counts['openalex_raw']} | Unique so far: {len(records)}")

    # 3. PubMed E-utilities API
    print('=== 3. PubMed E-utilities ===')
    pmids = []
    for idx, pq in enumerate(PUBMED_QUERIES, 1):
        params = urllib.parse.urlencode({
            'db': 'pubmed',
            'term': f'({pq}) AND ("2021/01/01"[PDAT] : "2026/11/03"[PDAT])',
            'retmax': 30,
            'retmode': 'json',
        })
        try:
            data = fetch_json(f'https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi?{params}')
            ids = data.get('esearchresult', {}).get('idlist', [])
            counts['pubmed_raw'] += len(ids)
            pmids.extend(ids)
        except Exception as e:
            print(f'  PubMed Q{idx} err: {e}')
        time.sleep(0.35)

    unique_pmids = list(dict.fromkeys(pmids))
    if unique_pmids:
        for i in range(0, len(unique_pmids), 30):
            chunk = ','.join(unique_pmids[i:i+30])
            params = urllib.parse.urlencode({'db': 'pubmed', 'id': chunk, 'retmode': 'json'})
            try:
                sdata = fetch_json(f'https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esummary.fcgi?{params}')
                res = sdata.get('result', {})
                for pid in unique_pmids[i:i+30]:
                    item = res.get(pid)
                    if not item:
                        continue
                    doi = ''
                    for aid in item.get('articleids', []):
                        if aid.get('idtype') == 'doi':
                            doi = aid.get('value', '')
                            break
                    if not doi:
                        continue
                    pubdate = item.get('pubdate', '')
                    yr = int(pubdate[:4]) if pubdate[:4].isdigit() else None
                    if not yr or yr < 2021 or yr > 2026:
                        continue
                    add_record(doi, 'PubMed', {
                        'title': item.get('title', '').rstrip('.'),
                        'journal': item.get('fulljournalname') or item.get('source', ''),
                        'publisher': '',
                        'year': yr,
                        'cites': 0,
                        'pages': item.get('pages', ''),
                        'volume': item.get('volume', ''),
                        'issue': item.get('issue', ''),
                        'authors': [a.get('name', '') for a in item.get('authors', [])],
                    })
            except Exception as e:
                print(f'  PubMed esummary err: {e}')
            time.sleep(0.35)

    total_raw = counts['crossref_raw'] + counts['openalex_raw'] + counts['pubmed_raw']
    print(f"\n=== SUMMARY ===")
    print(f"Crossref raw : {counts['crossref_raw']}")
    print(f"OpenAlex raw : {counts['openalex_raw']}")
    print(f"PubMed raw   : {counts['pubmed_raw']}")
    print(f"Total raw    : {total_raw}")
    print(f"Unique DOIs  : {len(records)}")
    print(f"Duplicates   : {total_raw - len(records)}")

    # Automated title/venue keyword screening
    kw_legal = ['gdpr', 'general data protection', 'identifiability', 'breyer', 'srb', 'edpb', 'european', 'eu ', 'privacy law', 'data protection', 'ehds', 'health data space']
    kw_tech = ['anonymiz', 'anonymis', 'pseudonymiz', 'pseudonymis', 'differential privacy', 'k-anonymity', 'de-identification', 'synthetic data', 'membership inference', 're-identification', 'privacy-preserving', 'homomorphic']
    kw_reg = ['ai act', 'artificial intelligence act', 'nis2', 'nis 2', 'iso/iec 27701', 'iso 27701', 'iso/iec 20889', 'iso 20889', 'iso/iec 27001', 'iso 27001', 'iso/iec 27559', 'iso/iec 42001', 'cybersecurity', 'ehds']

    screened = []
    for d, r in records.items():
        t = f"{r['title']} {r['journal']}".lower()
        if 'ssrn' in t or 'arxiv' in t or 'biorxiv' in t or 'medrxiv' in t or 'preprint' in t:
            continue
        has_tech = any(k in t for k in kw_tech)
        has_legal = any(k in t for k in kw_legal)
        has_reg = any(k in t for k in kw_reg)
        if (has_tech and has_legal) or (has_tech and has_reg) or (has_legal and has_reg):
            screened.append(r)

    screened.sort(key=lambda x: (-x['cites'], -(x['year'] or 0)))
    print(f"Passed automated screening: {len(screened)} (Excluded at screening: {len(records) - len(screened)})")

    out = {
        'counts': counts,
        'total_raw': total_raw,
        'unique_dois': len(records),
        'duplicates_removed': total_raw - len(records),
        'screened_count': len(screened),
        'excluded_screening': len(records) - len(screened),
        'records': records,
        'screened': screened,
    }
    with open('multi_source_slr_results.json', 'w', encoding='utf-8') as f:
        json.dump(out, f, indent=2, ensure_ascii=False)

    print("\nTop 35 screened candidates (sorted by citations):")
    for i, r in enumerate(screened[:35], 1):
        print(f"  {i:2d}. [{r['year']}] ({r['cites']:3d} cites) {r['sources']} | {r['journal'][:35]} | {r['doi']} | {r['title'][:70]}")


if __name__ == '__main__':
    run_search()
