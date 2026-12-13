---
doc_id: PRD-SORT-01
doc_type: prd
feature_area: sorting
version: v2.1-active
status: active
title: "Default Catalog Sort Order (Name A to Z)"
---

# Default Catalog Sort Order (Name A to Z)

## Overview
Active v2.1 catalog sorting contract for option `az`.

## Rules & Specifications
- Selecting option value `az` in `[data-test="product-sort-container"]` reorders all 6 cards in alphabetical ascending (`A` -> `Z`) by product title.
- Sauce Labs Backpack appears first and Test.allTheThings() T-Shirt (Red) appears last.
- Sorting must preserve existing `Remove` button states on items already added to the cart.

## Acceptance Criteria
- After selecting `az`, reading displayed titles/prices from top to bottom matches the specified order.

## Notes
Supersedes v1.0 legacy default sort (which defaulted to price ascending).
