"""
導演規劃（Director Plan）：腳本完成後、動畫開始前的分鏡與聲音設計，v0.4.0。

  py -3.11 scripts/director_plan.py validate      --seq ep18 [--src src] [--check-acts]
  py -3.11 scripts/director_plan.py stats         --seq ep18            # 3D／混合／2D 畫面比例（有時間軸用實際時間）
  py -3.11 scripts/director_plan.py compile-audio --seq ep18            # → <src>/data/audio/<seq>.json（混音引擎讀取）
  py -3.11 scripts/director_plan.py brief         --seq ep18            # 給動畫作者的分鏡摘要（Markdown）
  py -3.11 scripts/director_plan.py schema                              # 欄位說明

規劃檔：<src>/data/director/<seq>.json

{
  "version": 1, "seq": "ep18", "style": "ep01-black-gold",
  "target3d": 0.65,                      # 參考目標（科技類 0.6–0.7）；依內容調整，不強迫
  "sources": ["…"],                      # 內容依據（全片）
  "scenes": [{
    "id": "s02",                         # 必須等於 narration 的 scene id
    "summary": "…", "focus": "…",        # 這一幕要讓觀眾看懂什麼、視覺重點
    "pacing": "slow|medium|fast",        # 旁白節奏
    "transitionIn": "cut|iris|match|whip|fade",
    "bgm": {"mood": "tech_electronic", "intensity": 0.6},
    "ambience": "amb_inside_chip",       # 可省略
    "facts": [{"claim": "…", "source": "…"}],   # 這一幕的事實與出處（不得為了畫面捏造原理）
    "shots": [{
      "from": "start", "to": "die",      # start｜end｜錨點名稱｜{"anchor": "die", "offset": -0.3}
      "mode": "3d|hybrid|2d",            # hybrid = 3D 畫面上疊 2D 圖表／標註
      "what": "CPU 拆解：頂蓋升起，露出晶粒",
      "models": ["cpu"],                 # public/assets/models/manifest.json 的 id
      "animation": ["explode", "part:ihs"],
      "camera": {"move": "orbit|dolly_in|dolly_out|follow|closeup|crane|static|pan", "subject": "cpu.die", "note": "…"},
      "lighting": "studio_dark_gold；主光＋冷色輪廓光",
      "post": {"dof": true, "bloom": 0.4, "ao": true}
    }],
    "sfx": [{"at": "ihs", "offset": -0.1, "sfx": "mech", "gain": -18, "note": "頂蓋升起"}],
                                         # sfx 可寫音效庫的類別（由編譯時挑選變體）或確切 id；at 同 shots 的 from
    "hits": [{"at": "die", "kind": "impact"}]   # 配樂要對上的重點（重拍或重音落在這一刻）
  }]
}
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.stdout.reconfigure(encoding="utf-8")

MOODS = ("tech_electronic", "cinematic_epic", "suspense", "light_humor", "retro_history", "calm_science", "build_up", "outro_summary")
MOOD_ZH = {"tech_electronic": "科技電子", "cinematic_epic": "電影史詩", "suspense": "懸疑緊張", "light_humor": "輕鬆幽默",
           "retro_history": "歷史復古", "calm_science": "平靜科普", "build_up": "情緒漸強", "outro_summary": "結尾總結"}
MODES = ("3d", "hybrid", "2d")
MOVES = ("orbit", "dolly_in", "dolly_out", "follow", "closeup", "crane", "static", "pan")
TRANSITIONS = ("cut", "iris", "match", "whip", "fade")
PACING = ("slow", "medium", "fast")
HIT_KINDS = ("impact", "riser", "drop")
CPS = 3.6  # 沒有時間軸時的估算語速（字/秒）


def load_json(p: Path):
    return json.loads(p.read_text(encoding="utf-8"))


class Ctx:
    def __init__(self, seq: str, src: str):
        self.seq, self.src = seq, src
        self.plan_path = ROOT / src / "data" / "director" / f"{seq}.json"
        nar = load_json(ROOT / src / "data" / "narration.json")
        if seq not in nar["sequences"]:
            raise SystemExit(f"[錯誤] narration.json 裡沒有 {seq}")
        self.nar = nar["sequences"][seq]
        self.defaults = nar.get("defaults", {})
        tlp = ROOT / src / "data" / "timeline.generated.json"
        tl = load_json(tlp) if tlp.exists() else {}
        self.tl = tl.get(seq)
        mp = ROOT / "public" / "assets" / "models" / "manifest.json"
        self.models = load_json(mp).get("models", {}) if mp.exists() else {}
        self.library = []
        for name in ("library.json", "library.user.json"):
            lp = ROOT / "public" / "assets" / "library" / name
            if lp.exists():
                data = load_json(lp)
                self.library += data.get("items", data if isinstance(data, list) else [])
        if not self.plan_path.exists():
            raise SystemExit(f"[錯誤] 找不到導演規劃 {self.plan_path.relative_to(ROOT).as_posix()}（先執行導演規劃階段）")
        self.plan = load_json(self.plan_path)

    # ---- 時間：每一幕的長度與錨點（秒，相對於幕開頭）----
    def scene_times(self) -> dict[str, dict]:
        out = {}
        if self.tl and self.tl.get("scenes"):
            fps = self.tl["fps"]
            est = any(l.get("estimated") for l in self.tl.get("lines", []))
            for s in self.tl["scenes"]:
                out[s["id"]] = {"dur": (s["endFrame"] - s["startFrame"]) / fps, "start": s["startFrame"] / fps, "estimated": est,
                                "anchors": {k: v["local"] / fps for k, v in s.get("anchors", {}).items()}}
            return out
        # 沒有時間軸：依字數估算
        t0 = 0.0
        pause = float(self.defaults.get("pauseAfter", 0.38))
        for s in self.nar["scenes"]:
            t, anchors = 0.0, {}
            for ln in s["lines"]:
                text = re.sub(r"[\s，。、；：？！「」『』（）…\"“”—-]", "", ln.get("speak") or ln["subtitle"])
                d = max(0.6, len(text) / CPS)
                for name, word in (ln.get("anchors") or {}).items():
                    i = text.lower().find(re.sub(r"\s", "", word).lower())
                    anchors[name] = t + (d * i / max(1, len(text)) if i >= 0 else 0)
                t += d + float(ln.get("pauseAfter", pause))
            out[s["id"]] = {"dur": t, "start": t0, "estimated": True, "anchors": anchors}
            t0 += t
        return out


def resolve(at, st: dict, errors: list, where: str) -> float | None:
    """start｜end｜錨點｜{"anchor","offset"}｜數字（秒，相對於幕開頭）→ 秒。"""
    off = 0.0
    if isinstance(at, dict):
        off = float(at.get("offset", 0))
        at = at.get("anchor", at.get("at", "start"))
    if isinstance(at, (int, float)):
        return float(at) + off
    if at in (None, "start"):
        return max(0.0, off)
    if at == "end":
        return st["dur"] + off
    if at not in st["anchors"]:
        errors.append(f"{where}：找不到旁白錨點「{at}」（這一幕有：{'、'.join(st['anchors']) or '無'}）")
        return None
    return st["anchors"][at] + off


def validate(c: Ctx, check_acts: bool = False) -> tuple[list[str], list[str], dict]:
    errors, warns = [], []
    p = c.plan
    if p.get("seq") not in (None, c.seq):
        errors.append(f"規劃檔的 seq 是 {p.get('seq')}，不是 {c.seq}")
    times = c.scene_times()
    nar_ids = [s["id"] for s in c.nar["scenes"]]
    plan_ids = [s.get("id") for s in p.get("scenes", [])]
    for sid in nar_ids:
        if sid not in plan_ids:
            errors.append(f"幕 {sid}：導演規劃沒有這一幕")
    for sid in plan_ids:
        if sid not in nar_ids:
            errors.append(f"幕 {sid}：腳本裡沒有這一幕")
    lib_ids = {i["id"]: i for i in c.library}
    lib_cats = {t for i in c.library if i.get("kind") == "sfx" for t in ([i.get("category")] + list(i.get("tags") or [])) if t}
    spans = {"3d": 0.0, "hybrid": 0.0, "2d": 0.0}
    per_scene = []
    prev_mood = None
    for s in p.get("scenes", []):
        sid = s.get("id")
        if sid not in times:
            continue
        st = times[sid]
        w = f"幕 {sid}"
        for k in ("summary", "focus"):
            if not str(s.get(k, "")).strip():
                errors.append(f"{w}：缺少 {k}（這一幕的內容／視覺重點）")
        if s.get("pacing") not in PACING:
            errors.append(f"{w}：pacing 必須是 {'／'.join(PACING)}")
        if s.get("transitionIn", "cut") not in TRANSITIONS:
            errors.append(f"{w}：transitionIn 必須是 {'／'.join(TRANSITIONS)}")
        mood = (s.get("bgm") or {}).get("mood")
        if mood not in MOODS:
            errors.append(f"{w}：bgm.mood 必須是 {'／'.join(MOODS)}")
        inten = (s.get("bgm") or {}).get("intensity", 0.5)
        if not (isinstance(inten, (int, float)) and 0 <= inten <= 1):
            errors.append(f"{w}：bgm.intensity 必須在 0–1")
        if not s.get("facts") and not p.get("sources"):
            warns.append(f"{w}：沒有列出事實依據（facts）——科普內容必須有出處")
        for fct in s.get("facts") or []:
            if not str(fct.get("claim", "")).strip() or not str(fct.get("source", "")).strip():
                errors.append(f"{w}：facts 每一項都要有 claim 與 source")
        amb = s.get("ambience")
        if amb and lib_ids and amb not in lib_ids:
            errors.append(f"{w}：音效庫沒有環境音「{amb}」")
        # 鏡頭
        shots = s.get("shots") or []
        if not shots:
            errors.append(f"{w}：沒有任何鏡頭（shots）")
        cursor = 0.0
        sc = {"3d": 0.0, "hybrid": 0.0, "2d": 0.0}
        for i, sh in enumerate(shots):
            ws = f"{w} 鏡頭 {i + 1}"
            if sh.get("mode") not in MODES:
                errors.append(f"{ws}：mode 必須是 {'／'.join(MODES)}")
                continue
            a = resolve(sh.get("from", "start"), st, errors, ws)
            b = resolve(sh.get("to", "end"), st, errors, ws)
            if a is None or b is None:
                continue
            if b <= a:
                errors.append(f"{ws}：結束（{b:.2f}s）不在開始（{a:.2f}s）之後")
                continue
            if a > cursor + 0.75:
                warns.append(f"{ws}：與上一個鏡頭之間有 {a - cursor:.1f}s 沒有規劃")
            if b - a > 22:
                warns.append(f"{ws}：單一鏡頭 {b - a:.0f}s 偏長（容易變成靜止畫面），建議拆成多個運鏡")
            cursor = max(cursor, b)
            sc[sh["mode"]] += min(b, st["dur"]) - max(0.0, a)
            if not str(sh.get("what", "")).strip():
                errors.append(f"{ws}：缺少 what（畫面內容）")
            cam = sh.get("camera") or {}
            if sh["mode"] != "2d":
                if cam.get("move") not in MOVES:
                    errors.append(f"{ws}：camera.move 必須是 {'／'.join(MOVES)}")
                if not sh.get("models") and not sh.get("procedural"):
                    errors.append(f"{ws}：3D 鏡頭要列出 models（或以 procedural 說明程序化生成的內容）")
                if not str(sh.get("lighting", "")).strip():
                    warns.append(f"{ws}：沒有說明燈光")
            for m in sh.get("models") or []:
                if m not in c.models:
                    errors.append(f"{ws}：模型庫沒有「{m}」（有：{'、'.join(c.models) or '空的'}）")
        if cursor < st["dur"] - 1.0 and shots:
            warns.append(f"{w}：最後 {st['dur'] - cursor:.1f}s 沒有鏡頭")
        for k in spans:
            spans[k] += sc[k]
        per_scene.append({"id": sid, "dur": round(st["dur"], 2), **{k: round(v, 2) for k, v in sc.items()}, "mood": mood})
        # 音效與配樂重點
        last = -9.0
        for j, fx in enumerate(sorted(s.get("sfx") or [], key=lambda x: resolve(x.get("at"), st, [], "") or 0)):
            wf = f"{w} 音效 {j + 1}"
            t = resolve({"anchor": fx.get("at", "start"), "offset": fx.get("offset", 0)} if not isinstance(fx.get("at"), dict) else fx["at"], st, errors, wf)
            name = fx.get("sfx") or fx.get("id")
            if not name:
                errors.append(f"{wf}：缺少 sfx（音效類別或 id）")
            elif c.library and name not in lib_ids and name not in lib_cats:
                errors.append(f"{wf}：音效庫沒有「{name}」（類別：{'、'.join(sorted(lib_cats))}）")
            if t is not None:
                if t - last < 0.25:
                    warns.append(f"{wf}：與前一個音效只隔 {t - last:.2f}s（太密會蓋住旁白）")
                last = t
        n_fx = len(s.get("sfx") or [])
        if st["dur"] > 0 and n_fx / st["dur"] > 0.8:
            warns.append(f"{w}：音效密度 {n_fx / st['dur']:.2f} 個/秒偏高（不要濫用音效）")
        for j, h in enumerate(s.get("hits") or []):
            if h.get("kind", "impact") not in HIT_KINDS:
                errors.append(f"{w} 重點 {j + 1}：kind 必須是 {'／'.join(HIT_KINDS)}")
            resolve(h.get("at"), st, errors, f"{w} 重點 {j + 1}")
        prev_mood = mood
    # ---- 影片風格的腳本與分鏡規則（scripts/style_profiles.py）：成熟的科技科普，不是電子教材
    import style_profiles as SP
    style = SP.resolve(c.nar, c.plan)
    rules = SP.SCRIPT_RULES[style]
    first_lines = [ln for sc in c.nar["scenes"][:1] for ln in sc["lines"][:2]]
    for ln in first_lines:
        txt = ln.get("subtitle", "")
        hit = next((b for b in rules["bannedOpenings"] if b in txt), None)
        if hit:
            errors.append(f"開場「{txt[:24]}」使用了教材式開場（「{hit}」）。{SP.STYLE_ZH[style]}的開場要直接丟出問題、反差或懸念")
    all_lines = [ln for sc in c.nar["scenes"] for ln in sc["lines"]]
    if all_lines:
        share = sum(1 for ln in all_lines if ln.get("speaker")) / len(all_lines)
        if share > rules["maxCharacterShare"]:
            errors.append(f"擬人化角色的台詞佔 {share:.0%}（{SP.STYLE_ZH[style]}上限 {rules['maxCharacterShare']:.0%}）：旁白應該是主體，角色只用在抽象概念與幽默橋段")
    char_sec = 0.0
    for sc in p.get("scenes", []):
        st_ = times.get(sc.get("id"))
        if not st_:
            continue
        for sh in sc.get("shots") or []:
            ms = sh.get("models") or []
            if ms and all(str(m).startswith("char_") or m == "motherboard" for m in ms) and any(str(m).startswith("char_") for m in ms):
                a0 = resolve(sh.get("from", "start"), st_, [], "")
                b0 = resolve(sh.get("to", "end"), st_, [], "")
                if a0 is not None and b0 is not None and b0 > a0:
                    char_sec += b0 - a0
    total_sec = sum(t["dur"] for t in times.values()) or 1.0
    if char_sec / total_sec > rules["maxCharacterShotShare"]:
        warns.append(f"以角色為主體的鏡頭佔 {char_sec / total_sec:.0%}（{SP.STYLE_ZH[style]}建議 ≤ {rules['maxCharacterShotShare']:.0%}）：鏡頭應該服務於知識解說")
    total = sum(spans.values()) or 1.0
    moods = [x["mood"] for x in per_scene if x["mood"]]
    if len(per_scene) >= 4 and len(set(moods)) < 3:
        warns.append(f"整部片只用了 {len(set(moods))} 種配樂情緒（{'、'.join(sorted(set(moods)))}）；至少依內容安排 3 種以上的情緒變化")
    ratio = {k: round(v / total, 4) for k, v in spans.items()}
    ratio3d = round(ratio["3d"] + ratio["hybrid"], 4)
    target = p.get("target3d")
    if isinstance(target, (int, float)) and ratio3d < target - 0.2:
        warns.append(f"3D 畫面比例 {ratio3d:.0%} 明顯低於這部片設定的參考目標 {target:.0%}")
    stats = {"style": style, "characterShotShare": round(char_sec / total_sec, 3), "seq": c.seq, "seconds": {k: round(v, 2) for k, v in spans.items()}, "ratio": ratio, "ratio3d": ratio3d, "target3d": target,
             "timing": "timeline" if c.tl and not any(t["estimated"] for t in times.values()) else "estimate", "scenes": per_scene, "moods": sorted(set(moods))}
    if check_acts:
        act_dir = ROOT / c.src / "acts" / c.seq
        for s in p.get("scenes", []):
            f = next((x for x in act_dir.glob("*.tsx") if x.stem.lower() == str(s.get("id")).lower()), None) if act_dir.exists() else None
            if not f:
                errors.append(f"幕 {s.get('id')}：找不到動畫檔 {act_dir.relative_to(ROOT).as_posix()}/{str(s.get('id')).upper()}.tsx")
                continue
            code = f.read_text(encoding="utf-8")
            sub = act_dir / f.stem.lower()
            for extra in list(sub.rglob("*.ts*")) if sub.exists() else []:
                code += extra.read_text(encoding="utf-8")
            code += "".join(x.read_text(encoding="utf-8") for x in act_dir.glob("shared*.ts*"))
            # components imported from another act folder (test041 reuses ../test040/shared's BoardWall, which loads
            # motherboard / cpu / ram_dimm / gpu_card itself): one level of relative imports counts as the act's code
            for rel in sorted(set(re.findall(r"from\s+['\"](\.\.?/[^'\"]+)['\"]", code))):
                base = (f.parent / rel).resolve()
                for cand in (base.with_suffix(".tsx"), base.with_suffix(".ts"), base / "index.ts"):
                    if cand.is_file() and cand.is_relative_to(ROOT / c.src):
                        code += cand.read_text(encoding="utf-8")
                        break
            uses3d = "engine3d" in code or "ThreeCanvas" in code
            wants3d = any(sh.get("mode") in ("3d", "hybrid") for sh in s.get("shots") or [])
            if wants3d and not uses3d:
                errors.append(f"幕 {s.get('id')}：規劃是 3D 鏡頭，但動畫沒有使用 3D 引擎（src/engine3d）")
            for m in sorted({m for sh in s.get("shots") or [] for m in sh.get("models") or []}):
                if not re.search(rf"['\"]{re.escape(m)}['\"]", code):
                    warns.append(f"幕 {s.get('id')}：規劃使用模型「{m}」，動畫程式裡沒有找到")
    return errors, warns, stats


def compile_audio(c: Ctx) -> dict:
    """導演規劃 → 混音引擎的音訊規劃（<src>/data/audio/<seq>.json）。音效類別在這裡挑選確切的變體（輪替，不連續重複）。"""
    lib = c.library
    by_cat: dict[str, list[str]] = {}
    for i in lib:
        if i.get("kind") == "sfx":
            by_cat.setdefault(i.get("category") or "", []).append(i["id"])
    ids = {i["id"] for i in lib}
    rot: dict[str, int] = {}
    out = {"version": 1, "generatedFrom": c.plan_path.relative_to(ROOT).as_posix(), "bgm": {"scenes": {}, "hits": []}, "sfx": [], "ambience": []}
    for s in c.plan.get("scenes", []):
        sid = s["id"]
        b = s.get("bgm") or {}
        out["bgm"]["scenes"][sid] = {k: b[k] for k in ("mood", "intensity", "track", "silence") if k in b}
        for h in s.get("hits") or []:
            at = h.get("at")
            e = {"scene": sid, "kind": h.get("kind", "impact"), "offset": float(h.get("offset", 0))}
            if isinstance(at, dict):
                e["at"], e["offset"] = at.get("anchor", "start"), float(at.get("offset", 0))
            elif isinstance(at, (int, float)):
                e["time"] = float(at)
            else:
                e["at"] = at or "start"
            out["bgm"]["hits"].append(e)
        for fx in s.get("sfx") or []:
            name = fx.get("sfx") or fx.get("id")
            if name in ids:
                fid = name
            elif by_cat.get(name):
                pool = by_cat[name]
                k = rot.get(name, 0)
                fid = pool[k % len(pool)]
                rot[name] = k + 1
            else:
                raise SystemExit(f"[錯誤] 幕 {sid}：音效庫沒有「{name}」")
            at = fx.get("at", "start")
            e = {"scene": sid, "id": fid, "offset": float(fx.get("offset", 0))}
            if isinstance(at, dict):
                e["at"], e["offset"] = at.get("anchor", "start"), float(at.get("offset", 0))
            elif isinstance(at, (int, float)):
                e["time"] = float(at)
            else:
                e["at"] = at
            for k in ("gain", "pan", "snap"):
                if k in fx:
                    e[k] = fx[k]
            if fx.get("note"):
                e["note"] = fx["note"]
            out["sfx"].append(e)
        if s.get("ambience"):
            out["ambience"].append({"scene": sid, "id": s["ambience"], "gain": float(s.get("ambienceGain", -30))})
    dst = ROOT / c.src / "data" / "audio" / f"{c.seq}.json"
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return {"path": dst.relative_to(ROOT).as_posix(), "sfx": len(out["sfx"]), "hits": len(out["bgm"]["hits"]), "ambience": len(out["ambience"]),
            "moods": [v.get("mood") for v in out["bgm"]["scenes"].values()]}


def brief(c: Ctx) -> str:
    times = c.scene_times()
    L = [f"# 導演規劃：{c.nar.get('title', c.seq)}（{c.seq}）", ""]
    for s in c.plan.get("scenes", []):
        st = times.get(s["id"], {"dur": 0})
        b = s.get("bgm") or {}
        L += [f"## {s['id']}（{st['dur']:.0f}s｜節奏 {s.get('pacing')}｜進場 {s.get('transitionIn', 'cut')}｜配樂 {MOOD_ZH.get(b.get('mood'), b.get('mood'))} {b.get('intensity', '')}）",
              f"- 內容：{s.get('summary', '')}", f"- 視覺重點：{s.get('focus', '')}"]
        for i, sh in enumerate(s.get("shots") or []):
            cam = sh.get("camera") or {}
            L.append(f"- 鏡頭 {i + 1}［{sh.get('mode')}］{json.dumps(sh.get('from', 'start'), ensure_ascii=False)} → {json.dumps(sh.get('to', 'end'), ensure_ascii=False)}：{sh.get('what', '')}"
                     + (f"｜模型 {'、'.join(sh.get('models') or [])}" if sh.get("models") else "")
                     + (f"｜運鏡 {cam.get('move')}（{cam.get('subject', '')}）{cam.get('note', '')}" if cam else "")
                     + (f"｜動畫 {'、'.join(sh.get('animation') or [])}" if sh.get("animation") else "")
                     + (f"｜燈光 {sh.get('lighting')}" if sh.get("lighting") else ""))
        for fx in s.get("sfx") or []:
            L.append(f"- 音效 {fx.get('sfx') or fx.get('id')} @ {json.dumps(fx.get('at', 'start'), ensure_ascii=False)}{fx.get('offset', 0):+.2f}s：{fx.get('note', '')}")
        L.append("")
    return "\n".join(L)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["validate", "stats", "compile-audio", "brief", "schema"])
    ap.add_argument("--seq")
    ap.add_argument("--src", default="src")
    ap.add_argument("--check-acts", action="store_true")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    if a.cmd == "schema":
        print(__doc__)
        return 0
    if not a.seq:
        ap.error("--seq 必填")
    c = Ctx(a.seq, a.src)
    if a.cmd == "brief":
        print(brief(c))
        return 0
    errors, warns, stats = validate(c, a.check_acts)
    out_dir = ROOT / "out" / "director"
    out_dir.mkdir(parents=True, exist_ok=True)
    report = {"seq": a.seq, "ok": not errors, "errors": errors, "warnings": warns, "stats": stats}
    if a.cmd == "compile-audio":
        if errors:
            print("[錯誤] 導演規劃沒有通過檢查，未產生音訊規劃：\n - " + "\n - ".join(errors))
            return 1
        r = compile_audio(c)
        report["audioPlan"] = r
        print(f"[{a.seq}] 音訊規劃 → {r['path']}：音效 {r['sfx']} 個、配樂重點 {r['hits']} 個、環境音 {r['ambience']} 段；情緒 {' → '.join(MOOD_ZH.get(m, str(m)) for m in r['moods'])}")
    (out_dir / f"{a.seq}.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    if a.json:
        print(json.dumps(report, ensure_ascii=False))
        return 0 if not errors else 1
    r = stats["ratio"]
    print(f"[{a.seq}] 導演規劃：{len(stats['scenes'])} 幕｜3D {r['3d']:.0%}＋混合 {r['hybrid']:.0%}＝{stats['ratio3d']:.0%}｜2D {r['2d']:.0%}"
          f"（{'實際時間軸' if stats['timing'] == 'timeline' else '依字數估算'}）｜配樂情緒 {len(stats['moods'])} 種")
    if a.cmd == "stats":
        for s in stats["scenes"]:
            print(f"   {s['id']}：{s['dur']:6.1f}s  3D {s['3d']:5.1f}  混合 {s['hybrid']:5.1f}  2D {s['2d']:5.1f}  {MOOD_ZH.get(s['mood'], s['mood'])}")
    for w in warns:
        print(f"   ! {w}")
    for e in errors:
        print(f"   ✗ {e}")
    print("   ✓ 通過" if not errors else f"   ✗ {len(errors)} 個錯誤")
    return 0 if not errors else 1


if __name__ == "__main__":
    sys.exit(main())
