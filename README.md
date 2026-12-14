# Nine Cairns

A two-player card duel. Nine stone cairns stand in a line between two chiefs. Send warriors from six clans
to your side of each cairn, three at a time, and build the stronger formation. Claim five cairns, or three
side by side, to win. Ten tactics cards (wild leaders, weather, tricks) bend the rules.

**Play:** https://jeremyeic.github.io/nine-cairns/

## Ways to play
- **One phone:** pass and play, with a pass-the-phone screen that hides hands between turns.
- **Two phones online:** one phone taps *Host online* and shares the 5-character code; the other taps *Join online*.
  Moves travel through the game relay, a small Cloudflare Worker (`relay/` in the Games folder). No accounts.
- **Two phones by sound:** *Host by sound* / *Join by sound*. Moves are sent as short chirps from speaker to
  microphone using [ggwave](https://github.com/ggerganov/ggwave). No internet needed. Ultrasonic by default (near-silent);
  audible modes if ultrasonic misses. When sound is on, a small ↻ button in the top bar re-chirps the last move.
- **Game check:** the Connection menu shows a 4-letter code for the current game state. Both phones should match.
- **Turn alerts:** Menu → Push alerts (or *Turn alerts* on the home screen). Subscribe to the shown topic in the free
  ntfy app; the other phone pushes a notification when it hands you the turn (not when you already have the game open
  in front of you). Tapping it reopens that game in your browser.
- Switch modes anytime: internet or sound on/off, one phone (the other watches live) and back, or upgrade a
  pass-and-play game to two phones.

## How sync works
Both phones build the same game from a seed derived from the game code, then replay the same short move codes.
Each move message (at most 16 characters) carries the game code, the move number and a checksum of the
resulting state, so a phone that falls out of step shows a warning and can ask for a resend.

The relay (https://game-relay.jeremyeichhorn.workers.dev) keeps a game's moves for 30 days after its last one, with no
daily limit. Turn alerts still go through ntfy.sh, which allows about 250 a day per network. If the phones ever
disagree, tap *Resend everything* in the Connection menu.

## Development
Everything lives in one file, `src/cairns.src.html`, split into marked sections
(`/*@@ENGINE-BEGIN@@*/` ... `/*@@UI-END@@*/`). `python3 build.py` writes the site files (index.html, sw.js,
manifest, icons, README) next to it. Headless tests live in `test/` (Python + Playwright).

Build: 20261213-2347-d427d3c1
