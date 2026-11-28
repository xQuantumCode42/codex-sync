# Codex Sync：換一台電腦，接著原本的對話開發

把指定的 Codex 對話匯出成檔案，帶到另一台電腦匯入，再回到 Codex 繼續工作。之後也能把新增的對話帶回原本的電腦。

目前版本：**0.1.0 — 對話交接 PoC**。功能與已知限制請見 [版本紀錄](CHANGELOG.md)。執行 `python codex_sync.py --version` 可查看版本（Linux 使用 `python3`）。

本工具以 **Windows ↔ Windows** 和 **Windows ↔ Linux** 為測試目標。兩台電腦的專案路徑可以不同：

| 使用情境 | 電腦 A 的專案位置 | 電腦 B 的專案位置 |
| --- | --- | --- |
| Windows ↔ Windows | `C:\work\orchid` | `D:\projects\orchid` |
| Windows ↔ Linux | `C:\work\orchid` | `/home/alice/projects/orchid` |

目前是 PoC（概念驗證）版本，直接用 Python 執行即可，**不用上架，也不用先安裝 Codex 插件**。對話檔案的搬運已完成自動測試；兩台實機能否在桌面版完整續聊，仍需要依下方流程驗證。

## 開始前，先知道這三件事

1. **這個工具搬對話，程式碼另外用 Git 同步。** 不會搬移專案檔案、附件、登入資料或開發環境。
2. **一次只在一台電腦續聊。** 交接給 B 後，先不要在 A 的同一條對話新增內容。兩邊都改了，工具會保留各自資料並拒絕自動合併。
3. **第一輪只用測試對話。** 匯出的檔案尚未加密，包含對話、工具輸出，也可能包含帳號識別資訊。不要放進公開 repo。

## 1. 兩台電腦都先準備好

- 安裝 Python 3.9 或更新版本，不需要額外 Python 套件。
- 安裝並登入 Codex。這輪測試請使用同一 ChatGPT 帳號與工作區，盡量保持兩台 Codex 版本一致。
- 把本工具的 `codex-sync` 資料夾各放一份到兩台電腦。
- 兩台都準備同一個測試專案，先用 Git 同步到相同版本；專案放在哪個磁碟或資料夾都可以。

**在各自的 `codex-sync` 資料夾開啟終端機**，依該台電腦的系統執行：

Windows（PowerShell）：

```powershell
python --version
python codex_sync.py doctor
```

Linux：

```bash
python3 --version
python3 codex_sync.py doctor
```

`doctor` 會顯示 Python 版本、Codex 執行檔位置、Codex 版本與對話資料夾。若 `codex` 是 `null`，請先看後面的「常見問題」。

## 2. 在來源電腦選一條對話

「來源電腦」是你目前正在工作的那台；「接手電腦」是接下來要用的那台。**這兩個角色都可以是 Windows 或 Linux。**

第一次測試，先在來源電腦的 Codex 桌面版開一條全新的本機對話，告訴它：

> 請記住，這個功能的代號是 orchid-47。

等它回答完，再列出對話：

Windows：

```powershell
python codex_sync.py list
```

Linux：

```bash
python3 codex_sync.py list
```

從輸出找到你的專案：`cwd` 是專案路徑，`id` 是對話 ID。記下要搬移的那條對話 ID；接手和傳回時都使用同一個 ID。如果同一專案有多條對話，先對照 Codex 提供的對話 ID 確認，別只憑列表順序選取。

### 下方指令的三個代稱

執行前，請把這些文字換成自己的值，保留外面的引號：

| 指令中的文字 | 要填什麼 |
| --- | --- |
| `THREAD_ID` | 上一步找到的對話 ID，兩台相同 |
| `PROJECT_PATH` | **執行指令的這台電腦**上的專案完整路徑 |
| `PLAN_SHA` | 每次匯入預覽顯示的 `plan_sha256`，不可沿用上一次的值 |

例如 A 的路徑是 `C:\work\orchid`、B 的路徑是 `D:\projects\orchid`，就在 A 填前者、B 填後者。B 若是 Linux，則填 `/home/alice/projects/orchid`。不要在接手電腦填來源電腦的路徑。

## 3. 在來源電腦匯出

先等回合完成，**完整退出來源電腦的 Codex**，包括系統匣常駐程式、CLI，以及其他會寫入該對話的程序。

Windows：

```powershell
python codex_sync.py export --thread 'THREAD_ID' --project 'PROJECT_PATH' --out transfer-01.snapshot.json --closed
```

Linux：

```bash
python3 codex_sync.py export --thread 'THREAD_ID' --project 'PROJECT_PATH' --out transfer-01.snapshot.json --closed
```

成功後，目前資料夾會出現 `transfer-01.snapshot.json`。這個檔案就是當下的對話副本，以下稱為「快照」。

把它手動複製到接手電腦的 `codex-sync` 資料夾，例如使用隨身碟或私人的檔案傳輸方式。不需要搬整個 `.codex` 資料夾。

