---
doc_id: PRD-AUTH-04
doc_type: prd
feature_area: auth
version: v2.1-active
status: active
title: "Invalid Username and Password Rejection"
---

# Invalid Username and Password Rejection

## Overview
Defines error feedback when non-matching credentials are supplied.

## Rules & Specifications
- Any unrecognized username/password pair renders `Epic sadface: Username and password do not match any user in this service`.
- Existing password text is masked with `type="password"` at all times.

## Acceptance Criteria
- Given unknown credentials, no session cookie is created and the generic mismatch banner appears.

## Notes
Active v2.1 specification superseding v1.0 authentication drafts.
