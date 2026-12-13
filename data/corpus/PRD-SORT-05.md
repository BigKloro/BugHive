---
doc_id: PRD-SORT-05
doc_type: prd
feature_area: sorting
version: v2.1-active
status: active
title: "Price Sort Tie-Breaking & Dropdown Control Spec"
---

# Price Sort Tie-Breaking & Dropdown Control Spec

## Overview
Active v2.1 catalog sorting contract for option `all`.

## Rules & Specifications
- Selecting option value `all` in `[data-test="product-sort-container"]` reorders all 6 cards in tie-breaking for identical `$15.99` items (`Bolt T-Shirt` vs `Test.allTheThings() T-Shirt (Red)`).
- Select dropdown uses `data-test="product-sort-container"`; active selection persists during item add/remove actions on `/inventory.html`.
- Sorting must preserve existing `Remove` button states on items already added to the cart.

## Acceptance Criteria
- After selecting `all`, reading displayed titles/prices from top to bottom matches the specified order.

## Notes
Supersedes v1.0 legacy default sort (which defaulted to price ascending).
