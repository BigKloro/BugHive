---
doc_id: VAL-ERR-06
doc_type: validation_matrix
feature_area: auth
version: v2.1-active
status: active
title: "Validation & Selector Matrix Entry SWAG-ERR-106"
---

# Validation & Selector Matrix Entry SWAG-ERR-106

## Overview
Standard storefront UI field validation and error copy specification entry for SwagLabs automated QA verification.

## Rules & Specifications
- Internal QA Reference Code: `SWAG-ERR-106`.
- Target DOM Selector: `data-test="login-button"`.
- Trigger Condition: Primary login trigger `#login-button` validation contract.
- Exact Expected Copy / Behavior: `Submit authentication form`.

## Acceptance Criteria
- Automated test asserting `SWAG-ERR-106` locates `data-test="login-button"` and verifies `Submit authentication form`.

## Notes
Standard SwagLabs v2.1 validation matrix row.
