# WONDER COFFEE 線上點餐中繼站

讓客人在**自己的網路**（4G/5G/任何 Wi-Fi）也能掃 QR Code 點餐，訂單透過這個中繼站送到 POS。

## 本機測試

```bat
cd relay
copy ..\app\src\main\assets\menu.html menu.html
set SHOP_KEY=wonder888
python relay.py
```

App 內「線上」頁籤 → 雲端中繼：網址填 `http://<電腦區網IP>:8090`、金鑰填 `wonder888`，按儲存。

## 部署到 Render

1. 把 `relay/` 資料夾（relay.py + menu.html）放到一個 GitHub 儲存庫
2. Render → New → Web Service → 連接該儲存庫
3. 設定：
   - Language: **Python**
   - Build Command: 留空
   - Start Command: `python relay.py`
   - Environment Variable：`SHOP_KEY` = 你自訂的金鑰（例：`wonder888`）
4. 部署完會得到網址，例如 `https://wonder-coffee-pos.onrender.com`
5. App 內「線上」頁籤 → 雲端中繼：貼上該網址與同一組金鑰 → 儲存
6. 用該頁面產生的 QR Code 給客人掃

> 注意：Render 免費方案閒置一段時間會休眠，第一個請求會慢幾十秒。
> menu.html 有更新時記得重新複製到 relay 資料夾再部署。
