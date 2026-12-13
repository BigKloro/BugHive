---
doc_id: PRD-INV-04
doc_type: prd
feature_area: inventory
version: v2.1-active
status: active
title: "Catalog SKU Specification: Sauce Labs Fleece Jacket"
---

# Catalog SKU Specification: Sauce Labs Fleece Jacket

## Overview
Active SKU metadata, pricing, and cart button contract for `Sauce Labs Fleece Jacket` on `/inventory.html`.

## Rules & Specifications
- Display title must exactly equal `Sauce Labs Fleece Jacket` and unit price must display `$49.99`.
- Product description summary: `It's not every day that you come across a midweight quarter-zip fleece jacket.`
- Initial CTA selector uses `data-test="add-to-cart-sauce-labs-fleece-jacket"` labeled `Add to cart`.
- Clicking `Add to cart` immediately toggles the card button to `Remove` and increments the cart badge by 1.

## Acceptance Criteria
- `Sauce Labs Fleece Jacket` renders a unique product image matching the SKU and navigates to `/inventory-item.html` when its title or image is clicked.

## Notes
Catalog currently maintains exactly 6 active SKUs in v2.1.
