# Rubric checklist and walkthrough prep

| Judging area | Points | Local evidence | Before submitting |
|---|---:|---|---|
| Auth and data | 10 | Signup/login, bearer sessions, per-user carts/orders, official data with original IDs | Verify fresh accounts and fresh eval tokens over HTTPS |
| Commerce | 15 | Diet, price, rating, distance/prep ETA, closed restaurant rejection, simulated lifecycle | Check closed restaurant, ETA demo and real persisted restart |
| MCP | 20 | External Python SDK client over genuine Streamable HTTP inspected all 8 input and output schemas and ran an order | Repeat with MCP Inspector at the public address |
| Agent | 20 | Natural-language order and yes-to-place in Chromium; ambiguity and quantity edits tested | Configure Groq, test it and practise one successful swap |
| Guardrails | 15 | Backend diet/allergen/budget refusal; no descriptions in MCP output; stale, cross-user, replayed confirmations denied; high-value second yes | Re-run tests on deployed version and demonstrate denial live |
| Evals | 10 | 40 official intents, actual measurements in README and eval-results.json | Re-run against live app with final configuration; inspect failed cases |
| Engineering | 10 | Modular implementation, 10 local automated tests, mobile check, architecture notes and Dockerfile | Publish the new public repo; deploy app and test both links independently |
| Bonus | capped | Supported Hinglish input and preview, tool trace, prior-order memory and live simulated tracking | Demonstrate the exact supported examples; do not claim voice or group orders |

## What to explain in your own words

- The confirmation code isn't an LLM instruction. It points to a stored user + cart version, expires,
  and is consumed atomically with the order, so one approved snapshot cannot be replayed.
- The agent can search, add and preview autonomously, but placing requires the user's separate yes.
  The planner's output never overrides backend diet, allergen or budget rules.
- One honest eval issue: “Spice House 7” isn't present in the specified city in the official dataset.
  Show the missed eval result and the separate test that excludes descriptions from MCP responses.
  Don't say the untestable fixture passed.
- Example terminal proof: use two bearer tokens, edit a basket after preview, try the old preview,
  then create a valid preview and confirm. Explain the trade-off of SQLite for this single-instance demo.

The competition permits AI tools. Read and understand the code, make and record your own changes,
and be ready to describe where you used AI and what you personally tested. Don't treat a local test
run as a deployed passing score or claim hidden-test results.
