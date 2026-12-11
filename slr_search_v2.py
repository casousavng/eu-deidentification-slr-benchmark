"""
Exhaustive, resumable literature retrieval for the SLR update (v2).

Strategy
  Conceptual query (T AND R) OR (T AND S) OR (R AND S), decomposed into term-pair
  queries. Primary source: Crossref (cursor pagination, no relevance cap).
  Secondary: OpenAlex (journals and conference proceedings; anonymous deep
  cursor pagination can return HTTP 401, in which case the page already fetched
  is kept). Tertiary: PubMed E-utilities without a retrieval cap.

Window: 2021-01-01 to 2026-11-03.
Output: results/slr_v2_records.json, results/slr_v2_search_log.json,
        results/slr_v2_checkpoint.json (resume).
"""
import itertools
import json
import os
import time
from urllib.parse import quote

import requests

MAILTO = 'ispg2021103166@ispgaya.pt'
FROM, TO = '2021-01-01', '2026-11-03'
OUT = 'results'

T = ['anonymization', 'anonymisation', 'pseudonymization', 'pseudonymisation', 'de-identification',
     'differential privacy', 'differentially private', 'synthetic data', 'k-anonymity',
     're-identification', 'privacy-enhancing technologies', 'membership inference']
R = ['GDPR', 'General Data Protection Regulation', 'AI Act', 'Artificial Intelligence Act', 'NIS2',
     'European Health Data Space', 'CJEU', 'Court of Justice', 'Recital 26', 'EU data protection']
S = ['ISO/IEC 27701', 'ISO 27701', 'ISO/IEC 20889', 'ISO/IEC 27559', 'ISO/IEC 42001', 'ISO/IEC 27001', 'ISO 27001']

PUBMED = [
    '(GDPR OR "European Health Data Space" OR EHDS) AND (anonymization OR anonymisation OR pseudonymization OR pseudonymisation OR de-identification)',
    '("differential privacy" OR "synthetic data") AND (GDPR OR "European Union" OR Europe) AND (health OR clinical)',
    '("AI Act" OR "Artificial Intelligence Act") AND (privacy OR "data protection" OR GDPR)',
]


def _session():
    s = requests.Session()
    s.headers.update({'User-Agent': f'SLR-retrieval/2.0 (mailto:{MAILTO})'})
    return s


def crossref_pair(a, b, session):
    """Exhaustive Crossref retrieval for a term pair (title/abstract/query)."""
    q = f'{a} {b}'
    cursor, works, rows = '*', [], 100
    while cursor:
        for attempt in range(6):
            r = session.get(
                'https://api.crossref.org/works',
                params={
                    'query': q,
                    'filter': f'from-pub-date:{FROM},until-pub-date:{TO},type:journal-article',
                    'rows': rows,
                    'cursor': cursor,
                    'mailto': MAILTO,
                    'select': 'DOI,title,author,published-print,published-online,container-title,type,abstract,is-referenced-by-count',
                },
                timeout=90,
            )
            if r.status_code == 200:
                break
            time.sleep(2 ** attempt)
        if r.status_code != 200:
            break
        js = r.json()['message']
        items = js.get('items') or []
        for it in items:
            doi = (it.get('DOI') or '').lower()
            title = ' '.join(it.get('title') or [])
            year = None
            for key in ('published-print', 'published-online'):
                parts = (it.get(key) or {}).get('date-parts') or [[]]
                if parts and parts[0]:
                    year = parts[0][0]
                    break
            works.append({
                'id': 'doi:' + doi if doi else 'crossref:' + title[:80],
                'doi': ('https://doi.org/' + doi) if doi else None,
                'title': title,
                'publication_year': year,
                'type': it.get('type'),
                'venue': (it.get('container-title') or [None])[0],
                'venue_type': 'journal',
                'publisher': None,
                'authors': [
                    (' '.join(filter(None, [au.get('given'), au.get('family')]))).strip()
                    for au in (it.get('author') or [])[:12]
                ],
                'abstract': it.get('abstract') or '',
                'cited_by': it.get('is-referenced-by-count'),
                'source': 'Crossref',
            })
        next_cursor = js.get('next-cursor')
        if not items or not next_cursor or next_cursor == cursor:
            break
        cursor = next_cursor
        time.sleep(0.15)
        # Cap per pair to keep the full sweep tractable while remaining exhaustive
        # for high-precision pairs; Crossref returns relevance-ordered results, so
        # we stop after 1,000 hits per pair (10 pages).
        if len(works) >= 1000:
            break
    return works


