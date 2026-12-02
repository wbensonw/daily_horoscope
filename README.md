# 星語：星曆與千問運勢

這個腳本會算出指定日期中午的太陽星座、月亮星座與月相。`--dry-run` 只填範例句子。不加 `--dry-run` 時，用千問 `qwen4-max` 的 Reasoning mode 撰寫文字。分數、幸運色與星曆仍由程式決定。

金鑰放在執行目錄的 `.env`，變數名稱是 `DASHSCOPE_API_KEY`。可複製 `jetson/.env.example`。不要把 `.env` 提交到 Git，終端機也不會印出金鑰。

時區預設是 `Asia/Hong_Kong`，計算該日中午 12:00。若要改時區，先設定環境變數 `HOROSCOPE_TZ`。

## 在 Windows 測試

到專案根目錄（有 `jetson` 與 `data` 的那一層），用 Python 3.10 或以上執行：

```powershell
py -3 -m pip install -r jetson/requirements.txt
py -3 jetson/generate_astrology.py --dry-run --date 2026-12-02
```

第一次執行會下載 Skyfield 星曆檔 `de421.bsp`，需要網路。Windows 上的檔案會放在 `jetson/skyfield-data/`。

## 在 Jetson Nano 執行

執行目錄是 `/home/wbensonw/WORK/daily_horoscope`。腳本與資料都放在這一層，不要再往上一層找：

```text
/home/wbensonw/WORK/daily_horoscope/generate_astrology.py
/home/wbensonw/WORK/daily_horoscope/requirements.txt
/home/wbensonw/WORK/daily_horoscope/data/schema/daily_horoscope.schema.json
```

```bash
cd /home/wbensonw/WORK/daily_horoscope
python3 -m pip install -r requirements.txt
python3 generate_astrology.py --dry-run --date 2026-12-02
```

成功後會寫出：

- `/home/wbensonw/WORK/daily_horoscope/data/daily_horoscope.json`
- `/home/wbensonw/WORK/daily_horoscope/assets/sample/daily_horoscope.json`

星曆檔放在這個目錄的 `skyfield-data/`。同一目錄要有 `.env`。手動確認千問生成成功之前，cron 維持 `--dry-run`：

```bash
30 5 * * * cd /home/wbensonw/WORK/daily_horoscope && /usr/bin/python3 generate_astrology.py --dry-run >> /home/wbensonw/WORK/daily_horoscope/horoscope.log 2>&1
```

手動成功之後，再拿掉 `--dry-run`，每天才會呼叫千問：

```bash
30 5 * * * cd /home/wbensonw/WORK/daily_horoscope && /usr/bin/python3 generate_astrology.py >> /home/wbensonw/WORK/daily_horoscope/horoscope.log 2>&1
```

成功時，終端機會印出：

- 太陽星座
- 月亮星座
- 月相
- `schema 驗證成功`

並產生兩份內容相同的檔案：

- `data/daily_horoscope.json`
- `assets/sample/daily_horoscope.json`

兩份都應有 `aries` 到 `pisces` 共 12 個星座。驗證失敗時不會寫出檔案。

省略 `--date` 時，使用所選時區的今天。省略 `--dry-run` 且 `.env` 有金鑰時，會呼叫 `qwen4-max`。Windows 的指令是：

```powershell
py -3 jetson/generate_astrology.py --date 2026-12-02
```

Jetson 的指令是：

```bash
cd /home/wbensonw/WORK/daily_horoscope
python3 generate_astrology.py --date 2026-12-02
```
