---
doc_id: VAL-ERR-31
doc_type: validation_matrix
feature_area: inventory
version: v2.1-active
status: active
title: "Validation & Selector Matrix Entry SWAG-ERR-131"
---

# Validation & Selector Matrix Entry SWAG-ERR-131

## Overview
Standard storefront UI field validation and error copy specification entry for SwagLabs automated QA verification.

## Rules & Specifications
- Internal QA Reference Code: `SWAG-ERR-131`.
- Target DOM Selector: `data-test="inventory-item-name"`.
- Trigger Condition: Navigates to `/inventory-item.html?id=<n>` on click.
- Exact Expected Copy / Behavior: `Catalog item title link`.

## Acceptance Criteria
- Automated test asserting `SWAG-ERR-131` locates `data-test="inventory-item-name"` and verifies `Catalog item title link`.

## Notes
Standard SwagLabs v2.1 validation matrix row.
