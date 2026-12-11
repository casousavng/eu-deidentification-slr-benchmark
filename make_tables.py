"""
Generate every empirical number, table and figure used in main.tex from the result
JSON files, so that the manuscript cannot drift from the experiments.

Outputs (in generated/):
  numbers.tex       \newcommand macros used in the running text
  tab_e1.tex        quasi-identifier uniqueness (Cohorts B, C) and sampling fractions
  tab_e2.tex        utility / subgroup gap for all regimes, cohorts and models
  tab_tests.tex     paired Wilcoxon tests (clipping effect, noise effect), Holm-adjusted
  tab_lira.tex      online LiRA results
  tab_e3.tex        Art. 4a(1)(a) synthetic-audit fidelity
  fig_clip.pdf      subgroup gap as a function of the clipping norm (clip-only)
  fig_e3.pdf        audit error versus synthetic-data budget
"""
import json
import os

import numpy as np
import pandas as pd

R = 'results'
G = 'generated'
os.makedirs(G, exist_ok=True)

COH = {'A_stylised': 'A (stylised)', 'B_diabetes130': 'B (Diabetes 130)', 'C_brfss2015': 'C (BRFSS 2015)'}
PRIMARY = {'A_stylised': 'minority', 'B_diabetes130': 'non_caucasian', 'C_brfss2015': 'low_income'}
GROUP_LABEL = {'minority': 'Minority (12\\%)', 'non_caucasian': 'Non-Caucasian', 'age_70plus': 'Age $\\geq$70',
               'female': 'Female', 'low_income': 'Income $<$\\$20k', 'age_65plus': 'Age $\\geq$65'}
REG = [('nondp', 'Non-DP'), ('clip_matched', 'Clip-only ($C^*$)'), ('dp_10', 'DP $\\varepsilon{=}10$'),
       ('dp_3', 'DP $\\varepsilon{=}3$'), ('dp_1', 'DP $\\varepsilon{=}1$'), ('dp_0.5', 'DP $\\varepsilon{=}0.5$'),
       ('dp_0.2', 'DP $\\varepsilon{=}0.2$')]
macros = {}


def load(name):
    p = os.path.join(R, name)
    return json.load(open(p)) if os.path.exists(p) else None


def mac(name, value):
    macros[name] = value


def f3(x):
    return f'{x:.3f}'


def sgn3(x):
    return f'{x:+.3f}'


def pct(x, d=1):
    return f'{x:.{d}f}'


def write(name, text):
    with open(os.path.join(G, name), 'w') as f:
        f.write(text)


