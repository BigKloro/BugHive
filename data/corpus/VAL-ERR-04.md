---
doc_id: VAL-ERR-04
doc_type: validation_matrix
feature_area: auth
version: v2.1-active
status: active
title: "Validation & Selector Matrix Entry SWAG-ERR-104"
---

# Validation & Selector Matrix Entry SWAG-ERR-104

## Overview
Standard storefront UI field validation and error copy specification entry for SwagLabs automated QA verification.

## Rules & Specifications
- Internal QA Reference Code: `SWAG-ERR-104`.
- Target DOM Selector: `data-test="error"`.
- Trigger Condition: Invalid credentials supplied at login.
- Exact Expected Copy / Behavior: `Epic sadface: Username and password do not match any user in this service`.

## Acceptance Criteria
- Automated test asserting `SWAG-ERR-104` locates `data-test="error"` and verifies `Epic sadface: Username and password do not match any user in this service`.

## Notes
Standard SwagLabs v2.1 validation matrix row.
