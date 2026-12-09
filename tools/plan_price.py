#!/usr/bin/env python3
"""The price the month was planned at, material by material.

    py tools\\plan_price.py                    # what it reads and what it holds
    py tools\\plan_price.py --month 2610
    py tools\\plan_price.py --top 20           # the biggest lines of the plan

The GSCM sheet is the month's plan at material level: how many of each code
the month is meant to sell and at what price, in AUD and in USD. Its amounts
add up to the same month target the Blue File sets, so it is the same plan
read one level further down - which is what makes it worth having, because a
target by product group cannot say whether a division is behind on units or on
price.

What this reads out of it is the **price**: one planned price per material,
with the planned units and amount beside it. The page then compares that price
with what the material actually sold for, so the question "we expected $241,
what did we get" has an answer per material and, added up, per division.

A row is one material for one account (E-STORE, E-STORE_B2B). The price is the
material's and is the same on every one of its rows; the units and the amounts
are the account's and are added together.

Only the standard library, like the rest of the tools.
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from rawdata import (MONTHS, find, parse_number,                   # noqa: E402
                     norm_stem, pick_file, pick_series, read_any)

ROOT = Path(__file__).resolve().parent.parent

# The material code. The sheet calls it Item; the order export calls the same
# thing Material, and the two are the same string.
CODE = ('Item', 'Material', 'Material Code', 'SKU', 'Model')
# The chain the sheet carries itself. The page does not use it to place a row -
# it has its own product master for that - but a planned code that never sold
# is only ever seen here, and without this it could not be named.
# Which account a row is for. The sheet plans a material separately for the
# consumer store and the B2B one, at one shared price, and the split of the
# units between them is the only place the plan says how much of the month is
# expected to go out at the deeper B2B discount.
ACCOUNT = ('Account', 'Sales Org', 'Channel')
B2B = 'B2B'
CHAIN = (('Biz', ('Biz', 'Business', 'Business Unit')),
         ('Div 1', ('DIV 1', 'Div 1', 'Div1', 'Division 1')),
         ('Div 2', ('DIV 2', 'Div 2', 'Div2', 'Division 2')),
         ('Div 3', ('Product Group', 'Prod_group', 'Product Grp', 'Category')),
         ('Material Group', ('Material Group', 'Mat Group', 'MatGroup',
                             'Material_Group', 'Mat_Group', 'Material Grp',
                             'Matl Group', 'Material group')))


def columns(head: list[str], ym: int) -> dict:
    """Where the month's figures are, by the month's own name in the header.

    The sheet holds three months side by side and names each column after its
    month, so October is read out of the Oct columns and nothing else.

    The quantity column is spelled `Oct Targer Qty` in one file as it came
    and plainly `Sep Qty` in another; every spelling is accepted rather
    than one of them being corrected in a copy of the data, which would
    leave two files to keep. `find` matches exactly once case, spaces and
    punctuation are taken out, so a spelling that is not listed here is
    simply not found - and a missing quantity column is silent, because
    the month is readable without one.
    """
    m = MONTHS[(ym % 100) - 1]
    up = m.upper()
    return {
        'code': find(head, *CODE),
        'aud': find(head, f'{m} Price(AUD)', f'{m} Price (AUD)',
                    f'{up} PRICE(AUD)'),
        'usd': find(head, f'{m} Price(USD)', f'{m} Price (USD)',
                    f'{up} PRICE(USD)'),
        'qty': find(head, f'{m} Targer Qty', f'{m} Target Qty',
                    f'{m} Tgt Qty', f'{m} Qty', f'{up} QTY',
                    # The estimate-price request names its quantity
                    # `Dec_byAccount` and splits the material across one
                    # row an account, which is where the B2B share comes
                    # from. It carries no price column at all.
                    f'{m}_byAccount', f'{up}_BYACCOUNT'),
        'amt_aud': find(head, f'{up}(AUD)', f'{m}(AUD)',
                        f'{m} Target Amt(AUD)'),
        'amt_usd': find(head, f'{up}(USD)', f'{m}(USD)',
                        f'{m} Target Amt(USD)'),
    }


def read_plan(path: Path, ym: int, say=print,
              keep_unplanned: bool = False) -> dict | None:
    """{'ym', 'file', 'items': {code: {...}}} or None if the month is not in it.

    An item carries its planned price in both currencies, its planned units
    and its planned amount in both currencies, and the chain the sheet gives
    it. The price is taken as written; where the sheet has no price column the
    amount over the units is used instead and the run says so.
    """
    body, info = read_any(path)
    if not body:
        say(f'  {path.name} is empty')
        return None
    head = [h.strip() for h in body[0]]
    at = columns(head, ym)
    m = MONTHS[(ym % 100) - 1]
    if at['code'] is None:
        say(f'  {path.name}: no material column - it has '
            + ', '.join(h for h in head if h)[:160])
        return None
    priced = at['aud'] is not None or at['amt_aud'] is not None
    if not priced and at['qty'] is None:
        say(f'  {path.name}: nothing for {m} in it - the columns are '
            + ', '.join(h for h in head if h)[:160])
        return None
    if not priced:
        # Readable, but with no price of its own. Everything that reads
        # the sheet's price - the baseline to compare against, and the
        # price a material keeps when nothing else can answer - has to
        # know, or it reads nought and calls it a price.
        say(f'  {path.name}: no {m} price column, only a quantity. The '
            'list price comes off the promotion plan; the sheet has no '
            'baseline for this month and no price to fall back on')
    ch = {name: find(head, *names) for name, names in CHAIN}
    acc = find(head, *ACCOUNT)
    derived = at['aud'] is None or at['usd'] is None
    if at['qty'] is None and at['amt_aud'] is None:
        # Not fatal - the month is readable from its price column alone -
        # but everything downstream that weighs a material by how much of
        # it the plan expects reads nought instead, and says nothing. The
        # planned-quantity total, and the B2B share each material is
        # priced at, both come from here.
        say(f'  {path.name}: no {m} quantity column, so planned units are '
            'nought - the header has '
            + ', '.join(h for h in head if h)[:120])

    def num_at(r, i):
        return (0.0 if i is None or i >= len(r)
                else (parse_number(r[i]) or 0.0))

    items: dict = {}
    spelt: dict = {}
    clash: list = []
    rows = 0
    merged = 0
    for r in body[1:]:
        raw = (r[at['code']].strip() if at['code'] < len(r) else '')
        if not raw:
            continue
        # **One row per material.** The sheet plans a material more than
        # once - once an account, and sometimes under two spellings of
        # the same code - and re-pricing it twice gives two answers to
        # one question and two rows in the output for one product. The
        # key is the code with case and punctuation taken out, so
        # `SM-S741B/XSA` and `SM-S741BXSA` are one material; the first
        # spelling seen is the one reported.
        code = re.sub(r'[^0-9A-Z]', '', raw.upper())
        if code in items:
            merged += 1
            # The sheet quotes one price per material across its
            # accounts, so the second line should agree. Where it does
            # not, the first is kept and the run says so rather than
            # choosing in silence.
            was, now = items[code]['aud'], num_at(r, at['aud'])
            if was and now and abs(was - now) > 0.005:
                clash.append(f'{raw.strip()} {was:,.2f}/{now:,.2f}')
        else:
            spelt[code] = raw.strip().upper()
        num = lambda i: num_at(r, i)
        q = num(at['qty'])
        aa, au = num(at['amt_aud']), num(at['amt_usd'])
        it = items.get(code)
        if it is None:
            it = items[code] = {
                'qty': 0.0, 'qty_b2b': 0.0, 'amt_aud': 0.0, 'amt_usd': 0.0,
                'aud': num(at['aud']), 'usd': num(at['usd']),
                'chain': [(r[i].strip() if i is not None and i < len(r) else '')
                          for i in ch.values()],
            }
        if acc is not None and acc < len(r) and B2B in str(r[acc]).upper():
            it['qty_b2b'] += q
        it['qty'] += q
        it['amt_aud'] += aa
        it['amt_usd'] += au
        rows += 1
    items = {spelt[k]: v for k, v in items.items()}

    # A price column rounded to the dollar is still the price that was planned
    # with, so it is the one used. Only where there is no price column at all
    # is one worked out, and then it is said out loud: an amount over a
    # quantity is an average and not a price list.
    if merged:
        say(f'  {merged:,} row(s) were a second line for a material '
            f'already seen - {len(items):,} material(s) after merging, '
            'one row each')
    if clash:
        say(f'  {len(clash):,} of them quote a different price from the '
            'line they merged into; the first is kept: '
            + ', '.join(clash[:6]))
    short = 0
    for code, it in items.items():
        for cur, amt in (('aud', 'amt_aud'), ('usd', 'amt_usd')):
            if not it[cur]:
                it[cur] = (it[amt] / it['qty']) if it['qty'] else 0.0
                short += 1
    for v in items.values():
        # **None, not nought.** A material with no planned units that
        # month has no B2B share, and nought would be read as "all of it
        # is consumer" - a correction, made out of an absence. Everything
        # downstream already skips a `None`.
        v['b2b'] = (v['qty_b2b'] / v['qty']) if v['qty'] else None
        v['priced'] = priced
    if not keep_unplanned:
        items = {k: v for k, v in items.items()
                 if v['qty'] or v['amt_aud']}
    else:
        blank = sum(1 for v in items.values()
                    if not (v['qty'] or v['amt_aud']))
        if blank:
            say(f'  {blank:,} material(s) have no {m} quantity and are '
                'priced all the same - the price does not come from the '
                'quantity, only the B2B share does, and that is left off '
                'for them')
    if acc is not None:
        tq = sum(v['qty'] for v in items.values())
        tb = sum(v['qty_b2b'] for v in items.values())
        if tq:
            say(f'  {tb / tq * 100:.1f}% of the planned units are B2B')
    say(f'  {path.name}: {rows:,} row(s), {len(items):,} material(s) for {m}, '
        f'{sum(v["qty"] for v in items.values()):,.0f} unit(s), '
        f'{sum(v["amt_aud"] for v in items.values()):,.0f} AUD / '
        f'{sum(v["amt_usd"] for v in items.values()):,.0f} USD')
    if derived or short:
        say(f'  {short} price(s) worked out as the amount over the units - '
            'the sheet has no price column for them')
    return {'ym': ym, 'file': path.name, 'items': items,
            'priced': priced}


def find_plan(folder: Path, stem: str = 'gscm'):
    return pick_file(folder, stem)


def months_in(path: Path) -> list:
    """Every month this sheet can be read for, oldest first.

    The same test `read_plan` makes: a price column **or** an amount column.
    A sheet that names its November `NOV(AUD)` and nothing else has no price
    list, but it has an amount and a quantity, and the price comes out of
    those - `read_plan` says so when it does it. Asking only for the price
    column here would have hidden such a month from the picker while the
    reader was perfectly able to read it.
    """
    try:
        body, _ = read_any(path)
    except (ValueError, OSError):
        return []
    head = [h.strip() for h in (body[0] if body else [])]
    out = []
    for i in range(1, 13):
        at = columns(head, 2600 + i)
        # A **quantity** column is enough to say the month is in the
        # sheet. It is not enough to price it - there is no list price
        # in a quantity - but the list price comes off the promotion
        # plan, and what the sheet is needed for is the material list,
        # the chain and the B2B split. Refusing such a month here hid
        # six months of a seven-month forecast behind one log line.
        if (at['aud'] is not None or at['amt_aud'] is not None
                or at['qty'] is not None):
            out.append(2600 + i)
    return out


def pick_month(folder: Path, stem: str = 'gscm', ym: int | None = None,
               say=print) -> tuple:
    """(the sheet that prices this month, the month), or (None, None).

    The folder holds a sheet a month now - GSCM_Oct beside GSCM_Nov - and
    one of them has the month being priced and the other does not. Taking
    whichever the name sorts first and failing on its missing column is a
    run lost to a file that was never the right one, so the series is
    walked and the first sheet that actually carries the month answers.

    With no month asked for, the **newest** month any of them carries. It
    used to be the lowest month number in whichever sheet turned up, which
    was the right answer only while the folder held one sheet and that
    sheet held one month: `have[0]` on a sheet of Oct, Nov and Dec is
    October, which is the month least likely to be the one wanted.
    """
    if ym is not None and ym >= 100000:
        ym %= 10000                      # YYYYMM given, the sheets are YYMM
    files = pick_series(folder, stem)
    if not files:
        say(f'  no {stem}_* file in {folder}')
        return None, None
    have = {}
    for path in files:
        for m in months_in(path):
            # A sheet whose name says this month answers for it ahead of one
            # that merely carries a column for it: GSCM_Nov holds all twelve
            # months of the year plan, and October belongs to GSCM_Oct.
            named = MONTHS[(m % 100) - 1].lower() in norm_stem(path.stem)
            if m not in have or (named and not have[m][1]):
                have[m] = (path, named)
    have = {m: f for m, (f, _) in have.items()}
    if not have:
        say(f'  no {stem}_* file has a month column: '
            + ', '.join(p.name for p in files))
        return None, None
    if ym is None:
        # The file name says which month it is for, and it is right where
        # "the newest column" is not: GSCM_Nov carries all twelve months of
        # the year plan, so the newest is December and the lowest is
        # January, and the month being traded is in the name.
        named = [(m, f) for m, f in have.items()
                 if MONTHS[(m % 100) - 1].lower() in norm_stem(f.stem)]
        if named:
            ym = max(m for m, _ in named)
            if len(have) > 1:
                say(f'  {have[ym].name} prices {len(have)} month(s); its '
                    f'name says {MONTHS[(ym % 100) - 1]}, so that is the one. '
                    '--month picks another')
            return have[ym], ym
        ym = max(have)
        if len(have) > 1:
            say(f'  {len(have)} month(s) priced in {len(files)} sheet(s): '
                + ', '.join(f'{MONTHS[(m % 100) - 1]} ({have[m].name})'
                            for m in sorted(have))
                + f' - taking {MONTHS[(ym % 100) - 1]}, the newest. --month '
                'picks another')
        return have[ym], ym
    if ym not in have:
        # **A column says the month and not the year.** `Jan_byAccount`
        # is January, and which January is not in the sheet anywhere;
        # `months_in` has to put it in some year and puts it in this
        # one. So a sheet asked for January 2027 looks as though it has
        # nothing, while `read_plan` - which reads the column by its
        # month name alone - would read it perfectly.
        #
        # So the month is matched on its own where the year did not
        # match, and the assumption is said out loud rather than made
        # quietly. A sheet that carries the same month twice is not
        # resolved this way, because then the year is a real question.
        same = [m for m in have if m % 100 == ym % 100]
        if len(same) == 1:
            f = have[same[0]]
            say(f'  {f.name} has a {MONTHS[(ym % 100) - 1]} column with no '
                f'year on it, and 20{ym // 100:02d} was asked for - taking '
                'it as that year')
            return f, ym
        say(f'  no {stem}_* sheet prices {MONTHS[(ym % 100) - 1]} - '
            + ', '.join(f'{MONTHS[(m % 100) - 1]} is in {have[m].name}'
                        for m in sorted(have)))
        return None, ym
    return have[ym], ym


def payload(plan: dict) -> dict:
    """The page's own shape: one short list per material, to keep it small.

    [price AUD, price USD, planned units, planned AUD, planned USD] - and the
    chain only where the material would otherwise have no name on the page.
    """
    r2 = lambda v: round(v, 2)
    return {
        'ym': plan['ym'], 'file': plan['file'],
        'items': {k: [r2(v['aud']), r2(v['usd']), round(v['qty']),
                      round(v['amt_aud']), round(v['amt_usd'])]
                  for k, v in plan['items'].items()},
        'chain': {k: v['chain'] for k, v in plan['items'].items()},
    }


def main() -> int:
    ap = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--dir', default='rawdata')
    ap.add_argument('--plan', default='gscm', metavar='STEM',
                    help='the sheet, by name or prefix (default gscm)')
    ap.add_argument('--month', type=int, default=None, metavar='YYMM',
                    help='which month of it to read (default the newest it '
                         'has a price column for)')
    ap.add_argument('--top', type=int, default=0, metavar='N',
                    help='also list the N biggest materials of the plan')
    args = ap.parse_args()

    folder = Path(args.dir)
    if not folder.is_absolute():
        folder = ROOT / folder
    # Through the picker, so a folder holding GSCM_Oct beside GSCM_Nov
    # reads the month out of the sheet that prices it rather than out of
    # whichever one the folder lists first.
    path, found = pick_month(folder, args.plan, args.month)
    if path is None:
        if found is None:
            print(f'no {args.plan}_* file in {folder.resolve()}')
        return 1
    print(f'reading {folder}')

    # `pick_month` has already resolved and normalised it, and said which
    # sheet and month it settled on.
    plan = read_plan(path, found)
    if plan is None:
        return 1
    if args.top:
        rows = sorted(plan['items'].items(),
                      key=lambda kv: -kv[1]['amt_aud'])[:args.top]
        print(f'\nthe {len(rows)} biggest of the plan:')
        print(f'  {"material":<22}{"units":>8}{"AUD":>12}'
              f'{"price":>10}   division')
        for code, v in rows:
            print(f'  {code:<22}{v["qty"]:>8,.0f}{v["amt_aud"]:>12,.0f}'
                  f'{v["aud"]:>10,.0f}   '
                  + ' / '.join(x for x in v['chain'][:3] if x))
    return 0


if __name__ == '__main__':
    sys.exit(main())
