#!/usr/bin/env python3
"""Playwright driver: import dify/loop_orchestrator.dify.json into a live Dify.

Usage:
    python3 dify/browser/dify_browser.py            # headless, screenshots
    python3 dify/browser/dify_browser.py --headed   # watch it happen

How it works (Dify 1.17 console at http://pop-os:3002):

  1. Sign in at /signin.  The form's onFormSubmit calls
     encryptPassword() = base64.b64encode on the password field before
     POSTing /console/api/login — so we fill the password input with the
     PLAINTEXT password (filling it pre-encoded double-encodes → 401).
  2. After login the dashboard is at "/"; the app list ("Studio") is at
     /apps.
  3. Create (button) → "Import DSL file" menu item → a drop-zone dialog
     with a hidden <input type=file>.  set_input_files() loads the
     .dify.json; the dialog's <button type=submit> ("Create") posts
     /console/api/apps/imports and Dify creates the app.

The script captures a screenshot at each step (dify/browser/screenshots/).
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

REPO = Path(__file__).resolve().parent.parent.parent
DIFY_JSON = REPO / "dify" / "loop_orchestrator.dify.json"
SHOTS = REPO / "dify" / "browser" / "screenshots"

EMAIL = "ceo@eywalink.org"
PASSWORD = "DifyEYW465#trial"
BASE = "http://pop-os:3002"
APP_NAME = "Loop Factory Lite"


def log(msg: str) -> None:
    print(msg, flush=True)


def shot(page, name: str) -> Path:
    SHOTS.mkdir(parents=True, exist_ok=True)
    p = SHOTS / f"{int(time.time())}_{name}.png"
    page.screenshot(path=str(p))
    log(f"  [shot] {p.name}")
    return p


def sign_in(page) -> None:
    log(f"[1/4] Sign in at {BASE}/signin")
    page.goto(f"{BASE}/signin", wait_until="domcontentloaded", timeout=45_000)
    page.locator('input[name="email"]').first.wait_for(state="visible", timeout=30_000)
    page.locator('input[name="email"]').first.fill(EMAIL)
    # Plaintext: Dify's JS base64-encodes on submit (encryptPassword).
    page.locator('input[name="password"]').first.fill(PASSWORD)
    shot(page, "01-login")
    page.locator('button[type="submit"]').first.click()
    page.wait_for_url(lambda u: "/signin" not in u, timeout=60_000)
    time.sleep(2)
    log(f"  after login at: {page.url}")


def import_dsl(page) -> dict:
    """Open the import dialog, upload DIFY_JSON, confirm. Returns the
    /console/api/apps/imports response captured from the network."""
    log("[2/4] Open import dialog (Create → Import DSL file)")
    page.goto(f"{BASE}/apps", wait_until="domcontentloaded", timeout=45_000)
    time.sleep(3)
    shot(page, "02-apps-list")

    page.get_by_role("button", name="Create", exact=True).click()
    time.sleep(1.5)
    page.get_by_role("menuitem", name=re.compile("Import DSL", re.I)).click()
    time.sleep(2)
    shot(page, "03-import-dialog")

    log("[3/4] Upload " + DIFY_JSON.name)
    file_input = page.locator('input[type="file"]').first
    file_input.wait_for(state="attached", timeout=15_000)
    file_input.set_input_files(str(DIFY_JSON))
    time.sleep(2)
    shot(page, "04-file-loaded")

    # Capture the import API response
    import_resp = {}

    def on_resp(resp):
        if resp.url.endswith("/console/api/apps/imports"):
            try:
                import_resp.update(resp.json())
            except Exception:
                import_resp["error"] = "unreadable"

    page.on("response", on_resp)

    # The dialog's confirm is <button type=submit> (visible text "Create Ctrl ↵").
    page.locator('[role=dialog] button[type="submit"]').click()
    log("  confirmed import")
    time.sleep(6)
    shot(page, "05-after-import")
    return import_resp


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--headed", action="store_true")
    args = ap.parse_args()

    if not DIFY_JSON.is_file():
        log(f"ERROR: {DIFY_JSON} not found")
        return 2

    with sync_playwright() as p:
        browser = p.chromium.launch(
            headless=not args.headed, args=["--no-sandbox", "--disable-dev-shm-usage"]
        )
        ctx = browser.new_context(viewport={"width": 1440, "height": 900})
        page = ctx.new_page()

        sign_in(page)
        resp = import_dsl(page)

        status = resp.get("status")
        app_id = resp.get("app_id")
        log(f"[4/4] import status: {status!r} app_id={app_id}")
        log(f"  full response: {json.dumps(resp)[:400]}")

        if status in ("completed", "completed-with-warnings") and app_id:
            log(f"\nSUCCESS — '{APP_NAME}' imported")
            log(f"  app id : {app_id}")
            log(f"  url    : {BASE}/apps/{app_id}")
            warnings = resp.get("warnings") or []
            if warnings:
                log(f"  warnings: {warnings}")
            # Open the workflow editor and screenshot it.
            log("[editor] Opening workflow editor")
            page.goto(
                f"{BASE}/apps/{app_id}", wait_until="domcontentloaded", timeout=45_000
            )
            time.sleep(4)
            wf = page.get_by_text("Workflow", exact=True).first
            if wf.count() and wf.is_visible():
                wf.click()
                time.sleep(5)
            shot(page, "06-workflow-editor")
            log(f"  editor URL: {page.url}")
            browser.close()
            return 0

        log(f"IMPORT NOT COMPLETED (status={status!r}) — inspect screenshots")
        browser.close()
        return 1


if __name__ == "__main__":
    sys.exit(main())
