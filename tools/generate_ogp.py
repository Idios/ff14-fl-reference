"""OGP（SNS 共有のプレビュー）画像を assets/ogp/ に作る。

画像は 1200×630 の PNG。言語ごと・ページの種類ごと（トップ等の home と5ルール）に作る。
テキストは値台帳の値ではなく画面の題名（build.py と同じ i18n の表）を使う。
ImageMagick の convert と Noto Sans CJK（韓国語・中国語）／DejaVu Sans が要る。

使い方:
    python tools/generate_ogp.py
"""

from __future__ import annotations

import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build
import i18n

SCOPES = ["home", *build.RULE_ORDER, "sim"]
ACCENTS = {
    "home": ("#3987e5", "#1e40af"),
    "secure": ("#d97706", "#f59e0b"),
    "seize": ("#7c3aed", "#8b5cf6"),
    "shatter": ("#0284c7", "#0ea5e9"),
    "naadam": ("#0d9488", "#14b8a6"),
    "triumph": ("#059669", "#10b981"),
    "sim": ("#dc2626", "#991b1b"),
}
LATIN_FONT = "DejaVu-Sans-Bold"
CJK_FONT = {
    "ja": "Noto-Sans-CJK-JP-Bold",
    "ko": "Noto-Sans-CJK-KR-Bold",
    "zh-hans": "Noto-Sans-CJK-SC-Bold",
    "zh-hant": "Noto-Sans-CJK-TC-Bold",
}
ICON_PATH = build.ASSETS / "apple-touch-icon.png"
W, H = build.OGP_W, build.OGP_H


def overlay_svg(accent: str) -> str:
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}">
  <rect x="44" y="44" width="1112" height="542" rx="24" fill="#0f172a" fill-opacity="0.58" stroke="#ffffff" stroke-opacity="0.2" stroke-width="2" />
  <rect x="68" y="44" width="1064" height="6" rx="3" fill="{accent}" />
  <circle cx="96" cy="512" r="6" fill="{accent}" />
  <line x1="88" y1="452" x2="1112" y2="452" stroke="#ffffff" stroke-opacity="0.16" stroke-width="1.5" />
</svg>"""


def fit_size(text: str, base: int, max_width: int, min_size: int) -> int:
    """幅に収まる文字の大きさ（CJK は 1em、ラテンは約 0.58em で見積もる）。"""
    units = sum(1.0 if ord(ch) > 0x2E7F else 0.58 for ch in text)
    if units <= 0:
        return base
    return max(min_size, min(base, int(max_width / units)))


def annotate_text(text: str) -> str:
    # ImageMagick の -annotate は % を展開するので逃がす
    return text.replace("%", "%%")


def render(lang: str, scope: str) -> Path:
    accent, hero_end = ACCENTS[scope]
    font = CJK_FONT.get(lang, LATIN_FONT)
    i18n.set_lang(lang)
    site_title = build.L("フロントライン早見表")
    if scope == "home":
        title = site_title
        subtitle = ""
    elif scope == "sim":
        title = build.L("ダメージ計算")
        subtitle = site_title
    else:
        name, sub = build.rule_names(scope)
        title = name
        subtitle = sub
    title_size = fit_size(title, 72 if scope in ("home", "sim") else 68, 1000, 36)
    subtitle_size = fit_size(subtitle, 40, 1000, 26) if subtitle else 0
    out = build.OGP_DIR / f"{lang}-{scope}.png"
    build.OGP_DIR.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        svg_path = Path(tmp) / "overlay.svg"
        svg_path.write_text(overlay_svg(accent), encoding="utf-8")
        cmd = [
            "convert",
            "-size", f"{W}x{H}",
            "-define", "gradient:angle=125",
            "gradient:#0f1c34-#1a2d50",
            "(",
            "-size", f"{W}x{H}",
            f"radial-gradient:{hero_end}-none",
            "-alpha", "set",
            "-channel", "A",
            "-evaluate", "multiply", "0.32",
            "+channel",
            ")",
            "-gravity", "northeast",
            "-geometry", "+0+0",
            "-compose", "over",
            "-composite",
            "(",
            "-background", "none",
            str(svg_path),
            ")",
            "-gravity", "northwest",
            "-compose", "over",
            "-composite",
            "(",
            str(ICON_PATH),
            "-resize", "120x120",
            ")",
            "-gravity", "northwest",
            "-geometry", "+88+108",
            "-compose", "over",
            "-composite",
            "+gravity",
            "-font", font,
            "-fill", "#7dd3fc",
            "-pointsize", "26",
            "-annotate", "+232+160", annotate_text("FF14 FRONTLINE"),
            "-fill", "#ffffff",
            "-pointsize", str(title_size),
            "-annotate", "+88+342", annotate_text(title),
        ]
        if subtitle:
            cmd += [
                "-fill", "#cbd5e1",
                "-pointsize", str(subtitle_size),
                "-annotate", "+88+410", annotate_text(subtitle),
            ]
        cmd += [
            "-fill", "#e2e8f0",
            "-pointsize", "24",
            "-annotate", "+118+521", annotate_text("flref.allaganeye.cc"),
            "-fill", "#94a3b8",
            "-pointsize", "20",
            "-annotate", "+960+521", annotate_text("© SQUARE ENIX"),
            "-strip",
            f"PNG24:{out}",
        ]
        subprocess.run(cmd, check=True)
    return out


def main() -> int:
    outputs = [render(lang, scope) for lang in i18n.LANGS for scope in SCOPES]
    i18n.set_lang("ja")
    print(f"Generated {len(outputs)} OGP images in {build.OGP_DIR}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
