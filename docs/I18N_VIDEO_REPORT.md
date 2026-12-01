# 八語影片製作：配音評估與測試影片報告

> **第三階段（2026-11-29）的結果在最後的 §6–§11。** 狀態表（下方「結論」）已依第三階段更新。

> 2026-11-29，分支 `feat/cross-platform`（Draft PR #3）。測試機：Mac mini M2（16 GB，macOS 27），CosyVoice 3 在 CPU fp32 上執行（Mac 的預設），使用旁白本人的參考聲音，Whisper 使用 faster-whisper large-v3-turbo，並明確指定各語言。**所有結果都是機器量測，尚未經母語者聽測。** 這次沒有下載任何新模型或字型。

## 結論

| 語言 | 狀態 | 根據 |
|---|---|---|
| zh-TW 繁體中文 | **完整測試** | 既有的正式製作流程（Windows、Mac、Linux CI） |
| zh-CN 簡體中文 | **完整測試** | 既有的正式製作流程（Bilibili 版） |
| en-US 英文 | **部分測試** | 配音 A/B 與 CLI 測試影片都通過；尚未經母語者聽測，UI 是機器草稿 |
| de-DE 德文 | **部分測試** | 同上 |
| fr-FR 法文 | **部分測試** | 同上 |
| es-ES 西班牙文 | **部分測試** | 同上；數字改用西文念法後數字句 0.29 → 0.18（其餘是 Whisper 寫成 GHz／W） |
| ko-KR 韓文 | **部分測試** | 同上；第三階段：打包 Noto Sans KR，數字改用韓文念法後數字句 CER 0 |
| ja-JP 日文 | **部分測試** | CosyVoice 需要片假名：第三階段起由 SudachiPy 自動轉換（選用安裝），打包 Noto Sans JP |
| it-IT、ru-RU 等 | **不支援** | 不在語言清單內（CosyVoice 3 有列，但 Studio 沒有實作或測試） |

「部分測試」的意思是：在真機上用 CLI 做出一支完整的短片（配音 → 字幕 → 渲染 → MP4），而且 Whisper 在該語言下聽得出每一句。以下項目**都還沒測**：

- 母語者聽測
- 由 AI 撰寫劇本與動畫的完整流程（測試使用自訂腳本，外部 Agent 不做任何修改，動畫是通用樣板）
- Windows 與 Linux 上的這六種語言
- 長片

## 1. 配音評估（CosyVoice 3，每種語言 3 句）

工具：`pipeline/scripts/voice_ab.py` 加上 `tts_cli_cosy.py`，使用與正式製作相同的模型、種子與參考聲音。非中文一律使用 CosyVoice 3 的跨語言模式（`inference_cross_lingual`），因為參考聲音是中文旁白。

錯誤率的算法：中文、日文、韓文用 CER（日韓先做 NFKC，並去掉空白與標點）；英、德、法、西用 WER（轉小寫、去標點、小數逗號換成小數點、數字分組合併）。

| 語言 | 短句 | 科普句 | 數字句 | 備註 |
|---|---|---|---|---|
| en-US | WER 0.20 | 0.00 | 0.06 | 短句的 "the" 被聽成 "this" |
| de-DE | 0.00 | 0.00 | 0.00 | |
| fr-FR | 0.00 | 0.00 | 0.00 | |
| es-ES | 0.00 | 0.00 | 0.29 | Whisper 把 "16 000 / gigahercios / vatios" 寫成 16.000、GHz、W，大多是寫法差異，要聽測確認 |
| ko-KR | CER 0.00 | 0.00 | 0.20 | 「약 15와트」被聽成「약 3W」：可能真的念錯，要聽測 |
| ja-JP（漢字原文） | 0.83 | 0.70 | 0.52 | **不可用**：漢字被念成中文讀音 |
| ja-JP（全平假名） | 1.00 | 0.38 | 0.38 | 仍不可用 |
| ja-JP（空格分詞的片假名） | 0.00 | 0.10 | 0.19 | **可用**。剩下的差異是寫法（さまざま／様々）與 個／子、GHz／W |

