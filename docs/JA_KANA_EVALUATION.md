# 日文漢字 → 片假名 自動轉換：工具評估

> 2026-11-29，分支 `feat/cross-platform`。為什麼需要：CosyVoice 3 會把日文漢字念成中文讀音（Mac mini 實測 CER 0.52–0.83），官方範例要求日文輸入「以空格分詞的片假名」。到目前為止片假名由寫劇本的 AI 手寫；這份評估找一個授權合法、可以自動轉換的工具。

## 1. 候選與授權

| 工具 | 授權 | 安裝 | 結論 |
|---|---|---|---|
| **SudachiPy 0.7 + SudachiDict-core 20261015** | Apache-2.0（Works Applications）；字典含 UniDic（BSD-3-Clause，© The UniDic Consortium）與部分 NEologd（Apache-2.0） | `pip install "sudachipy>=0.7,<0.8" sudachidict_core`；Windows／macOS／Linux 都有預編譯 wheel；字典約 75 MB | **採用**（選用相依） |
| pyopenjtalk 0.4 | 程式 MIT；Open JTalk 與其字典 Modified BSD | 只有原始碼套件（需要 C/C++ 編譯器）；字典在第一次使用時另外下載 | 不採用：安裝需要編譯器，第一次執行還要再下載 |
| fugashi + unidic-lite | MIT／BSD-3-Clause | 有 wheel；unidic-lite 約 46 MB | 可用的備案；讀音品質與 Sudachi 相近，但 Sudachi 的 mode C 分詞較適合朗讀 |
| cutlet | MIT | 只輸出羅馬字 | 不適用（需要片假名） |
| pykakasi | **GPL-3.0-or-later** | — | **不使用**：與 Studio 的 MIT 授權不相容 |

Studio 不隨附 SudachiPy 或字典，由使用者用 pip 安裝到配音環境（與 OpenCC 相同的方式）。已記錄在 THIRD_PARTY_NOTICES.md。

## 2. 做法（`pipeline/scripts/ja_kana.py`）

1. **人工念法優先**：`pronunciation.ja-JP.json` 的 terms（多音字：今日→キョウ、明日→アシタ、一日→イチニチ、日本→ニホン…；外來語與縮寫：GPU→ジーピーユー），再加上專案根目錄的 `pronunciation.user.ja-JP.json`（專有名詞，後載入者優先）。
2. **數字與單位**：`spoken_numbers.py`（160億→ヒャクロクジュウオク、3.5→サン テン ゴ、1個→イッコ、15W→ジュウゴ ワット）。
3. **SudachiPy mode C** 斷詞取讀音；助詞依發音寫：は→ワ、へ→エ、を→オ；標點跟在前一個詞後面。
4. 配音時：日文句子的 TTS 文字只要還有漢字或平假名，而且有安裝 SudachiPy，就自動轉換（寫進配音 json 的 `ttsText` 與 `pronunciation`，方便母語者檢查）；沒有安裝時維持原本的保護：含漢字的 `speak` 拒絕合成。

## 3. 結果

### 3.1 與人工片假名比較（文字層級）

測試句：e2e 測試劇本 5 句＋配音 A/B 的 3 句（共 8 句），與先前人工寫好的片假名比較（忽略空格）。

| 結果 | 句數 |
|---|---|
| 與人工念法完全相同（CER 0） | 8／8 |

差異只有斷詞位置（例如人工寫「イロ ゴト」，自動是「イロゴト」；「サレ」自動成「サ レ」），不影響念法。

### 3.2 實際合成（Mac mini，CosyVoice 3 跨語言模式 + Whisper ja）

見 §3.3（Mac 上的 A/B 結果），以及 docs/I18N_VIDEO_REPORT.md 的日文測試影片（這次的日文影片**沒有**提供人工片假名，全部由 SudachiPy 自動轉換）。

### 3.3 A/B

（待 Mac A/B 完成後填入）

## 4. 限制

- 多音字、人名地名：Sudachi 依字典選最常見的讀音；錯的時候需要在 `pronunciation.user.ja-JP.json` 加人工念法。
- 助數詞的音變只處理「個」「回」；其他（本、分、杯…）依 Sudachi 的讀音，可能不正確。
- 長音（トウキョウ／トーキョー）照字典讀音寫，CosyVoice 兩種都能念，但沒有逐一聽測。
- **母語者聽測尚未進行**，日文仍是「部分測試」。
