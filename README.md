# 截圖工具列（Windows）

> 小小工具，歡迎大家指教，一起改版 🙌
> 有問題、有想法，歡迎開 Issue 或送 Pull Request。

一條放在桌面右下角的小工具列，把「截圖、截字、翻譯、錄影、打字改錯字」收在一起。介面和說明都是台灣繁體中文。

## 功能

| 功能 | 怎麼用 | 說明 |
|---|---|---|
| ✂ 截圖 | `Ctrl+Shift+S` | 框好直接複製到剪貼簿，存到「圖片\截圖」；▾ 選單可選「截圖後編輯」畫箭頭、框線、馬賽克 |
| 🖥 全螢幕截圖 | `Ctrl+Shift+A` | 截滑鼠所在的螢幕 |
| 🔤 截字 | 工具列按鈕 | 框好直接把字複製下來（Windows 內建文字辨識，不連網） |
| 🌐 翻譯／💬 白話／⚡ | 工具列按鈕 | 框好送 AI 翻譯或白話解釋（需要 Anthropic API 金鑰） |
| ⏺ 錄影 | 按鈕／`Ctrl+Shift+R` | 範圍或整個螢幕錄影，連電腦聲音一起錄（需要 ffmpeg）；可選錄完自動加中文字幕 |
| ✍ 打字改錯字 | 自動 | 複製文字時自動修正常見錯字；可選用本機小模型，打字時看前後文改錯字 |
| 原地潤稿 | `Ctrl+Alt+R／E／F` | 在輸入框直接潤稿、改錯字、改寫正式（需要 API 金鑰） |

## 安裝

1. 安裝 [Python 3.14](https://www.python.org/downloads/)，安裝時勾選「Add python.exe to PATH」。
2. 下載這個專案（綠色的 Code → Download ZIP，或 `git clone`），放在固定的位置，例如桌面。
3. 雙擊 `安裝.bat`：會把套件裝進 `lib\`、設定開機自動啟動、開啟工具列。
4. 要錄影的話：到 [gyan.dev](https://www.gyan.dev/ffmpeg/builds/) 下載 ffmpeg，把 `ffmpeg.exe` 放進 `bin\` 資料夾。
5. 要用 AI 功能的話：在工具資料夾建一個 `.env` 檔，寫一行
   ```
   ANTHROPIC_API_KEY=你的金鑰
   ```
   `.env` 不會進版本紀錄，也不會被上傳。

截圖、截字、錄影都不需要金鑰，也不連網。

## 本機設定（選用）

只有你這台電腦才有的路徑，寫在工具資料夾的 `本機設定.json`（不進版本紀錄），沒寫的用預設值：

```json
{
  "金鑰檔": "D:\\我的金鑰\\.env",
  "打字模型程式": "D:\\llama\\llama-server.exe",
  "打字模型檔": "D:\\模型\\qwen2.5-1.5b-instruct-q4_k_m.gguf",
  "字幕Python": "D:\\whisper\\.venv\\Scripts\\python.exe",
  "字幕模型資料夾": "D:\\whisper\\模型快取"
}
```

全部項目和預設值寫在 [`本機設定.py`](本機設定.py) 最上面。本機模型、字幕環境沒設定時，那個功能就先不開，其他照常能用。

## 開發

```bash
python -m pip install -r requirements-dev.txt
git config core.hooksPath .githooks
python -m pytest tests -m "not integration and not slow"
python -m pytest tests
ruff check .
```

- 第一個 pytest 是快速測試，約 20 秒；第二個是全部測試。
- **規格即真相**：每個功能要做到什麼，寫在 [`規格.md`](規格.md)。改功能時先改規格，再寫測試，最後改程式。
- `integration` 標籤的測試會碰真的 Windows（剪貼簿、視窗、鍵盤），`slow` 是要等 1 秒以上的。
- 提交前 `.githooks\pre-commit` 會自動跑全部測試和 ruff，沒過就擋下。
- 程式裡不要寫死本機路徑，要放進 `本機設定.json`，測試會擋。

## 備註

- 只支援 Windows（用到 Windows 的剪貼簿、鍵盤攔截、文字辨識）。
- ▾ 選單的「重開 Claude＋Codex」是原作者自己用的功能，沒裝那兩個程式可以忽略。
- 大部分程式碼是和 AI（Claude）一起寫的，每個功能都附自動測試。

## 授權

[MIT](LICENSE)：可以自由使用、修改、分享，保留版權聲明即可。
