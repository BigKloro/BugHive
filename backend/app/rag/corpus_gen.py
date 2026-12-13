"""Deterministic generator for 200 synthetic SwagLabs QA documents and 100 eval questions.

Zero proprietary or external internship data is used; all artifacts model public
SwagLabs (saucedemo.com) ecommerce QA workflows with stratified lexical traps,
semantic paraphrases, and deprecated-vs-active version distractors.
"""

from __future__ import annotations

import shutil
from dataclasses import dataclass
from pathlib import Path

from app.core.config import get_settings


@dataclass(frozen=True)
class SyntheticDoc:
    """In-memory representation of a synthetic SwagLabs QA specification document."""

    doc_id: str
    doc_type: str
    feature_area: str
    version: str
    status: str
    title: str
    overview: str
    rules: list[str]
    acceptance_criteria: list[str]
    notes: str

    def to_markdown(self) -> str:
        rules_md = "\n".join(f"- {rule}" for rule in self.rules)
        ac_md = "\n".join(f"- {ac}" for ac in self.acceptance_criteria)
        return (
            "---\n"
            f"doc_id: {self.doc_id}\n"
            f"doc_type: {self.doc_type}\n"
            f"feature_area: {self.feature_area}\n"
            f"version: {self.version}\n"
            f"status: {self.status}\n"
            f'title: "{self.title}"\n'
            "---\n\n"
            f"# {self.title}\n\n"
            f"## Overview\n{self.overview}\n\n"
            f"## Rules & Specifications\n{rules_md}\n\n"
            f"## Acceptance Criteria\n{ac_md}\n\n"
            f"## Notes\n{self.notes}\n"
        )


