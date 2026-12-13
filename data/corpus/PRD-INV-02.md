---
doc_id: PRD-INV-02
doc_type: prd
feature_area: inventory
version: v2.1-active
status: active
title: "Catalog SKU Specification: Sauce Labs Bike Light"
---

# Catalog SKU Specification: Sauce Labs Bike Light

## Overview
Active SKU metadata, pricing, and cart button contract for `Sauce Labs Bike Light` on `/inventory.html`.

## Rules & Specifications
- Display title must exactly equal `Sauce Labs Bike Light` and unit price must display `$9.99`.
- Product description summary: `A red light isn't the desired state in testing but it sure helps when riding your bike at night.`
- Initial CTA selector uses `data-test="add-to-cart-sauce-labs-bike-light"` labeled `Add to cart`.
- Clicking `Add to cart` immediately toggles the card button to `Remove` and increments the cart badge by 1.

## Acceptance Criteria
- `Sauce Labs Bike Light` renders a unique product image matching the SKU and navigates to `/inventory-item.html` when its title or image is clicked.

## Notes
Catalog currently maintains exactly 6 active SKUs in v2.1.
