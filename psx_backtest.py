"""Offline PSX historical test described in PSX_TEST_PLAN.md.

Reads a local dataset only. It never downloads data, uses credentials or places
orders. Stages must run in order, and each hides later prices from itself:

    check    data quality only, no returns
    develop  2003-2014: lock one alternative rule
    confirm  2015-2019: SMA 5/20 and the locked alternative
    holdout  2020-2026: only rules that passed confirmation, once

The dataset layout is documented in README.md.
"""
import argparse
import csv
import hashlib
import json
import math
import multiprocessing
import os
import random
from bisect import bisect_left, bisect_right
from datetime import date, datetime, timezone
from pathlib import Path
from statistics import median

from compare_strategies import STRATEGY_GRIDS, strategy_target
from psx_paper_agent import (FAST_WINDOW, MAX_CAPITAL, MAX_DAILY_LOSS, MIN_CDC_PER_ORDER,
                             SLOW_WINDOW, safe_buy_quantity)

# Frozen by PSX_TEST_PLAN.md. Do not change these in response to results.
PRIMARY = ('sma_crossover', {'fast': FAST_WINDOW, 'slow': SLOW_WINDOW})
ALTERNATIVES = [(name, params)
                for name in ('sma_crossover', 'price_sma_filter', 'donchian_breakout')
                for params in STRATEGY_GRIDS[name] if (name, params) != PRIMARY]
PERIODS = {
    'develop': (date(2003, 1, 1), date(2014, 12, 31)),
    'confirm': (date(2015, 1, 1), date(2019, 12, 31)),
    'holdout': (date(2020, 1, 1), date(2026, 12, 31)),
}
COSTS = {'base': (0.0025, 0.0020), 'moderate': (0.0035, 0.0035), 'high': (0.0050, 0.0050)}
UNIVERSE_SIZE = 30
RANDOM_RUNS = 1000
RANDOM_PASS_SHARE = 0.95
FLOOR_START, FLOOR_END = date(2008, 8, 27), date(2008, 12, 12)
DELISTED_RECOVERY = 0.50
CAPITAL_GAINS_TAX = 0.15
CDC_RATE = 0.000036

# Mechanical details the plan leaves open, fixed before any real data was seen.
START_CAPITAL = 1_000_000.0
DEAD_AFTER_SESSIONS = 30     # no trade for this long, and never again: written off
RECENT_TRADE_SESSIONS = 10   # must have traded this recently to enter the yearly list
PRICE_FIELDS = ['date', 'open', 'high', 'low', 'close', 'volume', 'factor']


class DataError(ValueError):
    pass


def file_sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def rule_name(rule):
    return rule[0] + ':' + '/'.join(str(value) for value in rule[1].values())


# ---------------------------------------------------------------- dataset

def read_rows(path, fields):
    with Path(path).open(newline='', encoding='utf-8') as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames != fields:
            raise DataError(f'{path}: header must be exactly {",".join(fields)}')
        rows = list(reader)
    for number, row in enumerate(rows, start=2):
        if None in row or any(value is None or not value.strip() for value in row.values()):
            raise DataError(f'{path}:{number}: missing or extra value')
    return rows


def number(value, where, minimum, *, exclusive=False):
    try:
        result = float(value)
    except ValueError as exc:
        raise DataError(f'{where}: not a number') from exc
    if not math.isfinite(result) or result < minimum or (exclusive and result == minimum):
        raise DataError(f'{where}: value out of range')
    return result


def iso_day(value, where):
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise DataError(f'{where}: invalid date') from exc


def read_dated_series(path, value_fields):
    result = []
    for line, row in enumerate(read_rows(path, ['date'] + value_fields), start=2):
        where = f'{path}:{line}'
        result.append((iso_day(row['date'], where),)
                      + tuple(number(row[name], where, 0.0) for name in value_fields))
    if not result or any(a[0] >= b[0] for a, b in zip(result, result[1:])):
        raise DataError(f'{path}: needs unique ascending dates')
    return result


