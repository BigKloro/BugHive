---
doc_id: PRD-INV-08
doc_type: prd
feature_area: inventory
version: v2.1-active
status: active
title: "Product Detail Page Navigation & Back-to-Products Contract"
---

# Product Detail Page Navigation & Back-to-Products Contract

## Overview
Governs `/inventory-item.html?id=<n>` detail screen rendering and return navigation.

## Rules & Specifications
- Clicking either the product title link or thumbnail opens `/inventory-item.html?id=<n>` showing full-size image, title, description, price, and cart toggle.
- Clicking `Remove` on the product detail page must revert the button to `Add to cart` and decrement the cart badge.
- Clicking `[data-test="back-to-products"]` (`Back to products`) returns to `/inventory.html` without losing active sort or cart state (unless navigated freshly).

## Acceptance Criteria
- Adding or removing an item on the detail view synchronizes immediately with the header shopping cart badge.

## Notes
Known defect target for `problem_user` where detail-page Remove button fails to decrement cart.