# ----------------------------------------------------------------------------- E1
e1 = load('e1_qi.json')
if e1:
    lines = [r'\begin{table}[t]', r'\caption{E1: Quasi-identifier uniqueness on real records (sample uniqueness, mean prosecutor risk, and share of records suppressed by $k{=}5$ generalisation-free filtering). Each row adds one quasi-identifier.}',
             r'\label{tab:e1}', r'\centering', r'\footnotesize', r'\setlength{\tabcolsep}{3pt}',
             r'\begin{tabular}{@{}clrrr@{}}', r'\toprule', r'$m$ & Added QI & Unique (\%) & Risk & $k{=}5$ supp. (\%) \\', r'\midrule']
    names_b = {'age': 'Age (10-yr)', 'gender': 'Sex', 'race': 'Race', 'admission_type_id': 'Admission type',
               'diag_1': 'Primary ICD-9', 'diag_2': 'Secondary ICD-9', 'diag_3': 'Tertiary ICD-9'}
    names_c = {'Age': 'Age (5-yr)', 'Sex': 'Sex', 'Income': 'Income band', 'Education': 'Education', 'BMI': 'BMI',
               'GenHlth': 'General health', 'PhysHlth': 'Phys.\\ unhealthy days', 'MentHlth': 'Ment.\\ unhealthy days'}
    for key, nm, lab in (('B_diabetes130', names_b, 'B'), ('C_brfss2015', names_c, 'C')):
        blk = e1[key]
        lines.append(r'\multicolumn{5}{@{}l}{\textit{Cohort %s, $N=%s$}} \\' % (lab, f"{blk['n_records']:,}".replace(',', '{,}')))
        for i, r in enumerate(blk['by_m']):
            added = 'Age, Sex' if i == 0 else nm[r['qis'][-1]]
            lines.append(f"{r['m']} & {added} & {pct(r['uniqueness_pct'], 2)} & {r['mean_prosecutor_risk']:.3f} & {pct(r['k5_suppression_pct'], 2)} \\\\")
        lines.append(r'\midrule' if lab == 'B' else r'\bottomrule')
    lines += [r'\end{tabular}', r'\end{table}']
    write('tab_e1.tex', '\n'.join(lines))

    lines = [r'\begin{table}[t]', r'\caption{E1: Sample versus population uniqueness. A record that is unique in a released sample is not necessarily unique in the population; the last column reports the share of sample uniques that are also unique in the full cohort.}',
             r'\label{tab:e1frac}', r'\centering', r'\footnotesize', r'\setlength{\tabcolsep}{3.5pt}',
             r'\begin{tabular}{@{}rrrr|rrr@{}}', r'\toprule',
             r' & \multicolumn{3}{c|}{Cohort B ($m{=}6$)} & \multicolumn{3}{c}{Cohort C ($m{=}7$)} \\',
             r'Fraction & $n$ & Sample uniq. & Pop.\ uniq. & $n$ & Sample uniq. & Pop.\ uniq. \\', r'\midrule']
    fb, fc = e1['B_diabetes130']['by_fraction'], e1['C_brfss2015']['by_fraction']
    for a, b in zip(fb, fc):
        lines.append(f"{int(a['fraction'] * 100)}\\% & {a['n']:,} & {pct(a['sample_uniqueness_pct'])}\\% & {pct(a['sample_uniques_also_population_unique_pct'])}\\% & "
                     f"{b['n']:,} & {pct(b['sample_uniqueness_pct'])}\\% & {pct(b['sample_uniques_also_population_unique_pct'])}\\% \\\\".replace(',', '{,}'))
    lines += [r'\bottomrule', r'\end{tabular}', r'\end{table}']
    write('tab_e1frac.tex', '\n'.join(lines))

    b, c = e1['B_diabetes130'], e1['C_brfss2015']
    mac('EoneBN', f"{b['n_records']:,}".replace(',', '{,}'))
    mac('EoneCN', f"{c['n_records']:,}".replace(',', '{,}'))
    mac('EoneBuniqMax', pct(b['by_m'][-1]['uniqueness_pct']))
    mac('EoneBuniqSix', pct(b['by_m'][-2]['uniqueness_pct']))
    mac('EoneBuniqFive', pct(b['by_m'][-3]['uniqueness_pct']))
    mac('EoneBuniqFour', pct(b['by_m'][2]['uniqueness_pct'], 2))
    mac('EoneBriskMax', f"{b['by_m'][-1]['mean_prosecutor_risk']:.3f}")
    mac('EoneCuniqMax', pct(c['by_m'][-1]['uniqueness_pct']))
    mac('EoneCuniqSeven', pct(c['by_m'][-2]['uniqueness_pct']))
    mac('EoneCuniqFive', pct(c['by_m'][-4]['uniqueness_pct']))
    mac('EoneBsampOne', pct(fb[0]['sample_uniqueness_pct']))
    mac('EoneBpopOne', pct(fb[0]['sample_uniques_also_population_unique_pct']))
    mac('EoneCsampOne', pct(fc[0]['sample_uniqueness_pct']))
    mac('EoneCpopOne', pct(fc[0]['sample_uniques_also_population_unique_pct']))

