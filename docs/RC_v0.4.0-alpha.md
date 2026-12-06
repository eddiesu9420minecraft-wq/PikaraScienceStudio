# Pikara Science Studio v0.4.0-alpha 候選版（RC）報告

> 狀態：**候選版，尚未發布**（2026-12-01 以 1183e32 重新建置並重新驗證）。**旁白自然度修正已包含在這個 RC，但要等你試聽同意**；不同意時可以在發布前移除（或設定 `PIKARA_VOICE_FLOW=0`、`PIKARA_TTS_PRECISION=fp16` 恢復舊行為）。沒有合併、沒有建立 tag 或 GitHub release、沒有上傳、沒有用你的金鑰簽章。發布要等你確認。
> 分支 `feat/cross-platform`（Draft PR #3），RC 建置分支 `rc/v0.4.0-alpha`（同一個 commit，只用來觸發 `rc.yml`）。

## 1. 內容

完整變更：CHANGELOG.md 的 v0.4.0-alpha。重點：

- 跨平台：Windows（視窗＋命令列）、macOS Apple Silicon／Intel（視窗＋命令列，未簽章、未公證）、Linux x86_64／arm64（只有命令列）。
- 開始介面（Home）與八種介面語言；命令列說明與執行時訊息也跟著介面語言。
- 六種新的影片語言（英、日、韓、德、法、西），各自的發音字典、數字念法、字型；日文自動片假名（選用 SudachiPy）。
- Studio 圖示改用 Pikara 統一標誌。

### 隔離（不在這一版提供，或明確標示為試驗）
- 六種新影片語言：介面標示「其他語言（試驗）」，`languages.json` 的狀態是 `partial`，**沒有任何一種標示為完整支援**；需要母語者聽測。
- Linux 圖形介面：沒有（只有計畫，docs/LINUX_GUI_PLAN.md）。
- macOS：未簽章、未公證（第一次開啟需要在「隱私權與安全性」允許）；自動更新只透過 CYW。
- 日文自動片假名需要使用者自己安裝 SudachiPy；沒安裝時維持舊行為（含漢字的念法拒絕合成）。

## 2. 建置物

`rc.yml`（只建置、不簽章、不發布）在 GitHub Actions 上建置，產出一個 workflow artifact `PikaraScienceStudio-RC-UNSIGNED`。檔名與 CYW 的資產規則一致；建置時把路徑改寫（`--remap-path-prefix`），並掃描每個檔案（含 .tar.gz 內的所有檔案）是否有本機路徑或私鑰內容。

- 來源 commit：`1183e32529e69203385a535829289824be2eec2d`（2026-12-01 重新建置；包含旁白自然度修正、六種新語言的重新配音／渲染、硬體頁修正），workflow run `46553856781`（`BUILD-INFO.json`：`signed: false`、`notarized: false`）。
- 本機重新驗證：9 個檔案全部與 `SHA256SUMS.txt` 相符；路徑／私鑰掃描 409 個檔案（含壓縮檔內），0 個符合。
- 證據檔：`docs/rc-evidence/v0.4.0-alpha/`。

## 3. 測試證據

### 3.1 CYW 驗證路徑（離線，使用 CYW 自己的程式碼）
`D:\t\cyw-rc-verify`：連結 CYW `release/v0.2.0-alpha` 的 `cyw-core`（以 `git archive` 匯出的唯讀快照），對 RC 檔案執行：內建目錄的 Studio 規則、頻道判斷（Alpha）、版本比較（> v0.3.4）、六種平台組合（含 Rosetta）的 `select_asset`、SHA256SUMS、GitHub digest（以本機檔案模擬）、簽章狀態（目錄沒有金鑰 → NotConfigured）、壓縮檔內的啟動路徑、竄改檔案必須失敗。

