---
doc_id: VAL-ERR-35
doc_type: validation_matrix
feature_area: order
version: v2.1-active
status: active
title: "Validation & Selector Matrix Entry SWAG-ERR-135"
---

# Validation & Selector Matrix Entry SWAG-ERR-135

## Overview
Standard storefront UI field validation and error copy specification entry for SwagLabs automated QA verification.

## Rules & Specifications
- Internal QA Reference Code: `SWAG-ERR-135`.
- Target DOM Selector: `data-test="complete-text"`.
- Trigger Condition: Displays Pony Express dispatch confirmation paragraph.
- Exact Expected Copy / Behavior: `Order dispatch confirmation copy`.

## Acceptance Criteria
- Automated test asserting `SWAG-ERR-135` locates `data-test="complete-text"` and verifies `Order dispatch confirmation copy`.

## Notes
Standard SwagLabs v2.1 validation matrix row.
