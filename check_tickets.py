import os
import re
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

def parse_events_from_text(page_text):
    events = []
    lines = [line.strip() for line in page_text.split("\n") if line.strip()]
    
    # Tìm các dòng có định dạng thời gian sự kiện của HUST (VD: 09:00 03/12/2026 - 11:30)
    time_pattern = re.compile(r"^\d{2}:\d{2}\s+\d{2}/\d{2}/\d{4}")
    
    for i, line in enumerate(lines):
        if time_pattern.match(line):
            time_str = line
            place_str = lines[i + 1] if i + 1 < len(lines) else ""
            slots_str = lines[i + 2] if i + 2 < len(lines) else "Đang mở"
            
            # Truy ngược lên trên 1-3 dòng để lấy tên sự kiện (bỏ qua nhãn trạng thái & số thứ tự)
            event_name = "Sự kiện mới HUST"
            for back in range(1, 5):
                if i - back >= 0:
                    candidate = lines[i - back]
                    if candidate not in ["Đã hết chỗ", "Đã có vé", "Còn chỗ", "Sắp mở"] and not candidate.isdigit():
                        event_name = candidate
                        break
            
            time_place = f"{time_str} ({place_str})" if place_str else time_str
            events.append({
                "id": f"{event_name}|{time_str}",
                "name": event_name,
                "time_place": time_place,
                "slots": slots_str
            })
    return events

def check_hust_tickets(playwright):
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
        
        # Nếu hiện nút Đăng nhập Office 365, thử bấm 1 lần để kích hoạt SSO từ cookie có sẵn
        login_btn = page.locator("button:has-text('Đăng nhập Office 365')")
        if login_btn.is_visible():
            print("[INFO] Đang thử kích hoạt lại phiên SSO Office 365...")
            login_btn.click()
            page.wait_for_timeout(5000)

        page_text = page.locator("body").inner_text()
        
        # Kiểm tra xem đã vào được trang bên trong chưa
        if "Cần đăng nhập Office 365" in page_text or "Đăng nhập tài khoản" in page_text:
            print("[CẢNH BÁO] Phiên đăng nhập Office 365 đã hết hạn hoặc chưa lưu đủ token!")
            return "EXPIRED"

        page_text = page.locator("body").inner_text()
        print(f"[DEBUG TEXT] {page_text[:250].replace(chr(10), ' | ')}")
        events = parse_events_from_text(page_text)
        print(f"[DEBUG] Đã bóc tách được {len(events)} sự kiện.")
        return events

    except Exception as e:
        print(f"[Lỗi tải trang] {e}")
        return []
    finally:
        browser.close()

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
                    send_telegram("⚠️ <b>Phiên đăng nhập Office 365 trên Bot săn vé đã hết hạn!</b>\nHãy chạy lại <code>save_login.py</code> (nhớ F5 sau khi login) và cập nhật lại <code>HUST_AUTH_JSON</code>.")
                    notified_expired = True
                break

            for ev in result:
                if ev["id"] not in seen_events:
                    msg = (
                        f"🚨 <b>CỔNG ĐẶT VÉ HUST CÓ SỰ KIỆN MỚI!</b>\n\n"
                        f"🎫 <b>Sự kiện:</b> {ev['name']}\n"
                        f"📍 <b>Thời gian & Địa điểm:</b> {ev['time_place']}\n"
                        f"💺 <b>Trạng thái chỗ:</b> {ev['slots']}\n\n"
                        f"👉 <a href='{TARGET_URL}'>Vào đặt vé ngay</a>"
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
