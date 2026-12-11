#!/usr/bin/env python3
"""Several months of re-priced forecast, side by side in one sheet.

`reprice` answers for one month. A forecast is a run of them, and the run
is not just a loop: the months past the next one have no history of their
own, so they all read the **same** window - the last months there is data
for - and differ only in the plan each is priced under and in the list
price the sheet carries for it.

Which model each month gets is the other half. A month whose promotion
plan is written out in detail can be priced off the plan, campaign by
campaign, because the plan is a real description of what will be run. A
month six out cannot: the plan is a sketch or is blank, and pricing off a
blank plan reads as "no promotion at all", which is the one thing that is
certainly wrong. Those months are priced blind - at what the product
fetched across promoted and quiet days alike - which asks the plan
nothing. `--with-plan` names the months that get the first treatment.

  py tools\\forecast.py --months 2612 2701 2702 2703 2704 2705 2706 \\
     --history-to 2611 --with-plan 2612 --out docs\\forecast.csv
"""
from __future__ import annotations

import argparse
import collections
import csv
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import plan_price as PP                                        # noqa: E402
import promo_match as PM                                       # noqa: E402
import reprice as RP                                           # noqa: E402
from rawdata import norm_stem, pick_series                     # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
SKIPPED: list = []
# Which gscm sheet answered for each month. The folder holds several and
# they do not all carry the same columns - one may price a month while
# another only counts it - so two months of one forecast can come off two
# different sheets and behave differently for reasons nothing on the page
# explains. Said per month, in the summary, where it cannot be missed.
SOURCE: dict = {}
# Every material the sheet asks about, whether anything could price it or
# not. The rows used to be built from what came back priced, so a material
# nothing could answer for had no row at all and simply vanished - and a
# sheet of 671 rows against a request for 866 looks like a sheet, not like
# a shortfall. The request is the row set; a price is a cell in it.
UNIVERSE: dict = {}
MON = ('Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun',
       'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec')


def one_sheet(folder: Path, months, stem: str, say=print) -> str:
    """The one gscm sheet this forecast reads, by name. No scoring.

    The folder keeps every sheet ever put in it, and the pickers in this
    codebase all score the candidates somehow - most months covered,
    newest, first found. Every one of those scores has at some point
    chosen a sheet left over from last month's back-test, put its
    material list into the forecast and its own prices through the
    `kept` rung, and the only sign was a column of round numbers.

    So there is no score. The sheet is the one whose **name** carries
    the first month asked for - `GSCM_Dec_*` for a run that starts in
    December - and if that is not exactly one sheet the run stops and
    says what it found. Guessing is what caused this.
    """
    if stem and stem.lower() != 'gscm':
        return stem
    if not months:
        return stem or 'gscm'
    first = MON[(months[0] % 100) - 1]
    found = pick_series(folder, 'gscm')
    hits = [f for f in found if first.lower() in norm_stem(f.stem)]
    if len(hits) == 1:
        say(f'  reading every month from {hits[0].name} - its name '
            f'carries {first}, the first month asked for')
        rest = [f.name for f in found if f is not hits[0]]
        if rest:
            say(f'    and nothing from: {", ".join(rest[:5])}'
                + (f' ... and {len(rest) - 5:,} more' if len(rest) > 5
                   else ''))
        return hits[0].stem
    if not hits:
        raise SystemExit(
            f'no gscm sheet is named for {first}, the first month asked '
            f'for. The folder has: {", ".join(f.name for f in found)}. '
            'Name one with --gscm')
    raise SystemExit(
        f'{len(hits)} gscm sheets are named for {first}: '
        + ', '.join(f.name for f in hits)
        + '. Name one with --gscm')


MIN_PREFIX = 6


def _run(a: str, b: str) -> int:
    """How many characters two material codes share from the left."""
    i = 0
    for x, y in zip(a, b):
        if x != y:
            break
        i += 1
    return i


