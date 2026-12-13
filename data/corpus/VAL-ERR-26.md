---
doc_id: VAL-ERR-26
doc_type: validation_matrix
feature_area: cart
version: v2.1-active
status: active
title: "Validation & Selector Matrix Entry SWAG-ERR-126"
---

# Validation & Selector Matrix Entry SWAG-ERR-126

## Overview
Standard storefront UI field validation and error copy specification entry for SwagLabs automated QA verification.

## Rules & Specifications
- Internal QA Reference Code: `SWAG-ERR-126`.
- Target DOM Selector: `data-test="continue-shopping"`.
- Trigger Condition: Navigates back to `/inventory.html` without losing items.
- Exact Expected Copy / Behavior: `Return to inventory from cart`.

## Acceptance Criteria
- Automated test asserting `SWAG-ERR-126` locates `data-test="continue-shopping"` and verifies `Return to inventory from cart`.

## Notes
Standard SwagLabs v2.1 validation matrix row.
