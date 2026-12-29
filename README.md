# Bangalore A-khata homes

A small static page listing 2/3BHK resale homes that their listings describe as A-khata. Nothing here is verified against official records.

## Automatic checks

The workflow wakes every 5 minutes (GitHub may delay or skip runs) and runs Claude Code only when a check is due. It signs in with your Claude subscription, so there is no separate API bill.

- Turn on: run `claude setup-token` on your computer, then add the result as the repository secret `CLAUDE_CODE_OAUTH_TOKEN`. Without it nothing runs.
- How often: repository variable `REFRESH_EVERY_MINUTES`.
- Model: repository variable `CLAUDE_MODEL`, default `haiku`.

Checks count against your subscription's usage limits. If extra usage is switched on for your account, turn it off to avoid charges beyond the plan. When the limit is reached, checks are skipped until it resets.

Each run checks the 10 homes that have gone longest without a check.

The check only records whether a listing is still up and its asking price. It does not find new homes.
