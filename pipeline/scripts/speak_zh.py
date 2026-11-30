"""中文旁白的數字與數學符號念法（zh-TW／zh-CN），v0.4.0。

只改「送進語音引擎的文字」：字幕、narration.json 與 speak 都不變。為什麼需要：CosyVoice 的中文前端對
年份（1999 年 → 一千九百九十九年）、型號（RTX 4090）、小數與單位（3.5 GHz）、數學符號（10^9、×、≥、1/(1−p)）
的念法不穩定，同一集裡會前後不一致。這裡用固定規則先寫成中文字，語音引擎就不用猜。

    from speak_zh import normalize_zh
    normalize_zh("1999 年，GeForce 256 問世")       # → ("一九九九年，GeForce 二五六問世", [...])
    normalize_zh("4K 畫面有 8,294,400 個像素")       # → "四 K 畫面有八百二十九萬四千四百個像素"
    normalize_zh("最多快 1/(1−p) 倍，p = 0.9")       # → "最多快一除以括號一減 p 括號倍，p 等於零點九"
    normalize_zh("3.5 GHz、16 GB、7 nm、−5°C", "zh-CN")

規則（依序）：
  1. 年份：四位數＋年／年代 → 逐字念。
  2. 型號：緊接在英文字母之後（中間可有空白或連字號）的數字 → 三位以上逐字念（四零九零），一兩位念成數值（DDR 五）。
     數字後面緊接英文字母（4K、5G、8K）同樣處理。
  3. 百分比、小數、千分位、範圍（6–24 → 六到二十四）、分數（1/3 → 三分之一）、次方（10^9、x²）。
  4. 數字＋單位（GHz、GB、nm、°C、fps…）：念法在下面的表，可用 pronunciation.<語言>.json 的 "units" 覆寫。
  5. 數學符號：× ÷ = ≠ ≈ ≥ ≤ > < ± √ 與「數字之間」的 + − /。
  6. 其餘整數 → 中文數值；「2＋量詞」念「兩」。
已經寫成中文數字的文字不受影響。CLI：py -3.11 scripts/speak_zh.py zh-TW "文字"
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
DIG = "零一二三四五六七八九"
CLASSIFIERS = "個顆張條種次倍位台臺片組層塊支款項步代年月天週秒分幕句行列排圈顆道關段个颗张条种层块项组关"

UNITS_TW = {
    "GHz": "吉赫", "MHz": "兆赫", "kHz": "千赫", "Hz": "赫茲",
    "TB": "T B", "GB": "G B", "MB": "M B", "KB": "K B", "kB": "K B",
    "Gbps": "G b p s", "Mbps": "M b p s", "fps": "F P S", "FPS": "F P S",
    "nm": "奈米", "μm": "微米", "um": "微米", "mm": "毫米", "cm": "公分", "km": "公里", "m": "公尺",
    "ms": "毫秒", "ns": "奈秒", "μs": "微秒",
    "kW": "千瓦", "mW": "毫瓦", "W": "瓦", "V": "伏特", "mV": "毫伏", "A": "安培", "mA": "毫安",
    "°C": "度", "℃": "度", "°": "度", "dB": "分貝", "kg": "公斤", "g": "公克", "x": "倍", "X": "倍",
}
UNITS_CN_OVERRIDE = {"nm": "纳米", "ns": "纳秒", "cm": "厘米", "m": "米", "kg": "千克", "g": "克", "GHz": "吉赫", "Hz": "赫兹", "V": "伏特", "km": "公里"}
# 繁 → 簡（只列這個模組會產生的字）
T2S = str.maketrans("點負萬億兩約於號與個幾數開減乘為來從達這無線訊號顯記憶體儲兆赫茲奈倍", "点负万亿两约于号与个几数开减乘为来从达这无线讯号显记忆体储兆赫兹纳倍")


def cardinal(n: int) -> str:
    """整數 → 中文數值（一千零五、十二、二十萬零三百）。"""
    if n < 0:
        return "負" + cardinal(-n)
    if n < 10:
        return DIG[n]

    def sect(x: int) -> str:  # 0–9999，不含前導零的處理
        out, zero = "", False
        for unit, name in ((1000, "千"), (100, "百"), (10, "十"), (1, "")):
            d = x // unit
            x %= unit
            if d:
                if zero and out:
                    out += "零"
                out += DIG[d] + name
                zero = False
            else:
                zero = True
        return out

    parts, units, i = [], ["", "萬", "億", "兆"], 0
    while n > 0 and i < len(units):
        parts.append((n % 10000, units[i]))
        n //= 10000
        i += 1
    if n > 0:
        return ""  # 超過 10^16：交給呼叫端逐字念
    out, need_zero = "", False
    for k in range(len(parts) - 1, -1, -1):
        v, u = parts[k]
        if v == 0:
            need_zero = bool(out)
            continue
        if out and (need_zero or v < 1000):
            out += "零"
        out += sect(v) + u
        need_zero = False
    return re.sub(r"^一十", "十", out)


def digits(s: str) -> str:
    return "".join(DIG[int(c)] if c.isdigit() else c for c in s)


def number(s: str) -> str:
    """'8,294,400'、'3.50'、'12' → 中文。"""
    s = s.replace(",", "").replace("，", "")
    if "." in s:
        a, b = s.split(".", 1)
        return (cardinal(int(a)) if a else "零") + "點" + digits(b)
    c = cardinal(int(s))
    return c or digits(s)


_NUM = r"\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?"
_SUP = {"²": "平方", "³": "立方"}


def load_units(variant: str) -> dict[str, str]:
    u = dict(UNITS_TW)
    if variant == "zh-CN":
        u.update(UNITS_CN_OVERRIDE)
    p = HERE / f"pronunciation.{variant}.json"
    try:
        extra = json.loads(p.read_text(encoding="utf-8")).get("units") or {}
        for k, v in extra.items():
            u[k] = v[0] if isinstance(v, list) else v
    except (OSError, json.JSONDecodeError):
        pass
    return u


def normalize_zh(text: str, variant: str = "zh-TW") -> tuple[str, list[dict]]:
    changes: list[dict] = []
    units = load_units(variant)
    unit_alt = "|".join(sorted((re.escape(k) for k in units), key=len, reverse=True))

    def sub(pattern: str, fn, s: str, kind: str, flags: int = 0) -> str:
        def repl(m: re.Match) -> str:
            new = fn(m)
            if new is None or new == m.group(0):
                return m.group(0)
            changes.append({"from": m.group(0), "to": new, "kind": kind})
            return new
        return re.sub(pattern, repl, s, flags=flags)

    s = text
    # 0) 全形數字 → 半形；○〇（年份常見寫法）在數字之間視為 0
    s = s.translate(str.maketrans("０１２３４５６７８９．％", "0123456789.%"))
    # 1) 年份
    s = sub(r"(?<![\d.])(\d{4})\s*(年代|年)", lambda m: digits(m.group(1)) + m.group(2), s, "year")
    # 2) 型號：英文字母（可接空白／連字號）＋數字（後面不是小數點／單位）
    def model(m: re.Match) -> str | None:
        n = m.group(2)
        if m.group(3) and m.group(3) in units and not m.group(1).strip():
            return None
        return m.group(1) + (digits(n) if len(n) >= 3 else cardinal(int(n)))
    s = sub(r"([A-Za-z][\- ]?)(\d+)(?![\d.,])(" + unit_alt + r")?", lambda m: model(m), s, "model")
    #    數字緊接英文字母、且不是單位（4K、5G、8K、1080p）
    def trailing(m: re.Match) -> str | None:
        n, a = m.group(1), m.group(2)
        if a in units:
            return None
        return (digits(n) if len(n) >= 3 else cardinal(int(n))) + " " + a
    s = sub(r"(?<![\d.,A-Za-z])(\d+)([A-Za-z]{1,2})(?![A-Za-z])", trailing, s, "model")
    # 3) 百分比
    s = sub(r"(" + _NUM + r")\s*%", lambda m: "百分之" + number(m.group(1)), s, "percent")
    #    次方：10^9、2^n、x²
    s = sub(r"(" + _NUM + r"|[A-Za-z])\s*\^\s*(" + _NUM + r"|[A-Za-z])",
            lambda m: (number(m.group(1)) if m.group(1)[0].isdigit() else m.group(1) + " ") + "的" + (number(m.group(2)) if m.group(2)[0].isdigit() else " " + m.group(2) + " ") + "次方", s, "power")
    s = sub(r"(" + _NUM + r"|[A-Za-z])([²³])", lambda m: (number(m.group(1)) if m.group(1)[0].isdigit() else m.group(1) + " ") + _SUP[m.group(2)], s, "power")
    #    範圍：6–24、6~24、6-24（兩邊都是數字）
    s = sub(r"(?<![\d.])(" + _NUM + r")\s*[–—~～\-]\s*(" + _NUM + r")(?![\d.])", lambda m: number(m.group(1)) + "到" + number(m.group(2)), s, "range")
    #    分數：1/3（兩邊都是不超過三位的整數）
    s = sub(r"(?<![\d./])(\d{1,3})/(\d{1,3})(?![\d./])", lambda m: cardinal(int(m.group(2))) + "分之" + cardinal(int(m.group(1))), s, "fraction")
    # 4) 數字＋單位
    s = sub(r"(?<![\d.A-Za-z])([\-−]?)(" + _NUM + r")\s*(" + unit_alt + r")(?![A-Za-z])",
            lambda m: ("負" if m.group(1) else "") + number(m.group(2)) + (" " if re.match(r"[A-Za-z]", units[m.group(3)]) else "") + units[m.group(3)], s, "unit")
    # 5) 數學符號
    for sym, say in (("×", "乘以"), ("÷", "除以"), ("≠", "不等於"), ("≈", "約等於"), ("≥", "大於等於"), ("≤", "小於等於"), ("±", "正負"), ("√", "根號")):
        s = sub(r"\s*" + re.escape(sym) + r"\s*", lambda m, say=say: say, s, "math")
    operand = r"(?:[\dA-Za-z)）]|[零一二三四五六七八九十百千萬億點])"
    after = r"(?=\s*[\dA-Za-z(（])"
    for sym, say in ((r"\+", "加"), (r"[−]", "減"), (r"/", "除以"), (r"=", "等於"), (r">", "大於"), (r"<", "小於")):
        s = sub(r"(?<=" + operand + r")\s*" + sym + r"\s*" + after, lambda m, say=say: say, s, "math")
    #    只有兩邊有空白的連字號才當減號（避免改到 i9-14900K、Wi-Fi）
    s = sub(r"(?<=" + operand + r")\s+-\s+" + after, lambda m: "減", s, "math")
    #    算式中的括號：只在剛才處理過數學符號的句子裡念出來
    if any(c["kind"] == "math" for c in changes):
        s = sub(r"(?<=[加減乘除以於])\s*[(（]", lambda m: "括號", s, "math")
        s = sub(r"[)）]", lambda m: "括號", s, "math")
    #    負數：句首或非數字之後的 −5
    s = sub(r"(?<![\dA-Za-z零一二三四五六七八九十])[−](?=\d)", lambda m: "負", s, "math")
    # 6) 其餘數字
    def plain(m: re.Match) -> str:
        n = m.group(1)
        nxt = m.group(2)
        if n == "2" and nxt and nxt in CLASSIFIERS:
            return "兩" + nxt
        return number(n) + (nxt or "")
    s = sub(r"(?<![\d.])(" + _NUM + r")(?![\d])(\s*[" + CLASSIFIERS + r"])?", lambda m: plain(re.match(r"(" + _NUM + r")\s*(.)?", m.group(0))), s, "number")
    s = re.sub(r"[ \t]{2,}", " ", s)
    if variant == "zh-CN":
        s2 = s.translate(T2S)
        for c in changes:
            c["to"] = c["to"].translate(T2S)
        s = s2
    return s, changes


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    if len(sys.argv) < 3:
        print(__doc__)
        sys.exit(0)
    out, ch = normalize_zh(sys.argv[2], sys.argv[1])
    print(out)
    for c in ch:
        print(f"   {c['kind']:8} {c['from']} → {c['to']}")
