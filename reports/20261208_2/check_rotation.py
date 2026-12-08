"""台帳から日本版・韓国版の日替わりを計算して表示する（2026-12-08 の韓国版の見直し用）。

値は台帳（frontline/data/ledger/common.md）から build.rotation() で取る。日付をここに書かない。
使い方: python reports/20261208_2/check_rotation.py
"""

from __future__ import annotations

import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "frontline" / "tools"))
import build  # noqa: E402

OBSERVED = [date(2026, 12, 7), date(2026, 12, 8), date(2026, 12, 9), date(2026, 12, 10)]


def main() -> int:
    d = build.load()
    cal = {}
    for lg in ("ja", "ko"):
        cycle, anchor, anchor_rule = build.rotation(d, lg)
        a = date(*anchor)
        base = cycle.index(anchor_rule)
        print(f"{lg}: 起点 {a} = {anchor_rule} / 周期 {len(cycle)}日 {'→'.join(cycle)}")
        for day in OBSERVED:
            n = (day - a).days % len(cycle)
            print(f"  {day}: {cycle[(base + n) % len(cycle)]}")
        cal[lg] = (cycle, a)
    cycle, a_ja = cal["ja"]
    _, a_ko = cal["ko"]
    diff = (a_ko - a_ja).days
    print(f"起点の差: {diff}日（周期 {len(cycle)}日で割った余り {diff % len(cycle)}）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
