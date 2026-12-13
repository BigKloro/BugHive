---
doc_id: PRD-CART-02
doc_type: prd
feature_area: cart
version: v2.1-active
status: active
title: "Cart Capacity & Quantity Model (Unlimited SKUs, Qty=1)"
---

# Cart Capacity & Quantity Model (Unlimited SKUs, Qty=1)

## Overview
Active v2.1 cart specification for cart capacity & quantity model (unlimited skus, qty=1).

## Rules & Specifications
- Active v2.1 allows adding all 6 catalog SKUs simultaneously with fixed quantity `1` per SKU; legacy v1.0 3-item cap is retired.
- Cart state is synchronized with `window.localStorage['cart-contents']` across route transitions.

## Acceptance Criteria
- Badge count equals exact count of `.cart_item` rows displayed on `/cart.html`.

## Notes
Active v2.1 cart specification.
