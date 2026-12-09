# `tools/forecast.py` - several months at once

```
py tools\forecast.py --months 2612 2701 2702 2703 2704 2705 2706 ^
   --history-to 2611 --with-plan 2612 --out docs\forecast.csv
```

One row a material, a block of five columns a month: price, planned qty,
the GSCM price it replaces, how it was reached, and which rung of the
ladder answered. A material the sheet does not plan for a given month is
**blank** there, not nought - it is not being sold that month, and a
nought in a price column reads as free.

## `--history-to` - the window stops where the data stops

`reprice` reads the `--back` months before the month being priced. That is
right while that month is the next one and wrong for every month after it:
pricing June 2027 off the six months before June reads five months that
have not happened, and the model comes back confident off whatever
fraction of one month is left.

So the window is **anchored**. `--history-to 2611` prices every month -
December and all six of 2027 - off June to November 2026, the last six
months there is data for. The months then differ only in two things, both
of which are genuinely known in advance:

- the **list price** the GSCM sheet carries for that month, and
- the **promotion plan** for that month, where there is one.

The run says so, once a month:

```
  the window is anchored at Nov 2026 - the 6 month(s) to there, not the
  ones before the month being priced
```

Without it, February onwards reads a window that is mostly empty, and the
further out the month the emptier it gets. That is not a worse forecast,
it is a different and silent one.

## `--with-plan` - which months may be priced off their plan

Two models, and the choice is about **what the plan is**, not which model
measures better.

| the plan for that month | model | why |
|---|---|---|
| written out in detail, campaign by campaign | `--with-plan` | the plan is a real description of what will be run, so the list price less what that campaign has been running at is a forecast |
| a sketch, or blank | blind (the default) | pricing off a blank plan reads as **no promotion at all**, which is the one thing certainly wrong about any month |

December 2026 is the first kind - its plan is detailed. 2027 is the
second: the rules are rough where they exist at all. Naming December in
`--with-plan` and leaving the rest is exactly that split.

> This is not the Oct/Nov measurement being overridden. There, both models
> had a full plan in hand and blind still won. Here the later months have
> no plan to use, so there is nothing to choose.

## New products

A product in the sheet that has never sold has no `range` - a range is
read off sales lines and there are none - so it falls to its **material
group**, which the GSCM sheet now carries as its own column. The `rung`
column says which products those are: `its material group`.

Where even that is missing, it falls to Div 3, then Div 1, then keeps the
sheet's own price. `kept` in the `how` column is the sheet standing.

## Reading the summary

```
  month    materials    planned AUD   vs the sheet  model
  Dec 26         858     25,559,627          +3.2%  plan
                 750 rrp, 77 asp, 31 kept | 712 off its range, 15 off its material group
```

`vs the sheet` is the whole month's value at the planned quantities
against what the GSCM prices would have given. A number far from nought on
a month priced blind means the window disagrees with the sheet about the
general level, which is worth knowing before the prices are used.

## The file holds real prices

`docs/forecast*.csv` is gitignored. It is per-material pricing and does
not go in the repository.

## `--rough-plan` - a plan with rules in it but no detail

2027's plans are the awkward middle. There *are* rules, so throwing the
plan away loses something real; there is no day-by-day detail, so reading
the plan's silence as "no promotion on" prices a promoted month as a quiet
one - the original failure this whole model began with.

`--rough-plan` is the middle: **the plan is read on the days it says
something and nowhere else.**

| the day | priced at |
|---|---|
| the plan names a campaign on it, and the window has run that campaign | what the product came off list under it, then its group's |
| the plan names a campaign nothing has ever run | the blended rate |
| the plan puts money on it with no campaign name | its offer-day rate |
| the plan says nothing | the blended rate |

So a rule that is real is applied, and a gap is a gap rather than a claim.
The two quiet-day rungs - the no-offer rate and the ordinary six-month ASP
- are skipped under this mode: both are the price of a day nothing was
running, and a day only reaches them here because the plan named something
on it.

`--rough-plan all` means every month not in `--with-plan`:

```
py tools\forecast.py --months 2612 2701 2702 2703 2704 2705 2706 ^
   --history-to 2611 --with-plan 2612 --rough-plan all ^
   --out docs\forecast.csv
```

A month in both lists is refused rather than silently resolved.

### Three modes, and how to pick

