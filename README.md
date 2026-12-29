# Bangalore A-khata homes

A small static page listing 2/3BHK resale homes that their listings describe as A-khata. Nothing here is verified against official records.

## Automatic checks

The workflow wakes every 5 minutes (GitHub may delay or skip runs) and calls the Claude API only when a check is due.

- Turn on: add the repository secret `ANTHROPIC_API_KEY` (Settings, Secrets and variables, Actions). Without it nothing is called and nothing is charged.
- How often: repository variable `REFRESH_EVERY_MINUTES`, default `1440` (daily).
- Model: repository variable `CLAUDE_MODEL`, default `claude-opus-5-6`.

Every check is billed to your API account. A short interval adds up quickly, so set a spend limit in the Claude Console first.

The automatic check only records whether a listing is still up and its asking price. It does not find new homes.
