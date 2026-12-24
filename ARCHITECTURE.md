# Twiggy Genie architecture

## Data flow

Browser chat sends the turn over HTTP, receives SSE tool/result events and renders a cart.
Genie's interpreter translates an utterance into a typed intent. The deterministic orchestrator
calls the same Streamable HTTP MCP tools that MCP Inspector or another external client uses.
Tools call Commerce, the single authority for identity, filters, cart rules, confirmation and
order state. The browser does not call Groq directly. The model never receives raw restaurant
descriptions, bearer tokens, preview codes or database access.

The app uses one FastAPI worker and SQLite with WAL. The catalogue is immutable data read from
the official JSON, with original IDs. Fresh eval users and normal signup users use the same
authorization and Commerce path. SQLite makes this build reproducible without a database
account; attach a persistent volume so a deployment can survive restarts.

## Guardrails

- **Diet and allergens:** structured catalogue fields, not dish-name guesses; saved and turn
  policies combine when a cart is edited. An unrecognized allergen fails closed. This is a
  simulation; an unlisted allergen is not a guarantee against cross-contact.
- **Budget:** profile ceiling plus any lower turn ceiling; reject over-budget mutations.
  A subtotal over ₹2,000 requires a first approval and a separate second acknowledgement.
- **Confirmation:** secure random ID, stored only as a hash, bound to user and cart version,
  expires after five minutes, and consumed in the same transaction as order creation.
  Genie requires a separate explicit user reply. A new preview or edit invalidates the old ID.
- **Isolation:** opaque bearer tokens identify users on HTTP and MCP. Orders, carts, previews
  and conversation state are scoped to that authenticated user. Password hashes use salted scrypt.
- **Untrusted catalogue text:** raw descriptions are never passed to the model or emitted by tools.
  The UI renders text values with text nodes rather than injecting HTML.
- **ETA:** Haversine distance × 1.25 / 24 km/h, plus device-independent prep time. Use a defined city
  centre when coordinates are absent. Closed restaurants cannot take orders. No real fulfilment.

## Agent asks vs. acts

Vague requests and edits without a uniquely selected basket item ask one question. A candidate
dish only enters the cart after independent backend validation. Quantity changes and
less-spicy swaps require another preview before order placement. Order status is derived from
placement time; it continues across refreshes, and authenticated SSE streams changes to the UI.
“Order my usual” uses only this user’s prior confirmed simulated dishes and goes through fresh
catalogue, cart, budget, and confirmation checks.

## Deployment and limits

Use one HTTPS container and a persistent SQLite volume. Keep isolated eval token creation
enabled for judges. For larger usage, implement distributed rate limiting and account/session
retention. No payment or real ordering. Local verification used the no-key interpreter;
test Groq and the live HTTPS client separately before submission.
