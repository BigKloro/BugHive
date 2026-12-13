---
doc_id: BUG-HIST-09
doc_type: bug_ticket
feature_area: auth
version: v2.1-active
status: active
title: "Bug Ticket BUG-HIST-09 (performance_glitch_user): Login transition exceeds 2000ms SLA (~5000ms stall)"
---

# Bug Ticket BUG-HIST-09 (performance_glitch_user): Login transition exceeds 2000ms SLA (~5000ms stall)

## Overview
QA defect ticket `BUG-HIST-09` affecting persona `performance_glitch_user` (state: `open`).

## Rules & Specifications
- Ticket ID: `BUG-HIST-09` | Persona: `performance_glitch_user` | Resolution Status: `open`.
- Authenticating as `performance_glitch_user` introduces an artificial ~5 second delay before `/inventory.html` loads.

## Acceptance Criteria
- Regression verification for `BUG-HIST-09` reproduces or confirms `open` status on `performance_glitch_user`.

## Notes
Synthetic QA defect archive.
