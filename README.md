# RefluxOS

A console-style gaming OS for a living-room PC, built on [Bazzite](https://bazzite.gg).


## What it does

- Starts straight into the controller menu (Steam Gaming Mode), with no desktop in the way.
- Includes the Nvidia driver, Steam and Xbox controller support from Bazzite.
- Keeps the desktop for the owner: switching to it asks for the owner password,
  and goes back to the console menu without it.
- Shows RefluxOS Home in front of Steam: installed games, streaming tiles
  (YouTube, Netflix, Prime Video, Disney+, Crave, Twitch, Spotify) and
  sleep, restart and shut down. In a streaming app the controller works as
  a pointer (left stick, A to click, B for back, right stick to scroll);
  click the right stick to switch between pointer and arrow keys, and hold
  View + Menu for a second to return to Home. The tiles can be changed in
  `~/.config/refluxos/home.json`.
- Shows the RefluxOS logo and startup animation in place of Bazzite's.
- Updates itself, and can be rolled back to the previous version from the boot menu.

## How it is built

GitHub builds the OS image every day from the files here and publishes it to
`ghcr.io/nowayitsed/console-os`. Installed PCs update from there.

| File | What it is for |
|---|---|
| `Containerfile` | Picks the Bazzite base image |
| `build_files/build.sh` | The changes made on top of Bazzite |
| `system_files/` | Files copied onto the system as they are |
| `disk_config/iso.toml` | Settings for the installer USB image |
| `.github/workflows/` | The automatic builds |

## Installing

1. Install [Bazzite](https://bazzite.gg) from its own installer USB. Choose Desktop,
   Nvidia (GTX 16xx or RTX series), KDE, and Steam Gaming Mode.
2. On first start, switch to the desktop (Steam button > Power > Switch to Desktop),
   open the Terminal app and run:

   ```
   sudo bootc switch ghcr.io/nowayitsed/console-os:latest
   ```

3. Restart. The PC now runs RefluxOS and updates from this repository.

A RefluxOS installer USB of its own is not available yet: the standard image
builder does not recognise Bazzite-based systems ("Build disk images" fails).

## Changing the animations

Replace these two files, keeping their names, and push:

- `system_files/usr/share/refluxos/animations/startup.webm` (shown when the console menu starts)
- `system_files/usr/share/refluxos/animations/sleep.webm` (shown when the PC goes to sleep)

## Power button

It puts the PC to sleep by default. To make it shut down instead:

```
sudo refluxos-power-button shutdown
```

Use `sleep` to change it back, then restart.

## Turning the desktop lock off

```
sudo touch /etc/refluxos/desktop-unlocked
```

Based on the [Universal Blue image template](https://github.com/ublue-os/image-template).

## Xbox button menu (on by default)

A short press of the Xbox button open a
RefluxOS menu (Resume, Keyboard, Quit game or Back to Home, Steam menu, Sleep)
instead of Steam's menu. Holding the button still opens Steam's menu.
`refluxos-guide-button off` turns it off, `on` turns it back on. It works by holding the real
controller exclusively and giving Steam a copy without the Xbox button, so
rumble is not passed through while it is on.

While the Xbox button menu is on, RefluxOS Home also changes how it runs: it is
drawn as an overlay on top of Steam and gets the controller through the same
filter, so Steam no longer shows a "playing" status on the home screen.
Streaming apps still run through a Steam entry, now named "RefluxOS TV". With
the filter off, Home runs the old way as a Steam app.

## Update and settings on Home

The icons at the bottom of Home (press Menu to jump there) include Update, which downloads the newest RefluxOS and then
offers a restart, and Settings for volume, sound output, Wi-Fi,
Bluetooth pairing and profile PINs. The top right corner shows the network and
the battery of wireless controllers.

## Game page, downloads and sounds

Press X on a game tile for its page: artwork, play time, last played, size,
and Play, Open in Steam and Uninstall. The icons at the bottom include Store, Downloads and
Friends; Store and Friends open Steam's own screens. Home plays small
menu sounds (Settings, Menu sounds) and shows a note when a download finishes
or a controller battery is low. The Xbox button menu in a game has Volume
(left and right on the D-pad) and a frame rate counter. The sounds and the
startup chime are made by `branding/make-sounds.py`.

## Profiles

Every Steam account that has signed in on the PC (Steam menu, Power, Switch
account) is a profile. With two or more, RefluxOS asks "Who's playing?" when
the PC starts, and the bottom icons get Switch profile. Switching closes
Steam and starts it again as the other account. A PIN per profile can be set in
Settings. The PIN keeps family members out of each other's profile; it is not
strong security.

## Installer for other PCs

Run the "Build RefluxOS installer" workflow on the Actions page and pick the
graphics card. It publishes a bootable disc image under Releases that installs
RefluxOS directly, downloading it during installation:

- `RefluxOS-installer.iso` for Nvidia GTX 16xx and RTX cards
  (image `ghcr.io/nowayitsed/console-os`)
- `RefluxOS-installer-amd.iso` for AMD and Intel graphics
  (image `ghcr.io/nowayitsed/console-os-amd`)

## Look, non-Steam games and play time limits

- **Settings > Look** picks one of six colour sets and one of three layouts (Games first, Watch first, Games only), plus the background picture. Stored as `theme` and `layout` in `~/.config/refluxos/home.json`.
- **Non-Steam games** that were added to Steam (Heroic for Epic and GOG, Lutris, emulators) show up as normal tiles, with the cover set in Steam.
- **Settings > Play time limits** sets minutes a day per profile, guarded by an optional PIN. The session counts the time a game is on screen (`~/.local/state/refluxos/played.json`), warns five minutes before the end, then gives one minute to save and closes the game.

## Website

`docs/` is a small site for friends with the downloads and the setup steps, served by GitHub Pages.

## Running Steam from Home

`steamctl.py` gives Steam commands through its developer port (8080 on this PC only), so installing, uninstalling, the friends list and the list of owned games work inside Home without Steam's screens. If the port does not answer, Home falls back to opening Steam's own screen. `refluxos-steam-port.service` drops anything that reaches the port from the network. Turn the channel off with `"steam_channel": false` in `~/.config/refluxos/home.json`.
