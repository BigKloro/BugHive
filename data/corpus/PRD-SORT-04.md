---
doc_id: PRD-SORT-04
doc_type: prd
feature_area: sorting
version: v2.1-active
status: active
title: "Descending Price Sort (High to Low)"
---

# Descending Price Sort (High to Low)

## Overview
Active v2.1 catalog sorting contract for option `hilo`.

## Rules & Specifications
- Selecting option value `hilo` in `[data-test="product-sort-container"]` reorders all 6 cards in numeric descending by unit price (`$49.99` -> `$7.99`).
- Sauce Labs Fleece Jacket (`$49.99`) appears first and Sauce Labs Onesie (`$7.99`) appears last.
- Sorting must preserve existing `Remove` button states on items already added to the cart.

## Acceptance Criteria
- After selecting `hilo`, reading displayed titles/prices from top to bottom matches the specified order.

## Notes
Supersedes v1.0 legacy default sort (which defaulted to price ascending).