def _build_prds() -> list[SyntheticDoc]:
    """Build 35 Feature PRDs across Auth, Inventory, Sorting, Cart, Checkout, Order."""
    prds: list[SyntheticDoc] = []

    auth_specs = [
        (
            "PRD-AUTH-01",
            "Standard User Authentication & Redirect Flow",
            "Defines the active login workflow on `/` for active storefront shoppers.",
            [
                "Users authenticate via `#user-name` (`data-test=\"username\"`) and `#password` (`data-test=\"password\"`) before submitting `#login-button`.",
                "Valid `standard_user` credentials redirect immediately to `/inventory.html` with HTTP 200 client route transition.",
                "Session state is persisted in the `session-username` browser cookie for subsequent catalog and cart routes.",
            ],
            [
                "Given valid `standard_user` credentials, when Login is clicked, then URL changes to `/inventory.html` within 2000ms.",
                "Given successful authentication, the header displays `Swag Labs` and the inventory container is visible.",
            ],
        ),
        (
            "PRD-AUTH-02",
            "Locked Out Account Access Denial Policy",
            "Specifies authentication blocking for suspended or locked user accounts.",
            [
                "The `locked_out_user` account must never gain access to `/inventory.html` or receive a `session-username` cookie.",
                "On login submission, the page remains at `/` and displays `Epic sadface: Sorry, this user has been locked out.` inside `[data-test=\"error\"]`.",
                "Username and password inputs display red error highlight borders and dismissible error icons.",
            ],
            [
                "Given `locked_out_user` submits valid password, then error banner matches exact locked-out string and route stays `/`.",
            ],
        ),
        (
            "PRD-AUTH-03",
            "Credential Input Required Field Validation",
            "Governs missing username or missing password submissions on the login screen.",
            [
                "Submitting with an empty username field renders `Epic sadface: Username is required` even if password is populated.",
                "Submitting with a non-empty username and empty password renders `Epic sadface: Password is required`.",
                "Clicking the error dismiss button (`[data-test=\"error-button\"]`) clears the alert banner.",
            ],
            [
                "Given blank username, clicking Login shows `Username is required` without making a session transition.",
            ],
        ),
        (
            "PRD-AUTH-04",
            "Invalid Username and Password Rejection",
            "Defines error feedback when non-matching credentials are supplied.",
            [
                "Any unrecognized username/password pair renders `Epic sadface: Username and password do not match any user in this service`.",
                "Existing password text is masked with `type=\"password\"` at all times.",
            ],
            [
                "Given unknown credentials, no session cookie is created and the generic mismatch banner appears.",
            ],
        ),
        (
            "PRD-AUTH-05",
            "Multi-Persona QA Test Accounts Specification",
            "Documents built-in storefront test personas used to surface functional, latency, and visual defects.",
            [
                "`standard_user` represents baseline healthy storefront behavior across catalog, cart, and checkout.",
                "`problem_user` exhibits deliberate UI defects including duplicate dog imagery, non-functional detail-page Remove, broken sorting, and Last Name input overwrite.",
                "`error_user` triggers unhandled client errors on specific catalog/checkout actions such as the Checkout Finish button.",
                "`performance_glitch_user` introduces an intentional ~5000ms delay during login and catalog navigation.",
                "`visual_user` introduces CSS layout alignment regressions for visual QA validation.",
            ],
            [
                "QA automation suites must parameterize persona names rather than hardcoding raw credentials in test descriptions.",
            ],
        ),
        (
            "PRD-AUTH-06",
            "Navigation Drawer Logout & Session Termination",
            "Defines user logout mechanics from the global burger menu.",
            [
                "Opening `#react-burger-menu-btn` reveals `#logout_sidebar_link` (`data-test=\"logout-sidebar-link\"`).",
                "Clicking Logout clears the `session-username` cookie and redirects the browser to `/`.",
                "Cart contents stored in `localStorage` under `cart-contents` are preserved only until Reset App State or a fresh session clears them, while authenticated routes become inaccessible.",
            ],
            [
                "After clicking Logout, navigating back to `/inventory.html` redirects to `/` with an unauthenticated access error.",
            ],
        ),
    ]
    for doc_id, title, ov, rules, ac in auth_specs:
        prds.append(
            SyntheticDoc(
                doc_id=doc_id,
                doc_type="prd",
                feature_area="auth",
                version="v2.1-active",
                status="active",
                title=title,
                overview=ov,
                rules=rules,
                acceptance_criteria=ac,
                notes="Active v2.1 specification superseding v1.0 authentication drafts.",
            )
        )

    catalog_items = [
        ("PRD-INV-01", "Sauce Labs Backpack", "$29.99", "carry.allTheThings() with the sleek, streamlined Sly Pack.", "add-to-cart-sauce-labs-backpack"),
        ("PRD-INV-02", "Sauce Labs Bike Light", "$9.99", "A red light isn't the desired state in testing but it sure helps when riding your bike at night.", "add-to-cart-sauce-labs-bike-light"),
        ("PRD-INV-03", "Sauce Labs Bolt T-Shirt", "$15.99", "Get your testing superhero on with the Sauce Labs bolt T-shirt.", "add-to-cart-sauce-labs-bolt-t-shirt"),
        ("PRD-INV-04", "Sauce Labs Fleece Jacket", "$49.99", "It's not every day that you come across a midweight quarter-zip fleece jacket.", "add-to-cart-sauce-labs-fleece-jacket"),
        ("PRD-INV-05", "Sauce Labs Onesie", "$7.99", "Rib snap infant onesie for the junior automation engineer in development.", "add-to-cart-sauce-labs-onesie"),
        ("PRD-INV-06", "Test.allTheThings() T-Shirt (Red)", "$15.99", "This classic Sauce Labs t-shirt is perfect to wear when cozying up to your keyboard.", "add-to-cart-test.allthethings()-t-shirt-(red)"),
    ]
    for doc_id, name, price, desc, data_test in catalog_items:
        prds.append(
            SyntheticDoc(
                doc_id=doc_id,
                doc_type="prd",
                feature_area="inventory",
                version="v2.1-active",
                status="active",
                title=f"Catalog SKU Specification: {name}",
                overview=f"Active SKU metadata, pricing, and cart button contract for `{name}` on `/inventory.html`.",
                rules=[
                    f"Display title must exactly equal `{name}` and unit price must display `{price}`.",
                    f"Product description summary: `{desc}`",
                    f"Initial CTA selector uses `data-test=\"{data_test}\"` labeled `Add to cart`.",
                    "Clicking `Add to cart` immediately toggles the card button to `Remove` and increments the cart badge by 1.",
                ],
                acceptance_criteria=[
                    f"`{name}` renders a unique product image matching the SKU and navigates to `/inventory-item.html` when its title or image is clicked.",
                ],
                notes="Catalog currently maintains exactly 6 active SKUs in v2.1.",
            )
        )

    prds.append(
        SyntheticDoc(
            doc_id="PRD-INV-07",
            doc_type="prd",
            feature_area="inventory",
            version="v2.1-active",
            status="active",
            title="Inventory Grid Layout & Six-Item Catalog Standard",
            overview="Defines the active storefront catalog structure and card element anatomy.",
            rules=[
                "The `/inventory.html` catalog displays exactly 6 active items in a responsive 2-column desktop grid.",
                "Every `.inventory_item` card contains a thumbnail image, linked item title, description, formatted USD price (`$XX.XX`), and an `Add to cart` / `Remove` toggle button.",
                "Multiple cards share identical visible button labels (`Add to cart`), requiring test agents to scope actions by parent card title or `data-test` attribute.",
            ],
            acceptance_criteria=[
                "All 6 inventory cards render non-empty images with distinct product assets for `standard_user`.",
            ],
            notes="Active v2.1 catalog rules.",
        )
    )
    prds.append(
        SyntheticDoc(
            doc_id="PRD-INV-08",
            doc_type="prd",
            feature_area="inventory",
            version="v2.1-active",
            status="active",
            title="Product Detail Page Navigation & Back-to-Products Contract",
            overview="Governs `/inventory-item.html?id=<n>` detail screen rendering and return navigation.",
            rules=[
                "Clicking either the product title link or thumbnail opens `/inventory-item.html?id=<n>` showing full-size image, title, description, price, and cart toggle.",
                "Clicking `Remove` on the product detail page must revert the button to `Add to cart` and decrement the cart badge.",
                "Clicking `[data-test=\"back-to-products\"]` (`Back to products`) returns to `/inventory.html` without losing active sort or cart state (unless navigated freshly).",
            ],
            acceptance_criteria=[
                "Adding or removing an item on the detail view synchronizes immediately with the header shopping cart badge.",
            ],
            notes="Known defect target for `problem_user` where detail-page Remove button fails to decrement cart.",
        )
    )

    sort_specs = [
        ("PRD-SORT-01", "Default Catalog Sort Order (Name A to Z)", "az", "alphabetical ascending (`A` -> `Z`) by product title", "Sauce Labs Backpack appears first and Test.allTheThings() T-Shirt (Red) appears last."),
        ("PRD-SORT-02", "Reverse Alphabetical Sort (Name Z to A)", "za", "alphabetical descending (`Z` -> `A`) by product title", "Test.allTheThings() T-Shirt (Red) appears first and Sauce Labs Backpack appears last."),
        ("PRD-SORT-03", "Ascending Price Sort (Low to High)", "lohi", "numeric ascending by unit price (`$7.99` -> `$49.99`)", "Sauce Labs Onesie (`$7.99`) appears first and Sauce Labs Fleece Jacket (`$49.99`) appears last."),
        ("PRD-SORT-04", "Descending Price Sort (High to Low)", "hilo", "numeric descending by unit price (`$49.99` -> `$7.99`)", "Sauce Labs Fleece Jacket (`$49.99`) appears first and Sauce Labs Onesie (`$7.99`) appears last."),
        ("PRD-SORT-05", "Price Sort Tie-Breaking & Dropdown Control Spec", "all", "tie-breaking for identical `$15.99` items (`Bolt T-Shirt` vs `Test.allTheThings() T-Shirt (Red)`)", "Select dropdown uses `data-test=\"product-sort-container\"`; active selection persists during item add/remove actions on `/inventory.html`."),
    ]
    for doc_id, title, code, behavior, detail in sort_specs:
        prds.append(
            SyntheticDoc(
                doc_id=doc_id,
                doc_type="prd",
                feature_area="sorting",
                version="v2.1-active",
                status="active",
                title=title,
                overview=f"Active v2.1 catalog sorting contract for option `{code}`.",
                rules=[
                    f"Selecting option value `{code}` in `[data-test=\"product-sort-container\"]` reorders all 6 cards in {behavior}.",
                    detail,
                    "Sorting must preserve existing `Remove` button states on items already added to the cart.",
                ],
                acceptance_criteria=[
                    f"After selecting `{code}`, reading displayed titles/prices from top to bottom matches the specified order.",
                ],
                notes="Supersedes v1.0 legacy default sort (which defaulted to price ascending).",
            )
        )

    cart_specs = [
        ("PRD-CART-01", "Shopping Cart Badge Counter & Visibility Rules", "Header cart badge (`[data-test=\"shopping-cart-badge\"]`) must reflect total unique SKUs in cart (1..6) and vanish from the DOM when count is 0."),
        ("PRD-CART-02", "Cart Capacity & Quantity Model (Unlimited SKUs, Qty=1)", "Active v2.1 allows adding all 6 catalog SKUs simultaneously with fixed quantity `1` per SKU; legacy v1.0 3-item cap is retired."),
        ("PRD-CART-03", "Cart Page (`/cart.html`) Line-Item Rendering", "Displays quantity (`1`), linked title, description, formatted unit price, and per-item `Remove` button."),
        ("PRD-CART-04", "Removing Items Across Catalog, Detail, and Cart Views", "Clicking `Remove` on any view immediately updates `cart-contents` storage, decrements the header badge, and restores `Add to cart` on catalog/detail pages."),
        ("PRD-CART-05", "Continue Shopping Navigation Behavior", "Clicking `[data-test=\"continue-shopping\"]` on `/cart.html` returns the user to `/inventory.html` with existing cart items intact."),
        ("PRD-CART-06", "Reset App State Side-Effect Contract", "Clicking `#reset_sidebar_link` empties `cart-contents`, removes the header cart badge, and resets catalog state without logging out."),
    ]
    for doc_id, title, rule in cart_specs:
        prds.append(
            SyntheticDoc(
                doc_id=doc_id,
                doc_type="prd",
                feature_area="cart",
                version="v2.1-active",
                status="active",
                title=title,
                overview=f"Active v2.1 cart specification for {title.lower()}.",
                rules=[
                    rule,
                    "Cart state is synchronized with `window.localStorage['cart-contents']` across route transitions.",
                ],
                acceptance_criteria=[
                    "Badge count equals exact count of `.cart_item` rows displayed on `/cart.html`.",
                ],
                notes="Active v2.1 cart specification.",
            )
        )

    chk_specs = [
        ("PRD-CHK-01", "Checkout Step One (`/checkout-step-one.html`) Form Contract", "Requires First Name (`[data-test=\"firstName\"]`), Last Name (`[data-test=\"lastName\"]`), and Postal Code (`[data-test=\"postalCode\"]`) before continuing."),
        ("PRD-CHK-02", "Checkout Overview & Tax Calculation Spec", "Sales tax MUST be calculated at 8.00% of item_total and rounded half-up to two decimals ($0.01); Total equals item_total + tax."),
        ("PRD-CHK-03", "Checkout Step One Cancel vs Step Two Cancel Routing", "Cancel on Step One returns to `/cart.html`; Cancel on Step Two (`/checkout-step-two.html`) returns to `/inventory.html` while keeping cart items."),
        ("PRD-CHK-04", "Postal Code Format Flexibility Policy (Alphanumeric Allowed)", "Active v2.1 accepts alphanumeric postal codes (US ZIP, Canadian, UK formats); legacy v1.0 5-digit numeric restriction is deprecated."),
        ("PRD-CHK-05", "Payment & Shipping Display Metadata on Step Two", "Displays static reference values `SauceCard #31337` for Payment Information and `Free Pony Express Delivery!` for Shipping Information."),
        ("PRD-CHK-06", "Empty Cart Checkout Guardrails & Current Behavior", "Documents current storefront behavior when navigating to checkout with zero items and expected audit warning criteria."),
    ]
    for doc_id, title, rule in chk_specs:
        prds.append(
            SyntheticDoc(
                doc_id=doc_id,
                doc_type="prd",
                feature_area="checkout",
                version="v2.1-active",
                status="active",
                title=title,
                overview=f"Active v2.1 checkout specification: {title}.",
                rules=[
                    rule,
                    "Primary forward CTA on Step One is `[data-test=\"continue\"]` (`Continue`); on Step Two it is `[data-test=\"finish\"]` (`Finish`).",
                ],
                acceptance_criteria=[
                    "Step Two summary totals (`Item total`, `Tax`, `Total`) match arithmetic sum of cart line items plus 8.00% tax.",
                ],
                notes="Active v2.1 checkout rules superseding v1.0 5% tax and numeric-only postal drafts.",
            )
        )

    ord_specs = [
        ("PRD-ORD-01", "Order Complete Screen (`/checkout-complete.html`) Confirmation", "Displays pony express checkmark graphic, heading `Thank you for your order!`, and dispatch notice."),
        ("PRD-ORD-02", "Post-Checkout Cart Clearance Guarantee", "Completing checkout via Finish must immediately clear `cart-contents` and remove the header cart badge."),
        ("PRD-ORD-03", "Back Home Navigation from Order Complete", "Clicking `[data-test=\"back-to-products\"]` (`Back Home`) navigates to `/inventory.html` with an empty cart."),
        ("PRD-ORD-04", "Order Complete Direct Access Guard", "Navigating directly to `/checkout-complete.html` without a valid session redirects to `/` with auth error."),
    ]
    for doc_id, title, rule in ord_specs:
        prds.append(
            SyntheticDoc(
                doc_id=doc_id,
                doc_type="prd",
                feature_area="order",
                version="v2.1-active",
                status="active",
                title=title,
                overview=f"Active v2.1 order completion specification: {title}.",
                rules=[rule],
                acceptance_criteria=["Confirmation headline and empty cart badge are both verified on completion."],
                notes="Active v2.1 order spec.",
            )
        )

    assert len(prds) == 35, f"Expected 35 PRDs, got {len(prds)}"
    return prds


