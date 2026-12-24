# Twiggy Genie launch checklist

## 1. New GitHub repository

Open https://github.com/new. In your own account choose the name twiggy-genie, choose Public,
and leave the start-with-README, license and gitignore boxes unchecked. Don't upload the ZIP as
a single file. Extract it and point the following commands at the extracted twiggy-genie folder.

From that folder in VS Code's terminal, after you reviewed the code:

    git init -b main
    git add .
    git status --short
    git commit -m "Build Twiggy Genie ordering and MCP demo"
    git remote add origin https://github.com/YOUR_USERNAME/twiggy-genie.git
    git push -u origin main

If Git asks to sign in, do that in GitHub's browser flow. Never paste a password, token or
API key into a chat or repository. Before committing, verify the only environment file staged
is the template .env.example and that datasets and local databases are not staged.
The Verify Twiggy Genie GitHub Actions workflow seeds data and runs tests after push.

## 2. Host the app

Create a Render Web Service (or use a Docker host you already manage) and select this repository.
Use Docker with the supplied Dockerfile. Configure the health check path as /health. Render's
external hostname is allowed automatically on Render; for another host set TWIGGY_ALLOWED_HOSTS
to your public hostname plus 127.0.0.1 and localhost. Keep TWIGGY_ENABLE_EVAL true. For Groq,
set GROQ_API_KEY as an environment secret, not a build argument. The model is selectable via
GROQ_MODEL and defaults to openai/gpt-oss-20b.

Attach a persistent disk at /app/var if your chosen plan supports it and verify it is writable.
Without persistence, profiles and orders can reset when the service restarts. Also check the
host's sleep policy and choose an option that will remain reachable through Jan 31. Review any
cost before enabling a paid plan. Keep one replica while using SQLite.

## 3. Prove the actual public links work

Open the new repo and deployed homepage in a signed-out browser. From a local terminal:
 
    python -m scripts.verify_live https://YOUR-LIVE-HOST --require-groq
    python -m scripts.eval --base-url https://YOUR-LIVE-HOST --count 40 --output eval-results.json

Use MCP Inspector's Streamable HTTP transport at https://YOUR-LIVE-HOST/mcp using a fresh bearer
from POST /api/eval/token, as documented in README.md. Keep the public URLs free of keys.
The smoke script uses isolated demonstration accounts and places a simulated order only after
sending explicit confirmation. Check actual Groq uptake and metrics; don't substitute the local
no-key numbers for the final run. Update the README, check CI, then submit both links.

References:
- GitHub repository creation: https://docs.github.com/en/repositories/creating-and-managing-repositories/creating-a-new-repository
- Render Docker deployment: https://render.com/docs/docker
- Render health checks: https://render.com/docs/health-checks
- Render persistent disks: https://render.com/docs/disks
