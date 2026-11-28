# PoC 驗證紀錄

日期：2026-11-28（Asia/Taipei）。全部寫入實驗目錄或測試暫存目錄，沒有修改使用者真實 Codex 對話、設定或資料庫。

## Windows

- Codex CLI：`0.171.0-alpha.13.2`。
- Python：`3.9.10`。
- `CODEX_SYNC_INTEGRATION=1 python -m unittest discover -s tests -v`：12 項通過。
- 整合案例實際啟動 App Server：A 載入 1 回合 / 2 則訊息 → B 匯入 → B 加入合成回合 → A 快轉 → A 讀回 2 回合 / 4 則訊息 → App Server 重開後仍為 2 / 4。
- 測試涵蓋：重複匯入、過期快照、離線分岔、預覽後本機改變、快照損毀、未完成回合、ordinal 缺漏、指定專案、路徑元件邊界、替換失敗保留原檔與備份。

## Ubuntu WSL2

- Linux kernel：`6.18.58.1-microsoft-standard-WSL2-x86_64`。
- Python：`3.12.3`。
- `python3 -m unittest discover -s tests -v`：11 項通過、1 項 App Server 整合測試略過。
- `shutil.which('codex')` 為 `None`，因此未宣稱 Linux App Server 已通過。

## Windows → Linux → Windows

使用 `tests/cross_platform.py`，Windows 執行 prepare、Ubuntu WSL 執行 receive、Windows 執行 finish。

- 使用實際 Windows Python 和 Linux Python，兩邊看到的目錄分別為 `C:\...` 與 `/mnt/c/...`。
- Windows A 匯出 8 筆 rollout 紀錄（含 resume 加入的設定事件）。
- Linux B 匯入、加入一個合成回合、匯出 14 筆紀錄。
- Windows A 判定 `fast_forward`，共同前綴為 8 筆，保留原始備份後套用。
- Windows App Server 成功 resume，cwd 指向 A 的專案，列表可見，分頁 API 讀得 2 回合 / 4 則訊息。
- 原始合成測試輸出留在 `.poc/windows-linux-roundtrip/prepare.json`、`receive.json`、`finish.json`；`.poc/` 不納入版本控制。

## 實驗發現

1. 新版 paginated rollout 必須保留逐筆 `ordinal`；缺漏時 App Server 拒絕 resume。
2. paginated 顯示項目使用 `event_msg.item_completed`；只放舊版 `user_message` / `agent_message` 事件，不足以重建新版列表項目。
3. 在本次 Windows 版本，Codex 可以由搬入的完整 rollout 重建分頁索引，不必搬整份 `state_5.sqlite` 或 `thread_history_1.sqlite`。
4. `thread/resume` 會追加設定事件；驗收後匯出應包含該事件。這不是純讀取檢查。

## 尚未完成的驗收

- 兩台獨立實機上的桌面版列表／專案歸屬。
- 使用同一帳號、帶 account-scoped metadata 的真實測試對話往返。
- Linux 原生 App Server 與桌面版重新開啟。
- 在 B 實際產生模型回覆、修改 repo，回 A 再續聊。
- 其他 Codex 版本、附件、跨多個工作區根目錄、fork／子代理、獨立記憶與 goal 資料。

因此目前結果是「跨平台快照交接與 Windows App Server 相容性 PoC 通過」，不是「兩台桌面版原生續聊全面通過」。
