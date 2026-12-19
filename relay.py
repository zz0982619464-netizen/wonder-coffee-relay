#!/usr/bin/env python3
"""WONDER COFFEE 線上點餐中繼站（僅使用 Python 標準函式庫，可部署到 Render）。

環境變數：
  PORT      監聽埠（Render 會自動指定）
  SHOP_KEY  店家金鑰（App 與這裡要一致）

POS App 會：
  POST /api/menu    推送菜單
  GET  /api/orders  拉取新訂單
  POST /api/ack     完成後清除訂單
客人掃 QR 開啟 /s/<SHOP_KEY> 點餐，送出 POST /api/order。
"""
import json
import os
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

PORT = int(os.environ.get("PORT", "8090"))
SHOP_KEY = os.environ.get("SHOP_KEY", "")
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
STATE_FILE = os.path.join(tempfile.gettempdir(), "wonder_relay_state.json")

lock = threading.Lock()
menu = {"categories": [], "items": []}
orders = []
# 跨裝置同步：sync["tables"][tableName][uuid] = {"seq": n, "data": row}
sync = {"seq": 0, "tables": {}}


def load_state():
    global menu, orders, sync
    try:
        with open(STATE_FILE, encoding="utf-8") as f:
            data = json.load(f)
        menu = data.get("menu") or menu
        orders = data.get("orders") or []
        sync = data.get("sync") or sync
    except Exception:
        pass


def save_state():
    try:
        with open(STATE_FILE, "w", encoding="utf-8") as f:
            json.dump({"menu": menu, "orders": orders, "sync": sync}, f, ensure_ascii=False)
    except Exception:
        pass


def normalize_pickup(body):
    try:
        minutes = max(0, min(240, int(body.get("pickupMinutes") or 0)))
    except Exception:
        minutes = 0
    return int(time.time() * 1000) + minutes * 60000 if minutes > 0 else None


def prune():
    global orders
    cutoff = time.time() * 1000 - 24 * 3600 * 1000
    orders = [o for o in orders if o["createdAt"] >= cutoff]


def resolve_lines(raw_lines):
    """依 POS 推送的菜單驗證品項並計算價格（不信任前端價格）。"""
    with lock:
        items = {i["id"]: i for i in menu["items"]}
    out = []
    for o in raw_lines[:50]:
        try:
            item = items.get(int(o.get("itemId")))
            if not item:
                continue
            qty = max(1, min(20, int(o.get("qty", 1))))
            temp = o.get("temp") if o.get("temp") in ("熱", "冰") else None
            sweet = o.get("sweet") if o.get("sweet") in ("正常", "半糖", "無糖") else None
            po = o.get("po")
            price = None
            if po is not None and int(po) in (item.get("priceOptions") or []):
                price = int(po)
            elif temp == "熱":
                price = item.get("priceHot")
                if price is None:
                    price = item.get("priceSingle")
            elif temp == "冰":
                price = item.get("priceIced")
                if price is None:
                    price = item.get("priceSingle")
            else:
                price = item.get("priceSingle")
            if price is None:
                continue
            opts = " / ".join([x for x in (temp, sweet) if x])
            out.append({
                "itemId": item["id"],
                "itemName": item["name"],
                "options": opts,
                "unitPrice": int(price),
                "qty": qty,
            })
        except Exception:
            continue
    return out


