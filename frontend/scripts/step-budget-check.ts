// Checks estimateSteps against step counts from real SauceDemo runs (generated cases, 2026-12-18).
import assert from "node:assert/strict";
// Dynamic import: node needs the .ts extension, tsc rejects it in a static import.
const { estimateSteps, overBudget } = (await import(new URL("../lib/stepBudget.ts", import.meta.url).href)) as typeof import("../lib/stepBudget");

const cases: [string, string, number][] = [
  ["checkout", "Open https://www.saucedemo.com. Sign in as the standard user with the valid username and its valid password (supplied from secure test data). On the inventory page, click 'Add to cart' on the first listed product and note its name and price. Click the shopping cart icon. On the cart page confirm the product is listed, then click Checkout. Enter first name 'Test', last name 'User' and postal code '12345', then click Continue. On the overview page review the item total, tax and total, then click Finish.", 11],
  ["four sorts", "Sign in as the standard user with valid credentials (supplied from secure test data). On the inventory page, use the sort dropdown to choose 'Name (Z to A)', then 'Name (A to Z)', then 'Price (low to high)', then 'Price (high to low)', observing the product order after each choice. Then open the menu at the top left and click 'Logout'.", 10],
  ["six items", "Sign in as the standard user. On the inventory page, click 'Add to cart' on all six products and note the cart badge. Remove one product and note the badge again, then add it back. Open the cart and review the items. Click Checkout, leave the first name, last name and postal code empty and click Continue. Then enter first name 'A', last name 'B' and postal code '1' and click Continue. Review the overview totals, click Finish, and then look at the cart badge.", 18],
  ["locked out", "Open the login page. Enter the username locked_out_user and the valid shared account password (supplied by the test environment). Click the Login button.", 3],
  ["direct url", "Without logging in, in a fresh browser session, navigate directly to https://www.saucedemo.com/inventory.html.", 2],
];
for (const [name, goal, actual] of cases) {
  const est = estimateSteps(goal);
  assert.ok(Math.abs(est - actual) <= 3, `${name}: estimated ${est}, real run took ${actual}`);
}
// The case that hit the 15-step cap must warn at 15; the others must not.
assert.ok(overBudget(cases[2][1], 15) && !overBudget(cases[2][1], 25));
for (const i of [0, 1, 3, 4]) assert.ok(!overBudget(cases[i][1], 15), cases[i][0]);
console.log("step-budget-check: ok");
