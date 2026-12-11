"""
Tri-cohort clinical privacy benchmark (v2).

Experiments
  E1  Quasi-identifier uniqueness on real records (Cohorts B and C), including
      sample-vs-population uniqueness across sampling fractions.
  E2  Utility / subgroup fairness of Non-DP SGD, clip-only SGD (clipping sweep)
      and Poisson-subsampled DP-SGD for logistic regression and a one-hidden-layer
      MLP, over 20 stratified resamples, with paired Wilcoxon tests (Holm-corrected)
      and bootstrap confidence intervals.
  E2b Online LiRA membership inference (64 shadows, leave-one-out targets).
  E3  AI Act Art. 4a(1)(a): can DP synthetic data (MST, AIM, DP-CTGAN) replace real
      sensitive data when estimating a deployed model's subgroup AUROC gap?

Cohorts
  A  Stylised mechanism cohort (synthetic, 12% minority with minority-specific signal).
  B  Diabetes 130-US Hospitals (Strack et al., 2014), first encounter per patient,
     30-day readmission; race is never a model input.
  C  CDC BRFSS 2015 Diabetes Health Indicators (UCI 891), diabetes status.

Hyperparameters (learning rate, clipping norm) are selected on a disjoint tuning
split that is treated as public data, so selection consumes no privacy budget of the
experimental pool. All feature encodings use public, data-independent domains.

Usage:  python privacy_benchmark_v2.py --stage all|qi|tune|e2|lira|e3 [--quick]
"""
import argparse
import json
import math
import os
import time
import warnings
from collections import Counter

import numpy as np
import pandas as pd
from scipy import stats
from sklearn.metrics import roc_auc_score, roc_curve

warnings.filterwarnings('ignore')

DATA_DIR = 'data'
OUT_DIR = 'results'
DIABETES_ARFF = os.path.join(DATA_DIR, 'diabetes130_4541.arff')
DIABETES_URL = 'https://openml.org/data/v1/download/1798768/Diabetes130US.arff'
BRFSS_CSV = os.path.join(DATA_DIR, 'cdc_brfss2015_891.csv')

CFG = {
    'delta': 1e-5,
    'n_tune': 20000,
    'n_pool': 20000,
    'expected_lot': 200,
    'epochs': 20,
    'eps_grid': [10.0, 3.0, 1.0, 0.5, 0.2],
    'clip_sweep': [0.1, 0.5, 1.0, 2.0, 5.0],
    'n_seeds': 20,
    'n_shadows': 64,
    'n_lira_targets': 16,
    'weight_decay': 1e-4,
    'mlp_hidden': 64,
    'lr_grid': {'logreg': [0.03, 0.1, 0.3, 1.0, 3.0, 10.0, 30.0, 100.0], 'mlp': [0.01, 0.03, 0.1, 0.3, 1.0, 3.0, 10.0]},
    'clip_grid': [0.05, 0.1, 0.5, 1.0, 2.0],
    'e3_seeds': 10,
    'e3_eps': [10.0, 3.0, 1.0, 0.5],
    'flag_tau': 0.02,
}


# =============================================================================
# RDP accountant for the Poisson-subsampled Gaussian mechanism
# =============================================================================
def _logsumexp(v):
    m = np.max(v)
    return m + math.log(np.sum(np.exp(v - m)))


def rdp_sampled_gaussian(q, sigma, alpha):
    """Integer-order RDP of the sampled Gaussian mechanism (Mironov et al., 2019)."""
    k = np.arange(alpha + 1)
    log_binom = np.array([math.lgamma(alpha + 1) - math.lgamma(i + 1) - math.lgamma(alpha - i + 1) for i in k])
    terms = log_binom + (alpha - k) * math.log1p(-q) + k * math.log(q) + (k * k - k) / (2.0 * sigma * sigma)
    return _logsumexp(terms) / (alpha - 1)


def epsilon_from_rdp(q, sigma, steps, delta):
    """RDP-to-(eps, delta) conversion of Balle et al. (2020), minimised over integer orders."""
    best = float('inf')
    for a in range(2, 257):
        r = steps * rdp_sampled_gaussian(q, sigma, a)
        e = r + math.log((a - 1) / a) - (math.log(delta) + math.log(a)) / (a - 1)
        best = min(best, e)
    return best


def calibrate_sigma(target_eps, q, steps, delta):
    lo, hi = 0.3, 200.0
    for _ in range(60):
        mid = 0.5 * (lo + hi)
        if epsilon_from_rdp(q, mid, steps, delta) > target_eps:
            lo = mid
        else:
            hi = mid
    return hi


# =============================================================================
# Data: public-domain categorical encodings
# =============================================================================
def _load_arff(path):
    if not os.path.exists(path):
        import urllib.request
        os.makedirs(DATA_DIR, exist_ok=True)
        urllib.request.urlretrieve(DIABETES_URL, path)
    cols, rows, in_data = [], [], False
    with open(path, encoding='utf-8') as f:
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
                rows.append([p.strip("'") for p in line.split(',')])
    return pd.DataFrame(rows, columns=cols)


def icd9_chapter(code):
    if code in ('?', '') or code[0] in 'VE':
        return 8
    try:
        v = float(code)
    except ValueError:
        return 8
    if 390 <= v <= 459 or v == 785:
        return 0
    if 460 <= v <= 519 or v == 786:
        return 1
    if 520 <= v <= 579 or v == 787:
        return 2
    if 250 <= v < 251:
        return 3
    if 800 <= v <= 999:
        return 4
    if 710 <= v <= 739:
        return 5
    if 580 <= v <= 629 or v == 788:
        return 6
    if 140 <= v <= 239:
        return 7
    return 8


