"""
場景情緒分析（v0.4.0）：python scripts/audio_mood.py --seq ep17 [--src src] [--plan 檔] [--json]

依每一幕的旁白文字、標題、在整集中的位置與節奏（字／秒、？！、角色對話）為 8 種配樂情緒評分，並給出強度 0..1。
決定順序（可解釋、會寫進 score 報告）：
  1. 音訊規劃 <src>/data/audio/<seq>.json 的 bgm.scenes[幕].mood        （導演規劃，最高優先）
  2. narration.json 的 scenes[].mood（舊值 mystery/light/pulse/rise/outro 會對應到新情緒）
  3. 本檔的文字分析
純 Python 規則＋詞庫，不需要任何模型。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MOODS = ("tech_electronic", "cinematic_epic", "suspense", "light_humor", "retro_history", "calm_science", "build_up", "outro_summary")
MOOD_ZH = {"tech_electronic": "科技電子", "cinematic_epic": "電影史詩", "suspense": "懸疑緊張", "light_humor": "輕鬆幽默",
           "retro_history": "歷史復古", "calm_science": "平靜科普", "build_up": "情緒漸強", "outro_summary": "結尾總結"}
LEGACY = {"mystery": "suspense", "light": "calm_science", "pulse": "tech_electronic", "rise": "build_up", "outro": "outro_summary"}
BASE_INTENSITY = {"tech_electronic": 0.6, "cinematic_epic": 0.8, "suspense": 0.45, "light_humor": 0.5, "retro_history": 0.45,
                  "calm_science": 0.3, "build_up": 0.7, "outro_summary": 0.4}

# zh-TW / zh-CN keywords (both scripts listed where they differ). Weight = how strongly one occurrence points at the mood.
LEXICON: dict[str, list[tuple[str, float]]] = {
    "retro_history": [(w, 2.0) for w in "歷史 历史 年代 當年 当年 從前 从前 早期 最早 起源 原本 誕生 诞生 發明 发明 古老 過去 过去 那時 那时 以前 世紀 世纪 第一台 第一代 老式 復古 复古 回到 當時 当时 問世 问世 元祖".split()]
                     + [(r"(?:1[89]\d\d|20[01]\d)\s*年", 2.5), (r"[一二三四五六七八九]十年代", 2.5), (r"[一二三四五六七八九]零年代", 2.5)],
    "suspense": [(w, 1.6) for w in "為什麼 为什么 為啥 为啥 到底 秘密 問題 问题 奇怪 竟然 居然 真相 謎 谜 危險 危险 崩潰 崩溃 當機 死機 死机 失敗 失败 卡住 糟糕 不妙 警告 錯誤 错误 如果 萬一 万一 小心 瓶頸 瓶颈 代價 代价 陷阱 難題 难题 怎麼辦 怎么办 出事 故障 壞掉".split()]
                + [("？", 0.5), ("\\?", 0.5), ("⋯⋯|……", 0.6)],
    "outro_summary": [(w, 2.2) for w in "最後 最后 總結 总结 下次 下一集 下集 回顧 回顾 總之 总之 所以說 所以说 結論 结论 記住 记住 我們下次見 再見 再见 掰掰 拜拜 訂閱 订阅 謝謝收看 感謝收看 簡單來說 简单来说 總而言之 总而言之 分工 合作 各司其職".split()],
    "build_up": [(w, 1.6) for w in "更快 突破 終於 终于 越來越 越来越 加速 倍 提升 進化 进化 升級 升级 飆升 暴增 成長 增长 一路 逐漸 逐渐 愈來愈 衝 起飛 起飞 百倍 十倍 千倍 極限 极限 全力 開始了 准备 準備".split()],
    "cinematic_epic": [(w, 1.8) for w in "革命 巨大 改變了 改变了 史上 傳奇 传奇 宇宙 世界 全球 億 亿 數十億 上千 幾千 几千 成千上萬 成千上万 大軍 大军 軍團 军团 征服 稱霸 称霸 時代 时代 震撼 偉大 伟大 奇蹟 奇迹 人類 人类 統治 接管 造反 最強 最强 王者 壯觀".split()],
    "light_humor": [(w, 1.5) for w in "哈哈 嘿嘿 哎呀 唉 欸 喂 拜託 拜托 閉嘴 闭嘴 好啦 才不是 你看 等一下 等一下 我的肚子 吐槽 笑 可愛 可爱 偷懶 笨 傻 糗 尷尬 尴尬 不要啦 救命 天啊 哇 咦 嗚 好累 抱怨 誰叫你 谁叫你 我不管 忘了 忘記了".split()]
                   + [("！", 0.35), ("!", 0.35), ("～", 0.6)],
    "tech_electronic": [(w, 1.1) for w in "電晶體 晶体管 運算 运算 資料 数据 晶片 芯片 核心 處理器 处理器 顯示卡 显卡 記憶體 内存 指令 快取 缓存 位元 比特 訊號 信号 電路 电路 頻寬 带宽 演算法 算法 平行 并行 管線 流水线 執行緒 线程 暫存器 寄存器 像素 編碼 编码 壓縮 压缩 傳輸 传输 驅動 驱动 GPU CPU RAM SSD NVMe AI".split()],
    "calm_science": [(w, 1.2) for w in "原理 其實 其实 也就是 簡單說 简单说 比方說 比方说 例如 可以想成 想像 想象 意思是 換句話說 换句话说 先看 我們來看 我们来看 首先 接著 接着 然後 然后 所謂 所谓 一種 一种 負責 负责 用來 用来 分成 包含 結構 结构 組成 组成 稱為 称为 叫做".split()],
}
STRONG_CONTRAST = {("suspense", "light_humor"), ("cinematic_epic", "calm_science"), ("cinematic_epic", "light_humor"), ("retro_history", "tech_electronic"),
                   ("suspense", "outro_summary"), ("build_up", "calm_science"), ("retro_history", "cinematic_epic"), ("suspense", "retro_history")}


def contrast(a: str, b: str) -> bool:
    return (a, b) in STRONG_CONTRAST or (b, a) in STRONG_CONTRAST


def _units(t: str) -> int:
    return len(re.findall(r"[一-鿿]", t)) + len(re.findall(r"[A-Za-z]+|\d+", t))


def score_scene(text: str, title: str, pos: float, n_scenes: int, idx: int, cps: float | None, med_cps: float | None, dialogue: float) -> tuple[dict, list[str]]:
    """單一幕的原始分數與理由。pos＝在整集中的位置 0..1。"""
    scores = {m: 0.0 for m in MOODS}
    reasons: list[str] = []
    units = max(30, _units(text))
    for mood, words in LEXICON.items():
        hits = []
        for w, wt in words:
            n = len(re.findall(w if any(c in w for c in "\\[(|?") and len(w) > 1 else re.escape(w), text))
            nt = len(re.findall(re.escape(w), title)) if w.isalnum() else 0
            if n or nt:
                scores[mood] += wt * (min(n, 4) + 2.0 * nt)
                hits.append(w.replace("\\", ""))
        scores[mood] = scores[mood] / (units / 100.0) ** 0.7  # per ~100 units, long scenes not favoured linearly
        if hits:
            reasons.append(f"{MOOD_ZH[mood]}：{'、'.join(hits[:5])}")
    if dialogue > 0.25:
        scores["light_humor"] += 2.5 * dialogue
        reasons.append(f"角色對話佔 {dialogue:.0%} → 輕鬆幽默")
    if cps and med_cps:
        r = cps / med_cps
        if r > 1.08:
            scores["build_up"] += 1.2
            scores["tech_electronic"] += 0.6
            reasons.append(f"語速快（{cps:.1f} 字/秒）→ 漸強／科技")
        elif r < 0.93:
            scores["calm_science"] += 1.0
            scores["suspense"] += 0.4
            reasons.append(f"語速慢（{cps:.1f} 字/秒）→ 平靜")
    # position priors
    if n_scenes > 1:
        if idx == 0:
            scores["suspense"] += 2.0
            scores["light_humor"] += 0.8
            reasons.append("開場 → 懸疑（鉤子）")
        if idx == n_scenes - 1:
            scores["outro_summary"] += 6.0
            reasons.append("最後一幕 → 結尾總結")
        elif idx == n_scenes - 2 and n_scenes >= 4:
            scores["build_up"] += 1.8
            scores["cinematic_epic"] += 1.0
            reasons.append("倒數第二幕 → 漸強")
        else:
            scores["outro_summary"] *= 0.35  # 「所以／最後」在中段不代表片尾
        if 0.35 <= pos <= 0.75:
            scores["cinematic_epic"] += 0.4
    scores["calm_science"] += 1.0  # neutral default for an explainer
    return scores, reasons


def analyze(seq: dict | None, tl: dict, plan: dict | None = None) -> list[dict]:
    """回傳每一幕：{scene, mood, intensity, source, scores, reasons}。seq＝narration.json 的 sequences[seq]（可為 None）。"""
    scenes = tl.get("scenes") or []
    nar = {s["id"]: s for s in (seq or {}).get("scenes", [])}
    by_scene: dict[str, list[dict]] = {}
    for ln in tl.get("lines", []):
        by_scene.setdefault(ln.get("scene"), []).append(ln)
    total = max(1e-6, tl["totalFrames"] / tl["fps"])
    info = []
    for i, sc in enumerate(scenes):
        lines = by_scene.get(sc["id"], [])
        text = "".join(l.get("subtitle", "") for l in lines) or "".join(l.get("subtitle", "") for l in nar.get(sc["id"], {}).get("lines", []))
        dur = sum(l.get("duration", 0) for l in lines)
        nl = nar.get(sc["id"], {}).get("lines", [])
        dia = sum(1 for l in nl if l.get("speaker")) / len(nl) if nl else 0.0
        info.append({"text": text, "cps": _units(text) / dur if dur > 1 else None, "dialogue": dia,
                     "pos": ((sc["startFrame"] + sc["endFrame"]) / 2 / tl["fps"]) / total})
    cps_all = sorted(x["cps"] for x in info if x["cps"])
    med = cps_all[len(cps_all) // 2] if cps_all else None
    raw = []
    for i, (sc, x) in enumerate(zip(scenes, info)):
        raw.append(score_scene(x["text"], sc.get("title", ""), x["pos"], len(scenes), i, x["cps"], med, x["dialogue"]))
    # episode-relative: what is distinctive about this scene (a tech episode says 「晶片」 in every scene)
    mean = {m: sum(r[0][m] for r in raw) / max(1, len(raw)) for m in MOODS}
    out, prev, used = [], None, {m: 0 for m in MOODS}
    plan_scenes = ((plan or {}).get("bgm") or {}).get("scenes") or {}
    for i, (sc, x, (scores, reasons)) in enumerate(zip(scenes, info, raw)):
        adj = {m: scores[m] - 0.6 * mean[m] for m in MOODS}
        why = list(reasons)
        # variety: do not let one mood own the episode
        for m in MOODS:
            if len(scenes) >= 4 and used[m] >= max(2, len(scenes) // 3):
                adj[m] -= 1.5
            if prev == m and m != "outro_summary":
                adj[m] -= 0.8
        ranked = sorted(MOODS, key=lambda m: -adj[m])
        mood, source = ranked[0], "analysis"
        top, second = adj[ranked[0]], adj[ranked[1]]
        inten = BASE_INTENSITY[mood] + min(0.15, max(0.0, (top - second) * 0.03))
        if x["cps"] and med:
            inten += max(-0.1, min(0.1, (x["cps"] / med - 1) * 0.6))
        excl = len(re.findall(r"[！!？?]", x["text"])) / max(1, _units(x["text"])) * 100
        inten += min(0.1, excl * 0.02)
        pm = plan_scenes.get(sc["id"]) or {}
        nm = nar.get(sc["id"], {}).get("mood")
        silence = bool(pm.get("silence"))
        if pm.get("mood") in MOODS:
            mood, source = pm["mood"], "plan"
            why.insert(0, f"導演規劃指定 {MOOD_ZH[mood]}")
            inten = BASE_INTENSITY[mood]
        elif nm in MOODS or nm in LEGACY:
            mood, source = (nm if nm in MOODS else LEGACY[nm]), "narration"
            why.insert(0, f"narration.json 指定 mood={nm} → {MOOD_ZH[mood]}")
            inten = BASE_INTENSITY[mood]
        else:
            why.insert(0, f"文字分析：{MOOD_ZH[mood]} {top:.1f} 分，其次 {MOOD_ZH[ranked[1]]} {second:.1f} 分")
        if isinstance(pm.get("intensity"), (int, float)):
            inten = float(pm["intensity"])
        used[mood] += 1
        prev = mood
        out.append({"scene": sc["id"], "title": sc.get("title", ""), "mood": mood, "intensity": round(max(0.0, min(1.0, inten)), 2), "source": source,
                    "silence": silence, "track": pm.get("track"), "scores": {m: round(adj[m], 2) for m in MOODS}, "reasons": why})
    return out


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--seq", required=True)
    ap.add_argument("--src", default="src")
    ap.add_argument("--plan", default=None)
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--ignore-overrides", action="store_true", help="只看文字分析（忽略規劃與 narration 的 mood）")
    a = ap.parse_args()
    src = ROOT / a.src
    try:
        tl = json.loads((src / "data" / "timeline.generated.json").read_text(encoding="utf-8"))[a.seq]
    except (OSError, KeyError):
        print(f"[錯誤] 找不到 {a.seq} 的時間軸，請先執行 build_timeline.py --seq {a.seq}")
        return 1
    try:
        seq = json.loads((src / "data" / "narration.json").read_text(encoding="utf-8"))["sequences"].get(a.seq)
    except OSError:
        seq = None
    pp = Path(a.plan) if a.plan else src / "data" / "audio" / f"{a.seq}.json"
    plan = json.loads(pp.read_text(encoding="utf-8")) if pp.is_file() and not a.ignore_overrides else None
    if a.ignore_overrides and seq:
        seq = {**seq, "scenes": [{k: v for k, v in s.items() if k != "mood"} for s in seq["scenes"]]}
    res = analyze(seq, tl, plan)
    if a.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0
    for r in res:
        print(f"{r['scene']:<6} {MOOD_ZH[r['mood']]}（{r['mood']}）強度 {r['intensity']:.2f}　來源 {r['source']}　{r['title']}")
        for w in r["reasons"][:4]:
            print(f"        · {w}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
