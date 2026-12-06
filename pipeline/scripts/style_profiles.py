"""影片風格（v0.4）：documentary（預設）、cinematic、cartoon。

一部影片的風格決定三件事：配樂可以用哪些音樂、腳本與分鏡的規則、畫面（調色、標註、角色）的處理方式。
畫面那一半在 src/engine3d/style.ts；這個檔案是配樂與腳本規則，供 audio_score.py、audio_mood.py、director_plan.py 使用。

風格從哪裡來（先找到的為準）：環境變數 PIKARA_STYLE → 音訊規劃 data/audio/<seq>.json 的 "style" →
narration.json 的 sequences.<seq>.style → 預設 documentary。
"""
from __future__ import annotations

import os

STYLES = ("documentary", "cinematic", "cartoon")
DEFAULT = "documentary"
STYLE_ZH = {"documentary": "紀錄片（成熟科技科普，預設）", "cinematic": "電影感（強烈節奏與視覺衝擊）", "cartoon": "卡通（兒童向、擬人化為主）"}

# 配樂：哪些曲目的特徵標籤代表「兒童教材／政府宣導片」的聲音。紀錄片與電影感都不使用；卡通全部可用。
CHILDISH_TAGS = {"pizzicato", "marimba", "bouncy", "ukulele", "glockenspiel", "strum", "whistle", "swing", "claps", "staccato",
                 "music-box", "nostalgic", "guitar-pluck", "hopeful", "chiptune", "8-bit", "nes-arp", "pulse-lead", "noise-drums", "triangle-bass"}
# 情緒對應：紀錄片沒有「輕鬆幽默」的配樂——幽默留給台詞與畫面，音樂維持科技氛圍
MOOD_MAP = {
    "documentary": {"light_humor": "tech_electronic", "outro_summary": "calm_science"},
    "cinematic": {"light_humor": "tech_electronic", "calm_science": "suspense"},
    "cartoon": {},
}
# 每種風格的整體能量偏移（強度 0–1，加在每一幕上，選曲時用）
INTENSITY_SHIFT = {"documentary": -0.05, "cinematic": 0.1, "cartoon": 0.0}

# 腳本與分鏡規則（director_plan.py 檢查、Studio 的劇本／導演提示詞引用）
SCRIPT_RULES = {
    "documentary": {
        "bannedOpenings": ["大家好", "哈囉大家好", "嗨大家好", "今天我們來", "今天我们来", "今天要跟大家", "今天要跟大家", "歡迎來到", "欢迎来到", "我們一起來認識", "我们一起来认识", "小朋友"],
        "maxCharacterShare": 0.25,   # 擬人化角色台詞佔全部句子的上限
        "maxCharacterShotShare": 0.2,  # 以角色為主體的鏡頭佔全片時間的上限
        "minExplainShare": 0.6,      # 硬體／原理／資料（3D 或混合）鏡頭的下限
    },
    "cinematic": {"bannedOpenings": ["大家好", "今天我們來", "今天我们来", "歡迎來到", "欢迎来到", "小朋友"], "maxCharacterShare": 0.3, "maxCharacterShotShare": 0.25, "minExplainShare": 0.55},
    "cartoon": {"bannedOpenings": [], "maxCharacterShare": 1.0, "maxCharacterShotShare": 1.0, "minExplainShare": 0.0},
}


def resolve(seq_nar: dict | None = None, plan: dict | None = None) -> str:
    for v in (os.environ.get("PIKARA_STYLE"), (plan or {}).get("style"), (seq_nar or {}).get("style")):
        if v in STYLES:
            return v
    return DEFAULT


def music_allowed(item: dict, style: str) -> bool:
    if style == "cartoon":
        return True
    tags = {str(t).lower() for t in item.get("tags") or []}
    return not (tags & CHILDISH_TAGS) and not item.get("childish")


def map_mood(mood: str, style: str) -> str:
    return MOOD_MAP.get(style, {}).get(mood, mood)
