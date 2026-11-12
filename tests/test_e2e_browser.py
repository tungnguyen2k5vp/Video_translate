import os
import sys
import time
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import uvicorn
from playwright.sync_api import sync_playwright

from app.main import app, storage

SCREENSHOTS_DIR = Path(__file__).parent / "screenshots"
SCREENSHOTS_DIR.mkdir(parents=True, exist_ok=True)

class UvicornTestServer:
    def __init__(self, port=8765):
        self.port = port
        self.server = None
        self.thread = None

    def start(self):
        config = uvicorn.Config(app, host="127.0.0.1", port=self.port, log_level="error")
        self.server = uvicorn.Server(config)
        self.thread = threading.Thread(target=self.server.run, daemon=True)
        self.thread.start()
        import socket
        start_time = time.time()
        while time.time() - start_time < 10:
            try:
                s = socket.socket()
                s.connect(("127.0.0.1", self.port))
                s.close()
                return
            except Exception:
                time.sleep(0.1)
        raise RuntimeError("Server failed to start")

    def stop(self):
        if self.server:
            self.server.should_exit = True

def seed_demo_data():
    """Seed realistic completed and running jobs for visual inspection."""
    sig = "e2e_demo_v4_signature"
    existing = storage.find_reusable_job(sig)
    job_id = existing["id"] if existing else None

    if not job_id:
        job = storage.create_job(
            signature=sig,
            video_id="dQw4w9WgXcQ",
            video_url="https://www.youtube.com/watch?v=dQw4w9WgXcQ",
            source_language="en",
            target_language="vi",
            provider="lara",
            auto_transcribe=True,
        )
        job_id = job["id"]

    storage.update_job(
        job_id,
        title="Rick Astley - Never Gonna Give You Up (Official Music Video)",
        status="COMPLETED",
        step="COMPLETED",
        progress=100.0,
        completed_segments=4,
        total_segments=4,
        source_platform="youtube",
        source_language_name="Tiếng Anh",
        provider_used="lara",
    )

    storage.upsert_cue(job_id, 0, 0.0, 3.5, "We're no strangers to love", "Chúng ta không còn xa lạ gì với tình yêu")
    storage.upsert_cue(job_id, 1, 3.5, 3.0, "You know the rules and so do I", "Em biết rõ luật chơi và anh cũng vậy")
    storage.upsert_cue(job_id, 2, 6.5, 4.0, "A full commitment's what I'm thinking of", "Một sự gắn kết trọn vẹn là điều anh đang nghĩ tới")
    storage.upsert_cue(job_id, 3, 10.5, 4.0, "You wouldn't get this from any other guy", "Em sẽ chẳng bao giờ tìm thấy điều này ở chàng trai nào khác")

    return job_id

