"""Printers and scanners: what CUPS and SANE report, and what may be sent to them (no Qt, no I/O).

Read as the user, in the C locale, with fixed argument lists (commands.py):

  lpstat -l -e        every destination, one per line: NAME TYPE PRINTER-URI
                      DEVICE-URI. TYPE is "permanent" (a printer added to this
                      computer), "temporary" (a queue CUPS made for a driverless
                      printer while it is used) or "network" (a driverless
                      printer found through DNS-SD, not added)
  lpq -P NAME         the queue of one printer, with the names of the user's
                      own documents (other people's are "unknown")
  lpinfo -m           the drivers: "PPD-NAME DESCRIPTION" per line;
                      "everywhere" is driverless printing (IPP Everywhere)
  lpoptions -d NAME   the user's own default printer (~/.cups/lpoptions)
  scanimage -f ...    the scanners SANE finds (SCANNER_FORMAT)

Changed through cups-pk-helper, the D-Bus service that asks polkit
(administrator for adding and removing printers and for other people's
print jobs; nobody for the user's own jobs): DevicesGet (the printers on USB
and the network, by CUPS's backends), PrinterAdd, PrinterSetEnabled,
PrinterSetAcceptJobs, PrinterSetShared (always off: this computer shares no
printer), PrinterDelete and JobCancelPurge. commands.cups_admin_argv()
builds the calls; the checks below run before it.

Everything that comes from a printer (its name on the network, its make and
model, a device ID, a document name) is untrusted: it is shortened, stripped
of control characters, and never reaches a command line except as a value
checked here.
"""

from __future__ import annotations

import ipaddress
import json
import re
import urllib.parse
from dataclasses import dataclass

from . import viewmodel as vm

MAX_DESTINATIONS = 400
MAX_JOBS = 500
MAX_DRIVERS = 40000
MAX_DEVICES = 200
MAX_SCANNERS = 64

# A CUPS printer name as Boswas makes and accepts them: letters, digits and . _ @ + - (CUPS itself also
# allows other printable characters except space, tab, "/", "\\", "'", '"', "?" and "#").
PRINTER_NAME_RE = re.compile(r"^[A-Za-z0-9_.@][A-Za-z0-9_.@+-]{0,126}$")
DESTINATION_TYPES = ("permanent", "temporary", "network")
# The device URIs a printer may be added with: the backends of CUPS and cups-filters on the image.
DEVICE_SCHEMES = ("usb", "ipp", "ipps", "dnssd", "socket", "lpd")
DRIVERLESS_SCHEMES = ("ipp", "ipps", "dnssd")
MAX_URI = 1024
# A driver (PPD) name of `lpinfo -m`: "everywhere", "drv:///sample.drv/zebra.ppd",
# "lsb/usr/cupsfilters/...ppd", "gutenprint.5.3://pcl-hp_lj_4/expert", "foomatic-db-compressed-ppds:0/...".
DRIVER_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/+@=%,;()-]{0,510}$")
EVERYWHERE = "everywhere"
HOST_RE = re.compile(r"^(?=.{1,253}$)[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?"
                     r"(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)*$")
ADDRESS_PROTOCOLS = {
    "ipp": "Driverless (IPP)",
    "socket": "Raw, port 9100",            # label printers and network print servers
    "lpd": "LPD",
}
DEFAULT_PROTOCOL = "ipp"
# scanimage -f: device, vendor, model and type, separated by tabs.
SCANNER_FORMAT = "%d\t%v\t%m\t%t%n"
SCANNER_DEVICE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:/@%=+,;\[\]-]{0,254}$")
# cups-pk-helper's D-Bus service file: present when the service can be started.
CUPS_PK_HELPER_SERVICE = "/usr/share/dbus-1/system-services/org.opensuse.CupsPkHelper.Mechanism.service"
SANE_DIR = "/etc/sane.d"


def clean(value: object, limit: int = 120) -> str:
    return vm.one_line(value, limit)


def valid_printer_name(name: object) -> bool:
    return isinstance(name, str) and bool(PRINTER_NAME_RE.fullmatch(name))


def display_name(name: str) -> str:
    """A printer's name as people read it: "Office_Laser" -> "Office Laser"."""
    return clean(name.replace("_", " "), 120) or name


def suggest_name(text: str, taken=()) -> str:
    """A printer name made from a make and model ("HP LaserJet M404n" -> "HP_LaserJet_M404n"), not in ``taken``."""
    base = re.sub(r"[^A-Za-z0-9_.@+-]+", "_", clean(text, 100)).strip("_.-+@") or "Printer"
    base = base[:100]
    if not re.match(r"[A-Za-z0-9_.@]", base):
        base = "Printer_" + base
    lowered = {name.casefold() for name in taken}
    name, number = base, 2
    while name.casefold() in lowered:
        name, number = f"{base}_{number}", number + 1
    return name


