# Kitchen Bite Club media + cloud publisher

Public video files for Instagram/Facebook Reels (served by GitHub Pages) and the
GitHub Actions bot that publishes them without the PC being on.

## How a new Short goes live
1. Add the video to `reels/<slug>.mp4` (and optionally `covers/<slug>.jpg`).
2. Add `queue/<slug>.json`:
```json
{"slug": "mango-lassi",
 "title": "2-Minute Mango Lassi | Creamy & Cold #shorts",
 "description": "Full YouTube description with recipe, credits and hashtags",
 "tags": ["mango lassi", "easy drink", "kitchen bite club"],
 "publishAt": "2026-12-20T07:00:00Z",
 "video": "reels/mango-lassi.mp4",
 "cover": "covers/mango-lassi.jpg",
 "synthetic": true,
 "caption": "2-Minute Mango Lassi 🥭 Easy creamy drink recipe!\n\nShort recipe for Instagram/Facebook.",
 "hashtags": ["#mangolassi", "#easydrink", "#vegetarianrecipes", "#kitchenbiteclub"],
 "credits": "Music: ... (only when a licence asks for it)"}
```
3. Push. The `publish` workflow uploads it to YouTube (private, scheduled for
   `publishAt`), and every 30 minutes cross-posts any queued Short that is now public
   to Instagram and Facebook once (it checks live captions so nothing posts twice).
   `state/published.json` records every post.
4. `audit` runs daily (report-only) and opens a GitHub issue labelled `kbc-bot` when
   something needs the owner.

Secrets (Settings > Secrets and variables > Actions): `YT_CLIENT_ID`,
`YT_CLIENT_SECRET`, `YT_REFRESH_TOKEN` (from `scripts/get_youtube_token.py`) and
`META_PAGE_TOKEN` (non-expiring Page token). Never commit tokens to this public repo.