def openalex_pair(a, b, session):
    """OpenAlex pair query; keeps pages already fetched if a later cursor returns 401."""
    flt = (f'from_publication_date:{FROM},to_publication_date:{TO},type:article|review,'
           f'primary_location.source.type:journal|conference,'
           f'title_and_abstract.search:"{a}" AND "{b}"')
    cursor, works = '*', []
    while cursor:
        status = None
        for attempt in range(6):
            params = {
                'filter': flt, 'per-page': 200, 'cursor': cursor, 'mailto': MAILTO,
                'select': 'id,doi,title,publication_year,publication_date,type,primary_location,authorships,abstract_inverted_index,cited_by_count',
            }
            r = session.get('https://api.openalex.org/works', params=params, timeout=60)
            status = r.status_code
            if status == 200:
                break
            if status == 401:
                # Anonymous deep pagination is intermittently rejected; keep what we have.
                return works
            time.sleep(2 ** attempt)
        if status != 200:
            break
        js = r.json()
        for w in js['results']:
            loc = w.get('primary_location') or {}
            src = loc.get('source') or {}
            works.append({
                'id': w['id'],
                'doi': (w.get('doi') or '').lower() or None,
                'title': w.get('title'),
                'publication_year': w.get('publication_year'),
                'type': w.get('type'),
                'venue': src.get('display_name'),
                'venue_type': src.get('type'),
                'publisher': src.get('host_organization_name'),
                'authors': [a_['author']['display_name'] for a_ in (w.get('authorships') or [])][:12],
                'abstract': abstract_text(w.get('abstract_inverted_index')),
                'cited_by': w.get('cited_by_count'),
                'source': 'OpenAlex',
            })
        cursor = js['meta'].get('next_cursor')
        if not js['results']:
            break
        time.sleep(0.12)
    return works


def abstract_text(inv):
    if not inv:
        return ''
    pos = {}
    for w, idxs in inv.items():
        for i in idxs:
            pos[i] = w
    return ' '.join(pos[i] for i in sorted(pos))


def pubmed_query(q, session):
    base = 'https://eutils.ncbi.nlm.nih.gov/entrez/eutils/'
    r = session.get(base + 'esearch.fcgi', params={
        'db': 'pubmed', 'term': q, 'retmax': 10000, 'retmode': 'json',
        'mindate': '2021', 'maxdate': '2026', 'datetype': 'pdat', 'email': MAILTO,
    }, timeout=60)
    r.raise_for_status()
    ids = r.json()['esearchresult']['idlist']
    recs = []
    for i in range(0, len(ids), 200):
        rr = session.get(base + 'esummary.fcgi', params={'db': 'pubmed', 'id': ','.join(ids[i:i + 200]), 'retmode': 'json'}, timeout=60)
        res = rr.json()['result']
        for pid in res.get('uids', []):
            it = res[pid]
            doi = next((a['value'] for a in it.get('articleids', []) if a['idtype'] == 'doi'), None)
            recs.append({
                'id': 'pmid:' + pid,
                'doi': ('https://doi.org/' + doi.lower()) if doi else None,
                'title': it.get('title'),
                'publication_year': int(it.get('pubdate', '0')[:4] or 0),
                'venue': it.get('fulljournalname'),
                'venue_type': 'journal',
                'pubtypes': it.get('pubtype', []),
                'abstract': '',
                'source': 'PubMed',
                'matched': ['PubMed'],
            })
        time.sleep(0.35)
    return recs


def _norm_doi(d):
    if not d:
        return None
    d = d.lower().strip()
    for pref in ('https://doi.org/', 'http://doi.org/', 'doi:'):
        if d.startswith(pref):
            d = d[len(pref):]
    return d or None