def valid_driver(name: object) -> bool:
    return (isinstance(name, str) and bool(DRIVER_RE.fullmatch(name)) and ".." not in name
            and not name.startswith("-"))


def uri_scheme(uri: str) -> str:
    return uri.split(":", 1)[0].casefold() if ":" in uri else ""


def valid_device_uri(uri: object) -> bool:
    """A device URI of DEVICE_SCHEMES with a host or path, printable ASCII without spaces, at most 1024 bytes."""
    if not isinstance(uri, str) or not 0 < len(uri) <= MAX_URI or not uri.isascii():
        return False
    if any(ch.isspace() or not ch.isprintable() for ch in uri) or uri.startswith("-"):
        return False
    scheme = uri_scheme(uri)
    if scheme not in DEVICE_SCHEMES or not uri[len(scheme):].startswith("://"):
        return False
    parsed = urllib.parse.urlsplit(uri)
    return bool(parsed.netloc or parsed.path.strip("/"))


def is_driverless(uri: str) -> bool:
    """A printer reached over IPP (on the network, or on USB through ipp-usb) needs no driver."""
    return valid_device_uri(uri) and uri_scheme(uri) in DRIVERLESS_SCHEMES


def connection_of(uri: str) -> str:
    """How a printer is connected, in words: USB, Network, or USB (driverless) for ipp-usb's local address."""
    scheme = uri_scheme(uri)
    if scheme == "usb":
        return "USB"
    host = urllib.parse.urlsplit(uri).hostname or "" if scheme in DEVICE_SCHEMES else ""
    if scheme in ("ipp", "ipps") and host in ("localhost", "127.0.0.1", "::1"):
        return "USB"                 # ipp-usb serves IPP-over-USB printers on the loopback interface
    if scheme == "dnssd" and "._ipp" in urllib.parse.unquote(uri) and "usb" in uri.casefold():
        return "USB"
    return "Network" if scheme in DEVICE_SCHEMES else ""


def address_uri(address: str, protocol: str) -> str:
    """The device URI of a printer added by its address: ipp://HOST/ipp/print, socket://HOST:9100, lpd://HOST/queue.

    ``address`` is an IPv4 or IPv6 address or a host name (e.g. printer.example.com or printer.local); raises
    ValueError for anything else.
    """
    address = (address or "").strip()
    if protocol not in ADDRESS_PROTOCOLS:
        raise ValueError("Choose how to connect to the printer.")
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        ip = None
    if ip is not None:
        if ip.is_multicast or ip.is_unspecified:
            raise ValueError(f"{address} is not the address of a printer.")
        host = f"[{ip.compressed}]" if ip.version == 6 else ip.compressed
    elif HOST_RE.fullmatch(address):
        host = address.lower()
    else:
        raise ValueError("Type the printer's IP address or host name, for example 192.168.1.40 or printer.local.")
    uri = {"ipp": f"ipp://{host}/ipp/print", "socket": f"socket://{host}:9100", "lpd": f"lpd://{host}/queue"}[protocol]
    if not valid_device_uri(uri):
        raise ValueError("That address cannot be used.")
    return uri


# --- destinations and queues ---------------------------------------------------------------------------------

@dataclass(frozen=True)
class Destination:
    name: str
    kind: str                  # permanent, temporary or network
    uri: str                   # the printer's URI at CUPS ("none" for a network printer not used yet)
    device_uri: str            # where CUPS sends the jobs

    @property
    def added(self) -> bool:
        return self.kind == "permanent"

    @property
    def connection(self) -> str:
        return connection_of(self.device_uri)

    @property
    def driverless(self) -> bool:
        return is_driverless(self.device_uri)


def parse_destinations(text: str) -> list[Destination]:
    """The destinations of `lpstat -l -e` (C locale)."""
    found: dict[str, Destination] = {}
    for line in (text or "").splitlines()[:MAX_DESTINATIONS * 2]:
        fields = line.split()
        if len(fields) < 3 or not valid_printer_name(fields[0]) or fields[1] not in DESTINATION_TYPES:
            continue
        uri = fields[2] if len(fields[2]) <= MAX_URI else ""
        device = fields[3] if len(fields) > 3 and len(fields[3]) <= MAX_URI else ""
        if fields[0] not in found and len(found) < MAX_DESTINATIONS:
            found[fields[0]] = Destination(fields[0], fields[1], uri, device)
    return list(found.values())


