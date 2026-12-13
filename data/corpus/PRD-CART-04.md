---
doc_id: PRD-CART-04
doc_type: prd
feature_area: cart
version: v2.1-active
status: active
title: "Removing Items Across Catalog, Detail, and Cart Views"
---

# Removing Items Across Catalog, Detail, and Cart Views

## Overview
Active v2.1 cart specification for removing items across catalog, detail, and cart views.

## Rules & Specifications
- Clicking `Remove` on any view immediately updates `cart-contents` storage, decrements the header badge, and restores `Add to cart` on catalog/detail pages.
- Cart state is synchronized with `window.localStorage['cart-contents']` across route transitions.

## Acceptance Criteria
- Badge count equals exact count of `.cart_item` rows displayed on `/cart.html`.

## Notes
Active v2.1 cart specification.
