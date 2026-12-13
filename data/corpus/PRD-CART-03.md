---
doc_id: PRD-CART-03
doc_type: prd
feature_area: cart
version: v2.1-active
status: active
title: "Cart Page (`/cart.html`) Line-Item Rendering"
---

# Cart Page (`/cart.html`) Line-Item Rendering

## Overview
Active v2.1 cart specification for cart page (`/cart.html`) line-item rendering.

## Rules & Specifications
- Displays quantity (`1`), linked title, description, formatted unit price, and per-item `Remove` button.
- Cart state is synchronized with `window.localStorage['cart-contents']` across route transitions.

## Acceptance Criteria
- Badge count equals exact count of `.cart_item` rows displayed on `/cart.html`.

## Notes
Active v2.1 cart specification.
