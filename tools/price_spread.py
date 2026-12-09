#!/usr/bin/env python3
"""How consistently a month missed its price, not just by how much.

    py tools\\price_spread.py
    py tools\\price_spread.py --month 2610 --by div2
    py tools\\price_spread.py --top 15 --out docs\\spread_2610.csv

The card on the dashboard says a division came in 253 under its planned price.
That one number has two very different stories behind it, and they call for
two different conversations:

    every model in it came in about 253 under   the plan's price for that
                                                division was simply wrong

    half came in 900 under and half 400 over    the plan's level was close
                                                and its mix of prices was not

The mean cannot tell those apart. The standard deviation can, so this reports
the two together, for each division, on both bases:

    actual vs GSCM        what the sheet planned the month at
    actual vs re-priced   what tools\\reprice.py says it could have planned

Both are the same subtraction the dashboard makes - the material's realised
price less its planned one - read over the materials of a division instead of
added up over them.

Everything is weighted by the units that actually sold, so the mean is the
division's real miss per unit and the spread is the spread of the money, not
of the catalogue: a model that sold three units does not move it as far as one
that sold three thousand.

Both sides are the order export, `orders_26XX`, on its `Net Value (Item)` -
the same money the dashboard's gap card is on, which is not the profit
export's net sales.

Only the standard library, like the rest of the tools.
"""
from __future__ import annotations

import argparse
import csv
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import dtc as DTC                                               # noqa: E402
import promo_match as PM                                        # noqa: E402
import sap as SAP                                               # noqa: E402
from asp import PRODUCT_KEYS                                    # noqa: E402
from rawdata import (MONTHS, find, master, parse_number,        # noqa: E402
                     pick_file, pick_series, read_any)

ROOT = Path(__file__).resolve().parent.parent

# The chain a material hangs off, deepest last. Div 2 is the default because
# it is the level a price is argued at - a Biz is too coarse to act on and a
# model is one line of an argument, not the argument.
PROD_COLS = {
    'biz':  ('Biz', 'Business', 'Business Unit'),
    'div1': ('Div 1', 'Div1', 'Division 1', 'Division'),
    'div2': ('Div 2', 'Div2', 'Division 2'),
    'div3': ('Div 3', 'Div3', 'Category', 'Prod_group'),
}
LEVELS = ('biz', 'div1', 'div2', 'div3')