def _build_user_stories() -> list[SyntheticDoc]:
    """Build 60 granular User Stories & Gherkin Acceptance Criteria."""
    areas = [
        ("auth", "Login & Session", [
            ("Authenticate standard shopper", "Given the user is on `/`", "When valid standard_user credentials are entered", "Then the catalog loads at `/inventory.html`"),
            ("Block locked account", "Given the user enters locked_out_user", "When Login is clicked", "Then the locked-out error banner displays"),
            ("Dismiss login error banner", "Given an auth error banner is visible", "When the X close button is clicked", "Then the error container disappears"),
            ("Require username first", "Given both login fields are empty", "When Login is clicked", "Then Username is required appears"),
            ("Require password when username set", "Given only username is entered", "When Login is clicked", "Then Password is required appears"),
            ("Reject invalid password", "Given standard_user with wrong password", "When Login is clicked", "Then credential mismatch error displays"),
            ("Logout from inventory", "Given an authenticated user on catalog", "When burger menu -> Logout is clicked", "Then session terminates and `/` loads"),
            ("Logout from cart page", "Given an authenticated user on `/cart.html`", "When burger menu -> Logout is clicked", "Then user returns to `/`"),
            ("Mask password characters", "Given user types into password input", "When inspecting input attributes", "Then type equals password"),
            ("Verify About external link", "Given burger menu is open", "When inspecting About link", "Then href points to saucelabs.com"),
        ]),
        ("inventory", "Product Catalog & Detail", [
            ("Add backpack from catalog", "Given empty cart on `/inventory.html`", "When Backpack Add to cart is clicked", "Then badge shows 1 and button reads Remove"),
            ("Add all six products", "Given empty cart on `/inventory.html`", "When all 6 Add to cart buttons are clicked", "Then badge shows 6"),
            ("Remove item from catalog card", "Given Backpack is in cart", "When Remove is clicked on catalog card", "Then button reverts to Add to cart and badge hides"),
            ("Open detail page via title", "Given user is on `/inventory.html`", "When Bike Light title is clicked", "Then `/inventory-item.html` renders Bike Light details"),
            ("Open detail page via image", "Given user is on `/inventory.html`", "When Fleece Jacket image is clicked", "Then `/inventory-item.html` renders Fleece Jacket"),
            ("Add item from detail page", "Given user is on Onesie detail page", "When Add to cart is clicked", "Then badge increments and Back to products preserves it"),
            ("Remove item from detail page", "Given Backpack is in cart on detail page", "When Remove is clicked", "Then badge decrements and button reads Add to cart"),
            ("Return to catalog from detail", "Given user is on detail page", "When Back to products is clicked", "Then `/inventory.html` loads cleanly"),
            ("Verify unique product images", "Given standard_user on catalog", "When all 6 product images load", "Then none share the problem_user dog asset"),
            ("Verify catalog price formatting", "Given user views catalog", "When inspecting item prices", "Then all prices use USD `$` prefix with two decimals"),
        ]),
        ("sorting", "Catalog Sorting", [
            ("Default sort A to Z", "Given fresh login on `/inventory.html`", "When reading product titles", "Then titles are sorted alphabetically ascending"),
            ("Sort Z to A", "Given catalog is loaded", "When za is selected in sort dropdown", "Then Test.allTheThings() T-Shirt (Red) is first"),
            ("Sort price low to high", "Given catalog is loaded", "When lohi is selected", "Then Sauce Labs Onesie ($7.99) is first"),
            ("Sort price high to low", "Given catalog is loaded", "When hilo is selected", "Then Sauce Labs Fleece Jacket ($49.99) is first"),
            ("Keep cart state after sort", "Given Backpack is already in cart", "When user sorts by hilo", "Then Backpack still displays Remove"),
            ("Tie-break $15.99 items asc", "Given lohi sort is active", "When comparing the two $15.99 shirts", "Then both stay adjacent between $9.99 and $29.99"),
            ("Switch sort back to az", "Given hilo sort is active", "When az is selected", "Then Sauce Labs Backpack returns to top"),
            ("Verify dropdown accessible label", "Given catalog header", "When inspecting active option indicator", "Then active option label updates to match selection"),
            ("Detect broken sort on problem_user", "Given problem_user on catalog", "When selecting hilo sort", "Then order fails to update, proving a defect"),
            ("Confirm sort reset on page reload", "Given user changed sort to za", "When page reloads `/inventory.html`", "Then default az order applies on fresh mount"),
        ]),
        ("cart", "Shopping Cart", [
            ("Navigate to cart via header icon", "Given items added to cart", "When shopping cart icon is clicked", "Then `/cart.html` opens with matching rows"),
            ("Open empty cart", "Given 0 items in cart", "When shopping cart icon is clicked", "Then `/cart.html` renders with 0 item rows"),
            ("Remove one item on cart page", "Given 2 items in `/cart.html`", "When Remove is clicked for one item", "Then 1 row remains and badge shows 1"),
            ("Remove last item on cart page", "Given 1 item in `/cart.html`", "When Remove is clicked", "Then cart list is empty and badge disappears"),
            ("Continue shopping retains items", "Given 2 items in `/cart.html`", "When Continue Shopping is clicked", "Then `/inventory.html` opens with badge 2"),
            ("Inspect item link inside cart", "Given Backpack is in `/cart.html`", "When Backpack link is clicked", "Then detail page opens for Backpack"),
            ("Persist cart across All Items menu", "Given 3 items in cart on checkout", "When menu -> All Items is clicked", "Then badge remains 3 on `/inventory.html`"),
            ("Reset App State clears cart", "Given 2 items in cart", "When menu -> Reset App State is clicked", "Then badge disappears immediately"),
            ("Verify fixed quantity 1 display", "Given item added to cart", "When viewing `/cart.html`", "Then quantity box shows `1`"),
            ("Detect cart item price parity", "Given item price on catalog is $29.99", "When viewed in `/cart.html`", "Then price also reads $29.99"),
        ]),
        ("checkout", "Checkout & Calculation", [
            ("Start checkout from cart", "Given 1+ items in `/cart.html`", "When Checkout button is clicked", "Then `/checkout-step-one.html` opens"),
            ("Block blank First Name", "Given Step One with empty First Name", "When Continue is clicked", "Then Error: First Name is required displays"),
            ("Block blank Last Name", "Given First Name set and Last Name blank", "When Continue is clicked", "Then Error: Last Name is required displays"),
            ("Block blank Postal Code", "Given First and Last Name set, Postal blank", "When Continue is clicked", "Then Error: Postal Code is required displays"),
            ("Accept alphanumeric Postal Code", "Given valid names and postal `M5V 2T6`", "When Continue is clicked", "Then `/checkout-step-two.html` opens"),
            ("Cancel Step One returns to cart", "Given user on Step One", "When Cancel is clicked", "Then `/cart.html` loads with items preserved"),
            ("Cancel Step Two returns to catalog", "Given user on Step Two", "When Cancel is clicked", "Then `/inventory.html` loads with badge preserved"),
            ("Calculate tax for single Backpack", "Given $29.99 Backpack in Step Two", "When reviewing summary", "Then Item total is $29.99, Tax is $2.40, Total is $32.39"),
            ("Calculate tax for multi-item cart", "Given Backpack ($29.99) + Bike Light ($9.99)", "When reviewing summary", "Then Item total is $39.98, Tax is $3.20, Total is $43.18"),
            ("Detect Last Name overwrite bug", "Given problem_user on Step One", "When typing Last Name", "Then First Name field gets overwritten, catching defect"),
        ]),
        ("order", "Order Completion & Guards", [
            ("Complete full purchase", "Given valid Step Two summary", "When Finish is clicked", "Then `/checkout-complete.html` displays Thank you"),
            ("Clear cart badge on Finish", "Given 2 items before Finish", "When Finish succeeds", "Then header cart badge disappears"),
            ("Navigate Back Home after order", "Given user is on `/checkout-complete.html`", "When Back Home is clicked", "Then `/inventory.html` loads with empty cart"),
            ("Detect error_user Finish failure", "Given error_user on Step Two", "When Finish is clicked", "Then checkout fails to advance to `/checkout-complete.html`"),
            ("Reject unauthenticated inventory access", "Given logged-out browser", "When visiting `/inventory.html`", "Then app redirects to `/` with auth error"),
            ("Reject unauthenticated cart access", "Given logged-out browser", "When visiting `/cart.html`", "Then app redirects to `/` with auth error"),
            ("Reject unauthenticated Step One access", "Given logged-out browser", "When visiting `/checkout-step-one.html`", "Then app redirects to `/`"),
            ("Reject unauthenticated Step Two access", "Given logged-out browser", "When visiting `/checkout-step-two.html`", "Then app redirects to `/`"),
            ("Reject unauthenticated complete access", "Given logged-out browser", "When visiting `/checkout-complete.html`", "Then app redirects to `/`"),
            ("Verify footer social link targets", "Given user scrolls to storefront footer", "When inspecting social links", "Then Twitter, Facebook, and LinkedIn links appear"),
        ]),
    ]

    stories: list[SyntheticDoc] = []
    idx = 1
    for area, area_label, items in areas:
        for short_title, given, when, then in items:
            doc_id = f"US-{idx:02d}"
            stories.append(
                SyntheticDoc(
                    doc_id=doc_id,
                    doc_type="user_story",
                    feature_area=area,
                    version="v2.1-active",
                    status="active",
                    title=f"{area_label}: {short_title}",
                    overview=f"User story {doc_id} covering {short_title.lower()} in the {area_label} module.",
                    rules=[
                        f"Applies to active SwagLabs v2.1 `{area}` flow.",
                        "All assertions must rely on visible DOM states and observable URL transitions.",
                    ],
                    acceptance_criteria=[
                        f"{given}, {when}, {then}.",
                    ],
                    notes=f"Linked QA dimension: {area}.",
                )
            )
            idx += 1

    assert len(stories) == 60, f"Expected 60 stories, got {len(stories)}"
    return stories


