---
doc_id: VAL-ERR-07
doc_type: validation_matrix
feature_area: auth
version: v2.1-active
status: active
title: "Validation & Selector Matrix Entry SWAG-ERR-107"
---

# Validation & Selector Matrix Entry SWAG-ERR-107

## Overview
Standard storefront UI field validation and error copy specification entry for SwagLabs automated QA verification.

## Rules & Specifications
- Internal QA Reference Code: `SWAG-ERR-107`.
- Target DOM Selector: `data-test="logout-sidebar-link"`.
- Trigger Condition: Sidebar logout control clears session-username cookie.
- Exact Expected Copy / Behavior: `Terminate active user session`.

## Acceptance Criteria
- Automated test asserting `SWAG-ERR-107` locates `data-test="logout-sidebar-link"` and verifies `Terminate active user session`.

## Notes
Standard SwagLabs v2.1 validation matrix row.
