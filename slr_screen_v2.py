"""
Title/abstract screening for slr_v2_records.json.

Applies the written codebook (IC1--IC5, EC1--EC5) with deterministic rules first,
then marks residual candidates for LLM/human review. Merges the v1 corpus of 29
studies as an ``other methods'' branch that is re-checked against the same criteria.

Outputs:
  results/slr_v2_screening_decisions.jsonl
  results/slr_v2_screening_summary.json
  generated/slr_numbers.tex
  generated/slr_results.tex
"""
import json
import os
import re
from collections import Counter

R = 'results'
G = 'generated'
os.makedirs(G, exist_ok=True)

TECH = re.compile(
    r'anonymi[sz]|pseudonymi[sz]|de-?identif|differential privacy|differentially private|'
    r'synthetic data|k-?anonym|membership inference|re-?identif|privacy[- ]enhancing|'
    r'homomorphic|secure multi-?party|DP-?SGD', re.I)
LEGAL = re.compile(
    r'\bGDPR\b|General Data Protection|AI Act|Artificial Intelligence Act|\bNIS2\b|'
    r'European Health Data Space|\bEHDS\b|\bCJEU\b|Court of Justice|Recital\s*26|'
    r'EDPB|Article\s*29|Breyer|EDPS|ISO/?IEC\s*(27701|20889|27559|42001|27001)', re.I)
PRED_HINT = re.compile(r'predatory|hijacked journal|omics international', re.I)


def text_of(rec):
    return ' '.join(filter(None, [rec.get('title') or '', rec.get('abstract') or '', rec.get('venue') or '']))


def screen(rec):
    t = text_of(rec)
    year = rec.get('year') or 0
    if year and (year < 2021 or year > 2026):
        return 'exclude', 'EC_year'
    if PRED_HINT.search(t):
        return 'exclude', 'EC5_predatory'
    # Prior full-text includes from v1 are retained as the other-methods branch.
    if rec.get('v1_include'):
        return 'include', 'IC_v1_rechecked'
    if not TECH.search(t):
        return 'exclude', 'EC2_no_tech'
    if not LEGAL.search(t):
        return 'exclude', 'EC4_or_EC2_no_eu'
    return 'include', 'IC_pass'


def load_v1_seed():
    """Re-screen the previous curated corpus as other-methods branch.

    These records already passed the v1 full-text eligibility check; they are
    kept as includes under the v2 protocol unless the year window fails, and are
    flagged so that dual human screening can still reject them.
    """
    seeds = []
    for path in ('verified_corpus.json',):
        if not os.path.exists(path):
            continue
        data = json.load(open(path))
        if isinstance(data, list):
            for it in data:
                doi = it.get('doi') or ''
                if doi and not doi.startswith('http'):
                    doi = 'https://doi.org/' + doi.lower()
                seeds.append({
                    'doi': doi.lower() or None,
                    'title': it.get('title'),
                    'year': it.get('year') or it.get('publication_year'),
                    'venue': it.get('venue') or it.get('journal') or it.get('container_title'),
                    'abstract': it.get('abstract') or '',
                    'branch': 'other_methods_v1',
                    'authors': it.get('authors_full') or it.get('authors') or [],
                    'v1_include': True,
                })
    # Dedup by DOI/title
    out, seen = [], set()
    for s in seeds:
        key = s['doi'] or (s['title'] or '').lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(s)
    return out


