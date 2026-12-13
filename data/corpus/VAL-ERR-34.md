---
doc_id: VAL-ERR-34
doc_type: validation_matrix
feature_area: order
version: v2.1-active
status: active
title: "Validation & Selector Matrix Entry SWAG-ERR-134"
---

# Validation & Selector Matrix Entry SWAG-ERR-134

## Overview
Standard storefront UI field validation and error copy specification entry for SwagLabs automated QA verification.

## Rules & Specifications
- Internal QA Reference Code: `SWAG-ERR-134`.
- Target DOM Selector: `data-test="complete-header"`.
- Trigger Condition: Order completion header text on `/checkout-complete.html`.
- Exact Expected Copy / Behavior: `Thank you for your order!`.

## Acceptance Criteria
- Automated test asserting `SWAG-ERR-134` locates `data-test="complete-header"` and verifies `Thank you for your order!`.

## Notes
Standard SwagLabs v2.1 validation matrix row.
