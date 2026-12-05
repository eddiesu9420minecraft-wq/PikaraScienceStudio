"""<CosyVoice venv python> scripts/test_voice_trim.py — 靜音裁切與句間間隔的測試（合成訊號，不需要模型）。"""
import re
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
sys.stdout.reconfigure(encoding="utf-8")
import voice_flow  # noqa: E402
from voice_flow import LEAD, TRAIL, process  # noqa: E402
from voice_flow_check import HOP, frames_db, speech_edges  # noqa: E402

SR = 24000
rs = np.random.RandomState(7)
bad = 0


def check(name: str, ok: bool, detail: str = "") -> None:
    global bad
    if not ok:
        bad += 1
    print(("✓ " if ok else "✗ ") + name + (f"：{detail}" if detail and not ok else ""))


def tone(sec: float, amp: float, f: float = 180.0) -> np.ndarray:
    t = np.arange(int(sec * SR)) / SR
    return (amp * np.sin(2 * np.pi * f * t) * (0.6 + 0.4 * np.sin(2 * np.pi * 3 * t))).astype(np.float32)


def noise(sec: float, amp: float) -> np.ndarray:
    return (amp * rs.randn(int(sec * SR))).astype(np.float32)


def sil(sec: float) -> np.ndarray:
    return np.zeros(int(sec * SR), dtype=np.float32)


# 1) 一般情況：0.6 秒靜音 + 語音 + 0.3 秒靜音
x = np.concatenate([sil(0.6), tone(1.5, 0.3), sil(0.3)])
first, last, _ = speech_edges(frames_db(x, SR))
check("偵測到開頭 0.6 秒、結尾 0.3 秒的靜音", abs(first * HOP - 0.6) <= 0.02 and abs(len(x) / SR - last * HOP - 0.3) <= 0.02, f"{first * HOP} {last * HOP}")
y, _, info = process(x, SR, [], "測試。")
check("裁切後開頭保留約 40 ms、結尾約 120 ms", abs(len(y) / SR - (1.5 + LEAD + TRAIL)) <= 0.02, f"{len(y) / SR}")
check("切掉的長度不超過可切的靜音", info["headCutSec"] <= 0.6 - LEAD + 0.006 and info["tailCutSec"] <= 0.3 - TRAIL + 0.012, str(info))

# 2) 開頭有很小聲的雜訊／氣音（比語音小 45 dB 以上）：不算語音，要裁掉
x = np.concatenate([noise(0.7, 0.0008), tone(1.2, 0.3), sil(0.2)])
first, _, _ = speech_edges(frames_db(x, SR))
check("語音前的微弱雜訊不被當成語音", abs(first * HOP - 0.7) <= 0.03, f"{first * HOP}")

# 3) 輕聲子音開頭（擦音，比母音小約 30 dB，緊接著母音）：必須保留
fric = noise(0.09, 0.3 * 10 ** (-30 / 20))
x = np.concatenate([sil(0.5), fric, tone(1.0, 0.3), sil(0.2)])
first, _, _ = speech_edges(frames_db(x, SR))
check("緊接著母音的輕聲子音被保留", first * HOP <= 0.5 + 0.02, f"onset {first * HOP}（子音在 0.50–0.59）")
y, _, info = process(x, SR, [], "是。")
kept_from = info["headCutSec"]
check("裁切點在子音之前", kept_from <= 0.5 - LEAD + 0.006, f"cut at {kept_from}")

# 4) 句子內部的停頓不動（預設不縮短、不設上限）
x = np.concatenate([sil(0.3), tone(0.8, 0.3), sil(0.45), tone(0.8, 0.3), sil(0.2)])
y, _, info = process(x, SR, [], "前半，後半。")
check("句內 0.45 秒的停頓原樣保留", not info["edits"] and abs(len(y) / SR - (0.8 + 0.45 + 0.8 + LEAD + TRAIL)) <= 0.02, str(info["edits"]))
check("預設不修改句內停頓", voice_flow.STALLS is False and voice_flow.CAPS is False)

