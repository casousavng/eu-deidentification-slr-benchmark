"""
Reproducible Empirical Clinical Privacy Benchmark (EHDS-Style Cohort)
Pure Python 3 standard library (deterministic seeds, zero external dependencies).

Evaluates:
  1. Static Redaction (Pseudonymization alone, xi_key = 0) vs. Syntactic k-Anonymity:
     - Empirical singling-out uniqueness and mean linkage risk (xi_QI) across QI dimensions d=2..6
     - Suppression rate and diagnostic utility loss under k=5 and k=10 generalization
  2. DP-SGD (per-sample clipping C, Gaussian multiplier sigma) with exact Subsampled Gaussian
     Renyi Differential Privacy (RDP) accounting at delta = 1e-4 << 1/N_train (N_train = 2000):
     - Overall Test AUROC (clinical diagnostic utility)
     - Empirical Membership Inference Attack (MIA) AUROC & Advantage (Yeom loss-threshold attack)
     - Minority Subgroup Fairness Gap (Disparate Impact: AUROC_majority - AUROC_minority)
       across privacy budgets epsilon in {inf, 10.0, 3.0, 1.0, 0.5, 0.2}.
"""

import json
import math
import random
import statistics
from collections import Counter


def sigmoid(z):
    if z >= 0:
        ez = math.exp(-z)
        return 1.0 / (1.0 + ez)
    ez = math.exp(z)
    return ez / (1.0 + ez)


def compute_auroc(labels, scores):
    """Exact Mann-Whitney U / trapezoidal AUROC."""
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


def rdp_subsampled_gaussian_order(q, sigma, alpha):
    """
    Exact numerical upper bound on RDP of Poisson-subsampled Gaussian mechanism
    for integer order alpha >= 2 (Mironov et al. 2019, Section 3.3):
      RDP_alpha(q, sigma) = (1 / (alpha - 1)) * log( sum_{k=0}^{alpha} C(alpha, k) (1-q)^{alpha-k} q^k exp((k^2 - k) / (2 sigma^2)) )
    Computed stably in log-space.
    """
    if sigma <= 0:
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
        # Balle et al. (2020) / Mironov (2017) standard conversion:
        eps = rdp + math.log(1.0 / delta) / (alpha - 1.0)
        if eps < best_eps:
            best_eps = eps
            best_alpha = alpha
    return best_eps, best_alpha


def calibrate_sigma_for_epsilon(target_eps, q, steps, delta):
    """Binary search for exact noise multiplier sigma achieving target (epsilon, delta)-DP."""
    lo, hi = 0.25, 40.0
    for _ in range(45):
        mid = 0.5 * (lo + hi)
        eps, _ = compute_dp_epsilon(q, mid, steps, delta)
        if eps > target_eps:
            lo = mid
        else:
            hi = mid
    final_eps, best_alpha = compute_dp_epsilon(q, hi, steps, delta)
    return hi, final_eps, best_alpha


def generate_ehds_cohort(n_total=4000, seed=42):
    """
    Generate realistic EHDS-style clinical EHR cohort (N=4,000):
    - 6 structured quasi-identifiers (age, sex, NUTS-3 region, admission month, primary ICD-10, comorbidity code)
    - 24 clinical/biomarker features (including minority-cohort-specific risk factors so underrepresented
      patients [12%] have a distinct signal requiring minority gradient preservation)
    """
    rng = random.Random(seed)
    records = []

    # True logistic weights for clinical adverse event (30-day readmission)
    # 12 shared clinical features + 12 minority-enriched clinical biomarkers (e.g., rare genetic/chronic markers)
    w_shared = [0.85, -0.75, 0.65, -0.60, 0.55, 0.50, -0.45, 0.40, 0.35, -0.35, 0.30, -0.30]
    w_minority = [1.25, -1.15, 1.05, -0.95, 0.90, -0.85, 0.80, -0.75, 0.70, -0.65, 0.60, -0.55]

    for idx in range(n_total):
        is_minority = 1 if rng.random() < 0.12 else 0

        # Quasi-identifiers
        age = max(18, min(89, int(rng.gauss(58 if not is_minority else 49, 15))))
        sex = rng.randint(0, 1)
        nuts3 = rng.randint(1, 25)         # 25 EU regional hospital catchments
        adm_month = rng.randint(1, 24)     # 24-month cohort window
        icd_primary = rng.randint(1, 18)   # 18 primary ICD-10 chapters
        comorb_code = rng.randint(0, 11)   # 12 secondary comorbidity profiles

        # Continuous clinical biomarkers + high-dimensional EHR/genomic covariates (mimicking real EHR sparsity)
        x_shared = [rng.gauss(0.0, 1.0) for _ in range(12)]
        if is_minority:
            x_min = [rng.gauss(0.0, 1.15) for _ in range(12)]
            logit = 0.25 * sum(w * x for w, x in zip(w_shared, x_shared)) \
                    + 0.95 * sum(w * x for w, x in zip(w_minority, x_min)) \
                    + 0.02 * (age - 55) - 0.1
        else:
            x_min = [rng.gauss(0.0, 0.18) for _ in range(12)]
            logit = 0.90 * sum(w * x for w, x in zip(w_shared, x_shared)) \
                    + 0.02 * (age - 55) - 0.1

        # Add 160 auxiliary high-dimensional EHR/genomic covariates (realistic clinical feature space)
        x_aux = [rng.gauss(0.0, 0.65) for _ in range(160)]

        # Add clinical noise & sample binary outcome
        p = sigmoid(logit + rng.gauss(0.0, 0.45))
        y = 1 if rng.random() < p else 0

        # Standardized feature vector (d=186: 12 shared + 12 minority-specific + normalized age + sex + 160 EHR covariates)
        x_vec = x_shared + x_min + [(age - 55.0) / 15.0, float(sex) - 0.5] + x_aux

        records.append({
            'id': idx,
            'is_minority': is_minority,
            'qi': (age, sex, nuts3, adm_month, icd_primary, comorb_code),
            'x': x_vec,
            'y': y,
        })
    return records


