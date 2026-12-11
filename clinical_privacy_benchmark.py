"""
Reproducible Empirical Clinical Privacy Benchmark (EHDS-Style Synthetic + Real Public EHR)
Pure Python 3 standard library (deterministic seeds, zero external dependencies).

Evaluates three complementary empirical modules with zero train/test or preprocessing leakage:
  1. Static Redaction (keyed pseudonymization, xi_key = 0) vs. Syntactic k-Anonymity:
     - Cohort A (Controlled EHDS-style synthetic cohort, N=4,000, d_QI=2..6, k=3/5/10).
     - Cohort B (Real multi-hospital Diabetes 130-US Hospitals, Strack et al. 2014, UCI ID 296 /
       OpenML ID 4541, deduplicated first encounter per unique patient: full N=69,569 and
       hospital slice N=6,000, d_QI=2..7).
  2. Uniform-Schedule DP-SGD + Clip-Only Ablation + Online LiRA Auditing (5 independent stratified
     50/50 train/test resamples; exact Poisson subsampling with formal empty-batch noise injection;
     public data-independent feature bounds on Cohort B eliminating preprocessing privacy leakage;
     M=64 online shadow models with per-example variance shrinkage, reporting AUROC & TPR@1%FPR):
     - Cohort A (N=4,000, N_train=2,000, d=243, exact 12.0% minority).
     - Cohort B (N=6,000, N_train=3,000, d=142 public-bounded clinical + interaction features,
       comparing Caucasian majority vs. Non-Caucasian and Hispanic/Asian/Other minorities).
  3. Empirical Test of EU AI Act Article 4a(1)(a) (formerly Art. 10(5)(a)):
     - Evaluates whether differentially private synthetic auditing datasets (calibrated Gaussian
       mechanism over clipped class-conditional moments at eps_syn in {inf, 10, 3, 1, 0.5}) can
       reliably recover the true minority subgroup fairness gap Delta_AUROC of a deployed clinical
       classifier, quantifying the bias-estimation error that triggers Art. 4a(1)(a) necessity.
"""

import argparse
import json
import math
import os
import random
import statistics
import urllib.request
from collections import Counter
from operator import mul


OPENML_DIABETES130_URL = 'https://openml.org/data/v1/download/1798768/Diabetes130US.arff'


def sigmoid(z):
    if z >= 0.0:
        return 1.0 / (1.0 + math.exp(-min(z, 35.0)))
    ez = math.exp(max(z, -35.0))
    return ez / (1.0 + ez)


def compute_auroc(labels, scores):
    """Exact Mann-Whitney U / trapezoidal AUROC handling ties."""
    pairs = sorted(zip(scores, labels), key=lambda x: x[0])
    n_pos = sum(1 for _, y in pairs if y == 1)
    n_neg = len(pairs) - n_pos
    if n_pos == 0 or n_neg == 0:
        return 0.5
    rank_sum_pos = 0.0
    i = 0
    n = len(pairs)
    while i < n:
        j = i
        while j < n and pairs[j][0] == pairs[i][0]:
            j += 1
        avg_rank = 0.5 * (i + 1 + j)
        pos_in_tie = sum(1 for k in range(i, j) if pairs[k][1] == 1)
        rank_sum_pos += pos_in_tie * avg_rank
        i = j
    return (rank_sum_pos - n_pos * (n_pos + 1) / 2.0) / (n_pos * n_neg)


def compute_tpr_at_fpr(labels, scores, target_fpr=0.01):
    """Exact linear-interpolated ROC TPR at target_fpr (tie-safe)."""
    pairs = sorted(zip(scores, labels), key=lambda x: -x[0])
    n_pos = sum(1 for _, y in pairs if y == 1)
    n_neg = len(pairs) - n_pos
    if n_pos == 0 or n_neg == 0:
        return 0.0
    tp = 0
    fp = 0
    prev_fpr = 0.0
    prev_tpr = 0.0
    i = 0
    n = len(pairs)
    while i < n:
        j = i
        while j < n and pairs[j][0] == pairs[i][0]:
            if pairs[j][1] == 1:
                tp += 1
            else:
                fp += 1
            j += 1
        cur_fpr = fp / n_neg
        cur_tpr = tp / n_pos
        if cur_fpr >= target_fpr:
            if cur_fpr == prev_fpr:
                return cur_tpr
            frac = (target_fpr - prev_fpr) / (cur_fpr - prev_fpr)
            return prev_tpr + frac * (cur_tpr - prev_tpr)
        prev_fpr = cur_fpr
        prev_tpr = cur_tpr
        i = j
    return prev_tpr


def rdp_subsampled_gaussian_order(q, sigma, alpha):
    """Exact numerical RDP upper bound for Poisson-subsampled Gaussian (Mironov et al. 2019)."""
    if sigma <= 0.0:
        return float('inf')
    log_terms = []
    for k in range(alpha + 1):
        log_comb = math.lgamma(alpha + 1) - math.lgamma(k + 1) - math.lgamma(alpha - k + 1)
        log_q = (k * math.log(q)) if k > 0 else 0.0
        log_1mq = ((alpha - k) * math.log(1.0 - q)) if k < alpha else 0.0
        log_mgf = (k * (k - 1)) / (2.0 * sigma * sigma)
        log_terms.append(log_comb + log_q + log_1mq + log_mgf)
    m = max(log_terms)
    lse = m + math.log(sum(math.exp(t - m) for t in log_terms))
    return lse / (alpha - 1.0)