def _bin(series, edges):
    """Right-open public bins; edges are lower bounds of bins after the first."""
    return np.searchsorted(np.asarray(edges, dtype=float), series.astype(float).values, side='right')


def load_diabetes_unique_patients():
    df = _load_arff(DIABETES_ARFF)
    df['encounter_id'] = df['encounter_id'].astype(np.int64)
    df = df.sort_values('encounter_id').drop_duplicates('patient_nbr', keep='first')
    df = df[(df['race'] != '?') & (df['gender'].isin(['Male', 'Female']))].reset_index(drop=True)
    return df


DIAB_AGE = ['[0-10)', '[10-20)', '[20-30)', '[30-40)', '[40-50)', '[50-60)', '[60-70)', '[70-80)', '[80-90)', '[90-100)']
DIAB_ADM_TYPE = ['1', '2', '3', '5', '6']          # others -> last level
DIAB_DISCH = ['1', '2', '3', '6', '18', '22']        # others -> last level
DIAB_SRC = ['1', '2', '4', '6', '7', '17']           # others -> last level
DIAB_MED4 = ['No', 'Steady', 'Up', 'Down']
DIAB_HOSPICE_OR_DEATH = {'11', '13', '14', '19', '20', '21'}


def _code(series, levels):
    lut = {v: i for i, v in enumerate(levels)}
    return series.map(lambda v: lut.get(v, len(levels))).astype(int).values


def build_cohort_b():
    df = load_diabetes_unique_patients()
    df = df[~df['discharge_disposition_id'].isin(DIAB_HOSPICE_OR_DEATH)].reset_index(drop=True)
    t = pd.DataFrame({
        'age': _code(df['age'], DIAB_AGE),
        'gender': (df['gender'] == 'Female').astype(int).values,
        'race': (df['race'] != 'Caucasian').astype(int).values,
        'adm_type': _code(df['admission_type_id'], DIAB_ADM_TYPE),
        'discharge': _code(df['discharge_disposition_id'], DIAB_DISCH),
        'adm_source': _code(df['admission_source_id'], DIAB_SRC),
        'los': _bin(df['time_in_hospital'], [3, 5, 8]),
        'n_lab': _bin(df['num_lab_procedures'], [31, 46, 61]),
        'n_proc': _bin(df['num_procedures'], [1, 2, 3]),
        'n_med': _bin(df['num_medications'], [11, 16, 21, 31]),
        'n_out': _bin(df['number_outpatient'], [1, 2]),
        'n_emer': _bin(df['number_emergency'], [1]),
        'n_inp': _bin(df['number_inpatient'], [1, 2]),
        'n_diag': _bin(df['number_diagnoses'], [6, 9]),
        'diag1': df['diag_1'].map(icd9_chapter).values,
        'diag2': df['diag_2'].map(icd9_chapter).values,
        'diag3': df['diag_3'].map(icd9_chapter).values,
        'glu': _code(df['max_glu_serum'], ['None', 'Norm', '>200', '>300']),
        'a1c': _code(df['A1Cresult'], ['None', 'Norm', '>7', '>8']),
        'insulin': _code(df['insulin'], DIAB_MED4),
        'metformin': _code(df['metformin'], DIAB_MED4),
        'change': (df['change'] == 'Ch').astype(int).values,
        'diab_med': (df['diabetesMed'] == 'Yes').astype(int).values,
        'y': (df['readmitted'] == '<30').astype(int).values,
    })
    cards = {
        'age': 10, 'gender': 2, 'race': 2, 'adm_type': 6, 'discharge': 7, 'adm_source': 7,
        'los': 4, 'n_lab': 4, 'n_proc': 4, 'n_med': 5, 'n_out': 3, 'n_emer': 2, 'n_inp': 3,
        'n_diag': 3, 'diag1': 9, 'diag2': 9, 'diag3': 9, 'glu': 5, 'a1c': 5, 'insulin': 5,
        'metformin': 5, 'change': 2, 'diab_med': 2, 'y': 2,
    }
    groups = {
        'non_caucasian': lambda d: d['race'].values == 1,
        'age_70plus': lambda d: d['age'].values >= 7,
        'female': lambda d: d['gender'].values == 1,
    }
    return {
        'name': 'B_diabetes130', 'table': t, 'cards': cards, 'label': 'y',
        'features': [c for c in t.columns if c not in ('y', 'race')],
        'groups': groups, 'primary_group': 'non_caucasian', 'audit_focus': ['y', 'race', 'age', 'gender'],
    }