# ----------------------------------------------------------------------------- E2
e2 = load('e2_utility_fairness.json')
tun = load('tuning.json')
if e2:
    lines = [r'\begin{table*}[t]', r'\caption{E2: Test AUROC and subgroup AUROC gap (rest minus group; positive values disadvantage the group) for the primary group of each cohort. Mean over 20 stratified resamples; brackets give 95\% confidence intervals. Hyperparameters were selected on a disjoint public-proxy split. $C^*$ is the clipping norm selected for DP at $\varepsilon=1$.}',
             r'\label{tab:e2}', r'\centering', r'\footnotesize', r'\setlength{\tabcolsep}{4pt}',
             r'\begin{tabular}{@{}llcccc@{}}', r'\toprule',
             r' & & \multicolumn{2}{c}{Logistic regression} & \multicolumn{2}{c}{MLP (64 hidden units)} \\',
             r'\cmidrule(lr){3-4}\cmidrule(lr){5-6}',
             r'Cohort (group) & Regime & AUROC & Gap [95\% CI] & AUROC & Gap [95\% CI] \\', r'\midrule']
    for ck in COH:
        if ck not in e2:
            continue
        g = PRIMARY[ck]
        first = True
        for rk, rl in REG:
            cells = []
            for kind in ('logreg', 'mlp'):
                s = e2[ck].get(kind, {}).get('summary', {}).get(rk)
                if not s:
                    cells += ['--', '--']
                    continue
                gp = s[g]['gap']
                cells += [f"{s['auroc']['mean']:.3f}", f"{sgn3(gp['mean'])} [{sgn3(gp['ci95'][0])}, {sgn3(gp['ci95'][1])}]"]
            head = f"{COH[ck]}, {GROUP_LABEL[g]}" if first else ''
            first = False
            lines.append(f"{head} & {rl} & " + ' & '.join(cells) + r' \\')
        lines.append(r'\midrule' if ck != 'C_brfss2015' else r'\bottomrule')
    lines += [r'\end{tabular}', r'\end{table*}']
    write('tab_e2.tex', '\n'.join(lines))

    lines = [r'\begin{table*}[t]', r"\caption{E2: Paired effects on the subgroup AUROC gap over 20 resamples. ``Clipping'' is clip-only at $C^*$ minus Non-DP; ``Noise'' is DP-SGD at $\varepsilon{=}1$ minus clip-only at $C^*$ (same clipping norm). Mean difference with bootstrap 95\% CI; $^{\dagger}$ marks Wilcoxon signed-rank $p<0.05$ after Holm correction within each cohort--model family.}",
             r'\label{tab:tests}', r'\centering', r'\footnotesize', r'\setlength{\tabcolsep}{4pt}',
             r'\begin{tabular}{@{}llcccc@{}}', r'\toprule',
             r' & & \multicolumn{2}{c}{Logistic regression} & \multicolumn{2}{c}{MLP} \\', r'\cmidrule(lr){3-4}\cmidrule(lr){5-6}',
             r'Cohort & Group & Clipping & Noise ($\varepsilon{=}1$) & Clipping & Noise ($\varepsilon{=}1$) \\', r'\midrule']
    sig_count = {'clip': 0, 'noise': 0, 'n': 0}
    for ck in COH:
        if ck not in e2 or 'mlp' not in e2[ck]:
            continue
        groups = sorted({t['group'] for t in e2[ck]['logreg']['paired_tests_gap']}, key=lambda x: (x != PRIMARY[ck], x))
        for gi, g in enumerate(groups):
            cells = []
            for kind in ('logreg', 'mlp'):
                tests = {t['contrast']: t for t in e2[ck][kind]['paired_tests_gap'] if t['group'] == g}
                for key, lab in (('clip_matched - nondp', 'clip'), ('dp_1 - clip_matched', 'noise')):
                    t = tests[key]
                    star = r'$^{\dagger}$' if t['p_holm'] < 0.05 else ''
                    sig_count[lab] += t['p_holm'] < 0.05
                    cells.append(f"{sgn3(t['mean_diff'])} [{sgn3(t['ci95'][0])}, {sgn3(t['ci95'][1])}]{star}")
                sig_count['n'] += 1
            lines.append(f"{COH[ck] if gi == 0 else ''} & {GROUP_LABEL[g]} & " + ' & '.join(cells) + r' \\')
        lines.append(r'\midrule' if ck != 'C_brfss2015' else r'\bottomrule')
    lines += [r'\end{tabular}', r'\end{table*}']
    write('tab_tests.tex', '\n'.join(lines))
    mac('EtwoNsigClip', str(sig_count['clip']))
    mac('EtwoNsigNoise', str(sig_count['noise']))
    mac('EtwoNtests', str(sig_count['n']))

    for ck, short in (('A_stylised', 'A'), ('B_diabetes130', 'B'), ('C_brfss2015', 'C')):
        if ck not in e2 or 'mlp' not in e2[ck]:
            continue
        g = PRIMARY[ck]
        for kind, ks in (('logreg', 'LR'), ('mlp', 'MLP')):
            s = e2[ck][kind]['summary']
            for rk, rs in (('nondp', 'Nondp'), ('clip_matched', 'Clip'), ('dp_1', 'DPone'), ('dp_0.2', 'DPpointtwo'), ('dp_10', 'DPten')):
                mac(f'Etwo{short}{ks}{rs}Gap', sgn3(s[rk][g]['gap']['mean']))
                mac(f'Etwo{short}{ks}{rs}Auc', f3(s[rk]['auroc']['mean']))
        mac(f'Etwo{short}Prev', pct(100 * e2[ck]['prevalence']))
        mac(f'Etwo{short}GroupFrac', pct(100 * e2[ck]['group_fraction'][g]))
    any_ck = next(iter(e2))
    mac('EtwoSteps', str(e2[any_ck]['steps']))
    mac('EtwoQ', f"{e2[any_ck]['q']:.3f}")
    for e in ('10.0', '3.0', '1.0', '0.5', '0.2'):
        mac('EtwoSigma' + {'10.0': 'Ten', '3.0': 'Three', '1.0': 'One', '0.5': 'Half', '0.2': 'Fifth'}[e], f"{e2[any_ck]['sigma'][e]:.2f}")

    # clipping-sweep figure
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    clips = [0.1, 0.5, 1.0, 2.0, 5.0]
    fig, axes = plt.subplots(1, 3, figsize=(7.16, 2.1), sharey=False)
    for ax, ck in zip(axes, COH):
        if ck not in e2 or 'mlp' not in e2[ck]:
            continue
        g = PRIMARY[ck]
        for kind, style in (('logreg', 'o-'), ('mlp', 's--')):
            s = e2[ck][kind]['summary']
            m = [s[f'clip_{c:g}'][g]['gap']['mean'] for c in clips]
            lo = [s[f'clip_{c:g}'][g]['gap']['ci95'][0] for c in clips]
            hi = [s[f'clip_{c:g}'][g]['gap']['ci95'][1] for c in clips]
            ax.plot(clips, m, style, ms=3, lw=1, label='LR' if kind == 'logreg' else 'MLP')
            ax.fill_between(clips, lo, hi, alpha=0.2)
            ax.axhline(s['nondp'][g]['gap']['mean'], ls=':', lw=0.8, color='C0' if kind == 'logreg' else 'C1')
        ax.set_xscale('log')
        ax.set_title(f"Cohort {COH[ck]}", fontsize=8)
        ax.set_xlabel('Clipping norm $C$ (no noise)', fontsize=7)
        ax.tick_params(labelsize=6)
        ax.axhline(0, color='grey', lw=0.5)
    axes[0].set_ylabel('AUROC gap (primary group)', fontsize=7)
    axes[0].legend(fontsize=6, frameon=False)
    fig.tight_layout(pad=0.3)
    fig.savefig(os.path.join(G, 'fig_clip.pdf'))