`--closed` 表示你已確認關閉 Codex，**不會替你關閉程式**。工具無法可靠判斷所有寫入中的程序，所以這一步需要自己完成。

## 4. 在接手電腦預覽、匯入

先確認接手電腦的專案資料夾已存在、程式碼已同步，並完整退出這台電腦上的 Codex。

### 先看預覽，不會修改資料

Windows：

```powershell
python codex_sync.py import transfer-01.snapshot.json --project 'PROJECT_PATH'
```

Linux：

```bash
python3 codex_sync.py import transfer-01.snapshot.json --project 'PROJECT_PATH'
```

確認輸出的 `thread_id` 是要搬的對話，`target_project` 是這台電腦的專案路徑。接著看 `action`：

| `action` | 意思 | 接下來怎麼做 |
| --- | --- | --- |
| `create` | 這台還沒有該對話 | 可以匯入 |
| `fast_forward` | 快照包含本機全部紀錄，還有後續內容 | 可以匯入；會先備份本機原檔 |
| `unchanged` | 內容相同 | 不需要重複匯入 |
| `stale` | 本機紀錄比快照更新 | 保留本機紀錄，不用匯入舊檔 |
| `conflict` | 兩邊各自新增了不同內容 | 先停下來；本版不會自動合併，也不會覆蓋原紀錄 |

### 確認後，才正式匯入

把剛才輸出的 `plan_sha256` 複製到下方的 `PLAN_SHA`：

Windows：

```powershell
python codex_sync.py import transfer-01.snapshot.json --project 'PROJECT_PATH' --apply --closed --expect 'PLAN_SHA'
```

Linux：

```bash
python3 codex_sync.py import transfer-01.snapshot.json --project 'PROJECT_PATH' --apply --closed --expect 'PLAN_SHA'
```

這串檢查值確保你匯入的是剛才看過的內容。若預覽後檔案或本機對話改變，工具會要求重新預覽。

### 讓 Codex 載入並檢查對話

保持 Codex 桌面版關閉，再執行：

Windows：

```powershell
python codex_sync.py verify --thread 'THREAD_ID' --project 'PROJECT_PATH' --closed
```

Linux：

```bash
python3 codex_sync.py verify --thread 'THREAD_ID' --project 'PROJECT_PATH' --closed
```

`verify` 會啟動 Codex 的背景服務，確認能載入對話、列出紀錄及讀取訊息。它會先備份對話檔，並可能更新 Codex 的索引及設定紀錄；也可能初始化本機設定的 MCP 工具。**這不是純讀取檢查，但不會請模型產生新回答。**

成功時會顯示 `app_server_resume: true` 和 `app_server_list: true`。`desktop_verified: false` 是正常的，因為桌面版續聊需要下一步確認。

## 5. 開啟桌面版，確認真的能接著聊

在接手電腦重新開啟 Codex，進入這台電腦的專案並找到剛匯入的對話：

- [ ] 看得到原本的對話內容。
- [ ] 問「之前的功能代號是什麼？」能答出 `orchid-47`。
- [ ] 請它確認目前工作目錄，結果是接手電腦的專案路徑。
- [ ] 請它在測試專案新增一個小檔案，檔案確實出現在正確位置。
- [ ] 完整退出並重開桌面版後，仍找得到這條對話並能繼續使用。

若 `verify` 成功，但桌面版找不到對話，**這次桌面版測試仍未通過**。先確認開啟的是正確本機專案，保留錯誤訊息與兩台版本資料；不要直接覆蓋 Codex 的整份資料庫。

## 6. 要換回原本的電腦，就交換角色再做一次

例如 A → B 已完成，現在要從 B 回 A：

1. B 完成回合、退出 Codex，依步驟 3 匯出，這次檔名改成 `transfer-02.snapshot.json`。
2. 把新快照傳回 A，程式碼另外用 Git 同步回 A。
3. A 退出 Codex，依步驟 4 預覽、匯入、檢查；指令中的檔名也改成 `transfer-02.snapshot.json`。
4. A 開啟桌面版，依步驟 5 確認 B 新增的內容仍在，且能在 A 繼續開發。

**每次都填當前電腦的專案路徑，對話 ID 則保持相同。**

| 你的組合 | 去程 | 回程 |
| --- | --- | --- |
| 兩台 Windows | A 用 Windows 匯出指令；B 用 Windows 匯入指令 | B 用 Windows 匯出指令；A 用 Windows 匯入指令 |
| Windows + Linux | A 用 Windows 匯出指令；B 用 Linux 匯入指令 | B 用 Linux 匯出指令；A 用 Windows 匯入指令 |

第一輪完成 A → B → A，且兩台都通過桌面版檢查，才算你的這組環境通過 PoC。

## 常見問題

### 需要先安裝插件或申請上架嗎？

不用。目前直接執行 `codex_sync.py`。這一版尚未提供插件安裝入口，先驗證對話交接可行。