class Stock:
    """One share aligned to market sessions. Prices are split-adjusted."""

    def __init__(self, symbol, days, rows, dividends, limits):
        size = len(days)
        self.symbol = symbol
        self.rows = rows
        self.has_row = [False] * size
        self.tradable = [False] * size
        self.can_buy = [False] * size
        self.can_sell = [False] * size
        self.open = [0.0] * size
        self.close = [0.0] * size
        self.factor = [1.0] * size
        self.value = [0.0] * size
        self.dividend = [0.0] * size
        self.row_at = [-1] * size
        self.jumps = []
        index = {day: position for position, day in enumerate(days)}
        limit_days = [item[0] for item in limits]
        previous = None
        for position, row in enumerate(rows):
            day, open_, high, low, close, volume, factor = row
            at = index[day]
            self.has_row[at] = True
            self.row_at[at] = position
            self.open[at], self.close[at], self.factor[at] = open_, close, factor
            self.value[at] = close / factor * volume
            floor = FLOOR_START <= day <= FLOOR_END
            tradable = volume > 0 and not floor
            self.tradable[at] = tradable
            up = down = False
            if previous is not None:
                which = bisect_right(limit_days, day) - 1
                if which < 0:
                    raise DataError(f'price_limits.csv does not cover {day}')
                reference = previous / factor
                width = max(reference * limits[which][1] / 100, limits[which][2])
                raw_open = open_ / factor
                up = raw_open >= reference + width - 0.011
                down = raw_open <= reference - width + 0.011
                if abs(close / factor - reference) > width + 0.02:
                    self.jumps.append(str(day))
            self.can_buy[at] = tradable and not up
            self.can_sell[at] = tradable and not down
            previous = close
        for at in range(1, size):
            if not self.has_row[at]:
                self.close[at] = self.close[at - 1]
                self.factor[at] = self.factor[at - 1]
                self.row_at[at] = self.row_at[at - 1]
        for day, amount in dividends:
            at = bisect_left(days, day)
            while at < size and not self.has_row[at]:
                at += 1
            if at < size:
                self.dividend[at] += amount * self.factor[at]
        traded = [at for at in range(size) if self.has_row[at] and self.value[at] > 0]
        # Session on which a share that never trades again is written off.
        last = traded[-1] if traded else -1
        self.dead_at = last + DEAD_AFTER_SESSIONS
        if self.dead_at >= size:
            self.dead_at = None


class Market:
    def __init__(self, days, stocks, bills, kind, fingerprint):
        self.days, self.stocks, self.bills = days, stocks, bills
        self.kind, self.fingerprint = kind, fingerprint
        self.lists = {}
        self.targets = {}

    def yearly_list(self, year):
        """Most-traded shares, using only sessions of the previous year."""
        if year not in self.lists:
            start = bisect_left(self.days, date(year - 1, 1, 1))
            stop = bisect_left(self.days, date(year, 1, 1))
            if stop - start < 150:
                raise DataError(f'Not enough {year - 1} sessions to choose the {year} list')
            ranked = []
            for symbol, stock in self.stocks.items():
                if not any(stock.value[max(start, stop - RECENT_TRADE_SESSIONS):stop]):
                    continue
                typical = median(stock.value[start:stop])
                if typical > 0:
                    ranked.append((-typical, symbol))
            self.lists[year] = tuple(symbol for _, symbol in sorted(ranked)[:UNIVERSE_SIZE])
            if not self.lists[year]:
                raise DataError(f'No eligible shares for {year}')
        return self.lists[year]

    def target(self, rule, symbol):
        """(enter, stay) after each session's close, from that close and earlier."""
        key = (rule_name(rule), symbol)
        if key not in self.targets:
            name, params = rule
            stock = self.stocks[symbol]
            closes = [row[4] for row in stock.rows]
            window = max(params.values()) + 1
            both = []
            for end in range(1, len(closes) + 1):
                recent = closes[max(0, end - window):end]
                both.append((strategy_target(name, params, recent, False),
                             strategy_target(name, params, recent, True)))
            enter = [at >= 0 and both[at][0] for at in stock.row_at]
            stay = [at >= 0 and both[at][1] for at in stock.row_at]
            self.targets[key] = (enter, stay)
        return self.targets[key]


