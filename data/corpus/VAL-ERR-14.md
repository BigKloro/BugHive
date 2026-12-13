---
doc_id: VAL-ERR-14
doc_type: validation_matrix
feature_area: checkout
version: v2.1-active
status: active
title: "Validation & Selector Matrix Entry SWAG-ERR-114"
---

# Validation & Selector Matrix Entry SWAG-ERR-114

## Overview
Standard storefront UI field validation and error copy specification entry for SwagLabs automated QA verification.

## Rules & Specifications
- Internal QA Reference Code: `SWAG-ERR-114`.
- Target DOM Selector: `data-test="lastName"`.
- Trigger Condition: Blank lastName input when firstName is filled on Step One.
- Exact Expected Copy / Behavior: `Error: Last Name is required`.

## Acceptance Criteria
- Automated test asserting `SWAG-ERR-114` locates `data-test="lastName"` and verifies `Error: Last Name is required`.

## Notes
Standard SwagLabs v2.1 validation matrix row.