### `doctor` 找不到 Codex，怎麼辦？

確認該台已安裝 Codex CLI，且終端機能執行 `codex --version`。也可以在 `doctor` 和 `verify` 加上 `--codex 'Codex執行檔完整路徑'`。Linux 端應使用 Linux 的 Codex 執行檔。

### 列表是空的，或找不到我要的對話？

先看 `doctor` 的 `home` 是否為桌面版實際使用的對話資料夾。預設讀取環境變數 `CODEX_HOME`；未設定時讀取使用者家目錄下的 `.codex`。需要指定其他位置時，在 `list`、`export`、`import`、`verify` 等命令加上 `--home 'Codex資料夾完整路徑'`，後續操作保持一致。

Windows 的 Codex 資料夾與 WSL 裡的 Codex 資料夾是不同的環境，不要混用。已封存的對話請先在 Codex 取消封存；第一輪請選沒有 fork 或子代理的普通對話。

### 出現錯誤時，該做什麼？

| 錯誤訊息包含 | 處理方式 |
| --- | --- |
| `Snapshot output already exists` | 換一個新的匯出檔名，例如 `transfer-02.snapshot.json` |
| `unfinished turn` | 回 Codex 完成或停止該回合，再退出 Codex 重試 |
| `Preview changed` | 重新預覽，使用這次新的 `plan_sha256` |
| `checksum mismatch` | 快照檔可能損毀，從來源電腦重新匯出或重新傳輸 |
| `Divergent histories` | 兩邊內容已分岔；保留本機資料與快照，這版無法自動合併 |
| `Another sync operation or stale lock exists` | 確認沒有同步工作正在執行；若是意外中止留下的鎖，關閉相關程序後再移除 `.codex-sync-poc.lock` |

### 原本的對話有備份嗎？可以一鍵復原嗎？

更新既有對話前會先備份，輸出的 `backup` 會列出完整位置，位於 Codex 資料夾內的 `codex-sync-backups`。新建對話時沒有舊檔可備份。

目前沒有一鍵復原。`verify` 失敗時會留下匯入檔與備份，不會自動還原已更新的索引。需要復原時，先退出 Codex 並保留現況副本，再還原指定對話檔、重新驗證；不要直接搬整份資料庫或用舊快照強制覆蓋。

## 目前測到哪裡？

| 測試 | 結果 |
| --- | --- |
| Windows 上的匯出、匯入與保護機制 | 通過 |
| Windows 上，兩個隔離資料目錄的 Codex 背景服務往返 | 通過；包含重開及讀回訊息 |
| Ubuntu WSL 上的匯出、匯入與保護機制 | 通過 |
| Windows → Ubuntu WSL → Windows 檔案往返 | 通過；使用合成對話 |
| Linux 的 Codex 背景服務續接 | 尚未測試，測試環境未安裝 Linux Codex |
| Windows ↔ Windows 兩台實機桌面版續聊 | 待驗證 |
| Windows ↔ Linux 兩台實機桌面版續聊 | 待驗證 |

詳細版本與執行結果請看 [PoC 驗證紀錄](docs/POC-RESULTS.md)。背景服務測試通過，不等於兩台桌面版已通過。

## 給開發者：限制與測試

目前只搬單條對話，不提供自動同步、加密、分岔合併、附件搬運、專案授權管理，或記憶／排程／goal 等獨立資料的同步。選定專案只限制讀取哪條對話，不會清除該對話中曾出現的其他專案資訊或秘密。快照的 SHA-256 用來檢查損毀，不是來源認證。

實作保留完整 rollout JSONL，映射 `session_meta` 與 `turn_context` 的工作路徑，以共同歷史前綴決定是否可快轉。訊息及工具輸出中的舊路徑保留原樣。索引交由 Codex App Server 重建；使用的 `thread/resume.path` 是實驗性介面，版本更新後須重新驗證。原理與實驗發現另見 [驗證紀錄](docs/POC-RESULTS.md)。

執行基本測試：

```powershell
python -m unittest discover -s tests -v
```

Linux 將 `python` 換成 `python3`。需要加入 App Server 整合測試時，先確認本機的 `codex` 可執行，再使用：

Windows：

```powershell
$env:CODEX_SYNC_INTEGRATION='1'
python -m unittest discover -s tests -v
Remove-Item Env:CODEX_SYNC_INTEGRATION
```

Linux：

```bash
CODEX_SYNC_INTEGRATION=1 python3 -m unittest discover -s tests -v
```

整合測試使用臨時資料夾與合成對話，不複製真實帳號設定，也不啟動模型回合。GitHub Actions 已配置 Windows / Ubuntu 的測試矩陣，尚未在 GitHub 執行；工作流以本目錄作為 repository 根目錄。

參考文件：[Codex App Server](https://learn.chatgpt.com/docs/app-server)、[Linux 桌面版](https://learn.chatgpt.com/docs/linux/linux-app)、[插件打包與本機安裝](https://developers.openai.com/plugins/build/plugins)。