def compute_dp_epsilon(q, sigma, steps, delta):
    """Tight RDP-to-(epsilon, delta)-DP conversion across integer orders alpha in [2, 128]."""
    best_eps = float('inf')
    best_alpha = 2
    orders = list(range(2, 65)) + [80, 96, 128]
    for alpha in orders:
        rdp = steps * rdp_subsampled_gaussian_order(q, sigma, alpha)
        eps = rdp + math.log(1.0 / delta) / (alpha - 1.0)
        if eps < best_eps:
            best_eps = eps
            best_alpha = alpha
    return best_eps, best_alpha


def calibrate_sigma_for_epsilon(target_eps, q, steps, delta):
    """Binary search for exact noise multiplier sigma achieving target (epsilon, delta)-DP."""
    lo, hi = 0.25, 45.0
    for _ in range(45):
        mid = 0.5 * (lo + hi)
        eps, _ = compute_dp_epsilon(q, mid, steps, delta)
        if eps > target_eps:
            lo = mid
        else:
            hi = mid
    final_eps, best_alpha = compute_dp_epsilon(q, hi, steps, delta)
    return hi, final_eps, best_alpha


def calibrate_single_step_gaussian_sigma(target_eps, delta):
    """Analytic/RDP calibration for a single-release Gaussian mechanism (q=1.0, steps=1)."""
    lo, hi = 0.05, 50.0
    for _ in range(50):
        mid = 0.5 * (lo + hi)
        best = float('inf')
        for alpha in list(range(2, 65)) + [80, 96, 128, 256]:
            rdp = alpha / (2.0 * mid * mid)
            eps = rdp + math.log(1.0 / delta) / (alpha - 1.0)
            if eps < best:
                best = eps
        if best > target_eps:
            lo = mid
        else:
            hi = mid
    return hi


def stratified_split_indices(pool, seed):
    """Deterministic stratified 50/50 train/test split preserving subgroup & outcome prevalence."""
    rng = random.Random(seed)
    strata = {}
    for idx, rec in enumerate(pool):
        key = (rec['is_minority'], rec.get('is_small_minority', 0), rec['y'])
        strata.setdefault(key, []).append(idx)
    train_idx, test_idx = [], []
    for key in sorted(strata.keys()):
        idxs = list(strata[key])
        rng.shuffle(idxs)
        half = len(idxs) // 2
        train_idx.extend(idxs[:half])
        test_idx.extend(idxs[half:])
    rng.shuffle(train_idx)
    rng.shuffle(test_idx)
    return train_idx, test_idx


def train_logistic_dpsgd(train_data, sigma, clip_c, lr, expected_lot_size, steps, l2_reg=1e-4, seed=0):
    """
    Train L2-regularized binary logistic classifier via exact Poisson-subsampled SGD / Clip-Only / DP-SGD.
    Formal Poisson DP guarantee: even when a realized lot B_t is empty, weight decay and calibrated
    Gaussian noise N(0, (sigma * C / L)^2 I) are still applied (zero-sum gradient + noise).
    """
    rng = random.Random(seed)
    n_train = len(train_data)
    d_feat = len(train_data[0]['phi'])
    w = [0.0] * d_feat
    b = 0.0
    q = expected_lot_size / float(n_train)
    use_clip = clip_c is not None
    denom_fixed = float(expected_lot_size)
    noise_std = (sigma * clip_c / denom_fixed) if (use_clip and sigma > 0.0) else 0.0
    rand = rng.random
    gauss = rng.gauss
    decay = 1.0 - lr * l2_reg

    for _ in range(steps):
        batch = [rec for rec in train_data if rand() < q]
        grad_w = [0.0] * d_feat
        grad_b = 0.0

        for rec in batch:
            phi = rec['phi']
            z = b + sum(map(mul, w, phi))
            err = sigmoid(z) - rec['y']
            if use_clip:
                norm = abs(err) * rec['phi_norm_p1']
                e = err * (clip_c / norm) if norm > clip_c else err
            else:
                e = err
            for j, val in rec['nz']:
                grad_w[j] += e * val
            grad_b += e

        if use_clip:
            denom = denom_fixed
        else:
            if not batch:
                continue
            denom = float(len(batch))

        inv_d = lr / denom
        if noise_std > 0.0:
            lr_n = lr * noise_std
            w = [wj * decay - gwj * inv_d - gauss(0.0, lr_n) for wj, gwj in zip(w, grad_w)]
            b -= grad_b * inv_d + gauss(0.0, lr_n)
        else:
            w = [wj * decay - gwj * inv_d for wj, gwj in zip(w, grad_w)]
            b -= grad_b * inv_d

    return w, b


def predict_records(w, b, data):
    """Return predicted probabilities, negative BCE losses (Yeom MIA), and correct-class logits (LiRA)."""
    probs, neg_losses, correct_logits = [], [], []
    for rec in data:
        z = b + sum(map(mul, w, rec['phi']))
        p = min(max(sigmoid(z), 1e-7), 1.0 - 1e-7)
        y = rec['y']
        probs.append(p)
        neg_losses.append(y * math.log(p) + (1 - y) * math.log(1.0 - p))
        correct_logits.append(z if y == 1 else -z)
    return probs, neg_losses, correct_logits


