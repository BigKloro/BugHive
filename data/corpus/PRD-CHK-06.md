---
doc_id: PRD-CHK-06
doc_type: prd
feature_area: checkout
version: v2.1-active
status: active
title: "Empty Cart Checkout Guardrails & Current Behavior"
---

# Empty Cart Checkout Guardrails & Current Behavior

## Overview
Active v2.1 checkout specification: Empty Cart Checkout Guardrails & Current Behavior.

## Rules & Specifications
- Documents current storefront behavior when navigating to checkout with zero items and expected audit warning criteria.
- Primary forward CTA on Step One is `[data-test="continue"]` (`Continue`); on Step Two it is `[data-test="finish"]` (`Finish`).

## Acceptance Criteria
- Step Two summary totals (`Item total`, `Tax`, `Total`) match arithmetic sum of cart line items plus 8.00% tax.

## Notes
Active v2.1 checkout rules superseding v1.0 5% tax and numeric-only postal drafts.
