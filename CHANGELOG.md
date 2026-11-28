# 版本紀錄

## 0.1.0 — 對話交接 PoC

版本準備日期：2026-11-29。預定 Git tag：`v0.1.0`。

第一版提供單條 Codex 對話的手動匯出與匯入，讓使用者測試在兩台電腦間交接開發。測試目標包含 Windows ↔ Windows 與 Windows ↔ Linux；目前仍是 PoC，CLI 與快照格式可能在後續版本調整。

### 本版功能

- 檢查 Python、Codex 執行檔與對話資料夾。
- 列出本機對話，依對話 ID 與專案路徑匯出快照。
- 預覽匯入結果，將工作路徑映射到接手電腦的專案位置。
- 正式匯入前核對預覽檢查值；更新既有對話前先備份。
- 偵測重複、過期及分岔紀錄，避免直接覆蓋較新或不同的歷史。
- 透過 Codex App Server 檢查能否載入對話、列出回合及讀回訊息文字。
- 提供 Windows、Linux 操作說明與 A → B → A 驗收流程。

### 驗證範圍

- Windows：快照與保護機制測試，以及隔離環境中的 Codex App Server 往返與重開。
- Ubuntu WSL：快照與保護機制測試。
- Windows → Ubuntu WSL → Windows：以合成對話完成跨平台檔案往返，傳回後由 Windows App Server 讀回。

詳細環境與測試證據見 [PoC 驗證紀錄](docs/POC-RESULTS.md)。

### 已知限制

- **Windows ↔ Windows、Windows ↔ Linux 的兩台實機桌面版續聊都待驗證。** App Server 測試成功不等於桌面版驗收成功。
- Linux App Server 整合測試尚未執行，既有 WSL 測試環境未安裝 Linux Codex。
- 快照未加密，請先使用不含機密的測試對話；SHA-256 只用於損毀檢查，不提供來源認證。
- 匯出、正式匯入及 `verify` 前須自行關閉會寫入對話的 Codex 程序。`--closed` 是使用者確認，不是自動關閉功能。
- 只支援單條獨立對話的手動交接；不提供自動同步、分岔合併、附件搬運或一鍵復原。
- 程式碼、登入狀態、開發環境與記憶／排程／goal 等獨立資料不在搬運範圍。
- `verify` 會啟動 Codex 背景服務並可能更新索引；失敗時不會自動還原已更新的索引。
- 使用實驗性的 `thread/resume.path`，Codex 更新後需要重新驗證相容性。
- 本版是直接執行的 Python CLI，尚未提供插件安裝入口。

### 使用方式

需要 Python 3.9+，無額外 Python 套件。從 [README](README.md) 開始，依目前電腦的作業系統選用指令。