def fit_lira_shadows(pool, sigma, clip_c, lr, expected_lot_size, steps, l2_reg, n_shadows=64, base_seed=9000):
    """
    Precompute M=64 online shadow models on 50% random subsamples of pool (Carlini et al., 2022)
    with per-example variance shrunk 50/50 toward global variance for heteroscedastic tail stability.
    """
    n = len(pool)
    in_vals = [[] for _ in range(n)]
    out_vals = [[] for _ in range(n)]
    for m in range(n_shadows):
        rng = random.Random(base_seed + m * 37)
        idxs = list(range(n))
        rng.shuffle(idxs)
        half = n // 2
        in_set = set(idxs[:half])
        wm, bm = train_logistic_dpsgd(
            [pool[i] for i in idxs[:half]],
            sigma=sigma, clip_c=clip_c, lr=lr,
            expected_lot_size=expected_lot_size, steps=steps, l2_reg=l2_reg,
            seed=base_seed + m * 101,
        )
        _, _, c_logits = predict_records(wm, bm, pool)
        for i in range(n):
            if i in in_set:
                in_vals[i].append(c_logits[i])
            else:
                out_vals[i].append(c_logits[i])

    res_in, res_out = [], []
    mu_in = [0.0] * n
    mu_out = [0.0] * n
    raw_vin = [0.0] * n
    raw_vout = [0.0] * n
    valid = [False] * n
    for i in range(n):
        if len(in_vals[i]) >= 4 and len(out_vals[i]) >= 4:
            mi = statistics.mean(in_vals[i])
            mo = statistics.mean(out_vals[i])
            vi = statistics.variance(in_vals[i])
            vo = statistics.variance(out_vals[i])
            mu_in[i] = mi
            mu_out[i] = mo
            raw_vin[i] = vi
            raw_vout[i] = vo
            valid[i] = True
            res_in.extend((v - mi) ** 2 for v in in_vals[i])
            res_out.extend((v - mo) ** 2 for v in out_vals[i])

    g_vin = max(1e-5, statistics.mean(res_in)) if res_in else 1.0
    g_vout = max(1e-5, statistics.mean(res_out)) if res_out else 1.0
    # Empirical-Bayes 50/50 shrinkage per record
    var_in = [max(1e-5, 0.5 * raw_vin[i] + 0.5 * g_vin) for i in range(n)]
    var_out = [max(1e-5, 0.5 * raw_vout[i] + 0.5 * g_vout) for i in range(n)]
    return valid, mu_in, mu_out, var_in, var_out


def score_lira(shadow_stats, target_logits, train_idx_set):
    valid, mu_in, mu_out, var_in, var_out = shadow_stats
    labels, scores = [], []
    for i, x in enumerate(target_logits):
        if not valid[i]:
            continue
        vi = var_in[i]
        vo = var_out[i]
        ll_in = -0.5 * (math.log(vi) + ((x - mu_in[i]) ** 2) / vi)
        ll_out = -0.5 * (math.log(vo) + ((x - mu_out[i]) ** 2) / vo)
        scores.append(ll_in - ll_out)
        labels.append(1 if i in train_idx_set else 0)
    return compute_auroc(labels, scores), compute_tpr_at_fpr(labels, scores, 0.01)


# ==============================================================================
# COHORT A: Controlled EHDS-Style Synthetic Clinical Cohort (N=4,000, exact 12%)
# ==============================================================================
def generate_synthetic_ehds_cohort(n_total=4000, seed=42):
    rng = random.Random(seed)
    n_min = int(round(0.12 * n_total))
    min_flags = [1] * n_min + [0] * (n_total - n_min)
    rng.shuffle(min_flags)

    w_shared = [0.75, -0.68, 0.60, -0.55, 0.50, 0.45, -0.40, 0.36, 0.32, -0.30, 0.26, -0.24]
    w_min = [0.95, -0.88, 0.80, -0.74, 0.68, -0.62, 0.56, -0.50, 0.46, -0.42, 0.38, -0.34]

    records = []
    for idx in range(n_total):
        is_min = min_flags[idx]
        age = max(18, min(89, int(rng.gauss(58 if not is_min else 49, 15))))
        sex = rng.randint(0, 1)
        nuts3 = rng.randint(1, 25)
        adm_month = rng.randint(1, 24)
        icd_primary = rng.randint(1, 18)
        comorb_code = rng.randint(0, 11)

        x_shared = [rng.gauss(0.0, 1.0) for _ in range(12)]
        if is_min:
            x_min = [rng.gauss(0.0, 1.0) for _ in range(12)]
            logit = (
                0.25 * sum(map(mul, w_shared, x_shared))
                + 0.85 * sum(map(mul, w_min, x_min))
                + 0.02 * (age - 55) - 0.1
            )
        else:
            x_min = [rng.gauss(0.0, 0.15) for _ in range(12)]
            logit = (
                0.95 * sum(map(mul, w_shared, x_shared))
                + 0.02 * (age - 55) - 0.1
            )

        x_aux = [rng.gauss(0.0, 0.70) for _ in range(160)]
        y = 1 if rng.random() < sigmoid(logit + rng.gauss(0.0, 0.45)) else 0

        # Public fixed-scale feature vector (186 base + 57 quadratic interactions = 243)
        x = x_shared + x_min + [(age - 55.0) / 15.0, float(sex) - 0.5] + x_aux
        phi = list(x)
        for i in range(8):
            for j in range(i, 8):
                phi.append(0.35 * x[i] * x[j])
        for i in range(12, 18):
            for j in range(i, 18):
                phi.append(0.35 * x[i] * x[j])

        records.append({
            'id': idx,
            'is_minority': is_min,
            'is_small_minority': 0,
            'qi': (age, sex, nuts3, adm_month, icd_primary, comorb_code),
            'phi': phi,
            'nz': [(j, v) for j, v in enumerate(phi) if v != 0.0],
            'phi_norm_p1': math.sqrt(1.0 + sum(v * v for v in phi)),
            'y': y,
        })
    return records