def _build_validation_matrices() -> list[SyntheticDoc]:
    """Build 35 Validation & Error Copy Matrices with distinct error codes and selectors."""
    matrices_data = [
        ("auth", "SWAG-ERR-101", "data-test=\"username\"", "Epic sadface: Username is required", "Empty username on login submission"),
        ("auth", "SWAG-ERR-102", "data-test=\"password\"", "Epic sadface: Password is required", "Empty password with non-empty username on login submission"),
        ("auth", "SWAG-ERR-103", "data-test=\"error\"", "Epic sadface: Sorry, this user has been locked out.", "Login attempted by locked_out_user"),
        ("auth", "SWAG-ERR-104", "data-test=\"error\"", "Epic sadface: Username and password do not match any user in this service", "Invalid credentials supplied at login"),
        ("auth", "SWAG-ERR-105", "data-test=\"error-button\"", "Dismiss login error alert", "Clicking X button inside login error container clears error state"),
        ("auth", "SWAG-ERR-106", "data-test=\"login-button\"", "Submit authentication form", "Primary login trigger `#login-button` validation contract"),
        ("auth", "SWAG-ERR-107", "data-test=\"logout-sidebar-link\"", "Terminate active user session", "Sidebar logout control clears session-username cookie"),
        ("auth", "SWAG-ERR-108", "data-test=\"error\"", "Epic sadface: You can only access '/inventory.html' when you are logged in.", "Direct unauthenticated GET to /inventory.html"),
        ("auth", "SWAG-ERR-109", "data-test=\"error\"", "Epic sadface: You can only access '/cart.html' when you are logged in.", "Direct unauthenticated GET to /cart.html"),
        ("auth", "SWAG-ERR-110", "data-test=\"error\"", "Epic sadface: You can only access '/checkout-step-one.html' when you are logged in.", "Direct unauthenticated GET to /checkout-step-one.html"),
        ("auth", "SWAG-ERR-111", "data-test=\"error\"", "Epic sadface: You can only access '/checkout-step-two.html' when you are logged in.", "Direct unauthenticated GET to /checkout-step-two.html"),
        ("auth", "SWAG-ERR-112", "data-test=\"error\"", "Epic sadface: You can only access '/checkout-complete.html' when you are logged in.", "Direct unauthenticated GET to /checkout-complete.html"),
        ("checkout", "SWAG-ERR-113", "data-test=\"firstName\"", "Error: First Name is required", "Blank firstName input on Checkout Step One continue"),
        ("checkout", "SWAG-ERR-114", "data-test=\"lastName\"", "Error: Last Name is required", "Blank lastName input when firstName is filled on Step One"),
        ("checkout", "SWAG-ERR-115", "data-test=\"postalCode\"", "Error: Postal Code is required", "Blank postalCode input when firstName and lastName are filled"),
        ("checkout", "SWAG-ERR-116", "data-test=\"continue\"", "Advance Step One form", "Step One Continue button validation trigger"),
        ("checkout", "SWAG-ERR-117", "data-test=\"cancel\"", "Abort checkout step", "Cancel button routing on Step One and Step Two"),
        ("checkout", "SWAG-ERR-118", "data-test=\"finish\"", "Finalize purchase order", "Step Two Finish button submission contract"),
        ("checkout", "SWAG-ERR-119", "data-test=\"subtotal-label\"", "Item total format validation", "Displays `Item total: $XX.XX` matching sum of items"),
        ("checkout", "SWAG-ERR-120", "data-test=\"tax-label\"", "Sales tax 8% format validation", "Displays `Tax: $X.XX` at 8.00% rounded to cents"),
        ("checkout", "SWAG-ERR-121", "data-test=\"total-label\"", "Grand total format validation", "Displays `Total: $XX.XX` equal to subtotal + tax"),
        ("checkout", "SWAG-ERR-122", "data-test=\"payment-info-value\"", "Static payment reference", "Must display `SauceCard #31337` on Step Two"),
        ("checkout", "SWAG-ERR-123", "data-test=\"shipping-info-value\"", "Static shipping carrier notice", "Must display `Free Pony Express Delivery!` on Step Two"),
        ("cart", "SWAG-ERR-124", "data-test=\"shopping-cart-badge\"", "Cart badge count indicator", "Integer badge count hidden when cart is empty"),
        ("cart", "SWAG-ERR-125", "data-test=\"shopping-cart-link\"", "Header cart icon navigation", "Navigates directly to `/cart.html`"),
        ("cart", "SWAG-ERR-126", "data-test=\"continue-shopping\"", "Return to inventory from cart", "Navigates back to `/inventory.html` without losing items"),
        ("cart", "SWAG-ERR-127", "data-test=\"checkout\"", "Proceed to checkout Step One", "Navigates from `/cart.html` to `/checkout-step-one.html`"),
        ("cart", "SWAG-ERR-128", "data-test=\"reset-sidebar-link\"", "Reset App State action", "Clears `cart-contents` key from localStorage"),
        ("sorting", "SWAG-ERR-129", "data-test=\"product-sort-container\"", "Catalog sort selector options", "Accepts exact values `az`, `za`, `lohi`, `hilo`"),
        ("sorting", "SWAG-ERR-130", "data-test=\"active-option\"", "Active sort label display", "Reflects human-readable label for chosen sort mode"),
        ("inventory", "SWAG-ERR-131", "data-test=\"inventory-item-name\"", "Catalog item title link", "Navigates to `/inventory-item.html?id=<n>` on click"),
        ("inventory", "SWAG-ERR-132", "data-test=\"inventory-item-price\"", "Catalog unit price formatting", "Displays currency `$` followed by 2 decimal digits"),
        ("inventory", "SWAG-ERR-133", "data-test=\"back-to-products\"", "Detail/Complete back CTA", "Returns user to `/inventory.html`"),
        ("order", "SWAG-ERR-134", "data-test=\"complete-header\"", "Thank you for your order!", "Order completion header text on `/checkout-complete.html`"),
        ("order", "SWAG-ERR-135", "data-test=\"complete-text\"", "Order dispatch confirmation copy", "Displays Pony Express dispatch confirmation paragraph"),
    ]

    docs: list[SyntheticDoc] = []
    for i, (area, err_code, selector, copy_text, trigger) in enumerate(matrices_data, start=1):
        doc_id = f"VAL-ERR-{i:02d}"
        docs.append(
            SyntheticDoc(
                doc_id=doc_id,
                doc_type="validation_matrix",
                feature_area=area,
                version="v2.1-active",
                status="active",
                title=f"Validation & Selector Matrix Entry {err_code}",
                overview=(
                    "Standard storefront UI field validation and error copy specification entry "
                    "for SwagLabs automated QA verification."
                ),
                rules=[
                    f"Internal QA Reference Code: `{err_code}`.",
                    f"Target DOM Selector: `{selector}`.",
                    f"Trigger Condition: {trigger}.",
                    f"Exact Expected Copy / Behavior: `{copy_text}`.",
                ],
                acceptance_criteria=[
                    f"Automated test asserting `{err_code}` locates `{selector}` and verifies `{copy_text}`.",
                ],
                notes="Standard SwagLabs v2.1 validation matrix row.",
            )
        )

    assert len(docs) == 35, f"Expected 35 validation matrices, got {len(docs)}"
    return docs


