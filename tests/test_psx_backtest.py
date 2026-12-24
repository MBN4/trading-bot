import json
import random
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest import mock

import psx_backtest as bt
from agent import signal
from make_psx_demo import make_demo, write_manifest

LIMITS = [(date(2000, 1, 1), 10.0, 1.0)]


def sessions(count, first=date(2015, 1, 1)):
    return [first + timedelta(days=offset) for offset in range(count)]


def make_market(prices, *, dividends=(), days=None, closes=None, volumes=None, factors=None):
    """One share 'A'; opens default to the closes."""
    size = len(prices)
    days = days or sessions(size)
    closes = closes or prices
    volumes = volumes or [1000] * size
    factors = factors or [1.0] * size
    rows = [(day, open_, max(open_, close), min(open_, close), close, volume, factor)
            for day, open_, close, volume, factor
            in zip(days, prices, closes, volumes, factors) if volume is not None]
    stock = bt.Stock('A', days, rows, dividends, LIMITS)
    market = bt.Market(days, {'A': stock}, [(days[0], 10.0)], 'synthetic', 'x')
    market.lists = {day.year: ('A',) for day in days}
    return market


def schedule(flags):
    flags = [bool(flag) for flag in flags]
    return lambda symbol: (flags, flags)


def run(market, flags, fee=0.0, slippage=0.0, **options):
    return bt.simulate(market, 1, len(market.days) - 1, schedule(flags),
                       fee=fee, slippage=slippage, **options)


class SimulationTests(unittest.TestCase):
    def test_round_trip_matches_hand_calculation(self):
        market = make_market([100, 100, 104, 108, 110], closes=[100, 102, 106, 109, 110])
        result = run(market, [1, 1, 0, 0, 0], fee=0.01, slippage=0.02)
        units = 1_000_000 / (100 * 1.02 * 1.01)           # bought at the session-1 open
        final = units * 108 * 0.98 * 0.99                 # sold at the session-3 open
        self.assertAlmostEqual(result['curve'][0], units * 102)
        self.assertAlmostEqual(result['final'], final)
        self.assertEqual(result['trades'], 2)
        self.assertAlmostEqual(result['realised'][2015], final - 1_000_000)
        self.assertAlmostEqual(bt.return_after_tax(result),
                               ((final - 0.15 * (final - 1_000_000)) / 1_000_000) - 1)

    def test_orders_wait_for_a_fillable_session_or_are_cancelled(self):
        # Session 1 opens at the upper limit, session 2 has no volume.
        market = make_market([100, 110, 110, 112, 112], volumes=[9, 9, 0, 9, 9])
        result = run(market, [1, 1, 1, 1, 1])
        self.assertEqual(result['trades'], 1)
        self.assertAlmostEqual(result['final'], 1_000_000)        # filled at 112, still 112
        self.assertEqual(run(market, [1, 0, 0, 0, 0])['trades'], 0)
        # A sell cannot fill while the open is at the lower limit.
        market = make_market([100, 100, 90, 85, 85])
        result = run(market, [1, 0, 0, 0, 0])
        self.assertAlmostEqual(result['final'], 850_000)

    def test_2008_floor_is_untradeable(self):
        days = sessions(5, date(2008, 12, 10))
        market = make_market([100] * 5, days=days)
        self.assertEqual(market.stocks['A'].tradable, [False, False, False, True, True])

    def test_split_is_neutral_and_dividends_need_prior_holding(self):
        market = make_market([50, 50, 50, 50], factors=[0.5, 0.5, 1.0, 1.0])
        self.assertAlmostEqual(run(market, [1, 1, 1, 1])['final'], 1_000_000)
        self.assertEqual(market.stocks['A'].jumps, [])
        self.assertEqual(market.stocks['A'].value[1], market.stocks['A'].value[2] * 2)
        days = sessions(4)
        early = make_market([100] * 4, dividends=[(days[1], 5.0)])
        late = make_market([100] * 4, dividends=[(days[2], 5.0)])
        self.assertAlmostEqual(run(early, [1, 1, 1, 1])['final'], 1_000_000)
        self.assertAlmostEqual(run(late, [1, 1, 1, 1])['final'], 1_050_000)

    def test_share_that_stops_trading_is_written_off_at_half(self):
        size = 40
        market = make_market([100] * size, volumes=[9, 9, 9] + [None] * (size - 3))
        self.assertEqual(market.stocks['A'].dead_at, 2 + bt.DEAD_AFTER_SESSIONS)
        result = run(market, [1] * size)
        self.assertAlmostEqual(result['final'], 500_000)
        self.assertEqual(result['trades'], 2)

    def test_daily_loss_blocks_only_the_next_signal(self):
        market = make_market([100, 100, 100, 95, 95, 95, 95])
        result = run(market, [1, 1, 0, 1, 1, 1, 1])
        flags = dict(result['wanted']['A'])
        self.assertEqual([flags[at] for at in range(6)], [True, True, False, False, True, True])
        self.assertEqual(result['trades'], 3)

    def test_share_leaving_the_yearly_list_is_sold(self):
        days = sessions(6, date(2015, 12, 29))
        market = make_market([100] * 6, days=days)
        market.stocks['B'] = market.stocks['A']
        market.lists = {2015: ('A',), 2016: ('B',)}
        result = bt.simulate(market, 1, 5, lambda symbol: ([symbol == 'A'] * 6,) * 2,
                             fee=0.0, slippage=0.0)
        self.assertEqual(result['trades'], 2)
        self.assertFalse(result['wanted'].get('B', [(0, False)])[-1][1])

    def test_small_account_uses_whole_shares_and_minimum_fee(self):
        result = run(make_market([200, 200, 200, 200]), [1, 0, 0, 0],
                     fee=0.0025, small_account=True)
        fee = 400 * (0.0025 - bt.CDC_RATE) + 5
        self.assertEqual(result['start'], 500.0)
        self.assertAlmostEqual(result['final'], 500 - 2 * fee)
        self.assertEqual(run(make_market([480] * 4), [1] * 4, fee=0.0025,
                             small_account=True)['trades'], 0)

    def test_treasury_bills_compound_over_calendar_days(self):
        days = [date(2015, 1, 1), date(2015, 1, 2), date(2015, 1, 5)]
        market = make_market([100] * 3, days=days)
        self.assertAlmostEqual(bt.treasury_bill_return(market, 1, 2),
                               (1 + 0.1 / 365) * (1 + 0.3 / 365) - 1)


