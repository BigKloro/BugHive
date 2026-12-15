"""Milestone 2D: opt-in screenshot PII/password blur (default off), page restored after capture."""

from __future__ import annotations

import asyncio
from pathlib import Path

from playwright.async_api import async_playwright

from app.browser.dom_distiller import _PII_BLUR_JS, _PII_UNBLUR_JS, capture_annotated_screenshot
from app.browser.schemas import BrowserRunRequest

PAGE = """<!doctype html><html><body>
<input id="pw" type="password" value="hunter2">
<input id="nik" name="nik" value="3171234567890001">
<label for="em">Email</label><input id="em" value="a@b.test">
<input id="city" placeholder="City" value="Jakarta">
<input id="emptyphone" placeholder="Phone">
<dl><dt>Account number</dt><dd id="acct" style="color: red;">1234-5678</dd></dl>
<p id="note">Plain note</p>
</body></html>"""

# Read the attribute, not e.style: touching CSSOM makes Chromium serialize style="" later.
FILTER_JS = "() => Object.fromEntries([...document.querySelectorAll('[id]')].map(e => [e.id, e.getAttribute('style') || '']))"


async def _dom(page) -> str:
    # Chromium re-serializes an emptied inline style as style="" after a capture; no visual effect.
    return (await page.content()).replace(' style=""', "")


def test_mask_pii_default_off() -> None:
    req = BrowserRunRequest(test_id="TC-1", navigation_goal="open page", expected_observable_assertion="page shows", start_url="http://x.test")
    assert req.mask_pii_screenshots is False


def test_pii_blur_targets_and_restores(tmp_path: Path) -> None:
    async def scenario() -> None:
        async with async_playwright() as pw:
            browser = await pw.chromium.launch(headless=True)
            page = await browser.new_page()
            await page.set_content(PAGE)

            await page.evaluate(_PII_BLUR_JS)
            f = await page.evaluate(FILTER_JS)
            assert f["pw"] == f["nik"] == f["em"] == "filter: blur(8px) !important;"
            assert f["acct"] == "color: red; filter: blur(8px) !important;"
            assert f["city"] == f["emptyphone"] == f["note"] == ""
            await page.evaluate(_PII_UNBLUR_JS)

            clean = await _dom(page)
            await capture_annotated_screenshot(page, tmp_path / "off.webp")
            assert await _dom(page) == clean  # disabled: page untouched
            await capture_annotated_screenshot(page, tmp_path / "on.webp", mask_pii=True)
            assert await _dom(page) == clean  # enabled: blur removed, inline styles preserved
            assert await page.locator("[data-bh-blur]").count() == 0
            assert (tmp_path / "off.webp").read_bytes() != (tmp_path / "on.webp").read_bytes()
            await browser.close()

    asyncio.run(scenario())
