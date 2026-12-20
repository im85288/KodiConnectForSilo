# KodiConnectForSilo

A Kodi add-on that syncs the movies and TV shows on a [Silo](https://github.com/Silo-Server/silo-server)
server into Kodi's own video library, the way PlexKodiConnect does for Plex. Every skin, widget and
library feature (Recently added, In progress, Next up, smart playlists, info screens, service.upnext) treats
Silo titles as local media. Playback streams from Silo: the original file when Kodi can play it, a converted
stream otherwise.

Community project: not made or endorsed by the Silo team. Requires Kodi 20 (Nexus) or newer.

## What it does

- **Sign in from the Silo phone app, or with a TV code.** Kodi appears in the phone app's "set up a TV"
  sheet, as Silo's own TV apps do, and the phone approves it: nothing to type. Or Kodi shows an 8-digit code
  to approve at `<your server>/activate` (OIDC sign-ins such as Pocket ID work). Servers on the local network
  are found without typing an address. Then choose a household profile; PIN profiles ask for the PIN.
- **Movies and TV in Kodi's library.** Titles, plots, cast with photos, directors, writers, genres, studios,
  networks, countries, ratings (IMDb, TMDB and Rotten Tomatoes' critics), IMDb/TMDB/TVDB ids, artwork (poster, fanart, logo, clearart, banner, disc,
  landscape, season posters, episode stills) and video/audio details (4K, HDR10, Dolby Vision, Atmos-capable
  tracks) so skins show the right flags. Each Silo library becomes a Kodi tag.
- **Kept current.** Silo's realtime event socket reports changed titles, finished scans and watch-state
  changes as they happen; a fallback check runs every 60 minutes (configurable). Only new or changed titles
  are fetched: a sync pages each library's catalog (200 titles per request) and compares fingerprints.
- **Watched state and resume points both ways.** Silo -> Kodi from the catalog, the event socket and Silo's
  progress feed (so a film paused on your phone resumes at that point in Kodi). Kodi -> Silo when you mark
  something watched or unwatched in Kodi, and through playback progress reports.
- **Playback** through Silo's playback protocol v3: start, progress every 10 seconds, stop. Silo's media
  routes need the sign-in header, so Kodi plays through the service's loopback relay, which adds a fresh
  token to every request: long films outlive the hourly token and no token reaches Kodi's log. External text
  subtitles are added to the player.
- **Box sets.** Silo's box sets (the films of a TMDB collection, such as Harry Potter, in a library with box sets
  on) become Kodi movie sets with Silo's name, overview, poster and backdrop. Each set's films but its first by
  title are tagged `Silo box set member`, so a skin's grid can hide them and show the first as the box set
  (Kodi groups sets only in its own Videos window); its set art carries `silocount` ("8 films"), `siloyears`
  ("2001 – 2011") and `silooverview` as text. `mode=info&type=set&dbid=<set>` opens a box set's page.
- **A screensaver** of your library's backdrops and logos, slowly zooming: choose KodiConnectForSilo in
  Settings > Interface > Screensaver.
- **Your ratings.** Rate a film or series from one to five stars (Love it ... Not for me), which Silo's
  recommendations learn from; Kodi's info page shows the current stars.
- **Theme tunes.** A show's theme plays while its page (or one of its episodes') is open, as Plex and Infuse
  play one: Silo's own theme.mp3 beside the show's media, cached on the device, never over your own playback.
- **Dolby Atmos on live UHD channels.** Kodi never passes a live stream's audio through, so IPTV Simple
  channels with UHD in their name or group are tagged `realtime="false"` whenever the playlist changes, and
  their E-AC-3 Atmos reaches the receiver as TiviMate's does.

## Install

Install it from the **im85288 Kodi add-ons** repository, so Kodi keeps it up to date:

1. Kodi: **Settings -> System -> Add-ons**: turn on **Unknown sources**.
2. **Settings -> File manager -> Add source**: `https://kodi.im85288.uk/`, named, say, `im85288`.
3. **Add-ons -> Install from zip file**: `im85288`, then `repository.im85288.kodi.zip`.
4. **Add-ons -> Install from repository -> im85288 Kodi add-ons -> Video add-ons -> KodiConnectForSilo**.

