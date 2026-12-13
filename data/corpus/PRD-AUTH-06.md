---
doc_id: PRD-AUTH-06
doc_type: prd
feature_area: auth
version: v2.1-active
status: active
title: "Navigation Drawer Logout & Session Termination"
---

# Navigation Drawer Logout & Session Termination

## Overview
Defines user logout mechanics from the global burger menu.

## Rules & Specifications
- Opening `#react-burger-menu-btn` reveals `#logout_sidebar_link` (`data-test="logout-sidebar-link"`).
- Clicking Logout clears the `session-username` cookie and redirects the browser to `/`.
- Cart contents stored in `localStorage` under `cart-contents` are preserved only until Reset App State or a fresh session clears them, while authenticated routes become inaccessible.

## Acceptance Criteria
- After clicking Logout, navigating back to `/inventory.html` redirects to `/` with an unauthenticated access error.

## Notes
Active v2.1 specification superseding v1.0 authentication drafts.