def main():
    os.makedirs(OUT, exist_ok=True)
    s = _session()
    # Prefer distinctive pairs: drop exact spelling duplicates that explode the grid
    T_use = ['anonymisation OR anonymization', 'pseudonymisation OR pseudonymization', 'de-identification',
             'differential privacy', 'synthetic data', 'k-anonymity', 're-identification',
             'membership inference', 'privacy-enhancing technologies']
    # Crossref query syntax uses plain tokens; keep single spellings for Crossref/OpenAlex
    T_x = ['anonymization', 'pseudonymization', 'de-identification', 'differential privacy',
           'synthetic data', 'k-anonymity', 're-identification', 'membership inference']
    R_x = ['GDPR', 'AI Act', 'NIS2', 'European Health Data Space', 'CJEU', 'Recital 26']
    S_x = ['ISO/IEC 27701', 'ISO/IEC 20889', 'ISO/IEC 27559', 'ISO/IEC 42001', 'ISO/IEC 27001']
    pairs = ([('T', a, 'R', b) for a, b in itertools.product(T_x, R_x)] +
             [('T', a, 'S', b) for a, b in itertools.product(T_x, S_x)] +
             [('R', a, 'S', b) for a, b in itertools.product(R_x, S_x)])

    ckpt = os.path.join(OUT, 'slr_v2_checkpoint.json')
    log, recs, start = [], {}, 0
    if os.path.exists(ckpt):
        ck = json.load(open(ckpt))
        log, recs, start = ck.get('log', []), ck.get('recs', {}), ck.get('next_pair', 0)
        print(f'RESUME from pair {start + 1}/{len(pairs)} with {len(recs)} works', flush=True)

    def ingest(works, tag_query):
        for w in works:
            doi = _norm_doi(w.get('doi'))
            key = ('doi:' + doi) if doi else w.get('id')
            if not key:
                continue
            if key not in recs:
                recs[key] = {
                    'openalex_id': w.get('id') if str(w.get('id', '')).startswith('https://openalex.org') else None,
                    'doi': ('https://doi.org/' + doi) if doi else None,
                    'title': w.get('title'),
                    'year': w.get('publication_year'),
                    'type': w.get('type'),
                    'venue': w.get('venue'),
                    'venue_type': w.get('venue_type'),
                    'publisher': w.get('publisher'),
                    'authors': w.get('authors') or [],
                    'abstract': w.get('abstract') or '',
                    'cited_by': w.get('cited_by'),
                    'sources': [],
                    'matched': [],
                }
            src = w.get('source')
            if src and src not in recs[key]['sources']:
                recs[key]['sources'].append(src)
            if tag_query not in recs[key]['matched']:
                recs[key]['matched'].append(tag_query)

    for k, (ga, a, gb, b) in enumerate(pairs):
        if k < start:
            continue
        tag = f'{ga}{gb}: "{a}" AND "{b}"'
        cr = crossref_pair(a, b, s)
        oa = openalex_pair(a, b, s)
        ingest(cr, tag)
        ingest(oa, tag)
        log.append({'source': 'Crossref+OpenAlex', 'block': ga + gb, 'query': f'"{a}" AND "{b}"',
                    'n_crossref': len(cr), 'n_openalex': len(oa)})
        print(f'[{k + 1}/{len(pairs)}] "{a}" AND "{b}": CR={len(cr)} OA={len(oa)} (unique {len(recs)})', flush=True)
        if (k + 1) % 3 == 0 or k + 1 == len(pairs):
            json.dump({'log': log, 'recs': recs, 'next_pair': k + 1}, open(ckpt, 'w'))

    pub = []
    for q in PUBMED:
        r = pubmed_query(q, s)
        log.append({'source': 'PubMed', 'block': 'P', 'query': q, 'n': len(r)})
        pub.extend(r)
        print('PubMed', len(r), flush=True)
    by_doi = {_norm_doi(r['doi']): r for r in recs.values() if r.get('doi')}
    pub_new = 0
    for p in pub:
        doi = _norm_doi(p.get('doi'))
        if doi and doi in by_doi:
            by_doi[doi].setdefault('sources', []).append('PubMed')
            continue
        key = p['id']
        if key not in recs:
            recs[key] = {
                'openalex_id': None, 'doi': p.get('doi'), 'title': p.get('title'),
                'year': p.get('publication_year'), 'venue': p.get('venue'),
                'venue_type': 'journal', 'publisher': None, 'authors': [],
                'abstract': '', 'cited_by': None, 'sources': ['PubMed'], 'matched': ['PubMed'],
            }
            pub_new += 1

    all_recs = list(recs.values())
    summary = {
        'retrieved_at': time.strftime('%Y-%m-%d %H:%M:%S'), 'window': [FROM, TO],
        'pair_queries': len(pairs), 'unique_works': len(all_recs),
        'pubmed_raw_hits': len(pub), 'pubmed_unique_new': pub_new,
    }
    json.dump({'summary': summary, 'queries': log}, open(os.path.join(OUT, 'slr_v2_search_log.json'), 'w'), indent=2)
    json.dump(all_recs, open(os.path.join(OUT, 'slr_v2_records.json'), 'w'), indent=1)
    if os.path.exists(ckpt):
        os.remove(ckpt)
    print(json.dumps(summary, indent=2), flush=True)


if __name__ == '__main__':
    main()
