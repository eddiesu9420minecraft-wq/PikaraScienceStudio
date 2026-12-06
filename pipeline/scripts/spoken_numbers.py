"""Numbers and units → words for the TTS text of non-Chinese videos (ja, ko, de, fr, es; units only for en).

Only the text sent to the voice engine changes; subtitles keep the digits. Why: in cross-lingual mode CosyVoice 3
sometimes reads digits with the reference voice's (Chinese) habits — measured on the Mac mini: Korean "약 15와트"
was heard as "약 3W", Spanish "16 000" lost its grouping. Spelling the number in the video language removes the guess.

    from spoken_numbers import speak_numbers
    speak_numbers("ko-KR", "약 15와트")        # → ("약 십오와트", [{"from": "15", "to": "십오", ...}])
    speak_numbers("ja-JP", "160億個")          # → "ヒャクロクジュウオク コ"  (katakana, CosyVoice's Japanese input)
    speak_numbers("de-DE", "3,5 GHz")          # → "drei Komma fünf Gigahertz"

Separators follow each language's convention: en/ja/ko "16,000.5"; de/es "16.000,5"; fr "16 000,5". A separator
followed by exactly three digits (and more groups) is a thousands separator, otherwise a decimal mark.
Units (a short table per language, after a number only) come from pronunciation.<code>.json "units".
Years and ordinals are not special-cased except German 1100–1999 (neunzehnhundert…); numbers above 10^15 stay
as digits.
CLI: python scripts/spoken_numbers.py ko-KR "약 15와트"
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent

# ----------------------------------------------------------------------------------------------- English
_EN_1 = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split()
_EN_10 = "_ _ twenty thirty forty fifty sixty seventy eighty ninety".split()


def en(n: int) -> str:
    if n < 20:
        return _EN_1[n]
    if n < 100:
        return _EN_10[n // 10] + ("-" + _EN_1[n % 10] if n % 10 else "")
    if n < 1000:
        return _EN_1[n // 100] + " hundred" + (" " + en(n % 100) if n % 100 else "")
    for v, w in ((10**12, "trillion"), (10**9, "billion"), (10**6, "million"), (1000, "thousand")):
        if n >= v:
            return en(n // v) + " " + w + (" " + en(n % v) if n % v else "")
    return str(n)


# ----------------------------------------------------------------------------------------------- German
_DE_1 = "null eins zwei drei vier fünf sechs sieben acht neun zehn elf zwölf dreizehn vierzehn fünfzehn sechzehn siebzehn achtzehn neunzehn".split()
_DE_10 = "_ _ zwanzig dreißig vierzig fünfzig sechzig siebzig achtzig neunzig".split()


def _de_lt1000(n: int, final: bool = True) -> str:
    """0 < n < 1000; final=False: 'ein' instead of 'eins' (eintausend, einhundert)."""
    if n == 1:
        return "eins" if final else "ein"
    if n < 20:
        return _DE_1[n]
    if n < 100:
        o = n % 10
        return (("ein" if o == 1 else _DE_1[o]) + "und" if o else "") + _DE_10[n // 10]
    h, r = divmod(n, 100)
    return ("ein" if h == 1 else _DE_1[h]) + "hundert" + (_de_lt1000(r, final) if r else "")


def de(n: int, year: bool = False) -> str:
    if n == 0:
        return "null"
    if year and 1100 <= n <= 1999:
        h, r = divmod(n, 100)
        return _DE_1[h] + "hundert" + (_de_lt1000(r) if r else "")
    out = []
    for v, one, many in ((10**12, "eine Billion", "Billionen"), (10**9, "eine Milliarde", "Milliarden"), (10**6, "eine Million", "Millionen")):
        if n >= v:
            q, n = divmod(n, v)
            out.append(one if q == 1 else f"{_de_lt1000(q, False)} {many}")
    words = " ".join(out)
    tail = ""
    if n >= 1000:
        q, n = divmod(n, 1000)
        tail = ("ein" if q == 1 else _de_lt1000(q, False)) + "tausend"
    if n:
        tail += _de_lt1000(n)
    return (words + " " + tail).strip()


# ----------------------------------------------------------------------------------------------- French
_FR_1 = "zéro un deux trois quatre cinq six sept huit neuf dix onze douze treize quatorze quinze seize dix-sept dix-huit dix-neuf".split()
_FR_10 = {2: "vingt", 3: "trente", 4: "quarante", 5: "cinquante", 6: "soixante"}


def _fr_lt100(n: int) -> str:
    if n < 20:
        return _FR_1[n]
    t, o = divmod(n, 10)
    if t in (7, 9):  # soixante-dix…, quatre-vingt-dix…
        base = "soixante" if t == 7 else "quatre-vingt"
        r = 10 + o
        return base + (" et onze" if t == 7 and o == 1 else "-" + _FR_1[r])
    if t == 8:
        return "quatre-vingts" if o == 0 else "quatre-vingt-" + _FR_1[o]
    return _FR_10[t] + ("" if o == 0 else " et un" if o == 1 else "-" + _FR_1[o])


def _fr_lt1000(n: int, plural_ok: bool = True) -> str:
    h, r = divmod(n, 100)
    if h == 0:
        return _fr_lt100(r)
    head = "cent" if h == 1 else _FR_1[h] + " cent" + ("s" if r == 0 and plural_ok else "")
    return head + (" " + _fr_lt100(r) if r else "")


def fr(n: int) -> str:
    if n == 0:
        return "zéro"
    out = []
    for v, w in ((10**12, "billion"), (10**9, "milliard"), (10**6, "million")):
        if n >= v:
            q, n = divmod(n, v)
            out.append(f"{_fr_lt1000(q)} {w}{'s' if q > 1 else ''}")
    if n >= 1000:
        q, n = divmod(n, 1000)
        out.append("mille" if q == 1 else _fr_lt1000(q, plural_ok=False) + " mille")
    if n:
        out.append(_fr_lt1000(n))
    return " ".join(out)


# ----------------------------------------------------------------------------------------------- Spanish
_ES_1 = ("cero uno dos tres cuatro cinco seis siete ocho nueve diez once doce trece catorce quince dieciséis diecisiete "
         "dieciocho diecinueve veinte veintiuno veintidós veintitrés veinticuatro veinticinco veintiséis veintisiete "
         "veintiocho veintinueve").split()
_ES_10 = "_ _ _ treinta cuarenta cincuenta sesenta setenta ochenta noventa".split()
_ES_100 = "_ ciento doscientos trescientos cuatrocientos quinientos seiscientos setecientos ochocientos novecientos".split()


def _es_lt1000(n: int, apocope: bool = False) -> str:
    """apocope: 'un'/'veintiún' before mil / millones."""
    if n == 100:
        return "cien"
    h, r = divmod(n, 100)
    parts = [_ES_100[h]] if h else []
    if r:
        if r < 30:
            w = _ES_1[r]
        else:
            t, o = divmod(r, 10)
            w = _ES_10[t] + (" y " + _ES_1[o] if o else "")
        if apocope and w.endswith("uno"):
            w = w[:-3] + ("ún" if w.endswith("iuno") else "un")
        parts.append(w)
    return " ".join(parts)


def es(n: int) -> str:
    if n == 0:
        return "cero"
    out = []
    if n >= 10**12:
        q, n = divmod(n, 10**12)
        out.append("un billón" if q == 1 else f"{_es_lt1000(q, True)} billones")
    if n >= 10**6:
        q, n = divmod(n, 10**6)
        if q == 1:
            out.append("un millón")
        else:
            hi, lo = divmod(q, 1000)  # mil millones
            w = (("mil" if hi == 1 else _es_lt1000(hi, True) + " mil") + (" " + _es_lt1000(lo, True) if lo else "")) if hi else _es_lt1000(lo, True)
            out.append(w + " millones")
    if n >= 1000:
        q, n = divmod(n, 1000)
        out.append("mil" if q == 1 else _es_lt1000(q, True) + " mil")
    if n:
        out.append(_es_lt1000(n))
    return " ".join(out)


# ----------------------------------------------------------------------------------------------- Korean (Sino-Korean)
_KO_D = "영 일 이 삼 사 오 육 칠 팔 구".split()


def _ko_lt10000(n: int) -> str:
    s = ""
    for v, w in ((1000, "천"), (100, "백"), (10, "십")):
        q, n = divmod(n, v)
        if q:
            s += ("" if q == 1 else _KO_D[q]) + w
    return s + (_KO_D[n] if n else "")


def ko(n: int) -> str:
    if n == 0:
        return "영"
    out = []
    for v, w in ((10**12, "조"), (10**8, "억"), (10**4, "만")):
        if n >= v:
            q, n = divmod(n, v)
            out.append(("" if (q == 1 and w == "만") else _ko_lt10000(q)) + w)
    if n:
        out.append(_ko_lt10000(n))
    return " ".join(out)


# ----------------------------------------------------------------------------------------------- Japanese (katakana)
_JA_D = "ゼロ イチ ニ サン ヨン ゴ ロク ナナ ハチ キュウ".split()
_JA_100 = {1: "ヒャク", 3: "サンビャク", 6: "ロッピャク", 8: "ハッピャク"}
_JA_1000 = {1: "セン", 3: "サンゼン", 8: "ハッセン"}


def _ja_lt10000(n: int) -> str:
    s = ""
    q, n = divmod(n, 1000)
    if q:
        s += _JA_1000.get(q, _JA_D[q] + "セン")
    q, n = divmod(n, 100)
    if q:
        s += _JA_100.get(q, _JA_D[q] + "ヒャク")
    q, n = divmod(n, 10)
    if q:
        s += ("" if q == 1 else _JA_D[q]) + "ジュウ"
    return s + (_JA_D[n] if n else "")


def ja(n: int) -> str:
    if n == 0:
        return "ゼロ"
    out = []
    for v, w in ((10**12, "チョウ"), (10**8, "オク"), (10**4, "マン")):
        if n >= v:
            q, n = divmod(n, v)
            g = _ja_lt10000(q)
            if w == "チョウ" and q % 10 in (1, 8) and q % 100 != 11:  # イッチョウ, ハッチョウ, ジュッチョウ
                g = g[:-2] + "イッ" if g.endswith("イチ") else g[:-2] + "ハッ" if g.endswith("ハチ") else g
            if w == "チョウ" and g.endswith("ジュウ"):
                g = g[:-3] + "ジュッ"
            out.append(g + w)
    if n:
        out.append(_ja_lt10000(n))
    return "".join(out)


# counters whose first sound doubles the number's last mora after 1, 6, 8, 10, 100 (個 → イッコ, ロッコ, ハッコ, ジュッコ)
_JA_COUNTER = {"個": "コ", "回": "カイ"}
_JA_GEMINATE = {"イチ": "イッ", "ロク": "ロッ", "ハチ": "ハッ", "ジュウ": "ジュッ", "ヒャク": "ヒャッ"}
_JA_MULT = {"万": 10**4, "億": 10**8, "兆": 10**12}
_KO_MULT = {"만": 10**4, "억": 10**8, "조": 10**12}


# ----------------------------------------------------------------------------------------------- shared
SPELL = {"en": en, "de": de, "fr": fr, "es": es, "ko": ko, "ja": ja}
POINT = {"en": "point", "de": "Komma", "fr": "virgule", "es": "coma", "ko": "점", "ja": "テン"}
MINUS = {"en": "minus", "de": "minus", "fr": "moins", "es": "menos", "ko": "마이너스", "ja": "マイナス"}
DIGIT = {
    "en": _EN_1[:10], "de": _DE_1[:10], "fr": _FR_1[:10], "es": _ES_1[:10], "ko": _KO_D, "ja": _JA_D,
}
# thousands / decimal marks per language
SEP = {"en": (",", "."), "ja": (",", "."), "ko": (",", "."), "de": (".", ","), "es": (".", ","), "fr": (" ", ",")}
_NBSP = "   "


def _units(code: str) -> dict[str, str]:
    p = HERE / f"pronunciation.{code}.json"
    try:
        return json.loads(p.read_text(encoding="utf-8")).get("units", {}) or {}
    except (OSError, ValueError):
        return {}


def unit_word(u: str | list, one: bool) -> str:
    """units entry: a word, or [singular, plural]."""
    if isinstance(u, list):
        return u[0] if one or len(u) == 1 else u[1]
    return u


def _number_re(lang: str) -> re.Pattern:
    th = re.escape(SEP[lang][0]) if lang != "fr" else f"[ {_NBSP}]"
    # also accept the other convention's thousands mark when the groups are unambiguous (16,000 in a Spanish text)
    alt = f"[., {_NBSP}]" if lang in ("de", "es", "fr") else ","
    dec = "[.,]"
    return re.compile(rf"(?<![A-Za-z0-9.,\-])(-)?(\d{{1,3}}(?:(?:{th}|{alt})\d{{3}})+|\d+)(?:{dec}(\d+))?(?![\d])")


def to_words(lang: str, sign: str | None, n: int, frac: str | None, year: bool = False) -> str | None:
    if n >= 10**15:
        return None
    w = de(n, year=True) if (lang == "de" and year) else SPELL[lang](n)
    if frac:
        w += " " + POINT[lang] + " " + " ".join(DIGIT[lang][int(d)] for d in frac)
    return (MINUS[lang] + " " + w) if sign else w


def speak_numbers(code: str, text: str) -> tuple[str, list[dict]]:
    """Spell numbers (and the units right after them) in the video language. zh / unknown → unchanged."""
    lang = code.split("-")[0].lower()
    if lang not in SPELL:
        return text, []
    units = _units(code)
    unit_alt = "|".join(re.escape(u) for u in sorted(units, key=len, reverse=True))
    changes: list[dict] = []
    if lang == "en":  # CosyVoice reads English numbers itself (A/B WER 0–0.06); only units after numbers
        if not unit_alt:
            return text, []
        pat = re.compile(rf"(?<![\w.])(\d[\d,]*(?:\.\d+)?)(\s?)({unit_alt})(?![A-Za-z])")

        def unit_only(m: re.Match) -> str:
            w = unit_word(units[m.group(3)], m.group(1) == "1")
            changes.append({"from": m.group(3), "to": w, "kind": "unit", "source": "rule"})
            return m.group(1) + " " + w
        return pat.sub(unit_only, text), changes

    num = _number_re(lang)
    unit_pat = re.compile(rf"\s?({unit_alt})(?![A-Za-z])") if unit_alt else None
    out, pos = [], 0
    for m in num.finditer(text):
        sign, ip, frac = m.group(1), m.group(2), m.group(3)
        n, end = int(re.sub(r"\D", "", ip)), m.end()
        # Japanese 160億 / 3.5万: the kanji multiplier belongs to the number (Korean 160억 stays: 억 is already Hangul)
        if lang == "ja" and end < len(text) and text[end] in _JA_MULT:
            mult = _JA_MULT[text[end]]
            if frac:
                n, frac = int(round((n + int(frac) / 10 ** len(frac)) * mult)), None
            else:
                n *= mult
            end += 1
        prev = text[max(0, m.start() - 3):m.start()]
        year = lang == "de" and not frac and re.fullmatch(r"\d{4}", ip) is not None and not re.search(r"[€$£]\s*$", prev)
        w = to_words(lang, sign, n, frac, year)
        if w is None:
            continue
        tail = ""
        if unit_pat:
            u = unit_pat.match(text, end)
            if u:
                uw = unit_word(units[u.group(1)], n == 1 and not frac)
                if not frac and lang == "es" and w.endswith("uno"):  # un vatio, veintiún vatios
                    w = w[:-3] + ("ún" if w.endswith("iuno") else "un")
                if not frac and lang == "de" and w.endswith("eins"):  # ein Watt
                    w = w[:-1]
                tail = " " + uw
                end = u.end()
                changes.append({"from": u.group(1), "to": uw, "kind": "unit", "source": "rule"})
        if lang == "ja" and not tail and not frac:
            c = re.match(r"\s?(個|回)", text[end:])
            if c:
                w = re.sub(r"(イチ|ロク|ハチ|ジュウ|ヒャク)$", lambda x: _JA_GEMINATE[x.group(1)], w)
                tail = _JA_COUNTER[c.group(1)]
                end += c.end()
        changes.append({"from": text[m.start():end], "to": w + tail, "kind": "number", "source": "rule"})
        pre = " " if lang in ("ja", "ko") and m.start() > 0 and not text[m.start() - 1].isspace() else ""
        post = " " if lang == "ja" and end < len(text) and not text[end].isspace() and text[end] not in "、。，,.？！?!）)」" else ""
        out.append(text[pos:m.start()] + pre + w + tail + post)
        pos = end
    out.append(text[pos:])
    s = "".join(out)
    if lang == "ko":
        s = re.sub(r"(?<=[가-힣])(?=[a-zA-Z])", " ", s)
    return re.sub(r"[ \t]{2,}", " ", s), changes


if __name__ == "__main__":
    if len(sys.argv) < 3:
        sys.exit('usage: python scripts/spoken_numbers.py <ja-JP|ko-KR|de-DE|fr-FR|es-ES|en-US> "text"')
    t, ch = speak_numbers(sys.argv[1], " ".join(sys.argv[2:]))
    sys.stdout.reconfigure(encoding="utf-8")
    print(t)
    for c in ch:
        print("  ", c)
