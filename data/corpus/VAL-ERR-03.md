---
doc_id: VAL-ERR-03
doc_type: validation_matrix
feature_area: auth
version: v2.1-active
status: active
title: "Validation & Selector Matrix Entry SWAG-ERR-103"
---

# Validation & Selector Matrix Entry SWAG-ERR-103

## Overview
Standard storefront UI field validation and error copy specification entry for SwagLabs automated QA verification.

## Rules & Specifications
- Internal QA Reference Code: `SWAG-ERR-103`.
- Target DOM Selector: `data-test="error"`.
- Trigger Condition: Login attempted by locked_out_user.
- Exact Expected Copy / Behavior: `Epic sadface: Sorry, this user has been locked out.`.

## Acceptance Criteria
- Automated test asserting `SWAG-ERR-103` locates `data-test="error"` and verifies `Epic sadface: Sorry, this user has been locked out.`.

## Notes
Standard SwagLabs v2.1 validation matrix row.
