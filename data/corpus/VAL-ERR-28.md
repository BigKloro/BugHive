---
doc_id: VAL-ERR-28
doc_type: validation_matrix
feature_area: cart
version: v2.1-active
status: active
title: "Validation & Selector Matrix Entry SWAG-ERR-128"
---

# Validation & Selector Matrix Entry SWAG-ERR-128

## Overview
Standard storefront UI field validation and error copy specification entry for SwagLabs automated QA verification.

## Rules & Specifications
- Internal QA Reference Code: `SWAG-ERR-128`.
- Target DOM Selector: `data-test="reset-sidebar-link"`.
- Trigger Condition: Clears `cart-contents` key from localStorage.
- Exact Expected Copy / Behavior: `Reset App State action`.

## Acceptance Criteria
- Automated test asserting `SWAG-ERR-128` locates `data-test="reset-sidebar-link"` and verifies `Reset App State action`.

## Notes
Standard SwagLabs v2.1 validation matrix row.