Kodi installs `script.module.requests` and `script.module.websocket` from its official repository.
`inputstream.adaptive` is optional and used for converted (HLS) streams when present. The same repository
has the [Skyline](https://github.com/im85288/Skyline) skin (**Look and feel -> Skin**).

Then open **Add-ons -> Video add-ons -> KodiConnectForSilo -> Sign in to Silo**.

To try a change before it's released, build a zip of the add-on and use **Install from zip file** instead:
`git archive --format=zip --prefix=plugin.video.kodiconnectforsilo/ -o plugin.video.kodiconnectforsilo.zip HEAD`.

## Up Next and skipping intros

When a Silo episode starts, the add-on sends [Up Next](https://github.com/im85288/service.upnext) the
episode, the next one, the credits start from Silo's markers (`notification_offset`, so the popup appears as
the credits begin) and the intro and recap ranges (`skip_segments`, for Up Next's Skip button). Up Next hands
the choice to play the next episode back, and the add-on opens it as the Kodi library item. Episodes Silo has
no markers for keep Up Next's normal timing.

## Widgets

Kodi's own "In progress TV shows" lists every show with some but not all episodes watched. To see Silo's
rows instead, point skin widgets at the add-on:

- **Continue Watching (as in Silo)**: `plugin://plugin.video.kodiconnectforsilo/?mode=widget`
- **Silo home rows**: every row on the profile's Silo home screen (Popular on IMDb, Recently added,
  collections, recommendations...), each a folder usable as a widget
  (`plugin://plugin.video.kodiconnectforsilo/?mode=widget&section=<row id>`).
- **Watchlist, Favourites and History**, kept between visits so they open at once.
- **Coming Soon** (`section=comingsoon`): Silo's calendar for the next 14 days, each show you've started once
  with its next episode, soonest first, captioned "Tomorrow · S2 E5".

Kodi's context menu on a Continue Watching or Next Up card offers **Remove from Continue Watching**: Silo
hides it (an episode's whole show) until it is played again.

Rows list the matching Kodi library items, so art, resume points and play behave as usual. In "what to watch
next" rows a show stands for its next episode; elsewhere for the show. Titles not synced to Kodi are skipped.

## Skyline skin

[Skyline](https://github.com/im85288/Skyline) lays Kodi out like the Silo TV apps, and the add-on
gives it what to show, as Home window properties a skin reads without running the plugin. Other skins can use
the same properties.

- **Pages and rows:** `silo.pages`, `silo.<page>.count` and, for each row, `silo.<page>.<n>.title` / `.path` /
  `.style` (`poster`, `landscape` or `ranked`) / `.type`, following the profile's Silo home and libraries;
  published when the service starts (from last time's copy at once, then fresh) and after every sync.
- **Home's and Requests' cards:** each row's titles as `silo.<page>.<n>.<card>.<field>` in Silo's order, so a
  row draws at once: title and captions, the hero's details and its IMDb, TMDB and Rotten Tomatoes ratings, art, progress, and the marks
  below. Rows further down load through the plugin, whose items carry the same marks as `silo.*` properties.
- **Marks:** `playcount` (a show with every episode watched counts as played), `new` (a show you've started
  with an unwatched episode aired in the last 7 days), `left` (a part-watched title's time left, or "Next
  Episode"), `dismiss` (removable from Continue Watching), `rank` (a numbered Top 10 row) and `place` (a title
  in the first ten of a chart row such as Trending This Week, IMDb Popular or Popular on..., numbered or not).
- **For its pages:** a title's trailers, watchlist state and ambient tint, person pages, collections, More
  Like This, Live TV's catch-up and recent channels, Silo's markers for the seek bar, and the
  playing title's details for the player, with its season and next episode for Episodes and Next Episode
  buttons (`silokodi.playing.season_path`, `.episode_index`, `.next`, `.next_label`). `silokodi.signed_in` says whether you are signed in.
- **TV page** (when Kodi has TV channels, from IPTV Simple's playlist and guide): rows On now (the channels you
  watched last, with what's on), Live sport now (live matches in the guide, one card across a match's channels,
  UHD and English feeds first) and My teams (your teams' matches, and their next fixture from TheSportsDB
  before the guide lists it), as `silo.tv.<n>.<card>.<field>`; the last channel watched plays behind the page,
  following the card you rest on. A match yet to start can have a reminder.
- **Recents** (Skyline's Recents page): three rows as `silo.recents.<n>.<card>.<field>`: Pick Up Where You Left
  Off (catch-up programmes and kept highlights stopped part-way, the BBC account's Continue watching on iPlayer
  and Kodi's part-watched Silo titles: a show's newest episode only, none once a later one is watched; newest
  first), Channels (the TV page's recent channels) and Places (Match centre, Sports, Multiview, Cameras, Skyline's
  Home page and YouTube, as you open them; `tv.icon` and the weather's sky as `art.landscape`). Each card carries
  its hero's buttons: `recents.verb` (Resume, Watch or Open) for `tv.play`, `recents.start` (from the beginning)
  and `recents.remove` (an iPlayer programme leaves the BBC account's Continue watching too). A Silo title's card
  has Home's hero fields (`art.clearlogo`, `mpaa`, `badge1`-`3`, `dv`, the ratings and Home's `hero.detail`) and
  the colour Home's card for the same title has (`tint`); the others' `hero.detail` says when they were last
  watched or opened.
- **Keys:** with Skyline as the skin, the add-on installs keymaps in `userdata/keymaps`: Live TV's (OK the
  overlay, long OK the guide, Left recent channels, Right the mini guide), the player's (Back stops, or
  dismisses the pause screen), Home's (Menu and long OK open Silo's menu on every Skyline page) and the info
  page's Back (to the page it was reached from), and takes them away for any other skin.
- **Cameras** (with a camera server set): `silokodi.cam.count` and `silokodi.cam.<n>.id` / `.name` / `.kind` /
  `.image`, for Skyline's Cameras page (window 1185) and doorbell panel (window 1196, `silokodi.cam.door.*`).
  See Cameras below.
- **Multiview** (with Live TV from an IPTV playlist server that has it): `silokodi.mv.count`, `.shape`,
  `.layout`, `.most`, `.sound`, `.live`, `.note` and `silokodi.mv.<n>.name` / `.now` / `.logo`, with a goal
  in a tile's match as `silokodi.mv.<n>.goal` / `.goalscore` / `.goalnew`, for Skyline's Multiview page
  (window 1179). See Multiview below.

## Cameras

Home cameras, as the Home app shows them on an Apple TV. The add-on talks to a camera server on your network
(Settings -> Cameras -> Camera server), which needs:

- `/cameras.json`: `{"cameras": [{"id", "name", "kind" ("camera" or "doorbell"), "live"}]}`, `live` being an
  address Kodi can play (RTSP, HTTP);
- `/grid.ts`: every camera in one live video, MPEG-TS over HTTP, 1920x1080, the cameras three a row in 576x324
  tiles from (72, 216), 24 px apart (Skyline draws their names and focus there);
- `/still/<id>.jpg`: a camera's newest still, with its age in seconds in `X-Still-Age`; `?cached=1` for the
  last one kept, without starting the camera;
- `/events?after=<n>&wait=<s>`: `{"events": [{"kind": "ring", "camera", "name", "at"}], "last"}`, held up to
  `wait` seconds until there is one.

The author's runs FFmpeg over Scrypted's rebroadcast streams, with a Scrypted script posting the doorbell's
rings. Kodi plays one video at a time, hence the server's grid: Skyline's Cameras page plays it behind the
page, with each camera's last still until its picture comes. OK plays a camera full screen; Back returns to its
tile. A ring opens the doorbell panel over whatever is on (waking the screensaver) for 30 s, with the
doorbell's still twice a second; Watch live plays it, then starts again what was playing, where it was.

## Multiview

2 to 4 TV channels at once, on Skyline's Multiview page (the TV page's Multiview button). Kodi plays one video
at a time, so the IPTV playlist server Live TV reads (the address in IPTV Simple's M3U setting, less its file)
tiles the channels into one picture, one provider connection a channel, and the page draws names, focus and
the sound mark over the tiles. The server needs:

- `/multiview.json`: `{"tiles" (most channels), "layout" ("side" or "spotlight"), "audio" (0-based tile),
  "chosen": [keys], "channels": [{"key", "name", "number", "now", "started"}]}` (`now`: the programme's title,
  `started`: its start, epoch seconds);
- `/play/multiview.ts`: the picture, MPEG-TS over HTTP, 3840x2160 (Kodi plays it through
  inputstream.ffmpegdirect in timeshift mode, which carries it over a change of channels or layout);
- `POST /multiview/set` (`keys`, `layout`, `audio`), `POST /multiview/audio` (`n`) and
  `POST /multiview/release`: stop at once and answer once the provider has a connection free.

Channels (Up from the tiles) chooses them from every channel the server offers; Side by side and Spotlight set
the layout (Spotlight makes the tile you were on the big one). The sound follows the tile you're on. OK on one of
Spotlight's small tiles makes it the big one; OK on the big tile, or any tile in Side by side, plays that channel
full screen, once the server has let its connections go; Back returns to the page and the picture.
Leaving the page stops the picture and frees the connections.

A goal in the match on a tile you aren't listening to shows on that tile: its edge pulses and a strip along
its foot names the scorer, the minute and the score, for 20 s, so you can move over for the replays. The add-on
finds each tile's match in ESPN's day from the programme's title (both sides named), asks ESPN every 20 s while
the picture is up, and holds each goal until it's in the picture: 48 s after ESPN's time for it, which is how far
behind the author's provider runs (`BEHIND` in `tilegoals.py`). Football only; nothing for the tile you're
hearing, nor for goals scored before the page opened.

## Direct paths

When the Silo server isn't where the media is (on a VPS, say, reading your files over the network), Kodi can
play each file itself instead of streaming it through Silo. Turn on **Playback -> Direct paths -> Play files
directly from my storage** and fill in up to three folder pairs: a folder as Silo sees it (`/media/films`) and
the same folder as Kodi reaches it (`smb://nas/media/films/`, or a folder on the device). **Check direct paths**
tries a few titles from each library and says whether Kodi opens their files, showing a path Silo uses that no
pair holds.

- The library keeps its add-on paths. Playing a title asks the add-on, which looks up the title's file on Silo,
  swaps the folder and hands Kodi the file. A file Kodi can't open there (away from home, a share asleep)
  streams from Silo as before. Silo still has to answer as a title starts.
- Silo shows file paths only to its admin, watching as the admin's own profile, and to accounts allowed to
  curate metadata. Signed in as anyone else, titles stream (the add-on says so once).
- The place in a title still goes to Silo every 10 seconds and when it stops, through Silo's progress sync (its
  route for places written without a session), so resume points, watched marks, Continue Watching and Next Up
  stay in step on every device. A place Silo doesn't take as a title stops is sent again at the next play.
- A title played directly has no Silo session: Silo's dashboard doesn't show it playing, its watch history and
  play statistics leave it out, and Silo never converts it (Kodi plays the file as it is).
- Kodi finds a file's own subtitle files beside it. Subtitles downloaded through Silo come only with its stream:
  getting one while a file plays directly plays the title again from Silo's stream, at the same moment.

## Settings

- **Playback -> Direct paths**: Kodi plays the files from your own shares instead of Silo's stream (see Direct
  paths).
- **Playback -> Highest resolution / HDR this TV shows.** Defaults to 1080p SDR, so Silo converts 4K and
  HDR titles for this device. Set what the TV and Kodi device really support to direct-play everything. For
  an NVIDIA SHIELD on a 4K Dolby Vision TV choose 4K and "Dolby Vision including profile 7", and turn on
  Kodi's own **Settings -> Player -> Videos -> Dolby Vision compatibility mode**, which converts profile 7
  (UHD Blu-ray remuxes) to 8.1. Without the profile 7 option Silo strips such files to HDR10 in a converted
  4K stream, which the SHIELD can't hardware-decode in Kodi; the add-on refuses those with a message.
- **Playback -> Live TV keys** (with Skyline): OK what's on with the playback buttons, Up/Down browse channels,
  Left/Right the recent channels with the one watched before selected (with the banner up, its earlier and later
  programmes).
- **Playback -> My teams** (with Skyline's TV page): your teams, comma separated (`Newcastle United, Newcastle
  Utd`): every name a guide may use for a team.
- **Playback -> Live sport groups** (with Skyline's TV page): a tick list of your playlist's groups for Live
  sport now; none ticked, every group. My teams always looks in every group.
- **Playback -> Top 10 rows** chooses which Home rows Skyline numbers, as Netflix's Top 10 (Skyline's own
  settings open the same choice). Until you choose: rows titled Trending This Week or IMDb Popular.
- **Playback -> Theme music on show pages** (on by default; Skyline's skin settings turn it off too).
- **Cameras -> Camera server** (with Skyline): the address of your camera server (see Cameras); empty, no
  camera button. **Show the doorbell panel** turns the panel off.
- **Sync -> Choose libraries** limits which Silo libraries are synced.
- **Sync -> Rewrite every item** re-fetches every title (use after changing the relay port).
- **Sync -> Remove all Silo items** removes everything this add-on wrote to the Kodi library.

## How it fits together

| Part | File |
| --- | --- |
| Silo /api/v2 client, token refresh | `resources/lib/silokodi/api.py` |
| TV-code sign-in and profile choice | `resources/lib/silokodi/auth.py` |
| Sign-in from the Silo phone app; servers on the network | `pairing.py`, `discovery.py` |
| Silo JSON -> Kodi fields | `resources/lib/silokodi/mapping.py` |
| Kodi video database writer (adapted from PKC) | `resources/lib/silokodi/kodidb.py` |
| Fingerprint sync of movies, shows, seasons, episodes | `resources/lib/silokodi/sync.py` |
| Realtime events | `resources/lib/silokodi/events.py` |
| Playback v3 sessions | `resources/lib/silokodi/playback.py` |
| Loopback relay (artwork, media, plugin <-> service) | `resources/lib/silokodi/relay.py` |
| Background service | `resources/lib/silokodi/service.py` |
| Plugin entry: play, menu, widget rows | `resources/lib/silokodi/plugin.py` |
| Home's rows as properties; titles' details and their cache | `rows.py`, `library.py` |
| Home's saved layout and cards at start-up | `quickstart.py` |
| Watchlist, Favourites, History | `personal.py` |
| Live TV: recent channels, catch-up | `channels.py`, `catchup.py` |
| Skyline's keymaps; context menu items | `keymap.py`, `context.py` |

Items are written with add-on paths (`plugin://plugin.video.kodiconnectforsilo/movies/?mode=play&id=...`), so
playing one asks the add-on, which starts a Silo session and hands Kodi the stream (with direct paths, Kodi gets
the file itself).

Silo's artwork URLs are signed and change daily, so Kodi's art table holds stable local addresses
(`http://127.0.0.1:57578/art/<id>/<kind>`) that the service resolves to Silo's current URL. Kodi caches each
image once.

Only the service refreshes sign-in tokens (Silo rotates refresh tokens); the plugin asks the service over the
loopback relay to start playback and for everything else (`/play`, `/command/...`). Those two routes need a
token the service makes at each start and shares only as a Kodi window property, so another app on the
device, or a web page in its browser, can't send them.

## Known limits

- Don't run Kodi's **Clean library**: it can't check add-on paths and may remove Silo items.
- Seeking far ahead in a converted stream that is still being produced may stall; direct play is unaffected.
  Silo's replan (re-anchoring a converted stream at a new position) isn't implemented yet.
- PIN-protected profiles: if Silo expires the profile proof, sign in again.
- Episodes get their HDR flag from Silo's season listing, which says only "HDR", so Dolby Vision and HLG
  episodes show as HDR10 in skins. Movies show the exact type.
- Skip buttons and Up Next timing need Up Next (service.upnext) with `skip_segments` support.

## Measured against a real server

Syncing a library of 1,077 movies, 525 shows and 28,342 episodes took 54 s the first time and 8 s for a
check with no changes. The media relay moved a 4K remux at about 350 Mbit/s on a Mac.

## Development

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pyflakes resources tests default.py service.py context_dismiss.py
.venv/bin/python -m pytest tests
```

The tests run the sync against Kodi 21's real video database schema (`tests/fixtures/MyVideos131.sql`,
extracted from Kodi's `VideoDatabase.cpp`) and a fake Silo server. CI runs them on Python 3.8 (Kodi 20 on
Android, in the `python:3.8` image), 3.11 (Kodi 21) and 3.14. Kodi's embedded Python can lose
`datetime.strptime` after its first use, so dates are parsed by hand.

## Changes

### v0.74.0 (2026-12-20)
- **Direct paths** (Playback settings; see Direct paths above): for a Silo server away from the media (on a VPS,
  say), Kodi plays a title's file itself from a network share or a folder on the device, found by swapping the
  folder in the path Silo gives (up to three folder pairs), instead of streaming it from Silo. A file Kodi can't
  open there streams as before. Needs a Silo account that sees file paths: the server's admin on its own profile,
  or an account allowed to curate metadata. The place goes to Silo's progress sync every 10 seconds and at the
  stop, so resume points and watched marks stay in step; a place Silo misses at the stop goes at the next play.
  **Check direct paths** tries a few titles from each library and shows a Silo path no folder holds, or a file
  Kodi couldn't open.

### v0.73.0 (2026-12-20)
- **Stopping during a sync:** when Kodi stops the service while a sync scans Silo's catalog (an add-on update, Kodi
  restarting), the scan stops within moments: it checks every 100 titles (films, shows, episodes, the 4K titles to
  relabel, the watch history). The first check used to come with the first write batch, so 2 s after the stop the
  service closed its database under the scan ("Task sync crashed: Cannot operate on a closed database" and a
  traceback) and Kodi killed the service. A task the stop cuts short now ends with one line in the log, not as a
  crash or a failed sync; the next start's sync does its work.

### v0.72.0 (2026-12-20)
- **Recents (Skyline 0.68.0):** Skyline's Recents page, after Sky OS 2.0's (`recents.py`), in three rows. Pick Up
  Where You Left Off: catch-up programmes and kept highlights stopped part-way, the BBC account's Continue watching
  on iPlayer and Kodi's part-watched Silo titles (a show's newest episode only, none once a later one is watched),
  newest first. Channels: the TV page's recent channels. Places: Match centre, Sports, Multiview, Cameras, Skyline's
  Home page and YouTube, as you open them. Each card carries its hero's buttons: Resume (Watch for a channel or an
  iPlayer episode not started yet, Open for a place), From the beginning and Remove (a Silo title also leaves Silo's
  Continue Watching, an iPlayer programme the BBC account's Continue watching). A Silo title's hero is Home's: its
  colour, logo, age rating, cast line, quality badges and ratings.
- **Team reminders:** every half hour the service sets a reminder for each of your team's matches the guide lists,
  on the channels the Sports page offers, unless one is set already or you removed it (removals are kept two days
  past the match). Off with the new "Remind me of my team's matches".
- **Goals in a row (Skyline 0.68.0):** the IPTV playlist server keeps each of your team's goals as a clip
  (`/goals.json`). The match centre offers them on a button and the options panel's Goals list starts with them;
  they play as a playlist (Next skips one), and started from a match that's on, the channel goes live again after
  the last goal.
- **Multiview goal alerts (Skyline 0.68.0):** while Multiview is up, each tile's match is asked about every 20 s. A
  new goal on a tile you aren't listening to shows on that tile for 20 s once it's in the picture: the scorer and
  minute, and the score with the scoring side in bold. Nothing for the tile you hear or for goals before the page
  opened; moving to the tile takes it away.
- Tests and the camera server setting's help text use example addresses.

### v0.71.0 (2026-12-19)
- **Watch highlights (Skyline 0.67.0):** a finished match's centre offers the match's highlights when the IPTV
  playlist server keeps them: its `highlights.py` saves the team's from the provider's catch-up after they air (Sky
  Sports Premier League's "PL: X v Y Hlts", else TNT Sports' shorter replay) and keeps them once catch-up has dropped
  them. `highlights.py` here reads the server's `/highlights.json`; the centre's button (`silokodi.mc.highlights`,
  `mode=highlights&id=`) plays the kept file from its start, and Kodi seeks in it. One no longer kept says so.
- **Results: your team's whole season (Skyline 0.67.0):** the Sports page's and the Sports Hub's Results hold every
  competitive match of the main team's season (Your team, from ESPN's schedule), newest first, up to 60, instead of
  the last six of every followed team, so an older match's centre (and its highlights) can be opened. Club and
  international friendlies are left out; Fixtures still list every followed team's. A schedule kept by an earlier
  version is asked for again at once.

### v0.70.0 (2026-12-19)
- **Multiview from what's on (Skyline 0.66.0):** the Live TV overlay's Multiview button, between Guide and Options,
  and Watch in Multiview in Menu on a programme on now (both shown while the playlist server has Multiview) open
  Multiview's channel list with that channel ticked first. Done starts Multiview in Spotlight with it big and its
  sound on, the others in the guide's order; Back leaves what was playing. A channel Multiview doesn't carry says so.
  While a Multiview tile plays full screen the overlay's button stays hidden (Back returns to the Multiview page).

### v0.69.0 (2026-12-19)
- **A match's moments from catch-up (Skyline 0.65.0):** Menu on a football match that has kicked off offers From
  kick-off, Second half and Goals first, with their times (and how many goals) on the right. Goals lists each goal in
  the panel ("34'  Barnes", the score after it on the right); each row plays the match's catch-up from just before
  that moment, timed by ESPN's match timeline, with one seek once the catch-up plays. A channel that keeps no
  catch-up (Sky Sports Main Event, Football) plays the same match from a channel that does, and the panel's note
  names that channel; Start over plays that one too.
- **Match centre:** OK on a timeline row with ESPN's time plays the match's catch-up from just before that moment.
- **Watch live** from a channel's own catch-up goes live. Before, it did nothing: Kodi took the channel as already
  playing.

### v0.68.0 (2026-12-18)
- **Multiview, Spotlight:** the focus on a small tile only brings its sound; it no longer becomes the big one after
  1.5 s. OK on a small tile makes it the big one (a second OK before that's done does nothing); OK on the big tile,
  on any Side by side tile, or the tile menu's Full screen plays that channel full screen.
- **A review of the whole add-on** (64 fixes, 832 tests). Kodi uses about 50 MB less memory (a fresh start, 3 minutes
  at Home: 411 MB -> 363 MB; the House page 424 MB -> 366 MB), mostly because screens' work is done only while they
  show and values are set or saved only when they change. Fixes you may notice:
  - Library: each season keeps one Kodi row (the first start repairs duplicates); a recorded Kodi id is checked
    before a title is written or deleted through it; a failed sync batch no longer undoes other writes; realtime
    events leave excluded libraries out and work on household profiles; a box set deleted in Kodi comes back with
    its art.
  - Playback: the theme tune's volume stays lowered as set; marking a show watched or unwatched clears its resume
    points; a stop Silo doesn't answer no longer holds the service for 93 s.
  - TV and sports: a reminder shows on its own match's cards only; a match centre opened before kick-off updates
    as the match nears and starts; the TV page's rows are built while the page shows, not every 5 minutes all day;
    iPlayer's and the guide's times no longer vanish when Kodi's Python loses strptime; a clip from 31 December
    reads Yesterday on 1 January.
  - Custom rows keep their items when a listing fails (the NAS asleep, an add-on's error).
  - Privacy: the log no longer carries signed addresses or the IPTV login, and the relay serves only Silo's media
    routes of a playback session.

### v0.67.0 (2026-12-18)
- **Home page (Skyline 0.63.0):** the weather's sky behind it (house.sky: by day or night), and in place of
  Predbat's plan chart a drawn house with moving lines for the power flowing now: house.flow.solar / battery /
  grid / heat / car (in, out or none), and tiles for solar, the home and the grid (house.solar, home, grid).
- **Cameras page:** a strip under the grid: the weather (house.outside.line), the front door's lock (house.door,
  door.ok; from the camera server's /home.json), and the doorbell's last ring, last person, vehicle, animal or
  package seen and last motion (cam.recent.*, from the camera server's /cameras.json recent; motion and sightings
  come from a Scrypted script). The house values are asked every 30 s while the Cameras page shows.

### v0.66.0 (2026-12-18)
- **Multiview:** Spotlight follows the focus as the sound does: resting 1.5 s on a small tile makes it the big
  one, with its sound and the focus; moving through the tiles quicker changes nothing. OK on any tile, big or
  small, plays that channel full screen, as in Side by side (before, OK on a small tile made it big).
- **Multiview:** when the playlist server doesn't answer (restarting, its host rebooting) the add-on asks again a
  minute later, so the TV page's Multiview button comes back then instead of up to 30 minutes later.

### v0.65.0 (2026-12-18)
- **Multiview, a tile's menu:** Menu or a long OK on a tile opens a list for that tile: Full screen, Remove this
  channel (with more than 2) and every channel with what's on now, its own ticked. Another channel changes only
  that tile (one already on another tile trades places); the sound stays with the channel you were hearing.
- **Multiview, Live now** (Skyline's new pill): the channels whose programme the guide marks live, your teams'
  matches first (the Sports page's team and My teams), then matches before other events, earliest first, one
  channel a programme; ticked in the channel list to change before Done. Spotlight with your team big when it's
  playing, else Side by side. With fewer than 2 it says so and keeps your channels.
- **Multiview, Reconnecting:** while the page is up the add-on asks the playlist server every 3 s which tiles'
  streams have dropped and sets `silokodi.mv.<n>.down`; Skyline shows the logo and "Reconnecting…" there until it's
  back. Needs the IPTV playlist server's update (a dropped channel no longer freezes the whole picture).

### v0.64.0 (2026-12-18)
- **Multiview:** Skyline's TV page shows its Multiview button only when the IPTV playlist server has Multiview:
  the add-on asks it (`/multiview.json`) at start, every 30 minutes and as the page opens, and sets
  `silokodi.mv.on`. Only a playlist that is the server's own `live.m3u` is asked; a provider's address never is.

### v0.63.0 (2026-12-18)
- **Multiview:** OK on one of Spotlight's small tiles makes it the big one, with its sound and the focus; OK on
  the big tile (or any tile in Side by side) still plays that channel full screen. Before, a small tile became big
  only by focusing it and pressing Spotlight again, and only tile 2 could. "Changing…" shows only as long as the
  server takes: with the playlist server's update, the sound and Side by side's order switch at once, and a
  layout or a new big tile shows in under a second.

### v0.62.0 (2026-12-17)
- **Multiview (Skyline 0.60.0):** a Multiview button after Sports on the TV page opens a page with 2 to 4 of your
  TV channels at once, side by side (a grid of 4) or with one big (Spotlight). Channels picks them from every
  channel (with what's on now) in Skyline's own list, which stops at the account's connections (Kodi's
  multiselect can't); the sound follows the tile you're on, and OK on a tile plays that channel full screen once
  the server has let its connections go; Back returns to the page. Needs the IPTV playlist server's Multiview
  (see Multiview above); it isn't a channel any more.

### v0.61.0 (2026-12-17)
- **Home page:** the house values feed Skyline 0.59.0's full-screen Home page: the battery and hours left,
  Predbat's action now and next (window, target, rate), the coming steps, the bill today and tomorrow, the lowest
  battery ahead, power now, energy used today, heating and hot water, the car (locked or not), alerts, and the
  weather now and at each of the chart's times (day or night icons by sunrise and sunset). The plan's chart comes
  from the camera server as a picture, kept in the add-on's profile (`house/`), one file per version.
- **Continue Watching is Silo only:** BBC iPlayer's cards are gone from Home's Continue Watching (with them first,
  coming back from YouTube could leave the row blank), and so is its setting.

### v0.60.1 (2026-12-17)
- **Continue Watching without YouTube:** YouTube's cards are gone from Home's Continue Watching. One started its
  video part-way in, and on the Ugoos the picture broke up (the stream changed resolution under Kodi). BBC iPlayer
  stays. The Sports page's YouTube highlights play as before.
- **No house line on the screensaver:** the battery, car and temperature line is gone (a fixed bright line risks
  burn-in on an OLED). The Home panel stays.

### v0.60.0 (2026-12-17)
- **One Continue Watching:** Home's Continue Watching row also lists BBC iPlayer and YouTube (settings: Continue
  Watching from BBC iPlayer / YouTube, both on). iPlayer brings its part-watched programmes and next episodes,
  placed by when you last played that programme in Kodi (ones you only started elsewhere go after Silo's). YouTube
  brings at most 3 videos played in the last 3 days, 2-90% watched, resuming where you stopped. A card's menu
  removes it from the row.
- **Home panel:** with a camera server that answers `/home.json` (the house's values, read from Home Assistant),
  Skyline 0.58.0's bar gets a house button opening a panel: battery, power in use and its price, today's cost, hot
  water, outside, Octopus's next free electricity session and the car. The screensaver shows "Battery · Car ·
  outside" bottom right (setting: on). Without such a server nothing shows.

### v0.59.2 (2026-12-17)
- **Screensaver and skin reloads:** a skin reload while the screensaver ran (Skyline updating itself, or a reload
  by hand) deleted the screensaver's pictures under it, and its next change crashed Kodi. It now checks its window
  is still showing before each change and stops when it isn't.

### v0.59.1 (2026-12-17)
- **Upcoming episodes in your time zone:** Silo gives the network's air date, so a US show's Sunday 20:00 read
  "Airs Sunday" where your poster said Monday. The day now comes from the show's air time in its network's zone
  (Silo's when it knows it, else its country's) moved to Kodi's own zone, as Sonarr gives it.

### v0.59.0 (2026-12-17)
- **Missing and upcoming episodes:** a show's season row on the info page (Skyline 0.57.0) also shows the episodes
  Silo knows about that aren't in your library: upcoming ones marked UPCOMING with the day they air ("Airs Sunday",
  "Airs 27 Dec 2026"), missing ones marked MISSING with the date they aired, and a run of more than three missing
  ones as one card ("4 missing episodes"). OK on a missing episode asks to request the season when Silo allows it,
  and says so when it's already requested or can't be.

### v0.58.0 (2026-12-17)
- **Info page's Audio and Subtitles:** the audio track and subtitles a title plays with can be picked on its page
  (Skyline 0.56.0) and are kept on Silo, as Silo's own apps keep them, so the next play and Silo's other apps use
  them; a show's choice covers its episodes. Track names read as Silo's apps write them ("English · TrueHD Atmos ·
  7.1"), languages in full, subtitle formats by name.
- **Info page's Details:** director, writers, studio or network, country and release or air date, as Silo's Apple TV
  app ends a title's page (names cut to three).
- **Info page's colours:** taken from the backdrop's ThumbHash as Silo's apps do: its average, its most vivid hue and
  its shadows.

### v0.57.0 (2026-12-17)
- **Scores from a few votes:** a TMDB or IMDb score from fewer than 20 votes is no longer stored in Kodi's library or
  shown in the hero, the info line or Requests (Pride and Prejudice (2026) showed TMDB 1.0 from 10 votes). A score
  Silo gives no count for is kept.
- **Shows:** "shows" instead of "series" throughout (the library line, theme music settings, the full-sync question).
- **Info page's Also In:** its cards carry their collection's name, so it shows under the poster (Skyline 0.55.0).

### v0.56.0 (2026-12-16)
- **Info page's Also In:** the collections a title is in come with the page's one call to the service and are
  written as a file, as Cast & Crew and Trailers are, so the row shows with the page instead of 0.7-1.0 s later
  (Skyline 0.54.0; older Skylines still ask the plugin).
- **Requests tiles:** the pictures of the Networks, Studios and Genres tiles are kept for a day across restarts and
  fetched five at a time. Silo takes about 1 s per tile, so the first fill after a restart went from 11.5 s to 2.3 s.
- **Feedback:** Sign out says it's done (or why not); "Interested again" confirms as "Not interested" does; Watchlist
  from the options panel reports a failure, as the info page's button does.
- **Settings:** help for Sync now, Choose libraries, Rewrite every item and Remove and re-add; "Highest resolution of
  this TV" and "HDR on this TV"; "series" instead of "TV shows" throughout.

### v0.55.1 (2026-12-16)
- **Cameras page's stills:** opening the page fetches every tile's still at once, and each fetch made the stills
  folder if it wasn't there; on the first opening after Kodi started they raced and all but one failed
  (`FileExistsError`), so those tiles stayed blank until the grid's picture came. The folder is made once, safely.

### v0.55.0 (2026-12-16)
- **Cameras (Skyline 0.53.0):** with a camera server set (Settings -> Cameras), Skyline's bar has a camera
  button. Its page plays every camera live at once: Kodi plays one video at a time, so the server makes one grid
  video, played in the page's video window, and the page draws each camera's name and the focus over its tile,
  with its last still until the grid's picture comes. OK plays a camera full screen; Back (Skyline's or Kodi's
  own) comes back to its tile and the grid starts again. A page left 10 minutes untouched goes Home, as a
  playing video holds off the screensaver; a grid left playing without its page is stopped.
- **Doorbell panel:** the service waits on the server's `/events`; a ring opens a panel top right over
  whatever is on, waking the screensaver, with the doorbell's still twice a second for 30 s. Watch live plays the
  doorbell, and once it stops, what was playing starts again where it was (a film or episode at its time, a
  channel retuned).

### v0.54.0 (2026-12-16)
- **Info opens Silo's page everywhere:** Kodi's own Info on a list filled from a path (Browse, Search, Collection, a
  person's titles, Home's lower rows) opened its bare dialog, with no badges, Watchlist or More Like This. The Info
  key now runs `mode=listinfo`: a library title or box set opens Silo's page, a title Silo hasn't got its request
  page, anything else Kodi's Info. The TV page's cards and the more-requests card keep Kodi's Info, as OK does.
- **Back on an info page returns to where you were:** Kodi can't open an info page over another, so More Like This,
  a box set's films, an episode's Show and a person's titles close the page and open the next, and Back went Home.
  `infotrail.py` keeps a trail of the pages left that way and Skyline 0.52.0's window 1194 sends Back along it
  (`mode=infoback`), with the picked card focused again. The Back keymap is installed only while the skin has 1194.
- **Silo's menu on every Skyline page:** Menu and a held OK on a title in Browse, Search, Collection and a person's
  titles open Silo's side panel (Watchlist, Rate, Mark watched, Not interested) with Kodi's menu under More options;
  the remote's long OK is mapped wherever the keyboard's is.
- **Main rating follows Skyline's rating switches:** Kodi sorts by a title's main rating (Browse's Rating sort, More
  Like This), which was always IMDb's. It's now the first source the skin shows (`skinoptions.rating_order`); when
  the switches change, every title switches over in one update per table (0.3 s on the Ugoos).
- **Times follow Kodi's region clock:** every time of day the add-on writes (Live TV's banner and overlay, the TV
  page, Sports, the match centre) uses `kodi.clock`, so a 12-hour region reads 9:05 PM, as the skin's own times do.
  Time left is worded one way (`mapping.seconds_left`): "35 min left", "2 h 30 min left".
- **Wording:** the side panel words actions as Skyline's buttons do (Mark watched, Rate, More options, Remind me,
  Start over); episode codes are S1 E5 everywhere; the TV page's row titles are Title Case; duplicate strings merged.
- **Plain error messages:** Silo's errors reach the viewer as sentences ("Silo can't be reached...", "Silo said no:
  ..."), the raw error in Kodi's log; the service answering with an error no longer says to restart Kodi.
- **Settings:** one theme music switch (Skyline's settings switch the add-on's own); the Live TV keys setting
  describes today's keys; the dead "Live sport groups" setting is gone.

### v0.53.2 (2026-12-16)
- **Home's catalog rows kept for 30 minutes:** a library update (a resume point, a watched flag) asked Silo for all
  31 of Home's rows again, about 4 s of requests, often to change two values. Rows whose titles change only with
  Silo's catalog (collection, seasonal_themed, recently_added, recently_released: 14 of Home's 18) now keep Silo's
  answer for `ROW_KEEP`, as Discover's rows do; their cards are still built from Kodi's details each time, so
  watched and progress stay current. A catalog change from Silo, or another profile, drops what is kept.
- **Custom rows listed once:** Skin Shortcuts adds `&reload=...` to an add-on widget's address, so one row was kept
  under two addresses and listed twice on every refresh (2.0-3.4 s of the other add-on's Python on the Ugoos). Rows
  are now kept by their address with the reload value emptied.

### v0.53.1 (2026-12-15)
- **Python kept between calls:** `reuselanguageinvoker` (in the `xbmc.addon.metadata` extension, where Kodi reads it).
  A plugin call no longer starts Python and loads the add-on's code each time (0.22 s on the Ugoos): an info page
  opens in about 0.3 s (was 0.5 s) and the plugin's lists answer about 0.2 s sooner. Kodi keeps one such interpreter in
  all, so the first call after another add-on's (YouTube's, say) still starts fresh.

### v0.53.0 (2026-12-15)
- **Movies' and Series' rows published (Skyline 0.51.0):** their first four rows are published as cards with Home's
  (`silo.movies.*`, `silo.series.*`; PUBLISHED_PAGES, PUBLISHED_ROWS), so Skyline shows them the moment the page
  switches: 0.2-0.4 s on the Ugoos (were 2-3 s, each Silo row a Python run of the plugin).
- **Every row as a file:** Home's, Movies' and Series' rows past the fourth are written as playlists in
  `rows/<page>-<row>-<hash>.m3u` (named by content; each card's fields as `#KODIPROP:home.<field>=` lines, path
  `?mode=info`), given as `silo.<page>.<row>.file` and `.cards`; Kodi lists them with no Python run. Home's lower rows
  are full once Kodi has started (were ~8 s), Movies' and Series' fill in 0.5-0.9 s. Up to 50 cards a row. A stop's
  quick publish fetches only Continue Watching and Next Up, keeping the other rows.
- **Faster info page:** its Cast & Crew and Trailers & More rows are written as playlists as the page opens
  (`silo.cast_file`, `silo.videos_file`; items carry `silo.role`, `silo.thumb`, `silo.video.key`), from the title's
  library details and the same Silo lookup as its tint (`command/tint` `videos=1`). They now show with the page, about
  0.5 s after OK (were 1.0-1.6 s). A page with none gets an empty folder (Kodi keeps the info page's lists between
  pages, so an empty path showed the last page's). A request's cast comes from the details already fetched. The
  plugin's `cast` and `videos` lists set the same properties.
- **Fixed:** Kodi lists a playlist only when it holds more than one item (it takes one item for a stream's link), so a
  row of a single title showed empty; a lone item gets a hidden one after it (`node.visible=false`).

### v0.52.0 (2026-12-15)
- **Live hero (Skyline 0.50.0):** from 90 minutes before kick-off the next match's ESPN summary is read (kept 30
  seconds; the Sports page refreshes every 30 while open). While it's on, the hero is the score, the clock (or Half
  time) and the scorers, each player once with every minute ("Ødegaard 52' pen, 75'"); after full time the result
  until the fixture drops off. Before kick-off, "Lineups are in" joins the facts once both sides' are out. Values:
  `silokodi.hub.next.heading`, `.state`, `.versus`, `.centre_label`.
- **Team news:** the match centre's first section before kick-off (`silokodi.mc.news.*`): each Premier League side's
  injured, suspended and doubtful players with the reason, out first. ESPN's injury lists are empty for football, so
  it comes from the Fantasy Premier League's player list (`bootstrap-static`, kept 3 hours as a few KB; ESPN's
  `MAN`/`MNC` are its `MUN`/`MCI`). `silokodi.mc.lineups_out` says whether both lineups are in.

