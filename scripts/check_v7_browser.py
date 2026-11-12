"""Run real Edge browser checks against disposable local media and SQLite."""
import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
OUTPUT = Path(os.getenv("BROWSER_CHECK_OUTPUT", str(ROOT / "benchmarks/v7/browser")))
OUTPUT.mkdir(parents=True, exist_ok=True)


def main():
    from playwright.sync_api import sync_playwright
    report = {"checks": [], "page_errors": []}
    with TemporaryDirectory(prefix="vietsub-v7-browser-") as directory:
        os.environ["TOOL_TRANSLATION_DATA_DIR"] = directory
        from app.storage import JobStorage
        from app.media import VideoExporter
        storage = JobStorage(Path(directory) / "vietsub-flow.sqlite3")
        storage.initialize()
        media = Path(directory) / "fixture.mp4"
        subprocess.run([VideoExporter._find_ffmpeg(), "-y", "-loglevel", "error", "-f", "lavfi", "-i", "color=c=black:s=640x360:r=24:d=9", "-f", "lavfi", "-i", "sine=frequency=440:duration=9", "-c:v", "libx264", "-c:a", "aac", "-shortest", str(media)], check=True, timeout=30)
        ids = []
        for number in range(2):
            job = storage.create_job(signature=f"browser-{number}", video_id="fixture", video_url="https://example.com/fixture", source_platform="fixture", source_language="en", target_language="vi", provider="google", auto_transcribe=False)
            for n in range(4):
                storage.upsert_cue(job["id"], n, n * 2, 2, f"Original sentence {n}.", f"Bản dịch {n}.")
            storage.update_job(job["id"], title=f"V7 fixture {number}", status="COMPLETED", step="COMPLETED", source_language="en", source_kind="whisper", total_segments=4, completed_segments=4, preview_status="COMPLETED", preview_path=str(media))
            ids.append(job["id"])
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        log = (OUTPUT / "server.log").open("w", encoding="utf-8")
        server = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(port)], cwd=ROOT, env=os.environ.copy(), stdout=log, stderr=log)
        try:
            for _ in range(100):
                try:
                    with socket.create_connection(("127.0.0.1", port), timeout=.1):
                        break
                except OSError:
                    time.sleep(.1)
            base = f"http://127.0.0.1:{port}"
            with sync_playwright() as p:
                browser = p.chromium.launch(channel="msedge", headless=True)
                context = browser.new_context(viewport={"width": 1440, "height": 1000}, reduced_motion="reduce")
                # Test execution uses no remote media or providers.
                context.route("**/*", lambda route: route.continue_() if route.request.url.startswith(base) else route.abort())
                page = context.new_page()
                page.set_default_timeout(10000)
                page.on("pageerror", lambda error: report["page_errors"].append(str(error)))
                page.goto(base)
                page.wait_for_selector(".welcome-title")
                assert page.request.get(base + "/api/v1/health").ok
                assert page.request.get(base + "/api/docs").ok
                report["checks"].append("home, health and API docs")
                page.click("#theme-btn-dark")
                page.reload()
                assert page.evaluate("document.documentElement.dataset.theme") == "dark"
                page.click("#theme-btn-light")
                report["checks"].append("theme persists across reload")
                page.evaluate("async id => { await selectJob(id); switchView('view-video'); }", ids[0])
                page.wait_for_selector(".cue-row")
                page.wait_for_function("document.querySelector('#html5-player').readyState >= 1")
                assert page.locator(".cue-row").count() == 4
                page.fill("#search-transcript", "sentence 2")
                assert page.locator(".cue-row").count() == 1
                page.fill("#search-transcript", "")
                report["checks"].append("local video workspace and subtitle search")
                first = page.locator('.cue-row[data-cue-index="0"]')
                first.hover()
                first.locator('[title*="Inline Edit"]').click()
                editor = first.locator("textarea")
                editor.fill("Chỉnh sửa đã lưu")
                editor.press("Control+Enter")
                page.wait_for_function("state.undoStack.length === 1")
                assert storage.get_cues(ids[0])[0]["manual_translation"]
                assert storage.get_cues(ids[0])[0]["translated_text"] == "Chỉnh sửa đã lưu"
                # A failed undo must leave both the DB and history untouched.
                pattern = f"**/api/v1/jobs/{ids[0]}/cues/0"
                def fail(route):
                    if route.request.method == "PUT":
                        route.fulfill(status=503, content_type="application/json", body='{"detail":"fixture save failure"}')
                    else:
                        route.continue_()
                page.route(pattern, fail)
                page.click("#btn-undo-edit")
                page.wait_for_function("!editorHistoryBusy")
                assert page.evaluate("state.undoStack.length") == 1
                assert storage.get_cues(ids[0])[0]["translated_text"] == "Chỉnh sửa đã lưu"
                page.unroute(pattern, fail)
                page.click("#btn-undo-edit")
                page.wait_for_function("state.redoStack.length === 1")
                assert storage.get_cues(ids[0])[0]["translated_text"] == "Bản dịch 0."
                page.click("#btn-redo-edit")
                page.wait_for_function("state.undoStack.length === 1")
                assert storage.get_cues(ids[0])[0]["translated_text"] == "Chỉnh sửa đã lưu"
                report["checks"].append("edit/save, persistent undo/redo, failed-save recovery")
                first.hover()
                first.locator('[title*="Inline Edit"]').click()
                first.locator("textarea").fill("Không lưu")
                first.locator("textarea").press("Escape")
                assert storage.get_cues(ids[0])[0]["translated_text"] == "Chỉnh sửa đã lưu"
                block = page.locator('.timeline-cue-block[data-cue-index="2"]')
                block.focus()
                block.press("Enter")
                page.wait_for_function("document.querySelector('#html5-player').currentTime >= 4")
                page.evaluate("document.querySelector('#html5-player').pause()")
                page.evaluate("replayCue(state.cues[1])")
                assert 1.9 <= page.evaluate("document.querySelector('#html5-player').currentTime") < 3
                page.evaluate("document.querySelector('#html5-player').pause()")
                report["checks"].append("cancel edit, keyboard timeline seek and sentence replay")
                for suffix in ("subtitles.srt", "subtitles.vtt"):
                    response = page.request.get(f"{base}/api/v1/jobs/{ids[0]}/{suffix}")
                    assert response.ok and "00:00:02" in response.text()
                report["checks"].append("SRT/VTT HTTP export")
                page.screenshot(path=str(OUTPUT / "studio-light.png"), full_page=True)
                # Complete an old save after selecting another job.
                def switch_during_save(route):
                    response = route.fetch()
                    page.evaluate("async id => { await selectJob(id); }", ids[1])
                    route.fulfill(response=response)
                page.route(pattern, switch_during_save)
                first.hover()
                first.locator('[title*="Inline Edit"]').click()
                first.locator("textarea").fill("Saved to original job")
                first.locator("textarea").press("Control+Enter")
                page.wait_for_function("id => state.currentJob?.id === id", arg=ids[1])
                page.wait_for_function("!document.querySelector('.inline-cue-editor')")
                assert storage.get_cues(ids[0])[0]["translated_text"] == "Saved to original job"
                assert storage.get_cues(ids[1])[0]["translated_text"] == "Bản dịch 0."
                page.unroute(pattern, switch_during_save)
                assert page.evaluate("state.undoStack.length") == 0
                report["checks"].append("pending save and history isolated between jobs")
                # Exercise the actual WebSocket protocol and reconnect session identity.
                result = page.evaluate("""async base => {
                    const connect = resume => new Promise((resolve, reject) => {
                        const ws = new WebSocket(base.replace('http', 'ws') + '/api/v1/realtime/ws');
                        ws.onopen = () => ws.send(JSON.stringify({type:'init', resume_session_id:resume}));
                        ws.onerror = reject;
                        ws.onmessage = event => { const data=JSON.parse(event.data); if(data.type==='ready') resolve({ws,id:data.session_id}); };
                    });
                    const first = await connect(); first.ws.close();
                    await new Promise(resolve=>setTimeout(resolve,100));
                    const second = await connect(first.id);
                    second.ws.send(JSON.stringify({type:'stop'})); second.ws.close();
                    return first.id===second.id;
                }""", base)
                assert result
                report["checks"].append("WebSocket init, detach, reconnect and stop")
                page.click("#nav-btn-history")
                page.wait_for_selector("#view-history.is-active")
                page.click("#nav-btn-settings")
                page.wait_for_selector("#view-settings.is-active")
                page.screenshot(path=str(OUTPUT / "settings.png"), full_page=True)
                page.set_viewport_size({"width": 390, "height": 844})
                page.evaluate("switchView('view-home')")
                page.screenshot(path=str(OUTPUT / "mobile.png"), full_page=True)
                report["mobile_overflow"] = page.evaluate("Array.from(document.querySelectorAll('body *')).filter(e => e.getBoundingClientRect().right > innerWidth + 2 && e.getBoundingClientRect().width > 0).map(e=>({tag:e.tagName,id:e.id,classes:e.className,width:e.getBoundingClientRect().width,right:e.getBoundingClientRect().right})).slice(0,25)")
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 2"), report["mobile_overflow"]
                report["checks"].append("history/settings navigation and mobile width")
                assert not report["page_errors"], report["page_errors"]
                browser.close()
            report["status"] = "passed"
        except Exception:
            report["status"] = "failed"
            raise
        finally:
            (OUTPUT / "results.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
            if os.name == "nt":
                subprocess.run(["taskkill", "/PID", str(server.pid), "/T", "/F"], capture_output=True)
            else:
                server.terminate()
            server.wait(timeout=10)
            log.close()
    print(json.dumps(report, ensure_ascii=True))


if __name__ == "__main__":
    main()
