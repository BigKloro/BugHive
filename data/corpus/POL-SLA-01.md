---
doc_id: POL-SLA-01
doc_type: policy
feature_area: sla
version: v2.1-active
status: active
title: "Login-to-Catalog Transition Latency SLA (<= 2000ms)"
---

# Login-to-Catalog Transition Latency SLA (<= 2000ms)

## Overview
Active operational SLA policy `POL-SLA-01`.

## Rules & Specifications
- Standard login transition from `/` to `/inventory.html` must complete within 2000ms (violated by `performance_glitch_user` at ~5000ms).

## Acceptance Criteria
- SLA compliance monitor enforces `POL-SLA-01` during automated runs.

## Notes
Active v2.1 SLA policy.