def build_cohort_c():
    df = pd.read_csv(BRFSS_CSV)
    t = pd.DataFrame({
        'high_bp': df['HighBP'].astype(int).values,
        'high_chol': df['HighChol'].astype(int).values,
        'chol_check': df['CholCheck'].astype(int).values,
        'bmi': _bin(df['BMI'], [18.5, 25, 30, 35, 40]),
        'smoker': df['Smoker'].astype(int).values,
        'stroke': df['Stroke'].astype(int).values,
        'heart': df['HeartDiseaseorAttack'].astype(int).values,
        'phys_act': df['PhysActivity'].astype(int).values,
        'fruits': df['Fruits'].astype(int).values,
        'veggies': df['Veggies'].astype(int).values,
        'alcohol': df['HvyAlcoholConsump'].astype(int).values,
        'any_hc': df['AnyHealthcare'].astype(int).values,
        'no_doc_cost': df['NoDocbcCost'].astype(int).values,
        'gen_hlth': df['GenHlth'].astype(int).values - 1,
        'ment_hlth': _bin(df['MentHlth'], [1, 6, 15, 30]),
        'phys_hlth': _bin(df['PhysHlth'], [1, 6, 15, 30]),
        'diff_walk': df['DiffWalk'].astype(int).values,
        'sex': df['Sex'].astype(int).values,
        'age': df['Age'].astype(int).values - 1,
        'education': df['Education'].astype(int).values - 1,
        'income': df['Income'].astype(int).values - 1,
        'y': df['Diabetes_binary'].astype(int).values,
    })
    cards = {c: 2 for c in t.columns}
    cards.update({'bmi': 6, 'gen_hlth': 5, 'ment_hlth': 5, 'phys_hlth': 5, 'age': 13, 'education': 6, 'income': 8})
    groups = {
        'female': lambda d: d['sex'].values == 0,
        'low_income': lambda d: d['income'].values <= 2,
        'age_65plus': lambda d: d['age'].values >= 9,
    }
    return {
        'name': 'C_brfss2015', 'table': t, 'cards': cards, 'label': 'y',
        'features': [c for c in t.columns if c != 'y'],
        'groups': groups, 'primary_group': 'low_income', 'audit_focus': ['y', 'sex', 'income', 'age'],
    }


def build_cohort_a(n_total, seed=42):
    """Stylised mechanism cohort: the minority carries a distinct, rarely seen signal."""
    rng = np.random.default_rng(seed)
    is_min = np.zeros(n_total, dtype=int)
    is_min[rng.choice(n_total, int(round(0.12 * n_total)), replace=False)] = 1
    w_sh = np.array([0.75, -0.68, 0.60, -0.55, 0.50, 0.45, -0.40, 0.36, 0.32, -0.30, 0.26, -0.24])
    w_mi = np.array([0.95, -0.88, 0.80, -0.74, 0.68, -0.62, 0.56, -0.50, 0.46, -0.42, 0.38, -0.34])
    x_sh = rng.normal(0, 1, (n_total, 12))
    x_mi = np.where(is_min[:, None] == 1, rng.normal(0, 1, (n_total, 12)), rng.normal(0, 0.15, (n_total, 12)))
    age = np.clip(rng.normal(np.where(is_min == 1, 49, 58), 15), 18, 89)
    sex = rng.integers(0, 2, n_total)
    x_aux = rng.normal(0, 0.7, (n_total, 40))
    logit = np.where(is_min == 1, 0.25 * x_sh @ w_sh + 0.85 * x_mi @ w_mi, 0.95 * x_sh @ w_sh) + 0.02 * (age - 55) - 0.1
    y = (rng.random(n_total) < 1 / (1 + np.exp(-(logit + rng.normal(0, 0.45, n_total))))).astype(int)
    X = np.hstack([x_sh, x_mi, ((age - 55) / 15)[:, None], (sex - 0.5)[:, None], x_aux])
    X = X / math.sqrt(X.shape[1])
    t = pd.DataFrame({'minority': is_min, 'y': y})
    return {
        'name': 'A_stylised', 'table': t, 'X': X.astype(np.float64), 'label': 'y',
        'groups': {'minority': lambda d: d['minority'].values == 1}, 'primary_group': 'minority',
    }


def encode(cohort, table):
    if 'X' in cohort:
        return cohort['X'][table.index.values]
    blocks = []
    for c in cohort['features']:
        k = cohort['cards'][c]
        oh = np.zeros((len(table), k))
        oh[np.arange(len(table)), np.clip(table[c].values.astype(int), 0, k - 1)] = 1.0
        blocks.append(oh)
    X = np.hstack(blocks)
    return X / math.sqrt(len(cohort['features']))


def split_tune_pool(cohort, n_tune, n_pool, seed=0):
    t = cohort['table']
    idx = np.random.default_rng(seed).permutation(len(t))
    return t.iloc[idx[:n_tune]], t.iloc[idx[n_tune:n_tune + n_pool]]


