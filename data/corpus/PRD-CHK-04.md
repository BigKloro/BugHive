---
doc_id: PRD-CHK-04
doc_type: prd
feature_area: checkout
version: v2.1-active
status: active
title: "Postal Code Format Flexibility Policy (Alphanumeric Allowed)"
---

# Postal Code Format Flexibility Policy (Alphanumeric Allowed)

## Overview
Active v2.1 checkout specification: Postal Code Format Flexibility Policy (Alphanumeric Allowed).

## Rules & Specifications
- Active v2.1 accepts alphanumeric postal codes (US ZIP, Canadian, UK formats); legacy v1.0 5-digit numeric restriction is deprecated.
- Primary forward CTA on Step One is `[data-test="continue"]` (`Continue`); on Step Two it is `[data-test="finish"]` (`Finish`).

## Acceptance Criteria
- Step Two summary totals (`Item total`, `Tax`, `Total`) match arithmetic sum of cart line items plus 8.00% tax.

## Notes
Active v2.1 checkout rules superseding v1.0 5% tax and numeric-only postal drafts.