### 3.2 CYW 實際安裝、更新、回滾（test feed）
CYW `release/v0.2.0-alpha` @ `37fb6d7`，`--features test-feed` 建置；`PIKARA_CYW_TEST_FEED` 指向本機資料夾，Studio 的目錄項目換成一次性測試公鑰（因此簽章**必須**通過），RC 以 draft 形式列出。全部在獨立的 `PIKARA_CYW_DATA_DIR`，Windows 另用獨立的 `PIKARA_CYW_ENV_KEY`；只用命令列，不開任何視窗。**沒有使用正式 feed，也沒有使用 Pikara 金鑰。**

（結果見 §5。）

## 4. 雜湊（SHA-256）

| 檔案 | 大小（bytes） | SHA-256 |
|---|---|---|
| `Pikara.Science.Studio_0.4.0-alpha_aarch64.app.tar.gz` | 7,278,001 | `509caa9ae0953de42db987345c98b20c579c85995e7393585a824fd130dfc401` |
| `Pikara.Science.Studio_0.4.0-alpha_aarch64.dmg` | 7,322,599 | `11fc660c655a2bfe5af13f95e2eef833211043a60e061f69d90a0190274bc330` |
| `Pikara.Science.Studio_0.4.0-alpha_x64-setup.exe` | 5,969,589 | `b83f78d69635474f1d1fdf6bbde16d1a6ee05f7cac4b58d0acf975ea2dcc9f3d` |
| `Pikara.Science.Studio_0.4.0-alpha_x64.app.tar.gz` | 7,718,539 | `e0e97801f583ea8cd8b119f07a2f308970a41316e33e5c117eab3a133f112a91` |
| `Pikara.Science.Studio_0.4.0-alpha_x64.dmg` | 7,758,423 | `f73bd081d7972b634f30f2eed849ff0b498d4918d6a65a411e84deca282cb74a` |
| `PikaraScienceStudio.exe` | 25,394,176 | `bf9ae9400496531c1066d2af3456c375330c29686f8cfe37b1f549b4d11c3977` |
| `PikaraScienceStudio_0.4.0-alpha_linux-aarch64.tar.gz` | 34,612,480 | `7bc56b6208eed18f17d2f37ecc5626fbf8ea6ecab75faa2e68232310e386ab4f` |
| `PikaraScienceStudio_0.4.0-alpha_linux-x86_64.tar.gz` | 34,840,298 | `e7c78c6dad63b91fc8cedc6b8503c224bd0e8002dbddd3a3194ce0754ac1ba6d` |
| `pikara-studio-skill.zip` | 4,635 | `2701d42f54101695f927531c680b03ce390aeabe727842ac195885b74b076fc9` |

## 5. 結果

### CI（commit 1183e32；之前的 RC 5f3239e 也全部通過）
| 工作流程 | 結果 |
|---|---|
| CI（Windows：測試、建置、UI 與翻譯檢查、執行時訊息目錄） | 通過 |
| Release candidate（build only）：Windows、macOS arm64、macOS x64、Linux x64、Linux arm64、組裝與掃描 | 通過 |
| Linux headless E2E（無顯示器、CPU 配音，整部製作） | 通過 |
| Cross-platform（13 個工作） | 見 PR（GitHub 排隊；每次推送會取消前一次） |

### CYW 離線驗證（`cyw-verify-offline.txt`）：28／28 通過
Alpha 頻道；比 v0.3.4 新；六種平台組合都選到正確檔案（Windows → `PikaraScienceStudio.exe` 可攜版；macOS → `.app.tar.gz`；Linux → `linux-<arch>.tar.gz`）；SHA256SUMS 與 digest 都相符；`.app.tar.gz` 與 Linux 壓縮檔內有正確的啟動路徑；竄改的檔案在兩項檢查都失敗。

### CYW 實際安裝（Windows，`cyw-install-windows.log`）
| 情境 | 結果 |
|---|---|
| A：安裝穩定版 v0.3.4（digest、SHA256SUMS、簽章三項通過）→ 執行 `--cli build-info` | 0.3.4 |
| A：並存安裝 v0.4.0-alpha（draft）並設為預設 → 執行 | 0.4.0-alpha，commit 1183e32 |
| A：資料分開 | alpha 版使用 `profiles/PikaraScienceStudio/alpha`；`versions` 顯示 v0.3.4 為 `stable` 設定檔 |
| A：指定執行舊版 `@v0.3.4`、`rollback` 後再執行 | 0.3.4 |
| B：先安裝穩定版，頻道設為 alpha，`cyw update` | 更新到 v0.4.0-alpha，v0.3.4 保留 |
| C：竄改的 v0.4.1-alpha | **拒絕，結束碼 4**，沒有安裝（「與 SHA256SUMS 不符」） |

