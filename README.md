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

## Refreshing NoBroker homes

The workflow does this about once a day. To run it by hand: `python nobroker.py` re-reads NoBroker's public search pages, adds new A-khata matches and drops expired ones. It uses no Claude quota and stops if the site refuses a request. Commit `data.json` afterwards. `neighbourhoods.json` lists about 650 more searches, for smaller neighbourhoods where a wide search on 1 January 2027 found homes the main areas miss. Homes across the Tamil Nadu border or pinned over 45 km from the centre are left out (`limits.py`). The whole search can take 45 minutes or more.

## Searching the other sites

`python sites.py` looks for new homes on eBangaloreProperty, PE Realtors, PPC Real Estate, Settlin, Jumbo Homes and OneCityProperty. The workflow does this about once a day. Settlin limits requests, so only 40 of its pages are read per day. Jumbo Homes is read 150 pages per day, and its homes are removed when they leave its sitemap. 99acres and MagicBricks refuse automated access and are not searched.

## Bank auctions

`python auctions.py` rewrites `auctions.json` about once a day from ForeclosureIndia's public pages: Bangalore flats and houses with a reserve price of 15-95 lakh. The page shows them in their own group because khata is almost never stated. Sale notices name borrowers and bank officers; never store those.

## Distance from home

Open the page once with `#home=LATITUDE,LONGITUDE` at the end of the address. The location is stored only in that browser. Do not commit it here.

## Check this home

Each card has a **Check this home** button (`check.js`): the 26 checks, notes, and a place to keep papers. Answers are kept in localStorage and papers in IndexedDB, in that browser only. Nothing is uploaded, and no paper is checked automatically. **Copy summary for Claude** copies the answers to paste into a Claude chat.

## Individual houses

The daily NoBroker search also reads independent houses (2BHK and larger), and up to 8 result pages per area (12 around Jayanagar, JP Nagar and their neighbours). PPC Real Estate houses are included too. The same A-khata rule and 45 lakh to 1.5 crore limits apply, except that houses within 3 km of Jayanagar or JP Nagar, or listed under either name, can cost up to 1.7 crore (`limits.py`). eBangaloreProperty houses are read only for those two names.

## Photos

Up to 10 photo links per home are stored, and cards show them one at a time with previous/next buttons or a swipe. The photos themselves stay on the listing sites.

## Suggested places

The eight suggested places, their centres and distances are in `PICKS` in `index.html`. They set the Place filter and the star tag on each card. Places marked `more`, such as Whitefield, are in the filter only.

## Sign-in (free)

`account.js` adds Google sign-in through Firebase's free Spark plan. It is on: visitors see a sign-in screen first, and the home list loads only after they sign in. This is a front door, not a lock: this repository and its data files are public. Setting `firebase-config.js` to `null` removes the sign-in screen. It was set up like this:

1. At https://console.firebase.google.com create a project (no payment card needed; skip Analytics).
2. **Authentication** > Sign-in method: enable **Google**. Under Settings > Authorised domains add `srishidev10.github.io`. Under Settings > User account linking choose **Link accounts that use the same email**; the other option leaves the email off each sign-in, and the page and rules need it.
3. **Firestore Database**: create one in production mode, then paste `firestore.rules` into its **Rules** tab and publish.
4. In Firestore add a collection `settings`, document `family`, with an array field `emails` holding your family's Google addresses in lower case. Put the owner's address first. Never commit those addresses here.
5. **Project settings** > Your apps: register a web app and paste its config object into `firebase-config.js` in place of `null`.

Anyone can sign in, and their favourites and filters are saved to their own account. People on the `emails` list also see each other's favourites (copied to `picks`) and the family notes, where a number given by an owner can be kept. They can add others on the page; only the first address, the owner, can remove someone. Publish `firestore.rules` again whenever it changes. The home location, "Check this home" answers and papers are not uploaded.
