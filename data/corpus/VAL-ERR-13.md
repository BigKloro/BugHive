---
doc_id: VAL-ERR-13
doc_type: validation_matrix
feature_area: checkout
version: v2.1-active
status: active
title: "Validation & Selector Matrix Entry SWAG-ERR-113"
---

# Validation & Selector Matrix Entry SWAG-ERR-113

## Overview
Standard storefront UI field validation and error copy specification entry for SwagLabs automated QA verification.

## Rules & Specifications
- Internal QA Reference Code: `SWAG-ERR-113`.
- Target DOM Selector: `data-test="firstName"`.
- Trigger Condition: Blank firstName input on Checkout Step One continue.
- Exact Expected Copy / Behavior: `Error: First Name is required`.

## Acceptance Criteria
- Automated test asserting `SWAG-ERR-113` locates `data-test="firstName"` and verifies `Error: First Name is required`.

## Notes
Standard SwagLabs v2.1 validation matrix row.