日文的處理方式正是 CosyVoice 官方範例寫的（`example.py`："for Japanese usage, you must translate it to katakana"）。在 Mac 上，CosyVoice 的文字正規化本來就關閉（wetext 從 ModelScope 下載會回 403，見 KNOWN_ISSUES #25），所以「有前端」和「無前端」的結果完全相同。

### 自然語速（3 句中位數，未強制）

寫進 `languages.json` 的 `rate.perSecond`，用來估算劇本長度：

| 語言 | 語速 |
|---|---|
| en-US | 3.0 字／秒（words） |
| de-DE | 2.6 字／秒 |
| fr-FR | 2.9 字／秒 |
| es-ES | 3.3 字／秒 |
| ko-KR | 4.7 音節／秒 |
| ja-JP | 6.0 字／秒（字幕的漢字＋假名） |

這是 CosyVoice 搭配這個參考聲音的自然速度，不是目標值。正式使用前，需要用更多句子和母語者的意見重新校準。

## 2. 每種語言一支測試短片

做法：`scripts/e2e-headless.sh`，加上 `E2E_LANG=<code>` 和 `scripts/e2e-script.<code>.md`。每種語言用同一篇「為什麼天空是藍色的」（5 句，機器翻譯草稿），完全用 CLI，不開視窗。每種語言各自有獨立的專案與資料夾，都放在外接硬碟上。

| 語言 | 影片 | 製作時間 | 每句 CER（Whisper，對照字幕） | 字型 |
|---|---|---|---|---|
| en-US | 27.0 s，1080p H.264 + AAC | 382 s | 0.05、0、0、0、0（Sunlight → "some light"） | 打包字型 |
| ko-KR | 31.4 s | 260 s | 0.04、0、0、0、0 | **韓文字全部用系統字型**（Apple SD Gothic Neo） |
| de-DE | 33.0 s | 276 s | 0.03、0、0、0、0 | 打包字型 |
| fr-FR | 32.2 s | 260 s | 0.01、0、0、0、0 | 打包字型 |
| es-ES | 33.0 s | 260 s | 0、0、0、0、0 | 打包字型 |
| ja-JP | 29.3 s | 245 s | 0、0、0.03、0.04、0 | 乱、当、気 這 3 個字用系統字型（Hiragino） |

產出的檔案：每種語言的影片、關鍵幀（第 1、5、10、15 秒）和 `report.json`，都在 Mac 外接硬碟的 `"/Volumes/agars data/pikara-test/e2e-lang/<code>/"`。配音 A/B 的音檔與 `listen.md` 在 `voiceab/out3`、`out4`、`out5`。這些檔案都沒有提交到 git，也沒有上傳。

### 測試中發現並已修正的問題

1. **日文第一次失敗**：配音正確（CER 0–0.04），但片假名的 `speak` 和 Whisper 輸出的漢字對不起來（0/39 字），結果每句都「缺少時間邊界」。
   - 修正：念法與字幕不同字系時，改用字幕對時間，再在時間軸裡按比例映射回 `speak`。
   - 重跑後完成，30/30、17/17、30/31、25/26、31/31 字對上。
2. **法文字幕有孤字**：一個字（「différente.」）單獨成一段字幕。
   - 已修正斷句規則：太短的尾段會和前一段平衡分配。
   - 修正後只做了單元測試，**還沒有重新渲染影片確認**。

## 3. 各語言的處理方式（程式）

