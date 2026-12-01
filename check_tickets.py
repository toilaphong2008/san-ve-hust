import os
import time
import json
import requests
from playwright.sync_api import sync_playwright

TARGET_URL = "https://ctsv.hust.edu.vn/dat-ve"
TELEGRAM_TOKEN = os.environ["TELEGRAM_TOKEN"]
CHAT_ID = os.environ["CHAT_ID"]
DATA_FILE = "hust_seen_tickets.json"
AUTH_FILE = "auth.json"

if "HUST_AUTH_JSON" in os.environ and os.environ["HUST_AUTH_JSON"].strip():
    with open(AUTH_FILE, "w", encoding="utf-8") as f:
        f.write(os.environ["HUST_AUTH_JSON"])

def send_telegram(message):
    url = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage"
    payload = {
        "chat_id": CHAT_ID,
        "text": message,
        "parse_mode": "HTML",
        "disable_web_page_preview": True
    }
    try:
        requests.post(url, json=payload, timeout=10)
    except Exception as e:
        print(f"[Lỗi Telegram] {e}")

def load_seen():
    if os.path.exists(DATA_FILE):
        with open(DATA_FILE, "r", encoding="utf-8") as f:
            return set(json.load(f))
    return set()

def save_seen(seen_set):
    with open(DATA_FILE, "w", encoding="utf-8") as f:
        json.dump(list(seen_set), f, ensure_ascii=False, indent=2)

def check_hust_tickets(playwright):
    events = []
    browser = playwright.chromium.launch(headless=True)
    context_args = {
        "user_agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    }
    if os.path.exists(AUTH_FILE):
        context_args["storage_state"] = AUTH_FILE

    context = browser.new_context(**context_args)
    page = context.new_page()
    
    try:
        page.goto(TARGET_URL, wait_until="networkidle", timeout=30000)
        page.wait_for_timeout(3000)
        
        page_text = page.locator("body").inner_text()
        if "Cần đăng nhập Office 365" in page_text or "Đăng nhập Office 365" in page_text:
            print("[CẢNH BÁO] Phiên đăng nhập Office 365 đã hết hạn!")
            return "EXPIRED"

        rows = page.locator("table tbody tr").all()
        rows = page.locator("table tbody tr").all()
        print(f"[DEBUG] Số dòng tìm thấy trong bảng: {len(rows)}")
        if len(rows) == 0:
            print(f"[DEBUG] Nội dung trang web: {page_text[:300]}")
        for row in rows:
            cols = [c.inner_text().strip() for c in row.locator("td").all()]
            
            # Bỏ qua các dòng tiêu đề nhóm (chỉ có 1-2 cột) hoặc dòng thông báo trống
            if len(cols) < 3:
                continue
            
            # Làm sạch tên sự kiện (bỏ số thứ tự 01, 02 và các nhãn trạng thái ở dòng dưới)
            raw_name_lines = [line.strip() for line in cols[0].split("\n") if line.strip()]
            if len(raw_name_lines) >= 2 and raw_name_lines[0].isdigit():
                event_name = raw_name_lines[1]
            else:
                event_name = raw_name_lines[0] if raw_name_lines else "Sự kiện mới"

            time_place = cols[1].replace("\n", " | ")
            slots = cols[2].replace("\n", " - ")
            
            events.append({
                "id": f"{event_name}|{time_place}",
                "name": event_name,
                "time_place": time_place,
                "slots": slots
            })
    except Exception as e:
        print(f"[Lỗi tải trang] {e}")
    finally:
        browser.close()
    return events

if __name__ == "__main__":
    start_time = time.time()
    seen_events = load_seen()
    has_new = False
    notified_expired = False

    with sync_playwright() as playwright:
        while time.time() - start_time < 270:
            result = check_hust_tickets(playwright)

            if result == "EXPIRED":
                if not notified_expired:
                    send_telegram("⚠️ <b>Phiên đăng nhập Office 365 trên Bot săn vé đã hết hạn!</b>\nHãy chạy lại file <code>save_login.py</code> trên máy tính và cập nhật lại <code>HUST_AUTH_JSON</code> trên GitHub Secrets.")
                    notified_expired = True
                break

            for ev in result:
                if ev["id"] not in seen_events:
                    msg = (
                        f"🚨 <b>CỔNG ĐẶT VÉ HUST CÓ SỰ KIỆN MỚI!</b>\n\n"
                        f"🎫 <b>Sự kiện:</b> {ev['name']}\n"
                        f"📍 <b>Thời gian & Địa điểm:</b> {ev['time_place']}\n"
                        f"💺 <b>Số chỗ:</b> {ev['slots']}\n\n"
                        f"👉 <a href='{TARGET_URL}'>Vào đặt vé ngay bằng Office 365</a>"
                    )
                    send_telegram(msg)
                    seen_events.add(ev["id"])
                    has_new = True

            if time.time() - start_time < 240:
                time.sleep(30)
            else:
                break

    if has_new or not os.path.exists(DATA_FILE):
        save_seen(seen_events)
