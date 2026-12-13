---
doc_id: PRD-INV-07
doc_type: prd
feature_area: inventory
version: v2.1-active
status: active
title: "Inventory Grid Layout & Six-Item Catalog Standard"
---

# Inventory Grid Layout & Six-Item Catalog Standard

## Overview
Defines the active storefront catalog structure and card element anatomy.

## Rules & Specifications
- The `/inventory.html` catalog displays exactly 6 active items in a responsive 2-column desktop grid.
- Every `.inventory_item` card contains a thumbnail image, linked item title, description, formatted USD price (`$XX.XX`), and an `Add to cart` / `Remove` toggle button.
- Multiple cards share identical visible button labels (`Add to cart`), requiring test agents to scope actions by parent card title or `data-test` attribute.

## Acceptance Criteria
- All 6 inventory cards render non-empty images with distinct product assets for `standard_user`.

## Notes
Active v2.1 catalog rules.