# 5) 沒有多餘靜音的檔案不會被切到語音
x = np.concatenate([sil(0.01), tone(1.0, 0.3), sil(0.05)])
y, _, info = process(x, SR, [], "好。")
check("開頭只有 10 ms 靜音時不切", info["headCutSec"] <= 0.011 and abs(len(y) - len(x)) <= int(0.012 * SR), str(info))

# 6) 逐字時間跟著平移
x = np.concatenate([sil(0.5), tone(1.0, 0.3), sil(0.3)])
b = [{"text": "一", "start": 0.55, "end": 0.9}, {"text": "二", "start": 0.9, "end": 1.45}]
_, nb, info = process(x, SR, b, "一二。")
check("逐字時間減去切掉的開頭", abs(nb[0]["start"] - (0.55 - info["headCutSec"])) <= 0.005 and abs(nb[1]["end"] - (1.45 - info["headCutSec"])) <= 0.005, str(nb))

# 6b) 最後一個字之後還有 1.5 秒的氣音／含糊聲（比語音小約 22 dB，強到會被當成語音）：對齊到最後一個字時裁掉
x = np.concatenate([sil(0.3), tone(1.0, 0.3), tone(1.5, 0.3 * 10 ** (-22 / 20), 90.0), sil(0.1)])
b = [{"text": "一", "start": 0.3, "end": 0.8}, {"text": "二", "start": 0.8, "end": 1.3}]
y, _, info = process(x, SR, b, "一二。")
check("最後一個字後的長氣音被裁掉", info.get("tailJunkSec", 0) >= 1.2 and abs(len(y) / SR - (1.0 + LEAD + TRAIL)) <= 0.12, f"{len(y) / SR:.2f}s {info.get('tailJunkSec')}")
_, _, info = process(x, SR, [{"text": "一", "start": 0.3, "end": 1.3}], "一二。")
check("最後一個字沒對上時不裁（不會切到字）", "tailJunkSec" not in info, str(info.get("tailJunkSec")))
x = np.concatenate([sil(0.3), tone(1.0, 0.3), tone(1.5, 0.3 * 10 ** (-8 / 20), 90.0), sil(0.1)])
_, _, info = process(x, SR, b, "一二。")
check("字後的聲音只比語音小 8 dB（可能是真的字）時不裁", "tailJunkSec" not in info, str(info.get("tailJunkSec")))
x = np.concatenate([sil(0.1), tone(0.8, 0.3 * 10 ** (-20 / 20), 90.0), tone(1.0, 0.3), sil(0.2)])
y, _, info = process(x, SR, [{"text": "一", "start": 0.9, "end": 1.4}, {"text": "二", "start": 1.4, "end": 1.9}], "一二。")
check("第一個字之前的長氣音被裁掉", info.get("leadJunkSec", 0) >= 0.5, str(info.get("leadJunkSec")))

# 7) 句間間隔依標點
src = (Path(__file__).parent / "build_timeline.py").read_text(encoding="utf-8")
ns: dict = {"re": re}
exec(src[src.index("GAP_TARGET ="):src.index("def build(")], ns)  # noqa: S102
pp = ns["punct_pause"]
check("逗號 < 無標點 < 句號 < 問句 < 刪節號", pp("甲，") < pp("甲") < pp("甲。") < pp("甲？") < pp("甲……"), str([pp(t) for t in ["甲，", "甲", "甲。", "甲？", "甲……"]]))
check("引號後面的標點也算", pp("「好。」") == pp("好。") and pp("真的嗎？」") == pp("真的嗎？"))
check("換人說話多停一點", pp("好。", True) > pp("好。"))
check("聽到的間隔 = 目標值（扣掉音檔自己的緩衝）", abs(pp("甲。") + LEAD + TRAIL - ns["GAP_TARGET"]["stop"]) < 1e-6)

print(f"{'全部通過' if not bad else str(bad) + ' 項失敗'}")
sys.exit(1 if bad else 0)