- **輸出語言：** `AutoConfig.language` 接受 6 個 BCP-47 代碼（舊值 `en` 等於 en-US），每種都是單一語言的影片。
- **劇本：** 每種語言有各自的旁白規則：字幕長度、`speak` 念法規則，日文必須是片假名。長度以 words（拉丁字母語言）或字／音節（中日韓）計算。
- **配音：** 工作會傳入 `PIKARA_LANG=<code>`，`generate_voiceover_cosy.py` 從 `languages.json` 取得 Whisper 語言，非中文改用跨語言模式。
  - 發音字典只有 zh／en 有，其他語言不套用，也不會改用中文字典。
  - 日文的 `speak` 只要含漢字就拒絕合成。
- **檢查：** 每種語言有自己的語音單位與語速上下限（audio_integrity）。發音檢查使用該語言的 Whisper 字元錯誤率。
- **字幕：** 英、德、法、西、韓依空白分詞斷句（韓文每段 24 音節，拉丁字母每段 46 個字母）；日文依標點斷句。
- **字型：**
  - Remotion 會在 `public/fonts` 有 Noto Sans KR／JP 時自動使用，現在沒有。
  - `scripts/check_glyphs.py` 會列出打包字型缺少的字。
- **GUI：** 新影片畫面的「其他語言（試驗）」選單。

## 4. 需要你決定的事

1. **字型下載（需要你同意）：** Noto Sans KR 與 Noto Sans JP（SIL OFL 1.1，可以隨專案散布），每個約 5–10 MB（下載前會再確認實際大小）。下載後韓文、日文就不會依賴系統字型，日文漢字也會用日本字形。目前沒有下載。
2. **母語者聽測：** 6 種語言的測試影片和 A/B 音檔都需要母語者聽過，才能考慮改成「完整測試」。韓文和西班牙文的數字句請特別注意。
3. **日文漢字轉片假名**目前交給寫劇本的 AI。如果要自動轉換，需要日文斷詞工具（例如 pyopenjtalk、fugashi＋UniDic），這是新的下載，也要先確認授權。

## 5. 還沒做的事

- 用真正的 AI 劇本與動畫做這六種語言的影片（測試只走自訂腳本和通用樣板）
- Windows（CUDA）與 Linux 上的這六種語言
- 各語言的發音字典（目前只有 zh／en）
- 語速的正式校準
- UI 翻譯的母語者審閱


---

# 第三階段（2026-11-29）

> 規則不變：沒有母語者聽測，新的六種語言一律維持「**部分測試**」。下面每一項都註明在哪台機器、用什麼方式測過；沒測過的寫「未測試」。

## 6. 字型：打包 Noto Sans JP／KR

- 來源：google/fonts（noto-cjk Sans2.004），未修改；`pipeline/public/fonts/NotoSansJP-VF.ttf`（9,589,900 bytes）、`NotoSansKR-VF.ttf`（10,414,588 bytes），完整授權文字 `OFL-NotoSansJP.txt`、`OFL-NotoSansKR.txt`，SHA-256 記在 THIRD_PARTY_NOTICES.md。
- 日文影片把 Noto Sans JP 排在最前面（日本字形），韓文影片把 Noto Sans KR 排在最前面；語言由 `PIKARA_LANG` 經 `REMOTION_PIKARA_LANG` 傳進頁面。
- `check_glyphs.py`：六種語言的測試劇本所有字元都由打包字型涵蓋（缺字 0）。
- **實際畫面（Mac mini，重新渲染）**：韓文標題與字幕用 Noto Sans KR；日文「気」「乱」以日本字形顯示，不再改用系統字型。
- 限制：第三階段之前建立的專案沒有這兩個字型檔（同步機制只更新腳本），需要手動複製（KNOWN_ISSUES #30）。

## 7. 日文自動轉片假名

詳細評估：docs/JA_KANA_EVALUATION.md。採用 SudachiPy＋SudachiDict-core（Apache-2.0；字典含 UniDic，BSD-3-Clause）；pykakasi 是 GPL-3.0，不使用。

