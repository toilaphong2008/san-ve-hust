import os
import re
import time
import json
import requests
from playwright.sync_api import sync_playwright

TARGET_URL = "https://ctsv.hust.edu.vn/dat-ve"
TELEGRAM_TOKEN = os.environ["TELEGRAM_TOKEN"]
CHAT_ID = os.environ["CHAT_ID"]
HUST_EMAIL = os.environ.get("HUST_EMAIL", "").strip()
HUST_PASSWORD = os.environ.get("HUST_PASSWORD", "").strip()
DATA_FILE = "hust_seen_tickets.json"
TEMP_AUTH_FILE = "temp_session.json"


def send_telegram(message):
    url = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage"
    payload = {
        "chat_id": CHAT_ID,
        "text": message,
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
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
    time_pattern = re.compile(r"^\d{2}:\d{2}\s+\d{2}/\d{2}/\d{4}")

    for i, line in enumerate(lines):
        if time_pattern.match(line):
            time_str = line
            place_str = lines[i + 1] if i + 1 < len(lines) else ""
            slots_str = lines[i + 2] if i + 2 < len(lines) else "Đang mở"

            event_name = "Sự kiện mới HUST"
            for back in range(1, 5):
                if i - back >= 0:
                    candidate = lines[i - back]
                    if (
                        candidate not in ["Đã hết chỗ", "Đã có vé", "Còn chỗ", "Sắp mở"]
                        and not candidate.isdigit()
                    ):
                        event_name = candidate
                        break

            time_place = f"{time_str} ({place_str})" if place_str else time_str
            events.append({
                "id": f"{event_name}|{time_str}",
                "name": event_name,
                "time_place": time_place,
                "slots": slots_str,
            })
    return events


def auto_login_adfs(page):
    if not HUST_EMAIL or not HUST_PASSWORD:
        print("[CẢNH BÁO] Thiếu HUST_EMAIL hoặc HUST_PASSWORD trong GitHub Secrets!")
        return False

    try:
        dialog_btn = page.locator(".el-dialog button:has-text('Đăng nhập'), .el-dialog__wrapper button:has-text('Đăng nhập')").first
        header_btn = page.locator("button:has-text('Đăng nhập Office 365'), button:has-text('Đăng nhập')").first

        if dialog_btn.is_visible():
            print("[INFO] Đang bấm nút đăng nhập trong popup...")
            dialog_btn.click()
            page.wait_for_timeout(3000)
        elif header_btn.is_visible():
            print("[INFO] Đang bấm nút đăng nhập trên thanh menu...")
            header_btn.click(force=True)
            page.wait_for_timeout(3000)

        email_input = page.locator("input#userNameInput, input[placeholder*='someone@example.com']").first
        if email_input.is_visible(timeout=5000):
            print("[INFO] Đang tự động điền email và mật khẩu ADFS...")
            email_input.fill(HUST_EMAIL)

            pwd_input = page.locator("input#passwordInput, input[type='password']").first
            if not pwd_input.is_visible():
                next_btn = page.locator("span#nextButton, button:has-text('Tiếp theo'), input[value='Tiếp theo']").first
                next_btn.click()
                pwd_input.wait_for(state="visible", timeout=5000)

            pwd_input.fill(HUST_PASSWORD)

            submit_btn = page.locator("span#submitButton, button:has-text('Sign in'), button:has-text('Đăng nhập'), input[type='submit']").first
            if submit_btn.is_visible():
                submit_btn.click()
            else:
                pwd_input.press("Enter")

            page.wait_for_url("**/dat-ve**", timeout=25000)
            page.wait_for_load_state("networkidle", timeout=15000)
            page.wait_for_timeout(3000)
            print("[INFO] Tự động đăng nhập ADFS thành công!")
            return True
    except Exception as e:
        print(f"[Lỗi tự động đăng nhập ADFS] {e}")
    return False


def check_hust_tickets(playwright):
    browser = playwright.chromium.launch(headless=True)
    context_args = {
        "user_agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    }
    if os.path.exists(TEMP_AUTH_FILE):
        context_args["storage_state"] = TEMP_AUTH_FILE

    context = browser.new_context(**context_args)
    page = context.new_page()

    try:
        page.goto(TARGET_URL, wait_until="networkidle", timeout=30000)
        page.wait_for_timeout(3000)

        page_text = page.locator("body").inner_text()

        if (
            page_text.strip().startswith("Đăng nhập")
            or "Cần đăng nhập Office 365" in page_text
            or "Sign in with your organizational account" in page_text
        ):
            if auto_login_adfs(page):
                context.storage_state(path=TEMP_AUTH_FILE)
                page_text = page.locator("body").inner_text()

        if (
            page_text.strip().startswith("Đăng nhập")
            or "Cần đăng nhập Office 365" in page_text
            or "Sign in with your organizational account" in page_text
        ):
            print("[CẢNH BÁO] Không thể tự động đăng nhập lại!")
            return "EXPIRED"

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
                    send_telegram(
                        "⚠️ <b>Bot săn vé HUST không thể tự đăng nhập lại!</b>\n"
                        "Hãy kiểm tra lại <code>HUST_EMAIL</code> và <code>HUST_PASSWORD</code> trong GitHub Secrets."
                    )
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
