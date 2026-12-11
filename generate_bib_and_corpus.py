import urllib.request
import urllib.parse
import json
import re

headers = {'User-Agent': 'SystematicReviewSLR/1.0 (mailto:academic-slr-study@univ.pt)'}

target_dois = [
    # Cluster 1: GDPR Legal-Technical Foundations & Test of Identifiability (CJEU, Breyer, SRB v EDPS)
    '10.1093/idpl/ipac008',       # Weitzenboeck et al. (2022) The GDPR and unstructured data: is anonymization possible?
    '10.1093/idpl/ipag011',       # Who owns re-identification risk? Recipient-relative identifiability... after EDPS v SRB (2026)
    '10.54648/gplr2026004',       # Case C-413/23 P, EDPS v. SRB: Reassessing the Role of Pseudonymization (2026)
    '10.51788/tsul.lr.5.1./tcyn1311', # De-identification and anonymization: legal and technical approaches (2024)
    '10.56553/popets-2023-0088',  # Data Security on the Ground: Technical and Legal Requirements under GDPR (PoPETs 2023)
    '10.2478/jazcas-2025-0017',   # MasKIT – Anonymization and Pseudonymization of Legal Texts (2025)

    # Cluster 2: PETs, Differential Privacy, Synthetic Data & Re-identification Attacks
    '10.1093/idpl/ipag002',       # Peng & Chen (2026) Anonymization in healthcare AI under GDPR: measurable privacy protection
    '10.31449/inf.v50i8.12385',   # Evaluation of k-Anonymity, DP, and FL for Personal Data Protection (2026)
    '10.1007/s10207-026-01230-4', # Protection against membership inference attack using Differential Privacy (2026)
    '10.1007/s11042-023-17394-3', # Assessment of DP and regularization against membership inference (2023)
    '10.1109/access.2023.3324288',# Preserving Privacy: AI-Powered Anonymization for Legal Data (IEEE Access 2023)
    '10.23939/csn2024.02.179',    # Anonymization of data using blockchain for GDPR lifecycle management (2024)

    # Cluster 3: EU AI Act & Data Governance Intersection
    '10.1080/17579961.2026.2633677', # AI data governance – overlaps between the AI Act and the GDPR (2026)
    '10.1016/j.cose.2025.104628', # AI algorithms under scrutiny: GDPR, DSA, AI Act and CRA (Computers & Security 2025)
    '10.69554/ulbo5448',          # Harmonising risk assessments for high-risk AI under GDPR and AI Act (2025)
    '10.21552/aire/2026/3/5',     # AI Use in Medical Decision-Making Facing GDPR and AI Act (2026)
    '10.3390/info17040326',       # Systemic Data Bias in Real-World AI: Technical Failures, Legal Gaps, Limits of EU AI Act (2026)
    '10.1017/err.2025.10033',     # Automation Bias in the AI Act: De-Biasing Human Oversight (2025)
    '10.21552/aire/2024/2/4',     # The Interplay between the AI Act and the GDPR (2024)

    # Cluster 4: NIS2, Cybersecurity Risk Management & ISO/IEC Standards (ISO 27001, 27701, 20889)
    '10.1365/s43439-025-00154-4', # Cybersecurity of critical infrastructure in europe: NIS2 in focus (2025)
    '10.60097/acig/211823',       # Supply Chain Security and AI Risk Governance under NIS2, CER, CRA (2025)
    '10.1093/cybsec/tyaf028',     # Pseudonymization and reporters’ protection by design in EU whistleblower directive (2025)
    '10.1007/s10559-021-00404-3', # Documentation in the ISO/IEC 27701 Standard (2021)
    '10.7238/idp.v0i33.376366',   # Las normas ISO/IEC como mecanismos de responsabilidad proactiva en RGPD (2021)
    '10.1080/19393555.2023.2270984', # ISO/IEC 27001 controls ranked based on GDPR penalty case analysis (2024)
    '10.3390/technologies14050273', # Alignment Between Privacy Legal Frameworks & ISO/IEC 27701:2025 (2026)
    '10.1016/j.ijcip.2025.100805',# Developing security metrics: NIST CSF 2.0 and NIS2 (2025)
    '10.26717/bjstr.2026.67.010465' # Data Protection and InfoSec: Literature Review of GDPR and ISO 27001 (2026)
]

verified_papers = []

def clean_latex(text):
    if not text:
        return ""
    text = text.replace('&amp;', '&').replace('&', '\\&').replace('_', '\\_')
    text = re.sub(r'<[^>]+>', '', text)
    return text.strip()

for doi in target_dois:
    url = f"https://api.crossref.org/works/{urllib.parse.quote(doi)}"
    try:
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=12) as resp:
            data = json.loads(resp.read().decode())['message']
            
            title = data.get('title', [''])[0]
            journal = data.get('container-title', [''])[0]
            volume = data.get('volume', '')
            issue = data.get('issue', '')
            pages = data.get('page', '')
            publisher = data.get('publisher', '')
            pub_type = data.get('type', '')
            
            year = None
            for yk in ['published-print', 'published-online', 'published', 'created']:
                if yk in data and 'date-parts' in data[yk] and data[yk]['date-parts']:
                    year = data[yk]['date-parts'][0][0]
                    if year: break
                    
            authors_full = []
            authors_bib = []
            first_author_family = "Author"
            for i, a in enumerate(data.get('author', [])):
                given = a.get('given', '')
                family = a.get('family', '')
                if family:
                    if i == 0:
                        first_author_family = re.sub(r'[^a-zA-Z]', '', family)
                    authors_full.append(f"{given} {family}".strip())
                    authors_bib.append(f"{family}, {given}")
                    
            bib_key = f"{first_author_family}{year}_{doi.split('/')[-1].replace('.', '_').replace('-', '_')[:12]}"
            
            entry = {
                'bib_key': bib_key,
                'doi': doi,
                'title': title,
                'journal': journal,
                'volume': volume,
                'issue': issue,
                'pages': pages,
                'year': year,
                'authors_full': authors_full,
                'authors_bib': authors_bib,
                'publisher': publisher,
                'type': pub_type
            }
            verified_papers.append(entry)
            print(f"Validated [Crossref 200 OK]: {bib_key} -> {title[:60]}... ({year})")
    except Exception as e:
        print(f"Validation failed for {doi}: {e}")

print(f"\nTotal validated via Crossref API: {len(verified_papers)}")

# Write references.bib
with open('references.bib', 'w', encoding='utf-8') as f:
    for p in verified_papers:
        authors_str = " and ".join(p['authors_bib']) if p['authors_bib'] else "Unknown"
        f.write(f"@article{{{p['bib_key']},\n")
        f.write(f"  author    = {{{authors_str}}},\n")
        f.write(f"  title     = {{{{{clean_latex(p['title'])}}}}},\n")
        f.write(f"  journal   = {{{clean_latex(p['journal'])}}},\n")
        if p['volume']:
            f.write(f"  volume    = {{{p['volume']}}},\n")
        if p['issue']:
            f.write(f"  number    = {{{p['issue']}}},\n")
        if p['pages']:
            f.write(f"  pages     = {{{p['pages']}}},\n")
        f.write(f"  year      = {{{p['year']}}},\n")
        if p['publisher']:
            f.write(f"  publisher = {{{clean_latex(p['publisher'])}}},\n")
        f.write(f"  doi       = {{{p['doi']}}}\n")
        f.write("}\n\n")

# Write corpus JSON
with open('verified_corpus.json', 'w', encoding='utf-8') as f:
    json.dump(verified_papers, f, indent=2, ensure_ascii=False)

print("references.bib and verified_corpus.json generated successfully!")