def run_qi_linkage_experiment(records):
    """
    Experiment 1: Quantify xi_QI (singling-out uniqueness & expected re-identification risk)
    under static redaction (keyed pseudonymization with xi_key = 0) vs. syntactic k-anonymity.
    """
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
        keys = [r['qi'][:d] for r in records]
        counts = Counter(keys)
        unique_cnt = sum(1 for c in counts.values() if c == 1)
        # Expected prosecutor re-identification probability = (1/N) * sum_i (1 / |[t_i]_Q|) = |classes| / N
        mean_risk = len(counts) / n
        # k-anonymity compliance rate without generalization (records in classes with size >= 5)
        k5_ok = sum(c for c in counts.values() if c >= 5) / n
        dim_results.append({
            'd': d,
            'label': dim_names[d - 2],
            'uniqueness_pct': round(100.0 * unique_cnt / n, 2),
            'mean_reid_risk': round(mean_risk, 4),
            'k5_unsuppressed_pct': round(100.0 * k5_ok, 2),
        })

    # Generalized syntactic k-anonymity at d=6: 10-year age bins, quarterly admission, 6 coarse ICD groups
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


def train_model_dpsgd(train_data, sigma, clip_c, lr, batch_size, steps, l2_reg=1e-4, seed=0, dp_enabled=True):
    """
    Train regularized logistic/quadratic clinical model using exact DP-SGD (Eq. 2).
    Uses rich feature expansion (linear + pairwise interactions for first 8 dims = 26 + 36 = 62 params + bias)
    to capture realistic memorization risk in clinical ML.
    """
    rng = random.Random(seed)
    n_train = len(train_data)
    d_feat = len(train_data[0]['phi'])
    w = [0.0] * d_feat
    b = 0.0

    for _ in range(steps):
        # Poisson-style subsampling (each sample independently included with prob q = batch_size / n_train)
        q = batch_size / n_train
        batch = [rec for rec in train_data if rng.random() < q]
        if not batch:
            batch = [train_data[rng.randrange(n_train)]]

        grad_w = [0.0] * d_feat
        grad_b = 0.0

        for rec in batch:
            phi = rec['phi']
            y = rec['y']
            z = b + sum(wi * xi for wi, xi in zip(w, phi))
            p = sigmoid(z)
            err = p - y  # dL/dz for binary cross-entropy

            # Per-sample gradient
            gw = [err * xi for xi in phi]
            gb = err

            if dp_enabled:
                norm_sq = gb * gb + sum(g * g for g in gw)
                norm = math.sqrt(norm_sq)
                scale = min(1.0, clip_c / (norm + 1e-12))
                for j in range(d_feat):
                    grad_w[j] += gw[j] * scale
                grad_b += gb * scale
            else:
                for j in range(d_feat):
                    grad_w[j] += gw[j]
                grad_b += gb

        # Normalize by expected batch size B and inject calibrated Gaussian noise N(0, (sigma * C / B)^2 I)
        denom = float(batch_size) if dp_enabled else float(len(batch))
        noise_std = (sigma * clip_c / denom) if (dp_enabled and sigma > 0) else 0.0

        for j in range(d_feat):
            g_avg = grad_w[j] / denom + l2_reg * w[j]
            if noise_std > 0:
                g_avg += rng.gauss(0.0, noise_std)
            w[j] -= lr * g_avg

        gb_avg = grad_b / denom
        if noise_std > 0:
            gb_avg += rng.gauss(0.0, noise_std)
        b -= lr * gb_avg

    return w, b


