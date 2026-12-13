---
doc_id: PRD-CART-01
doc_type: prd
feature_area: cart
version: v2.1-active
status: active
title: "Shopping Cart Badge Counter & Visibility Rules"
---

# Shopping Cart Badge Counter & Visibility Rules

## Overview
Active v2.1 cart specification for shopping cart badge counter & visibility rules.

## Rules & Specifications
- Header cart badge (`[data-test="shopping-cart-badge"]`) must reflect total unique SKUs in cart (1..6) and vanish from the DOM when count is 0.
- Cart state is synchronized with `window.localStorage['cart-contents']` across route transitions.

## Acceptance Criteria
- Badge count equals exact count of `.cart_item` rows displayed on `/cart.html`.

## Notes
Active v2.1 cart specification.
