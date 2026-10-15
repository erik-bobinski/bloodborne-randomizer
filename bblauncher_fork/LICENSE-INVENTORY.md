# BBLauncher AP fork: bundled licenses and source

The Qt launcher is distributed under GPLv3. Its root LICENSE is the fork's
original GPL text. Bundled components retain their own licenses; the backend's
MIT license does not relicense GPL-linked executables.

| Component | Material shipped with the package |
| --- | --- |
| BBLauncher and statically linked external libraries | `source-fork/bblauncher-source.zip` includes the pinned launcher and every recursive submodule. `SOURCE-RECEIPT.json` binds source files and revisions to the executable. Extraction and tested Windows build instructions accompany it. Original upstream notices remain in the source; external notices also appear under `licenses/fork-externals`. |
| Qt 6.10.0 dynamic libraries and plugins | `source-qt` contains matching source archives, source hashes/revisions, SDK configuration and runtime hashes. The QML/Quick source uses the exact SDK SBOM revision rather than the different generic release archive. `licenses/qt-source-notices` preserves original notices, and `licenses/qt-sbom` preserves Qt's attribution inventories. |
| Python backend | Its MIT license, licensing explanation, CPython/PyInstaller exception and third-party runtime notices are under `ap_backend`. |
| Native AP writers | The current writers and BBFormats library use this project's MIT license. Their source and Windows/Linux build recipes accompany the matching Python backend/world in the companion Bloodborne build-source archive; the integrated build-source archive includes these sources and exact build revisions too. |
| Rust AP client | Source, pinned dependencies, build recipes, runtime/compiler notices and binary receipts are under `ap_backend/tools/source-client`. |
| Visual C++ runtime | Signed release redistributable DLLs, original redistribution terms and hash/signature records. |
| Windows platform services | Direct3D, Windows ICU and the installed WebView2 runtime are supplied by Windows/the player environment. Their system DLLs and installers are not redistributed in this package. |

The unused prebuilt static Qt and WebView2 SDK trees are excluded from the
launcher source snapshot because this release uses a separately deployed dynamic
Qt SDK. Microsoft supplies the WebView2 SDK needed to rebuild Qt's Windows
WebView plugin. The launcher application does not compile against its vendored
SDK tree.

No original Bloodborne event-script bundle or game binders are shipped. Game
patches are generated from the player's files locally. The data regression
scanner uses exact hashes for reviewed upstream source archives that contain
parser/database fixtures or source links. Those exceptions do not permit game
payloads elsewhere in the release.

A successful source/build/packaging audit is not a live gameplay acceptance run.
See the release verification report for the checks actually performed.