@dataclass(frozen=True)
class Job:
    id: int
    printer: str
    owner: str
    title: str
    size: int                  # bytes
    rank: str                  # active, 1st, 2nd, ...

    @property
    def own_visible(self) -> bool:
        """CUPS shows the name of other people's documents as "unknown"."""
        return self.owner != "unknown"


_LPQ_LINE = re.compile(r"^(active|[0-9]{1,6}(?:st|nd|rd|th))\s+(\S{1,32})\s+([0-9]{1,10})\s+(.*?)\s+([0-9]{1,15}) bytes$")


def parse_queue(text: str, printer: str) -> list[Job]:
    """The jobs of `lpq -P PRINTER` (cups-bsd, C locale): rank, owner, job number, document, size."""
    jobs = []
    for line in (text or "").splitlines()[:MAX_JOBS + 4]:
        match = _LPQ_LINE.match(line.strip())
        if match is None:
            continue
        rank, owner, number, title, size = match.groups()
        jobs.append(Job(int(number), printer, clean(owner, 32), clean(title, 160) or "Document", int(size), rank))
        if len(jobs) >= MAX_JOBS:
            break
    return jobs


def queue_state(text: str) -> str:
    """The first line of `lpq`: "NAME is ready", "... is ready and printing", "... is not ready"."""
    first = (text or "").splitlines()[:1]
    line = first[0] if first else ""
    if line.endswith("is ready and printing"):
        return "Printing"
    if line.endswith("is not ready"):
        return "Paused"
    if line.endswith("is ready"):
        return "Ready"
    return ""


def size_text(size: int) -> str:
    if size < 1024:
        return f"{size} bytes"
    if size < 1024 * 1024:
        return f"{size / 1024:.0f} KB"
    return f"{size / 1024 / 1024:.1f} MB"


# --- drivers -------------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Driver:
    name: str                  # the PPD name CUPS takes (ppd-name), "everywhere" for driverless printing
    description: str           # make and model with the driver's own words

    @property
    def driverless(self) -> bool:
        return self.name == EVERYWHERE


def parse_drivers(text: str) -> list[Driver]:
    """The drivers of `lpinfo -m`: "PPD-NAME DESCRIPTION" per line; names that are not valid are left out."""
    drivers: list[Driver] = []
    seen: set[str] = set()
    for line in (text or "").splitlines()[:MAX_DRIVERS]:
        name, _sep, description = line.strip().partition(" ")
        if not valid_driver(name) or name in seen:
            continue
        seen.add(name)
        drivers.append(Driver(name, clean(description, 160) or name))
    return drivers


def _words(text: str) -> list[str]:
    return [word for word in re.split(r"[^a-z0-9]+", text.casefold()) if word]


def device_id_fields(device_id: str) -> dict[str, str]:
    """The fields of an IEEE 1284 device ID ("MFG:HP;MDL:LaserJet M404;CMD:PCL,URF;"), keys upper case."""
    fields: dict[str, str] = {}
    for part in (device_id or "").split(";")[:40]:
        key, sep, value = part.partition(":")
        if sep and key.strip():
            fields[key.strip().upper()] = clean(value, 120)
    return fields


def make_and_model(device_id: str, fallback: str = "") -> str:
    fields = device_id_fields(device_id)
    make = fields.get("MFG") or fields.get("MANUFACTURER", "")
    model = fields.get("MDL") or fields.get("MODEL", "")
    if model.casefold().startswith(make.casefold()):
        make = ""
    return clean(" ".join(part for part in (make, model) if part), 120) or clean(fallback, 120)


def rank_drivers(drivers: list[Driver], model: str, *, driverless: bool = False, limit: int = 12) -> list[Driver]:
    """The drivers that fit a printer best: driverless first where the printer can do it, then the drivers whose
    description shares the most words of the make and model (the make alone is not enough), recommended ones
    ("recommended" in their description) before others."""
    wanted = _words(model)
    make = wanted[:1]
    rest = set(wanted[1:])
    scored = []
    for index, driver in enumerate(drivers):
        if driver.driverless:
            continue
        words = set(_words(driver.description))
        if not rest or not make or make[0] not in words:
            continue
        shared = len(rest & words)
        if not shared:
            continue
        exact = all(word in words for word in rest)
        recommended = "recommended" in words
        scored.append((-int(exact), -shared, -int(recommended), index, driver))
    scored.sort(key=lambda entry: entry[:4])
    best = [entry[-1] for entry in scored[:limit]]
    everywhere = next((d for d in drivers if d.driverless), None)
    if driverless and everywhere is not None:
        best.insert(0, everywhere)
    return best


