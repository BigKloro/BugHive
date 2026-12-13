---
doc_id: VAL-ERR-27
doc_type: validation_matrix
feature_area: cart
version: v2.1-active
status: active
title: "Validation & Selector Matrix Entry SWAG-ERR-127"
---

# Validation & Selector Matrix Entry SWAG-ERR-127

## Overview
Standard storefront UI field validation and error copy specification entry for SwagLabs automated QA verification.

## Rules & Specifications
- Internal QA Reference Code: `SWAG-ERR-127`.
- Target DOM Selector: `data-test="checkout"`.
- Trigger Condition: Navigates from `/cart.html` to `/checkout-step-one.html`.
- Exact Expected Copy / Behavior: `Proceed to checkout Step One`.

## Acceptance Criteria
- Automated test asserting `SWAG-ERR-127` locates `data-test="checkout"` and verifies `Proceed to checkout Step One`.

## Notes
Standard SwagLabs v2.1 validation matrix row.
