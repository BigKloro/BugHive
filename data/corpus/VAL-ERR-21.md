---
doc_id: VAL-ERR-21
doc_type: validation_matrix
feature_area: checkout
version: v2.1-active
status: active
title: "Validation & Selector Matrix Entry SWAG-ERR-121"
---

# Validation & Selector Matrix Entry SWAG-ERR-121

## Overview
Standard storefront UI field validation and error copy specification entry for SwagLabs automated QA verification.

## Rules & Specifications
- Internal QA Reference Code: `SWAG-ERR-121`.
- Target DOM Selector: `data-test="total-label"`.
- Trigger Condition: Displays `Total: $XX.XX` equal to subtotal + tax.
- Exact Expected Copy / Behavior: `Grand total format validation`.

## Acceptance Criteria
- Automated test asserting `SWAG-ERR-121` locates `data-test="total-label"` and verifies `Grand total format validation`.

## Notes
Standard SwagLabs v2.1 validation matrix row.
