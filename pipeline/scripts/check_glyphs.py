"""Glyph check: can the bundled fonts draw every character of an episode's on-screen text?

    python scripts/check_glyphs.py --episode ep12 [--src src] [--strict]
    python scripts/check_glyphs.py --text "하늘은 왜 파란색일까요?"

Reads the fonts in public/fonts in the order of src/theme/fonts.ts (Noto Sans TC, then the optional Noto Sans KR /
JP) and the episode's narration (subtitles, titles, speak is not drawn). Prints the characters no bundled font has;
those would be drawn by a system font (not portable, not covered by the bundled licenses). --strict exits 1 then.
Pure Python (reads the TrueType cmap directly; no fontTools needed).
"""
from __future__ import annotations

import argparse
import json
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STACK = ["NotoSansTC-VF.ttf", "NotoSansKR-VF.ttf", "NotoSansJP-VF.ttf"]


def cmap(path: Path) -> set[int]:
    """Code points of a TrueType/OpenType font (cmap formats 4 and 12)."""
    b = path.read_bytes()
    n = struct.unpack(">H", b[4:6])[0]
    off = None
    for i in range(n):
        tag, _, o, _ = struct.unpack(">4sIII", b[12 + 16 * i:28 + 16 * i])
        if tag == b"cmap":
            off = o
    if off is None:
        return set()
    out: set[int] = set()
    nt = struct.unpack(">H", b[off + 2:off + 4])[0]
    for i in range(nt):
        pid, eid, so = struct.unpack(">HHI", b[off + 4 + 8 * i:off + 12 + 8 * i])
        t = off + so
        fmt = struct.unpack(">H", b[t:t + 2])[0]
        if fmt == 12:
            ng = struct.unpack(">I", b[t + 12:t + 16])[0]
            for g in range(ng):
                s, e, _ = struct.unpack(">III", b[t + 16 + 12 * g:t + 28 + 12 * g])
                out.update(range(s, e + 1))
        elif fmt == 4 and pid in (0, 3):
            seg = struct.unpack(">H", b[t + 6:t + 8])[0] // 2
            ends = struct.unpack(f">{seg}H", b[t + 14:t + 14 + 2 * seg])
            starts = struct.unpack(f">{seg}H", b[t + 16 + 2 * seg:t + 16 + 4 * seg])
            deltas = struct.unpack(f">{seg}h", b[t + 16 + 4 * seg:t + 16 + 6 * seg])
            ro_pos = t + 16 + 6 * seg
            ros = struct.unpack(f">{seg}H", b[ro_pos:ro_pos + 2 * seg])
            for k in range(seg):
                for c in range(starts[k], ends[k] + 1):
                    if c == 0xFFFF:
                        continue
                    if ros[k] == 0:
                        gid = (c + deltas[k]) & 0xFFFF
                    else:
                        p = ro_pos + 2 * k + ros[k] + 2 * (c - starts[k])
                        gid = struct.unpack(">H", b[p:p + 2])[0]
                        gid = (gid + deltas[k]) & 0xFFFF if gid else 0
                    if gid:
                        out.add(c)
    return out


def episode_text(src: str, ep: str) -> str:
    doc = json.loads((ROOT / src / "data" / "narration.json").read_text(encoding="utf-8-sig"))
    seq = doc["sequences"][ep]
    parts = [seq.get("title", ""), seq.get("subtitle", "")]
    for sc in seq.get("scenes", []):
        parts.append(sc.get("title", ""))
        parts += [ln.get("subtitle", "") for ln in sc.get("lines", [])]
    return "\n".join(p for p in parts if p)


def check(text: str, fonts_dir: Path) -> dict:
    have = {f: cmap(fonts_dir / f) for f in STACK if (fonts_dir / f).exists()}
    allc: set[int] = set().union(*have.values()) if have else set()
    chars = sorted({c for c in text if ord(c) > 0x20 and not c.isspace()})
    missing = [c for c in chars if ord(c) not in allc]
    return {"fonts": list(have), "chars": len(chars), "missing": "".join(missing)}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--episode")
    ap.add_argument("--src", default="src")
    ap.add_argument("--text")
    ap.add_argument("--fonts", default=str(ROOT / "public" / "fonts"))
    ap.add_argument("--strict", action="store_true")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    text = a.text if a.text is not None else episode_text(a.src, a.episode)
    r = check(text, Path(a.fonts))
    if a.json:
        print(json.dumps(r, ensure_ascii=False))
    elif r["missing"]:
        print(f"[字型] {len(r['missing'])} 個字元沒有隨專案打包的字型（{', '.join(r['fonts'])}）會改用系統字型：{r['missing']}")
    else:
        print(f"[字型] {r['chars']} 個字元都由打包字型涵蓋（{', '.join(r['fonts'])}）")
    return 1 if (a.strict and r["missing"]) else 0


if __name__ == "__main__":
    sys.exit(main())
