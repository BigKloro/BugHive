---
doc_id: VAL-ERR-01
doc_type: validation_matrix
feature_area: auth
version: v2.1-active
status: active
title: "Validation & Selector Matrix Entry SWAG-ERR-101"
---

# Validation & Selector Matrix Entry SWAG-ERR-101

## Overview
Standard storefront UI field validation and error copy specification entry for SwagLabs automated QA verification.

## Rules & Specifications
- Internal QA Reference Code: `SWAG-ERR-101`.
- Target DOM Selector: `data-test="username"`.
- Trigger Condition: Empty username on login submission.
- Exact Expected Copy / Behavior: `Epic sadface: Username is required`.

## Acceptance Criteria
- Automated test asserting `SWAG-ERR-101` locates `data-test="username"` and verifies `Epic sadface: Username is required`.

## Notes
Standard SwagLabs v2.1 validation matrix row.
