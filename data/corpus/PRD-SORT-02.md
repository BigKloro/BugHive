---
doc_id: PRD-SORT-02
doc_type: prd
feature_area: sorting
version: v2.1-active
status: active
title: "Reverse Alphabetical Sort (Name Z to A)"
---

# Reverse Alphabetical Sort (Name Z to A)

## Overview
Active v2.1 catalog sorting contract for option `za`.

## Rules & Specifications
- Selecting option value `za` in `[data-test="product-sort-container"]` reorders all 6 cards in alphabetical descending (`Z` -> `A`) by product title.
- Test.allTheThings() T-Shirt (Red) appears first and Sauce Labs Backpack appears last.
- Sorting must preserve existing `Remove` button states on items already added to the cart.

## Acceptance Criteria
- After selecting `za`, reading displayed titles/prices from top to bottom matches the specified order.

## Notes
Supersedes v1.0 legacy default sort (which defaulted to price ascending).
