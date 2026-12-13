---
doc_id: PRD-AUTH-05
doc_type: prd
feature_area: auth
version: v2.1-active
status: active
title: "Multi-Persona QA Test Accounts Specification"
---

# Multi-Persona QA Test Accounts Specification

## Overview
Documents built-in storefront test personas used to surface functional, latency, and visual defects.

## Rules & Specifications
- `standard_user` represents baseline healthy storefront behavior across catalog, cart, and checkout.
- `problem_user` exhibits deliberate UI defects including duplicate dog imagery, non-functional detail-page Remove, broken sorting, and Last Name input overwrite.
- `error_user` triggers unhandled client errors on specific catalog/checkout actions such as the Checkout Finish button.
- `performance_glitch_user` introduces an intentional ~5000ms delay during login and catalog navigation.
- `visual_user` introduces CSS layout alignment regressions for visual QA validation.

## Acceptance Criteria
- QA automation suites must parameterize persona names rather than hardcoding raw credentials in test descriptions.

## Notes
Active v2.1 specification superseding v1.0 authentication drafts.
