---
doc_id: PRD-CHK-05
doc_type: prd
feature_area: checkout
version: v2.1-active
status: active
title: "Payment & Shipping Display Metadata on Step Two"
---

# Payment & Shipping Display Metadata on Step Two

## Overview
Active v2.1 checkout specification: Payment & Shipping Display Metadata on Step Two.

## Rules & Specifications
- Displays static reference values `SauceCard #31337` for Payment Information and `Free Pony Express Delivery!` for Shipping Information.
- Primary forward CTA on Step One is `[data-test="continue"]` (`Continue`); on Step Two it is `[data-test="finish"]` (`Finish`).

## Acceptance Criteria
- Step Two summary totals (`Item total`, `Tax`, `Total`) match arithmetic sum of cart line items plus 8.00% tax.

## Notes
Active v2.1 checkout rules superseding v1.0 5% tax and numeric-only postal drafts.