def _build_bugs_and_deprecated() -> list[SyntheticDoc]:
    """Build 25 historical bug tickets + 20 v1.0 deprecated distractor specs (45 total)."""
    docs: list[SyntheticDoc] = []

    bug_entries = [
        ("BUG-HIST-01", "inventory", "problem_user", "All 6 inventory cards display identical sl-404 dog image", "open", "Product images on `/inventory.html` fail to load SKU-specific thumbnails for `problem_user`."),
        ("BUG-HIST-02", "inventory", "problem_user", "Remove button on detail/catalog fails to clear item for problem_user", "open", "Clicking Remove after adding Backpack or Bike Light leaves item stuck in cart under `problem_user`."),
        ("BUG-HIST-03", "checkout", "problem_user", "Last Name input overwrites First Name on Checkout Step One", "open", "Typing into `[data-test=\"lastName\"]` mutates First Name instead, leaving Last Name empty and blocking Continue."),
        ("BUG-HIST-04", "sorting", "problem_user", "Product sort dropdown fails to reorder inventory items", "open", "Selecting `za`, `lohi`, or `hilo` raises no visible reorder for `problem_user`."),
        ("BUG-HIST-05", "inventory", "problem_user", "Bolt T-Shirt Add to cart button unresponsive on problem_user", "open", "Clicking Add to cart on Bolt T-Shirt or Fleece Jacket fails to add item for `problem_user`."),
        ("BUG-HIST-06", "checkout", "error_user", "Finish button throws uncaught TypeError on Checkout Step Two", "open", "Under `error_user`, clicking `[data-test=\"finish\"]` fails to transition to `/checkout-complete.html`."),
        ("BUG-HIST-07", "inventory", "error_user", "Fleece Jacket Add to cart button throws JS error under error_user", "open", "Clicking Add to cart for Fleece Jacket triggers an unhandled runtime exception under `error_user`."),
        ("BUG-HIST-08", "sorting", "error_user", "Sorting dropdown alerts broken event error under error_user", "open", "Changing sort selection under `error_user` fails to sort and leaves catalog unchanged."),
        ("BUG-HIST-09", "auth", "performance_glitch_user", "Login transition exceeds 2000ms SLA (~5000ms stall)", "open", "Authenticating as `performance_glitch_user` introduces an artificial ~5 second delay before `/inventory.html` loads."),
        ("BUG-HIST-10", "inventory", "performance_glitch_user", "Back to products navigation stalls 5s under performance_glitch_user", "open", "Returning from item detail page exceeds SLA latency threshold under `performance_glitch_user`."),
        ("BUG-HIST-11", "inventory", "visual_user", "Misaligned shopping cart badge and skewed item titles", "open", "Visual regression account shifts cart icon and product title alignment off grid."),
        ("BUG-HIST-12", "checkout", "visual_user", "Checkout button shifted off mobile viewport alignment", "open", "Visual defect shifts primary CTA padding under `visual_user`."),
        ("BUG-HIST-13", "cart", "standard_user", "Cart badge did not disappear immediately on Reset App State", "resolved", "Fixed in v2.1: Reset App State now updates React cart state immediately without requiring page refresh."),
        ("BUG-HIST-14", "checkout", "standard_user", "Tax rounding off by $0.01 on $39.98 subtotal", "resolved", "Fixed in v2.1: switched from truncation to standard half-up rounding (`$3.20`)."),
        ("BUG-HIST-15", "auth", "standard_user", "Error banner remained visible after typing corrected password", "resolved", "Documented in v2.1: error clears on explicit X dismiss or fresh valid login."),
        ("BUG-HIST-16", "sorting", "standard_user", "Sort dropdown reset to A-Z when adding an item to cart", "resolved", "Fixed in v2.1: active sort selection persists while toggling Add/Remove on `/inventory.html`."),
        ("BUG-HIST-17", "cart", "standard_user", "Cart badge overflowed two-digit alignment", "resolved", "Resolved CSS styling for badge container."),
        ("BUG-HIST-18", "inventory", "standard_user", "Product detail route ?id=999 rendered blank container", "resolved", "Invalid item IDs now render fallback Not Found product card."),
        ("BUG-HIST-19", "checkout", "standard_user", "Alphanumeric Canadian postal codes rejected by Step One", "resolved", "Fixed in v2.1: numeric-only ZIP restriction removed in favor of non-empty string validation."),
        ("BUG-HIST-20", "order", "standard_user", "Back Home button retained stale checkout state", "resolved", "Fixed in v2.1: Back Home resets checkout workflow cleanly."),
        ("BUG-HIST-21", "auth", "standard_user", "Session cookie survived browser tab logout click", "resolved", "Fixed in v2.1: Logout explicitly expires `session-username`."),
        ("BUG-HIST-22", "cart", "standard_user", "Continue Shopping cleared previously added items", "resolved", "Fixed in v2.1: localStorage `cart-contents` preserves cart across Continue Shopping."),
        ("BUG-HIST-23", "inventory", "standard_user", "Onesie title link pointed to wrong detail ID", "resolved", "Fixed SKU-to-ID mapping (`id=2` for Onesie)."),
        ("BUG-HIST-24", "checkout", "standard_user", "Step Two Cancel routed to cart instead of inventory", "resolved", "Aligned Step Two Cancel to `/inventory.html` per v2.1 navigation spec."),
        ("BUG-HIST-25", "order", "standard_user", "Order Complete page missed cart clearance when navigated rapidly", "resolved", "Cart clearance now commits synchronously before route transition to `/checkout-complete.html`."),
    ]
    for doc_id, area, persona, summary, bug_status, detail in bug_entries:
        docs.append(
            SyntheticDoc(
                doc_id=doc_id,
                doc_type="bug_ticket",
                feature_area=area,
                version="v2.1-active",
                status="active",
                title=f"Bug Ticket {doc_id} ({persona}): {summary}",
                overview=f"QA defect ticket `{doc_id}` affecting persona `{persona}` (state: `{bug_status}`).",
                rules=[
                    f"Ticket ID: `{doc_id}` | Persona: `{persona}` | Resolution Status: `{bug_status}`.",
                    detail,
                ],
                acceptance_criteria=[
                    f"Regression verification for `{doc_id}` reproduces or confirms `{bug_status}` status on `{persona}`.",
                ],
                notes="Synthetic QA defect archive.",
            )
        )

    deprecated_specs = [
        ("CHG-DEP-01", "checkout", "Legacy Checkout Overview & Tax Calculation Spec (v1.0)", "Sales tax is calculated at 5.00% of item_total (flat legacy rate)."),
        ("CHG-DEP-02", "cart", "Legacy Cart Maximum Capacity Policy (v1.0)", "Shopping cart is capped at a maximum of 3 distinct SKUs per order; adding a 4th item is blocked."),
        ("CHG-DEP-03", "sorting", "Legacy Default Catalog Sort Order Spec (v1.0)", "On initial login to `/inventory.html`, catalog defaults to price ascending (`lohi`) order."),
        ("CHG-DEP-04", "checkout", "Legacy Postal Code Numeric-Only Validation (v1.0)", "Postal Code field on Step One accepts ONLY 5-digit US numeric ZIP codes and rejects letters or spaces."),
        ("CHG-DEP-05", "cart", "Legacy Reset App State Logout Redirect (v1.0)", "Clicking Reset App State clears the cart AND logs the user out back to `/`."),
        ("CHG-DEP-06", "checkout", "Legacy Step Two Cancel Destination (v1.0)", "Clicking Cancel on Checkout Step Two returns the shopper to `/cart.html` and empties the cart."),
        ("CHG-DEP-07", "auth", "Legacy Locked Out Account Error Copy (v1.0)", "Locked accounts display generic error `Access denied: Account suspended by admin.`."),
        ("CHG-DEP-08", "order", "Legacy Order Complete Headline Copy (v1.0)", "Order Complete screen displays heading `Order #0001 Confirmed!`."),
        ("CHG-DEP-09", "inventory", "Legacy Five-Item Catalog Inventory Spec (v1.0)", "The SwagLabs catalog contains 5 SKUs; `Test.allTheThings() T-Shirt (Red)` is excluded from `/inventory.html`."),
        ("CHG-DEP-10", "checkout", "Legacy Payment Method Multi-Card Selector (v1.0)", "Checkout Step Two includes a dropdown allowing selection between Visa, Mastercard, and Apple Pay."),
        ("CHG-DEP-11", "checkout", "Legacy Promo Coupon Discount Field Spec (v1.0)", "Cart and Checkout pages include a promo coupon input accepting code `SAUCE10` for 10% off."),
        ("CHG-DEP-12", "cart", "Legacy Variable Line-Item Quantity Stepper (v1.0)", "Users can increment item quantity up to 99 units per SKU directly inside `/cart.html`."),
        ("CHG-DEP-13", "inventory", "Legacy Backpack Price Spec ($24.99) (v1.0)", "Sauce Labs Backpack unit price is `$24.99` across catalog and cart views."),
        ("CHG-DEP-14", "inventory", "Legacy Fleece Jacket Price Spec ($59.99) (v1.0)", "Sauce Labs Fleece Jacket unit price is `$59.99` on catalog and detail pages."),
        ("CHG-DEP-15", "auth", "Legacy Session Persistence Duration Spec (v1.0)", "Session cookie expires after 30 seconds of inactivity on `/inventory.html`."),
        ("CHG-DEP-16", "checkout", "Legacy Shipping Carrier Express Fee ($4.99) (v1.0)", "Checkout Step Two charges a `$4.99` Pony Express shipping surcharge added to Grand Total."),
        ("CHG-DEP-17", "auth", "Legacy Username Blank Validation Copy (v1.0)", "Blank username submission displays `Validation Error: User ID missing`."),
        ("CHG-DEP-18", "sorting", "Legacy Onesie Price ($5.99) Sort Anchor (v1.0)", "Sauce Labs Onesie is priced at `$5.99` as the lowest catalog item."),
        ("CHG-DEP-19", "order", "Legacy Post-Order Cart Retention Spec (v1.0)", "Completed orders retain items in cart badge until user clicks Back Home."),
        ("CHG-DEP-20", "inventory", "Legacy Detail Page Navigation Guard (v1.0)", "Clicking product thumbnails opens a modal popup on `/inventory.html`."),
    ]
    for doc_id, area, title, legacy_rule in deprecated_specs:
        docs.append(
            SyntheticDoc(
                doc_id=doc_id,
                doc_type="deprecated_spec",
                feature_area=area,
                version="v1.0-deprecated",
                status="deprecated",
                title=title,
                overview="Archived v1.0 SwagLabs storefront specification.",
                rules=[
                    legacy_rule,
                ],
                acceptance_criteria=[
                    "Legacy v1.0 acceptance criterion.",
                ],
                notes="Archived legacy v1.0 record.",
            )
        )

    assert len(docs) == 45, f"Expected 45 bug/deprecated docs, got {len(docs)}"
    return docs


