---
doc_id: PRD-CHK-01
doc_type: prd
feature_area: checkout
version: v2.1-active
status: active
title: "Checkout Step One (`/checkout-step-one.html`) Form Contract"
---

# Checkout Step One (`/checkout-step-one.html`) Form Contract

## Overview
Active v2.1 checkout specification: Checkout Step One (`/checkout-step-one.html`) Form Contract.

## Rules & Specifications
- Requires First Name (`[data-test="firstName"]`), Last Name (`[data-test="lastName"]`), and Postal Code (`[data-test="postalCode"]`) before continuing.
- Primary forward CTA on Step One is `[data-test="continue"]` (`Continue`); on Step Two it is `[data-test="finish"]` (`Finish`).

## Acceptance Criteria
- Step Two summary totals (`Item total`, `Tax`, `Total`) match arithmetic sum of cart line items plus 8.00% tax.

## Notes
Active v2.1 checkout rules superseding v1.0 5% tax and numeric-only postal drafts.
