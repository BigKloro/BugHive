---
doc_id: VAL-ERR-19
doc_type: validation_matrix
feature_area: checkout
version: v2.1-active
status: active
title: "Validation & Selector Matrix Entry SWAG-ERR-119"
---

# Validation & Selector Matrix Entry SWAG-ERR-119

## Overview
Standard storefront UI field validation and error copy specification entry for SwagLabs automated QA verification.

## Rules & Specifications
- Internal QA Reference Code: `SWAG-ERR-119`.
- Target DOM Selector: `data-test="subtotal-label"`.
- Trigger Condition: Displays `Item total: $XX.XX` matching sum of items.
- Exact Expected Copy / Behavior: `Item total format validation`.

## Acceptance Criteria
- Automated test asserting `SWAG-ERR-119` locates `data-test="subtotal-label"` and verifies `Item total format validation`.

## Notes
Standard SwagLabs v2.1 validation matrix row.