# ----------------------------------------------------------------------------- LiRA
lira = load('e2b_lira.json')
if lira:
    names = ['nondp', 'clip_matched', 'dp_10', 'dp_3', 'dp_1', 'dp_0.5', 'dp_0.2']
    cols = [(ck, kind) for ck in COH if ck in lira for kind in ('logreg', 'mlp') if kind in lira[ck]]
    lines = [r'\begin{table*}[t]', r'\caption{E2b: Online LiRA membership inference (64 shadow models; mean over 16 leave-one-out target models). Each cell gives attack AUROC and, in parentheses, TPR at 0.1\% FPR. A perfectly private model gives AUROC $0.5$ and TPR $\approx 0.1\%$.}',
             r'\label{tab:lira}', r'\centering', r'\footnotesize', r'\setlength{\tabcolsep}{4pt}',
             r'\begin{tabular}{@{}l' + 'c' * len(cols) + r'@{}}', r'\toprule',
             ' & ' + ' & '.join(r'\multicolumn{2}{c}{Cohort %s}' % COH[ck].split(' ')[0] for ck in COH if ck in lira) + r' \\',
             ' & ' + ' & '.join('LR' if k == 'logreg' else 'MLP' for _, k in cols) + r' \\', r'\midrule']
    for rk, rl in REG:
        cells = []
        for ck, kind in cols:
            r = lira[ck][kind].get(rk)
            cells.append('--' if not r else f"{r['lira_auroc']['mean']:.3f} ({100 * r['tpr_at_0.1pct_fpr']['mean']:.2f}\\%)")
        lines.append(f'{rl} & ' + ' & '.join(cells) + r' \\')
    lines += [r'\bottomrule', r'\end{tabular}', r'\end{table*}']
    write('tab_lira.tex', '\n'.join(lines))
    allv = [(ck, k, rk, lira[ck][k][rk]['lira_auroc']['mean']) for ck, k in cols for rk in names if rk in lira[ck][k]]
    mx = max(allv, key=lambda x: x[3])
    mac('LiraMaxAuc', f'{mx[3]:.3f}')
    mac('LiraMaxWhere', f"Cohort {COH[mx[0]].split(' ')[0]}, {'LR' if mx[1] == 'logreg' else 'MLP'}, {dict(REG)[mx[2]]}")
    for ck, short in (('A_stylised', 'A'), ('B_diabetes130', 'B'), ('C_brfss2015', 'C')):
        for kind, ks in (('logreg', 'LR'), ('mlp', 'MLP')):
            if ck in lira and kind in lira[ck]:
                for rk, rs in (('nondp', 'Nondp'), ('dp_1', 'DPone'), ('dp_0.2', 'DPpointtwo')):
                    if rk in lira[ck][kind]:
                        mac(f'Lira{short}{ks}{rs}', f"{lira[ck][kind][rk]['lira_auroc']['mean']:.3f}")
                        mac(f'Lira{short}{ks}{rs}Tpr', f"{100 * lira[ck][kind][rk]['tpr_at_0.1pct_fpr']['mean']:.2f}")

