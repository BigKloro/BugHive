---
doc_id: VAL-ERR-05
doc_type: validation_matrix
feature_area: auth
version: v2.1-active
status: active
title: "Validation & Selector Matrix Entry SWAG-ERR-105"
---

# Validation & Selector Matrix Entry SWAG-ERR-105

## Overview
Standard storefront UI field validation and error copy specification entry for SwagLabs automated QA verification.

## Rules & Specifications
- Internal QA Reference Code: `SWAG-ERR-105`.
- Target DOM Selector: `data-test="error-button"`.
- Trigger Condition: Clicking X button inside login error container clears error state.
- Exact Expected Copy / Behavior: `Dismiss login error alert`.

## Acceptance Criteria
- Automated test asserting `SWAG-ERR-105` locates `data-test="error-button"` and verifies `Dismiss login error alert`.

## Notes
Standard SwagLabs v2.1 validation matrix row.
