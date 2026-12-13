---
doc_id: VAL-ERR-23
doc_type: validation_matrix
feature_area: checkout
version: v2.1-active
status: active
title: "Validation & Selector Matrix Entry SWAG-ERR-123"
---

# Validation & Selector Matrix Entry SWAG-ERR-123

## Overview
Standard storefront UI field validation and error copy specification entry for SwagLabs automated QA verification.

## Rules & Specifications
- Internal QA Reference Code: `SWAG-ERR-123`.
- Target DOM Selector: `data-test="shipping-info-value"`.
- Trigger Condition: Must display `Free Pony Express Delivery!` on Step Two.
- Exact Expected Copy / Behavior: `Static shipping carrier notice`.

## Acceptance Criteria
- Automated test asserting `SWAG-ERR-123` locates `data-test="shipping-info-value"` and verifies `Static shipping carrier notice`.

## Notes
Standard SwagLabs v2.1 validation matrix row.
