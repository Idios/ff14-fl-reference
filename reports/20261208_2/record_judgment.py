"""韓国版の起点（COM-ROT-ANCHOR-KO）の採否を、判定の記録に書く。

2026-12-08 のユーザーの指示（韓国版プレイヤーの申告を採用する）を記録する。
使い方: python reports/20261208_2/record_judgment.py
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "frontline" / "tools"))
import ledger  # noqa: E402


def main() -> int:
    table = ledger.find_table(ledger.JUDGE_MD, ledger.JUDGE_COLS)
    rows = {c[0]: dict(zip(ledger.JUDGE_COLS, c)) for c in (table[0] if table else [])}
    row = next((r for led in ledger.load_all()[0] for r in led.rows if r.id == "COM-ROT-ANCHOR-KO"), None)
    if row is None:
        print("COM-ROT-ANCHOR-KO が台帳にない")
        return 2
    old = rows.get("COM-ROT-ANCHOR-KO")
    if old and old["採否"] == "○" and old["判定時の値"] == row.value:
        print("判定の記録は最新（変更なし）")
        return 0
    print(
        ledger.record_judgment(
            "COM-ROT-ANCHOR-KO",
            "○",
            row.value,
            "2026-12-08",
            "ユーザーの指示（会話。韓国版プレイヤーの申告 2026-12-07〜09）",
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
