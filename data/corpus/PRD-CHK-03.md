---
doc_id: PRD-CHK-03
doc_type: prd
feature_area: checkout
version: v2.1-active
status: active
title: "Checkout Step One Cancel vs Step Two Cancel Routing"
---

# Checkout Step One Cancel vs Step Two Cancel Routing

## Overview
Active v2.1 checkout specification: Checkout Step One Cancel vs Step Two Cancel Routing.

## Rules & Specifications
- Cancel on Step One returns to `/cart.html`; Cancel on Step Two (`/checkout-step-two.html`) returns to `/inventory.html` while keeping cart items.
- Primary forward CTA on Step One is `[data-test="continue"]` (`Continue`); on Step Two it is `[data-test="finish"]` (`Finish`).

## Acceptance Criteria
- Step Two summary totals (`Item total`, `Tax`, `Total`) match arithmetic sum of cart line items plus 8.00% tax.

## Notes
Active v2.1 checkout rules superseding v1.0 5% tax and numeric-only postal drafts.
