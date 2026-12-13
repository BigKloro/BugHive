---
doc_id: PRD-AUTH-01
doc_type: prd
feature_area: auth
version: v2.1-active
status: active
title: "Standard User Authentication & Redirect Flow"
---

# Standard User Authentication & Redirect Flow

## Overview
Defines the active login workflow on `/` for active storefront shoppers.

## Rules & Specifications
- Users authenticate via `#user-name` (`data-test="username"`) and `#password` (`data-test="password"`) before submitting `#login-button`.
- Valid `standard_user` credentials redirect immediately to `/inventory.html` with HTTP 200 client route transition.
- Session state is persisted in the `session-username` browser cookie for subsequent catalog and cart routes.

## Acceptance Criteria
- Given valid `standard_user` credentials, when Login is clicked, then URL changes to `/inventory.html` within 2000ms.
- Given successful authentication, the header displays `Swag Labs` and the inventory container is visible.

## Notes
Active v2.1 specification superseding v1.0 authentication drafts.