| 測試 | 結果 |
|---|---|
| 與人工片假名比較（8 句） | 8／8 完全相同（忽略空格） |
| 配音 A/B，Mac，直接用漢字原文（自動轉換） | CER 0.08／0.10／0.17（人工片假名：0／0.10／0.19） |
| 測試影片，Mac，**沒有提供任何人工片假名** | 5 句 CER 全部 0 |
| 測試影片，Windows CUDA，沒有人工片假名 | 5 句 CER 全部 0 |

人工念法保留：`pronunciation.ja-JP.json`（多音字、外來語）與專案的 `pronunciation.user.ja-JP.json`（專有名詞）優先於自動轉換。

## 8. 數字、單位、各語言發音字典

- 每種語言各自一個字典：`pipeline/scripts/pronunciation.<代碼>.json`（八種）。不會改用其他語言的字典。zh-TW／zh-CN 目前沒有新增項目（避免既有作品被重新配音），沿用共用的 `pronunciation.json`。
- `spoken_numbers.py`：韓（漢字音數詞）、日（片假名，含「個」「回」音變）、德（含年份）、法、西（含單複數與 un／ein）把數字與數字後的單位念成文字；英文只展開單位；中文不變。單元測試 70 項（＋日文 4 項需要 SudachiPy）。

配音 A/B（Mac，CosyVoice 3，Whisper 對照原文；數字句）：

| 語言 | 第二階段 | 第三階段 | 剩下的差異 |
|---|---|---|---|
| ko-KR「약 15와트」 | 0.20（被聽成 3W） | **0.00** | — |
| es-ES | 0.29 | 0.18 | Whisper 把念出來的「gigahercios／vatios」寫成 GHz／W |
| fr-FR | 0.00 | 0.06 | 同上（GHz） |
| de-DE | 0.00 | 0.00 | — |
| en-US | 0.06 | 0.06 | GHz |

## 9. 測試影片

### 9.1 Mac mini M2（CPU 配音），重新渲染 fr／ko／ja

| 語言 | 長度 | 每句 CER | 檢查 |
|---|---|---|---|
| fr-FR | 32.2 s | 0.01、0、0、0、0 | **孤字修正實際確認**：「longueur d'onde différente.」同一段字幕，不再單獨一個字 |
| ko-KR | 31.4 s | 0.04、0、0、0、0 | Noto Sans KR，缺字 0 |
| ja-JP | 32.3 s | 0、0、0、0、0 | 沒有人工片假名（SudachiPy 自動）；Noto Sans JP |

### 9.2 Windows，RTX 4050 Laptop（CUDA 配音、GPU 渲染、NVENC），八種語言

全部以命令列執行，獨立的資料夾與專案（`D:	\i18n-win`），不使用你正在用的 Studio 或資料庫；CosyVoice 以唯讀方式共用。

| 語言 | 成品 | 長度 | 每句 CER | 製作時間 |
|---|---|---|---|---|
| zh-TW | EP02_Final.mp4，1080p H.264 | 36.6 s | 0、0.08、0.05、0.05、0 | 約 6 分 |
| zh-CN | EP02_Bilibili_zh-CN.mp4 | 25.9 s | （簡體配音紀錄在另一個資料夾，未統計） | 258 s |
| en-US | EP02_Final_en.mp4 | 27.7 s | 0、0、0、0、0 | 227 s |
| ja-JP | EP02_Final_ja-JP.mp4 | 32.8 s | 0、0、0、0、0（自動片假名） | 276 s |
| ko-KR | EP02_Final_ko-KR.mp4 | 30.0 s | 0、0、0、0、0 | 243 s |
| de-DE | EP02_Final_de-DE.mp4 | 27.3 s | 0、0、0、0、0 | 212 s |
| fr-FR | EP02_Final_fr-FR.mp4 | 32.6 s | 0.01、0、0、0、0 | 約 4 分 |
| es-ES | EP02_Final_es-ES.mp4 | 35.6 s | 0、0、0、0、0 | 274 s |

