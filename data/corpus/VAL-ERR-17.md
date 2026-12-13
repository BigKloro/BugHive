---
doc_id: VAL-ERR-17
doc_type: validation_matrix
feature_area: checkout
version: v2.1-active
status: active
title: "Validation & Selector Matrix Entry SWAG-ERR-117"
---

# Validation & Selector Matrix Entry SWAG-ERR-117

## Overview
Standard storefront UI field validation and error copy specification entry for SwagLabs automated QA verification.

## Rules & Specifications
- Internal QA Reference Code: `SWAG-ERR-117`.
- Target DOM Selector: `data-test="cancel"`.
- Trigger Condition: Cancel button routing on Step One and Step Two.
- Exact Expected Copy / Behavior: `Abort checkout step`.

## Acceptance Criteria
- Automated test asserting `SWAG-ERR-117` locates `data-test="cancel"` and verifies `Abort checkout step`.

## Notes
Standard SwagLabs v2.1 validation matrix row.
