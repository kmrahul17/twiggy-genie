# Twiggy Genie

**[Open the live demo](https://twiggy-genie-3yff.onrender.com)** · **[Verification CI](https://github.com/kmrahul17/twiggy-genie/actions/runs/51639040456)**

The free host may take about a minute to wake. Click **Try a demo order** for a fresh test profile. Public HTTPS verification exercised the official catalog, all 8 authenticated MCP tools, order confirmation, tracking, and two-user isolation. Live orders are simulated. The public demo currently runs in rules mode; no Groq credentials are configured.

Ask for food in plain English or supported Hinglish, review a basket and live tool trace, confirm
explicitly, then track a simulated order. The browser and external clients use the same eight
authenticated MCP tools. No real orders or money.

## Run locally

Python 3.12 recommended. In PowerShell, from the unzipped starter folder:

    py -3.12 -m venv .venv
    .\.venv\Scripts\python.exe -m pip install -r requirements.txt
    .\.venv\Scripts\python.exe -m scripts.seed_data
    .\.venv\Scripts\python.exe -m scripts.serve

On macOS/Linux use python3 to create the environment and .venv/bin/python for the same commands.
If you already have the official ZIP, use --zip PATH with the seed command, or --from-dir PATH
for its six extracted files. The seed command checks their hashes. The repo need not include the
organizer's data.

Open http://127.0.0.1:8000. Sign up or click **Try a demo order**.
No-key mode uses a deterministic parser. To enable Groq, set GROQ_API_KEY in your terminal or host
secret settings before running the server; optionally set GROQ_MODEL. Never commit the key.
The /health endpoint reports whether a key is configured, not whether it has been validated.

## External MCP and judging

1. POST /api/eval/token with JSON: {"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500}
2. Use the returned token as Authorization: Bearer YOUR_TOKEN.
3. In MCP Inspector select Streamable HTTP, use http://127.0.0.1:8000/mcp or your live HTTPS address,
   and set the bearer token. Verify tools/list.
4. Tools: search_restaurants, get_menu, add_to_cart, view_cart, preview_order, place_order,
   track_order, cancel_order. Preview before placing; repeated or stale IDs are refused.
5. High-value orders require a separate second approval when SECOND_CONFIRMATION_REQUIRED is returned.

## Demo to rehearse

Set Bengaluru, vegetarian, peanut allergy and ₹500. Ask for something spicy under ₹300 that
arrives in 30 minutes. Show tool calls and the preview. Say “make it two” to show it cannot
break the budget; use a higher-budget example for a successful edit. Confirm and watch the status.
Show a denied direct MCP order without a valid preview and a second user's empty cart.
Hinglish: “300 rupaye ke andar kuch teekha shakahari, moongfali nahi, 30 minute mein.”

## Reproduce the eval

With the server running:

    python -m scripts.eval --base-url http://127.0.0.1:8000 --count 40
    python -m pytest -q

Each official case gets a fresh user and reaches real MCP calls through the browser agent API.
Confirmation tests send a separate Yes. First-turn latency excludes confirmation; follow-up calls
are included in the average. For paid mode, set TWIGGY_INPUT_USD_PER_MILLION and
TWIGGY_OUTPUT_USD_PER_MILLION to verified model prices. Without pricing or usage evidence, live
LLM cost is unknown, not zero.

**Measured locally (no-key mode):** 34/40 tasks passed (85.0%), 0 observed constraint violations, 2.35 average MCP calls, 316.1 ms mean first-turn latency, and no paid LLM calls. Unpassed fixture IDs: 5, 6, 15, 20, 29, 34.

The dataset has no Bengaluru restaurant matching “Spice House 7.” That fixture is not scored as
a pass, even though the service doesn't ingest descriptions into model context. A separate MCP
integration test verifies descriptions are excluded. Other misses are left as failures rather than
faking a dish, price or match. See eval-results.json for checks by fixture.

## Deploy before submitting

See DEPLOY.md for the exact GitHub, Docker host and public verification steps.

This fresh GitHub repository was created after the brief unlocked. Review the code
and commit meaningful steps, keeping secrets, local databases and original data out of Git.
Deploy the Dockerfile to an HTTPS container service with a persistent SQLite volume mounted at
/app/var that the container user can write. Set TWIGGY_ALLOWED_HOSTS to your live hostname plus
127.0.0.1 and localhost. The web and internal MCP clients share the PORT setting. Keep
TWIGGY_ENABLE_EVAL=true for the judges. Add GROQ_API_KEY in host secret settings if enabled.

Test the live app with a fresh browser session, repeat the Inspector flow, and rerun evals against
HTTPS. Keep the live endpoint available through Jan 31. Submit the public repo, live URL and your
own three-line explanation and complete the required walkthrough. This starter is not deployed.

References: [Official MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk) · [Groq model card](https://console.groq.com/docs/model/openai/gpt-oss-20b).