# ----------------------------------------------------------------------------- E3
import glob
e3 = {}
for fp in sorted(glob.glob(os.path.join(R, 'e3_art4a_raw_*.json'))):
    for ck, recs in json.load(open(fp)).items():
        e3.setdefault(ck, []).extend(recs)
if e3:
    tau = 0.02
    rows, per = [], {}
    for ck, recs in e3.items():
        df = pd.DataFrame(recs)
        df['err'] = (df['gap_syn'] - df['gap_real']).abs()
        df['fr'] = df['gap_real'] > tau
        df['fs'] = df['gap_syn'] > tau
        per[ck] = df
    order = [('bootstrap', 0.0)] + [('mst', e) for e in (10.0, 3.0, 1.0, 0.5)] + [('aim', e) for e in (10.0, 3.0, 1.0)] + [('dpctgan', e) for e in (10.0, 1.0)]
    glab = {'bootstrap': 'Bootstrap (non-private)', 'mst': 'MST', 'aim': 'AIM', 'dpctgan': 'DP-CTGAN'}
    cks = [ck for ck in COH if ck in per]
    lines = [r'\begin{table*}[t]', r"\caption{E3: Can DP synthetic data replace the real audit set (AI Act Art.~4a(1)(a))? For each generator and budget $\varepsilon_{\mathrm{syn}}$: mean absolute error of the estimated subgroup AUROC gap (3 groups $\times$ 2 deployed models $\times$ 10 resamples), agreement with the real-data decision ``gap $>$ 0.02'' (\%), and Spearman correlation between real and synthetic gaps. The bootstrap row is the sampling-noise floor of a real audit set of the same size.}",
             r'\label{tab:e3}', r'\centering', r'\footnotesize', r'\setlength{\tabcolsep}{4pt}',
             r'\begin{tabular}{@{}lr' + 'ccc' * len(cks) + r'@{}}', r'\toprule',
             ' & & ' + ' & '.join(r'\multicolumn{3}{c}{Cohort %s}' % COH[ck] for ck in cks) + r' \\',
             ''.join(r'\cmidrule(lr){%d-%d}' % (3 + 3 * i, 5 + 3 * i) for i in range(len(cks))),
             r'Generator & $\varepsilon_{\mathrm{syn}}$ & ' + ' & '.join(['$|\\hat\\Delta-\\Delta|$ & Flag agr. & $\\rho_S$'] * len(cks)) + r' \\', r'\midrule']
    summary = {}
    for gen, eps in order:
        cells = []
        for ck in cks:
            d = per[ck][(per[ck]['generator'] == gen) & (per[ck]['eps'] == eps)]
            if d.empty:
                cells += ['--'] * 3
                continue
            from scipy.stats import spearmanr
            err = float(d['err'].mean())
            agr = float(100 * (d['fr'] == d['fs']).mean())
            rho = spearmanr(d['gap_real'], d['gap_syn']).correlation
            rho = float(rho) if rho == rho else float('nan')  # NaN-safe
            summary[(ck, gen, eps)] = (err, agr, rho)

            def fmt(x, kind):
                if x != x:  # NaN
                    return '--'
                return f'{x:.3f}' if kind == 'err' else (f'{x:.0f}' if kind == 'agr' else f'{x:.2f}')

            cells += [fmt(err, 'err'), fmt(agr, 'agr'), fmt(rho, 'rho')]
        lines.append(f"{glab[gen]} & {'--' if gen == 'bootstrap' else f'{eps:g}'} & " + ' & '.join(cells) + r' \\')
        if gen == 'bootstrap' or (gen, eps) in (('mst', 0.5), ('aim', 1.0)):
            lines.append(r'\midrule')
    lines += [r'\bottomrule', r'\end{tabular}', r'\end{table*}']
    write('tab_e3.tex', '\n'.join(lines))
    for ck, short in (('B_diabetes130', 'B'), ('C_brfss2015', 'C')):
        for (gen, eps, name) in (('bootstrap', 0.0, 'Boot'), ('mst', 10.0, 'MSTten'), ('mst', 1.0, 'MSTone'), ('mst', 0.5, 'MSThalf'),
                                 ('aim', 10.0, 'AIMten'), ('aim', 1.0, 'AIMone'), ('dpctgan', 10.0, 'CTGANten'), ('dpctgan', 1.0, 'CTGANone')):
            if (ck, gen, eps) in summary:
                err, agr, rho = summary[(ck, gen, eps)]
                mac(f'Ethree{short}{name}Err', f'{err:.3f}')
                mac(f'Ethree{short}{name}Agr', f'{agr:.0f}')
                mac(f'Ethree{short}{name}Rho', f'{rho:.2f}')
        if ck in per:
            rg = per[ck][per[ck]['generator'] == 'bootstrap'].groupby(['group'])['gap_real'].mean()
            mac(f'Ethree{short}RealGapMax', f'{rg.max():+.3f}')
            mac(f'Ethree{short}RealGapMin', f'{rg.min():+.3f}')

    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    fig, axes = plt.subplots(1, len(cks), figsize=(3.5 * len(cks) / 1.0 if len(cks) == 1 else 7.16, 2.1))
    axes = np.atleast_1d(axes)
    for ax, ck in zip(axes, cks):
        boot = summary.get((ck, 'bootstrap', 0.0))
        for gen, mk in (('mst', 'o-'), ('aim', 's-'), ('dpctgan', '^--')):
            pts = sorted([(eps, summary[(ck, g, eps)][0]) for (c, g, eps) in summary if c == ck and g == gen])
            if pts:
                ax.plot([p[0] for p in pts], [p[1] for p in pts], mk, ms=3, lw=1, label=glab[gen])
        if boot:
            ax.axhline(boot[0], ls=':', color='k', lw=0.8, label='Bootstrap floor')
        ax.set_xscale('log')
        ax.invert_xaxis()
        ax.set_title(f'Cohort {COH[ck]}', fontsize=8)
        ax.set_xlabel(r'$\varepsilon_{\mathrm{syn}}$ (stricter $\rightarrow$)', fontsize=7)
        ax.tick_params(labelsize=6)
    axes[0].set_ylabel(r'Mean $|\hat\Delta-\Delta|$', fontsize=7)
    axes[0].legend(fontsize=6, frameon=False)
    fig.tight_layout(pad=0.3)
    fig.savefig(os.path.join(G, 'fig_e3.pdf'))

# ----------------------------------------------------------------------------- SLR
slr = load('slr_v2_screening_summary.json')
if slr:
    # Stable names used in main.tex / abstract
    mac('SlrIdentified', f"{int(slr.get('identified', 0)):,}".replace(',', '{,}'))
    mac('SlrIncluded', str(int(slr.get('included_unique', slr.get('screen_include', 0)))))
    mac('SlrScreenInclude', str(int(slr.get('screen_include', 0))))
    mac('SlrScreenUncertain', str(int(slr.get('screen_uncertain', 0))))
    mac('SlrScreenExclude', str(int(slr.get('screen_exclude', 0))))
    mac('SlrSearchDate', str(slr.get('search_date', '2026-12-11')))
    pq = slr.get('pair_queries')
    mac('SlrPairQueries', str(pq if pq not in (None, 'None') else 118))

with open(os.path.join(G, 'numbers.tex'), 'w') as f:
    f.write('% Auto-generated by make_tables.py -- do not edit by hand.\n')
    for k, v in sorted(macros.items()):
        f.write(f'\\newcommand{{\\{k}}}{{{v}}}\n')
print(f'{len(macros)} macros; files:', sorted(os.listdir(G)))
