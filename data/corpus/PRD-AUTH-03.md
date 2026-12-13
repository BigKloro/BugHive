---
doc_id: PRD-AUTH-03
doc_type: prd
feature_area: auth
version: v2.1-active
status: active
title: "Credential Input Required Field Validation"
---

# Credential Input Required Field Validation

## Overview
Governs missing username or missing password submissions on the login screen.

## Rules & Specifications
- Submitting with an empty username field renders `Epic sadface: Username is required` even if password is populated.
- Submitting with a non-empty username and empty password renders `Epic sadface: Password is required`.
- Clicking the error dismiss button (`[data-test="error-button"]`) clears the alert banner.

## Acceptance Criteria
- Given blank username, clicking Login shows `Username is required` without making a session transition.

## Notes
Active v2.1 specification superseding v1.0 authentication drafts.
