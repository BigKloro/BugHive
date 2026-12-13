---
doc_id: VAL-ERR-02
doc_type: validation_matrix
feature_area: auth
version: v2.1-active
status: active
title: "Validation & Selector Matrix Entry SWAG-ERR-102"
---

# Validation & Selector Matrix Entry SWAG-ERR-102

## Overview
Standard storefront UI field validation and error copy specification entry for SwagLabs automated QA verification.

## Rules & Specifications
- Internal QA Reference Code: `SWAG-ERR-102`.
- Target DOM Selector: `data-test="password"`.
- Trigger Condition: Empty password with non-empty username on login submission.
- Exact Expected Copy / Behavior: `Epic sadface: Password is required`.

## Acceptance Criteria
- Automated test asserting `SWAG-ERR-102` locates `data-test="password"` and verifies `Epic sadface: Password is required`.

## Notes
Standard SwagLabs v2.1 validation matrix row.