測試過程中發現並修正（都是測試腳本，不是 Studio 本身）：
- Git Bash 無法對 Windows 原生程序送出 Ctrl+C，完成後的工作程序停不下來 → 改用 taskkill。
- 測試報告用系統預設編碼（cp950）寫入，非 ASCII 文字失敗 → 改成 UTF-8。影片本身都已完成。
- 這台電腦上 npm 安裝腳本透過 cmd.exe 找不到 `node`。原因：PATH 裡有一筆多了引號的項目（`C:\Program Files\GitHub CLI"`），cmd.exe 從那一筆之後就找不到程式，而 Node 的資料夾排在後面 → 測試時改用 Git Bash 執行 npm 腳本。**你用 Studio 安裝 npm 套件時也會遇到；修正方式是在「系統 → 環境變數」把那一筆的引號拿掉（這是系統設定，我沒有更改）。**

## 10. 介面（GUI）

- **Mac mini 實機視窗**，內建介面導覽（`PIKARA_UI_TOUR=1`，每頁、每個分頁、淺色與深色，共 42 步，檢查版面溢出、無標籤按鈕、導覽狀態；自我測試證明檢查不是盲的）。資料、WebKit 儲存與偏好設定都導到外接硬碟，內建硬碟沒有新增檔案。
  - 完整 42 步：zh-TW、zh-CN、en-US、ja-JP、ko-KR、fr-FR、es-ES。導覽與錯誤 0。
  - **de-DE 未完成**：只跑到第 7 步。原因不是程式：macOS 紀錄是正常的「使用者結束 App」（loginwindow applicationQuit），而且當時有人在那台 Mac 上用遊戲手把（另一個帳號的桌面工作階段）。為了不打擾使用者，我停止了在 Mac 上開視窗的測試。
  - 發現：「硬體與效能」頁在 Mac 上有 7 px 溢出，而且說明文字寫的是 Windows（DXGI／Direct3D 12）。已修正為依作業系統顯示（macOS／Linux 各自的偵測方式；Direct3D 12、LUID、WebView2 只在 Windows 顯示），並讓設定列可以縮小。第二輪 ko-KR 0 個問題，但 zh-TW 仍有 7 px；之後又加了一層保護（選單與滑桿不超過欄寬），**這一版還沒有在 Mac 上重新確認**。
  - 截圖：macOS 不允許從 SSH 擷取畫面（「could not create image from display」），所以沒有截圖；版面檢查是 App 自己在視窗裡量測的結果。
- **Windows**：這次沒有跑 GUI 導覽（你正在用這台電腦，規則是不能跳出視窗）。**未測試。**
- **Linux GUI**：只有計畫（docs/LINUX_GUI_PLAN.md）。**未實作、未測試。**

### 10.1 Mac GUI 異常退出調查（2026-12-01）

- 2026-11-29 的提早結束不是程式問題：macOS 的紀錄是正常的使用者結束（loginwindow applicationQuit），當時有人用遊戲手把在使用那台 Mac。
- 2026-12-01 在 Mac 閒置（無輸入約 11 小時）時重跑：**8 種語言全部完成 42 步導覽**，導覽與錯誤 0。de-DE 也完成。
- 「硬體與效能」的 7 px 溢出：找到是「硬體編碼器」選單的長標籤（WebKit 畫得比選單寬），而且選單與說明文字在所有介面語言都沒有翻譯。已修正（選單不超出、標籤欄至少 35%、選項與說明由執行時訊息目錄翻譯）。**Mac 實機：8 種語言 0 個版面問題。**
- 截圖：macOS 仍不允許從 SSH 擷取畫面，版面檢查是 App 自己在視窗內量測。

## 11. 命令列與執行時訊息

