"""Boswas Scanner: scan documents and pictures to PDF, PNG or JPEG. See boswas-scanner(1).

Scanners are driven through SANE's scanimage (sane-utils): network scanners
that support driverless scanning (eSCL and WSD, through sane-airscan), USB
scanners of SANE's own backends, and IPP-over-USB scanners (ipp-usb).

Modules without Qt
  sane     the scanners, a scanner's choices, the argument lists of scanimage, running a scan, the folder
Modules with QtGui only (no widgets)
  output   the scanned pages to PNG, JPEG and PDF (one page per scan, at its paper size)
Modules with widgets
  window   the window, laid out like Windows Scan
"""

APP_ID = "com.boswas.Scanner"
DISPLAY_NAME = "Scanner"
PROGRAM = "boswas-scanner"
