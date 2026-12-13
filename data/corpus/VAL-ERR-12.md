---
doc_id: VAL-ERR-12
doc_type: validation_matrix
feature_area: auth
version: v2.1-active
status: active
title: "Validation & Selector Matrix Entry SWAG-ERR-112"
---

# Validation & Selector Matrix Entry SWAG-ERR-112

## Overview
Standard storefront UI field validation and error copy specification entry for SwagLabs automated QA verification.

## Rules & Specifications
- Internal QA Reference Code: `SWAG-ERR-112`.
- Target DOM Selector: `data-test="error"`.
- Trigger Condition: Direct unauthenticated GET to /checkout-complete.html.
- Exact Expected Copy / Behavior: `Epic sadface: You can only access '/checkout-complete.html' when you are logged in.`.

## Acceptance Criteria
- Automated test asserting `SWAG-ERR-112` locates `data-test="error"` and verifies `Epic sadface: You can only access '/checkout-complete.html' when you are logged in.`.

## Notes
Standard SwagLabs v2.1 validation matrix row.
