id: network
title: Network, VPN and Bluetooth
group: Settings and devices
icon: preferences-system-network
summary: Connect to Wi-Fi and wired networks, set up a VPN, and pair Bluetooth devices.
keywords: wifi, wi-fi, wireless, internet, ethernet, lan, ip address, dns, vpn, wireguard, openvpn, bluetooth, pair, headphones, airplane mode, proxy, proxy server, manual proxy, socks, pac, automatic proxy configuration, hotspot, 802.1x, enterprise
---
## Wi-Fi

1. Press `Super+A` and click the arrow of the Wi-Fi tile (or open [Wi-Fi](settings:wifi) in Settings).
2. Choose the network and type its password.

"Forget" in Settings removes a saved network. A company network that asks for a user name and password (an
enterprise or 802.1X network) opens a sign-in dialog with the method and the certificate check your
administrator names.

> Important: Choose "Do not validate" for the certificate only if your administrator tells you to. Without the
> check, someone could imitate the network and read your password.

## Wired networks

A cable normally connects by itself. [Ethernet](settings:ethernet) shows the connection and lets you set a fixed
IP address, DNS servers, or mark the connection as metered. "Properties" shows the addresses and the link speed.

## VPN

In [VPN](settings:vpn) choose "Add VPN" and type in what your administrator gave you (OpenConnect, L2TP/IPsec,
Cisco IPsec or OpenVPN), or choose "From a file" for a WireGuard or OpenVPN file. Then:

- connect and disconnect there, or with the VPN tile in quick settings;
- a password or one-time code is asked for when the VPN connects, unless you saved it.

## Bluetooth

1. Put the device (headphones, a mouse, a keyboard) into pairing mode.
2. Open [Bluetooth](settings:bluetooth), turn Bluetooth on and choose "Add device".
3. Choose the device. If it shows a PIN or a number, confirm it in the dialog.

Paired devices connect and disconnect there and in quick settings; the page shows a device's battery where it
reports one. "Remove" forgets a device.

## Airplane mode

The Airplane mode tile in quick settings, or [Airplane mode](settings:airplane) in Settings, turns every radio
off.

## Proxy

Some networks reach the internet only through a proxy. [Proxy](settings:proxy) in Settings holds your own proxy;
it needs no administrator.

1. Choose "Manual" and type the address and the port of the proxy your administrator named. "Use the same proxy
  for HTTPS" is right for most networks; a SOCKS proxy is optional.
2. Under "Do not use the proxy for", list what is reached directly: host names, domains such as `*.example.org`,
  addresses and networks such as `10.0.0.0/8`, separated by commas.
3. Choose "Save".

"Automatic configuration" takes the address of a configuration file (PAC) instead, beginning with `https://` or
`http://`. "Off" removes what the page wrote.

| Who follows | When |
|---|---|
| Firefox and Thunderbird | At once, also while they are open |
| Chromium and web apps, programs in a terminal, most other applications | After you sign in again |
| System services, the package manager and Boswas Update | Never from this page: an administrator sets their proxy |

"Proxy of this session" at the foot of the page shows the proxy your session started with. If your administrator
set one for the whole device, it is shown there and stays as it is until you save a proxy of your own, which the
page asks about first.

> Important: The page does not accept an address with a user name or a password: the setting is kept where every
> program you run can read it. A proxy that needs a sign-in asks for it in the browser.

## When the internet does not work

Run the Internet connection check in [System > Troubleshoot](settings:troubleshoot). It tests the adapter, the
address, the name servers and a connection, and says what helps. [Advanced network
settings](settings:advanced-network) lists every adapter with its state and lets you turn one off and on. If the
check says that secure websites cannot be reached, the network may need a [proxy](#proxy).
