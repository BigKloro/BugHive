---
doc_id: PRD-AUTH-02
doc_type: prd
feature_area: auth
version: v2.1-active
status: active
title: "Locked Out Account Access Denial Policy"
---

# Locked Out Account Access Denial Policy

## Overview
Specifies authentication blocking for suspended or locked user accounts.

## Rules & Specifications
- The `locked_out_user` account must never gain access to `/inventory.html` or receive a `session-username` cookie.
- On login submission, the page remains at `/` and displays `Epic sadface: Sorry, this user has been locked out.` inside `[data-test="error"]`.
- Username and password inputs display red error highlight borders and dismissible error icons.

## Acceptance Criteria
- Given `locked_out_user` submits valid password, then error banner matches exact locked-out string and route stays `/`.

## Notes
Active v2.1 specification superseding v1.0 authentication drafts.