def expand_features(rec):
    """Expand 26 raw clinical features with second-order nonlinear interactions (total dim = 82)."""
    x = rec['x']
    phi = list(x)
    # Pairwise products among first 8 shared and first 6 minority biomarkers (28 + 15 + 13 = 56 extra)
    for i in range(8):
        for j in range(i, 8):
            phi.append(0.35 * x[i] * x[j])
    for i in range(12, 18):
        for j in range(i, 18):
            phi.append(0.35 * x[i] * x[j])
    return phi


def evaluate_model(w, b, train_data, test_data):
    """Compute overall Test AUROC, Majority/Minority AUROC, Fairness Gap, and Empirical MIA AUROC/Advantage."""
    def score_and_loss(dataset):
        scores, labels, neg_losses = [], [], []
        for rec in dataset:
            phi = rec['phi']
            y = rec['y']
            z = b + sum(wi * xi for wi, xi in zip(w, phi))
            p = min(max(sigmoid(z), 1e-9), 1.0 - 1e-9)
            loss = -(y * math.log(p) + (1 - y) * math.log(1.0 - p))
            scores.append(p)
            labels.append(y)
            neg_losses.append(-loss)  # Higher -loss => higher probability of being a training member
        return scores, labels, neg_losses

    tr_s, tr_y, tr_nl = score_and_loss(train_data)
    te_s, te_y, te_nl = score_and_loss(test_data)

    test_auroc = compute_auroc(te_y, te_s)

    # Subgroup AUROCs (Majority vs. Underrepresented 12% Minority Cohort)
    maj_y = [rec['y'] for rec in test_data if rec['is_minority'] == 0]
    maj_s = [s for rec, s in zip(test_data, te_s) if rec['is_minority'] == 0]
    min_y = [rec['y'] for rec in test_data if rec['is_minority'] == 1]
    min_s = [s for rec, s in zip(test_data, te_s) if rec['is_minority'] == 1]

    maj_auroc = compute_auroc(maj_y, maj_s)
    min_auroc = compute_auroc(min_y, min_s)
    fairness_gap = maj_auroc - min_auroc

    # Empirical Loss-Threshold Membership Inference Attack (Yeom et al. / Shokri et al.)
    # Evaluate on overall cohort AND specifically on minority subgroup (higher memorization risk!)
    mia_labels = [1] * len(tr_nl) + [0] * len(te_nl)
    mia_scores = tr_nl + te_nl
    mia_auroc = compute_auroc(mia_labels, mia_scores)

    # Minority-specific MIA AUROC (rare/outlier patients memorize more!)
    tr_min_nl = [nl for rec, nl in zip(train_data, tr_nl) if rec['is_minority'] == 1]
    te_min_nl = [nl for rec, nl in zip(test_data, te_nl) if rec['is_minority'] == 1]
    mia_min_auroc = compute_auroc([1] * len(tr_min_nl) + [0] * len(te_min_nl), tr_min_nl + te_min_nl)

    return {
        'test_auroc': test_auroc,
        'maj_auroc': maj_auroc,
        'min_auroc': min_auroc,
        'fairness_gap': fairness_gap,
        'mia_auroc': mia_auroc,
        'mia_min_auroc': mia_min_auroc,
    }