def fill_blanks(kept: dict, chain: dict, folder: Path = None,
                say=print) -> int:
    """Give every material a price in every month, and say how.

    The ladder inside `reprice` can run out: no list price, no ASP of its
    own, and no group whose rate it may borrow. That is an honest answer
    to "what does the window say about this product" and a useless one to
    "what should we charge for it", which is the question the sheet is
    for. A blank cell is not a cautious number, it is a cell somebody has
    to fill by hand anyway.

    So the blanks are filled here, after the pricing, from the nearest
    thing there is - and each one is marked with what was used, because a
    filled cell and a measured one are not the same and the sheet should
    not pretend otherwise. In order:

      0 **its own selling price in the monthly price list.** The
        product's own number beats any neighbour's, and copying a
        sibling's price while its own sat unread in ZRCOS is the one
        thing this step must not do: AR40H09C1AMNSA and ...XSA are the
        same unit in two trims and the file prices them separately.
      1 the same material in another month - the same product, and the
        price barely moves month to month
      2 the material whose **code** runs alongside it longest, among
        those priced that month: EF-WS952CBEGWW and EF-WS952CWEGWW are
        one product in two finishes
      3 the median of its Div 3, then its Div 1 - a category level, which
        is weak, but a category's middle is the right order of magnitude
      4 the month's own median, which says only "a product of this book"
    """
    filled = 0
    how = collections.Counter()
    # Which of the filled ones the price list does not carry. A cell
    # filled from a neighbour when the product's own price was sitting
    # in the file is a bug; one filled because the file does not have
    # the product is a gap in the file. The two look identical in the
    # sheet and are fixed in different places.
    absent: dict = {}
    for ym, out in kept.items():
        spare = (RP.price_list(folder, (2000 + ym // 100) * 100 + ym % 100,
                               say=lambda *a: None)
                 if folder is not None else {})
        if not out:
            continue
        priced = sorted(out)
        mid_all = sorted(v['price'] for v in out.values())
        by_lvl: dict = {}
        for code, v in out.items():
            ch = chain.get(code) or []
            for at in (3, 1):                      # Div 3, then Div 1
                name = (ch[at].strip() if len(ch) > at else '')
                if name:
                    by_lvl.setdefault((at, name), []).append(v['price'])
        for code in chain:
            if code in out:
                continue
            got = why = None
            v0 = spare.get(PM.code_norm(code))     # 0 its own selling price
            if v0:
                got, why = v0, 'its own price in the price list'
            elif spare:
                absent.setdefault(ym, []).append(code)
            for other, o in kept.items():          # 1 another month
                if got is not None:
                    break
                if other != ym and code in o:
                    got, why = o[code]['price'], f'the same SKU in {tag(other)}'
                    break
            if got is None:                        # 2 the nearest code
                best, run = None, 0
                for c in priced:
                    r = _run(code, c)
                    if r > run:
                        best, run = c, r
                if best is not None and run >= MIN_PREFIX:
                    got, why = out[best]['price'], f'nearest code {best}'
            if got is None:                        # 3 its category
                ch = chain.get(code) or []
                for at, label in ((3, 'Div 3'), (1, 'Div 1')):
                    name = (ch[at].strip() if len(ch) > at else '')
                    vals = sorted(by_lvl.get((at, name)) or [])
                    if vals:
                        got, why = vals[len(vals) // 2], f'its {label} median'
                        break
            if got is None and mid_all:            # 4 the book
                got, why = mid_all[len(mid_all) // 2], 'the month\u2019s median'
            if got is None:
                continue
            out[code] = {'price': got, 'gscm': 0.0, 'qty': 0.0, 'rrp': None,
                         'how': 'filled', 'rung': why, 'chain':
                         chain.get(code) or [], 'filled': True}
            filled += 1
            how[why.split(' ')[0] if why.startswith('nearest')
                else why] += 1
    if filled:
        say(f'\n  {filled:,} blank cell(s) filled, because a blank is a '
            'cell somebody fills by hand anyway.\n  --detail marks each '
            'one: `how` reads `filled` and `rung` says what was used.')
        for why, cnt in how.most_common(6):
            say(f'    {cnt:>6,}  {why}')
    for ym, codes in absent.items():
        say(f'\n  {len(codes):,} of them are NOT in the monthly price '
            f'list for {tag(ym)}. That is a gap in the file, not in the\n'
            '  model - their own price cannot be used because it is not '
            'there. A few:')
        say(f'    {", ".join(sorted(codes)[:8])}'
            + (f' ... and {len(codes) - 8:,} more' if len(codes) > 8
               else ''))
        break
    return filled


def parse_shift(items) -> dict:
    """`MX=-7.1` -> {'MX': -7.1}. `all=` sets the fallback."""
    out = {}
    for it in items or ():
        if '=' not in it:
            raise SystemExit(f'--shift wants NAME=PCT, not {it!r}')
        name, pct = it.split('=', 1)
        try:
            out[name.strip().upper()] = float(pct)
        except ValueError:
            raise SystemExit(f'--shift {it!r}: {pct!r} is not a number')
    return out


def shift_for(chain, shifts: dict) -> float:
    """The correction for a product, by the first of its names that has one.

    Matched narrowest first - the chain runs Biz, Div 1, Div 2, Div 3,
    Material Group - so a correction named at Div 3 beats one named at the
    division it sits in. `all` is the fallback.
    """
    for c in reversed(list(chain or ())):
        got = shifts.get((c or '').strip().upper())
        if got is not None:
            return got
    return shifts.get('ALL', 0.0)


def tag(ym: int) -> str:
    """2701 -> `Jan 27`, the spelling a column header wants."""
    return f'{MON[(ym % 100) - 1]} {ym // 100 % 100:02d}'


HOW = {'plan': 'priced off its own plan, campaign by campaign',
       'rough': 'priced off the plan on the days it says something, '
                'blended on the rest',
       'blind': 'priced blind, the plan is not asked'}


def one(folder: Path, ym: int, back: int, plan_stems, mode: str,
        history_to: int | None, say, **kw) -> dict | None:
    """One month, or None where the sheet does not price it."""
    full = (2000 + ym // 100) * 100 + ym % 100
    say(f'\n{"=" * 70}\n{tag(ym)}  -  {HOW[mode]}\n{"=" * 70}')
    gf, _ = PP.pick_month(folder, kw.get('gscm') or 'gscm', ym,
                          say=lambda *a: None)
    if gf is not None:
        SOURCE[ym] = gf.name
        asked = PP.read_plan(gf, ym, say=lambda *a: None,
                             keep_unplanned=True)
        for code, it in ((asked or {}).get('items') or {}).items():
            UNIVERSE.setdefault(code, (it.get('chain') or []) + [''] * 4)
    kw.pop('blind', None)
    try:
        return RP.reprice(folder, full, back, plan_stems, say=say,
                          history_to=history_to,
                          blind=(None if mode == 'plan'
                                 else kw.pop('_blind', 'sku')),
                          plan_days=(mode == 'rough'), **kw)
    except SystemExit as e:
        # A month the sheet has no column for is a month not to price, not
        # a run to lose - the later months are still worth having. It is
        # said again at the end, because one line inside seven months of
        # log is a line nobody sees, and a forecast silently missing six
        # of its seven months looks exactly like a forecast.
        say(f'  ! {tag(ym)} skipped: {e}')
        SKIPPED.append((ym, str(e)))
        return None


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--months', nargs='+', type=int, required=True,
                    metavar='YYMM', help='the months to price, in order')
    ap.add_argument('--history-to', type=int, default=None, metavar='YYMM',
                    help='the last month there is data for. Every month is '
                         'priced off the --back months ending here')
    ap.add_argument('--with-plan', nargs='*', type=int, default=(),
                    metavar='YYMM',
                    help='the months whose promotion plan is detailed '
                         'enough to price every day off')
    ap.add_argument('--rough-plan', nargs='*', default=(), metavar='YYMM',
                    help='the months whose plan has real rules in it but '
                         'no detail: the days it names are priced off it '
                         'and the rest take the blended rate. `all` means '
                         'every month not in --with-plan')
    ap.add_argument('--back', type=int, default=6, metavar='N')
    ap.add_argument('--plan', nargs='+', default=list(PM.PLAN_STEMS),
                    metavar='STEM')
    ap.add_argument('--folder', default='rawdata')
    ap.add_argument('--out', default='docs/forecast.csv', metavar='FILE')
    ap.add_argument('--floor', type=float, default=30.0, metavar='PCT')
    ap.add_argument('--ceil', type=float, default=0.0, metavar='PCT')
    ap.add_argument('--words', action='store_true',
                    help='where the plan names a campaign nothing has ever '
                         'run and states what comes off, use what it '
                         'states. The rung a never-seen event needs: the '
                         'window ends in November and has no Boxing Day in '
                         'it, so nothing measured can price one')
    ap.add_argument('--keep-clearance', dest='clearance',
                    action='store_false',
                    help='leave a product\u2019s past clearances in the '
                         'window even where the month being priced runs '
                         'none. On by default, the window loses them - '
                         'which is the one way the month\u2019s own plan '
                         'reaches the discount under --blind, and so the '
                         'one thing that can make two months differ')
    ap.add_argument('--blind', default='range',
                    choices=('sku', 'range', 'mgroup', 'div3', 'div1'),
                    help='where the borrowing starts for a month priced '
                         'blind. `sku` asks the product\u2019s own record '
                         'first, which is the order the ladder is meant '
                         'to run in; `range` skips it and starts at the '
                         'model family')
    ap.add_argument('--own-first', dest='own_last',
                    action='store_false',
                    help='put the product\u2019s own ASP and price-list price below\n'
                         '                         the groups - the order the model was measured in')
    ap.add_argument('--list-first', dest='plan_first',
                    action='store_false',
                    help='read the plan\u2019s RRP before the monthly price list')
    ap.add_argument('--own-line-rrp', dest='rrp_family',
                    action='store_false',
                    help='let a product take a sibling\u2019s list price where '
                         'the plan has no line of its own')
    ap.add_argument('--no-rrp-guess', dest='rrp_guess',
                    action='store_false',
                    help='where the plan has no RRP, take the highest of '
                         'whatever other prices the line quotes instead '
                         'of going to the monthly price list')
    ap.add_argument('--sheet-levels', action='store_true',
                    help='for a code the product master does not have, take Div 3 / '
                         'Div 1 / Biz off the sheet\u2019s own chain')
    ap.add_argument('--gscm', default='gscm', metavar='STEM',
                    help='which GSCM sheet to read, by the start of its '
                         'file name - `--gscm gscm_dec` pins every month '
                         'to GSCM_Dec_*')
    ap.add_argument('--planned-only', dest='price_unplanned',
                    action='store_false',
                    help='leave a month blank for a material the sheet '
                         'plans no units of. By default it is priced all '
                         'the same - the price does not come from the '
                         'quantity')
    ap.add_argument('--no-fill', dest='fill', action='store_false',
                    help='leave a cell blank where nothing could price '
                         'it, instead of filling it from the nearest '
                         'thing there is and marking it')
    ap.add_argument('--new-from', default='sheet',
                    choices=('sheet', 'asp', 'rate'),
                    help='what to do for a material with no list price '
                         'and no ASP of its own. `sheet` keeps the GSCM '
                         'price, which a quantity-only sheet does not '
                         'have - so the material comes out blank. `asp` '
                         'prices it off the nearest product that has '
                         'sold: same range, else same material group, '
                         'else same Div 3. It was measured worse than '
                         'keeping the sheet price, and where there is no '
                         'sheet price to keep the comparison is against '
                         'a blank instead')
    ap.add_argument('--only', nargs='+', default=(), metavar='CODE',
                    help='keep only these materials in the sheet and in '
                         'the summary. The whole month is still priced - '
                         'a group rate is read off every product that '
                         'has one - so a few codes come out at exactly '
                         'the price they would in a full run')
    ap.add_argument('--detail', action='store_true',
                    help='add the working beside each month\u2019s price - '
                         'the raw price before any --shift, the planned '
                         'quantity, the sheet\u2019s own price, how the '
                         'price was reached and which rung of the ladder '
                         'answered. Without it the sheet is one column a '
                         'month')
    ap.add_argument('--shift', nargs='+', default=(), metavar='NAME=PCT',
                    help='a hand correction to the level, per group: '
                         '`--shift MX=-7.1 VD=-9.4 all=-6` multiplies MX '
                         'prices by 0.929 and so on. The model has the '
                         'shape right and the level wrong, and the level '
                         'is the part a person judges - read the figures '
                         'off price_spread\u2019s level table on a month '
                         'that has already happened. The raw price is kept '
                         'in the sheet beside the corrected one')
    ap.add_argument('--model', default='rrp',
                    choices=('rrp', 'quote', 'campaign', 'simple'),
                    help='the same default as reprice\u2019s own CLI, and '
                         'what every comparison was measured on')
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
                    help='read the plan\u2019s gift days: a planned GWP is '
                         'priced at nil on the dates the plan names')
    ap.add_argument('--clean-quiet', action='store_true')
    ap.add_argument('--no-mgroup', dest='use_mgroup', action='store_false')
    ap.add_argument('--quiet', action='store_true',
                    help='only the per-month summary, not each run’s log')
    args = ap.parse_args(argv)

    folder = Path(args.folder)
    if not folder.is_absolute():
        folder = ROOT / folder
    if not folder.is_dir():
        print(f'no folder {folder}')
        return 1

    hto = ((2000 + args.history_to // 100) * 100 + args.history_to % 100
           if args.history_to else None)
    shifts = parse_shift(args.shift)
    stem = one_sheet(folder, args.months, args.gscm)
    only = {PM.code_norm(c) for c in (args.only or ())}
    with_plan = set(args.with_plan or ())
    rough = {str(x).strip().lower() for x in (args.rough_plan or ())}
    all_rough = 'all' in rough
    rough = {int(x) for x in rough if x != 'all'}
    clash = with_plan & rough
    if clash:
        print('a month cannot be both --with-plan and --rough-plan: '
              + ', '.join(tag(m) for m in sorted(clash)))
        return 1

    def mode_of(ym):
        if ym in with_plan:
            return 'plan'
        return 'rough' if (ym in rough or all_rough) else 'blind'
    SKIPPED.clear()
    SOURCE.clear()
    UNIVERSE.clear()
    kept: dict[int, dict] = {}
    say = (lambda *a: None) if args.quiet else print

    for ym in args.months:
        got = one(folder, ym, args.back, args.plan, mode_of(ym), hto,
                  say,
                  floor=(args.floor / 100.0 if args.floor else None),
                  ceil=(args.ceil / 100.0 if args.ceil else None),
                  model=args.model, new_from=args.new_from,
                  price_unplanned=args.price_unplanned,
                  gscm=stem,
                  sheet_levels=args.sheet_levels,
                  rrp_guess=args.rrp_guess, _blind=args.blind,
                  rrp_family=args.rrp_family,
                  plan_first=args.plan_first,
                  own_last=args.own_last,
                  clearance=args.clearance,
                  use_mgroup=args.use_mgroup, words=args.words,
                  clean_quiet=args.clean_quiet,
                  plan_gifts=args.plan_gifts,
                  deep_plan=(args.deep_plan / 100.0 if args.deep_plan
                             else 0.0),
                  deep_takeup=args.deep_takeup / 100.0,
                  deep_in=args.deep_in)
        if got:
            kept[ym] = got

    if SKIPPED:
        print(f'\n{"!" * 70}')
        print(f'  {len(SKIPPED)} of {len(args.months)} month(s) were NOT '
              'priced:')
        for ym, why in SKIPPED:
            print(f'    {tag(ym):<9} {why}')
        got = []
        for f in pick_series(folder, 'gscm'):
            for m in PP.months_in(f):
                got.append((m, f.name))
        if got:
            print('\n  the gscm sheet(s) in the folder carry these months:')
            seen = {}
            for m, name in sorted(got):
                seen.setdefault(name, []).append(tag(m))
            for name, ms in seen.items():
                print(f'    {name}: {", ".join(ms)}')
            print('\n  a month with no column cannot be priced: there is '
                  'no list price for it.\n  Add the column to the sheet, '
                  'or drop the month from --months.')
        print('!' * 70)

    if not kept:
        print('\nno month could be priced - does the GSCM sheet carry them?')
        return 1

    # One row a material, a block of columns a month. A material the sheet
    # does not plan for a given month is blank there rather than nought:
    # it is not being sold that month, and a nought would be read as free.
    chain: dict[str, list] = dict(UNIVERSE)
    for out in kept.values():
        for code, v in out.items():
            chain.setdefault(code, (v.get('chain') or []) + [''] * 4)
    if only:
        chain = {c: v for c, v in chain.items() if PM.code_norm(c) in only}
        kept = {ym: {c: v for c, v in out.items()
                     if PM.code_norm(c) in only}
                for ym, out in kept.items()}
        miss = only - {PM.code_norm(c) for c in chain}
        print(f'\n  --only: {len(chain):,} of {len(only):,} material(s) '
              'found' + (f'; not in the sheet: {len(miss):,}' if miss
                         else ''))
        if not chain:
            print('  nothing to write')
            return 1

    if args.fill:
        fill_blanks(kept, chain, folder=folder, say=print)

    path = Path(args.out)
    if not path.is_absolute():
        path = ROOT / path
    path.parent.mkdir(parents=True, exist_ok=True)
    # `Dec 26` on its own is read by Excel as the 26th of December and
    # written back as a date, so the column loses its name. The extra
    # word stops that.
    head = ['Material', 'Biz', 'Div 1', 'Div 2', 'Div 3']
    if shifts:
        head.append('Shift %')
    for ym in kept:
        t = tag(ym)
        head += ([f'{t} price', f'{t} raw', f'{t} list', f'{t} qty',
                  f'{t} GSCM', f'{t} how', f'{t} rung']
                 if args.detail else [f'{t} price'])
    with path.open('w', newline='', encoding='utf-8-sig') as f:
        w = csv.writer(f)
        w.writerow(head)
        blank = ['', '', '', '', '', '', ''] if args.detail else ['']
        for code in sorted(chain):
            pct = shift_for(chain[code], shifts)
            row = [code, *chain[code][:4]]
            if shifts:
                row.append(f'{pct:+.1f}' if pct else '')
            for ym in kept:
                v = kept[ym].get(code)
                if v is None:
                    # Not planned that month, or nothing could price it.
                    # Blank, never nought: a nought in a price column
                    # reads as free.
                    row += blank
                    continue
                price = f"{v['price'] * (1 + pct / 100.0):.2f}"
                row += ([price, f"{v['price']:.2f}",
                         f"{v['rrp']:.2f}" if v.get('rrp') else '',
                         v['qty'],
                         f"{v['gscm']:.2f}" if v['gscm'] else '',
                         v['how'], v.get('rung', '')]
                        if args.detail else [price])
            w.writerow(row)

    print(f'\n{"=" * 70}\nthe forecast\n{"=" * 70}')
    wide = max(len(tag(y)) for y in kept)
    # A blank in the sheet is a material this month could not price,
    # and which month it was is the first thing anyone asks. The union
    # of every month is the row count, so the shortfall is the answer.
    print(f'  {"month":<{wide}}  {"priced":>9}  {"blank":>7}  '
          f'{"planned AUD":>13}  {"vs the sheet":>12}  model')
    for ym, out in kept.items():
        val = sum(v['price'] * max(v['qty'], 0.0)
                  * (1 + shift_for(chain.get(code), shifts) / 100.0)
                  for code, v in out.items())
        was = sum(v['gscm'] * max(v['qty'], 0.0) for v in out.values())
        # A month the sheet carries as a quantity and no price has no
        # baseline, so there is nothing to be a per cent of. `-` rather
        # than the +0.0% that a nought denominator would read as.
        cell = (f'{(val / was - 1) * 100:>+11.1f}%' if was
                else f'{"-":>12}')
        gap = len(chain) - len(out)
        print(f'  {tag(ym):<{wide}}  {len(out):>9,}  {gap:>7,}  '
              f'{val:>13,.0f}  {cell}  ' + mode_of(ym))
        how = collections.Counter(v['how'] for v in out.values())
        rung = collections.Counter()
        for v in out.values():
            if v.get('rung'):
                rung[v['rung']] += 1
        print(f'  {"":<{wide}}  '
              + ', '.join(f'{n:,} {k}' for k, n in how.most_common())
              + (' | ' + ', '.join(f'{n:,} off {k}'
                                   for k, n in rung.most_common(3))
                 if rung else ''))
    seen = {SOURCE.get(ym) for ym in kept}
    if len(seen) > 1:
        print(f'\n{"!" * 70}')
        print('  these months were NOT all read from the same sheet:')
        for ym in kept:
            print(f'    {tag(ym):<9} {SOURCE.get(ym, "?")}')
        print('\n  a sheet that prices a month and one that only counts '
              'it do not\n  behave the same, and a forecast whose months '
              'come off different\n  sheets is not one forecast. '
              '--gscm names the sheet to use.')
        print('!' * 70)
    else:
        print(f'\n  every month read from {seen.pop() if seen else "?"}')

    short = {ym: len(chain) - len(out) for ym, out in kept.items()}
    if any(short.values()):
        never = sum(1 for c in chain
                    if not any(c in out for out in kept.values()))
        print(f'\n  the sheet asks about {len(chain):,} material(s). A '
              'blank is a month that\n  material could not be priced for '
              '- nothing in the window or its groups\n  could answer, and '
              'the sheet carries no price to fall back on.')
        if never:
            print(f'  {never:,} of them got no price in ANY month. Those '
                  'are the ones to look at:\n  a list price missing from '
                  'the promotion plan, or no group with\n  enough history '
                  'to borrow from. `--detail` names the rung.')
    if shifts:
        print('\n  the level correction applied, by group:')
        for name, pct in sorted(shifts.items()):
            print(f'    {name:<16}{pct:>+7.1f}%   x {1 + pct / 100.0:.3f}')
        print('    --detail puts the raw price in the sheet beside the '
              'corrected one' if not args.detail
              else '    the raw price is in the sheet beside the '
                   'corrected one')
    print(f'\n-> {path}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