def verify_manifest(root):
    path = root / 'manifest.json'
    try:
        manifest = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, json.JSONDecodeError) as exc:
        raise DataError(f'Cannot read {path}: {exc}') from exc
    if manifest.get('kind') not in ('real', 'synthetic'):
        raise DataError('manifest kind must be real or synthetic')
    for field in ('provider', 'permission', 'retrieved_on'):
        if not isinstance(manifest.get(field), str) or not manifest[field].strip():
            raise DataError(f'manifest needs a nonblank {field}')
    if not isinstance(manifest.get('excluded', {}), dict):
        raise DataError('manifest excluded must map symbols to reasons')
    files = manifest.get('files')
    if not isinstance(files, dict) or not files:
        raise DataError('manifest needs a files map of path to SHA-256')
    present = {item.relative_to(root).as_posix() for item in root.rglob('*.csv')}
    if present != set(files):
        raise DataError(f'manifest files differ from disk: {sorted(present ^ set(files))[:5]}')
    for name, expected in files.items():
        if file_sha256(root / name) != expected:
            raise DataError(f'SHA-256 mismatch: {name}')
    return manifest


def load_market(root, through=date.max):
    """Load the dataset; rows after `through` are dropped before any use."""
    root = Path(root)
    manifest = verify_manifest(root)
    excluded = manifest.get('excluded', {})
    limits = read_dated_series(root / 'price_limits.csv', ['percent', 'rupees'])
    bills = [item for item in read_dated_series(root / 'tbills.csv', ['annual_percent'])
             if item[0] <= through]
    dividends = {}
    for line, row in enumerate(read_rows(root / 'dividends.csv',
                                         ['symbol', 'ex_date', 'amount']), start=2):
        where = f'dividends.csv:{line}'
        dividends.setdefault(row['symbol'], []).append(
            (iso_day(row['ex_date'], where), number(row['amount'], where, 0.0)))
    listed = set()
    raw = {}
    for line, row in enumerate(read_rows(root / 'symbols.csv', ['symbol', 'ordinary']), start=2):
        symbol = row['symbol']
        if symbol in listed or row['ordinary'] not in ('0', '1'):
            raise DataError(f'symbols.csv:{line}: duplicate symbol or bad ordinary flag')
        listed.add(symbol)
        if row['ordinary'] == '0' or symbol in excluded:
            continue
        path = root / 'prices' / f'{symbol}.csv'
        rows = []
        for price_line, item in enumerate(read_rows(path, PRICE_FIELDS), start=2):
            where = f'{path.name}:{price_line}'
            day = iso_day(item['date'], where)
            prices = [number(item[name], where, 0.0, exclusive=True)
                      for name in ('open', 'high', 'low', 'close')]
            open_, high, low, close = prices
            if high < max(open_, close) or low > min(open_, close):
                raise DataError(f'{where}: inconsistent prices')
            if rows and day <= rows[-1][0]:
                raise DataError(f'{where}: dates must be unique and ascending')
            rows.append((day, open_, high, low, close,
                         number(item['volume'], where, 0.0),
                         number(item['factor'], where, 0.0, exclusive=True)))
        rows = [row for row in rows if row[0] <= through]
        if rows:
            raw[symbol] = rows
    unknown = {item.stem for item in (root / 'prices').glob('*.csv')} - listed
    if unknown or (set(dividends) - listed) or (set(excluded) - listed):
        raise DataError('prices, dividends or exclusions name a symbol missing from symbols.csv')
    if not raw:
        raise DataError('No usable ordinary shares')
    days = sorted({row[0] for rows in raw.values() for row in rows})
    stocks = {symbol: Stock(symbol, days, rows, dividends.get(symbol, []), limits)
              for symbol, rows in sorted(raw.items())}
    return Market(days, stocks, bills, manifest['kind'], file_sha256(root / 'manifest.json'))


# -------------------------------------------------------------- simulation

def period_sessions(market, start_day, end_day):
    first = bisect_left(market.days, start_day)
    last = bisect_right(market.days, end_day) - 1
    if first < 1 or last <= first:
        raise DataError(f'No usable sessions for {start_day} to {end_day}')
    if (market.days[first] - start_day).days > 14 or (end_day - market.days[last]).days > 4:
        raise DataError(f'Dataset does not cover all of {start_day} to {end_day}')
    return first, last


