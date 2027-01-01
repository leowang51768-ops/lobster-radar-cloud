# 幽靈 334 / 500 共用分點研究 V2（獨立驗證）
本分支僅驗證歷史資料庫、每日分點資料匯入、缺漏及研究統計；不改主程式、不交易、不啟用舊網頁抓取器。既有資料庫以唯讀開啟。GitHub 目前為公開 repo，禁止發布新取得的原始分點明細、帳密、私人名單或未獲公開授權的結果。報告只保存在私人本機或 runner 暫存，不上傳 artifact、不提交資料庫。

## 第一步：讀取舊資料
```
python -m unittest discover -s branch_research_v2 -p 'test_*.py' -v
python branch_research_v2/research.py analyze --archive branch_tracker/data/branches.sqlite --as-of 2027-01-01 --codes 2330,3014,2383 --output /tmp/branch-research.json
```
可用 --universe 傳入本機監控代號清單 JSON（陣列或 stocks 字典）。來源定義隔離；排名與歷史明細依日期和分點識別合併；若差異超過原有四捨五入容差則標為缺漏。5/10/20/60 日窗口缺漏不補零，未滿窗口明示部分數值。歷史績效僅對按時收到的買超排行榜做下一交易日收盤至後續 5/10/20 交易日收盤的非重疊描述統計，未調整除權息、未扣費用、未做樣本外驗證，不認定可預測、不做買賣訊號。舊資料庫交易日聯集不等同當前官方交易日曆；因此 live_ready 固定 false。

## 第二步：新增來源（授權確認後才使用）
標準 CSV: date,symbol,branch_id,branch_name,buy_lots,sell_lots,net_lots（張）。
```
python branch_research_v2/research.py import --private-db /private/branch-v2.sqlite --csv /private/authorized.csv --source provider_id --authorization-ref permit_reference --as-of 2027-01-01
```
須先確認來源許可及合法儲存範圍，authorization-ref 只是稽核欄位，不代表程式驗證了授權。來源分開、同鍵去重、衝突停止、原始資料不刪除。分析可使用 --import-db；只在舊資料庫已具有官方價格日期時才納入窗口，未有新日期不得假裝即時。

## 第三步：尚未啟用
舊 MoneyDJ collector 原樣保留；目前沒有已核實可免費自動抓取並可公開儲存的來源。待確認後才建立受限速的來源 adapter、當日官方交易日與股價驗證、三檔逐筆核對、完整98檔補抓、日排程 17:30/20:40/21:30/22:00 台灣時間；私人儲存及權限另確認，再接入334/500。先驗證，不在此分支恢復原排程。
