---
doc_id: VAL-ERR-24
doc_type: validation_matrix
feature_area: cart
version: v2.1-active
status: active
title: "Validation & Selector Matrix Entry SWAG-ERR-124"
---

# Validation & Selector Matrix Entry SWAG-ERR-124

## Overview
Standard storefront UI field validation and error copy specification entry for SwagLabs automated QA verification.

## Rules & Specifications
- Internal QA Reference Code: `SWAG-ERR-124`.
- Target DOM Selector: `data-test="shopping-cart-badge"`.
- Trigger Condition: Integer badge count hidden when cart is empty.
- Exact Expected Copy / Behavior: `Cart badge count indicator`.

## Acceptance Criteria
- Automated test asserting `SWAG-ERR-124` locates `data-test="shopping-cart-badge"` and verifies `Cart badge count indicator`.

## Notes
Standard SwagLabs v2.1 validation matrix row.