| | what it assumes about the plan | use when |
|---|---|---|
| `--with-plan` | every day is described | the plan is written out campaign by campaign |
| `--rough-plan` | the days it describes are described; the rest are unknown | there are rules but no detail |
| default (blind) | nothing in it is usable | no plan, or one too thin to trust |

The same switch exists on `reprice` (`--plan-days`) and on
`price_spread` (`--plan-days`, or `+plandays` on a `--compare` entry), so
the choice can be back-tested on a month that has already happened.

## Measured on November: use the blend

```
py tools\price_spread.py --month 2611 --by div1 ^
   --compare rrp rrp+plandays rrp+plandays+words
```

```
  div1     units   GSCM mean/sd    blind   +plandays   +words
  MX      20,141       -8 / 76   -69/ 72    -75/ 87   -75/ 87
  DA       2,956     +183 / 332  -69/114    -67/121   -67/121
  VD       6,324      +97 / 447  -94/161    -77/156   -77/156
  all     29,421      +34 / 249  -75/103    -74/109   -74/109
```

**Blind wins** (103 against 109 and, on an earlier run, 124 for the full
plan-aware model). October said the same: 115 blind against 159. On both
months the plan was in hand and in full, and using it still lost.
`--plan-days` is better than the full plan model and worse than asking the
plan nothing; it wins only on VD.

### `--words` did nothing, and cannot

Bit for bit identical to `--plan-days`. The reason is where it sits:

1. a day the plan puts **money** on has `live` true, so the offer-day rung
   answers it - the product's **historical** rate on its offer days
2. `--words` sits below that and is never reached

So the one rung that could price an event the window has never seen is
shadowed by a rung that prices it at what ordinary offer days fetched.
Moving it up is not the fix either: **the plan states what was offered,
not what was taken**, and the Offer_Detail add-back has been measured four
times and over-corrects every time (p25 gap -12.8%).

There is no measured mechanism that captures a never-seen event. Say so
rather than reaching for one.

## The level, and which way each month leans

The two numbers are not the same kind of thing:

```
  all      mean    sd
  GSCM      +34   249      the level roughly right, the shape badly wrong
  blind     -75   103      the shape right, about 75 AUD a unit too dear
```

A level can be moved afterwards and a shape cannot, which is why the
blend is the model. But the -75 is real and it has a cause: November was
deeper than the May-October window that priced it, because **Black Friday
was not in that window**.

Which way each forecast month leans follows from the same fact, and the
window now ends in November:

| month | the window Jun-Nov carries Black Friday | so |
|---|---|---|
| Dec 26 | and December is itself a deep month (Boxing Day) | roughly matched - December is the one month this window suits |
| Jan-Jun 27 | and those months are not deep | **biased cheap** |

Size it rather than guess at it - `--history-to` makes the counterfactual
one flag:

```
py tools\forecast.py --months 2612 2701 2702 2703 2704 2705 2706 ^
   --history-to 2610 --out docs\forecast_nobf.csv
```

A window of May-October, with no Black Friday in it. The gap between the
two runs is what one deep month in the window is worth, per month and per
division. It is not a correction to apply blindly; it is the width of the
uncertainty, and it belongs in the hand-off.

## What the badly-wrong count decided

The criterion changed partway through, and it changed the answer. A
deviation averaged over seven hundred materials is the shape of the book;
a promotion not reflected on **one** material does not move it at all, and
that material goes out at a price nobody caught. The second is the worse
failure, so the tail is what the model is chosen on.

### `--deep-plan` - measured on both months, rejected

The rung uses the plan's own stated offer where it is deeper than a cut,
above the blend, on the argument that being wrong about take-up on a 10%
offer costs a few points and ignoring a 60% one costs sixty.

It buys a level and sells a tail, on both months:

```
  November                   >30%  units    >50%  units     sd
  rrp+giftdays                 97  12.6%      55   7.7%    103
  +deep=50                    100  10.3%      68   8.9%    114
  +deep=35                     99  10.0%      63   8.6%    111
  +deep=25                     90   9.9%      58   8.5%    137
  +deep=15                     91  10.0%      58   8.5%    143
  +deep=5                      94  10.6%      58   8.5%    155

  October                    >30%  units    >50%  units     sd
  rrp+giftdays                 42   8.6%      22   7.1%    117
  +deep=25 --deep-in MX        42  11.6%      24  10.5%    138
```

