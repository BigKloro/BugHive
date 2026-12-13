---
doc_id: PRD-SORT-03
doc_type: prd
feature_area: sorting
version: v2.1-active
status: active
title: "Ascending Price Sort (Low to High)"
---

# Ascending Price Sort (Low to High)

## Overview
Active v2.1 catalog sorting contract for option `lohi`.

## Rules & Specifications
- Selecting option value `lohi` in `[data-test="product-sort-container"]` reorders all 6 cards in numeric ascending by unit price (`$7.99` -> `$49.99`).
- Sauce Labs Onesie (`$7.99`) appears first and Sauce Labs Fleece Jacket (`$49.99`) appears last.
- Sorting must preserve existing `Remove` button states on items already added to the cart.

## Acceptance Criteria
- After selecting `lohi`, reading displayed titles/prices from top to bottom matches the specified order.

## Notes
Supersedes v1.0 legacy default sort (which defaulted to price ascending).