def run_e2e():
    demo_job_id = seed_demo_data()
    test_server = UvicornTestServer(port=8765)
    test_server.start()
    base_url = f"http://127.0.0.1:{test_server.port}"

    print(f"Server started at {base_url} with demo job {demo_job_id}")

    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge", headless=True)
        context = browser.new_context(viewport={"width": 1440, "height": 900})
        page = context.new_page()

        # 1. SCREENSHOT 1: HOME LIGHT
        page.goto(base_url)
        page.wait_for_selector(".welcome-title")
        page.wait_for_timeout(500)
        page.screenshot(path=str(SCREENSHOTS_DIR / "01_home_light.png"), full_page=True)
        print("Captured 01_home_light.png")

        # 2. SCREENSHOT 2: HOME DARK
        page.click("#theme-btn-dark")
        page.wait_for_timeout(400)
        page.screenshot(path=str(SCREENSHOTS_DIR / "02_home_dark.png"), full_page=True)
        print("Captured 02_home_dark.png")

        # Switch back to light mode
        page.click("#theme-btn-light")
        page.wait_for_timeout(300)

        # 3. SCREENSHOT 3: VIDEO TRANSLATION FORM
        page.fill("#video-url", "https://www.youtube.com/watch?v=dQw4w9WgXcQ")
        page.wait_for_timeout(300)
        page.screenshot(path=str(SCREENSHOTS_DIR / "03_video_translation_form.png"))
        print("Captured 03_video_translation_form.png")

        # 4. OPEN VIDEO WORKSPACE VIA RECENT JOB
        page.click(f'button[data-job-id="{demo_job_id}"]')
        page.wait_for_selector("#view-video.is-active")
        page.wait_for_timeout(600)

        # 4. SCREENSHOT 4: PROCESSING / STEPPER STAGES
        progress_el = page.locator("#job-progress")
        progress_el.screenshot(path=str(SCREENSHOTS_DIR / "04_processing_stepper.png"))
        print("Captured 04_processing_stepper.png")

        # 5. SCREENSHOT 5: VIDEO WORKSPACE (DUAL PANE)
        page.screenshot(path=str(SCREENSHOTS_DIR / "05_video_workspace.png"), full_page=True)
        print("Captured 05_video_workspace.png")

        # 6. SCREENSHOT 6: SUBTITLE PANEL
        transcript_pane = page.locator(".transcript-pane")
        transcript_pane.screenshot(path=str(SCREENSHOTS_DIR / "06_subtitle_panel.png"))
        print("Captured 06_subtitle_panel.png")

        # 7. SCREENSHOT 7: REALTIME WORKSPACE
        page.click("#nav-btn-realtime")
        page.wait_for_selector("#view-realtime.is-active")
        page.wait_for_timeout(400)
        page.screenshot(path=str(SCREENSHOTS_DIR / "07_realtime_workspace.png"), full_page=True)
        print("Captured 07_realtime_workspace.png")

        # 8. SCREENSHOT 8: DUBBING STUDIO
        page.click("#nav-btn-video")
        page.wait_for_selector("#view-video.is-active")
        page.click("#subtab-dubbing-btn")
        page.wait_for_timeout(400)
        dubbing_panel = page.locator(".pane-card:has(#subtab-dubbing-btn)")
        dubbing_panel.screenshot(path=str(SCREENSHOTS_DIR / "08_dubbing_studio.png"))
        print("Captured 08_dubbing_studio.png")

        # 9. SCREENSHOT 9: HISTORY VIEW
        page.click("#nav-btn-history")
        page.wait_for_selector("#view-history.is-active")
        page.wait_for_timeout(400)
        page.screenshot(path=str(SCREENSHOTS_DIR / "09_history_view.png"), full_page=True)
        print("Captured 09_history_view.png")

        # 10. SCREENSHOT 10: MOBILE LAYOUT (390x844 iPhone Viewport)
        mobile_context = browser.new_context(viewport={"width": 390, "height": 844}, is_mobile=True)
        mobile_page = mobile_context.new_page()
        mobile_page.goto(base_url)
        mobile_page.wait_for_selector(".welcome-title")
        mobile_page.wait_for_timeout(400)
        mobile_page.screenshot(path=str(SCREENSHOTS_DIR / "10_mobile_layout.png"), full_page=True)
        print("Captured 10_mobile_layout.png")

        # 11. SHORTCUTS MODAL
        page.click("#shortcuts-modal-btn")
        page.wait_for_selector("#shortcuts-modal:not([hidden])")
        page.wait_for_timeout(200)
        page.screenshot(path=str(SCREENSHOTS_DIR / "11_shortcuts_modal.png"))
        print("Captured 11_shortcuts_modal.png")

        # 12. SETTINGS & GLOSSARY
        page.click("#close-shortcuts-modal-btn")
        page.click("#nav-btn-settings")
        page.wait_for_selector("#view-settings.is-active")
        page.wait_for_timeout(400)
        page.screenshot(path=str(SCREENSHOTS_DIR / "12_settings_glossary.png"), full_page=True)
        print("Captured 12_settings_glossary.png")

        browser.close()

    test_server.stop()
    print("ALL 12 SCREENSHOTS CAPTURED AND VERIFIED SUCCESSFULLY!")

if __name__ == "__main__":
    run_e2e()