### v0.51.0 (2026-12-14)
- **Your team (Skyline 0.49.0):** the Sports page's Your team button (`mode=sports_team`) lists the Premier League's
  clubs from ESPN (`eng.1` teams, with badges, opening on your current team). The choice is kept in the profile
  (`sports_team.json`) and goes first in My teams; with no teams at all, the Sports page asks before it opens.
- **Main team:** the page is about one club, the first in My teams whose ESPN league is a club league (`eng.1`,
  `esp.1`; not a national side's `uefa.nations`): the table, the backdrop photo and the YouTube highlights follow it.
  Other teams' fixtures and results still show. `silokodi.hub.team.badge` is its badge.
- **Any club's YouTube highlights:** the club's channel is found from TheSportsDB's `strYoutube` (trying its
  spellings of ESPN's names, such as "Bournemouth" for "AFC Bournemouth"), kept 30 days. Its highlights come from
  this season's highlights playlist however it's named ("2026/27 Match Highlights", "MEN'S HIGHLIGHTS 26/27"), else
  from its latest uploads with highlights in the title; women's, U21 and academy ones are left out. Titles in other
  clubs' styles read as scorelines ("HIGHLIGHTS | Real Madrid 5-0 Osasuna | LaLiga" is "Real Madrid 5–0 Osasuna").

### v0.50.0 (2026-12-13)
- **Sports page (Skyline 0.48.0):** the TV page's Sports button opens Skyline's Sports page (window 1186,
  `mode=sports_hub&full=1`): the next match (Remind me or Watch, Match preview) and tabs for On TV, Fixtures,
  Results, Table and Highlights. Scores show everywhere.
- **Match centre** (window 1187, `matchcentre.py`, `mode=match_centre&event=`): OK on a result or fixture, or Match
  preview, reads ESPN's summary of the match: the score and status, each side's lineup in its formation's lines and
  who came on, ten team stats, a timeline of goals, cards and substitutions, each side's last five results, the last
  meetings and the league table around the two sides. A fixture's centre has its Remind me (or Watch), and a live
  match's refreshes while it's open.
- **Highlights:** only your TV teams' BBC iPlayer matches, then the club's own YouTube highlights
  (`CLUB_YOUTUBE`, Newcastle's @NUFC): the season's "Match Highlights" playlist, found weekly on the channel's
  Playlists page and read hourly from its feed, played by the YouTube add-on (`mode=youtube`).
- **Backdrop:** `silokodi.hub.backdrop` is the latest header photo from ESPN's news for your first team that names one
  of its players (its roster), so the page shows your team rather than its opponents.

### v0.49.1 (2026-12-13)
- **Sports Hub pictures:** each Live now card carries its programme's picture from Kodi's guide (`picture`, the
  broadcast's thumbnail: the playlist server's cached Sky picture). Skyline 0.47.1 shows it, and the channel's logo
  when a programme has none.

### v0.49.0 (2026-12-13)
- **Sports Hub (Skyline 0.47.0):** while Live TV plays sport (the channel's playlist group is a sports one, or the
  title is a fixture), the service sets `silokodi.tv.playing_sport` and Skyline's overlay shows a Sports Hub button,
  which opens a panel beside the match (`mode=sports_hub`, `sportshub.py`). Its tabs: **Live now** (live sport on now
  and starting within 3 hours, from Kodi's guide, with the score and clock for football ESPN knows), **Results** (the
  TV teams' last six matches in all competitions), **Table** (the first team's league) and **Highlights** (the TV
  page's BBC iPlayer row). Scores, results and tables come from ESPN's public site API, which needs no key
  (TheSportsDB's free key gives one result and the top five of a table). Only the fields used are kept, in
  `sportshub.json` (about 40 KB): scores for 30 s, results and tables for an hour. The hub opens with what's kept and
  catches up, and the service refreshes it every 30 s while it's open.

### v0.48.9 (2026-12-11)
- **Card pictures:** a row's slots keep their image controls, and Kodi draws a slot's old picture until the new one
  has loaded, so a finished episode's Continue Watching card showed the last title's picture for about half a
  second. Before changing cards, the service puts their new pictures (Home's first, at most 8) into Skyline's
  invisible `silokodi.preload.N` images, waits until Kodi's texture cache has them (at most 2.5 s; only while Home
  shows and the skin has the images, group 9190, Skyline 0.43.6+), then publishes, and clears them a few seconds later.

### v0.48.8 (2026-12-11)
- **Stops on a bad network:** a stop Silo couldn't be told about (Silo unreachable, a timeout) is retried, and if it
  still fails the session stays in the open-sessions ledger, ended at the next start, instead of Silo listing it as
  playing until its own timeout. A progress report lost on the network is logged instead of cutting the service's
  second short.
- **Subtitle brightness:** apply and restore take turns, so a stop just as a title starts can't leave the dimmed
  colour behind; nothing is dimmed if your own colour can't be noted first.
- **Inside:** commands are a table of handlers (`commands.COMMANDS`) with one error wrapper; `ask_service` moved to
  `serviceclient.py`; short background jobs run through `kodi.background`, which logs their errors; the unused
  `more`, `restart_now` and `from_start` modes are gone.

### v0.48.7 (2026-12-11)
- **Subtitle brightness by dynamic range**: Silo's `playback.subtitle_brightness` (settings revision 32) holds a
  percentage each for SDR, HDR and Dolby Vision, per profile or device. As a Silo title starts, Kodi's subtitle
  text colour is scaled by the percentage for what it plays (`VideoPlayer.HdrType`); your own colour comes back when
  playback stops, and at the next start if Kodi stopped mid-film. Text subtitles only: picture-based tracks (PGS,
  VobSub) show as they come.

### v0.48.6 (2026-12-06)
- **Request and Details on a requestable title**: Menu or long OK on a card of a title not in the library (Home's
  Requests rows, the Requests browse page, a request's info page) did nothing useful. It opens the side panel with
  Request (only while it can still be asked for; it still asks first) and Details (its info page).
- **A request's info page lists its cast**: its Cast & Crew list asked for a library title's cast, which a request
  hasn't got; the cast now comes from Silo's request details by TMDB id (with Skyline 0.43.3).

### v0.48.5 (2026-12-06)
- **Multi-episode files keep every episode**: Silo now lists a file holding several episodes (S01E67-E68) as one
  row, the later episodes inside it (`spanned_episodes`, silo-server #5516), so a season's sync would have removed
  them from Kodi's library. The add-on lists each as an episode of its own again: its number, title and
  description, with the shared file, picture and watch state.

### v0.48.4 (2026-12-06)
- **Home keeps its colour behind the side panel**: opening the panel on a Home or TV page card (Menu, long OK)
  now publishes that card's tint (`opt.tint`), read while Home still has focus. Skyline 0.43.1 keeps Home's wash
  in it; before, the wash was hidden under any dialog and Home's left side went near black.

### v0.48.3 (2026-12-05)
- **No spinner over other add-ons' lists**: after a sync changed the library, the service refreshed whatever video
  list was open, which ran another add-on again over its loaded list; now only Kodi's library lists and this
  add-on's are refreshed.
- **Continue Watching sooner after a stop**: Home's other rows reload after its publish rather than beside it
  (about 2 s after a stop on the Ugoos, was 3 s), and Silo confirming a watch state or last-played date Kodi
  already has no longer reloads every row a second time.
- **Cheaper row rebuilds**: Silo's Discover rows on the Requests page are kept for 30 minutes (6 rows asked for
  per rebuild, was 15; a request clears them), rebuilds are at least 8 s apart and a burst of library changes
  reloads the rows once it settles.

### v0.48.2 (2026-11-29)
- **iPlayer in 1080p while a programme is on air**: its only version then is the simulcast, which iPlayer WWW's
  episode route asks for as on-demand video and so got 720p; such a card now plays the HD channel from the
  programme's start (iPlayer WWW's channel route, `watch_from_start`), as live video in 1080p.

### v0.48.1 (2026-11-29)
- **Silo's panel on every Home row**: the rows the add-on lists (Trending This Week, Popular on..., Recently Added
  in Movies) are library items with Kodi's own type and id, so Menu fell through to Kodi's menu; it now opens the
  side panel there too.

### v0.48.0 (2026-11-29)
- **Side panel for Silo and iPlayer cards** (`options.py`, Skyline 0.43.0): Menu or long OK on a Silo card (Home,
  Movies, Series) or an episode or film on its info page (the focused episode card, else the page's own) opens
  the options panel in Home's colour: Resume / Start over, Add to Watchlist, Rate, Mark watched,
  More options (Kodi's own menu, asked for once the panel has closed). iPlayer cards get the same panel; Mark
  watched there also tells the BBC account (iPlayer WWW's cookies, `user/plays`).
- **iPlayer rows**: watched ticks from Kodi's library, Continue watching cards name their episode, and Match of
  the Day's list is asked again every 3 minutes so new highlights turn up.

### v0.47.0 (2026-11-29)
- **iPlayer Continue watching resumes**: iPlayer WWW puts the resume point only on its own list's items, so
  opened by address they started at 0; the address's `resume_time` is now passed as the start (Player.Open's
  resume). The cards show how far in (Kodi's resume position and length) as their progress bar.

### v0.46.0 (2026-11-29)
- **Options panel** (`options.py`, Skyline 0.42.0's window 1181, as Sky's sidebar): Menu on a programme (the banner's,
  the guide's, a TV page card's, or the one on now) opens it with the programme's picture and channel logo and only
  the actions that apply: under way Start over and Watch live; finished Watch on iPlayer (BBC) and
  Watch from catch-up; not started Set or Remove a reminder; a Recent channels card Remove too.
- **From the beginning** (`fromstart.py`): without tuning to the live channel first; BBC channels from BBC
  iPlayer (the programme's episode, its simulcast while on), then the provider's catch-up; others from catch-up.
- Keymaps: the SHIELD remote's menu button reaches CoreELEC as `KEY_MENU`, which Kodi doesn't name (key
  `0xf200`); it's mapped beside `menu` in Live TV, channel browsing, the guide and Home.

### v0.45.0 (2026-11-29)
- **TV page preview in its card** (Skyline 0.41.0): the service publishes the playing channel's Kodi id
  (`tv.playing_id`), so Skyline plays the preview in that channel's Recent channels card, as Sky Stream's, and the
  hero keeps the programme's picture.

### v0.44.0 (2026-11-29)
- **Custom menus' rows kept ready** (`customrows.py`, Skyline 0.40.0): Skyline's custom pages loaded each row from
  its path as the page opened (an add-on's list started its Python each time, 1.4 s; a network folder reconnected
  to the NAS). The service lists every add-on and folder widget of the menu (Skin Shortcuts' properties file) and
  any row asked for, again every 10 minutes (not while a video plays), saved across restarts
  (`custom_rows.json`); the plugin's `custom_row` hands a row its items at once (0.1 s), each opening or playing
  its own address. Kodi's library rows load as before. Pictures are unwrapped as the add-on gave them; a folder's
  files get Kodi's own video thumbnails.

### v0.43.0 (2026-11-29)
- **Whole-minute seeks** (`mode=tv_seek`, Skyline 0.39.0): the provider's catch-up starts only on whole minutes, and
  a seek between them reopened the stream two or three times (~2.5 s each, black). Live TV's Left/Right, held
  Left/Right and the overlay bar's seeks round to a whole minute in their direction: one reopen.
- **Scrubbing** (`mode=tv_scrub`): the overlay bar's Left/Right move a target a minute a press (five once pressed
  quickly), within the programme and no later than live; OK, or Skyline's timer after a 2 s pause, seeks there once.
- **My teams catch-up**: after the live and upcoming cards, the teams' matches (shown live) and highlights from the
  last 2 days on channels with catch-up, one card a programme (latest showing, best feed), newest first.
- Team matching: "England" in "New England" is another team's; a programme word after a team's name
  (Highlights, Hlts, Live...) isn't.

### v0.42.0 (2026-11-28)
- **Match day row**: the playlist's Match day group (its team's channel, each Premier League match, Goal Rush) is
  the first group row while a match is on (not just a lead-in), its cards titled by the match ("Leeds v Coventry",
  a lead-in's too) with the channel below; channels with nothing on are left out. A Match day channel in Recent
  channels is shown the same way. Pictures are the guide's (the playlist server gives every match one).

### v0.41.0 (2026-11-28)
- **Ultra HD on iPlayer** (Skyline 0.38.0): a TV page row of the programmes whose episodes iPlayer has in UHD (ibl
  marks each version `uhd`/`hdr`; there is no UHD list, so the categories are scanned, about 27 calls, kept 6 hours),
  newest first. A film or one-off plays; a series opens its episodes in iPlayer WWW (its mode 121).

### v0.40.0 (2026-11-28)
- **BBC iPlayer** (`iplayer.py`, Skyline 0.37.0): reads iPlayer's public catalogue (ibl) and hands playback to the
  iPlayer WWW add-on (`plugin.video.iplayerwww`, from Kodi's repository); it never asks the BBC for a stream itself.
  TV page rows: Premier League highlights (Match of the Day's per-match episodes, the *My teams* first), the full
  Match of the Day, the BBC account's Continue watching (as iPlayer WWW lists it signed in; the menu key's
  *Remove from Continue watching* uses its Remove) and Most popular. Rows are empty without iPlayer WWW.
- **Watch on iPlayer**: a finished programme on a BBC channel with no catch-up is found on iPlayer by its channel and
  start time (`mode=iplayer_epg`); the guide's OK (keymap: OK in the guide goes through Skyline's `silo_guide_ok`)
  and the banner's OK play it.
- The TV page's rows are rebuilt 10 s after playback stops.

### v0.39.0 (2026-11-27)
- **Long pauses**: playback advertises `paused_timeout_v1`. When Silo ends a session left paused past its timeout
  (silo-server #5180, 15 minutes by default), it answers 410 `playback_session_paused_timeout`; on resume the add-on
  plays the title again from where it was paused (`PlaybackManager.restart_at`), instead of the relay refusing the
  stream and the rest of the watch going unrecorded.
- **Silo notices**: the event socket also takes the `notifications` channel; `notification.created` (a new Next Up
  episode, a request or watchlist title arriving, a request approved or declined) shows as a Kodi notice with the
  title's poster (`notices.py`; setting *Show Silo's notices*, on by default).
- **Also in** (Skyline 0.33.0's info page): `plugin.also_in` lists the library collections a film or series is in
  (`/catalog/items/{id}/collections`, silo-server #4528); each opens the collection's titles.

### v0.38.0 (2026-11-27)
- **Mini TV guide** (Skyline 0.31.0, Right in Live TV): `plugin.mini_cards` builds every channel by number from the
  playing one (`channels.from_playing`), with what's on, when it started, progress, LIVE, what's next and HD / UHD;
  the service publishes them as `silokodi.mini.N.*` with the previous / next channels (on a change and every 30 s),
  so the panel opens with them. A channel with nothing on shows its name.

### v0.37.0 (2026-11-26)
- **Live TV overlay** (Skyline 0.29.0): `on_now_channels` (every other channel and what's on, by number),
  `next_on` (the playing channel's next programmes; OK sets a reminder) and `channel_step` (the channel before or
  after by number, wrapping); the recent row's card is shared as `channel_item`.
- **Previous / next channel card:** `banner.publish_neighbours` publishes `tv.chprev.*` and `tv.chnext.*` (name,
  logo, what's on, picture, time left, live) as the channel or programme changes and every 30 s.

### v0.36.0 (2026-11-26)
- **Restart what's on now:** up to 24 cards (`RESTART_CARDS`), for Skyline 0.28.0's 24 places: with Premier Sports
  and Freeview in the guide about 20 programmes qualify, and the 12 places went to Sky Sports and TNT.
- **TV page:** six guide group rows (`GROUP_ROWS`), so the Match day group still has a row on a match day.

### v0.35.1 (2026-11-26)
- **Stopping:** the service's timers (picture sizes, Live TV banner, trailer cover) go through `later()` and are
  cancelled first as it stops: Kodi waits for every thread of an add-on and kills it after 5 s, so a restart soon
  after the service started (an update) ended with Kodi's 30 s shutdown watchdog. Stopping logs each step's time.

### v0.35.0 (2026-11-26)
- **Recent channels:** the TV page's row includes the channel being watched; Skyline's Left/Right row reloads after
  any switch from it (`recent_reload`, shared by `last_channel` and `play_channel`).
- **Live TV keys:** OK opens Skyline's OK screen (window 1198: what's on and the playback buttons); Left/Right open
  the recent channels row (1196) with the channel watched before selected, without switching.
- **Restart what's on now:** a programme stays to its end (no 10 minutes left rule); in a programme's first
  5 minutes the row offers the one that just ended (`ended_before`), so it stays full around the hour.

### v0.34.0 (2026-11-25)
- **LIVE / UPCOMING:** match cards carry `tv.tag` (LIVE while on, UPCOMING before), fixture cards UPCOMING, for
  Skyline's tags; an upcoming card's text is the time alone (no channel count).
- **Recent channels:** `rows.FIELDS` gains `tv.recent` (and `tv.tag`): the TV page's Remove from recent channels
  read a field that never reached the skin.

### v0.33.1 (2026-11-25)
- **Keys while browsing channels:** the Live TV keymap gains `FullscreenLiveTvPreview` (Kodi looks keys up there
  first during a channel preview, where OK is Select): OK goes through Skyline's OK screen, long OK opens the TV guide.

### v0.33.0 (2026-11-25)
- **Quick guide retired:** Skyline's quick guide is gone (its window opens the TV guide), so the service's
  `quick.py` thread, the `schedule`, `schedule_days` and `play_broadcast` modes and `channels.py`'s schedule helpers
  go; `previous_channel` too (`last_channel` does the same).

### v0.32.0 (2026-11-25)
- **Last channel:** `mode=last_channel` plays the channel watched before the playing one (`channels.previous`), for
  Skyline's Left/Right in Live TV with no banner up.
- **Catch-up logo:** while a programme plays from catch-up, its channel's logo is published as `tv.catchup_logo`
  (Kodi's icon for it is the programme's picture).

### v0.31.0 (2026-11-24)
- **Live TV colour:** the playing programme's tint (`tv.playing_tint`, from the playlist server's `/tints.json` via
  `tvrows.picture_tint`, which also reads Kodi's quoted `image://` addresses) for Skyline's OK screen shade and banner
  card; Coming up next publishes the next programme's (`next.tint`).
- **Channel starts:** a Live TV channel starting sets `live.switched` (`Player.onPlayBackStarted`, Kodi's `pvr://`
  item), so Skyline keeps Kodi's banner for it hidden; cleared after 20 s if Skyline never saw the banner.

### v0.30.0 (2026-11-23)
- **TV page tint:** each card with a picture from the playlist server's cache takes that picture's tint from its
  `/tints.json` (`tvrows.picture_tints`, `add_tints`), so Skyline's backdrop wash follows it as on Home.
- **Backdrops:** a card's own picture comes first (`tvrows.backdrop`), then a known team's fanart, then its league's.
- **Match pictures:** a guide match without one takes TheSportsDB's picture of a fixture between the same sides
  (`fixture_thumb`), else another My teams card's of the same sides (`share_pictures`).
- **Hidden groups:** channels the playlist marks `tvpage="no"` (the server's `IPTV_TV_PAGE_SKIP`) give their group
  no TV page row (`playlist_groups`).

### v0.29.2 (2026-11-23)
- **UHD channels for Skyline's guide badge:** `tv.uhd` is `|name|name|` of the playlist's channels marked
  `realtime="false"` (the playlist server's UHD ones; `tvrows.playlist_uhd`), published as the TV page gathers.
- **Restart row lengths and quality:** `restart.N.length` ("1h 30m", `tvrows.length`) and `restart.N.quality`
  (HD/UHD).

### v0.29.1 (2026-11-23)
- **Lead-ins count down:** a "Next: <event> at 18:25" programme (the playlist server's lead-in before an event) has
  `left` "Starts in 47 min" (`tvrows.starts_in`), no `percent`, and no times in `hero.facts`.
- **Group rows with nothing on are hidden:** a guide group none of whose channels has a programme now has no row
  (Match day between its team's matches); the rows after it move up.

### v0.29.0 (2026-11-23)
- **Restart what's on now** for Skyline's TV guide, as Sky Stream's: programmes on now on catch-up channels, 5 min
  in with 10 to go, recently watched channels first (`plugin.restart_choices`, filler left out), kept published by
  the service as `restart.N.*` (each minute and as the guide opens); OK plays one from its start (`play_catchup`).
- **Left/Right in Live TV:** `silo.live.step` -1/1 (held -2/2); Skyline seeks 10 s (5 min) unless the banner is up,
  when they step its programmes as before.
- **The banner's next programmes:** `tv.nextN.*` for the channel Kodi's banner shows, `banner.nextN.*` for the
  programme Left/Right stepped to (a channel's programmes kept 5 minutes).
- **Removed:** the Start from the beginning note (`liveprompts` keeps Coming up next).

### v0.28.0 (2026-11-23)
- **Coming up live** (`tvrows.upcoming`, row `upcoming` between the group rows and Catch up): live programmes
  starting within 12 h on any channel except news ones, one card an event across its channels (titles that differ
  only by a competition in front are one), soonest first; OK sets or removes a reminder.
- **Remove from recent channels again:** the TV page's Recent channels cards carry `tv.recent`; the Home long press
  offers the removal (`context.home_menu`), and the row leaves removed channels out until watched again. In Live TV,
  long OK sets `silo.live.longok`: Skyline opens the OK screen's channel menu while it's open, else the guide.

### v0.27.1 (2026-11-23)
- **Tidy-up:** the mini guide's plugin modes (`mini_grid`, `mini_shift`), grid helpers and tests are removed; Skyline
  0.19.2 drops the window that used them. Its cache (`mini_guide.json` in the add-on's profile) is no longer written.

### v0.27.0 (2026-11-22)
- **TV guide logo:** Skyline's Sky Stream guide shows the focused programme's channel logo at its top; Kodi 21 has no
  logo label for guide programmes (their `ListItem.Icon` is the picture), so a thread looks at the guide's focused
  channel every 0.1 s and publishes `guide.logo` and `guide.logo_for` (logos from `tvrows.channel_logo`, cached with
  the channels' current programmes).

### v0.26.1 (2026-11-22)
- **Start from the beginning once:** leaving full screen (the TV guide) and coming back offered the same programme's
  start again; each channel's programme is offered once, and a channel started over stays behind live (no Coming up
  next) until another channel is watched.

### v0.26.0 (2026-11-22)
- **Live TV banner, as Sky's:** Left and Right step through the channel's programmes, earlier (catch-up) and later,
  in Skyline's banner window 1183 (`banner.py`, `mode=banner_step` / `banner_play`, published as `banner.*`). OK
  plays an earlier one from catch-up, the one on now live, or sets or removes a later one's reminder.
- **Pictures and LIVE:** the banner, the OK screen's tiles and the TV page carry the programme's picture and the
  guide's Live category (`tv.banner_picture`, `tv.banner_live`).
- **Start from the beginning and Coming up next** (`liveprompts.py`): tuning in to a catch-up channel more than
  2 minutes into a programme (with 5 left) offers its start for 10 s (`startover.title`; OK in Skyline seeks and
  sets `startover.done`); a programme's last 2 minutes note the next one for 20 s (`next.title`, `next.time`,
  `next.picture`).
- **TV page rows:** Recent channels, then one row for each of the guide's groups (up to five), Catch up and My
  teams; Live sport now is gone, with its setting.
- **Keys:** long OK in Live TV opens the TV guide; the quick guide (Left) and mini guide are gone from the keymap.

### v0.25.0 (2026-11-21)
- **Catch up row (Skyline's TV page):** live matches that ended in the last 24 h (one card a match, its best feed)
  and what the six most recent channels showed in the last 6 h, only on channels with catch-up, newest first. A
  card plays its programme from catch-up (`mode=play_catchup`: the broadcast with that start in Kodi's guide).
- **Time left on live cards:** `left` ("35 min left") on On now, Live sport now and My teams cards on now.
- **On now updates after watching:** the TV rows are rebuilt 5 s after a channel is watched full screen or Live TV
  stops, not only every 5 minutes; the preview changing channel doesn't count.
- **Start again:** `tv.playing_archive` says whether the playing channel has catch-up, for Skyline's hero button.

### v0.24.0 (2026-11-19)
- **Ratings on Silo's 1 to 10:** Silo moved personal ratings from 1-5 stars to 1-10, shown as five stars with
  halves (silo-server #4398). The Rate menu sent 1-5, which Silo then read as half a star to two and a half, and
  read 8 back for four stars. It now offers the ten ratings, whole stars with their words and the halves between,
  and sends and reads 1-10. Ratings given from Kodi between the server's update and this release went in at half.
- **Episodes left on Home's cards:** `home.episodes_left`, for a show started and not finished, as Silo's apps put
  it in the poster's corner (Skyline 0.15.0). A show not started has none.

### v0.23.1 (2026-11-19)
- **Blank Continue Watching card after a start:** Home first draws the cards saved last time, and a card's series
  art link may have expired by then. The relay can't renew one card's link on its own (the rows are published
  again a moment later), so it turned Kodi away, and Kodi never asks again under an address that failed in its
  session: the card stayed blank until the skin was reloaded. Such a card now gets a new address (`?retry=`, which
  the relay ignores) once the rows bring its current link.

### v0.23.0 (2026-11-17)
- **Browse channels before switching (Live TV keys):** Up and Down send Kodi's Down/Up rather than Channel
  Down/Up, so with Kodi's *Confirm channel switch* on (its default) they show the channel above or below in the
  banner without leaving the one playing, and OK watches it, as Sky's mini guide; off, they switch at once.
- **Mini guide (long OK in Live TV, Skyline 0.14.3):** `?mode=mini_grid` lists the playing group's channels, each
  with what's on in four half-hour columns (`silo.c<n>.*`, the playing channel marked) for Skyline's window 1198;
  `?mode=mini_shift` moves it a half hour past either edge, a day back into catch-up and two ahead. Kodi's guide
  is kept five minutes between moves. The playing group is read from Kodi: a name like "UK | Sky Sports" can't go
  in a plugin path, as Kodi takes what follows a `|` for the address's options.

### v0.22.0 (2026-11-15)
- **Early resume:** a resumed title starts a little before where it was left (Playback > Resume a little earlier:
  Off, 3, 5 or 10 s; 3 by default, as PlexMod for Kodi), as playback can only begin on a keyframe. Direct play
  seeks back after Kodi's own jump; a converted stream asks Silo for the earlier start. **Rewind a little when
  unpausing** (off by default) does the same after a pause of more than 5 seconds.
- **Sharp pictures for 4K menus:** Kodi caches posters at most 720 high and backgrounds 1080, so 4K menus showed
  Silo's 4K pictures soft. With 4K menus the add-on offers once to raise `imageres`/`fanartres` (1440/2160, and
  lanczos scaling) in `advancedsettings.xml`, keeping the rest of the file, never lowering a value, backing it up
  first; it offers them back when the menus are HD again, and a settings button does either.
- **A skin's settings, through the add-on:** `?mode=skin_state`, `skin_option`, `skin_choice` and `skin_reset`
  let a skin switch this add-on's screensaver as Kodi's (putting the previous one back), Kodi's spoiler setting for
  unwatched episodes, the screensaver delay, the theme volume, rewind on unpause and My teams, shown as skin
  booleans and strings (Skyline 0.13.0).
- **Theme music volume** (50% by default): Kodi's volume is lowered while a theme tune plays and put back as it
  stops or anything else starts. The screensaver leaves out logos when the skin says.
- **Dolby Vision profile apart:** badges and the Version line no longer carry it; it comes as `silo.dv` (and `dv`
  on Home cards and what's playing) so a skin adds it at once when its option is on. Films are written once more.
- **Episode pictures:** Home cards carry an episode's own picture (`art.still`) beside its show's.
- **Requests:** a library title's background takes its poster's colour, not Silo's Available green.

### v0.21.4 (2026-11-14)
- **Settings that stick:** Kodi's add-on settings screen saves its own copy of the settings when it closes, over
  anything saved while it was open. Sign-in (started from that screen) asked what the TV shows and saved the
  answers, which then came back as 1080p and SDR. Actions on the screen (Choose libraries, Top 10 rows, the
  display question) now close it first, so Kodi rereads the settings, save, and open it again; sign-in leaves the
  display question for Home.
- **Slow rows explained:** a row taking over a second logs `Row …: N items, Silo x s, library details y s (n asked
  of Kodi)`, to see on very large libraries (89,000 films, a million episodes) whether Silo or Kodi's library is
  slow.

### v0.21.3 (2026-11-14)
- **Dolby Vision profile:** badges and the info page's Version line name the profile as Dolby writes it, with
  its base layer's compatibility: `DOLBY VISION 7.6` (UHD Blu-ray), `8.1` (HDR10-compatible), `5`. Films get it
  in one rewrite after updating (45 s for 1,166 films on a Ugoos). Season listings don't name an episode's
  profile, so Dolby Vision episodes get it from their details after each sync, in batches of 100 with a pause,
  stopping when Silo rate-limits (HTTP 429) and resuming next sync. A Silo-style skin shows it from `silo.dv` or
  the `silodv` art extra (Skyline 0.12.2).
- **Power cuts:** every file the add-on keeps is written to a temporary copy, flushed and swapped in;
  `account.json` keeps a last-good copy, read if it's unreadable (no sign-out, same device id); a damaged
  `silokodi.db` is set aside and rebuilt from Silo.
- **Picture-only updates reload no rows:** a Silo update that changes only a title's pictures no longer marks the
  library updated, so a burst of new backgrounds doesn't reload every row on every page.

### v0.21.2 (2026-11-14)
- **Screensaver logos and whole backgrounds:** Kodi lays add-on windows out on a 1280x720 grid, not 1920x1080, so
  the screensaver drew each background too large (only its top left showed) and put the logo and name below the
  bottom edge. Its layout now scales to the window's size.
- **No home screen behind it:** a black base sits under everything, and each background and logo load first on
  transparent layers, then appear together. Pictures come from Kodi's cache again (they were fetched fresh each
  time), so one shown before appears at once.

### v0.21.1 (2026-11-14)
- **Picture cache cleared for you:** when the picture size changes (4K menus on or off), the add-on also removes
  Silo's pictures from Kodi's cache, through Kodi's own interface, so they download again at the new size. Only
  Silo's pictures go; nothing needs deleting by hand.
- **No blank logos:** Kodi asks for a show's poster, background and logo at once. When the add-on had to ask Silo
  for the show's links again, the first request did and the others were turned away as tried recently, which Kodi
  showed as a blank picture; they now wait for that request and use its links.
- **Screensaver without flashes:** a new backdrop on the lower layer loads for three seconds under the upper one
  before that fades out. Shown at once, a 4K original still loading left the layer empty and Kodi's home showed
  through.

### v0.21.0 (2026-11-14)
- **4K artwork:** when Kodi draws its menus at 4K (as CoreELEC p3i T5 does by default), the add-on asks Silo for
  wider pictures: backgrounds and title logos at their full size (TMDB's originals, backgrounds up to 3840 wide)
  and posters at 1000 wide where Silo has them. Silo's usual "large" pictures (1280-wide backgrounds, 500-wide
  logos) were stretched on 4K menus. On 1080p menus nothing changes. When the size changes, stored picture links
  are dropped once so each picture is fetched again at its new size; home-row cards keep theirs until the rows are
  rebuilt, since one can't be fetched alone. Kodi's own cache shrinks large pictures unless `advancedsettings.xml`
  raises `imageres` (1440) and `fanartres` (2160); clear its Thumbnails afterwards to see the difference.

### v0.20.0 (2026-11-13)
- **Subtitles as Silo picks them:** when a title starts, the add-on puts on the subtitle Silo's apps would, from
  the profile's settings as the title resolves them (subtitle language, Auto/Always/Off, show forced subtitles,
  library overrides included). Auto with English audio shows the English forced track, for films such as Argo
  with foreign-language scenes. A show's remembered choice still comes first, and the add-on only ever puts a
  track on: when Silo's settings call for none, Kodi's own choice stands.
- **Named subtitle files:** Silo's subtitle files reach Kodi with their language and forced flag in their name
  (English.en.forced.srt), so Kodi lists them by language and can pick them.

### v0.19.0 (2026-11-13)
- **Shuffle a collection:** `mode=shuffle&scope=collection` plays a random title of a Silo collection, unwatched
  first (a show at its next episode), for the Shuffle on Skyline's collection page. With no id it uses the
  collection Skyline has open.
- **Collection backdrops that last:** a collection card's backdrop is the relay's address for its first title's
  picture, not Silo's signed link, which stopped working after a day on a collection added to Home.

### v0.18.3 (2026-11-12)
- **Paused films no longer end:** while Kodi is paused it reads nothing, so the relay's connection to Silo sat
  idle and was closed. On resume the relay's read failed, Kodi played what it had buffered and then ended the film
  as if finished, back to Home. The relay now asks Silo for the rest from the byte it reached and carries on (up
  to 3 reconnections in a row, and only with an answer that starts exactly there).

### v0.18.2 (2026-11-12)
- **4K labels for titles with two copies:** 0.18.1 plays a title's best copy, but titles synced before it kept
  the label of the copy Silo listed first (often 1080p), since a sync rewrites a title only when Silo changes it.
  Once per library, the first sync after updating asks Silo for the titles with a 4K file and rewrites the ones
  Kodi labels below 4K; nothing else is fetched again. Episode labels now come from the best copy too.

### v0.18.1 (2026-11-12)
- **Best copy of a title:** a title with several copies (a 1080p and a 4K file) played Silo's first-listed copy
  or the last one played. Silo lists them by file id, so an older 1080p copy came first, and once played the
  server's `last_file_id` kept Kodi on it, even after reinstalling Kodi. The add-on now ranks them as Silo does for
  its own default (resolution, then HDR, then size) and plays the best that fits the Highest resolution setting.

### v0.18.0 (2026-11-12)
- **Asks what the TV shows:** the Playback settings (highest resolution and HDR) default to 1080p SDR, so a 4K TV
  got 1080p until someone found them; changing Silo's own quality setting doesn't reach Kodi. The add-on now asks
  once, after sign-in, or on Home for someone already signed in who never changed them, starting on what Kodi
  reports (`System.SupportedHDRTypes`, `System.ScreenHeight`). Dolby Vision profile 7 is never preselected.

### v0.17.2 (2026-11-12)
- **Artwork port freed on update:** Kodi unregisters an add-on before stopping its service, so the service's
  shutdown failed ("Unknown addon id") before closing the artwork relay. Kodi killed it after 5 s and the port stayed
  taken until Kodi restarted: "Port 57578 is in use, so Silo artwork will not load". The shutdown now closes the
  relay first and finishes inside Kodi's 5 s. The first update from 0.17.1 runs the old shutdown, so it can still
  show the message once: restart Kodi.

### v0.17.1 (2026-11-08)
- **Skyline's TV page:** Back from its rows and buttons goes to the TV tab, as on the other pages. Kodi's Home
  goes full screen on Back whenever something plays, and the page's preview always does.

### v0.17.0 (2026-11-08)
- **Skyline's YouTube page removed:** the YouTube Android app does it better. Its rows, their fetching, the
  extra YouTube channels setting and the YouTube window's keys are gone. Fetching the rows inside Kodi had cost
  ~60 MB that a 2 GB SHIELD then lacked to start 4K, and a fetch during 4K playback stuttered it. Trailers and
  Trailers & More still play through the YouTube add-on.
- **Skyline's TV page:** My teams is the last row, after On now and Live sport now.
- **Install** from the im85288 Kodi add-ons repository (see Install).

### v0.16.0 (2026-11-07)
- **Skyline's YouTube page:** Recommended, Subscriptions, Trending, Watch later, History and Liked as cards, with
  the subscribed channels and their newest videos for its Subscriptions screen, fetched one list at a time in the
  background and published, so the page opens at once. The fetch runs only while the remote is left alone
  (watching included): Kodi's "Loading directory" dialog takes the remote's keys while a list loads, and a key
  stops the fetch after the list it's on. Titles lose emoji Kodi can't draw; views, age and length are on the
  info line; streams say Starts, Premieres or LIVE (their rows fetched again, fresh, once they're due).
- **Channels' videos:** a channel's uploads playlist, so its live recordings are there too.
- **Extra YouTube channels:** a setting for channels YouTube leaves out of the add-on's subscriptions (the
  YouTube app lists them); their handles, such as @BrianMenard, add them and their newest videos.
- **Subscribe:** the YouTube menu key on a video offers Subscribe to its channel.

### v0.15.0 (2026-11-07)
- **Skyline's TV page:** rows of My teams (the teams in Settings › Live TV), On now (the channels you watched
  last, with what's on) and Live sport now (live matches in the guide, one card across a match's channels, UHD
  and English feeds first). OK plays a channel, offers a match's channels, or sets a reminder for one yet to
  start. The last channel watched plays behind the page, and switches to the card you rest on for 3 seconds;
  channels only previewed keep their place in On now and the recent channels.
- **TheSportsDB:** your teams' fanart and next fixture (a card before the guide lists it), and leagues' fanart,
  as backdrops after the programme's own picture. Its free key allows few calls, so answers are kept for days.
- **Live sport groups:** a tick list in Settings › Live TV keeps Live sport now to chosen playlist groups; My
  teams still looks in every group.

### v0.14.2 (2026-11-07)
- **Back in Skyline's TV guide:** returns to what's playing, and twice in a row leaves Live TV (needs Skyline's
  window 1189); with nothing playing, it goes from the timeline up to the channel groups.

### v0.14.1 (2026-11-07)
- **Your audio language:** Kodi plays the audio track Silo picks for your profile (its audio language for the
  series, library, device or profile), as Silo's apps do. A file with another language first, such as a MULTi
  release with French as its default track, no longer plays in that language.

### v0.14.0 (2026-11-07)
- **Not on server:** with the TMDb Helper add-on installed, Skyline's person page lists the person's titles that
  aren't in the library. OK opens a title's request page; the menu key or a long OK offers Request directly, which
  still asks first. Their most popular credits come first; talk and news shows and titles with no year are left out.
- **No stuck sessions:** if Kodi is closed or crashes during playback, the next start ends that session on Silo,
  which otherwise listed it as playing (or paused, for 30 minutes) in its Activity page.
- **Play key:** under Skyline, the remote's Play/Pause on a library title's card in any row of Home, Movies or
  Series plays it, as the hero's Play does (a film from where it was left, a show at its next episode).

### v0.13.1 (2026-11-06)
- **Sync problems show:** when syncs keep failing because of something Silo or the add-on did, Kodi now says so,
  at most once a day, rather than only writing it to the log.
- **Missing films:** a sync that failed part way could leave records of films Kodi no longer had, and later
  films then overwrote each other's library rows. That can't happen now, and each sync restores any film it
  affected.

### v0.13.0 (2026-11-06)
- **Renamed:** SiloKodiConnect is now KodiConnectForSilo (`plugin.video.kodiconnectforsilo`), following
  [Silo's naming policy](https://github.com/Silo-Server/siloserver.org/blob/main/TRADEMARK.md). Kodi installs it
  as a new add-on. On its first start it turns the old one off, copies its sign-in, settings and sync records,
  and updates the library's paths, so nothing needs signing in or syncing again. You can then uninstall the
  old add-on.
- **Syncing again:** Silo took its list of box sets out of its API on 3 November, which stopped each sync
  after Movies, before TV. Box sets are now found through their films, a few hundred films per sync, and a box
  set problem can no longer stop a sync.
- **Skyline's YouTube page:** Search lists your past searches and Back steps through them, and a section's
  first row takes focus once it has loaded.

### v0.12.3 (2026-11-03)
- **Skyline's YouTube page:** its search box opens the keyboard and the page shows the YouTube add-on's
  results; Back closes them for the page's Home. The menu key on a video offers Play, or Play choosing
  its quality first, as the YouTube app's menu does.

### v0.12.2 (2026-11-03)
- **Steadier service:** an unexpected error in its once-a-second loop is logged and the loop goes on
  (before, syncs, row refreshes and progress checks stopped until Kodi restarted).
- **No repeated jobs:** progress checks and row refreshes no longer pile up behind a long sync or a film.
- Tests for the service's queue, its main loop, playback stopping, the artwork relay's start-up and the
  plugin's commands.

### v0.12.1 (2026-11-03)
- **Artwork after Kodi starts:** the artwork relay's port opens first thing, so a title Kodi hadn't
  cached yet (newly added) no longer stays blank until the next restart.
- **Continue Watching** follows a finished or stopped episode in about 2 s (was up to 7 s): Home's rows
  are fetched together, straight after playback stops.
- **Full resync** says it started (or that it waits for playback to stop), shows its progress, and
  fetches Silo's artwork again.
- **Remove and re-add every Silo item** (was "Remove all Silo items"): the library comes back at once.

### v0.12.0 (2026-11-02)
- **Remembered subtitles:** an episode starts with its show's subtitle choice, as Silo's apps keep it
  (subtitle-prefs), and a change you make is saved for the next episode, here or in Silo's apps.
- **Card menu:** Remove from Continue Watching, the watchlist, Rate, watched, and **Not interested** (Silo's
  recommendations leave the title out); Home's menu key, and "Silo" in Kodi's context menu elsewhere.
- **Shuffle** (`mode=shuffle`): a random unwatched film, a started show's next episode, or a random episode of
  a show or film of a box set.
- **Play for a skin's hero** (`mode=playitem`) and a short time-left label for Resume (`silo.left_short`).
- **Screensaver:** the library's backdrops and logos, slowly zooming (Settings > Interface > Screensaver).

### v0.11.2 (2026-11-02)
- Subtitles downloaded through Silo (its apps') reach Kodi with the file's own; they were left out.
- `mode=subtitles` (a skin's Search online): Silo's subtitle providers for the playing file; the chosen one is
  stored with the file and playback goes on from the same moment with it showing. A server with no provider on
  says so.

### v0.11.1 (2026-11-02)
- Dates read "21 Oct 2026" (Aired, the playing title's), and each episode carries its air date as text art
  (`siloaired`), so a skin writes every date one way whatever Kodi's region.

### v0.11.0 (2026-11-01)
For [Skyline](https://github.com/im85288/Skyline) 0.4.0, tested on an NVIDIA SHIELD (Kodi 21).
- **Box sets:** Silo's box sets (a TMDB collection's films, in a library with box sets on) become Kodi movie
  sets, with Silo's name, overview and art; a skin's grid can show one card per box set, and a box set opens
  its own page.
- **Ratings:** your 1-5 stars for a film or series, and Rotten Tomatoes' critics' score beside IMDb's and TMDB's.
- **Coming Soon** row from Silo's calendar.
- **Theme tunes** on show and episode pages, from Silo.
- **Dolby Atmos** passes through on live UHD channels.
- **Quick guide groups** on Left, as TiviMate's.
- Watchlist and Mark watched no longer pop up a notification: the page shows the new state.
- **Player buttons:** the playing episode's season and next episode, for a skin's Episodes and Next Episode.
- Plugin rows no longer reload whenever something starts or stops playing (a theme tune made pages lag).

### v0.10.0 (2026-11-01)
For [Skyline](https://github.com/im85288/Skyline) 0.3.0, tested on an NVIDIA SHIELD (Kodi 21).
- **Requests:** Silo's Discover and Yours rows, a full info page, season choice and search.
- **Faster Home:** rows published as cards in Silo's order (no plugin per row), far rows loaded later, a cache
  of titles' details, and Home drawn from last time's copy while the service starts.
- **Remove from Continue Watching**, through Silo's own dismissal.
- **Top 10 rows** chosen in the settings, chart places for a hero's "#3 in ..." line, New Episode and time-left
  marks, Silo's Watchlist, Favourites and History.
- For a skin: trailers, person pages, collections, the Live TV quick guide, catch-up that plays the past
  programme, TiviMate-style recent channels, Showcase player details and keys.
- Sign in from the Silo phone app.
- Fixes: marking unwatched in Kodi reaches Silo right after playback; a late intro with no credits after it
  counts as the credits; SVG logos (which Kodi can't draw) are skipped so the title shows; fully watched shows
  are marked in plugin rows; the relay's commands need a per-start token.

### v0.9.3 (2026-10-25)
- For the [Skyline](https://github.com/im85288/Skyline) skin: the profile's name and avatar (DiceBear
  pictures fetched as PNG; the sign-in token never goes to an outside image host), each title's ambient tint,
  More Like This, an episode's show and season paths, each library's collections with Silo's posters and
  counts, and a `mode=info` route that opens a title's info page.
- Continue Watching from the add-on's menu works again: Silo now addresses home rows by id.
- Browsed Silo rows are named after the row.

### v0.9.2 (2026-10-25)
- Publishes Silo's pages and rows, and whether you are signed in, for the
  [Skyline](https://github.com/im85288/Skyline) skin.
- Widget items carry the hero's details (episode code, air date, age rating, genre, IMDb rating, cast,
  quality badges) and their cast, directors and studios, so info pages list the cast.
- Asks Kodi for a library update only when titles are added or removed: skin helpers rescan on every update.

### v0.9.1 (2026-10-25)
- Sync once per Silo library scan, after Silo goes quiet, instead of a full sync for every scan step: one
  scan on a real server caused ten in 25 minutes. Silo's duplicate legacy `library.changed` event is ignored.

### v0.9.0 (2026-10-24)
First release, tested on an NVIDIA SHIELD (Kodi 21) against a library of 1,079 movies and 28,342 episodes.
- Movies and TV synced into Kodi's library, kept current by Silo's live events; a first sync takes about
  6 minutes on a SHIELD, later checks about 30 seconds.
- Sign in with a TV code; household profiles, PIN profiles included.
- Playback through Silo's playback protocol v3: the original file when Kodi can play it (Dolby Vision
  profiles 5, 7 and 8, TrueHD and DTS passthrough), a converted stream otherwise.
- Watched state and resume points both ways.
- Continue Watching and every Silo home row as Kodi widgets.
- Skip intro and recap, and the Up Next popup at the credits, through Up Next 1.3.0 or later.
- Gentle on small devices: syncs pause while a video plays and hand memory back afterwards.

## Licence

GPL-2.0-or-later. The Kodi database code is adapted from
[PlexKodiConnect](https://github.com/croneter/PlexKodiConnect) (GPL-2.0).
