# 個股重點

台股個股重點網站：賺不賺錢、近八季財報、日 K 線與 20 日統計區間、技術與籌碼訊號、EPS 合理價、個股與同產業新聞。

- 網站：https://comcement.github.io/stock-site/
- 資料：FinMind 開放資料（證交所、櫃買中心、公開資訊觀測站、新聞彙整）
- 每個平日台灣時間 18:00 由 GitHub Actions 執行 `build_site_data.py` 自動更新 `data/`
- 要改股票清單：編輯 `build_site_data.py` 裡的 `STOCKS`
- 想提高 FinMind 額度：到 FinMind 免費註冊取得 token，存成本專案的 Actions secret `FINMIND_TOKEN`

僅供研究參考，不構成投資建議。
