"""py -3.11 scripts/test_speak_zh.py — 中文數字與數學符號念法的測試。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
sys.stdout.reconfigure(encoding="utf-8")
from speak_zh import cardinal, normalize_zh  # noqa: E402

CARD = {0: "零", 7: "七", 10: "十", 12: "十二", 20: "二十", 105: "一百零五", 110: "一百一十", 1005: "一千零五", 1010: "一千零一十",
        10000: "一萬", 10001: "一萬零一", 16384: "一萬六千三百八十四", 100000: "十萬", 200300: "二十萬零三百", 8294400: "八百二十九萬四千四百",
        100000000: "一億", 100010000: "一億零一萬", 1000000000000: "一兆"}

CASES = [
    ("zh-TW", "1999 年，GeForce 256 問世", "一九九九年，GeForce 二五六問世"),
    ("zh-TW", "1980 年代的個人電腦", "一九八零年代的個人電腦"),
    ("zh-TW", "4K 畫面有 8,294,400 個像素", "四 K 畫面有八百二十九萬四千四百個像素"),
    ("zh-TW", "RTX 4090 有 16384 個核心", "RTX 四零九零有一萬六千三百八十四個核心"),
    ("zh-TW", "DDR5 與 USB 3.2", "DDR五與 USB 三點二"),
    ("zh-TW", "時脈 3.5 GHz、記憶體 16 GB、製程 7 nm", "時脈三點五吉赫、記憶體十六 G B、製程七奈米"),
    ("zh-TW", "有 10% 無法平行", "有百分之十無法平行"),
    ("zh-TW", "快了 12.5%", "快了百分之十二點五"),
    ("zh-TW", "通常是 6–24 個核心", "通常是六到二十四個核心"),
    ("zh-TW", "佔了 1/3 的面積", "佔了三分之一的面積"),
    ("zh-TW", "大約 10^9 個電晶體", "大約十的九次方個電晶體"),
    ("zh-TW", "面積是 x²", "面積是x 平方"),
    ("zh-TW", "3 × 4 = 12", "三乘以四等於十二"),
    ("zh-TW", "溫度 ≥ 87°C 就降速", "溫度大於等於八十七度就降速"),
    ("zh-TW", "加速上限是 1/(1−p)，p = 0.9", "加速上限是一除以括號一減p括號，p等於零點九"),
    ("zh-TW", "只要 2 個核心", "只要兩個核心"),
    ("zh-TW", "有 2 GB", "有二 G B"),
    ("zh-TW", "每秒 60 fps", "每秒六十 F P S"),
    ("zh-TW", "i9-14900K 與 Wi-Fi", "i九-一四九零零 K 與 Wi-Fi"),
    ("zh-TW", "已經寫成中文的一九九九年不受影響", "已經寫成中文的一九九九年不受影響"),
    ("zh-TW", "降到 −5°C", "降到負五度"),
    ("zh-CN", "有 2 个核心，快了 12.5%", "有两个核心，快了百分之十二点五"),
    ("zh-CN", "制程 7 nm", "制程七纳米"),
]

bad = 0
for n, want in CARD.items():
    got = cardinal(n)
    if got != want:
        bad += 1
        print(f"✗ cardinal({n}) = {got}（應為 {want}）")
for variant, src, want in CASES:
    got, _ = normalize_zh(src, variant)
    norm = lambda x: x.replace(" ", "")  # noqa: E731  空白不影響念法
    if norm(got) != norm(want):
        bad += 1
        print(f"✗ [{variant}] {src}\n    得到 {got}\n    應為 {want}")
print(f"{len(CARD) + len(CASES) - bad}/{len(CARD) + len(CASES)} 通過")
sys.exit(1 if bad else 0)