def simulate(market, first, last, target, *, fee, slippage, excluded=frozenset(),
             always_decide=False, only=None, small_account=False):
    """Decide after a close, fill at a later open.

    `target(symbol)` returns (enter, stay) series. With `small_account` the
    paper agent's own PKR 500, whole-share sizing and minimum fee are used.
    """
    days, stocks = market.days, market.stocks
    cash = MAX_CAPITAL if small_account else START_CAPITAL
    start_cash = cash
    held, cost, marked = {}, {}, {}
    buys, sells = set(), {}
    equity = cash
    curve, realised, profit, wanted = [], {}, {}, {}
    trades = 0
    series = {}

    def fees(notional):
        if not small_account:
            return notional * fee
        return notional * (fee - CDC_RATE) + max(MIN_CDC_PER_ORDER, notional * CDC_RATE)

    def members(at):
        names = market.yearly_list(days[at].year)
        if only is not None:
            return tuple(name for name in names if name == only)
        return names

    def close_out(symbol, proceeds, at):
        nonlocal cash
        cash += proceeds
        gain = proceeds - cost.pop(symbol)
        realised[days[at].year] = realised.get(days[at].year, 0.0) + gain
        profit[symbol] = profit.get(symbol, 0.0) + gain
        del held[symbol]

    def decide(at, sold_at_a_loss):
        """Orders for the next session, from information up to this close."""
        current = members(at + 1)
        inside = set(current)
        for symbol in held:
            if symbol not in inside:
                sells[symbol] = True          # forced: left the yearly list
        for symbol in [name for name in buys if name not in inside]:
            buys.discard(symbol)
        turn = days[at].year != days[at + 1].year
        for symbol in current:
            if symbol in excluded:
                continue
            stock = stocks[symbol]
            if stock.has_row[at] or turn or always_decide or not curve:
                if symbol not in series:
                    series[symbol] = target(symbol)
                enter, stay = series[symbol]
                if symbol in held:
                    if stay[at]:
                        sells.pop(symbol, None)
                    else:
                        sells.setdefault(symbol, False)
                elif symbol in buys:
                    if not stay[at]:
                        buys.discard(symbol)
                elif (enter[at] and symbol not in sold_at_a_loss
                      and (stock.dead_at is None or at < stock.dead_at)):
                    buys.add(symbol)
            wanted.setdefault(symbol, []).append(
                (at, symbol in buys or (symbol in held and symbol not in sells)))

    slots = 1 if only is not None else None
    decide(first - 1, ())
    for at in range(first, last + 1):
        sold_at_a_loss = set()
        for symbol, units in held.items():
            paid = stocks[symbol].dividend[at]
            if paid:
                cash += units * paid
                profit[symbol] = profit.get(symbol, 0.0) + units * paid
        for symbol in sorted(sells):
            stock = stocks[symbol]
            if stock.can_sell[at]:
                notional = held[symbol] * stock.open[at] * (1 - slippage)
                proceeds = notional - fees(notional)
                if proceeds < marked[symbol] * (1 - MAX_DAILY_LOSS):
                    sold_at_a_loss.add(symbol)
                close_out(symbol, proceeds, at)
                del sells[symbol]
                trades += 1
        fillable = [symbol for symbol in sorted(buys) if stocks[symbol].can_buy[at]]
        size = slots or len(market.yearly_list(days[at].year))
        for position, symbol in enumerate(fillable):
            stock = stocks[symbol]
            price = stock.open[at] * (1 + slippage)
            if small_account:
                raw_price = price / stock.factor[at]
                units = safe_buy_quantity(cash, MAX_CAPITAL, 0, raw_price) / stock.factor[at]
            else:
                budget = min(equity / size, cash / (len(fillable) - position))
                units = budget / (price * (1 + fee))
            buys.discard(symbol)
            if units <= 0:
                continue
            notional = units * price
            spent = notional + fees(notional)
            cash -= spent
            held[symbol], cost[symbol] = units, spent
            trades += 1
        for symbol in [name for name in held if stocks[name].dead_at is not None
                       and at >= stocks[name].dead_at]:
            notional = held[symbol] * stocks[symbol].close[at] * DELISTED_RECOVERY
            close_out(symbol, notional - fees(notional), at)
            sells.pop(symbol, None)
            trades += 1
        equity = cash
        for symbol, units in held.items():
            marked[symbol] = units * stocks[symbol].close[at]
            equity += marked[symbol]
        curve.append(equity)
        if at < last:
            decide(at, sold_at_a_loss)
    for symbol in held:
        gain = marked[symbol] - cost[symbol]
        profit[symbol] = profit.get(symbol, 0.0) + gain
        realised[days[last].year] = realised.get(days[last].year, 0.0) + gain
    return {'start': start_cash, 'final': equity, 'curve': curve, 'trades': trades,
            'profit': profit, 'wanted': wanted, 'realised': realised}


