---
doc_id: PRD-INV-06
doc_type: prd
feature_area: inventory
version: v2.1-active
status: active
title: "Catalog SKU Specification: Test.allTheThings() T-Shirt (Red)"
---

# Catalog SKU Specification: Test.allTheThings() T-Shirt (Red)

## Overview
Active SKU metadata, pricing, and cart button contract for `Test.allTheThings() T-Shirt (Red)` on `/inventory.html`.

## Rules & Specifications
- Display title must exactly equal `Test.allTheThings() T-Shirt (Red)` and unit price must display `$15.99`.
- Product description summary: `This classic Sauce Labs t-shirt is perfect to wear when cozying up to your keyboard.`
- Initial CTA selector uses `data-test="add-to-cart-test.allthethings()-t-shirt-(red)"` labeled `Add to cart`.
- Clicking `Add to cart` immediately toggles the card button to `Remove` and increments the cart badge by 1.

## Acceptance Criteria
- `Test.allTheThings() T-Shirt (Red)` renders a unique product image matching the SKU and navigates to `/inventory-item.html` when its title or image is clicked.

## Notes
Catalog currently maintains exactly 6 active SKUs in v2.1.
