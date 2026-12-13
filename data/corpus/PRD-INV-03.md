---
doc_id: PRD-INV-03
doc_type: prd
feature_area: inventory
version: v2.1-active
status: active
title: "Catalog SKU Specification: Sauce Labs Bolt T-Shirt"
---

# Catalog SKU Specification: Sauce Labs Bolt T-Shirt

## Overview
Active SKU metadata, pricing, and cart button contract for `Sauce Labs Bolt T-Shirt` on `/inventory.html`.

## Rules & Specifications
- Display title must exactly equal `Sauce Labs Bolt T-Shirt` and unit price must display `$15.99`.
- Product description summary: `Get your testing superhero on with the Sauce Labs bolt T-shirt.`
- Initial CTA selector uses `data-test="add-to-cart-sauce-labs-bolt-t-shirt"` labeled `Add to cart`.
- Clicking `Add to cart` immediately toggles the card button to `Remove` and increments the cart badge by 1.

## Acceptance Criteria
- `Sauce Labs Bolt T-Shirt` renders a unique product image matching the SKU and navigates to `/inventory-item.html` when its title or image is clicked.

## Notes
Catalog currently maintains exactly 6 active SKUs in v2.1.
