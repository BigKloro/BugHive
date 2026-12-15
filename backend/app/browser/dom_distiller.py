"""Generalized DOM distiller (works on any URL + e-commerce cards) and WebP screenshot capture."""

from __future__ import annotations

import hashlib
import io
import json
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from PIL import Image, ImageDraw
from playwright.async_api import Page

from app.browser.guardrails import REDACTED_PASSWORD_TOKEN, wrap_untrusted_page_data
from app.browser.schemas import InteractiveElement, NetworkEvent, PageSnapshot
from app.core.config import get_settings

_DOM_DISTILLER_JS = r"""
() => {
  document.querySelectorAll('[data-qa-agent-id]').forEach((el) => {
    el.removeAttribute('data-qa-agent-id');
  });

  const cleanText = (str, maxLen = 140) => {
    if (!str) return '';
    return String(str).replace(/\s+/g, ' ').trim().slice(0, maxLen);
  };

  const isVisible = (el) => {
    if (!el) return false;
    if (el.tagName === 'INPUT' && (el.getAttribute('type') || '').toLowerCase() === 'hidden') {
      return false;
    }
    if (el.closest('[aria-hidden="true"]')) {
      return false;
    }
    const style = window.getComputedStyle(el);
    if (!style || style.display === 'none' || style.visibility === 'hidden') {
      return false;
    }
    if (parseFloat(style.opacity || '1') <= 0) {
      return false;
    }
    const rect = el.getBoundingClientRect();
    if (rect.width <= 0 || rect.height <= 0 || rect.right <= 0) {
      return false;
    }
    return true;
  };

  const extractCardContext = (el) => {
    const card = el.closest(
      '.inventory_item, .cart_item, .inventory_details_container, [data-card-context], .product-card, article, [role="listitem"], tr'
    );
    if (!card) return null;

    const explicitCtx = card.getAttribute('data-card-context');
    if (explicitCtx) return cleanText(explicitCtx, 140);

    const nameEl = card.querySelector(
      '.inventory_item_name, .inventory_details_name, [data-test="inventory-item-name"], .product-title, h1, h2, h3, h4, td:first-child'
    );
    const priceEl = card.querySelector(
      '.inventory_item_price, .inventory_details_price, [data-test="inventory-item-price"], .product-price'
    );
    const name = nameEl ? cleanText(nameEl.textContent, 80) : '';
    const price = priceEl ? cleanText(priceEl.textContent, 30) : '';
    const combined = `${name} ${price}`.trim();
    return combined || null;
  };

  const interactiveSelector = 'input, button, a, select, textarea, [role="button"], [role="tab"], [role="menuitem"]';
  const candidates = Array.from(document.querySelectorAll(interactiveSelector));
  const elements = [];
  let nextId = 1;

  for (const el of candidates) {
    // File inputs are often visually hidden behind a styled upload button: keep them targetable.
    const isFileInput = el.tagName === 'INPUT' && (el.getAttribute('type') || '').toLowerCase() === 'file';
    if (!isFileInput && !isVisible(el)) continue;
    if (elements.length >= 120) break;

    const tag = el.tagName.toLowerCase();
    const inputType = el.getAttribute('type') ? el.getAttribute('type').toLowerCase() : null;
    const isPassword = tag === 'input' && inputType === 'password';
    const rect = el.getBoundingClientRect();

    let text = '';
    if (tag === 'input' && (inputType === 'submit' || inputType === 'button')) {
      text = cleanText(el.value || el.getAttribute('value') || '', 120);
    } else if (tag === 'select') {
      const selectedOpt = el.options && el.selectedIndex >= 0 ? el.options[el.selectedIndex] : null;
      text = selectedOpt ? cleanText(selectedOpt.textContent, 120) : '';
    } else if (isFileInput) {
      const lbl = el.labels && el.labels[0] ? el.labels[0].innerText : '';
      text = cleanText(lbl || el.getAttribute('title') || 'file upload', 120);
    } else {
      text = cleanText(el.innerText || el.textContent || '', 120);
    }

    let value = '';
    if (isPassword) {
      value = el.value ? '[REDACTED]' : '';
    } else if (isFileInput) {
      value = cleanText(Array.from(el.files || []).map((f) => f.name).join(', '), 140);
    } else if (tag === 'input' || tag === 'textarea' || tag === 'select') {
      value = cleanText(el.value || '', 140);
    }

    const options = [];
    if (tag === 'select' && el.options) {
      for (const opt of Array.from(el.options).slice(0, 25)) {
        options.push({
          value: String(opt.value || ''),
          label: cleanText(opt.textContent || '', 80),
        });
      }
    }

    const idNum = nextId++;
    el.setAttribute('data-qa-agent-id', String(idNum));
    const isDisabled = Boolean(el.disabled || el.getAttribute('aria-disabled') === 'true');
    const isReadonly = Boolean(el.readOnly || el.getAttribute('aria-readonly') === 'true');
    const isChecked = (inputType === 'checkbox' || inputType === 'radio') ? Boolean(el.checked) : null;
    const validationMsg = (typeof el.validationMessage === 'string' && el.validationMessage.trim())
      ? cleanText(el.validationMessage, 140)
      : null;

    elements.push({
      element_id: idNum,
      tag,
      input_type: inputType,
      dom_id: el.id || null,
      data_test: el.getAttribute('data-test') || el.getAttribute('data-testid') || null,
      name: el.getAttribute('name') || null,
      placeholder: el.getAttribute('placeholder') || null,
      aria_label: el.getAttribute('aria-label') || null,
      text,
      value,
      options,
      card_context: extractCardContext(el),
      bbox: {
        x: Math.round(rect.left * 10) / 10,
        y: Math.round(rect.top * 10) / 10,
        width: Math.round(rect.width * 10) / 10,
        height: Math.round(rect.height * 10) / 10,
      },
      disabled: isDisabled,
      readonly: isReadonly,
      checked: isChecked,
      validation_message: validationMsg,
    });
  }

  const loadingIndicators = [];
  const seenLoaders = new Set();
  document.querySelectorAll('[aria-busy="true"], [role="progressbar"], .spinner, .loading, .skeleton').forEach((el) => {
    if (!isVisible(el) || loadingIndicators.length >= 5) return;
    const label = cleanText(el.getAttribute('aria-label') || el.textContent || el.className || 'loading', 80) || 'loading';
    if (!seenLoaders.has(label)) {
      seenLoaders.add(label);
      loadingIndicators.push(label);
    }
  });

  const headings = [];
  const seenHeadings = new Set();
  document.querySelectorAll('h1, h2, h3').forEach((h) => {
    if (!isVisible(h)) return;
    const t = cleanText(h.innerText || h.textContent || '', 120);
    if (t && !seenHeadings.has(t) && headings.length < 12) {
      seenHeadings.add(t);
      headings.push(t);
    }
  });

  const bannerSelectors = [
    '[role="alert"]',
    '[aria-live="assertive"]',
    '[aria-live="polite"]',
    '[data-test="error"]',
    '.error-message-container h3',
    '[data-test="complete-header"]',
    '.complete-header',
    '[data-test="complete-text"]',
    '.complete-text',
  ];
  const visibleBanners = [];
  const seenBanners = new Set();
  for (const sel of bannerSelectors) {
    document.querySelectorAll(sel).forEach((el) => {
      if (!isVisible(el)) return;
      const txt = cleanText(el.innerText || el.textContent || '', 240);
      if (txt && !seenBanners.has(txt)) {
        seenBanners.add(txt);
        visibleBanners.push(txt);
      }
    });
  }

  let cartBadge = null;
  const badgeEl = document.querySelector('.shopping_cart_badge, [data-test="shopping-cart-badge"]');
  if (badgeEl && isVisible(badgeEl)) {
    cartBadge = cleanText(badgeEl.textContent || '', 20) || null;
  }

  const inventorySummary = [];
  const inventoryCards = Array.from(document.querySelectorAll('.inventory_item'));
  if (inventoryCards.length > 0) {
    for (const card of inventoryCards) {
      const nameEl = card.querySelector('.inventory_item_name, [data-test="inventory-item-name"]');
      const priceEl = card.querySelector('.inventory_item_price, [data-test="inventory-item-price"]');
      const imgEl = card.querySelector('img.inventory_item_img, .inventory_item_img img, img');
      const btnEl = card.querySelector('button.btn_inventory, button');
      inventorySummary.push({
        name: nameEl ? cleanText(nameEl.textContent, 120) : '',
        price: priceEl ? cleanText(priceEl.textContent, 30) : '',
        img_src: imgEl ? String(imgEl.getAttribute('src') || imgEl.src || '') : '',
        button_text: btnEl ? cleanText(btnEl.innerText || btnEl.textContent, 40) : '',
      });
    }
  } else {
    const detailContainer = document.querySelector('.inventory_details_container');
    if (detailContainer) {
      const nameEl = detailContainer.querySelector('.inventory_details_name, [data-test="inventory-item-name"]');
      const priceEl = detailContainer.querySelector('.inventory_details_price, [data-test="inventory-item-price"]');
      const imgEl = detailContainer.querySelector('img.inventory_details_img, img');
      const btnEl = detailContainer.querySelector('button.btn_inventory, button[data-test="add-to-cart"], button[data-test="remove"]');
      inventorySummary.push({
        name: nameEl ? cleanText(nameEl.textContent, 120) : '',
        price: priceEl ? cleanText(priceEl.textContent, 30) : '',
        img_src: imgEl ? String(imgEl.getAttribute('src') || imgEl.src || '') : '',
        button_text: btnEl ? cleanText(btnEl.innerText || btnEl.textContent, 40) : '',
      });
    } else {
      const cartItems = Array.from(document.querySelectorAll('.cart_item'));
      for (const item of cartItems) {
        const nameEl = item.querySelector('.inventory_item_name, [data-test="inventory-item-name"]');
        const priceEl = item.querySelector('.inventory_item_price, [data-test="inventory-item-price"]');
        const btnEl = item.querySelector('button.cart_button, button');
        inventorySummary.push({
          name: nameEl ? cleanText(nameEl.textContent, 120) : '',
          price: priceEl ? cleanText(priceEl.textContent, 30) : '',
          img_src: '',
          button_text: btnEl ? cleanText(btnEl.innerText || btnEl.textContent, 40) : '',
        });
      }
    }
  }

  const summaryTotals = {};
  const subtotalEl = document.querySelector('.summary_subtotal_label, [data-test="subtotal-label"]');
  const taxEl = document.querySelector('.summary_tax_label, [data-test="tax-label"]');
  const totalEl = document.querySelector('.summary_total_label, [data-test="total-label"]');
  if (subtotalEl && isVisible(subtotalEl)) summaryTotals.subtotal = cleanText(subtotalEl.textContent, 80);
  if (taxEl && isVisible(taxEl)) summaryTotals.tax = cleanText(taxEl.textContent, 80);
  if (totalEl && isVisible(totalEl)) summaryTotals.total = cleanText(totalEl.textContent, 80);

  const mainRoot = document.querySelector('main') || document.body;
  const visibleTextExcerpt = mainRoot ? cleanText(mainRoot.innerText || '', 1200) : '';

  return {
    title: cleanText(document.title || '', 120),
    elements,
    headings,
    visible_banners: visibleBanners,
    visible_text_excerpt: visibleTextExcerpt,
    cart_badge: cartBadge,
    inventory_summary: inventorySummary,
    summary_totals: summaryTotals,
    loading_indicators: loadingIndicators,
  };
}
"""


