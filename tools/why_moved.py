#!/usr/bin/env python3
"""Two months, the same materials, and what moved between them.

A price is a list price times what the group fetched, so a month that
comes out dearer than another did one of exactly two things: took a
higher list price, or a shallower discount. The totals say neither and
the per-product sheet says both at once. This separates them.

  py tools\\why_moved.py --from 2611 --to 2612 --history-to 2611
"""
from __future__ import annotations

import argparse
import collections
import csv
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import promo_match as PM                                       # noqa: E402
import reprice as RP                                           # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
MON = ('Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun',
       'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec')


def tag(ym: int) -> str:
    return f'{MON[(ym % 100) - 1]} {ym // 100 % 100:02d}'


def mid(a: list) -> float:
    return sorted(a)[len(a) // 2] if a else 0.0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--from', dest='a', type=int, required=True,
                    metavar='YYMM')
    ap.add_argument('--to', dest='b', type=int, required=True,
                    metavar='YYMM')
    ap.add_argument('--history-to', type=int, default=None, metavar='YYMM',
                    help='anchor BOTH months on the same window, so the '
                         'window is not one of the things that differ')
    ap.add_argument('--back', type=int, default=6)
    ap.add_argument('--folder', default='rawdata')
    ap.add_argument('--plan', nargs='+', default=list(PM.PLAN_STEMS))
    ap.add_argument('--gscm', default='gscm', metavar='STEM')
    ap.add_argument('--keep-clearance', dest='clearance',
                    action='store_false',
                    help='leave past clearances in the window for both '
                         'months - the one path by which the month being '
                         'priced can change what the window says')
    ap.add_argument('--floor', type=float, default=30.0, metavar='PCT')
    ap.add_argument('--out', default='', metavar='FILE',
                    help='the per-material rows, where a summary is not '
                         'enough')
    args = ap.parse_args(argv)

    folder = Path(args.folder)
    if not folder.is_absolute():
        folder = ROOT / folder
    hto = ((2000 + args.history_to // 100) * 100 + args.history_to % 100
           if args.history_to else None)

    runs = {}
    for ym in (args.a, args.b):
        print(f'\n{"=" * 70}\n{tag(ym)}\n{"=" * 70}')
        runs[ym] = RP.reprice(
            folder, (2000 + ym // 100) * 100 + ym % 100, args.back,
            args.plan, say=print, history_to=hto, gscm=args.gscm,
            price_unplanned=True, clearance=args.clearance,
            floor=(args.floor / 100.0 if args.floor else None))

    a, b = runs[args.a], runs[args.b]
    both = [c for c in a if c in b and a[c].get('rrp') and b[c].get('rrp')
            and a[c]['price'] and b[c]['price']]
    print(f'\n{"=" * 70}\nwhat moved: {tag(args.b)} against {tag(args.a)}\n'
          f'{"=" * 70}')
    if not both:
        print('  no material is priced off a list price in both months')
        return 1
    print(f'  {len(both):,} material(s) priced in both, out of '
          f'{len(a):,} and {len(b):,}')

    pr = [b[c]['price'] / a[c]['price'] for c in both]
    lp = [b[c]['rrp'] / a[c]['rrp'] for c in both]
    # price = list x (1 - discount), so the price ratio is the list
    # ratio times the ratio of what was left after the discount. The
    # two multiply to the first, exactly, product by product.
    kp = [(b[c]['price'] / b[c]['rrp']) / (a[c]['price'] / a[c]['rrp'])
          for c in both]
    print(f'\n  median price        x{mid(pr):.3f}')
    print(f'    of which list       x{mid(lp):.3f}')
    print(f'    of which discount   x{mid(kp):.3f}'
          '   (>1 = a shallower discount)')
    print('\n  the two multiply to the first, per material - whichever '
          'is further from\n  1.000 is what moved the month.')

    same_l = sum(1 for c in both if abs(b[c]['rrp'] - a[c]['rrp']) < 0.01)
    print(f'\n  list price identical in both months: {same_l:,} of '
          f'{len(both):,}')
    moved = sorted(((b[c]['rrp'] / a[c]['rrp'], c) for c in both
                    if abs(b[c]['rrp'] - a[c]['rrp']) >= 0.01),
                   key=lambda t: -abs(t[0] - 1))
    if moved:
        print(f'  and where it moved, the median factor is '
              f'x{mid([r for r, _ in moved]):.3f}')

    rung = collections.Counter(
        (a[c].get('rung') or '-', b[c].get('rung') or '-') for c in both)
    diff = [(k, v) for k, v in rung.items() if k[0] != k[1]]
    print(f'\n  the rung that answered changed for '
          f'{sum(v for _, v in diff):,} material(s):')
    for (x, y), v in sorted(diff, key=lambda t: -t[1])[:6]:
        print(f'    {x[:30]:<32} -> {y[:30]:<32}{v:>6,}')

    how = collections.Counter((a[c]['how'], b[c]['how']) for c in both)
    hd = [(k, v) for k, v in how.items() if k[0] != k[1]]
    if hd:
        print('\n  and how the price was reached changed for '
              f'{sum(v for _, v in hd):,}:')
        for (x, y), v in sorted(hd, key=lambda t: -t[1])[:6]:
            print(f'    {x:<10} -> {y:<10}{v:>6,}')

    if args.out:
        path = Path(args.out)
        if not path.is_absolute():
            path = ROOT / path
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open('w', newline='', encoding='utf-8-sig') as f:
            w = csv.writer(f)
            w.writerow(['Material', f'{tag(args.a)} price',
                        f'{tag(args.b)} price', 'price x',
                        f'{tag(args.a)} list', f'{tag(args.b)} list',
                        'list x', 'discount x',
                        f'{tag(args.a)} rung', f'{tag(args.b)} rung',
                        f'{tag(args.a)} how', f'{tag(args.b)} how'])
            for c in sorted(both,
                            key=lambda c: -(b[c]['price'] / a[c]['price'])):
                w.writerow([
                    c, f"{a[c]['price']:.2f}", f"{b[c]['price']:.2f}",
                    f"{b[c]['price'] / a[c]['price']:.3f}",
                    f"{a[c]['rrp']:.2f}", f"{b[c]['rrp']:.2f}",
                    f"{b[c]['rrp'] / a[c]['rrp']:.3f}",
                    f"{(b[c]['price'] / b[c]['rrp']) / (a[c]['price'] / a[c]['rrp']):.3f}",
                    a[c].get('rung', ''), b[c].get('rung', ''),
                    a[c]['how'], b[c]['how']])
        print(f'\n-> {path}  ({len(both):,} row(s))')
    return 0


if __name__ == '__main__':
    sys.exit(main())
