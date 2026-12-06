# Security policy

## Reporting a vulnerability

Report suspected vulnerabilities in Boswas OS privately to the **Boswas
Security team**:

- **Contact:** `<security contact>` (to be filled in by the owner: an email
  address or web form that reaches the security team, monitored on working
  days)
- **Encryption:** `<OpenPGP key fingerprint of the security contact>` (to be
  filled in by the owner; not the archive signing key)

Do not open public tickets, pull requests or discussions about a
vulnerability before it is fixed and disclosed.

Include:

- **Affected version.** The output of `boswas info`, or the build ID from
  `build/output/*.manifest.txt`; for the Control Plane, `boswas-cp --version`.
- **Component.** E.g. the compositor, the shell, Control Center, the device
  agent, the Control Plane, WinCompat, the installer, the build or release
  tooling.
- **Reproduction.** Steps, a proof of concept if you have one, and the
  impact you see.
- **Classification.** Whether it is a Boswas-specific issue or an upstream
  Debian package issue (see [Scope](#scope)).

## What happens next

The time limits below are proposed; **to be confirmed by the owner**
together with the contact above.

| Step | Time limit (from the report) |
|------|------------------------------|
| Acknowledgement of receipt | 3 working days |
| Triage: confirmed or not, severity (CVSS v3.1 or v4.0), affected versions | 10 working days |
| Fix released to the `stable` channel | critical: 30 days; high: 60 days; medium: 90 days; low: the next regular release |
| Public disclosure (security advisory) | when the fix is released, or 90 days after the report, whichever comes first; later only by agreement with the reporter |

- **Fixes** ship as signed packages through the Boswas repository, out of
  band from the monthly releases, and in the next images
  (`docs/security/support-lifecycle.md`). The repository and its signing
  key do not exist yet (`docs/security/release-signing.md`, "Not done
  yet"); until they do, fixes ship as new images and package versions.
- **Advisories** name the issue, the affected and fixed versions, the
  severity, mitigations, and credit the reporter unless they ask not to be
  named. They are published at `<advisory location>` (to be filled in by the
  owner) and signed with the Boswas archive key once it exists
  (`docs/security/release-signing.md`).
- **CVE identifiers** are requested for vulnerabilities in Boswas code.
- **We will keep you informed** at each step, and agree on any change of
  the timeline with you.

## Scope

**In scope:** everything this repository builds and every `boswas-*`
package:

- the native desktop (compositor, shell, lock and login screens, boot
  screen), the system applications and Control Center;
- the privileged helper `boswas-sysops` and its polkit actions;
- WinCompat (`boswas-winapp`, its sandbox and AppArmor profiles) and the
  Android runtime manager;
- the device agent and the Control Plane (enrollment, mutual TLS,
  certificate renewal, signed policies, the audit trail, the dashboard);
- the security baseline, the installer configuration, the image build, the
  release signing and repository tooling, and the SBOM.

**Out of scope here, reported elsewhere:**

- **Vulnerabilities in unmodified Debian packages:** report them to the
  Debian Security Team (https://www.debian.org/security/, tracker
  https://security-tracker.debian.org/). Boswas OS receives their fixes
  through automatic security updates. Tell us as well if Boswas OS needs a
  mitigation of its own; we coordinate with Debian under their embargo.
- **Third-party products** deployed on Boswas OS (EDR agents, Windows
  applications, Android applications, Flatpaks): report them to their
  vendors.

**Not considered vulnerabilities:** attacks that need root or physical
access to an unlocked, logged-in device; findings that only apply with
development settings (e.g. `policy.privileged_protocols = "all"`);
documented limits (`docs/security/baseline.md`, "Known gaps"), unless you
show a way around the documented control.

**Good faith.** We will not pursue research done in good faith within this
policy: only on systems you own or are authorised to test, without
accessing other people's data, and with the report kept confidential until
disclosure.

## Supported versions

| Version | Supported |
|---------|-----------|
| 3.0 alpha (3.0~alpha1) | Pilot devices only. Fixes ship as new images and package versions |
| 3.x stable releases | Until the end of Debian 13's security support, subject to the owner's support commitment (`docs/security/support-lifecycle.md`) |
| Earlier versions | No |

## Security principles for contributors

- **No credentials, tokens or private keys in the repository or images.**
  `test.sh` scans for key material. Repository signing keys stay in the
  key-custody process of `docs/security/release-signing.md`.
- **No hidden accounts, backdoors or undocumented remote access.**
  Administrative access is explicit and auditable.
- **Untrusted installers never run as root.**
- **No security through obscurity.** Controls are documented in
  `docs/security/baseline.md` and measured by `boswas status`
  (`docs/security/benchmark.md`).
- **Privacy commitments in `docs/security/privacy.md` are binding.** No
  keystroke logging, no screen capture, no silent inspection of personal
  content.
- **Prefer Debian's mechanisms.** Never modify files owned by Debian
  packages; ship drop-ins.

## Baseline

See `docs/security/baseline.md` for the implemented controls, how
`boswas status` reports them, and the known gaps of v3 alpha;
`docs/security/benchmark.md` for the mapping to the CIS Debian Linux
Benchmark sections; `docs/security/edr.md` for EDR and SIEM forwarding.