class QuietServer(ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request, client_address):
        import sys
        exc = sys.exc_info()[1]
        if isinstance(exc, (ConnectionResetError, BrokenPipeError)):
            return
        super().handle_error(request, client_address)


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        pass

    def _send(self, code, body, ctype="application/json; charset=utf-8"):
        data = body.encode("utf-8") if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _json(self, obj, code=200):
        self._send(code, json.dumps(obj, ensure_ascii=False))

    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path
        qs = parse_qs(parsed.query)
        if path == "/api/ping":
            return self._json({"ok": True})
        if path == "/api/orders":
            if SHOP_KEY and qs.get("key", [""])[0] != SHOP_KEY:
                return self._json({"ok": False, "error": "bad key"}, 403)
            with lock:
                prune()
                return self._json({"ok": True, "orders": orders})
        if path == "/api/order-status":
            if SHOP_KEY and qs.get("key", [""])[0] != SHOP_KEY:
                return self._json({"ok": False, "error": "bad key"}, 403)
            try:
                oid = int(qs.get("id", ["0"])[0] or 0)
            except Exception:
                oid = 0
            with lock:
                exists = any(o["id"] == oid for o in orders)
            return self._json({"ok": True, "open": exists})
        if path == "/api/sync/pull":
            if SHOP_KEY and qs.get("key", [""])[0] != SHOP_KEY:
                return self._json({"ok": False, "error": "bad key"}, 403)
            try:
                since = int(qs.get("since", ["0"])[0] or 0)
            except Exception:
                since = 0
            with lock:
                out = {}
                for name, bucket in sync["tables"].items():
                    rows = [v["data"] for v in bucket.values() if v["seq"] > since]
                    if rows:
                        out[name] = rows
                return self._json({"ok": True, "seq": sync["seq"], "tables": out})
        if path == "/api/menu":
            with lock:
                return self._json({"ok": True, "menu": menu})
        if path.startswith("/s/"):
            with lock:
                m = json.dumps(menu, ensure_ascii=False)
            with open(os.path.join(BASE_DIR, "menu.html"), encoding="utf-8") as f:
                html = f.read().replace("__MENU_JSON__", m).replace("__SHOP_KEY__", path.rsplit("/", 1)[-1])
            return self._send(200, html, "text/html; charset=utf-8")
        return self._json({"ok": False, "error": "not found"}, 404)

    def do_POST(self):
        global menu, orders
        path = urlparse(self.path).path
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b""
        try:
            body = json.loads(raw.decode("utf-8")) if raw else {}
        except Exception:
            return self._json({"ok": False, "error": "invalid json"}, 400)
        if SHOP_KEY and body.get("key") != SHOP_KEY:
            return self._json({"ok": False, "error": "bad key"}, 403)
        if path == "/api/menu":
            with lock:
                menu = {"categories": body.get("categories") or [], "items": body.get("items") or []}
                save_state()
            return self._json({"ok": True})
        if path == "/api/order":
            lines = resolve_lines(body.get("lines") or [])
            if not lines:
                return self._json({"ok": False, "error": "沒有有效品項（菜單可能尚未同步）"}, 400)
            dining = body.get("diningType") if body.get("diningType") in ("內用", "外帶") else "內用"
            label = str(body.get("customerLabel") or "")[:30]
            phone = str(body.get("phone") or "")[:20] if dining == "外帶" else ""
            note = str(body.get("pickupNote") or "")[:50] if dining == "外帶" else ""
            pickup = normalize_pickup(body) if dining == "外帶" else None
            with lock:
                prune()
                now = int(time.time() * 1000)
                # 用時間戳當編號：服務重啟後也不會與舊訂單重複
                o = {"id": now, "createdAt": now, "pickupAt": pickup, "diningType": dining,
                     "customerLabel": label, "phone": phone, "pickupNote": note, "lines": lines}
                orders.append(o)
                save_state()
            return self._json({"ok": True, "orderId": o["id"]})
        if path == "/api/sync/push":
            tables = body.get("tables") or {}
            with lock:
                for name, rows in tables.items():
                    bucket = sync["tables"].setdefault(str(name), {})
                    for row in (rows or [])[:20000]:
                        uid = str(row.get("uuid") or "")
                        if not uid:
                            continue
                        cur = bucket.get(uid)
                        new_ts = int(row.get("updatedAt") or 0)
                        old_ts = int((cur or {}).get("data", {}).get("updatedAt") or 0)
                        if cur is None or new_ts > old_ts:
                            sync["seq"] += 1
                            bucket[uid] = {"seq": sync["seq"], "data": row}
                save_state()
            return self._json({"ok": True, "seq": sync["seq"]})
        if path == "/api/ack":
            ids = set(body.get("ids") or [])
            with lock:
                orders = [o for o in orders if o["id"] not in ids]
                save_state()
            return self._json({"ok": True})
        return self._json({"ok": False, "error": "not found"}, 404)


if __name__ == "__main__":
    load_state()
    server = QuietServer(("0.0.0.0", PORT), Handler)
    print(f"WONDER COFFEE relay on :{PORT} (key {'set' if SHOP_KEY else 'open'})", flush=True)
    server.serve_forever()
