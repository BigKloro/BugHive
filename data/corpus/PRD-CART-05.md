---
doc_id: PRD-CART-05
doc_type: prd
feature_area: cart
version: v2.1-active
status: active
title: "Continue Shopping Navigation Behavior"
---

# Continue Shopping Navigation Behavior

## Overview
Active v2.1 cart specification for continue shopping navigation behavior.

## Rules & Specifications
- Clicking `[data-test="continue-shopping"]` on `/cart.html` returns the user to `/inventory.html` with existing cart items intact.
- Cart state is synchronized with `window.localStorage['cart-contents']` across route transitions.

## Acceptance Criteria
- Badge count equals exact count of `.cart_item` rows displayed on `/cart.html`.

## Notes
Active v2.1 cart specification.
