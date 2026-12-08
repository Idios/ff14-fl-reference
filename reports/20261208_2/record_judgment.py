"""韓国版の起点（COM-ROT-ANCHOR-KO）の採否を、判定の記録に書く。

2026-12-08 のユーザーの指示と、2026-12-10 の追確認（12-10＝オンサル・ハカイル。
ユーザーが信用すると判断）を記録する。値（2026-12-09）は変わらない。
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
    want = {
        "採否": "○",
        "判定時の値": row.value,
        "判定日": "2026-12-10",
        "判定のもと": "ユーザーの指示（会話。韓国版プレイヤーの申告 2026-12-07〜10）",
    }
    if old and all(old[k] == v for k, v in want.items()):
        print("判定の記録は最新（変更なし）")
        return 0
    print(
        ledger.record_judgment(
            "COM-ROT-ANCHOR-KO",
            want["採否"],
            want["判定時の値"],
            want["判定日"],
            want["判定のもと"],
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