def search_drivers(drivers: list[Driver], query: str, limit: int = 200) -> list[Driver]:
    """The drivers whose name or description contains every word of ``query``."""
    words = _words(query)
    if not words:
        return drivers[:limit]
    found = []
    for driver in drivers:
        haystack = f"{driver.description} {driver.name}".casefold()
        if all(word in haystack for word in words):
            found.append(driver)
            if len(found) >= limit:
                break
    return found


# --- devices found by CUPS's backends (cups-pk-helper DevicesGet) ---------------------------------------------

@dataclass(frozen=True)
class Device:
    uri: str
    device_class: str          # direct (USB), network, file, serial
    info: str
    make_model: str
    device_id: str
    location: str = ""

    @property
    def title(self) -> str:
        return make_and_model(self.device_id, self.make_model if self.make_model != "Unknown" else self.info)

    @property
    def connection(self) -> str:
        return connection_of(self.uri)

    @property
    def driverless(self) -> bool:
        return is_driverless(self.uri)


def parse_devices(text: str) -> list[Device]:
    """The printers of cups-pk-helper's DevicesGet answer, as busctl --json=short prints it.

    The answer is (error text, {"attribute:index": value}); entries without a usable device URI (a bare scheme
    such as "socket", a file or a fax) are left out.
    """
    try:
        document = json.loads(text or "")
        data = document["data"]
        error, table = data[0], data[1]
    except (ValueError, KeyError, IndexError, TypeError):
        raise ValueError("The list of printers could not be read.") from None
    if not isinstance(error, str) or not isinstance(table, dict):
        raise ValueError("The list of printers could not be read.")
    if error:
        raise ValueError(clean(error, 300))
    grouped: dict[str, dict[str, str]] = {}
    for key, value in list(table.items())[:MAX_DEVICES * 8]:
        if not isinstance(key, str) or not isinstance(value, str):
            continue
        attribute, sep, index = key.rpartition(":")
        if sep and index.isdigit() and len(index) <= 4:
            grouped.setdefault(index, {})[attribute] = value
    devices: list[Device] = []
    seen: set[str] = set()
    for index in sorted(grouped, key=int):
        fields = grouped[index]
        uri = fields.get("device-uri", "")
        if not valid_device_uri(uri) or uri in seen or fields.get("device-class") not in ("direct", "network"):
            continue
        seen.add(uri)
        devices.append(Device(uri, fields.get("device-class", ""), clean(fields.get("device-info", ""), 120),
                              clean(fields.get("device-make-and-model", ""), 120),
                              vm.one_line(fields.get("device-id", ""), 512), clean(fields.get("device-location", ""))))
        if len(devices) >= MAX_DEVICES:
            break
    return devices


def busctl_error(text: str) -> str:
    """The error text of a cups-pk-helper answer ({"type": "s", "data": ["..."]}); "" for success."""
    try:
        data = json.loads(text or "")["data"]
        value = data[0] if isinstance(data, list) else data
    except (ValueError, KeyError, IndexError, TypeError):
        return "The printing service gave an answer that could not be read."
    return clean(value, 300) if isinstance(value, str) else ""


# --- scanners ------------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Scanner:
    device: str                # SANE device name, e.g. airscan:e0:HP LaserJet MFP or escl:https://...
    vendor: str
    model: str
    kind: str                  # flatbed scanner, ADF scanner, eSCL network scanner, ...

    @property
    def title(self) -> str:
        if self.model.casefold().startswith(self.vendor.casefold()):
            return self.model
        return clean(f"{self.vendor} {self.model}", 120)

    @property
    def connection(self) -> str:
        backend = self.device.split(":", 1)[0]
        if backend in ("airscan", "escl", "net"):
            return "Network"
        if "libusb" in self.device or "usb" in self.device.casefold():
            return "USB"
        return ""


def valid_scanner(device: object) -> bool:
    return (isinstance(device, str) and bool(SCANNER_DEVICE_RE.fullmatch(device.replace(" ", "_")))
            and not device.startswith("-") and len(device) <= 255 and "\t" not in device)


def parse_scanners(text: str) -> list[Scanner]:
    """The scanners of `scanimage -f SCANNER_FORMAT` (one per line: device, vendor, model, type)."""
    found: list[Scanner] = []
    seen: set[str] = set()
    for line in (text or "").splitlines()[:MAX_SCANNERS * 2]:
        fields = line.split("\t")
        if len(fields) != 4 or not valid_scanner(fields[0]) or fields[0] in seen:
            continue
        seen.add(fields[0])
        found.append(Scanner(fields[0], clean(fields[1], 60), clean(fields[2], 100), clean(fields[3], 60)))
        if len(found) >= MAX_SCANNERS:
            break
    return found
