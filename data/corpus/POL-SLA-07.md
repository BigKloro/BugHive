---
doc_id: POL-SLA-07
doc_type: policy
feature_area: sla
version: v2.1-active
status: active
title: "Browser Agent Loop Detection Threshold (3 Repeats)"
---

# Browser Agent Loop Detection Threshold (3 Repeats)

## Overview
Active operational SLA policy `POL-SLA-07`.

## Rules & Specifications
- Identical `(url, dom_hash, action)` states repeated 3 times must abort cleanly as `agent_blocked`.

## Acceptance Criteria
- SLA compliance monitor enforces `POL-SLA-07` during automated runs.

## Notes
Active v2.1 SLA policy.
