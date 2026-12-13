---
doc_id: PRD-CHK-02
doc_type: prd
feature_area: checkout
version: v2.1-active
status: active
title: "Checkout Overview & Tax Calculation Spec"
---

# Checkout Overview & Tax Calculation Spec

## Overview
Active v2.1 checkout specification: Checkout Overview & Tax Calculation Spec.

## Rules & Specifications
- Sales tax MUST be calculated at 8.00% of item_total and rounded half-up to two decimals ($0.01); Total equals item_total + tax.
- Primary forward CTA on Step One is `[data-test="continue"]` (`Continue`); on Step Two it is `[data-test="finish"]` (`Finish`).

## Acceptance Criteria
- Step Two summary totals (`Item total`, `Tax`, `Total`) match arithmetic sum of cart line items plus 8.00% tax.

## Notes
Active v2.1 checkout rules superseding v1.0 5% tax and numeric-only postal drafts.
