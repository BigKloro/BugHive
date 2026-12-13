---
doc_id: PRD-INV-05
doc_type: prd
feature_area: inventory
version: v2.1-active
status: active
title: "Catalog SKU Specification: Sauce Labs Onesie"
---

# Catalog SKU Specification: Sauce Labs Onesie

## Overview
Active SKU metadata, pricing, and cart button contract for `Sauce Labs Onesie` on `/inventory.html`.

## Rules & Specifications
- Display title must exactly equal `Sauce Labs Onesie` and unit price must display `$7.99`.
- Product description summary: `Rib snap infant onesie for the junior automation engineer in development.`
- Initial CTA selector uses `data-test="add-to-cart-sauce-labs-onesie"` labeled `Add to cart`.
- Clicking `Add to cart` immediately toggles the card button to `Remove` and increments the cart badge by 1.

## Acceptance Criteria
- `Sauce Labs Onesie` renders a unique product image matching the SKU and navigates to `/inventory-item.html` when its title or image is clicked.

## Notes
Catalog currently maintains exactly 6 active SKUs in v2.1.
