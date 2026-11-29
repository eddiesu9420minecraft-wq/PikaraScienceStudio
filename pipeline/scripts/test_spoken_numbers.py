# python scripts/test_spoken_numbers.py — numbers / units / per-language dictionaries / Japanese reading (no GPU, no model)
# The Japanese reading cases run only when SudachiPy + SudachiDict-core are installed (otherwise reported as skipped).
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from spoken_numbers import speak_numbers, de, en, es, fr, ja, ko  # noqa: E402
from pronunciation import PronunciationEngine, lang_for  # noqa: E402
import ja_kana  # noqa: E402

sys.stdout.reconfigure(encoding="utf-8")
ok = bad = 0


def check(got, want, what):
    global ok, bad
    if got == want:
        ok += 1
    else:
        bad += 1
        print(f"FAIL {what}: {got!r} != {want!r}")


# cardinal numbers
for n, w in [(0, "zero"), (21, "twenty-one"), (115, "one hundred fifteen"), (16000, "sixteen thousand"), (3_000_000, "three million")]:
    check(en(n), w, f"en {n}")
for n, w in [(1, "eins"), (21, "einundzwanzig"), (101, "einhunderteins"), (1001, "eintausendeins"), (16000, "sechzehntausend"),
             (1_000_000, "eine Million"), (2_500_000, "zwei Millionen fünfhunderttausend")]:
    check(de(n), w, f"de {n}")
check(de(1999, year=True), "neunzehnhundertneunundneunzig", "de year")
for n, w in [(21, "vingt et un"), (71, "soixante et onze"), (80, "quatre-vingts"), (81, "quatre-vingt-un"), (91, "quatre-vingt-onze"),
             (200, "deux cents"), (201, "deux cent un"), (1000, "mille"), (2000, "deux mille"), (16000, "seize mille"), (2_000_000, "deux millions")]:
    check(fr(n), w, f"fr {n}")
for n, w in [(21, "veintiuno"), (100, "cien"), (101, "ciento uno"), (500, "quinientos"), (16000, "dieciséis mil"),
             (21000, "veintiún mil"), (1_000_000, "un millón"), (3_000_000_000, "tres mil millones")]:
    check(es(n), w, f"es {n}")
for n, w in [(15, "십오"), (10, "십"), (160, "백육십"), (10000, "만"), (16_000_000_000, "백육십억"), (2026, "이천이십육")]:
    check(ko(n), w, f"ko {n}")
for n, w in [(15, "ジュウゴ"), (300, "サンビャク"), (600, "ロッピャク"), (800, "ハッピャク"), (3000, "サンゼン"), (8000, "ハッセン"),
             (16_000_000_000, "ヒャクロクジュウオク"), (10**12, "イッチョウ")]:
    check(ja(n), w, f"ja {n}")

# numbers + units in running text (the Korean "약 15와트" → "3W" case, Spanish "16 000")
for code, text, want in [
    ("ko-KR", "약 15와트", "약 십오와트"),
    ("ko-KR", "소비 전력은 약 15W, 3.5GHz", "소비 전력은 약 십오 와트, 삼 점 오 기가헤르츠"),
    ("es-ES", "16 000 transistores, 3,5 GHz y 1 W", "dieciséis mil transistores, tres coma cinco gigahercios y un vatio"),
    ("es-ES", "16.000 y 21 W", "dieciséis mil y veintiún vatios"),
    ("de-DE", "16.000 Transistoren, 3,5 GHz, 1 W", "sechzehntausend Transistoren, drei Komma fünf Gigahertz, ein Watt"),
    ("fr-FR", "16 000 transistors, 3,5 GHz, 15 W, 20 %", "seize mille transistors, trois virgule cinq gigahertz, quinze watts, vingt pour cent"),
    ("en-US", "3.5 GHz and 1 W, 15W", "3.5 gigahertz and 1 watt, 15 watts"),
    ("ja-JP", "ヤク 15 ワット", "ヤク ジュウゴ ワット"),
    ("ja-JP", "160億個", "ヒャクロクジュウオクコ"),
    ("ja-JP", "1個と6個", "イッコ と ロッコ"),
    ("zh-TW", "約 15W", "約 15W"),  # Chinese: left to CosyVoice's own frontend
    ("de-DE", "RTX4050", "RTX4050"),  # glued to letters: a model name, not a number
]:
    check(speak_numbers(code, text)[0], want, f"{code} {text}")

# per-language dictionaries: each language reads only its own file (no fallback to another language's dictionary)
for code, text, want in [
    ("ko-KR", "GPU 전력은 약 15W", "지피유 전력은 약 십오 와트"),
    ("de-DE", "NVIDIA mit 3,5 GHz", "Nvidia mit drei Komma fünf Gigahertz"),
    ("es-ES", "CUDA en NVIDIA", "CUDA en Nvidia"),
    ("ja-JP", "ソラ ワ ヤク 15 ワット GPU", "ソラ ワ ヤク ジュウゴ ワット ジーピーユー"),
    ("zh-TW", "用 CUDA 跑 GPU，15W", "用 酷達 跑 G P U，15W"),
    ("en", "NVIDIA CUDA uses 15W", "Nvidia Cuda uses 15 watts"),
]:
    check(PronunciationEngine(code).apply(text)[0], want, f"dict {code} {text}")
for v, want in [("ja-JP", "ja-JP"), ("ko", "ko-KR"), ("de-DE", "de-DE"), ("en-US", "en"), ("zh", "zh-TW"), ("it-IT", None)]:
    check(lang_for(v), want, f"lang_for {v}")

skipped = 0
if ja_kana.available():
    for text, want in [
        ("空はなぜ青いのでしょうか？", "ソラ ワ ナゼ アオイ ノ デショウ カ？"),
        ("日本のGPUは約15W", "ニホン ノ ジーピーユー ワ ヤク ジュウゴ ワット"),
        ("東京へ行く", "トウキョウ エ イク"),
        ("本を読む", "ホン オ ヨム"),
    ]:
        check(PronunciationEngine("ja-JP").apply(text)[0], want, f"ja reading {text}")
else:
    skipped = 4
    print(f"skip: Japanese reading cases (SudachiPy not installed: {ja_kana.unavailable_reason()[:60]})")

print(f"\n{ok}/{ok + bad} cases passed" + (f", {skipped} skipped" if skipped else ""))
sys.exit(1 if bad else 0)