def read_month(folder: Path, ym: int, say=print,
               source: str = 'auto') -> dict:
    """{code: [units, value]} for the month.

    The DTC export where the folder has one - it is the same sale read with
    the list price and the promotion rule on the line - and the order export
    otherwise. The two do not reconcile exactly, so which one answered is
    said out loud rather than left to be inferred from a total.

    Rejected lines are dropped and so is anything that nets to nothing or
    less: a return has no price to read, and averaging one in would put a
    number in the ASP column that nobody sold at.
    """
    full = ym if ym >= 100000 else (2000 + ym // 100) * 100 + ym % 100
    if source != 'orders' and DTC.files(folder):
        rows = DTC.read(folder, {full}, say=say)
        if rows:
            got: dict = {}
            for r in rows:
                o = got.setdefault(PM.code_norm(r['code']), [0.0, 0.0])
                o[0] += r['qty']
                o[1] += r['amt']
            say(f'  the DTC export answered: {len(got):,} material(s)')
            return got
        if source == 'dtc':
            say('  no DTC export for that month')
            return {}

    want = str(ym)[-4:]
    files = [p for p in pick_series(folder, 'orders') if want in p.stem]
    if not files:
        say(f'  no orders_*{want} in {folder}')
        return {}
    got: dict = {}
    lines = used = 0
    for path in sorted(files):
        rows, _ = read_any(path)
        if not rows:
            continue
        head = [c.strip() for c in rows[0]]
        col = {k: find(head, *v) for k, v in
               (('sku', SAP.S_SKU), ('qty', SAP.S_QTY), ('amt', SAP.S_AMT),
                ('reject', SAP.S_REJECT))}
        if any(col[k] is None for k in ('sku', 'qty', 'amt')):
            say(f'  {path.name}: no product, quantity or amount column '
                '- skipped')
            continue
        cell = lambda r, i: (r[i].strip() if i is not None and i < len(r)
                             else '')
        for r in rows[1:]:
            lines += 1
            if cell(r, col['reject']):
                continue
            qty = parse_number(cell(r, col['qty'])) or 0.0
            amt = parse_number(cell(r, col['amt'])) or 0.0
            if qty <= 0 or amt <= 0:
                continue
            code = PM.code_norm(cell(r, col['sku']))
            if not code:
                continue
            o = got.setdefault(code, [0.0, 0.0])
            o[0] += qty
            o[1] += amt
            used += 1
    say(f'  {used:,} of {lines:,} order line(s) for '
        f'{MONTHS[(ym % 100) - 1]}; {len(got):,} material(s) sold')
    return got


def spread(rows: list, wkey, dkey) -> dict:
    """Unit-weighted mean and standard deviation of the DIFFERENCE.

    `dkey` is a material's gap - its realised price less the price it was
    planned at - and never a price. The deviation is therefore how much that
    gap varies from material to material inside the group, which is the
    question: a division whose models all missed by the same amount was
    priced wrong at the level, and one whose misses cancel out was not
    priced at the level at all. The deviation of the prices themselves would
    only say a division sells a fridge and a kettle.

    The weights are the units sold, so it is the spread over the units the
    month actually moved. The deviation is the population one over those
    weights - these are the units that sold, not a sample drawn from
    somewhere larger.
    """
    w = sum(r[wkey] for r in rows)
    if w <= 0:
        return {'n': len(rows), 'units': 0.0, 'mean': 0.0, 'sd': 0.0,
                'p10': 0.0, 'mid': 0.0, 'p90': 0.0}
    mean = sum(r[wkey] * r[dkey] for r in rows) / w
    var = sum(r[wkey] * (r[dkey] - mean) ** 2 for r in rows) / w
    # A deviation is one number and a squared one, so a handful of lines can
    # carry it on their own. The percentiles are there to say whether that is
    # what happened: a group genuinely spread has a wide p10..p90, and one
    # carried by a few rows has a narrow middle and a deviation far outside
    # it. Both are weighted by the same units, so they are the same
    # population read two ways.
    at = sorted(rows, key=lambda r: r[dkey])
    def pct(f):
        want, run = f * w, 0.0
        for r in at:
            run += r[wkey]
            if run >= want:
                return r[dkey]
        return at[-1][dkey]
    return {'n': len(rows), 'units': w, 'mean': mean,
            'sd': math.sqrt(max(var, 0.0)),
            'p10': pct(0.10), 'mid': pct(0.50), 'p90': pct(0.90)}


def read_base(folder: Path, ym: int, say=print, gf=None) -> tuple:
    """The plan, the month as it sold, and the product master.

    Split out from `analyse` so that scoring several models over one month
    reads the order export once rather than once a model. It is the slow
    part and none of it depends on how the month was re-priced.

    `gf` is the sheet to read, already resolved. Without one the month
    decides which sheet answers for it, and **not** whichever gscm file
    the folder happens to list first: a folder holding GSCM_Oct beside
    GSCM_Nov had October read out of the November sheet, which carries no
    October price, and the run died saying the sheet had no price for that
    month. It was the right message about the wrong file.
    """
    import plan_price as PP

    if gf is None:
        gf, _ = PP.pick_month(folder, 'gscm', ym, say=say)
    if gf is None:
        raise SystemExit(f'no gscm_* file in {folder} prices that month - '
                         'that is the plan being measured against')
    say('reading the plan:')
    planned = PP.read_plan(gf, ym, say=say)
    if planned is None:
        raise SystemExit('the GSCM sheet has no price for that month')

    say(f'\nreading {MONTHS[(ym % 100) - 1]} as it sold:')
    sold = read_month(folder, ym, say=say)
    if not sold:
        raise SystemExit('nothing to measure')

    pp = pick_file(folder, 'product')
    levels: dict = {}
    if pp is not None:
        raw = master(pp, PRODUCT_KEYS, PROD_COLS, say=lambda *a: None)
        levels = {PM.code_norm(k): v for k, v in raw.items()}
        say(f'  product master: {pp.name}, {len(levels):,} product(s)')
    return planned, sold, levels


def analyse(folder: Path, ym: int, back: int, plan_stems,
            say=print, base=None, **rp) -> tuple[list, dict]:
    """One row per material, with both differences and its chain.

    `rp` is handed to `reprice.reprice`, so a caller can score a model other
    than the default one. `base` is a `read_base` result to reuse.
    """
    import reprice as RP

    planned, sold, levels = base if base else read_base(folder, ym, say=say)

    say('')
    # plan_price reads a sheet and takes YYMM; reprice walks real dates and
    # takes YYYYMM. Passing one to the other reads no history at all and
    # quietly leaves every price as the sheet had it, so the conversion is
    # made here rather than relied on.
    priced = RP.reprice(folder, (2000 + ym // 100) * 100 + ym % 100,
                        back, plan_stems, say=say, **rp)

    rows = []
    no_plan = no_rep = 0
    for code, it in planned['items'].items():
        k = PM.code_norm(code)
        got = sold.get(k)
        if not got or got[0] <= 0:
            continue                      # planned and not sold: no price
        gscm = it['aud']
        if not gscm:
            no_plan += 1
            continue
        asp = got[1] / got[0]
        got_rp = priced.get(code) or {}
        rp = got_rp.get('price')
        if not rp:
            no_rep += 1
        # The sheet's own chain stands in where the master does not know the
        # code - a planned material the master has never seen is still a real
        # line of the plan, and dropping it would quietly shrink the month.
        lv = levels.get(k) or {}
        chain = {n: (lv.get(n) or '').strip() for n in LEVELS}
        if not any(chain.values()):
            for n, v in zip(LEVELS, it['chain']):
                chain[n] = (v or '').strip()
        rows.append({
            'code': code, 'units': got[0], 'value': got[1], 'asp': asp,
            'gscm': gscm, 'rep': rp or 0.0,
            'dg': asp - gscm, 'dgp': (asp / gscm - 1) * 100,
            'dr': (asp - rp) if rp else None,
            'drp': ((asp / rp - 1) * 100) if rp else None,
            # Which rung of the fallback ladder priced it. A category whose
            # error is concentrated on one rung is a fixable category.
            'how': got_rp.get('how', ''),
            'from': got_rp.get('rung')
                    or ((got_rp.get('why') or '').split(' (')[-1].rstrip(')')
                        if got_rp.get('why') else ''),
            **{n: chain[n] or '(blank)' for n in LEVELS},
        })
    if no_plan:
        say(f'  {no_plan} planned material(s) with no price in the sheet '
            '- left out, there is nothing to measure them against')
    if no_rep:
        say(f'  {no_rep} material(s) with no re-priced price - they count '
            'on the GSCM side only')
    return rows, planned


def group(rows: list, by: str) -> list:
    """Each group of `by`, with both spreads, worst miss first."""
    pot: dict = {}
    for r in rows:
        pot.setdefault(r[by], []).append(r)
    out = []
    for name, rs in pot.items():
        rep = [r for r in rs if r['dr'] is not None]
        g = spread(rs, 'units', 'dg')
        gp = spread(rs, 'units', 'dgp')
        p = spread(rep, 'units', 'dr') if rep else None
        pp_ = spread(rep, 'units', 'drp') if rep else None
        out.append({
            'name': name, 'rows': rs,
            'units': g['units'], 'n': g['n'],
            'g': g, 'gp': gp, 'p': p, 'pp': pp_,
            'impact_g': g['mean'] * g['units'],
            'impact_r': (p['mean'] * p['units']) if p else 0.0,
        })
    return sorted(out, key=lambda o: o['impact_g'])


def split_entry(entry: str, shared: dict):
    """A `--compare` entry, and the settings it carries of its own.

    `rrp` is the model on the run’s own settings. `rrp+keep=MX` is the
    same model with MX held at the sheet price, and the two can sit in one
    table - which is the only way to answer *should this group be held?*,
    since holding it changes only that group’s rows and the question is
    what that does to the book.

    Several are comma-separated: `rrp+keep=MX,DA`. `scope` works the same
    way: `rrp+scope=div3`.
    """
    name, _, rest = entry.partition('+')
    over = dict(shared)
    while rest:
        bit, _, rest = rest.partition('+')
        key, _, val = bit.partition('=')
        key = key.strip().lower()
        if key == 'keep':
            over['keep'] = tuple(v.strip() for v in val.split(',') if v.strip())
        elif key == 'scope':
            over['scope'] = val.strip()
        elif key in ('drop-launch', 'drop_launch'):
            over['drop_launch'] = True
        elif key in ('clean', 'clean-quiet', 'clean_quiet'):
            over['clean_quiet'] = True
        elif key == 'grace':
            over['grace'] = int(val)
        elif key in ('nodeals', 'no-deals', 'drop-deals'):
            over['no_deals'] = True
        elif key == 'floor':
            over['floor'] = float(val) / 100.0
        elif key == 'ceil':
            over['ceil'] = float(val) / 100.0
        elif key in ('pooled', 'pooled-asp'):
            over['pooled'] = True
        elif key in ('vote', 'vote-asp'):
            over['pooled'] = False
        elif key in ('keepgifts', 'keep-gifts', 'gifts'):
            over['gifts_in'] = True
        elif key in ('dropgifts', 'drop-gifts', 'nogifts'):
            over['gifts_in'] = False
        elif key in ('quotenew', 'quote-new'):
            over['quote_new'] = True
        elif key in ('noblind', 'no-blind', 'plan'):
            over['blind'] = None
        elif key == 'blind':
            over['blind'] = val.strip() or 'sku'
        elif key in ('deepin', 'deep-in'):
            over['deep_in'] = tuple(v.strip() for v in val.split(',')
                                    if v.strip())
        elif key in ('takeup', 'deep-takeup'):
            over['deep_takeup'] = float(val) / 100.0
        elif key in ('deepplan', 'deep-plan', 'deep'):
            over['deep_plan'] = float(val) / 100.0
        elif key in ('giftdays', 'gift-days', 'gwp'):
            over['plan_gifts'] = True
        elif key in ('plandays', 'plan-days'):
            over['plan_days'] = True
        elif key in ('nomgroup', 'no-mgroup'):
            over['use_mgroup'] = False
        elif key in ('mgroup', 'usemgroup'):
            over['use_mgroup'] = True
        elif key == 'words':
            over['words'] = True
        elif key == 'back':
            over['back'] = int(val)
        elif key == 'decay':
            over['decay'] = float(val)
        elif key == 'learn':
            over['learn'] = float(val) / 100.0
        elif key in ('trimin', 'trim-in'):
            over['trim_in'] = tuple(v.strip() for v in val.split(',')
                                    if v.strip())
        elif key in ('novouch', 'drop-voucher'):
            over['no_vouch'] = tuple(v.strip() for v in val.split(',')
                                     if v.strip())
        elif key == 'band':
            import reprice as RP
            over['band'] = RP.band_of(val.replace(':', ' ').split())
        else:
            raise SystemExit(f'--compare {entry}: no setting called {key!r} '
                             '(keep, scope, drop-launch, clean, grace, '
                             'band, nodeals, novouch, floor, ceil, '
                             'trimin, learn, back, decay, words, '
                             'vote, blind, gifts, nogifts, noblind, '
                             'quotenew, mgroup, nomgroup, plandays, '
                             'giftdays, deep=PCT, takeup=PCT, '
                             'deepin=NAME)')
    return name, over


def compare_table(by: str, models: list, say=print) -> None:
    """One table, one line a group, a pair of columns a basis.

    `models` is [(label, rows)], one entry a re-price. The GSCM column comes
    first and is read off the first entry's rows - the sheet's own price does
    not change between models, so it is the same column whichever one
    supplies it.

    Every figure is a **group** aggregate - a division, a Div 2, never a
    material or a customer - so the table can be pasted into a mail or a chat
    without taking any of the month's data with it. That is the point of it:
    the numbers that decide which model to keep are the means and the
    spreads, and those are a dozen lines, not a file.

    The sd is the one to read. A model whose mean is nearer nought has the
    level right; a model whose sd is lower has the **shape** right, and a
    level can be moved afterwards while a shape cannot.
    """
    if not models:
        return
    cols = [('GSCM', models[0][1], 'g')] + [(lab, rs, 'p')
                                            for lab, rs in models]
    keys = [o['name'] for o in group(models[0][1], by)]
    at = {}
    for i, (lab, rows, _) in enumerate(cols):
        gs = {o['name']: o for o in group(rows, by)}
        whole = group([dict(r, _all='all') for r in rows], '_all')[0]
        at[i] = (gs, whole)
    w = max(14, max((len(k) for k in keys), default=6) + 1)
    pad = 16
    say('\ngap = the material\u2019s realised price less the price that '
        'basis would have planned it at')
    say('      mean is the level, sd is the shape. The lower sd is the '
        'better model: a level can be moved\n      afterwards and a shape '
        'cannot\n')
    say(f'{"":<{w}}{"":>9}'
        + ''.join(f'{lab[:pad - 1]:>{pad}}' for lab, _, _ in cols))
    say(f'{by:<{w}}{"units":>9}'
        + ''.join(f'{"mean":>8}{"sd":>8}' for _ in cols))
    num = lambda v, sign: ('-' if v is None
                           else format(v, '+,.0f' if sign else ',.0f'))

    def line(name, pick):
        cells, units = '', 0.0
        for i, (_, _, key) in enumerate(cols):
            o = pick(i)
            d = o.get(key) if o else None
            if i == 0 and o:
                units = o['units']
            cells += f'{num(d["mean"] if d else None, True):>8}'
            cells += f'{num(d["sd"] if d else None, False):>8}'
        return f'{name[:w - 1]:<{w}}{units:>9,.0f}{cells}'

    for name in keys:
        say(line(name, lambda i, n=name: at[i][0].get(n)))
    say('-' * (w + 9 + pad * len(cols)))
    say(line('all', lambda i: at[i][1]))


def tail_table(models: list, say=print, cuts=(30.0, 50.0)) -> None:
    """How many materials each model gets **badly** wrong.

    A deviation averaged over seven hundred materials is the shape of the
    book, and a book can have the right shape while one product is out by
    ninety per cent. That product is the worse failure: a mean is moved
    afterwards by a judgement, and a single price nobody caught goes out
    as it is. A promotion not reflected on one material does not show in
    the sd at all - it is one line in seven hundred - and it is exactly
    the thing a person would have spotted.

    So the tail is counted as well as the spread: how many materials sit
    outside each cut, and what share of the month’s units they carry.
    The count is what gets checked by hand; the unit share is what it
    costs. Counts only - no material is named, so this table travels the
    same way the one above it does.
    """
    if not models:
        return
    cols = [('GSCM', models[0][1], 'dgp')] + [(lab, rs, 'drp')
                                              for lab, rs in models]
    say('\nbadly wrong = the material\u2019s realised price is this far from '
        'what the basis planned it at,\n              as a % of the planned '
        'price. One material out by ninety per cent does not move an sd\n'
        '              over seven hundred of them, and is the worse '
        'failure of the two\n')
    w = max(14, max(len(lab) for lab, _, _ in cols) + 1)
    say(f'{"":<{w}}{"":>9}'
        + ''.join(f'{"off by >" + format(c, ".0f") + "%":>19}'
                  for c in cuts))
    say(f'{"basis":<{w}}{"priced":>9}'
        + ''.join(f'{"materials":>11}{"units":>8}' for _ in cuts))
    for lab, rows, key in cols:
        got = [r for r in rows if r.get(key) is not None]
        tot_u = sum(max(r['units'], 0.0) for r in got) or 1.0
        cells = ''
        for c in cuts:
            bad = [r for r in got if abs(r[key]) >= c]
            u = sum(max(r['units'], 0.0) for r in bad)
            cells += f'{len(bad):>11,}{u / tot_u * 100:>7.1f}%'
        say(f'{lab[:w - 1]:<{w}}{len(got):>9,}{cells}')


def level_table(by: str, models: list, say=print) -> None:
    """The level each model is out by, **as a per cent**, per group.

    The compare table gives the level in dollars, which is the right unit
    for reading one month against another and the wrong one for carrying
    a correction forward: 75 AUD is a tenth of a phone and a third of an
    accessory. The same number as a share of the price travels.

    These are the figures a hand correction is made of. A model that has
    the shape right and the level wrong is corrected by multiplying, and
    the sign works out: the gap is realised less planned, so a group at
    -7.2% was priced 7.2% too dear and wants x 0.928.
    """
    if not models:
        return
    cols = [('GSCM', models[0][1], 'gp')] + [(lab, rs, 'pp')
                                             for lab, rs in models]
    at = {}
    for i, (lab, rows, key) in enumerate(cols):
        gs = {o['name']: o for o in group(rows, by)}
        whole = group([dict(r, _all='all') for r in rows], '_all')[0]
        at[i] = (gs, whole, key)
    keys = [o['name'] for o in group(models[0][1], by)]
    w = max(14, max((len(k) for k in keys), default=6) + 1)
    pad = 16
    say('\nlevel = the same gap as a % of the price that basis planned. '
        'A group at -7.2% was\n        priced 7.2% too dear, and a hand '
        'correction for it multiplies by 0.928\n')
    say(f'{by:<{w}}{"units":>9}'
        + ''.join(f'{lab[:pad - 1]:>{pad}}' for lab, _, _ in cols))

    def line(name, pick):
        cells, units = '', 0.0
        for i in range(len(cols)):
            o, key = pick(i), at[i][2]
            d = o.get(key) if o else None
            if i == 0 and o:
                units = o['units']
            cells += ('-' if not d else f'{d["mean"]:+.1f}%').rjust(pad)
        return f'{name[:w - 1]:<{w}}{units:>9,.0f}{cells}'

    for name in keys:
        say(line(name, lambda i, nm=name: at[i][0].get(nm)))
    say('-' * (w + 9 + pad * len(cols)))
    say(line('all', lambda i: at[i][1]))


def says(o: dict) -> str:
    """The one sentence the two numbers of a group add up to.

    The spread against the level is the whole point of the exercise: a
    division whose models all missed by the same amount was priced wrong, and
    one whose misses cancel out was not priced at all.
    """
    m, sd = o['g']['mean'], o['g']['sd']
    if not sd:
        return 'one model'
    if abs(m) < 1e-9:
        return 'offsetting - no level to correct'
    cv = sd / abs(m)
    if cv < 0.5:
        return 'systematic - the level is wrong'
    if cv < 1.5:
        return 'level and mix both'
    return 'offsetting - the mix, not the level'


def main() -> int:
    ap = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--dir', default='rawdata')
    ap.add_argument('--month', type=int, default=None, metavar='YYMM')
    ap.add_argument('--back', type=int, default=6, metavar='N',
                    help='months of history the re-price reads (default 6)')
    ap.add_argument('--plan', nargs='+', default=list(PM.PLAN_STEMS),
                    metavar='STEM',
                    help='the promotion plan the re-price needs')
    ap.add_argument('--deep-in', dest='deep_in', nargs='+', default=(),
                    metavar='NAME',
                    help='narrow --deep-plan to these groups')
    ap.add_argument('--deep-takeup', type=float, default=100.0,
                    metavar='PCT',
                    help='the share of a stated offer actually taken')
    ap.add_argument('--deep-plan', type=float, default=0.0, metavar='PCT',
                    help='use the plan\u2019s own number where it states an '
                         'offer at least PCT%% off list')
    ap.add_argument('--gift-days', dest='plan_gifts',
                    action='store_true',
                    help='read the plan\u2019s gift days even under '
                         '--blind')
    ap.add_argument('--plan-days', action='store_true',
                    help='read the plan on the days it says something and '
                         'nowhere else; every other day takes the blended '
                         'rate')
    ap.add_argument('--no-mgroup', dest='use_mgroup',
                    action='store_false',
                    help='do not read prod_group - a product with no range '
                         'of its own falls straight to its division')
    ap.add_argument('--by', default='div2', choices=LEVELS,
                    help='the level to group at (default div2)')
    ap.add_argument('--top', type=int, default=0, metavar='N',
                    help='also list the N materials furthest from their '
                         'own group\'s mean - what is making the spread')
    ap.add_argument('--odd', type=float, default=3.0, metavar='X',
                    help='flag materials that sold at more than X times, or '
                         'under a Xth of, the planned price (default 3)')
    ap.add_argument('--out', default=None, metavar='CSV',
                    help='write the per-material rows as well')
    ap.add_argument('--compare', nargs='+', default=None, metavar='MODEL',
                    help='score several re-price models over the one month '
                         'and print a single table of them - e.g. '
                         '--compare rrp simple. The table is group '
                         'aggregates only, no material and no customer, so '
                         'it is safe to paste anywhere. An entry may '
                         'carry its own settings after a +, so two ways of '
                         'running one model sit side by side: '
                         '--compare rrp rrp+keep=MX')
    ap.add_argument('--scope', default='div1', metavar='LEVEL',
                    help='passed to the re-price: how far a promotion\u2019s '
                         'discount may be borrowed from. `div1` like the '
                         'other two tools - this defaulted to nothing, '
                         'which took reprice\u2019s own `range` and capped '
                         'the ladder, so every comparison before this '
                         'measured a model no entry point actually ran')
    ap.add_argument('--drop-launch-months', dest='drop_launch',
                    action='store_true',
                    help='passed to the re-price: drop a window month that '
                         'carried a launch or a pre-order for the product')
    ap.add_argument('--learn', type=float, nargs='?', const=50.0,
                    default=None, metavar='PCT',
                    help='passed to the re-price: drop every line of a '
                         'voucher stem once PCT%% of its lines fall '
                         'below the floor')
    ap.add_argument('--trim-in', dest='trim_in', nargs='+', default=(),
                    metavar='NAME',
                    help='passed to the re-price: apply --floor and '
                         '--ceil to these groups only')
    ap.add_argument('--ceil', type=float, default=None, metavar='PCT',
                    help='passed to the re-price: leave out every line '
                         'more than PCT%% above what the product fetches '
                         'voucher-free')
    ap.add_argument('--floor', type=float, default=30.0, metavar='PCT',
                    help='passed to the re-price: leave out every line '
                         'more than PCT%% below what the product fetches '
                         'voucher-free (default 30; 0 turns it off)')
    ap.add_argument('--drop-voucher', dest='no_vouch', nargs='+',
                    default=(), metavar='NAME',
                    help='passed to the re-price: leave lines carrying '
                         'these voucher codes out of every ASP and '
                         'discount')
    ap.add_argument('--drop-deals', dest='no_deals', action='store_true',
                    help='passed to the re-price: leave voucher and '
                         'trade-in lines out of every ASP and discount')
    ap.add_argument('--band', nargs=2, type=float, default=None,
                    metavar=('LO', 'HI'),
                    help='passed to the re-price: leave a line out of '
                         'every ASP and discount unless its realised '
                         'price is between LO%% and HI%% of list')
    ap.add_argument('--grace', type=int, default=None, metavar='N',
                    help='passed to the re-price: leave the launch out by '
                         'date, its written end pushed out N days')
    ap.add_argument('--vote-asp', dest='pooled', action='store_false',
                    help='passed to the re-price: one month one vote for '
                         'the ASP instead of pooling it over units')
    ap.add_argument('--drop-gifts', dest='gifts_in',
                    action='store_false',
                    help='passed to the re-price: keep units given away '
                         'out of the ordinary tallies')
    ap.add_argument('--blind', nargs='?', const='sku', default='range',
                    metavar='LEVEL',
                    help='passed to the re-price: price at the blended '
                         'rate of LEVEL (default range)')
    ap.add_argument('--quote-new', dest='quote_new',
                    action='store_true',
                    help='passed to the re-price: a launch with no group '
                         'to borrow from takes the plan\u2019s quoted '
                         'price')
    ap.add_argument('--no-blind', dest='blind', action='store_const',
                    const=None,
                    help='passed to the re-price: walk the plan-aware '
                         'ladder instead')
    ap.add_argument('--words', action='store_true',
                    help='passed to the re-price: price an unprecedented '
                         'offer day at what the plan says is on it')
    ap.add_argument('--clean-quiet', dest='clean_quiet',
                    action='store_true',
                    help='passed to the re-price: a quiet day is one with '
                         'no live offer, not one the plan wrote no '
                         'campaign name on')
    ap.add_argument('--keep', nargs='+', default=(), metavar='NAME',
                    help='passed to the re-price: leave these groups at the '
                         'GSCM price')
    ap.add_argument('--by-members', dest='by_units', action='store_false',
                    default=True,
                    help='passed to the re-price: a group answers with the '
                         'average of its products, not of its units')
    args = ap.parse_args()

    folder = Path(args.dir)
    if not folder.is_absolute():
        folder = ROOT / folder
    if not folder.is_dir():
        print(f'no {folder}')
        return 1

    ym = args.month
    if ym is not None and ym >= 100000:
        ym = ym % 10000                       # YYYYMM given, YYMM wanted
    import plan_price as PP
    gf, ym = PP.pick_month(folder, 'gscm', ym)
    if gf is None:
        print(f'no gscm_* sheet in {folder} prices that month')
        return 1

    shared = {'by_units': args.by_units, 'keep': args.keep,
              'drop_launch': args.drop_launch,
              'clean_quiet': args.clean_quiet, 'words': args.words,
              'blind': args.blind, 'gifts_in': args.gifts_in,
              'quote_new': args.quote_new,
              'use_mgroup': args.use_mgroup,
              'plan_days': args.plan_days,
              'plan_gifts': args.plan_gifts,
              'deep_plan': (args.deep_plan / 100.0 if args.deep_plan
                            else 0.0),
              'deep_takeup': args.deep_takeup / 100.0,
              'deep_in': args.deep_in,
              'pooled': args.pooled,
              'grace': args.grace,
              'band': __import__('reprice').band_of(args.band),
              'no_deals': args.no_deals, 'no_vouch': args.no_vouch,
              'floor': (args.floor / 100.0 if args.floor else None),
              'ceil': (args.ceil / 100.0 if args.ceil else None),
              'trim_in': args.trim_in,
              'learn': (args.learn / 100.0 if args.learn else None)}
    if args.scope:
        shared['scope'] = args.scope

    if args.compare:
        base = read_base(folder, ym, say=print, gf=gf)
        done = []
        for entry in args.compare:
            name, over = split_entry(entry, shared)
            print(f'\n{"=" * 72}\nre-pricing on {entry}:')
            rs, _ = analyse(folder, ym, over.pop('back', args.back),
                            args.plan, base=base, model=name, **over)
            if rs:
                done.append((entry, rs))
        if not done:
            print('no material sold that the plan also priced')
            return 1
        m = MONTHS[(ym % 100) - 1]
        print(f'\n{"=" * 72}')
        print(f'{m} {2000 + ym // 100}  \u00b7  AUD  \u00b7  order export, '
              f'Net Value (Item)  \u00b7  by {args.by}')
        print(f'{len(done[0][1]):,} material(s)')
        compare_table(args.by, done)
        tail_table(done)
        level_table(args.by, done)
        return 0

    rows, _ = analyse(folder, ym, args.back, args.plan,
                      base=read_base(folder, ym, say=print, gf=gf),
                      **shared)
    if not rows:
        print('no material sold that the plan also priced')
        return 1

    gs = group(rows, args.by)
    whole = group([dict(r, _all='all') for r in rows], '_all')[0]

    m = MONTHS[(ym % 100) - 1]
    print(f'\n{m} {2000 + ym // 100}  ·  AUD  ·  order export, '
          f'Net Value (Item)  ·  by {args.by}')
    print(f'{len(rows):,} material(s), {whole["units"]:,.0f} unit(s)\n')

    # Spelled out, because `sd` in a column of money reads as the spread of
    # the prices and it is nothing of the kind: every figure under the two
    # headings is the gap between what a material sold at and what it was
    # planned at, averaged and deviated over the materials of the group.
    w = max(14, max(len(o['name']) for o in gs) + 1)
    print('gap = the material\u2019s realised price less the price it was '
          'planned at')
    print('      so the sd is how much that gap varies model to model, '
          'not how much prices vary\n')
    print(f'{"":<{w}}{"":>7}{"":>10}{"--- gap vs GSCM ---":>22}'
          f'{"- gap vs re-priced -":>22}')
    print(f'{args.by:<{w}}{"n":>7}{"units":>10}'
          f'{"mean gap":>11}{"sd of gap":>11}'
          f'{"mean gap":>11}{"sd of gap":>11}   reading')
    # Nothing clever in the formatting: the re-priced side can be absent for
    # a whole group, so each cell is made before it is placed.
    money = lambda v, sign=True: ('-' if v is None
                                  else format(v, '+,.0f' if sign else ',.0f'))
    row = lambda o, tail='': (
        f'{o["name"][:w - 1]:<{w}}{o["n"]:>7}{o["units"]:>10,.0f}'
        + f'{money(o["g"]["mean"]):>11}{money(o["g"]["sd"], False):>11}'
        + f'{money(o["p"]["mean"] if o["p"] else None):>11}'
        + f'{money(o["p"]["sd"] if o["p"] else None, False):>11}' + tail)
    for o in gs:
        print(row(o, '   ' + says(o)))
    print('-' * (w + 72))
    print(row(dict(whole, name='all')))

    # The same two readings in per cent, because a 253 miss on a 900 phone and
    # on a 4,000 fridge are not the same miss and a column of dollars cannot
    # say so.
    print('\nthe same gap as a share of the price planned (%)\n')
    print(f'{args.by:<{w}}{"mean gap":>11}{"sd of gap":>11}'
          f'{"mean gap":>11}{"sd of gap":>11}')
    pct = lambda v, sign=True: ('-' if v is None
                                else format(v, '+.1f' if sign else '.1f'))
    prow = lambda o: (
        f'{o["name"][:w - 1]:<{w}}'
        + f'{pct(o["gp"]["mean"]):>11}{pct(o["gp"]["sd"], False):>11}'
        + f'{pct(o["pp"]["mean"] if o["pp"] else None):>11}'
        + f'{pct(o["pp"]["sd"] if o["pp"] else None, False):>11}')
    for o in gs:
        print(prow(o))
    print('-' * (w + 44))
    print(prow(dict(whole, name='all')))

    # Is the deviation the group, or is it a few rows? A deviation squares
    # its distances, so a handful of lines can carry one on their own, and
    # the answer changes what to do: a wide middle is a pricing question and
    # a narrow middle with a far-out deviation is usually a data one.
    print('\nwhere the gap vs GSCM actually sits, by units\n')
    print(f'{args.by:<{w}}{"p10":>11}{"median":>11}{"p90":>11}'
          f'{"sd":>11}   ')
    for o in gs + [dict(whole, name='all')]:
        g = o['g']
        wide = g['p90'] - g['p10']
        # Said as what it is rather than as a verdict. A row holding a
        # third of a group's units is not an outlier by weight however far
        # out it sits, so a wide p10..p90 is not proof the group is spread -
        # it is proof the units are. The suspect list below is what catches
        # the other case.
        note = ('' if not g['sd'] else
                'spread across the units'
                if wide >= 2 * g['sd'] else
                'few rows carry the sd - see --top and the list below'
                if wide < g['sd'] else '')
        print(f'{o["name"][:w - 1]:<{w}}{money(g["p10"]):>11}'
              f'{money(g["mid"]):>11}{money(g["p90"]):>11}'
              f'{money(g["sd"], False):>11}   {note}')

    # Not every large gap is a price. A line that sold a bundle under one
    # material, or a quantity in a different unit, lands here as a price
    # several times the planned one and moves a deviation more than any
    # discount could. They are listed rather than dropped: whether they are
    # wrong is not this tool's call to make silently.
    x = max(args.odd, 1.000001)
    odd = [r for r in rows
           if r['gscm'] > 0 and (r['asp'] > x * r['gscm']
                                 or r['asp'] < r['gscm'] / x)]
    if odd:
        odd.sort(key=lambda r: -abs(r['dg']) * r['units'])
        ou = sum(r['units'] for r in odd)
        print(f'\n{len(odd)} material(s) sold at over {x:g}x the planned '
              f'price or under 1/{x:g} of it, {ou:,.0f} unit(s) '
              f'({ou / whole["units"] * 100:.1f}% of the month).')
        print('  These move a deviation more than any discount can. A '
              'bundle booked under one material, or a quantity')
        print('  in a different unit, looks exactly like this - worth '
              'checking before reading the spread above.')
        print(f'  {"material":<24}{args.by:<14}{"units":>8}{"ASP":>9}'
              f'{"planned":>9}{"x plan":>8}')
        for r in odd[:12]:
            print(f'  {r["code"][:23]:<24}{r[args.by][:13]:<14}'
                  f'{r["units"]:>8,.0f}{r["asp"]:>9,.0f}{r["gscm"]:>9,.0f}'
                  f'{r["asp"] / r["gscm"]:>8.1f}')
        keep = [r for r in rows if r not in odd]
        if keep:
            k = spread(keep, 'units', 'dg')
            print(f'\n  without them: mean gap {k["mean"]:+,.0f}, '
                  f'sd of gap {k["sd"]:,.0f} '
                  f'(was {whole["g"]["mean"]:+,.0f} / '
                  f'{whole["g"]["sd"]:,.0f})')

    # Which rung of the ladder the money is going wrong on. A re-price that
    # improves most of the book and ruins one part of it is usually not wrong
    # everywhere by a little - it is wrong on one way of arriving at a price,
    # and that way is concentrated somewhere.
    if any(r['how'] for r in rows):
        pot = {}
        for r in rows:
            if r['dr'] is None:
                continue
            t = pot.setdefault(r['how'] or '(none)',
                               {'n': 0, 'q': 0.0, 'g': 0.0, 'r': 0.0,
                                'rows': []})
            t['n'] += 1
            t['q'] += r['units']
            t['g'] += r['dg'] * r['units']
            t['r'] += r['dr'] * r['units']
            t['rows'].append(r)
        print('\nthe same error, by how the re-price arrived at a price\n')
        print(f'{"how":<10}{"skus":>6}{"units":>9}'
              f'{"sum vs GSCM":>14}{"sum vs new":>14}'
              f'{"sd vs new":>11}')
        for k in sorted(pot, key=lambda k: -abs(pot[k]['r'])):
            t = pot[k]
            sd = spread(t['rows'], 'units', 'dr')['sd']
            print(f'{k:<10}{t["n"]:>6}{t["q"]:>9,.0f}'
                  f'{t["g"]:>+14,.0f}{t["r"]:>+14,.0f}{sd:>11,.0f}')
        print('\n  new  = no history of its own, priced off the nearest '
              'product. A large, one-sided')
        print('         figure here is a launch inheriting the discount of '
              'the model it replaces.')

    if args.top:
        # What is making the spread. A division's deviation is a property of
        # its models, and naming them is the difference between knowing the
        # plan is inconsistent and being able to do something about it.
        far = []
        for o in gs:
            for r in o['rows']:
                far.append((abs(r['dg'] - o['g']['mean']) * r['units'],
                            o['name'], r))
        far.sort(key=lambda t: -t[0])
        print(f'\nthe {min(args.top, len(far))} materials furthest from '
              f'their own {args.by}’s mean:')
        print(f'  {"material":<24}{args.by:<14}{"units":>8}{"ASP":>9}'
              f'{"GSCM":>9}{"vs GSCM":>10}{"re-priced":>11}{"vs it":>9}')
        for _, g, r in far[:args.top]:
            rep = format(r['rep'], ',.0f') if r['rep'] else '-'
            dr = format(r['dr'], '+,.0f') if r['dr'] is not None else '-'
            print(f'  {r["code"][:23]:<24}{g[:13]:<14}{r["units"]:>8,.0f}'
                  f'{r["asp"]:>9,.0f}{r["gscm"]:>9,.0f}{r["dg"]:>+10,.0f}'
                  f'{rep:>11}{dr:>9}')

    if args.out:
        out = Path(args.out)
        if not out.is_absolute():
            out = ROOT / out
        out.parent.mkdir(parents=True, exist_ok=True)
        with out.open('w', newline='', encoding='utf-8-sig') as fh:
            w2 = csv.writer(fh)
            w2.writerow(['Material', 'Biz', 'Div 1', 'Div 2', 'Div 3',
                         'Units', 'Order Value', 'ASP', 'GSCM price',
                         'vs GSCM', 'vs GSCM %', 'Re-priced', 'vs re-priced',
                         'vs re-priced %', 'How', 'Borrowed from'])
            for r in sorted(rows, key=lambda r: r['dg'] * r['units']):
                w2.writerow([r['code'], r['biz'], r['div1'], r['div2'],
                             r['div3'],
                             round(r['units']), round(r['value']),
                             round(r['asp'], 2), round(r['gscm'], 2),
                             round(r['dg'], 2), round(r['dgp'], 2),
                             round(r['rep'], 2) if r['rep'] else '',
                             round(r['dr'], 2) if r['dr'] is not None else '',
                             round(r['drp'], 2) if r['drp'] is not None
                             else '',
                             r['how'], r['from']])
        print(f'\n-> {out}  ({len(rows):,} row(s))')
    return 0


if __name__ == '__main__':
    sys.exit(main())
