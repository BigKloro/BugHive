---
doc_id: VAL-ERR-15
doc_type: validation_matrix
feature_area: checkout
version: v2.1-active
status: active
title: "Validation & Selector Matrix Entry SWAG-ERR-115"
---

# Validation & Selector Matrix Entry SWAG-ERR-115

## Overview
Standard storefront UI field validation and error copy specification entry for SwagLabs automated QA verification.

## Rules & Specifications
- Internal QA Reference Code: `SWAG-ERR-115`.
- Target DOM Selector: `data-test="postalCode"`.
- Trigger Condition: Blank postalCode input when firstName and lastName are filled.
- Exact Expected Copy / Behavior: `Error: Postal Code is required`.

## Acceptance Criteria
- Automated test asserting `SWAG-ERR-115` locates `data-test="postalCode"` and verifies `Error: Postal Code is required`.

## Notes
Standard SwagLabs v2.1 validation matrix row.
