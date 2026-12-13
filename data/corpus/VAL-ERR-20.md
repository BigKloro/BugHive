---
doc_id: VAL-ERR-20
doc_type: validation_matrix
feature_area: checkout
version: v2.1-active
status: active
title: "Validation & Selector Matrix Entry SWAG-ERR-120"
---

# Validation & Selector Matrix Entry SWAG-ERR-120

## Overview
Standard storefront UI field validation and error copy specification entry for SwagLabs automated QA verification.

## Rules & Specifications
- Internal QA Reference Code: `SWAG-ERR-120`.
- Target DOM Selector: `data-test="tax-label"`.
- Trigger Condition: Displays `Tax: $X.XX` at 8.00% rounded to cents.
- Exact Expected Copy / Behavior: `Sales tax 8% format validation`.

## Acceptance Criteria
- Automated test asserting `SWAG-ERR-120` locates `data-test="tax-label"` and verifies `Sales tax 8% format validation`.

## Notes
Standard SwagLabs v2.1 validation matrix row.
