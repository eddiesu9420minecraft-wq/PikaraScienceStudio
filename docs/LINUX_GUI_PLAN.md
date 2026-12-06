# Linux 圖形介面（GUI）支援計畫

> 2026-11-29，分支 `feat/cross-platform`。**這份文件只是計畫，沒有任何 Linux GUI 程式碼，也沒有在 Linux 上開過視窗。**
> 目前 Linux 版是純命令列（docs/LINUX.md），這個設計維持不變：GUI 會是另一個可選的套件，CLI 套件照舊不依賴任何圖形函式庫。

## 1. 目標與不做的事

- 目標：在 Ubuntu 22.04／24.04 與 Fedora 40+（x86_64，之後 arm64）提供與 Windows／macOS 相同的 Studio 視窗：Home、新影片、製作看板、語音工作室、設定，以及 CYW 統一啟動畫面（pikara-splash）。
- 引擎、佇列、資料庫、CLI 完全共用 `crates/studio-core`，不分叉。
- 不做：Linux 專屬功能、Flatpak 沙盒內的 GPU 配音（第一版先不支援，見 §6）、自動更新（沿用 P9 的時程）。

## 2. 技術選擇

| 項目 | 選擇 | 原因 |
|---|---|---|
| 視窗框架 | Tauri 2（與 Windows／macOS 相同） | 前端、指令、外掛（pikara-splash）全部共用；Linux 上使用 WebKitGTK 4.1 |
| WebView | WebKitGTK 4.1（`libwebkit2gtk-4.1-0`） | Tauri 2 在 Linux 的唯一選項；Ubuntu 22.04+、Fedora 38+ 內建套件 |
| 套件格式 | 第一版 `.deb` 與 AppImage；之後評估 Flatpak | `.deb`／AppImage 由 `tauri build` 直接產生；AppImage 不需安裝權限 |
| 顯示伺服器 | X11 與 Wayland 都支援（GTK 自動選擇） | 需要在兩者都實測（§5） |
| CLI 套件 | 維持現有 `PikaraScienceStudio_<ver>_linux-<arch>.tar.gz`（無 GUI 依賴） | 伺服器、SSH、CI 使用者不受影響；CI 的 `ldd` 檢查保留 |

## 3. 需要修改的地方（預估）

1. **建置設定**
   - `studio/app/src-tauri` 已經把 Windows 專屬相依放在 `cfg(windows)`；需要確認 `tauri` features 在 Linux 能編譯（`tray-icon` 需要 `libayatana-appindicator3`，若用到就列為相依）。
   - `pikara-splash` 的透明視窗在 Linux 需要合成器（compositor）；沒有合成器時改用不透明背景（splash 已有 `theme` 參數，需要加「不透明」後備）。
2. **平台層**（`crates/studio-platform`）
   - 已有：`open_in_file_manager`（xdg-open）、`keep_awake`（Linux 為安靜的 no-op）、GPU 偵測（`hardware/linux.rs`）。
   - 需要：檔案選擇對話框（Tauri `dialog` 外掛在 Linux 走 GTK／xdg-desktop-portal）、通知（`notify-send`／portal）、單一執行個體（`tauri-plugin-single-instance` 在 Linux 用 D-Bus）。
3. **前端**
   - 字型：Linux 沒有 Microsoft JhengHei／Apple 字型；UI 的 font stack 加入 `Noto Sans CJK TC`／`Noto Sans TC`，並在缺字時由 `doctor` 提示安裝 `fonts-noto-cjk`。
   - 快捷鍵與選單文字：目前以 Ctrl 為主，Linux 與 Windows 相同。
   - WebKitGTK 與 WebView2 的差異：需要跑一次 `check-ui`、UI 導覽（`PIKARA_UI_TOUR=1`）找出版面問題（WebKitGTK 的 `backdrop-filter`、`:has()`、捲軸樣式支援度不同）。
4. **doctor**：新增 Linux GUI 檢查（WebKitGTK 版本、合成器、`xdg-open`、字型）。
5. **CI**：`cross-platform.yml` 新增 `linux-x64-gui` 工作：安裝 `libwebkit2gtk-4.1-dev libayatana-appindicator3-dev librsvg2-dev`，`tauri build --bundles deb,appimage`，並在 `xvfb-run` 下執行 `--selftest`、`check-ui --exe` 與 UI 導覽（不需要 GPU）。CLI 套件的 `ldd` 檢查保留，證明 CLI 仍不依賴 GUI 函式庫。

## 4. 階段與驗收

| 階段 | 內容 | 驗收 |
|---|---|---|
| L0 | 在 Ubuntu 24.04 編譯 GUI（不打包）；`--selftest`、`nogui` 指令 | CI 綠燈；`nogui` 不建立 WebView（沿用 check-ui 的檢查） |
| L1 | `.deb`／AppImage；啟動畫面、Home、設定 | `xvfb-run` 下 UI 導覽 0 個版面問題；真機（X11 與 Wayland 各一）截圖 |
| L2 | 完整製作：GUI 啟動配音（CPU，之後 CUDA）、渲染、QA、開啟資料夾 | 真機上一支完整短片；中斷與續跑 |
| L3 | 8 種介面語言、CJK 字型、輸入法（fcitx5／ibus）輸入中文主題 | 每種語言一張截圖；中文輸入實測 |
| L4 | arm64、Flatpak 評估、自動更新 | 另行計畫 |

## 5. 測試環境（需要你決定）

- CI 的 `xvfb-run` 可以涵蓋 L0／L1 的自動檢查，但**不能代替真機**（GPU、Wayland、輸入法、字型）。
- 真機選項：本機 WSL Ubuntu（WSLg 有 Wayland／X11，但 GPU 是 WSL 的 CUDA 轉接，不等於原生 Linux）或一台實體 Linux 電腦。**使用 WSL 或安裝任何系統套件前會先詢問你。**

## 6. 風險

- WebKitGTK 的效能與 WebView2／WKWebView 不同：製作看板的即時更新、動畫預覽需要量測。
- Flatpak 沙盒內無法直接執行使用者的 CosyVoice／ffmpeg／Node（需要 `--talk-name=org.freedesktop.Flatpak` 或 host 執行），所以 Flatpak 延後。
- 發行版差異：WebKitGTK 4.1 在 Ubuntu 20.04 不提供，最低支援 22.04。

## 7. 目前狀態

- Linux GUI：**未實作、未測試**。
- Linux CLI：CI 綠燈（x86_64 完整影片測試；arm64 單元測試與 CLI 測試）。