def _compute_dom_hash(
    url_path: str,
    cart_badge: str | None,
    headings: list[str],
    visible_banners: list[str],
    visible_text_excerpt: str,
    elements: list[InteractiveElement],
) -> str:
    canonical = {
        "url_path": url_path,
        "cart_badge": cart_badge,
        "headings": headings,
        "visible_banners": visible_banners,
        "excerpt": visible_text_excerpt[:400],
        "elements": [
            {
                "tag": el.tag,
                "input_type": el.input_type,
                "dom_id": el.dom_id,
                "data_test": el.data_test,
                "text": el.text,
                "value": REDACTED_PASSWORD_TOKEN if el.input_type == "password" and el.value else el.value,
                "card_context": el.card_context,
                "disabled": el.disabled,
                "readonly": el.readonly,
                "checked": el.checked,
                "validation_message": el.validation_message,
            }
            for el in elements
        ],
    }
    encoded = json.dumps(canonical, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()[:16]


def format_element_label(el: InteractiveElement) -> str:
    ident = f"#{el.dom_id}" if el.dom_id else (f"[data-test={el.data_test}]" if el.data_test else "")
    ctx = f" ({el.card_context})" if el.card_context else ""
    text_part = f" '{el.text}'" if el.text else ""
    return f"[{el.element_id}] {el.tag}{ident}{ctx}{text_part}".strip()


def _build_prompt_view(
    *,
    url: str,
    url_path: str,
    title: str,
    headings: list[str],
    cart_badge: str | None,
    visible_banners: list[str],
    visible_text_excerpt: str,
    inventory_summary: list[dict[str, str]],
    summary_totals: dict[str, str],
    console_errors: list[str],
    recent_network: list[NetworkEvent],
    non_get_request_count: int,
    loading_indicators: list[str],
    elements: list[InteractiveElement],
) -> str:
    lines: list[str] = [
        f"URL: {url} (path: {url_path})",
        f"Title: {title}",
        f"Non-GET Requests Sent: {non_get_request_count}",
    ]
    if loading_indicators:
        lines.append("Loading Indicators: " + " | ".join(loading_indicators))
    if cart_badge is not None:
        lines.append(f"Cart Badge: {cart_badge}")
    if headings:
        lines.append("Headings: " + " | ".join(headings))
    if visible_banners:
        lines.append("Alerts / Banners:")
        for b in visible_banners:
            lines.append(f"  - {b}")
    if summary_totals:
        lines.append("Summary Totals:")
        for k, v in summary_totals.items():
            lines.append(f"  - {k}: {v}")
    if inventory_summary:
        lines.append(f"Catalog / Cart Items ({len(inventory_summary)}):")
        for idx, item in enumerate(inventory_summary, start=1):
            img = f" img={item['img_src']}" if item.get("img_src") else ""
            btn = f" btn='{item['button_text']}'" if item.get("button_text") else ""
            lines.append(f"  {idx}. {item.get('name', '')} | {item.get('price', '')}{btn}{img}")
    elif visible_text_excerpt:
        lines.append(f"Visible Page Text:\n  {visible_text_excerpt}")
    if console_errors:
        lines.append(f"Console Errors ({len(console_errors)}):")
        for err in console_errors[-5:]:
            lines.append(f"  - {err[:180]}")
    if recent_network:
        lines.append(f"Recent Network Events (last {min(len(recent_network), 8)}):")
        for net in recent_network[-8:]:
            lines.append(f"  - {net.method} {net.path} -> {net.status}")

    lines.append("Interactive Elements:")
    for el in elements:
        attrs: list[str] = []
        if el.input_type:
            attrs.append(f"type={el.input_type}")
        if el.dom_id:
            attrs.append(f"id={el.dom_id}")
        if el.data_test:
            attrs.append(f"data-test={el.data_test}")
        if el.name:
            attrs.append(f"name={el.name}")
        if el.placeholder:
            attrs.append(f"placeholder='{el.placeholder}'")
        if el.aria_label:
            attrs.append(f"aria='{el.aria_label}'")
        if el.card_context:
            attrs.append(f"context='{el.card_context}'")
        if el.disabled:
            attrs.append("disabled")
        if el.readonly:
            attrs.append("readonly")
        if el.checked is not None:
            attrs.append(f"checked={'true' if el.checked else 'false'}")
        if el.validation_message:
            attrs.append(f"validation='{el.validation_message}'")
        if el.value:
            val_display = REDACTED_PASSWORD_TOKEN if el.input_type == "password" else el.value
            attrs.append(f"value='{val_display}'")
        attr_str = (" " + " ".join(attrs)) if attrs else ""
        opt_str = ""
        if el.options:
            opt_preview = ", ".join(f"{o['value']}:{o['label']}" for o in el.options)
            opt_str = f" options=[{opt_preview}]"
        text_display = f" '{el.text}'" if el.text else ""
        lines.append(f"  [{el.element_id}] <{el.tag}{attr_str}>{text_display}{opt_str}")

    return wrap_untrusted_page_data("\n".join(lines))


async def capture_page_snapshot(
    page: Page,
    console_errors: list[str] | None = None,
    recent_network: list[NetworkEvent] | None = None,
    non_get_request_count: int = 0,
) -> PageSnapshot:
    """Capture a generalized, prompt-safe DOM snapshot from the live Playwright page."""
    raw: dict[str, Any] = await page.evaluate(_DOM_DISTILLER_JS)
    url = page.url or ""
    parsed = urlparse(url)
    url_path = parsed.path or "/"
    if parsed.query:
        url_path = f"{url_path}?{parsed.query}"

    elements = [InteractiveElement.model_validate(item) for item in raw.get("elements", [])]
    headings = [str(h) for h in raw.get("headings", [])]
    visible_banners = [str(b) for b in raw.get("visible_banners", [])]
    visible_text_excerpt = str(raw.get("visible_text_excerpt", ""))
    cart_badge = raw.get("cart_badge")
    inventory_summary = [dict(item) for item in raw.get("inventory_summary", [])]
    summary_totals = {str(k): str(v) for k, v in raw.get("summary_totals", {}).items()}
    loading_indicators = [str(x) for x in raw.get("loading_indicators", [])]
    errors = list(console_errors or [])
    net_events = list(recent_network or [])
    title = str(raw.get("title", ""))

    dom_hash = _compute_dom_hash(
        url_path=url_path,
        cart_badge=cart_badge,
        headings=headings,
        visible_banners=visible_banners,
        visible_text_excerpt=visible_text_excerpt,
        elements=elements,
    )
    untrusted_view = _build_prompt_view(
        url=url,
        url_path=url_path,
        title=title,
        headings=headings,
        cart_badge=cart_badge,
        visible_banners=visible_banners,
        visible_text_excerpt=visible_text_excerpt,
        inventory_summary=inventory_summary,
        summary_totals=summary_totals,
        console_errors=errors,
        recent_network=net_events,
        non_get_request_count=non_get_request_count,
        loading_indicators=loading_indicators,
        elements=elements,
    )

    return PageSnapshot(
        url=url,
        url_path=url_path,
        title=title,
        dom_hash=dom_hash,
        elements=elements,
        headings=headings,
        visible_banners=visible_banners,
        visible_text_excerpt=visible_text_excerpt,
        cart_badge=cart_badge,
        inventory_summary=inventory_summary,
        summary_totals=summary_totals,
        console_errors=errors,
        recent_network=net_events,
        non_get_request_count=non_get_request_count,
        loading_indicators=loading_indicators,
        untrusted_prompt_view=untrusted_view,
    )


def _to_artifact_relative_posix(out_path: Path) -> str:
    resolved = out_path.resolve()
    project_root = get_settings().project_root.resolve()
    try:
        return resolved.relative_to(project_root).as_posix()
    except ValueError:
        parts = resolved.parts
        if "artifacts" in parts:
            idx = parts.index("artifacts")
            return Path(*parts[idx:]).as_posix()
        return resolved.as_posix()


# Generic, domain-agnostic PII labels (EN + ID). Matched against a field's label/name/id/placeholder,
# or against a short read-only label whose next sibling holds the value.
_PII_BLUR_JS = r"""
() => {
  const re = /\b(national[ _-]?id|id[ _-]?(number|no)|identity|nik|ktp|passport|tax[ _-]?id|npwp|ssn|account[ _-]?(number|no)|acct|rekening|card[ _-]?(number|no)|cvv|phone|telepon|telp|mobile|hp|e-?mail|address|alamat|maiden|ibu kandung|date[ _-]?of[ _-]?birth|dob|tanggal lahir|birth)\b/i;
  const blur = (el) => {
    if (el.hasAttribute('data-bh-blur')) return;
    // Keep the original style attribute verbatim ('\u0000' = had none) so restore is exact.
    // String attributes only: touching el.style (CSSOM) makes Chromium leave style="" behind.
    const orig = el.getAttribute('style');
    el.setAttribute('data-bh-blur', orig === null ? '\u0000' : orig);
    el.setAttribute('style', (orig ? orig.replace(/;?\s*$/, '; ') : '') + 'filter: blur(8px) !important;');
  };
  const hint = (el) => [el.labels && el.labels[0] ? el.labels[0].innerText : '', el.name, el.id,
    el.placeholder, el.getAttribute('aria-label'), el.autocomplete].filter(Boolean).join(' ');
  for (const el of document.querySelectorAll('input, textarea, select')) {
    const type = (el.type || '').toLowerCase();
    if (['hidden', 'submit', 'button', 'checkbox', 'radio', 'file', 'image', 'reset'].includes(type)) continue;
    if (!el.value) continue;
    if (type === 'password' || re.test(hint(el))) blur(el);
  }
  for (const el of document.querySelectorAll('label, dt, th, td, span, strong, b, p, div')) {
    if (el.children.length) continue;
    const t = (el.textContent || '').trim();
    if (!t || t.length > 40 || !re.test(t)) continue;
    const sib = el.nextElementSibling;
    if (sib && !sib.matches('input, textarea, select')) blur(sib);
  }
}
"""

_PII_UNBLUR_JS = r"""
() => {
  for (const el of document.querySelectorAll('[data-bh-blur]')) {
    const orig = el.getAttribute('data-bh-blur');
    el.removeAttribute('data-bh-blur');
    if (orig === '\u0000') el.removeAttribute('style'); else el.setAttribute('style', orig);
  }
}
"""


async def capture_annotated_screenshot(
    page: Page,
    out_path: Path,
    bbox: dict[str, float] | None = None,
    full_page: bool = False,
    mask_pii: bool = False,
) -> str:
    """Capture viewport (or full-page) PNG, optionally draw a red target highlight box, and save as WebP.

    mask_pii (opt-in): blur password + PII-labelled fields only for the capture, then restore the page.
    """
    out_path.parent.mkdir(parents=True, exist_ok=True)
    if mask_pii:
        await page.evaluate(_PII_BLUR_JS)
    try:
        png_bytes = await page.screenshot(type="png", full_page=full_page)
    finally:
        if mask_pii:
            await page.evaluate(_PII_UNBLUR_JS)

    with Image.open(io.BytesIO(png_bytes)) as img_raw:
        img = img_raw.convert("RGBA")
        if bbox and bbox.get("width", 0) > 0 and bbox.get("height", 0) > 0:
            vp = page.viewport_size or {"width": img.width, "height": img.height}
            scale_x = img.width / max(float(vp["width"]), 1.0)
            scale_y = img.height / max(float(vp["height"]), 1.0)
            offset_y = 0.0
            if full_page:  # bbox is viewport-relative: shift by scroll position, keep 1:1 aspect
                scale_y = scale_x
                offset_y = float(await page.evaluate("() => window.scrollY") or 0.0)

            x0 = max(0.0, float(bbox["x"]) * scale_x - 3.0)
            y0 = max(0.0, (float(bbox["y"]) + offset_y) * scale_y - 3.0)
            x1 = min(float(img.width - 1), (float(bbox["x"]) + float(bbox["width"])) * scale_x + 3.0)
            y1 = min(float(img.height - 1), (float(bbox["y"]) + offset_y + float(bbox["height"])) * scale_y + 3.0)

            if x1 > x0 and y1 > y0:
                overlay = Image.new("RGBA", img.size, (0, 0, 0, 0))
                draw = ImageDraw.Draw(overlay)
                draw.rectangle([x0, y0, x1, y1], fill=(239, 68, 68, 42), outline=(220, 38, 38, 255), width=4)
                img = Image.alpha_composite(img, overlay)

        img.convert("RGB").save(out_path, format="WEBP", quality=80, method=4)

    return _to_artifact_relative_posix(out_path)
