# ☭ СЕТЕВОЙ ЩИТ · SETEVOY SHIELD

**A Cold War command post for your Pi-hole.** Plug a Raspberry Pi into the TV and watch capitalism's trackers hit the wall, one by one, on a glowing green tube.

![The command post in action, shown with made-up data](docs/demo.gif)

[Watch in higher quality](docs/demo.mp4) · [Full-size screenshot](docs/screenshot.png) · [Poster screen](docs/poster.png) · all data shown is invented

Ads want your eyes. Trackers want your life story. This wants neither, and it keeps score.

## What you get

- **A curved CRT, drawn in real pixels:** phosphor glow, scanlines, and the occasional hiccup of a tired Soviet tube.
- **Network radar** with your devices on it. A blocked request flashes red.
- **ПЕРЕХВАТ!** A stamp slams onto the screen when a tracker is caught, naming the culprit and the target.
- **Enemies of the people:** a leaderboard of who is snooping.
- **Damage to capitalism**, in euros. Deeply unscientific. Very satisfying.
- **A five-year plan**, and a poster when you fulfil it.
- **Comrade Marx**, who comments on your traffic.
- Russian and English on screen. No browser, no desktop: straight to the framebuffer.

![Workers of the world, block ads! Five-year plan poster screen](docs/poster.png)

Under the hood: Pi-hole for blocking, Unbound so your lookups go to the source instead of a big resolver, and HaGeZi's lists doing the heavy lifting.

## Requirements

- Raspberry Pi 3B or better, wired network, HDMI at 1920×1080
- Raspberry Pi OS Lite 64-bit (built on Trixie)
- [Pi-hole v6](https://pi-hole.net) already installed

## Install

```bash
git clone https://github.com/jaccovlasenko/setevoy-shield.git setevoy-shield
cd setevoy-shield
sudo ./install.sh
```

The script installs Unbound and two Python packages, points Pi-hole at Unbound, adds three blocklists (your old gravity database is backed up first) and starts the dashboard on the TV.

## Point your network at it

In your router:

1. Give the Pi a fixed address.
2. Set the **local DNS server (IPv4)** to that address.
3. Set the **local DNSv6 server** to the Pi's `fd…` address (`ip -6 addr`).
4. If the router still hands out its own address over DHCPv6, turn that off, or part of your traffic walks around the wall.

Then reconnect your devices.

## Good to know

- After a restart the boot screen stays up for about two minutes while the radar is developed.
- On a Pi 3B the dashboard uses a bit more than half of one core. DNS always goes first.
- Pi-hole blocks **iCloud Private Relay** by default, so Safari goes through your shield too. Those lookups are not counted as ads.
- A device on a VPN goes around Pi-hole. So does a browser with its own secure DNS.
- YouTube ads come from the same servers as the videos. No DNS blocker will fix that, comrade.
- Strict lists sometimes break a site. Allow it in the Pi-hole web interface.
- The euro counter is `EURO_PER_BLOCK` in `shield.py`. Inflate it at your own ideological risk.

## Credits

[Pi-hole](https://pi-hole.net) · [Unbound](https://nlnetlabs.nl/projects/unbound/) · [HaGeZi DNS blocklists](https://github.com/hagezi/dns-blocklists) · [StevenBlack hosts](https://github.com/StevenBlack/hosts) · DejaVu fonts. Portrait of Karl Marx by John Mayall and the hammer and sickle from Wikimedia Commons, both public domain; the installer downloads them.

An unofficial hobby project, not affiliated with Pi-hole or anyone's politburo.

## License

MIT. Seize it, fork it, redistribute it.