def stratified_half(table, cohort, seed):
    rng = np.random.default_rng(seed)
    g = cohort['groups'][cohort['primary_group']](table).astype(int)
    strata = g * 2 + table[cohort['label']].values
    tr = np.zeros(len(table), dtype=bool)
    for s in np.unique(strata):
        ids = np.where(strata == s)[0]
        rng.shuffle(ids)
        tr[ids[: len(ids) // 2]] = True
    return tr


# =============================================================================
# Models with exact per-sample clipping (logistic regression, one-hidden-layer MLP)
# =============================================================================
def _sigmoid(z):
    return 1.0 / (1.0 + np.exp(-np.clip(z, -35, 35)))


def init_params(kind, d, rng, hidden):
    if kind == 'logreg':
        return {'w': np.zeros(d), 'b': np.zeros(1)}
    return {
        'W1': rng.normal(0, math.sqrt(2.0 / d), (d, hidden)), 'b1': np.zeros(hidden),
        'w2': rng.normal(0, math.sqrt(1.0 / hidden), hidden), 'b2': np.zeros(1),
    }


def logits(kind, p, X):
    if kind == 'logreg':
        return X @ p['w'] + p['b'][0]
    return np.maximum(X @ p['W1'] + p['b1'], 0.0) @ p['w2'] + p['b2'][0]


def clipped_grad_sum(kind, p, X, y, clip):
    """Sum over the lot of per-sample gradients clipped to L2 norm `clip` (None = no clipping)."""
    if kind == 'logreg':
        dz = _sigmoid(X @ p['w'] + p['b'][0]) - y
        norms = np.abs(dz) * np.sqrt(np.sum(X * X, 1) + 1.0)
        s = np.ones_like(dz) if clip is None else np.minimum(1.0, clip / np.maximum(norms, 1e-12))
        sd = s * dz
        return {'w': X.T @ sd, 'b': np.array([sd.sum()])}
    A = X @ p['W1'] + p['b1']
    H = np.maximum(A, 0.0)
    dz = _sigmoid(H @ p['w2'] + p['b2'][0]) - y
    dH = dz[:, None] * p['w2'][None, :] * (A > 0)
    norms = np.sqrt(dz ** 2 * (np.sum(H * H, 1) + 1.0) + np.sum(dH * dH, 1) * (np.sum(X * X, 1) + 1.0))
    s = np.ones_like(dz) if clip is None else np.minimum(1.0, clip / np.maximum(norms, 1e-12))
    sdz = s * dz
    sdH = s[:, None] * dH
    return {'w2': H.T @ sdz, 'b2': np.array([sdz.sum()]), 'W1': X.T @ sdH, 'b1': sdH.sum(0)}


def train(kind, X, y, lr, clip, sigma, steps, lot, seed, wd, hidden):
    """Poisson-subsampled (DP-)SGD; noise std sigma*clip is added on every step, empty lots included."""
    rng = np.random.default_rng(seed)
    n, d = X.shape
    q = lot / n
    p = init_params(kind, d, rng, hidden)
    for _ in range(steps):
        idx = np.nonzero(rng.random(n) < q)[0]
        if len(idx):
            g = clipped_grad_sum(kind, p, X[idx], y[idx], clip)
        else:
            g = {k: np.zeros_like(v) for k, v in p.items()}
        for k in p:
            gk = g[k]
            if sigma > 0:
                gk = gk + rng.normal(0.0, sigma * clip, gk.shape)
            p[k] = p[k] - lr * (gk / lot + wd * p[k])
    return p


# =============================================================================
# Metrics
# =============================================================================
def auroc(y, s):
    if len(np.unique(y)) < 2:
        return float('nan')
    return float(roc_auc_score(y, s))


def tpr_at_fpr(y, s, fpr_target):
    fpr, tpr, _ = roc_curve(y, s)
    ok = fpr <= fpr_target
    return float(tpr[ok].max()) if ok.any() else 0.0


def subgroup_metrics(cohort, table, scores):
    y = table[cohort['label']].values
    thr = np.quantile(scores, 1.0 - y.mean())
    yhat = scores >= thr
    out = {'auroc': auroc(y, scores)}
    for gname, gfn in cohort['groups'].items():
        g = gfn(table)
        a_g, a_r = auroc(y[g], scores[g]), auroc(y[~g], scores[~g])
        tpr_g = yhat[g & (y == 1)].mean() if (g & (y == 1)).any() else float('nan')
        tpr_r = yhat[~g & (y == 1)].mean() if (~g & (y == 1)).any() else float('nan')
        out[gname] = {'auroc_group': a_g, 'auroc_rest': a_r, 'gap': a_r - a_g, 'eod': float(tpr_r - tpr_g)}
    return out


def mean_ci(v):
    v = np.asarray(v, dtype=float)
    v = v[~np.isnan(v)]
    m = float(v.mean())
    h = float(stats.t.ppf(0.975, len(v) - 1) * v.std(ddof=1) / math.sqrt(len(v))) if len(v) > 1 else 0.0
    return {'mean': m, 'sd': float(v.std(ddof=1)) if len(v) > 1 else 0.0, 'ci95': [m - h, m + h]}


def paired_test(a, b, n_boot=10000, seed=0):
    """Paired comparison b - a: mean difference, bootstrap 95% CI and Wilcoxon signed-rank p-value."""
    d = np.asarray(b, dtype=float) - np.asarray(a, dtype=float)
    d = d[~np.isnan(d)]
    rng = np.random.default_rng(seed)
    boots = rng.choice(d, (n_boot, len(d)), replace=True).mean(1)
    p = float(stats.wilcoxon(d).pvalue) if np.any(d != 0) else 1.0
    return {'mean_diff': float(d.mean()), 'ci95': [float(np.quantile(boots, 0.025)), float(np.quantile(boots, 0.975))], 'p_wilcoxon': p}


def holm(pvals):
    order = np.argsort(pvals)
    m = len(pvals)
    adj = np.empty(m)
    running = 0.0
    for rank, i in enumerate(order):
        running = max(running, (m - rank) * pvals[i])
        adj[i] = min(1.0, running)
    return adj.tolist()


# =============================================================================
# Shared configuration helpers
# =============================================================================
def steps_and_q(n_train):
    lot = CFG['expected_lot']
    return int(CFG['epochs'] * n_train / lot), lot / n_train


def regimes(sigmas):
    r = [{'name': 'nondp', 'clip': None, 'sigma': 0.0, 'eps': None}]
    for c in CFG['clip_sweep']:
        r.append({'name': f'clip_{c:g}', 'clip': c, 'sigma': 0.0, 'eps': None})
    for e in CFG['eps_grid']:
        r.append({'name': f'dp_{e:g}', 'clip': None, 'sigma': sigmas[e], 'eps': e})
    return r


def load_cohorts(quick=False):
    n_total = CFG['n_tune'] + CFG['n_pool']
    cohorts = [build_cohort_a(n_total), build_cohort_b(), build_cohort_c()]
    return cohorts


def save(name, obj):
    os.makedirs(OUT_DIR, exist_ok=True)
    with open(os.path.join(OUT_DIR, name), 'w', encoding='utf-8') as f:
        json.dump(obj, f, indent=2, default=float)


def load(name):
    path = os.path.join(OUT_DIR, name)
    if not os.path.exists(path):
        return None
    with open(path, encoding='utf-8') as f:
        return json.load(f)


# =============================================================================
# E1: quasi-identifier uniqueness
# =============================================================================
def qi_stats(df, cols):
    keys = list(map(tuple, df[cols].astype(str).values))
    c = Counter(keys)
    n = len(keys)
    return {
        'uniqueness_pct': 100.0 * sum(1 for v in c.values() if v == 1) / n,
        'mean_prosecutor_risk': len(c) / n,
        'k5_suppression_pct': 100.0 * sum(v for v in c.values() if v < 5) / n,
    }, c, keys


def run_qi():
    out = {}
    diab = load_diabetes_unique_patients()
    b_sets = [
        ('age', 'gender'), ('age', 'gender', 'race'), ('age', 'gender', 'race', 'admission_type_id'),
        ('age', 'gender', 'race', 'admission_type_id', 'diag_1'),
        ('age', 'gender', 'race', 'admission_type_id', 'diag_1', 'diag_2'),
        ('age', 'gender', 'race', 'admission_type_id', 'diag_1', 'diag_2', 'diag_3'),
    ]
    brfss = pd.read_csv(BRFSS_CSV)
    c_sets = [
        ('Age', 'Sex'), ('Age', 'Sex', 'Income'), ('Age', 'Sex', 'Income', 'Education'),
        ('Age', 'Sex', 'Income', 'Education', 'BMI'), ('Age', 'Sex', 'Income', 'Education', 'BMI', 'GenHlth'),
        ('Age', 'Sex', 'Income', 'Education', 'BMI', 'GenHlth', 'PhysHlth'),
        ('Age', 'Sex', 'Income', 'Education', 'BMI', 'GenHlth', 'PhysHlth', 'MentHlth'),
    ]
    for name, df, sets in (('B_diabetes130', diab, b_sets), ('C_brfss2015', brfss, c_sets)):
        rows = []
        for cols in sets:
            st, _, _ = qi_stats(df, list(cols))
            rows.append({'m': len(cols), 'qis': list(cols), **st})
        full_cols = list(sets[-2])
        _, c_full, keys_full = qi_stats(df, full_cols)
        frac_rows = []
        rng = np.random.default_rng(7)
        for f in (0.01, 0.05, 0.10, 0.25, 0.50, 1.0):
            sel = rng.choice(len(df), int(f * len(df)), replace=False) if f < 1 else np.arange(len(df))
            ks = [keys_full[i] for i in sel]
            cs = Counter(ks)
            uniq = [k for k in ks if cs[k] == 1]
            pop_unique = sum(1 for k in uniq if c_full[k] == 1)
            frac_rows.append({
                'fraction': f, 'n': len(ks),
                'sample_uniqueness_pct': 100.0 * len(uniq) / len(ks),
                'sample_uniques_also_population_unique_pct': 100.0 * pop_unique / max(1, len(uniq)),
            })
        out[name] = {'n_records': len(df), 'by_m': rows, 'sampling_fraction_qis': full_cols, 'by_fraction': frac_rows}
    save('e1_qi.json', out)
    return out


# =============================================================================
# Hyperparameter selection on the disjoint public-proxy split
# =============================================================================
def run_tune(cohorts, quick=False):
    res = {}
    for co in cohorts:
        tune_t, _ = split_tune_pool(co, CFG['n_tune'], CFG['n_pool'])
        tr = stratified_half(tune_t, co, seed=999)
        Xa, ya = encode(co, tune_t), tune_t[co['label']].values
        Xtr, ytr, Xva, yva = Xa[tr], ya[tr], Xa[~tr], ya[~tr]
        steps, q = steps_and_q(len(ytr))
        sig = {e: calibrate_sigma(e, q, steps, CFG['delta']) for e in CFG['eps_grid']}
        res[co['name']] = {'sigma': {str(k): v for k, v in sig.items()}, 'steps': steps, 'q': q}
        for kind in ('logreg', 'mlp'):
            sel = {}
            for rg in regimes(sig):
                clips = [rg['clip']] if rg['eps'] is None else CFG['clip_grid']
                best = (-1, None, None)
                for c in clips:
                    for lr in CFG['lr_grid'][kind]:
                        p = train(kind, Xtr, ytr, lr, c, rg['sigma'], steps, CFG['expected_lot'], 11, CFG['weight_decay'], CFG['mlp_hidden'])
                        a = auroc(yva, logits(kind, p, Xva))
                        if not np.isnan(a) and a > best[0]:
                            best = (a, lr, c)
                sel[rg['name']] = {'val_auroc': best[0], 'lr': best[1], 'clip': best[2]}
            sel['clip_matched'] = {'clip': sel['dp_1']['clip']}
            best = (-1, None)
            for lr in CFG['lr_grid'][kind]:
                p = train(kind, Xtr, ytr, lr, sel['dp_1']['clip'], 0.0, steps, CFG['expected_lot'], 11, CFG['weight_decay'], CFG['mlp_hidden'])
                a = auroc(yva, logits(kind, p, Xva))
                if a > best[0]:
                    best = (a, lr)
            sel['clip_matched'].update({'val_auroc': best[0], 'lr': best[1]})
            res[co['name']][kind] = sel
            print(co['name'], kind, {k: (round(v['val_auroc'], 3), v['lr'], v['clip']) for k, v in sel.items()}, flush=True)
    save('tuning.json', res)
    return res


def experimental_accounting(n_train):
    """(steps, q, sigma per eps) recomputed for the experimental training size."""
    steps, q = steps_and_q(n_train)
    return steps, q, {e: calibrate_sigma(e, q, steps, CFG['delta']) for e in CFG['eps_grid']}


def regime_list(tune_co, kind, sig):
    out = []
    for name, s in tune_co[kind].items():
        eps = float(name.split('_')[1]) if name.startswith('dp_') else None
        out.append({'name': name, 'lr': s['lr'], 'clip': s['clip'], 'sigma': sig[eps] if eps else 0.0, 'eps': eps})
    return out


# =============================================================================
# E2: utility and subgroup fairness over resamples
# =============================================================================
def run_e2(cohorts, tuning):
    out = {}
    for co in cohorts:
        _, pool = split_tune_pool(co, CFG['n_tune'], CFG['n_pool'])
        X, y = encode(co, pool), pool[co['label']].values
        tco = tuning[co['name']]
        steps, q, sig = experimental_accounting(len(pool) // 2)
        out[co['name']] = {'n_pool': len(pool), 'prevalence': float(y.mean()),
                           'group_fraction': {g: float(f(pool).mean()) for g, f in co['groups'].items()},
                           'sigma': {str(k): v for k, v in sig.items()}, 'steps': steps, 'q': q,
                           'eps_check': {str(e): epsilon_from_rdp(q, s_, steps, CFG['delta']) for e, s_ in sig.items()}}
        for kind in ('logreg', 'mlp'):
            per = {}
            for rg in regime_list(tco, kind, sig):
                rows = []
                for s in range(CFG['n_seeds']):
                    tr = stratified_half(pool, co, seed=1000 + s)
                    p = train(kind, X[tr], y[tr], rg['lr'], rg['clip'], rg['sigma'], steps, CFG['expected_lot'], 5000 + s, CFG['weight_decay'], CFG['mlp_hidden'])
                    rows.append(subgroup_metrics(co, pool[~tr], logits(kind, p, X[~tr])))
                per[rg['name']] = rows
                g = co['primary_group']
                print(f"{co['name']:14s} {kind:6s} {rg['name']:12s} AUROC={np.mean([r['auroc'] for r in rows]):.3f} "
                      f"gap[{g}]={np.mean([r[g]['gap'] for r in rows]):+.3f}", flush=True)
            summary = {}
            for name, rows in per.items():
                summary[name] = {'auroc': mean_ci([r['auroc'] for r in rows])}
                for g in co['groups']:
                    summary[name][g] = {k: mean_ci([r[g][k] for r in rows]) for k in ('auroc_group', 'auroc_rest', 'gap', 'eod')}
            tests, pv = [], []
            for g in co['groups']:
                gap = {n: [r[g]['gap'] for r in rows] for n, rows in per.items()}
                for a, b in (('nondp', 'clip_matched'), ('clip_matched', 'dp_1'), ('clip_matched', 'dp_0.5'), ('nondp', 'dp_1')):
                    t = paired_test(gap[a], gap[b])
                    t.update({'group': g, 'contrast': f'{b} - {a}'})
                    tests.append(t)
                    pv.append(t['p_wilcoxon'])
            for t, adj in zip(tests, holm(np.array(pv))):
                t['p_holm'] = adj
            out[co['name']][kind] = {'summary': summary, 'paired_tests_gap': tests}
            save('e2_utility_fairness.json', out)
    return out


# =============================================================================
# E2b: online LiRA (Carlini et al., 2022) with leave-one-out targets
# =============================================================================
def run_lira(cohorts, tuning):
    out = load('e2b_lira.json') or {}
    names = ['nondp', 'clip_matched'] + [f'dp_{e:g}' for e in CFG['eps_grid']]
    M = CFG['n_shadows'] + 1
    for co in cohorts:
        _, pool = split_tune_pool(co, CFG['n_tune'], CFG['n_pool'])
        X, y = encode(co, pool), pool[co['label']].values
        n = len(y)
        tco = tuning[co['name']]
        steps, _, sig = experimental_accounting(n // 2)
        out.setdefault(co['name'], {})
        for kind in ('logreg', 'mlp'):
            if kind in out[co['name']] and all(n in out[co['name']][kind] for n in names):
                print(f"LiRA skip complete {co['name']} {kind}", flush=True)
                continue
            regs = {r['name']: r for r in regime_list(tco, kind, sig)}
            res_k = dict(out[co['name']].get(kind, {}))
            for name in names:
                if name in res_k:
                    print(f"LiRA skip {co['name']:14s} {kind:6s} {name}", flush=True)
                    continue
                rg = regs[name]
                rng = np.random.default_rng(77)
                member = np.zeros((M, n), dtype=bool)
                conf = np.zeros((M, n))
                t0 = time.time()
                for m in range(M):
                    member[m, rng.permutation(n)[: n // 2]] = True
                    p = train(kind, X[member[m]], y[member[m]], rg['lr'], rg['clip'], rg['sigma'], steps, CFG['expected_lot'], 20000 + m, CFG['weight_decay'], CFG['mlp_hidden'])
                    z = logits(kind, p, X)
                    conf[m] = np.clip(np.where(y == 1, z, -z), -30, 30)
                aucs, t1, t01, loss_aucs = [], [], [], []
                for t in range(CFG['n_lira_targets']):
                    sh = np.arange(M) != t
                    ins, outs = member[sh], ~member[sh]
                    c = conf[sh]
                    mu_in = (c * ins).sum(0) / np.maximum(ins.sum(0), 1)
                    mu_out = (c * outs).sum(0) / np.maximum(outs.sum(0), 1)
                    var_in = ((c - mu_in) ** 2 * ins).sum(0) / np.maximum(ins.sum(0) - 1, 1)
                    var_out = ((c - mu_out) ** 2 * outs).sum(0) / np.maximum(outs.sum(0) - 1, 1)
                    var_in = np.maximum(var_in, 1e-4)
                    var_out = np.maximum(var_out, 1e-4)
                    s = conf[t]
                    score = stats.norm.logpdf(s, mu_in, np.sqrt(var_in)) - stats.norm.logpdf(s, mu_out, np.sqrt(var_out))
                    lab = member[t].astype(int)
                    aucs.append(auroc(lab, score))
                    t1.append(tpr_at_fpr(lab, score, 0.01))
                    t01.append(tpr_at_fpr(lab, score, 0.001))
                    loss_aucs.append(auroc(lab, s))
                res_k[name] = {'lira_auroc': mean_ci(aucs), 'tpr_at_1pct_fpr': mean_ci(t1), 'tpr_at_0.1pct_fpr': mean_ci(t01),
                               'loss_threshold_auroc': mean_ci(loss_aucs)}
                print(f"LiRA {co['name']:14s} {kind:6s} {name:12s} AUROC={np.mean(aucs):.3f} TPR@1%={np.mean(t1):.4f} "
                      f"TPR@0.1%={np.mean(t01):.4f} ({time.time() - t0:.0f}s)", flush=True)
            out[co['name']][kind] = res_k
            save('e2b_lira.json', out)
    return out


# =============================================================================
# E3: Art. 4a(1)(a) synthetic-data bias audit
# =============================================================================
def _public_domain_frame(cards, cols):
    kmax = max(cards[c] for c in cols)
    return pd.DataFrame({c: [i % cards[c] for i in range(kmax)] for c in cols})


def synthesize(gen, eps, audit, cards, seed, focus=()):
    cols = list(audit.columns)
    n = len(audit)
    if gen == 'bootstrap':
        return audit.sample(n, replace=True, random_state=seed).reset_index(drop=True)
    from snsynth.transform.table import TableTransformer
    np.random.seed(seed)
    import random as _r
    _r.seed(seed)
    try:
        import torch
        torch.manual_seed(seed)
    except Exception:
        pass
    dom = _public_domain_frame(cards, cols)
    if gen == 'mst':
        from snsynth.mst.mst import MSTSynthesizer
        tt = TableTransformer.create(dom, style='cube', categorical_columns=cols, nullable=False)
        tt.fit(dom)
        synth = MSTSynthesizer(epsilon=eps, delta=CFG['delta'])
        synth.fit(audit, transformer=tt, categorical_columns=cols)
        sample = synth.sample(n)
    elif gen == 'aim':
        # AIM with an audit-targeted workload: all 2-way marginals that involve the label or a
        # group attribute; 2*d rounds instead of the default 16*d to bound runtime.
        import itertools
        from mbi import Dataset, Domain
        from snsynth.aim import aim as aim_mod
        tt = TableTransformer.create(dom, style='cube', categorical_columns=cols, nullable=False)
        tt.fit(dom)
        names = ['col' + str(i) for i in range(len(cols))]
        focus_idx = {names[cols.index(c)] for c in focus}
        synth = aim_mod.AIMSynthesizer(epsilon=eps, delta=CFG['delta'], max_model_size=20, rounds=2 * len(cols))
        synth._transformer = tt
        synth.original_column_names = cols
        synth.num_rows = n
        synth.rho = aim_mod.cdp_rho(eps, CFG['delta'])
        data = Dataset(pd.DataFrame(tt.transform(audit), columns=names), domain=Domain(names, tt.cardinality))
        workload = [cl for cl in itertools.combinations(names, 2) if focus_idx & set(cl)]
        synth.AIM(data, workload)
        sample = synth.sample(n)
    elif gen == 'dpctgan':
        from snsynth.pytorch.nn import DPCTGAN
        from snsynth.pytorch import PytorchDPSynthesizer
        tt = TableTransformer.create(dom, style='gan', categorical_columns=cols, nullable=False)
        tt.fit(dom)
        synth = PytorchDPSynthesizer(eps, DPCTGAN(epochs=30, batch_size=500, delta=CFG['delta'], disabled_dp=False, verbose=False))
        synth.fit(audit, transformer=tt, categorical_columns=cols)
        sample = synth.sample(n)
    else:
        raise ValueError(gen)
    df = pd.DataFrame(sample, columns=cols)
    for c in cols:
        df[c] = pd.to_numeric(df[c], errors='coerce').fillna(0).astype(int).clip(0, cards[c] - 1)
    return df


def run_e3(cohorts, tuning, gens, seeds=None, tag='all'):
    path = f'e3_art4a_raw_{tag}.json'
    out = load(path) or {}
    seeds = list(range(CFG['e3_seeds'])) if seeds is None else seeds
    for co in cohorts:
        if 'X' in co:
            continue
        _, pool = split_tune_pool(co, CFG['n_tune'], CFG['n_pool'])
        pool = pool.reset_index(drop=True)
        X, y = encode(co, pool), pool[co['label']].values
        tco = tuning[co['name']]
        cols = list(co['table'].columns)
        steps, _, sig = experimental_accounting(len(pool) // 2)
        records = list(out.get(co['name'], []))
        done = {(r['seed'], r['generator'], float(r['eps'])) for r in records}
        for s in seeds:
            tr = stratified_half(pool, co, seed=1000 + s)
            audit = pool[~tr][cols].reset_index(drop=True)
            models = {}
            for kind in ('logreg', 'mlp'):
                rg = {r['name']: r for r in regime_list(tco, kind, sig)}['nondp']
                models[kind] = train(kind, X[tr], y[tr], rg['lr'], None, 0.0, steps, CFG['expected_lot'], 5000 + s, CFG['weight_decay'], CFG['mlp_hidden'])
            real = {k: subgroup_metrics(co, audit, logits(k, p, encode(co, audit))) for k, p in models.items()}
            for gen, eps_list in gens.items():
                for eps in eps_list:
                    if (s, gen, float(eps)) in done:
                        print(f"E3 skip {co['name']} seed={s} {gen}:{eps}", flush=True)
                        continue
                    t0 = time.time()
                    try:
                        syn = synthesize(gen, eps, audit, co['cards'], seed=31 * s + 7, focus=co['audit_focus'])
                    except Exception as ex:
                        print('  synth failure', gen, eps, repr(ex)[:200], flush=True)
                        continue
                    for kind, p in models.items():
                        sm = subgroup_metrics(co, syn, logits(kind, p, encode(co, syn)))
                        for g in co['groups']:
                            records.append({
                                'seed': s, 'generator': gen, 'eps': eps, 'model': kind, 'group': g,
                                'gap_real': real[kind][g]['gap'], 'gap_syn': sm[g]['gap'],
                                'auroc_real': real[kind]['auroc'], 'auroc_syn': sm['auroc'],
                                'eod_real': real[kind][g]['eod'], 'eod_syn': sm[g]['eod'],
                            })
                    done.add((s, gen, float(eps)))
                    print(f"E3 {co['name']} seed={s} {gen}:{eps} ({time.time() - t0:.0f}s)", flush=True)
            out[co['name']] = records
            save(path, out)
    summ = {}
    for cname, recs in out.items():
        df = pd.DataFrame(recs)
        df['abs_err'] = (df['gap_syn'] - df['gap_real']).abs()
        df['flag_real'] = df['gap_real'] > CFG['flag_tau']
        df['flag_syn'] = df['gap_syn'] > CFG['flag_tau']
        rows = []
        for (gen, eps), d in df.groupby(['generator', 'eps']):
            big = d[d['gap_real'].abs() >= CFG['flag_tau']]
            rows.append({
                'generator': gen, 'eps': eps,
                'abs_err': mean_ci(d['abs_err']),
                'flag_agreement_pct': 100.0 * float((d['flag_real'] == d['flag_syn']).mean()),
                'sign_agreement_pct_nontrivial': 100.0 * float((np.sign(big['gap_real']) == np.sign(big['gap_syn'])).mean()) if len(big) else float('nan'),
                'spearman_gap': float(stats.spearmanr(d['gap_real'], d['gap_syn']).correlation),
                'n': int(len(d)),
            })
        gaps = df[df['generator'] == df['generator'].iloc[0]].groupby(['model', 'group'])['gap_real'].agg(['mean', 'std']).reset_index()
        summ[cname] = {'by_generator': rows, 'real_gaps': gaps.to_dict(orient='records')}
    save('e3_art4a_summary.json', summ)
    return summ


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--stage', default='all')
    ap.add_argument('--cohorts', default='A,B,C')
    ap.add_argument('--gens', default='bootstrap,mst,aim,dpctgan')
    ap.add_argument('--e3-seeds', default=None, help='e.g. 0-4')
    ap.add_argument('--tag', default='all')
    args = ap.parse_args()
    t0 = time.time()
    if args.stage in ('qi', 'all'):
        run_qi()
    if args.stage == 'qi':
        return
    wanted = set(args.cohorts.split(','))
    cohorts = [c for c in load_cohorts() if c['name'][0] in wanted]
    if args.stage in ('tune', 'all'):
        run_tune(cohorts)
    tuning = load('tuning.json')
    if args.stage in ('e2', 'all'):
        run_e2(cohorts, tuning)
    if args.stage in ('lira', 'all'):
        run_lira(cohorts, tuning)
    if args.stage in ('e3', 'all'):
        gens = {}
        for g in args.gens.split(','):
            gens[g] = {'bootstrap': [0.0], 'mst': CFG['e3_eps'], 'aim': CFG['e3_eps'][:3], 'dpctgan': [10.0, 1.0]}[g]
        sd = None
        if args.e3_seeds:
            a, b = map(int, args.e3_seeds.split('-'))
            sd = list(range(a, b + 1))
        run_e3(cohorts, tuning, gens, seeds=sd, tag=args.tag)
    print(f'done in {time.time() - t0:.0f}s')


if __name__ == '__main__':
    main()