November's level went -75 to -33 and October's -49 to -41 - a real
correction, and the Black Friday depth the window could not know. But the
**>50% count never improves**: it floors at 58 on November whatever the
cut, and on October it rises 22 to 24 with the units behind it going 7.1%
to 10.5%.

`--deep-in MX` was tried because November had the rung helping MX's level
and wrecking VD's (-94 to -134). It does stop VD being wrecked. It does
not stop MX's own tail getting worse: MX's sd went 99 to 133 on October
with the rung narrowed to MX alone.

So the stated offer is **too big by more than it is right by**, which is
the take-up finding the Offer_Detail add-back reached four times, now
measured a fifth way. `--deep-plan`, `--deep-in` and `--deep-takeup` stay
in the tool and stay off.

### `--gift-days` - kept

| | Nov >50% | Oct >50% | sd |
|---|---|---|---|
| rrp | 55* | 22 | 103 / 117 |
| rrp+giftdays | 55 | 22 | 103 / 117 |

\* 56 before, 55 after. It moved **one** material on November - LS51H, the
GWP the November plan ran and the window had no precedent for - and one on
October. The sd is identical to the digit.

It is kept because it costs nothing and because the thing it fixes is the
thing that cannot be fixed any other way: a gift with no precedent leaves
nothing in the window to read, and the plan naming the dates is a fact
rather than an estimate. A month with more than one GWP in it gets more
out of it than November did.

### And where the sheet still wins

```
  October                  >50% materials   units
  GSCM                                 18    5.5%
  rrp+giftdays                         22    7.1%
```

On October the sheet has **fewer catastrophic misses than the model**,
while its shape is far worse (sd 158 against 117). On November it is not
close - 107 against 55. Over both months the model has 77 against the
sheet's 125, so it is the better basis, and October says the margin is not
everywhere.

## `--shift` - the level is corrected by hand, on purpose

The model has the shape right and the level wrong, and the two are fixed
in different places. The shape is a measurement and belongs in the tool.
The level is a judgement about how promoted the month ahead will be, and
nothing in the data answers it: the blend assumes the month ahead is
promoted about as much as the six behind it, which is why November came
back 75 AUD a unit too dear and October 49.

Both ways of fixing that inside the tool were measured and both sold the
tail to buy the level (see above). So the tool stops at the shape.

```
py tools\price_spread.py --month 2611 --by div1 --compare rrp+giftdays
```

prints the level per group as a **per cent**, which is the unit that
carries - 75 AUD is a tenth of a phone and a third of an accessory:

```
level = the same gap as a % of the price that basis planned

div1              units    rrp+giftdays
MX               20,141           -7.1%
DA                2,956           -9.4%
VD                6,324          -11.8%
```

A group at -7.1% was priced 7.1% too dear, so it wants x 0.929:

```
py tools\forecast.py --months 2612 2701 2702 2703 2704 2705 2706 ^
   --history-to 2611 --gift-days ^
   --shift MX=-7.1 DA=-9.4 VD=-11.8 ^
   --out docs\forecast.csv
```

Names match the product's chain **narrowest first** - Material Group, then
Div 3, Div 2, Div 1, Biz - so `--shift MX=-7 "MOBILE PHONE"=-12` corrects
phones by 12 and the rest of MX by 7. `all=` is the fallback.

The sheet keeps both: `<Mon> price` is corrected, `<Mon> raw` is what the
model said, and `Shift %` is what was applied. Nothing is hidden inside a
number.

### Choosing the figures

Read them off a month that has already happened, and read **two**:
October and November disagree, which is the point rather than a problem.

```
  level        Oct     Nov
  MX         -5.6%   -7.1%     November is Black Friday
  VD         -3.4%  -11.8%
  DA        -10.3%   -9.4%
```

December 2026 is a deep month and its window already carries Black
Friday, so it wants less correction than November's figure, not more.
January to June are not deep months and their window still carries Black
Friday, so they lean the **other** way - the model is already cheap there
and a negative shift makes it worse.

That is a judgement, which is why it is a flag and not a default. One
honest way to put a number on it: run the forecast twice, once at
`--history-to 2611` and once at `--history-to 2610` (no Black Friday in
the window), and let the difference between them set how far to move.
