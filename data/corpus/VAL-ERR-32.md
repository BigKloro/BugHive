---
doc_id: VAL-ERR-32
doc_type: validation_matrix
feature_area: inventory
version: v2.1-active
status: active
title: "Validation & Selector Matrix Entry SWAG-ERR-132"
---

# Validation & Selector Matrix Entry SWAG-ERR-132

## Overview
Standard storefront UI field validation and error copy specification entry for SwagLabs automated QA verification.

## Rules & Specifications
- Internal QA Reference Code: `SWAG-ERR-132`.
- Target DOM Selector: `data-test="inventory-item-price"`.
- Trigger Condition: Displays currency `$` followed by 2 decimal digits.
- Exact Expected Copy / Behavior: `Catalog unit price formatting`.

## Acceptance Criteria
- Automated test asserting `SWAG-ERR-132` locates `data-test="inventory-item-price"` and verifies `Catalog unit price formatting`.

## Notes
Standard SwagLabs v2.1 validation matrix row.