def total_return(result):
    return result['final'] / result['start'] - 1


def max_drawdown(result):
    peak, worst = result['start'], 0.0
    for value in result['curve']:
        peak = max(peak, value)
        worst = min(worst, value / peak - 1)
    return worst


def mean_yearly_return(market, first, result):
    ends = {}
    for offset, value in enumerate(result['curve']):
        ends[market.days[first + offset].year] = value
    previous, returns = result['start'], []
    for year in sorted(ends):
        returns.append(ends[year] / previous - 1)
        previous = ends[year]
    return sum(returns) / len(returns)


def return_after_tax(result):
    """15% of each year's net gain, with open positions taxed as if sold."""
    tax = sum(CAPITAL_GAINS_TAX * max(0.0, gain) for gain in result['realised'].values())
    return (result['final'] - tax) / result['start'] - 1


def treasury_bill_return(market, first, last):
    """Daily compounding at the latest yield known on each earlier session."""
    known = [item[0] for item in market.bills]
    growth = 1.0
    for at in range(first, last + 1):
        which = bisect_right(known, market.days[at - 1]) - 1
        if which < 0:
            raise DataError(f'tbills.csv does not cover {market.days[at - 1]}')
        if (market.days[at - 1] - known[which]).days > 100:
            raise DataError(f'tbills.csv has no yield within 100 days of {market.days[at - 1]}')
        elapsed = (market.days[at] - market.days[at - 1]).days
        growth *= 1 + market.bills[which][1] / 100 * elapsed / 365
    return growth - 1


def always_long(market):
    series = [True] * len(market.days)
    return lambda symbol: (series, series)


def shuffled_schedule(flags, generator):
    """Same number and lengths of holding spells, placed at random."""
    spells, length = [], 0
    for flag in flags + [False]:
        if flag:
            length += 1
        elif length:
            spells.append(length)
            length = 0
    if not spells:
        return list(flags)
    generator.shuffle(spells)
    spare = len(flags) - sum(spells) - (len(spells) - 1)
    cuts = sorted(generator.randint(0, spare) for _ in spells)
    result, previous = [], 0
    for position, (cut, spell) in enumerate(zip(cuts, spells)):
        result += [False] * (cut - previous + (1 if position else 0)) + [True] * spell
        previous = cut
    return result + [False] * (len(flags) - len(result))


def random_final(job):
    market, first, last, windows, fee, slippage, seed = (*RANDOM_CONTEXT, job)
    generator = random.Random(seed)
    schedules = {}
    for symbol in sorted(windows):
        series = [False] * len(market.days)
        for start, flags in windows[symbol]:
            series[start:start + len(flags)] = shuffled_schedule(flags, generator)
        schedules[symbol] = (series, series)
    return simulate(market, first, last, schedules.__getitem__, fee=fee,
                    slippage=slippage, always_decide=True)['final']


RANDOM_CONTEXT = None


def set_random_context(context):
    global RANDOM_CONTEXT
    RANDOM_CONTEXT = context


