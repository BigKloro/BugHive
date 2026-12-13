import type { Preset } from "@/types/api";

export interface PresetMeta {
  id: Preset;
  shortLabel: string;
  label: string;
  defaultTitle: string;
  url: string;
  extraAllowedHosts: string[];
  defaultPersona: string;
  personas: string[];
  hint: string;
  sampleSpec: string;
}

export const PRESETS: Record<Preset, PresetMeta> = {
  saucedemo: {
    id: "saucedemo",
    shortLabel: "SauceDemo",
    label: "SauceDemo (SwagLabs)",
    defaultTitle: "SwagLabs SIT run",
    url: "https://www.saucedemo.com",
    extraAllowedHosts: [],
    defaultPersona: "standard_user",
    personas: ["standard_user", "locked_out_user", "problem_user", "error_user", "performance_glitch_user"],
    hint: "Origin locked to www.saucedemo.com.",
    sampleSpec: `# REQ-LOGIN-01 Login
A registered user can sign in with a valid username and password and lands on the product list.
Invalid credentials show an inline error message and keep the user on the login page.

# REQ-CART-01 Cart
Adding a product increments the cart badge. Removing it decrements the badge.

# REQ-CHECKOUT-01 Checkout information
Checkout requires first name, last name and postal code; a missing field shows a validation error.`,
  },
  practicesoftwaretesting: {
    id: "practicesoftwaretesting",
    shortLabel: "Toolshop",
    label: "Practice Software Testing (Toolshop)",
    defaultTitle: "Toolshop SIT run",
    url: "https://practicesoftwaretesting.com",
    extraAllowedHosts: ["api.practicesoftwaretesting.com"],
    defaultPersona: "customer@practicesoftwaretesting.com",
    personas: [
      "customer@practicesoftwaretesting.com",
      "customer2@practicesoftwaretesting.com",
      "admin@practicesoftwaretesting.com",
      "guest",
    ],
    hint: "Includes api.practicesoftwaretesting.com in allowed hosts for catalog and auth APIs.",
    sampleSpec: `# REQ-PST-SEARCH-01 Catalog search and filtering
Searching for a tool keyword (e.g., "Pliers") filters the catalog grid to matching products.

# REQ-PST-CART-01 Product detail and cart
Opening a product detail page and clicking Add to cart shows a confirmation message and increments the cart badge.

# REQ-PST-AUTH-01 Customer sign-in
Signing in on /auth/login with valid customer credentials navigates to the My account page.`,
  },
  uitestingplayground: {
    id: "uitestingplayground",
    shortLabel: "UI Playground",
    label: "UI Testing Playground",
    defaultTitle: "UI Playground SIT run",
    url: "http://uitestingplayground.com",
    extraAllowedHosts: ["code.jquery.com", "cdnjs.cloudflare.com", "maxcdn.bootstrapcdn.com"],
    defaultPersona: "default_user",
    personas: ["default_user"],
    hint: "Uses http://uitestingplayground.com and allows its jQuery/Bootstrap CDN scripts.",
    sampleSpec: `# REQ-UIP-DYN-01 Dynamic ID button
On /dynamicid, clicking "Button with Dynamic ID" succeeds without relying on unstable element IDs.

# REQ-UIP-INPUT-01 Text input updates button label
On /textinput, typing a new button name and clicking the updating button changes the button label to match the input.

# REQ-UIP-SAMPLE-01 Sample App login validation
On /sampleapp, logging in with any non-empty user name and password "pwd" shows a welcome message; an invalid password shows an error.`,
  },
  custom: {
    id: "custom",
    shortLabel: "Custom URL",
    label: "Custom URL",
    defaultTitle: "SIT run",
    url: "",
    extraAllowedHosts: [],
    defaultPersona: "standard_user",
    personas: [],
    hint: "Browser runners stay on this site's origin plus any extra allowed hosts.",
    sampleSpec: `# REQ-LOGIN-01 Login
A registered user can sign in with valid credentials and lands on the main workspace.
Invalid credentials show a clear validation error and keep the user on the sign-in screen.

# REQ-NAV-01 Primary workflow
Navigating the primary application flow displays expected content with zero console or page errors.`,
  },
};

export const PRESET_OPTIONS = [
  ["saucedemo", PRESETS.saucedemo.shortLabel],
  ["practicesoftwaretesting", PRESETS.practicesoftwaretesting.shortLabel],
  ["uitestingplayground", PRESETS.uitestingplayground.shortLabel],
  ["custom", PRESETS.custom.shortLabel],
] as const satisfies ReadonlyArray<readonly [Preset, string]>;
