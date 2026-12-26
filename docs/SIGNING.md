# Signing the installers

An unsigned installer makes Windows and macOS warn the user at first launch. This page says how signing is set up, for
the maintainer. The tracking issue is
[#89](https://github.com/robbietuk/PETProjectionDataVisualization/issues/89).

| System | State |
| --- | --- |
| macOS | Built in, and off until the five secrets below are set. Until then the app has an ad-hoc signature |
| Windows | Not signed. Which service to use is still open |
| Linux | Needs no signature |

## macOS

`packaging/build_app.py --installer` reads five environment variables. With none of them set it builds as before. With
all of them it

1. signs every library, the app and the `.pkg` with the Developer ID certificates and the hardened runtime,
2. installs the signed `.pkg` and runs the self-test on the app,
3. has Apple notarize the `.pkg`, and attaches the ticket.

It stops with an error if only some are set, or if any of these steps fails.

The hardened runtime is on in every build, signed or not, so pull requests already test that Python, Qt and STIR run
under it. `packaging/macos/entitlements.plist` makes one exception: the app may load libraries by other developers,
which `--stir-path` needs.

| Variable | Value |
| --- | --- |
| `MACOS_CERTIFICATES_P12` | both certificates with their private keys, as one `.p12` file in base64 |
| `MACOS_CERTIFICATES_PASSWORD` | the password of that file |
| `APPLE_API_KEY_P8` | the text of the App Store Connect key file (`AuthKey_....p8`) |
| `APPLE_API_KEY_ID` | the key's ID |
| `APPLE_API_ISSUER_ID` | the issuer ID shown above the list of keys |

### Setting it up, once

This needs a Mac and a paid [Apple Developer Program](https://developer.apple.com/programs/enroll/) membership. The
name on the membership is the developer name that macOS shows.

1. In Xcode, open *Settings > Accounts*, choose the account and then *Manage Certificates*. With **+**, add a
   **Developer ID Application** and a **Developer ID Installer** certificate. Without Xcode, follow
   [Apple's steps](https://developer.apple.com/help/account/certificates/create-developer-id-certificates/).
2. In *Keychain Access > My Certificates*, select both, choose *File > Export Items*, and save them as
   `certificates.p12` with a new password.
3. In App Store Connect, open [*Users and Access > Integrations*](https://appstoreconnect.apple.com/access/integrations/api)
   and generate a **team key** with the *Developer* role. Download the `.p8` file and keep it: Apple offers it once.
4. In the repository, under [*Settings > Environments*](https://github.com/robbietuk/PETProjectionDataVisualization/settings/environments),
   create an environment named `release`. Allow it only for the branch `main` and tags `v20*`.
5. Add the five variables to that environment as **secrets**. `base64 -i certificates.p12 | pbcopy` copies the first one.
6. Keep `certificates.p12` and the `.p8` file somewhere safe, outside the repository.

Never put any of these values in an issue, a pull request or a chat.
