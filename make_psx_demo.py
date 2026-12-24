"""Create a fake PSX dataset for exercising psx_backtest.py. Never evidence."""
import argparse
import csv
import json
import math
import random
from datetime import date, timedelta
from pathlib import Path

from psx_backtest import PRICE_FIELDS, file_sha256


def write_csv(path, fields, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('w', newline='', encoding='utf-8') as handle:
        writer = csv.writer(handle, lineterminator='\n')
        writer.writerow(fields)
        writer.writerows(rows)


def write_manifest(root, excluded=None):
    files = {path.relative_to(root).as_posix(): file_sha256(path)
             for path in sorted(root.rglob('*.csv'))}
    (root / 'manifest.json').write_text(json.dumps({
        'kind': 'synthetic', 'provider': 'make_psx_demo.py random numbers',
        'permission': 'generated locally, no market data', 'retrieved_on': '2026-12-24',
        'excluded': excluded or {}, 'files': files}, indent=2) + '\n', encoding='utf-8')


def make_demo(root, *, shares=45, first=date(2001, 1, 1), last=date(2026, 12, 31),
              seed=7, trend=0.0):
    """Random walks; `trend` above 0 adds persistence a trend rule can use."""
    root = Path(root)
    if root.exists() and any(root.iterdir()):
        raise ValueError(f'{root} is not empty')
    generator = random.Random(seed)
    days = [first + timedelta(days=offset) for offset in range((last - first).days + 1)]
    days = [day for day in days if day.weekday() < 5]
    symbols, dividends = [], []
    for index in range(shares):
        symbol = f'FAKE{index:02d}'
        symbols.append((symbol, 1))
        stop = len(days) if index % 9 else int(len(days) * generator.uniform(0.3, 0.9))
        split = generator.randrange(len(days)) if index % 5 == 0 else None
        price, drift, rows = generator.uniform(20, 300), 0.0, []
        size = generator.uniform(4, 8)
        for at in range(stop):
            drift = 0.97 * drift + generator.gauss(0, trend)
            opened = price * math.exp(generator.gauss(0, 0.004))
            closed = opened * math.exp(max(-0.04, min(0.04, generator.gauss(drift, 0.015))))
            factor = 0.5 if split is not None and at < split else 1.0
            high, low = max(opened, closed) * 1.004, min(opened, closed) * 0.996
            volume = 0 if generator.random() < 0.01 else int(10 ** generator.gauss(size, 0.2))
            rows.append((days[at], *(f'{value:.6f}' for value in (opened, high, low, closed)),
                         volume, factor))
            if at % 250 == 200 and index % 2:
                dividends.append((symbol, days[at], f'{closed / factor * 0.03:.4f}'))
            price = closed
        write_csv(root / 'prices' / f'{symbol}.csv', PRICE_FIELDS, rows)
    write_csv(root / 'symbols.csv', ['symbol', 'ordinary'], symbols)
    write_csv(root / 'dividends.csv', ['symbol', 'ex_date', 'amount'], dividends)
    write_csv(root / 'price_limits.csv', ['date', 'percent', 'rupees'], [(first, 7.5, 1)])
    write_csv(root / 'tbills.csv', ['date', 'annual_percent'],
              [(day, 10) for day in days[::60]])
    write_manifest(root)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path)
    parser.add_argument('--trend', type=float, default=0.0)
    arguments = parser.parse_args()
    make_demo(arguments.output, trend=arguments.trend)
    print(f'Wrote synthetic data to {arguments.output}')
