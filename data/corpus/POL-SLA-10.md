---
doc_id: POL-SLA-10
doc_type: policy
feature_area: sla
version: v2.1-active
status: active
title: "Multi-Agent Pipeline Partial Degradation SLA"
---

# Multi-Agent Pipeline Partial Degradation SLA

## Overview
Active operational SLA policy `POL-SLA-10`.

## Rules & Specifications
- Failure of 1 specialist QA worker must never abort sibling workers; system outputs 3/4 validated coverage with explicit gap flag.

## Acceptance Criteria
- SLA compliance monitor enforces `POL-SLA-10` during automated runs.

## Notes
Active v2.1 SLA policy.