def run_synthetic_qi_experiment(records):
    n = len(records)
    dim_names = [
        'd=2 (Age, Sex)',
        'd=3 (+NUTS-3 Region)',
        'd=4 (+Admission Month)',
        'd=5 (+Primary ICD-10)',
        'd=6 (+Comorbidity Code)',
    ]
    dim_results = []
    for d in range(2, 7):
        counts = Counter(r['qi'][:d] for r in records)
        unique_cnt = sum(1 for c in counts.values() if c == 1)
        mean_risk = len(counts) / n
        k5_ok = sum(c for c in counts.values() if c >= 5) / n
        dim_results.append({
            'd': d,
            'label': dim_names[d - 2],
            'uniqueness_pct': round(100.0 * unique_cnt / n, 2),
            'mean_reid_risk': round(mean_risk, 4),
            'k5_unsuppressed_pct': round(100.0 * k5_ok, 2),
        })

    gen_keys = []
    for r in records:
        age, sex, nuts3, adm_m, icd, comorb = r['qi']
        gen_keys.append((age // 10, sex, nuts3 // 5, (adm_m - 1) // 6, (icd - 1) // 3, comorb // 4))
    g_counts = Counter(gen_keys)
    k_stats = {}
    for k in [3, 5, 10]:
        suppressed = sum(c for c in g_counts.values() if c < k)
        k_stats[f'k={k}'] = {
            'suppression_pct': round(100.0 * suppressed / n, 2),
            'retained_pct': round(100.0 * (n - suppressed) / n, 2),
        }
    return {'dimensional_collapse': dim_results, 'generalized_k_anonymity_d6': k_stats}


# ==============================================================================
# COHORT B: Real-World Clinical EHR (Diabetes 130-US Hospitals, Strack et al. 2014)
# Uses STRICTLY public, data-independent WHO/CMS ICD-9 chapters & fixed clinical ranges
# (ZERO train/test leakage and ZERO unaccounted preprocessing privacy expenditure).
# ==============================================================================
def icd9_public_chapter(code):
    """Map ICD-9 string to 9 public standard clinical chapters (Strack et al., 2014)."""
    if not code or code == '?':
        return 8
    if code.startswith('V') or code.startswith('E'):
        return 8
    try:
        v = float(code)
    except ValueError:
        return 8
    if 390 <= v <= 459 or v == 785:
        return 0  # Circulatory
    if 460 <= v <= 519 or v == 786:
        return 1  # Respiratory
    if 520 <= v <= 579 or v == 787:
        return 2  # Digestive
    if 250 <= v < 251:
        return 3  # Diabetes
    if 800 <= v <= 999:
        return 4  # Injury
    if 710 <= v <= 739:
        return 5  # Musculoskeletal
    if 580 <= v <= 629 or v == 788:
        return 6  # Genitourinary
    if 140 <= v <= 239:
        return 7  # Neoplasms
    return 8      # Other


def load_diabetes130_unique_patients(arff_path):
    if not os.path.exists(arff_path):
        print(f'Downloading Diabetes 130-US Hospitals (OpenML ID 4541) to {arff_path}...')
        urllib.request.urlretrieve(OPENML_DIABETES130_URL, arff_path)
    cols, rows, in_data, seen = [], [], False, set()
    with open(arff_path, encoding='utf-8') as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith('%'):
                continue
            if not in_data:
                if line.lower().startswith('@attribute'):
                    cols.append(line.split()[1])
                elif line.lower().startswith('@data'):
                    in_data = True
            else:
                parts = [p.strip("'") for p in line.split(',')]
                pid = parts[1]
                if pid not in seen:
                    seen.add(pid)
                    rows.append(dict(zip(cols, parts)))
    return [r for r in rows if r['race'] != '?' and r['gender'] in ('Male', 'Female')]


def run_real_ehr_qi_experiment(clean_rows, slice_rows):
    def analyze(ds):
        n = len(ds)
        specs = [
            (2, 'd=2 (Age [10-yr], Gender)', ('age', 'gender')),
            (3, 'd=3 (+Race)', ('age', 'gender', 'race')),
            (4, 'd=4 (+Admission Type)', ('age', 'gender', 'race', 'admission_type_id')),
            (5, 'd=5 (+Primary ICD-9)', ('age', 'gender', 'race', 'admission_type_id', 'diag_1')),
            (6, 'd=6 (+Secondary ICD-9)', ('age', 'gender', 'race', 'admission_type_id', 'diag_1', 'diag_2')),
            (7, 'd=7 (+Tertiary ICD-9)', ('age', 'gender', 'race', 'admission_type_id', 'diag_1', 'diag_2', 'diag_3')),
        ]
        out = []
        for d, label, fields in specs:
            c = Counter(tuple(r[k] for k in fields) for r in ds)
            uniq = sum(1 for v in c.values() if v == 1)
            mean_risk = len(c) / n
            k5_supp = sum(v for v in c.values() if v < 5) / n
            out.append({
                'd': d,
                'label': label,
                'uniqueness_pct': round(100.0 * uniq / n, 2),
                'mean_reid_risk': round(mean_risk, 4),
                'k5_suppression_pct': round(100.0 * k5_supp, 2),
            })
        return {'n_patients': n, 'dimensional_collapse': out}

    return {
        'full_130_hospitals': analyze(clean_rows),
        'hospital_slice': analyze(slice_rows),
    }


def build_public_bounded_real_ehr_features(slice_rows):
    """
    Strictly public, data-independent clinical feature map (zero preprocessing privacy leakage):
      - Fixed public clinical bounds for age and 8 utilization/lab counts
      - Public WHO/CMS 9-chapter ICD-9 encoding for diag_1, diag_2, diag_3 (27 binary indicators)
      - Public CMS admission_type (1..8), discharge_disposition (top 8 standard CMS codes),
        admission_source (top 7 standard CMS codes), lab flags, 9 diabetes medication encodings
      - Pairwise quadratic interactions among the 10 bounded numeric/demographic covariates (+55 dims)
      Total dimension = 128 strictly data-independent bounded clinical features.
    """
    age_map = {
        '[0-10)': 5, '[10-20)': 15, '[20-30)': 25, '[30-40)': 35, '[40-50)': 45,
        '[50-60)': 55, '[60-70)': 65, '[70-80)': 75, '[80-90)': 85, '[90-100)': 95,
    }
    # Public fixed (center, scale) bounds derived from public EHR domain limits (never from data)
    public_num = [
        ('time_in_hospital', 4.0, 4.0, 14.0),
        ('num_lab_procedures', 45.0, 25.0, 120.0),
        ('num_procedures', 1.5, 2.0, 6.0),
        ('num_medications', 15.0, 10.0, 60.0),
        ('number_outpatient', 0.5, 2.0, 10.0),
        ('number_emergency', 0.2, 1.5, 10.0),
        ('number_inpatient', 0.5, 1.5, 10.0),
        ('number_diagnoses', 7.0, 3.0, 16.0),
    ]
    med_cols = [
        'metformin', 'repaglinide', 'nateglinide', 'glimepiride',
        'glipizide', 'glyburide', 'pioglitazone', 'rosiglitazone', 'insulin',
    ]
    cms_adm_types = ['1', '2', '3', '5', '6']
    cms_disch = ['1', '2', '3', '6', '7', '11', '18', '22']
    cms_src = ['1', '2', '4', '6', '7', '17']

    records = []
    for idx, r in enumerate(slice_rows):
        base_num = [
            (age_map[r['age']] - 65.0) / 20.0,
            1.0 if r['gender'] == 'Male' else -1.0,
        ]
        for col, ctr, sc, cap in public_num:
            val = min(float(r[col]), cap)
            base_num.append((val - ctr) / sc)

        v = list(base_num)  # 10 dims
        # Lab & regimen flags (4 dims)
        v.append(1.0 if r['max_glu_serum'] in ('>200', '>300') else 0.0)
        v.append(1.0 if r['A1Cresult'] in ('>7', '>8') else 0.0)
        v.append(1.0 if r['change'] == 'Ch' else 0.0)
        v.append(1.0 if r['diabetesMed'] == 'Yes' else 0.0)
        # 9 diabetes meds (9 dims)
        for mc in med_cols:
            val = r[mc]
            v.append(1.0 if val == 'Up' else (-1.0 if val == 'Down' else (0.5 if val == 'Steady' else 0.0)))
        # 3 x 9 public ICD-9 chapters (27 dims)
        for df in ('diag_1', 'diag_2', 'diag_3'):
            ch = icd9_public_chapter(r[df])
            for c_idx in range(9):
                v.append(1.0 if ch == c_idx else 0.0)
        # Public CMS admission/discharge/source codes (19 dims)
        for code in cms_adm_types:
            v.append(1.0 if r['admission_type_id'] == code else 0.0)
        for code in cms_disch:
            v.append(1.0 if r['discharge_disposition_id'] == code else 0.0)
        for code in cms_src:
            v.append(1.0 if r['admission_source_id'] == code else 0.0)
        # Pairwise quadratic interactions among the 10 bounded numeric/demographic dims (+55 dims)
        for i in range(10):
            for j in range(i, 10):
                v.append(0.35 * base_num[i] * base_num[j])

        records.append({
            'id': idx,
            'is_minority': 0 if r['race'] == 'Caucasian' else 1,
            'is_small_minority': 1 if r['race'] in ('Hispanic', 'Asian', 'Other') else 0,
            'phi': v,
            'nz': [(j, x) for j, x in enumerate(v) if x != 0.0],
            'phi_norm_p1': math.sqrt(1.0 + sum(x * x for x in v)),
            'y': 1 if r['readmitted'] != 'NO' else 0,
        })
    return records


def run_dpsgd_sweep(pool, cohort_name, lr, steps, batch_size, delta, clip_c, l2_reg, seeds, n_shadows=64, track_small_minority=False):
    n_train = len(pool) // 2
    q = batch_size / float(n_train)

    regimes = [
        {'label': 'Non-DP (no clip)', 'target_eps': None, 'clip_c': None},
        {'label': 'Clip-Only (C=1.0, sig=0)', 'target_eps': None, 'clip_c': clip_c},
        {'label': 'eps=10.0', 'target_eps': 10.0, 'clip_c': clip_c},
        {'label': 'eps=3.0',  'target_eps': 3.0,  'clip_c': clip_c},
        {'label': 'eps=1.0',  'target_eps': 1.0,  'clip_c': clip_c},
        {'label': 'eps=0.5',  'target_eps': 0.5,  'clip_c': clip_c},
        {'label': 'eps=0.2',  'target_eps': 0.2,  'clip_c': clip_c},
    ]

    # Precompute 5 independent stratified train/test splits (not 1 fixed split!)
    splits = [stratified_split_indices(pool, seed=s * 17) for s in seeds]

    print(f'\n=== DP-SGD Sweep: {cohort_name} (N={len(pool)}, N_train={n_train}, d={len(pool[0]["phi"])}, T={steps}, L={batch_size}, q={q:.4f}, lr={lr}, l2={l2_reg}, 5 stratified splits, M={n_shadows} LiRA shadows) ===')
    results = []
    saved_models_for_syn = {}
    for reg_idx, cfg in enumerate(regimes):
        if cfg['target_eps'] is not None:
            sigma, exact_eps, opt_alpha = calibrate_sigma_for_epsilon(cfg['target_eps'], q, steps, delta)
        else:
            sigma, exact_eps, opt_alpha = 0.0, float('inf'), None

        shadow_stats = fit_lira_shadows(
            pool, sigma=sigma, clip_c=cfg['clip_c'], lr=lr,
            expected_lot_size=batch_size, steps=steps, l2_reg=l2_reg,
            n_shadows=n_shadows, base_seed=9000 + reg_idx * 500,
        )

        runs = []
        for s_idx, s in enumerate(seeds):
            tr_idx, te_idx = splits[s_idx]
            tr_set = set(tr_idx)
            train_data = [pool[i] for i in tr_idx]
            test_data = [pool[i] for i in te_idx]

            w, b = train_logistic_dpsgd(
                train_data, sigma=sigma, clip_c=cfg['clip_c'], lr=lr,
                expected_lot_size=batch_size, steps=steps, l2_reg=l2_reg, seed=s,
            )
            if cfg['label'] == 'eps=1.0':
                saved_models_for_syn[s_idx] = (w, b, train_data, test_data)

            te_p, te_nl, _ = predict_records(w, b, test_data)
            _, tr_nl, _ = predict_records(w, b, train_data)
            _, _, pool_logits = predict_records(w, b, pool)

            te_y = [r['y'] for r in test_data]
            test_auroc = compute_auroc(te_y, te_p)
            maj_auroc = compute_auroc(
                [r['y'] for r in test_data if r['is_minority'] == 0],
                [p for r, p in zip(test_data, te_p) if r['is_minority'] == 0],
            )
            min_auroc = compute_auroc(
                [r['y'] for r in test_data if r['is_minority'] == 1],
                [p for r, p in zip(test_data, te_p) if r['is_minority'] == 1],
            )
            mia_labels = [1] * len(tr_nl) + [0] * len(te_nl)
            mia_scores = tr_nl + te_nl
            loss_mia_auroc = compute_auroc(mia_labels, mia_scores)
            loss_mia_tpr1 = compute_tpr_at_fpr(mia_labels, mia_scores, 0.01)
            lira_auroc, lira_tpr1 = score_lira(shadow_stats, pool_logits, tr_set)

            row = {
                'test_auroc': test_auroc,
                'maj_auroc': maj_auroc,
                'min_auroc': min_auroc,
                'fairness_gap': maj_auroc - min_auroc,
                'loss_mia_auroc': loss_mia_auroc,
                'loss_mia_tpr1': loss_mia_tpr1,
                'lira_auroc': lira_auroc,
                'lira_tpr1': lira_tpr1,
            }
            if track_small_minority:
                row['small_min_auroc'] = compute_auroc(
                    [r['y'] for r in test_data if r['is_small_minority'] == 1],
                    [p for r, p in zip(test_data, te_p) if r['is_small_minority'] == 1],
                )
            runs.append(row)

        def ms(key):
            vals = [r[key] for r in runs]
            return round(statistics.mean(vals), 4), round(statistics.stdev(vals), 4)

        summary = {
            'label': cfg['label'],
            'target_eps': cfg['target_eps'],
            'exact_eps': None if exact_eps == float('inf') else round(exact_eps, 3),
            'sigma': round(sigma, 3),
            'opt_alpha': opt_alpha,
            'delta': delta,
        }
        for k in ['test_auroc', 'maj_auroc', 'min_auroc', 'fairness_gap',
                  'loss_mia_auroc', 'loss_mia_tpr1', 'lira_auroc', 'lira_tpr1']:
            m, sd = ms(k)
            summary[f'{k}_mean'] = m
            summary[f'{k}_sd'] = sd
        if track_small_minority:
            m, sd = ms('small_min_auroc')
            summary['small_min_auroc_mean'] = m
            summary['small_min_auroc_sd'] = sd

        results.append(summary)
        extra = f" | SmallMin={summary['small_min_auroc_mean']:.3f}+/-{summary['small_min_auroc_sd']:.3f}" if track_small_minority else ''
        print(
            f"  {summary['label']:24s} | sig={summary['sigma']:5.2f} | "
            f"Test={summary['test_auroc_mean']:.3f}+/-{summary['test_auroc_sd']:.3f} | "
            f"Maj={summary['maj_auroc_mean']:.3f}+/-{summary['maj_auroc_sd']:.3f} | "
            f"Min={summary['min_auroc_mean']:.3f}+/-{summary['min_auroc_sd']:.3f} | "
            f"Gap={summary['fairness_gap_mean']:+.3f}+/-{summary['fairness_gap_sd']:.3f}{extra} | "
            f"LossMIA={summary['loss_mia_auroc_mean']:.3f} | "
            f"LiRA={summary['lira_auroc_mean']:.3f}+/-{summary['lira_auroc_sd']:.3f} (TPR@1%={100*summary['lira_tpr1_mean']:.2f}%+/-{100*summary['lira_tpr1_sd']:.2f}%)"
        )
    return results, saved_models_for_syn


# ==============================================================================
# EXPERIMENT 3: Empirical Test of EU AI Act Art. 4a(1)(a) (DP-Synthetic Bias Audit)
# ==============================================================================
def run_dp_synthetic_art4a_audit(saved_models, delta=1e-4, seeds=None):
    """
    Tests whether an (eps_syn, delta)-DP synthetic audit dataset can accurately detect the
    deployed DP-SGD (eps=1.0) classifier's true majority-vs-minority fairness gap Delta_real.

    Synthetic generator:
      Partitions real audit records into 4 disjoint cells c in {(g, y) : g in {0,1}, y in {0,1}}.
      By parallel composition under add/remove adjacency, releasing per-cell count n_c (L2 sensitivity = 1),
      L2-clipped feature sum S_c (||phi||_2 <= R, L2 sensitivity = R), and L2-clipped diagonal
      second-moment sum Q_c (||phi^2||_2 <= R^2, L2 sensitivity = R^2) splits privacy budget
      across 3 Gaussian queries via zCDP/RDP composition (each with sigma_q = sqrt(3) * sigma_base).
      Samples synthetic audit records from N(mu_hat_c, diag(var_hat_c)) and compares estimated
      subgroup gap Delta_syn against ground-truth Delta_real on real held-out patients.
    """
    eps_grid = [None, 10.0, 3.0, 1.0, 0.5]
    clip_r = 8.0
    print('\n=== Experiment 3: EU AI Act Art. 4a(1)(a) DP-Synthetic Bias-Auditing Validation (Target Model: Cohort A DP-SGD eps=1.0) ===')
    out = []
    for eps_syn in eps_grid:
        real_gaps, syn_gaps, abs_errs, syn_min_aurocs, syn_maj_aurocs = [], [], [], [], []
        for s_idx, (w, b, _tr, real_test) in saved_models.items():
            # Ground truth on real test cohort
            te_p, _, _ = predict_records(w, b, real_test)
            maj_real = compute_auroc(
                [r['y'] for r in real_test if r['is_minority'] == 0],
                [p for r, p in zip(real_test, te_p) if r['is_minority'] == 0],
            )
            min_real = compute_auroc(
                [r['y'] for r in real_test if r['is_minority'] == 1],
                [p for r, p in zip(real_test, te_p) if r['is_minority'] == 1],
            )
            gap_real = maj_real - min_real
            real_gaps.append(gap_real)

            rng = random.Random(7000 + s_idx * 97 + int((eps_syn or 999) * 10))
            d_feat = len(real_test[0]['phi'])
            # Parallel composition across 4 disjoint (subgroup, label) cells; 3 sequential queries inside each cell
            if eps_syn is not None:
                sig_base = calibrate_single_step_gaussian_sigma(eps_syn, delta)
                sig_q = sig_base * math.sqrt(3.0)
            else:
                sig_q = 0.0

            syn_records = []
            for g in (0, 1):
                for y_val in (0, 1):
                    cell = [r['phi'] for r in real_test if r['is_minority'] == g and r['y'] == y_val]
                    n_c = len(cell)
                    n_hat = max(15, int(round(n_c + (rng.gauss(0.0, sig_q) if sig_q > 0 else 0.0))))

                    sum_v = [0.0] * d_feat
                    sum_sq = [0.0] * d_feat
                    for phi in cell:
                        nrm = math.sqrt(sum(x * x for x in phi))
                        sc = (clip_r / nrm) if nrm > clip_r else 1.0
                        for j, x in enumerate(phi):
                            xc = x * sc
                            sum_v[j] += xc
                            sum_sq[j] += xc * xc

                    mu_hat = []
                    sd_hat = []
                    for j in range(d_feat):
                        s1 = sum_v[j] + (rng.gauss(0.0, sig_q * clip_r) if sig_q > 0 else 0.0)
                        s2 = sum_sq[j] + (rng.gauss(0.0, sig_q * clip_r * clip_r) if sig_q > 0 else 0.0)
                        mj = max(-3.0, min(3.0, s1 / float(n_hat)))
                        vj = max(0.05, min(4.0, s2 / float(n_hat) - mj * mj))
                        mu_hat.append(mj)
                        sd_hat.append(math.sqrt(vj))

                    for _ in range(n_hat):
                        phi_syn = [rng.gauss(mu_hat[j], sd_hat[j]) for j in range(d_feat)]
                        syn_records.append({'is_minority': g, 'y': y_val, 'phi': phi_syn})

            syn_p, _, _ = predict_records(w, b, syn_records)
            maj_syn = compute_auroc(
                [r['y'] for r in syn_records if r['is_minority'] == 0],
                [p for r, p in zip(syn_records, syn_p) if r['is_minority'] == 0],
            )
            min_syn = compute_auroc(
                [r['y'] for r in syn_records if r['is_minority'] == 1],
                [p for r, p in zip(syn_records, syn_p) if r['is_minority'] == 1],
            )
            gap_syn = maj_syn - min_syn
            syn_maj_aurocs.append(maj_syn)
            syn_min_aurocs.append(min_syn)
            syn_gaps.append(gap_syn)
            abs_errs.append(abs(gap_syn - gap_real))

        row = {
            'label': 'Non-DP Synthetic (eps=inf)' if eps_syn is None else f'DP-Synthetic (eps={eps_syn})',
            'eps_syn': eps_syn,
            'real_gap_mean': round(statistics.mean(real_gaps), 4),
            'syn_maj_auroc_mean': round(statistics.mean(syn_maj_aurocs), 4),
            'syn_min_auroc_mean': round(statistics.mean(syn_min_aurocs), 4),
            'syn_gap_mean': round(statistics.mean(syn_gaps), 4),
            'syn_gap_sd': round(statistics.stdev(syn_gaps), 4),
            'gap_abs_error_mean': round(statistics.mean(abs_errs), 4),
            'gap_abs_error_sd': round(statistics.stdev(abs_errs), 4),
        }
        out.append(row)
        print(
            f"  {row['label']:28s} | True Gap={row['real_gap_mean']:+.3f} | "
            f"Syn Maj={row['syn_maj_auroc_mean']:.3f} Syn Min={row['syn_min_auroc_mean']:.3f} | "
            f"Est Gap={row['syn_gap_mean']:+.3f}+/-{row['syn_gap_sd']:.3f} | "
            f"|Error|={row['gap_abs_error_mean']:.3f}+/-{row['gap_abs_error_sd']:.3f}"
        )
    return out


def main():
    parser = argparse.ArgumentParser(description='Reproducible Dual-Cohort Clinical Privacy & Art. 4a Benchmark')
    parser.add_argument('--real-data', default='diabetes130_4541.arff', help='Path to OpenML 4541 Diabetes130US ARFF')
    parser.add_argument('--shadows', type=int, default=64, help='Number of online LiRA shadow models per regime')
    args = parser.parse_args()

    seeds = [101, 202, 303, 404, 505]
    steps = 300
    delta = 1e-4
    clip_c = 1.0
    l2_reg = 1e-4

    # --- Cohort A: Controlled Synthetic EHDS Cohort ---
    print('=== Cohort A: Controlled Synthetic EHDS Cohort (N=4,000, exact 12.0% minority, d=243) ===')
    syn_records = generate_synthetic_ehds_cohort(n_total=4000, seed=42)
    syn_qi = run_synthetic_qi_experiment(syn_records)
    for row in syn_qi['dimensional_collapse']:
        print(f"  {row['label']:26s} | Unique: {row['uniqueness_pct']:6.2f}% | Mean Risk: {row['mean_reid_risk']:.4f}")
    print('  Generalized k-anonymity at d=6:', syn_qi['generalized_k_anonymity_d6'])

    syn_dp, saved_syn_models = run_dpsgd_sweep(
        syn_records, 'Cohort A: Synthetic EHDS',
        lr=0.45, steps=steps, batch_size=64, delta=delta, clip_c=clip_c, l2_reg=l2_reg,
        seeds=seeds, n_shadows=args.shadows, track_small_minority=False,
    )

    # --- Experiment 3: EU AI Act Art. 4a(1)(a) DP-Synthetic Bias Audit ---
    art4a_syn_audit = run_dp_synthetic_art4a_audit(saved_syn_models, delta=delta, seeds=seeds)

    # --- Cohort B: Real-World Diabetes 130-US Hospitals (Zero Leakage Public Feature Bounds) ---
    print('\n=== Cohort B: Real EHR (Diabetes 130-US Hospitals, Strack et al. 2014, N_slice=6,000, Public Bounds) ===')
    clean_rows = load_diabetes130_unique_patients(args.real_data)
    rng_slice = random.Random(42)
    slice_rows = rng_slice.sample(clean_rows, 6000)
    real_qi = run_real_ehr_qi_experiment(clean_rows, slice_rows)
    for scope, block in real_qi.items():
        print(f"  --- Real EHR QI Collapse ({scope}, N={block['n_patients']}) ---")
        for row in block['dimensional_collapse']:
            print(f"    {row['label']:26s} | Unique: {row['uniqueness_pct']:6.2f}% | Mean Risk: {row['mean_reid_risk']:.4f} | k=5 supp: {row['k5_suppression_pct']:6.2f}%")

    real_records = build_public_bounded_real_ehr_features(slice_rows)
    # Match sampling rate q = 96 / 3000 = 0.032 so RDP sigma calibration is identical to Cohort A!
    real_dp, _ = run_dpsgd_sweep(
        real_records, 'Cohort B: Diabetes 130-US Real EHR',
        lr=0.35, steps=steps, batch_size=96, delta=delta, clip_c=clip_c, l2_reg=l2_reg,
        seeds=seeds, n_shadows=args.shadows, track_small_minority=True,
    )

    out = {
        'protocol': {
            'classifier': 'L2-regularized binary logistic regression with pairwise quadratic interactions',
            'sampling_rate_q': 0.032,
            'steps_T': steps,
            'clip_C': clip_c,
            'l2_reg': l2_reg,
            'delta': delta,
            'resampling': '5 independent stratified 50/50 train/test splits',
            'seeds': seeds,
            'lira_shadows_M': args.shadows,
            'lira_variance': 'Per-example empirical-Bayes 50/50 shrinkage toward global variance',
            'empty_batch_dp': 'Formal Poisson DP: weight decay and Gaussian noise applied even on empty lots',
            'preprocessing_privacy': 'Strictly public data-independent WHO/CMS clinical bounds (zero leakage)',
        },
        'cohort_a_synthetic_ehds': {
            'n_total': len(syn_records),
            'n_train': 2000,
            'n_test': 2000,
            'expected_lot_L': 64,
            'minority_fraction': round(sum(r['is_minority'] for r in syn_records) / len(syn_records), 4),
            'feature_dim': len(syn_records[0]['phi']),
            'lr': 0.45,
            'qi_linkage': syn_qi,
            'dpsgd_tradeoff': syn_dp,
        },
        'experiment_3_art4a_dp_synthetic_audit': art4a_syn_audit,
        'cohort_b_real_diabetes130': {
            'source': 'Strack et al. (2014), UCI ID 296 / OpenML ID 4541 (first encounter per unique patient)',
            'n_unique_patients_full': len(clean_rows),
            'n_slice': len(real_records),
            'n_train': 3000,
            'n_test': 3000,
            'expected_lot_L': 96,
            'non_caucasian_fraction': round(sum(r['is_minority'] for r in real_records) / len(real_records), 4),
            'small_minority_fraction': round(sum(r['is_small_minority'] for r in real_records) / len(real_records), 4),
            'feature_dim': len(real_records[0]['phi']),
            'lr': 0.35,
            'qi_linkage': real_qi,
            'dpsgd_tradeoff': real_dp,
        },
    }
    with open('clinical_privacy_benchmark_results.json', 'w', encoding='utf-8') as f:
        json.dump(out, f, indent=2)
    print('\nSaved clinical_privacy_benchmark_results.json successfully.')


if __name__ == '__main__':
    main()
