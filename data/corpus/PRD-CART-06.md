---
doc_id: PRD-CART-06
doc_type: prd
feature_area: cart
version: v2.1-active
status: active
title: "Reset App State Side-Effect Contract"
---

# Reset App State Side-Effect Contract

## Overview
Active v2.1 cart specification for reset app state side-effect contract.

## Rules & Specifications
- Clicking `#reset_sidebar_link` empties `cart-contents`, removes the header cart badge, and resets catalog state without logging out.
- Cart state is synchronized with `window.localStorage['cart-contents']` across route transitions.

## Acceptance Criteria
- Badge count equals exact count of `.cart_item` rows displayed on `/cart.html`.

## Notes
Active v2.1 cart specification.