- 979 則執行時訊息（錯誤、進度、狀態）在七種語言都有翻譯（zh-CN 由 OpenCC 1.4.2 產生；其他六種是機器草稿）。實測：en、ja、de、fr、ko 的錯誤與「沒有任何製作」訊息正確顯示；`--json` 欄位維持 zh-TW 並附 `errorLocalized`。
- 未翻譯：pipeline（Python）腳本印出的日誌行仍是 zh-TW。

## 12. 由 AI 撰寫劇本與動畫的六種語言影片（Windows RTX 4050）

真正的自動製作流程：Claude Code（你的訂閱帳號）做資料研究、撰寫劇本與每一幕的動畫程式，CosyVoice 配音（CUDA）、Whisper 對齊、混音、Remotion 渲染（GPU）、QA、交付。主題都是「天空為什麼是藍色的」、目標 1 分鐘；**畫面 AI 審查關閉**（節省時間與用量），所以 11 步中的「分鏡設計」略過。獨立的測試資料夾與專案（`D:	\i18n-wini`），不使用你的 Studio 與資料庫；全程命令列、不開視窗。2026-11-29 開始，中間因你暫停而停止，2026-12-01 接續完成（de-DE 從中斷的動畫步驟繼續）。

| 語言 | 結果 | 成品 | 長度 | 句數 | 每句 CER 平均／最大 | CER > 0.1 |
|---|---|---|---|---|---|---|
| en-US | 成功（11 步，分鏡略過） | `projects/EP02/output/EP02_Final_en.mp4` | 94.8 s | 23 | 0.007／0.077 | 0 |
| ja-JP | 成功 | `projects/EP03/output/EP03_Final_ja-JP.mp4` | 86.9 s | 21 | 0.026／0.143 | 2 |
| ko-KR | 成功 | `projects/EP04/output/EP04_Final_ko-KR.mp4` | 76.5 s | 20 | 0.030／0.133 | 2 |
| de-DE | 成功（暫停後接續） | `projects/EP05/output/EP05_Final_de-DE.mp4` | 76.3 s | 20 | 0.009／0.088 | 0 |
| fr-FR | 成功 | `projects/EP06/output/EP06_Final_fr-FR.mp4` | 70.8 s | 20 | 0.023／0.143 | 2 |
| es-ES | 成功 | `projects/EP07/output/EP07_Final_es-ES.mp4` | 80.7 s | 20 | 0.016／0.111 | 1 |

（路徑相對於 `D:	\i18n-wini\project`。）

觀察：
- AI 依各語言的旁白規則撰寫：日文的 `speak` 全部是以空格分詞的片假名（例：「ハレタ ヒ ノ ソラ、ナゼ アオイ ノ デショウ？」），並加入擬人化角色與對白；德文、法文的圖表用該語言的小數逗號（×9,4、0,3 nm），法文用法式標點空格。
- 畫面截圖（第 25–30 秒）：韓文、德文、法文的標題與字幕字型正確（Noto Sans KR／TC）。兩個小問題：韓文一幕中角色短暫遮住圖表數值標籤；法文一幕轉場時章節標題與淡出中的舊標題重疊。畫面 AI 審查開啟時會檢查這類問題，這次沒有開。
- **未測試**：母語者聽測與看片；畫面 AI 審查開啟的完整流程；Mac／Linux 上的 AI 自動製作。

## 13. 仍需要你決定或處理的事

1. **母語者聽測**：六種語言的測試影片與 A/B 音檔。這是改成「完整測試」的唯一途徑。
2. **產品圖示**：Studio 現在用的是已發布的 Pikara 啟動畫面標誌（與目前的 Create Your World 圖示相同）。CYW 另有一份「CYW Brand System」草稿（`feature/brand-icons`，標示「等待 Owner 確認、尚未整合」），裡面 Studio 有自己的圖示（金黃色播放鍵＋火花）。要不要改用那一份，需要你決定。
3. **Mac 上的 GUI 測試**：那台 Mac 有人在用時不會再開視窗；de-DE 導覽與 7 px 修正的確認需要找沒人使用的時段。
