---
doc_id: VAL-ERR-22
doc_type: validation_matrix
feature_area: checkout
version: v2.1-active
status: active
title: "Validation & Selector Matrix Entry SWAG-ERR-122"
---

# Validation & Selector Matrix Entry SWAG-ERR-122

## Overview
Standard storefront UI field validation and error copy specification entry for SwagLabs automated QA verification.

## Rules & Specifications
- Internal QA Reference Code: `SWAG-ERR-122`.
- Target DOM Selector: `data-test="payment-info-value"`.
- Trigger Condition: Must display `SauceCard #31337` on Step Two.
- Exact Expected Copy / Behavior: `Static payment reference`.

## Acceptance Criteria
- Automated test asserting `SWAG-ERR-122` locates `data-test="payment-info-value"` and verifies `Static payment reference`.

## Notes
Standard SwagLabs v2.1 validation matrix row.