### CYW 實際安裝（macOS Mac mini M2，`cyw-install-macos.log`）
| 步驟 | 結果 |
|---|---|
| 安裝 v0.4.0-alpha（`.app.tar.gz`，簽章必須通過） | 成功；`--json version`：0.4.0-alpha、macos、aarch64、commit 1183e32 |
| 資料夾 | `profiles/PikaraScienceStudio/alpha`（外接硬碟上的獨立 CYW 資料夾） |
| 竄改的 v0.4.1-alpha | **拒絕，結束碼 4** |
| 內建硬碟 | 沒有新增任何 Pikara／CYW 檔案 |

v0.3.4 沒有發布 macOS 檔案，所以 Mac 上沒有「從 v0.3.4 更新」的情境。

### 沒有測試的項目
- Windows NSIS 安裝檔（`_x64-setup.exe`）：CYW 優先選可攜版 exe，所以 CYW 流程沒有用到它；手動執行安裝程式會跳出視窗（你在用這台電腦），**未測試**。
- macOS `.dmg`、Intel Mac（x64）、Linux 套件透過 CYW 安裝：**未在實機測試**（只有離線驗證與 CI 建置）。
- 視窗：這一輪 Windows 沒有開視窗；Mac 的視窗測試見 docs/I18N_VIDEO_REPORT.md §10（de-DE 未完成）。

## 6. 簽章與發布步驟（由你執行）

目前 CYW 的目錄裡 **Studio 沒有設定簽章公鑰**，所以 CYW 安裝 Studio 時檢查的是：GitHub 的 digest、`SHA256SUMS.txt`（兩者都必須相符），簽章狀態顯示「未設定」。這個 RC 不需要任何簽章就能被 CYW 安裝；**我沒有、也不會偽造任何簽章。**

發布（你確認後）：
1. 合併 PR #3 到 main（或你決定的方式），在合併後的 commit 上建立 tag `v0.4.0-alpha`。
2. 建立 GitHub release，勾選 **pre-release**（CYW 才會把它歸在 Alpha 頻道，穩定頻道的使用者不會自動更新）。
3. 上傳 RC artifact 裡的檔案（不要重新建置，雜湊才會與本報告相同；RC 建於 1183e32，之後的 commit 只有文件。若之後有程式變更，重新執行 `rc.yml` 並更新本報告）：兩個 Windows 檔、四個 macOS 檔、兩個 Linux 檔、`pikara-studio-skill.zip`、`SHA256SUMS.txt`（`BUILD-INFO.json` 不需要上傳）。
4. 確認：GitHub 顯示的每個檔案 digest、`SHA256SUMS.txt`、本報告 §4 三者一致（RELEASING.md 第 6 項）。
5. 用 CYW 確認：`cyw versions PikaraScienceStudio --channel alpha` 看得到 v0.4.0-alpha。

如果你想讓 CYW **要求** Studio 的簽章（建議在穩定版之前做）：
1. 決定用哪一把金鑰（Pikara 發布金鑰，或 Studio 專用的新金鑰；參考 CYW 的 docs/security/KEYS.md 的金鑰角色）。私鑰只在你的離線環境。
2. 對每個安裝檔簽章：`npx tauri signer sign -f <你的私鑰> <檔案>`，產生 `<檔案>.sig`，和檔案一起上傳。
3. 在 CYW 的 `crates/cyw-core/catalog/products.json` 的 PikaraScienceStudio 項目加上 `minisignPublicKey`（公鑰），發布新版 CYW。之後沒有 `.sig` 或簽章不符的 Studio 都會被拒絕安裝。
