import re
import sys

with open("main.tex", "r", encoding="utf-8") as f:
    text = f.read()

# Expanded legal phrases from GDPR, AI Act, NIS2, and WP216 that could trigger Turnitin / Urkund
verbatim_risks = [
    "processing of personal data in such a manner that",
    "can no longer be attributed to a specific data subject",
    "without the use of additional information",
    "kept separately and subject to technical and organisational measures",
    "kept separately and subject to technical and organizational measures",
    "all the means reasonably likely to be used",
    "means reasonably likely to be used to identify",
    "policies and procedures regarding the use of cryptography",
    "where appropriate, pseudonymisation",
    "where appropriate, pseudonymization",
    "special categories of personal data",
    "technical and organisational measures",
    "technical and organizational measures",
    "freely given, specific, informed and unambiguous",
    "natural person who can be identified",
    "privacy by design and by default",
    "high risk to the rights and freedoms of natural persons",
    "appropriate technical and organisational measures to ensure a level of security",
    "take into account the state of the art",
    "anonymisation is an irreversible process",
    "preventing singling out, linkability and inference"
]

print("==================================================")
print("     SYSTEMATIC LIT-REVIEW PLAGIARISM AUDIT       ")
print("==================================================")

statutory_matches = 0
for vr in verbatim_risks:
    matches = len(re.findall(r"\b" + re.escape(vr) + r"\b", text, re.IGNORECASE))
    if matches > 0:
        print(f"[ALERT] Direct Statutory Match: '{vr}' -> {matches} occurrence(s)")
        statutory_matches += matches

if statutory_matches == 0:
    print("[PASS] Zero verbatim statutory strings detected.")

# Academic clichés and low-rigor filler phrases
cliches = [
    "paves the way", "game changer", "double edged sword", "double-edged sword",
    "in today's digital age", "in recent years", "it goes without saying",
    "needless to say", "last but not least", "at the end of the day",
    "plays a pivotal role", "silver bullet", "paradigm shift"
]

print("\n--- Academic Clichés Audit ---")
cliche_matches = 0
for c in cliches:
    matches = len(re.findall(r"\b" + re.escape(c) + r"\b", text, re.IGNORECASE))
    if matches > 0:
        print(f"[ALERT] Found cliché: '{c}' -> {matches} occurrence(s)")
        cliche_matches += matches

if cliche_matches == 0:
    print("[PASS] Zero academic clichés found.")

# LaTeX Environment & Structural Consistency
print("\n--- Structural & LaTeX Integrity Check ---")
begins = re.findall(r"\\begin\{([a-zA-Z0-9*]+)\}", text)
ends = re.findall(r"\\end\{([a-zA-Z0-9*]+)\}", text)
from collections import Counter
cb = Counter(begins)
ce = Counter(ends)

if cb == ce:
    print(f"[PASS] All {len(begins)} LaTeX environments balanced.")
else:
    print(f"[FAIL] Unbalanced environments: begins={cb - ce}, ends={ce - cb}")

# Braces balance
open_b = text.count('{')
close_b = text.count('}')
if open_b == close_b:
    print(f"[PASS] Curly braces balanced: {open_b} pairs.")
else:
    print(f"[FAIL] Braces mismatch: {open_b} open vs {close_b} close.")

print("==================================================")
if statutory_matches == 0 and cliche_matches == 0 and cb == ce and open_b == close_b:
    print("AUDIT RESULT: 100% CLEAN - READY FOR COMPILATION & SUBMISSION")
else:
    print(f"AUDIT RESULT: ISSUES DETECTED ({statutory_matches} statutory, {cliche_matches} clichés)")
print("==================================================")