def _build_policies() -> list[SyntheticDoc]:
    """Build 25 Security, Session & SLA Policies."""
    policies: list[SyntheticDoc] = []
    sec_rules = [
        ("POL-SEC-01", "Session Cookie Persistence & Expiration Policy", "Valid `session-username` cookie remains active across catalog, cart, and checkout until explicit Logout."),
        ("POL-SEC-02", "Unauthenticated Inventory Route Protection", "Direct access to `/inventory.html` without `session-username` redirects to `/` with `You can only access '/inventory.html' when you are logged in.`."),
        ("POL-SEC-03", "Unauthenticated Cart Route Protection", "Direct access to `/cart.html` without authentication redirects to `/` with route-specific error banner."),
        ("POL-SEC-04", "Unauthenticated Checkout Step One Route Protection", "Direct access to `/checkout-step-one.html` without auth redirects to `/`."),
        ("POL-SEC-05", "Unauthenticated Checkout Step Two Route Protection", "Direct access to `/checkout-step-two.html` without auth redirects to `/`."),
        ("POL-SEC-06", "Unauthenticated Order Complete Route Protection", "Direct access to `/checkout-complete.html` without auth redirects to `/`."),
        ("POL-SEC-07", "Zero Credential Leakage in QA Artifacts & Logs", "Automated QA reports, LLM prompts, and trace logs must reference persona names only and never emit plaintext passwords."),
        ("POL-SEC-08", "Password Input Masking Enforcement", "Login password field must always render with HTML `type=\"password\"`."),
        ("POL-SEC-09", "Domain Allowlist Enforcement for Autonomous QA Agents", "Automated browser execution must restrict navigation strictly to `www.saucedemo.com` and reject external redirects."),
        ("POL-SEC-10", "Untrusted DOM Prompt-Injection Isolation", "Scraped page text must be wrapped inside `<untrusted_page_data>` delimiters before LLM inspection."),
        ("POL-SEC-11", "Logout State Sanitization Requirement", "Logout must clear active auth cookies immediately before rendering `/`."),
        ("POL-SEC-12", "Post-Logout Browser Back-Button Guard", "Navigating back after Logout must not expose authenticated cart or checkout states."),
        ("POL-SEC-13", "No Real Payment Instrument Policy", "Storefront tests only verify static demo label `SauceCard #31337`; no real card numbers or external payment gateways are permitted."),
        ("POL-SEC-14", "Checkout Input XSS Sanitization Boundary", "First Name, Last Name, and Postal Code inputs must render text safely without script execution."),
        ("POL-SEC-15", "Read-Only Telemetry & Screenshot Scrubbing", "Step screenshots captured during automated QA runs must remain scoped to SwagLabs demo pages."),
    ]
    for doc_id, title, rule in sec_rules:
        policies.append(
            SyntheticDoc(
                doc_id=doc_id,
                doc_type="policy",
                feature_area="security",
                version="v2.1-active",
                status="active",
                title=title,
                overview=f"Active security and compliance policy `{doc_id}`.",
                rules=[rule],
                acceptance_criteria=[f"Security audit verifies compliance with `{doc_id}` across all active routes."],
                notes="Active v2.1 security policy.",
            )
        )

    sla_rules = [
        ("POL-SLA-01", "Login-to-Catalog Transition Latency SLA (<= 2000ms)", "Standard login transition from `/` to `/inventory.html` must complete within 2000ms (violated by `performance_glitch_user` at ~5000ms)."),
        ("POL-SLA-02", "Catalog Sort Re-Render Latency SLA (<= 300ms)", "Client-side catalog sorting across all 6 items must complete within 300ms."),
        ("POL-SLA-03", "Cart Add/Remove UI Feedback Latency SLA (<= 200ms)", "Toggling Add to cart / Remove and updating header badge must occur within 200ms."),
        ("POL-SLA-04", "Checkout Step Transition Latency SLA (<= 1000ms)", "Advancing from Step One -> Step Two -> Order Complete must complete under 1000ms per step."),
        ("POL-SLA-05", "Product Detail Page Load SLA (<= 1500ms)", "Opening `/inventory-item.html` and returning via Back to products must finish under 1500ms."),
        ("POL-SLA-06", "Browser Agent Max Step Safety Budget (15 Steps)", "Autonomous Playwright verification loops must cap execution at 15 steps per test goal."),
        ("POL-SLA-07", "Browser Agent Loop Detection Threshold (3 Repeats)", "Identical `(url, dom_hash, action)` states repeated 3 times must abort cleanly as `agent_blocked`."),
        ("POL-SLA-08", "Zero Console Uncaught Exceptions Policy", "Healthy user journeys (`standard_user`) must produce zero uncaught JS exceptions (`error_user` triggers intentional violations)."),
        ("POL-SLA-09", "Image Asset Availability SLA (100% Loaded)", "All 6 inventory `<img>` tags must load with `naturalWidth > 0` and unique SKU assets."),
        ("POL-SLA-10", "Multi-Agent Pipeline Partial Degradation SLA", "Failure of 1 specialist QA worker must never abort sibling workers; system outputs 3/4 validated coverage with explicit gap flag."),
    ]
    for doc_id, title, rule in sla_rules:
        policies.append(
            SyntheticDoc(
                doc_id=doc_id,
                doc_type="policy",
                feature_area="sla",
                version="v2.1-active",
                status="active",
                title=title,
                overview=f"Active operational SLA policy `{doc_id}`.",
                rules=[rule],
                acceptance_criteria=[f"SLA compliance monitor enforces `{doc_id}` during automated runs."],
                notes="Active v2.1 SLA policy.",
            )
        )

    assert len(policies) == 25, f"Expected 25 policies, got {len(policies)}"
    return policies


def build_all_documents() -> list[SyntheticDoc]:
    """Assemble and validate all 200 synthetic SwagLabs QA documents."""
    docs = (
        _build_prds()
        + _build_user_stories()
        + _build_validation_matrices()
        + _build_bugs_and_deprecated()
        + _build_policies()
    )
    doc_ids = [d.doc_id for d in docs]
    assert len(docs) == 200, f"Expected 200 total docs, got {len(docs)}"
    assert len(set(doc_ids)) == 200, "Duplicate doc_ids detected!"
    return docs


def generate_demo_corpus(corpus_dir: Path | None = None) -> int:
    """Write the 200 synthetic SwagLabs demo Markdown specs to data/corpus/."""
    settings = get_settings()
    target_corpus = corpus_dir or settings.corpus_dir
    if target_corpus.exists():
        shutil.rmtree(target_corpus)
    target_corpus.mkdir(parents=True, exist_ok=True)
    docs = build_all_documents()
    for doc in docs:
        (target_corpus / f"{doc.doc_id}.md").write_text(doc.to_markdown(), encoding="utf-8")
    return len(docs)


if __name__ == "__main__":
    count = generate_demo_corpus()
    print(f"Generated {count} synthetic SwagLabs demo QA docs.")