def main():
    print('Generating reproducible EHDS-style clinical cohort (N=4,000, seed=42)...')
    records = generate_ehds_cohort(n_total=4000, seed=42)
    for r in records:
        r['phi'] = expand_features(r)

    # Experiment 1: QI Linkage & Syntactic k-Anonymity
    print('\n=== Experiment 1: Quasi-Identifier Linkage (xi_QI) & Dimensional Collapse ===')
    qi_res = run_qi_linkage_experiment(records)
    for row in qi_res['dimensional_collapse']:
        print(f"  {row['label']:26s} | Unique: {row['uniqueness_pct']:6.2f}% | Mean Risk: {row['mean_reid_risk']:.4f} | k>=5 raw: {row['k5_unsuppressed_pct']:5.2f}%")
    print('  Generalized k-anonymity at d=6:', qi_res['generalized_k_anonymity_d6'])

    # Experiment 2: DP-SGD Privacy-Utility-Fairness-MIA Sweep
    print('\n=== Experiment 2: DP-SGD (Exact Subsampled Gaussian RDP Accountant) ===')
    train_data = records[:2000]
    test_data = records[2000:]
    n_train = len(train_data)
    batch_size = 64
    q = batch_size / n_train
    steps = 300   # ~9.6 epochs
    delta = 1e-4  # Strictly satisfies delta = 1e-4 << 1/N_train = 5e-4
    clip_c = 1.0
    seeds = [101, 202, 303, 404, 505]

    configs = [
        {'label': 'Non-DP (eps=inf)', 'target_eps': None, 'dp': False, 'lr': 0.25, 'l2': 0.0, 'steps': 800},
        {'label': 'eps=10.0', 'target_eps': 10.0, 'dp': True, 'lr': 0.22, 'l2': 1e-4, 'steps': steps},
        {'label': 'eps=3.0',  'target_eps': 3.0,  'dp': True, 'lr': 0.20, 'l2': 1e-4, 'steps': steps},
        {'label': 'eps=1.0',  'target_eps': 1.0,  'dp': True, 'lr': 0.16, 'l2': 1e-4, 'steps': steps},
        {'label': 'eps=0.5',  'target_eps': 0.5,  'dp': True, 'lr': 0.12, 'l2': 1e-4, 'steps': steps},
        {'label': 'eps=0.2',  'target_eps': 0.2,  'dp': True, 'lr': 0.08, 'l2': 1e-4, 'steps': steps},
    ]

    dp_results = []
    for cfg in configs:
        if cfg['dp']:
            sigma, exact_eps, opt_alpha = calibrate_sigma_for_epsilon(cfg['target_eps'], q, cfg['steps'], delta)
        else:
            sigma, exact_eps, opt_alpha = 0.0, float('inf'), None

        runs = []
        for s in seeds:
            w, b = train_model_dpsgd(
                train_data, sigma=sigma, clip_c=clip_c, lr=cfg['lr'],
                batch_size=batch_size, steps=cfg['steps'], l2_reg=cfg['l2'],
                seed=s, dp_enabled=cfg['dp']
            )
            runs.append(evaluate_model(w, b, train_data, test_data))

        summary = {
            'label': cfg['label'],
            'target_eps': cfg['target_eps'],
            'exact_eps': None if exact_eps == float('inf') else round(exact_eps, 3),
            'sigma': round(sigma, 3),
            'opt_alpha': opt_alpha,
            'delta': delta,
            'test_auroc_mean': round(statistics.mean(r['test_auroc'] for r in runs), 4),
            'test_auroc_sd': round(statistics.stdev(r['test_auroc'] for r in runs), 4),
            'maj_auroc_mean': round(statistics.mean(r['maj_auroc'] for r in runs), 4),
            'min_auroc_mean': round(statistics.mean(r['min_auroc'] for r in runs), 4),
            'fairness_gap_mean': round(statistics.mean(r['fairness_gap'] for r in runs), 4),
            'fairness_gap_sd': round(statistics.stdev(r['fairness_gap'] for r in runs), 4),
            'mia_auroc_mean': round(statistics.mean(r['mia_auroc'] for r in runs), 4),
            'mia_min_auroc_mean': round(statistics.mean(r['mia_min_auroc'] for r in runs), 4),
            'mia_min_auroc_sd': round(statistics.stdev(r['mia_min_auroc'] for r in runs), 4),
        }
        dp_results.append(summary)
        print(
            f"  {summary['label']:16s} | sigma={summary['sigma']:5.2f} | "
            f"Test AUROC={summary['test_auroc_mean']:.3f}+/-{summary['test_auroc_sd']:.3f} | "
            f"Maj={summary['maj_auroc_mean']:.3f} Min={summary['min_auroc_mean']:.3f} "
            f"(Gap={summary['fairness_gap_mean']:+.3f}) | "
            f"MIA={summary['mia_auroc_mean']:.3f} (Min-MIA={summary['mia_min_auroc_mean']:.3f})"
        )

    out = {
        'cohort': {
            'n_total': len(records),
            'n_train': n_train,
            'n_test': len(test_data),
            'minority_fraction': round(sum(r['is_minority'] for r in records) / len(records), 4),
            'feature_dim_expanded': len(records[0]['phi']),
            'batch_size': batch_size,
            'steps': steps,
            'clip_c': clip_c,
            'delta': delta,
            'seeds': seeds,
        },
        'experiment_1_qi_linkage': qi_res,
        'experiment_2_dpsgd_tradeoff': dp_results,
    }
    with open('clinical_privacy_benchmark_results.json', 'w', encoding='utf-8') as f:
        json.dump(out, f, indent=2)
    print('\nSaved clinical_privacy_benchmark_results.json successfully.')


if __name__ == '__main__':
    main()