def random_timing(market, first, last, result, label, runs):
    """Final values of random schedules matched to the strategy's own spells."""
    windows = {}
    for symbol, points in result['wanted'].items():
        spans = []
        for at, flag in points:
            if spans and spans[-1][0] + len(spans[-1][1]) == at:
                spans[-1][1].append(flag)
            else:
                spans.append((at, [flag]))
        windows[symbol] = spans
    context = (market, first, last, windows) + COSTS['base']
    seeds = [f'psx-test-plan:{label}:{index}' for index in range(runs)]
    workers = max(1, min(os.cpu_count() or 1, 8))
    with multiprocessing.Pool(workers, set_random_context, (context,)) as pool:
        return pool.map(random_final, seeds, chunksize=max(1, runs // (workers * 4)))


# ------------------------------------------------------------- evaluation

def percent(value):
    return round(100 * value, 2)


def run_rule(market, first, last, rule, cost='base', **options):
    fee, slippage = COSTS[cost]
    return simulate(market, first, last, lambda symbol: market.target(rule, symbol),
                    fee=fee, slippage=slippage, **options)


def small_account_check(market, first, last, rule):
    """Replay each listed share alone with the agent's PKR 500 rules."""
    symbols = sorted({symbol for year in range(market.days[first].year,
                                               market.days[last].year + 1)
                      for symbol in market.yearly_list(year)})
    returns = []
    for symbol in symbols:
        result = run_rule(market, first, last, rule, only=symbol, small_account=True)
        if result['trades']:
            returns.append(total_return(result))
    middle = median(returns) if returns else None
    return {'shares_tested': len(symbols), 'affordable_shares_traded': len(returns),
            'median_return_pct': None if middle is None else percent(middle),
            'passed': middle is not None and middle > 0}


def evaluate_rule(market, first, last, rule, label, runs=RANDOM_RUNS):
    result = run_rule(market, first, last, rule)
    hold = simulate(market, first, last, always_long(market),
                    fee=COSTS['base'][0], slippage=COSTS['base'][1])
    bills = treasury_bill_return(market, first, last)
    other = {name: total_return(run_rule(market, first, last, rule, name))
             for name in ('moderate', 'high')}
    best = sorted(result['profit'], key=lambda name: (-result['profit'][name], name))[:5]
    without_best = total_return(run_rule(market, first, last, rule, excluded=frozenset(best)))
    finals = random_timing(market, first, last, result, f'{label}:{rule_name(rule)}', runs)
    beaten = sum(value < result['final'] for value in finals) / len(finals)
    net, hold_net = total_return(result), total_return(hold)
    marks = {
        'positive_and_above_treasury_bills': net > 0 and net > bills,
        'above_buy_and_hold': net > hold_net,
        'drawdown_no_worse_than_buy_and_hold': max_drawdown(result) >= max_drawdown(hold),
        'beats_95_pct_of_random_timing': beaten >= RANDOM_PASS_SHARE,
        'positive_at_moderate_costs': other['moderate'] > 0,
        'positive_without_five_best_shares': without_best > 0,
    }
    passed = all(marks.values())
    report = {
        'rule': rule_name(rule), 'passed': passed, 'pass_marks': marks,
        'net_return_pct': percent(net),
        'net_return_after_tax_pct': percent(return_after_tax(result)),
        'max_drawdown_pct': percent(max_drawdown(result)),
        'trades': result['trades'],
        'moderate_cost_return_pct': percent(other['moderate']),
        'high_cost_return_pct': percent(other['high']),
        'return_without_five_best_pct': percent(without_best),
        'five_best_shares': best,
        'random_runs': len(finals), 'random_runs_beaten_pct': percent(beaten),
        'random_median_return_pct': percent(median(finals) / result['start'] - 1),
        'buy_and_hold_return_pct': percent(hold_net),
        'buy_and_hold_max_drawdown_pct': percent(max_drawdown(hold)),
        'treasury_bill_return_pct': percent(bills),
        'pkr_500_check': None,
    }
    if passed:
        report['pkr_500_check'] = small_account_check(market, first, last, rule)
    return report


# ------------------------------------------------------------------ stages

def write_once(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('x', encoding='utf-8') as handle:
        json.dump(value, handle, indent=2)
        handle.write('\n')


def read_stage(out, stage, market):
    path = out / f'{stage}.json'
    if not path.exists():
        raise DataError(f'Run {stage} first: {path} does not exist')
    report = json.loads(path.read_text(encoding='utf-8'))
    if report['dataset_manifest_sha256'] != market.fingerprint:
        raise DataError(f'The dataset changed since {stage} was run')
    return report


def header(stage, market, start_day, end_day):
    root = Path(__file__).resolve().parent
    return {
        'stage': stage,
        'evidence_label': ('historical_test_not_a_profit_claim' if market.kind == 'real'
                           else 'synthetic_demo_not_real_evidence'),
        'period': {'start': str(start_day), 'end': str(end_day)},
        'dataset_manifest_sha256': market.fingerprint,
        'plan_sha256': file_sha256(root / 'PSX_TEST_PLAN.md'),
        'program_sha256': file_sha256(__file__),
        'run_at_utc': datetime.now(timezone.utc).isoformat(),
    }


def check(data):
    market = load_market(data)
    jumps = {symbol: stock.jumps for symbol, stock in market.stocks.items() if stock.jumps}
    gaps = [f'{a} to {b}' for a, b in zip(market.days, market.days[1:]) if (b - a).days > 10]
    return {
        'kind': market.kind, 'shares': len(market.stocks),
        'sessions': len(market.days), 'first': str(market.days[0]), 'last': str(market.days[-1]),
        'stopped_trading': sorted(symbol for symbol, stock in market.stocks.items()
                                  if stock.dead_at is not None),
        'closes_beyond_price_limit': {symbol: {'count': len(found), 'first': found[:5]}
                                      for symbol, found in sorted(jumps.items())},
        'market_gaps_over_10_days': gaps,
        'note': 'Data quality only; no strategy return was calculated.',
    }


def develop(data, out, start_year=None):
    start_day, end_day = PERIODS['develop']
    if start_year is not None:
        if not start_day.year < start_year <= end_day.year:
            raise DataError('The development start may only move later, within development')
        start_day = date(start_year, 1, 1)
    if (out / 'develop.json').exists():
        raise DataError('Development was already run; its choice is locked')
    market = load_market(data, end_day)
    first, last = period_sessions(market, start_day, end_day)
    scores = []
    for rule in [PRIMARY] + ALTERNATIVES:
        result = run_rule(market, first, last, rule)
        scores.append({'rule': rule_name(rule),
                       'mean_yearly_return': mean_yearly_return(market, first, result),
                       'total_return_pct': percent(total_return(result)),
                       'max_drawdown_pct': percent(max_drawdown(result)),
                       'trades': result['trades']})
    chosen = max(range(len(ALTERNATIVES)), key=lambda index: (
        scores[index + 1]['mean_yearly_return'], -scores[index + 1]['trades'], -index))
    report = header('develop', market, start_day, end_day)
    report.update({'scores': scores,
                   'locked_alternative': rule_name(ALTERNATIVES[chosen]),
                   'primary': rule_name(PRIMARY)})
    write_once(out / 'develop.json', report)
    return report


def judge(stage, data, out, runs=RANDOM_RUNS):
    """Run confirmation or the holdout under the frozen pass marks."""
    if (out / f'{stage}.json').exists() or (out / f'{stage}.started').exists():
        raise DataError(f'{stage} was already run and must not be repeated')
    start_day, end_day = PERIODS[stage]
    # Verify earlier stages before opening any of this period's prices.
    fingerprint = Market([], {}, [], '', file_sha256(Path(data) / 'manifest.json'))
    locked = read_stage(out, 'develop', fingerprint)['locked_alternative']
    rules = [PRIMARY] + [rule for rule in ALTERNATIVES if rule_name(rule) == locked]
    if stage == 'holdout':
        earlier = read_stage(out, 'confirm', fingerprint)
        passed = {item['rule'] for item in earlier['results'] if item['passed']}
        rules = [rule for rule in rules if rule_name(rule) in passed]
        if not rules:
            raise DataError('No rule passed confirmation; the holdout stays sealed')
    market = load_market(data, end_day)
    first, last = period_sessions(market, start_day, end_day)
    treasury_bill_return(market, first, last)
    report = header(stage, market, start_day, end_day)
    if stage == 'holdout':
        write_once(out / 'holdout.started', report)
    report['results'] = [evaluate_rule(market, first, last, rule, stage, runs)
                         for rule in rules]
    write_once(out / f'{stage}.json', report)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('stage', choices=['check', 'develop', 'confirm', 'holdout'])
    parser.add_argument('--data', type=Path, default=Path('data/psx'))
    parser.add_argument('--out', type=Path, default=Path('results/psx'))
    parser.add_argument('--development-start-year', type=int,
                        help='Only if usable data starts too late for 2003')
    args = parser.parse_args()
    if args.development_start_year is not None and args.stage != 'develop':
        parser.error('--development-start-year applies only to develop')
    try:
        if args.stage == 'check':
            report = check(args.data)
        elif args.stage == 'develop':
            report = develop(args.data, args.out, args.development_start_year)
        else:
            report = judge(args.stage, args.data, args.out)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
