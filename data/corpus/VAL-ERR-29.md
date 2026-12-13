---
doc_id: VAL-ERR-29
doc_type: validation_matrix
feature_area: sorting
version: v2.1-active
status: active
title: "Validation & Selector Matrix Entry SWAG-ERR-129"
---

# Validation & Selector Matrix Entry SWAG-ERR-129

## Overview
Standard storefront UI field validation and error copy specification entry for SwagLabs automated QA verification.

## Rules & Specifications
- Internal QA Reference Code: `SWAG-ERR-129`.
- Target DOM Selector: `data-test="product-sort-container"`.
- Trigger Condition: Accepts exact values `az`, `za`, `lohi`, `hilo`.
- Exact Expected Copy / Behavior: `Catalog sort selector options`.

## Acceptance Criteria
- Automated test asserting `SWAG-ERR-129` locates `data-test="product-sort-container"` and verifies `Catalog sort selector options`.

## Notes
Standard SwagLabs v2.1 validation matrix row.