class RuleTests(unittest.TestCase):
    def test_frozen_settings_match_the_plan(self):
        self.assertEqual(bt.rule_name(bt.PRIMARY), 'sma_crossover:5/20')
        self.assertEqual([bt.rule_name(rule) for rule in bt.ALTERNATIVES], [
            'sma_crossover:10/30', 'sma_crossover:15/40', 'price_sma_filter:100',
            'price_sma_filter:150', 'price_sma_filter:200', 'donchian_breakout:20/10',
            'donchian_breakout:55/20', 'donchian_breakout:100/40'])
        self.assertEqual(bt.COSTS, {'base': (0.0025, 0.002), 'moderate': (0.0035, 0.0035),
                                    'high': (0.005, 0.005)})
        self.assertEqual((bt.UNIVERSE_SIZE, bt.RANDOM_RUNS, bt.RANDOM_PASS_SHARE,
                          bt.DELISTED_RECOVERY, bt.MAX_DAILY_LOSS),
                         (30, 1000, 0.95, 0.5, 0.03))

    def test_primary_target_equals_the_agent_signal(self):
        generator = random.Random(1)
        prices = [100 + generator.uniform(-5, 5) for _ in range(120)]
        enter, stay = make_market(prices).target(bt.PRIMARY, 'A')
        expected = [signal(prices[:end], 5, 20) for end in range(1, 121)]
        self.assertEqual(enter, expected)
        self.assertEqual(stay, expected)

    def test_later_prices_cannot_change_earlier_results(self):
        generator = random.Random(2)
        prices = [100.0]
        for _ in range(199):
            prices.append(prices[-1] * (1 + generator.uniform(-0.03, 0.03)))
        changed = prices[:150] + [price * 1.05 for price in prices[150:]]
        for rule in [bt.PRIMARY] + bt.ALTERNATIVES:
            curves = []
            for series in (prices, changed):
                market = make_market(series)
                curves.append(bt.run_rule(market, 1, 199, rule)['curve'][:149])
            self.assertEqual(*curves)

    def test_random_schedule_keeps_the_same_holding_spells(self):
        def spells(flags):
            text = ''.join('1' if flag else '0' for flag in flags)
            return sorted(len(part) for part in text.split('0') if part)

        generator = random.Random(3)
        seen = set()
        for _ in range(300):
            flags = [generator.random() < 0.5 for _ in range(generator.randint(1, 30))]
            mixed = bt.shuffled_schedule(flags, generator)
            self.assertEqual((len(mixed), spells(mixed)), (len(flags), spells(flags)))
        for _ in range(200):
            seen.add(tuple(bt.shuffled_schedule([True, False, False], generator)))
        self.assertEqual(len(seen), 3)


class StageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.directory = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.directory.cleanup)
        cls.root = Path(cls.directory.name)
        cls.data = cls.root / 'data'
        make_demo(cls.data, shares=10, trend=0.0015)
        cls.out = cls.root / 'out'
        cls.developed = bt.develop(cls.data, cls.out)

    def test_yearly_list_uses_only_the_previous_year(self):
        full = bt.load_market(self.data)
        cut = bt.load_market(self.data, date(2009, 12, 31))
        self.assertEqual(cut.days[-1], date(2009, 12, 31))
        self.assertTrue(all(stock.rows[-1][0] <= date(2009, 12, 31)
                            for stock in cut.stocks.values()))
        self.assertLessEqual(cut.bills[-1][0], date(2009, 12, 31))
        self.assertEqual(full.yearly_list(2010), cut.yearly_list(2010))
        with mock.patch.object(bt, 'UNIVERSE_SIZE', 3):
            cut.lists.clear()
            self.assertEqual(len(cut.yearly_list(2010)), 3)

    def test_stages_are_ordered_hidden_and_run_once(self):
        with self.assertRaisesRegex(bt.DataError, 'locked'):
            bt.develop(self.data, self.out)
        with self.assertRaisesRegex(bt.DataError, 'Run confirm first'):
            bt.judge('holdout', self.data, self.out, runs=4)
        loaded = []
        original = bt.load_market

        def spy(data, through):
            loaded.append(through)
            return original(data, through)

        with mock.patch.object(bt, 'load_market', spy):
            report = bt.judge('confirm', self.data, self.out, runs=4)
        self.assertEqual(loaded, [date(2019, 12, 31)])
        self.assertEqual([item['rule'] for item in report['results']],
                         ['sma_crossover:5/20', self.developed['locked_alternative']])
        self.assertEqual(report['evidence_label'], 'synthetic_demo_not_real_evidence')
        with self.assertRaisesRegex(bt.DataError, 'must not be repeated'):
            bt.judge('confirm', self.data, self.out, runs=4)

        path = self.out / 'confirm.json'
        saved = json.loads(path.read_text())
        for passed in ((False, False), (True, False)):
            for item, value in zip(saved['results'], passed):
                item['passed'] = value
            path.write_text(json.dumps(saved))
            if not any(passed):
                with mock.patch.object(bt, 'load_market') as loader:
                    with self.assertRaisesRegex(bt.DataError, 'stays sealed'):
                        bt.judge('holdout', self.data, self.out, runs=4)
                    loader.assert_not_called()
        with mock.patch.object(bt, 'evaluate_rule', side_effect=RuntimeError('crash')):
            with self.assertRaises(RuntimeError):
                bt.judge('holdout', self.data, self.out, runs=4)
        with self.assertRaisesRegex(bt.DataError, 'must not be repeated'):
            bt.judge('holdout', self.data, self.out, runs=4)
        (self.out / 'holdout.started').unlink()
        final = bt.judge('holdout', self.data, self.out, runs=4)
        self.assertEqual([item['rule'] for item in final['results']], ['sma_crossover:5/20'])

    def test_bad_or_short_datasets_are_refused(self):
        root = self.root / 'bad'
        make_demo(root, shares=3, first=date(2001, 1, 1), last=date(2014, 12, 24))
        with self.assertRaisesRegex(bt.DataError, 'does not cover'):
            bt.develop(root, self.root / 'bad-out')
        prices = root / 'prices' / 'FAKE01.csv'
        text = prices.read_text()
        prices.write_text(text + text.splitlines()[-1] + '\n')
        with self.assertRaisesRegex(bt.DataError, 'SHA-256 mismatch'):
            bt.load_market(root)
        write_manifest(root)
        with self.assertRaisesRegex(bt.DataError, 'unique and ascending'):
            bt.load_market(root)
        write_manifest(root, excluded={'FAKE01': 'duplicate rows'})
        self.assertNotIn('FAKE01', bt.load_market(root).stocks)


if __name__ == '__main__':
    unittest.main()
