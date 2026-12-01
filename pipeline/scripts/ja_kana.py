"""Japanese text → spaced katakana for CosyVoice 3 (its documented Japanese input; kanji would be read as Chinese).

Order: manual readings (pronunciation.ja-JP.json "terms" and the project's pronunciation.user.ja-JP.json — proper
nouns, words with several readings) → numbers and units (spoken_numbers.py) → SudachiPy + SudachiDict-core
(Apache-2.0) readings, split in mode C (words, with verb endings as separate tokens: ミエ マス). Particles are written
as pronounced: は → ワ, へ → エ, を → オ. Punctuation stays attached to the previous word.

SudachiPy is optional. Without it `available()` is False and callers keep the old behaviour (a speak with kanji is
rejected before synthesis). Install it into the voice environment with:
    pip install "sudachipy>=0.7,<0.8" sudachidict_core
(about 75 MB of dictionary; see docs/I18N_VIDEO_REPORT.md for the licence check).

    from ja_kana import to_katakana
    to_katakana("空はなぜ青いのでしょうか？")   # → ("ソラ ワ ナゼ アオイ ノ デショウ カ？", {...})
CLI: python scripts/ja_kana.py "このチップには160億個のトランジスタがあります。"
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
from spoken_numbers import speak_numbers  # noqa: E402

_PUNCT = set("、。，．・？！?!「」『』（）()…―ー〜~：；:;,.　 ")
_PARTICLE = {"は": "ワ", "へ": "エ", "を": "オ"}
_KANA_KANJI = re.compile(r"[぀-ゟ㐀-鿿豈-﫿]")  # hiragana or kanji
_KATA_OK = re.compile(r"^[゠-ヿㇰ-ㇿ\s、。？！?!「」『』（）()…ー〜：；,.]*$")
_tok = None
_err = None


def _tokenizer():
    global _tok, _err
    if _tok is None and _err is None:
        try:
            from sudachipy import Dictionary  # type: ignore
            _tok = Dictionary(dict="core").create()
        except Exception as e:  # not installed / no dictionary
            _err = f"{type(e).__name__}: {e}"
    return _tok


def available() -> bool:
    return _tokenizer() is not None


def unavailable_reason() -> str:
    _tokenizer()
    return _err or ""


def needs_reading(text: str) -> bool:
    """Has kanji or hiragana → not yet the katakana CosyVoice needs."""
    return bool(_KANA_KANJI.search(text))


def manual_terms(extra: list[Path] | None = None) -> list[tuple[str, str]]:
    """(surface, katakana) from pronunciation.ja-JP.json, the project's pronunciation.user.ja-JP.json and extra
    files, later files winning; longest surface first."""
    terms: dict[str, str] = {}
    for p in [HERE / "pronunciation.ja-JP.json", ROOT / "pronunciation.user.ja-JP.json", *(extra or [])]:
        try:
            doc = json.loads(Path(p).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        for e in doc.get("terms", []):
            if e.get("term") and isinstance(e.get("say"), str):
                terms[e["term"]] = e["say"]
    return sorted(terms.items(), key=lambda kv: -len(kv[0]))


def _sudachi_words(chunk: str) -> list[tuple[str, bool]]:
    """[(reading, is_punct)] for a chunk without manual terms."""
    from sudachipy import SplitMode  # type: ignore
    out = []
    for m in _tokenizer().tokenize(chunk, SplitMode.C):
        s = m.surface()
        if not s.strip():
            continue
        pos = m.part_of_speech()[0]
        if pos in ("補助記号", "空白") or all(c in _PUNCT for c in s):
            out.append((s, True))
            continue
        r = m.reading_form()
        if pos == "助詞" and s in _PARTICLE:
            r = _PARTICLE[s]
        # unknown words come back as their surface (Latin brand names…): keep, reported as unresolved
        out.append((r if r else s, False))
    return out


def to_katakana(text: str, extra_dicts: list[Path] | None = None) -> tuple[str, dict]:
    """Spaced katakana reading of `text`. Raises RuntimeError when SudachiPy is not installed."""
    if not available():
        raise RuntimeError(f"SudachiPy is not installed ({unavailable_reason()})")
    terms = manual_terms(extra_dicts)
    pieces: list[tuple[str, bool, bool]] = []  # (text, is_punct, fixed)
    manual, unresolved = [], []
    i = 0
    buf = ""

    def flush():
        nonlocal buf
        if buf:
            spoken, _ = speak_numbers("ja-JP", buf)
            pieces.extend((r, p, False) for r, p in _sudachi_words(spoken))
            buf = ""
    while i < len(text):
        for surf, say in terms:
            if text.startswith(surf, i):
                # Latin terms need a letter boundary (GPU, not GPUs' inner part)
                if surf[-1:].isascii() and i + len(surf) < len(text) and text[i + len(surf)].isascii() and text[i + len(surf)].isalnum():
                    continue
                flush()
                pieces.append((say, False, True))
                manual.append({"from": surf, "to": say})
                i += len(surf)
                break
        else:
            buf += text[i]
            i += 1
    flush()
    words: list[str] = []
    for r, punct, fixed in pieces:
        if punct:
            r = {"?": "？", "!": "！", ",": "、", ".": "。", " ": "", "　": ""}.get(r, r)
            if words:
                words[-1] += r
            elif r:
                words.append(r)
            continue
        if not fixed and not _KATA_OK.match(r):
            unresolved.append(r)
        words.append(r)
    out = ""
    for w in words:
        if w:
            out += ("" if not out or out[-1] in "、。？！「（" else " ") + w
    out = re.sub(r"\s+", " ", out).strip()
    return out, {"source": "sudachi", "manual": manual, "unresolved": unresolved}


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    if len(sys.argv) < 2:
        sys.exit('usage: python scripts/ja_kana.py "日本語の文"')
    if not available():
        print(f"SudachiPy not available: {unavailable_reason()}", file=sys.stderr)
        sys.exit(3)
    r, info = to_katakana(" ".join(sys.argv[1:]))
    print(r)
    if info["manual"] or info["unresolved"]:
        print("  ", json.dumps(info, ensure_ascii=False))