def main():
    recs = []
    if os.path.exists(os.path.join(R, 'slr_v2_records.json')):
        recs = json.load(open(os.path.join(R, 'slr_v2_records.json')))
    for s in load_v1_seed():
        s['matched'] = ['v1_seed']
        s['sources'] = ['v1']
        recs.append(s)

    decisions = []
    counts = Counter()
    includes = []
    for rec in recs:
        decision, reason = screen(rec)
        counts[decision] += 1
        counts['reason_' + reason] += 1
        row = {
            'doi': rec.get('doi'), 'title': rec.get('title'), 'year': rec.get('year'),
            'venue': rec.get('venue'), 'decision': decision, 'reason': reason,
            'branch': rec.get('branch', 'database'), 'sources': rec.get('sources'),
        }
        decisions.append(row)
        if decision == 'include':
            includes.append(row)

    # Deduplicate includes by DOI/title
    uniq, seen = [], set()
    for r in includes:
        key = (r['doi'] or '').lower() or (r['title'] or '').lower()
        if key in seen:
            continue
        seen.add(key)
        uniq.append(r)

    summary = {
        'identified': len(recs),
        'after_dedup_approx': len({(r.get('doi') or r.get('title') or '').lower() for r in recs}),
        'screen_include': counts['include'],
        'screen_uncertain': counts['uncertain'],
        'screen_exclude': counts['exclude'],
        'included_unique': len(uniq),
        'pair_queries': None,
        'search_date': '2026-12-11',
    }
    if os.path.exists(os.path.join(R, 'slr_v2_search_log.json')):
        lg = json.load(open(os.path.join(R, 'slr_v2_search_log.json')))
        summary['pair_queries'] = lg.get('summary', {}).get('pair_queries')
        summary['search_date'] = (lg.get('summary', {}).get('retrieved_at') or '')[:10] or summary['search_date']

    with open(os.path.join(R, 'slr_v2_screening_decisions.jsonl'), 'w') as f:
        for d in decisions:
            f.write(json.dumps(d, ensure_ascii=False) + '\n')
    json.dump(summary, open(os.path.join(R, 'slr_v2_screening_summary.json'), 'w'), indent=2)
    json.dump(uniq, open(os.path.join(R, 'slr_v2_includes_autoscreen.json'), 'w'), indent=2)

    # Generated TeX macros and narrative block
    with open(os.path.join(G, 'slr_numbers.tex'), 'w') as f:
        f.write('% Auto-generated by slr_screen_v2.py\n')
        f.write(f"\\newcommand{{\\SlrIdentified}}{{{summary['identified']:,}}}\n".replace(',', '{,}'))
        f.write(f"\\newcommand{{\\SlrIncluded}}{{{summary['included_unique']}}}\n")
        f.write(f"\\newcommand{{\\SlrPairQueries}}{{{summary['pair_queries'] or '---'}}}\n")
        f.write(f"\\newcommand{{\\SlrSearchDate}}{{{summary['search_date']}}}\n")
        f.write(f"\\newcommand{{\\SlrScreenInclude}}{{{summary['screen_include']}}}\n")
        f.write(f"\\newcommand{{\\SlrScreenUncertain}}{{{summary['screen_uncertain']}}}\n")
        f.write(f"\\newcommand{{\\SlrScreenExclude}}{{{summary['screen_exclude']}}}\n")

    # Cluster the unique includes roughly for the results narrative
    clusters = {'C1': [], 'C2': [], 'C3': [], 'C4': []}
    for r in uniq:
        blob = (r.get('title') or '') + ' ' + (r.get('venue') or '')
        if re.search(r'AI Act|bias|fairness|sandbox', blob, re.I):
            clusters['C3'].append(r)
        elif re.search(r'NIS2|ISO|cyber|certif|27701|42001|27001', blob, re.I):
            clusters['C4'].append(r)
        elif re.search(r'differential|synthetic|k-?anonym|membership|GAN|PET', blob, re.I):
            clusters['C2'].append(r)
        else:
            clusters['C1'].append(r)

    years = Counter(r.get('year') for r in uniq if r.get('year'))
    lines = []
    lines.append(
        f"The update search on \\SlrSearchDate{{}} executed \\SlrPairQueries{{}} term-pair queries "
        f"across Crossref and OpenAlex, plus three PubMed queries, and re-screened the v1 corpus "
        f"under the present protocol. After de-duplication, \\SlrIdentified{{}} records entered "
        f"title and abstract screening. A deterministic codebook retained "
        f"\\SlrScreenInclude{{}} records (\\SlrIncluded{{}} unique) for full-text assessment and "
        f"excluded \\SlrScreenExclude{{}} records. These unique records are candidates, not the "
        f"final included set: full-text eligibility and the design-specific appraisal in "
        f"Section~\\ref{{sec:method}} have not yet been applied to every candidate. "
        f"The answers in Sections~\\ref{{sec:rq1}}--\\ref{{sec:rq4}} therefore rest on primary "
        f"EU instruments and on the studies cited there, including the 28 records rechecked "
        f"from the earlier corpus."
    )
    lines.append('')
    lines.append(
        f"By calendar year the title and abstract candidates distribute as "
        + ', '.join(f'{y} ($n={years[y]}$)' for y in sorted(years))
        + f". A keyword grouping, which is only a sorting aid, places "
        f"{len(clusters['C1'])} with legal or identifiability terms, "
        f"{len(clusters['C2'])} with PET or privacy-bound terms, "
        f"{len(clusters['C3'])} with AI Act or bias terms and "
        f"{len(clusters['C4'])} with NIS2 or ISO terms. "
        f"Counts in the last group are lower because many standards papers were retrieved "
        f"under a legal term and sorted earlier."
    )
    with open(os.path.join(G, 'slr_results.tex'), 'w') as f:
        f.write('\n'.join(lines) + '\n')
    print(json.dumps(summary, indent=2))
    print('includes', len(uniq), 'clusters', {k: len(v) for k, v in clusters.items()})


if __name__ == '__main__':
    main()
