"""Conservative compatibility checks for the standalone overlay and bbhost.

The source patch is intentionally opt-in and tied to one audited bbhost commit.
It changes only how a map MSB is selected after the randomizer has generated
one.  The randomizer still reads the mod MSB as its input via game_file().
"""
from __future__ import annotations

import argparse
import difflib
import hashlib
import json
import os
import re
import subprocess
import tomllib
from pathlib import Path, PurePosixPath

from tools.export_standalone_mod import validate_overlay
from tools.bb_standalone_app.install import resolve_game_folder


BBHOST_COMMIT = "070c4d345f7af98e10c602db810f5f894139c746"
FS_SOURCE = Path("src/hle/fs.cpp")
GAME_HTTP_SOURCE = Path("src/hle/http.cpp")
HOST_HTTP_SOURCE = Path("src/net/http.cpp")
MAIN_SOURCE = Path("src/main.cpp")
RANDOMIZER_SOURCE = Path("plugins/randomizer/randomizer.cpp")
CAPABILITY = "bb-ap-composition-v2;offline-http-v1;fixed-options-v2"
EBOOT_SHA256 = "941f887a562aae054fac35af8cc8f27cf075f3d4cc2e029fb5ae2a663aaa5ae7"
PROFILE_FORMAT = "bbhost-offline-profile-v1"
PROFILE_RECEIPT = "bbhost-offline-profile.json"
MSB = re.compile(r"dvdroot_ps4/map/mapstudio/[^/]+\.msb\.dcx\Z", re.I)
_BEFORE = """std::vector<const std::string*> overlay_layers() {
    std::vector<const std::string*> v{&g_mods};
    if (!t_without_plugins) {
        const int n = g_plugin_layer_count.load(std::memory_order_acquire);
        for (int i = 0; i < n; ++i) v.push_back(&g_plugin_layers[static_cast<std::size_t>(i)]);
    }
    v.push_back(&g_generated);
    const int n = g_generated_more_count.load(std::memory_order_acquire);
    for (int i = 0; i < n; ++i) v.push_back(&g_generated_more[static_cast<std::size_t>(i)]);
    return v;
}"""
_AFTER = """std::vector<const std::string*> overlay_layers(const char* rel = nullptr) {
    std::vector<const std::string*> v;
    // The randomizer reads the player's mod MSB as input through
    // hle_fs_map_path_base (t_without_plugins), then writes its result into
    // its plugin overlay. Only that resulting map may shadow the mod input.
    std::string path = rel ? rel : "";
    std::transform(path.begin(), path.end(), path.begin(), [](unsigned char c) {
        return static_cast<char>(std::tolower(c));
    });
    const bool compose_map = !t_without_plugins &&
        std::getenv("BBHOST_COMPOSE_RANDOMIZER_MSB") &&
        (path.rfind("dvdroot_ps4/map/mapstudio/", 0) == 0 ||
         path.rfind("/dvdroot_ps4/map/mapstudio/", 0) == 0) &&
        path.size() >= 8 && path.compare(path.size() - 8, 8, ".msb.dcx") == 0;
    const int plugins = t_without_plugins ? 0 : g_plugin_layer_count.load(std::memory_order_acquire);
    if (compose_map) {
        for (int i = 0; i < plugins; ++i) {
            const std::string& layer = g_plugin_layers[static_cast<std::size_t>(i)];
            if (layer.size() >= 11 && layer.compare(layer.size() - 11, 11, "/randomizer") == 0)
                v.push_back(&layer);
        }
    }
    v.push_back(&g_mods);
    for (int i = 0; i < plugins; ++i) {
        const std::string& layer = g_plugin_layers[static_cast<std::size_t>(i)];
        if (compose_map && layer.size() >= 11 && layer.compare(layer.size() - 11, 11, "/randomizer") == 0)
            continue;
        v.push_back(&layer);
    }
    v.push_back(&g_generated);
    const int n = g_generated_more_count.load(std::memory_order_acquire);
    for (int i = 0; i < n; ++i) v.push_back(&g_generated_more[static_cast<std::size_t>(i)]);
    return v;
}"""


def composition_patch(source_root: Path) -> str:
    """Return a patch for an exact clean bbhost source revision; write nothing."""
    source_root = Path(source_root).resolve(strict=True)
    head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=source_root,
                          check=True, capture_output=True, text=True).stdout.strip()
    if head != BBHOST_COMMIT:
        raise ValueError(f"bbhost source must be commit {BBHOST_COMMIT}; found {head}")
    status = subprocess.run(["git", "status", "--porcelain"], cwd=source_root,
                            check=True, capture_output=True, text=True).stdout
    if status.strip():
        raise ValueError("bbhost source has local changes; use a clean checkout")
    data = (source_root / FS_SOURCE).read_text(encoding="utf-8")
    if data.count(_BEFORE) != 1 or data.count("overlay_layers())") != 2:
        raise ValueError("bbhost filesystem source differs from the audited layout")
    modified = data.replace(_BEFORE, _AFTER).replace("overlay_layers())", "overlay_layers(rest.c_str()))", 1)
    modified = modified.replace("overlay_layers())", "overlay_layers(rel))", 1)
    changes = [(FS_SOURCE, data, modified)]
    # The composition switch is offline-only: both the game's own HTTP path
    # and bbhost's account/matching HTTP path fail before sending a request.
    # In particular, this prevents the unrepresented standalone maps from
    # entering bbhost's shared online matchmaking pool.
    game_http = (source_root / GAME_HTTP_SOURCE).read_text(encoding="utf-8")
    game_needle = "        CURLcode rc = curl_easy_perform(c);"
    if game_http.count(game_needle) != 1:
        raise ValueError("bbhost game HTTP source differs from the audited layout")
    game_changed = game_http.replace(game_needle,
        "        CURLcode rc = std::getenv(\"BBHOST_COMPOSE_RANDOMIZER_MSB\") "
        "? CURLE_COULDNT_CONNECT : curl_easy_perform(c);")
    changes.append((GAME_HTTP_SOURCE, game_http, game_changed))
    host_http = (source_root / HOST_HTTP_SOURCE).read_text(encoding="utf-8")
    host_needle = "    const CURLcode rc = curl_easy_perform(c);"
    if host_http.count(host_needle) != 1 or host_http.count("#include <atomic>") != 1:
        raise ValueError("bbhost host HTTP source differs from the audited layout")
    host_changed = host_http.replace("#include <atomic>", "#include <atomic>\n#include <cstdlib>")
    host_changed = host_changed.replace(host_needle,
        "    const CURLcode rc = std::getenv(\"BBHOST_COMPOSE_RANDOMIZER_MSB\") "
        "? CURLE_COULDNT_CONNECT : curl_easy_perform(c);")
    changes.append((HOST_HTTP_SOURCE, host_http, host_changed))
    main = (source_root / MAIN_SOURCE).read_text(encoding="utf-8")
    main_needle = "int main(int argc, char** argv) {\n"
    if main.count(main_needle) != 1:
        raise ValueError("bbhost entry point differs from the audited layout")
    main_changed = main.replace(main_needle, main_needle +
        '    if (argc == 2 && std::string(argv[1]) == "--bb-ap-capability") {\n'
        f'        std::printf("{CAPABILITY}\\n");\n'
        '        return 0;\n'
        '    }\n')
    changes.append((MAIN_SOURCE, main, main_changed))
    randomizer = (source_root / RANDOMIZER_SOURCE).read_text(encoding="utf-8")
    option_needle = "    g_seed = load_or_make_seed();\n    g_token = bb::seed_token(g_seed);"
    if randomizer.count(option_needle) != 1:
        raise ValueError("bbhost randomizer options differ from the audited layout")
    option_replacement = """    g_seed = load_or_make_seed();
    if (std::getenv("BBHOST_COMPOSE_RANDOMIZER_MSB")) {
        // The standalone overlay owns pickups, shops, chalices, boss maps and
        // transported AI. Keep this plugin's extra shuffle within each map.
        g_items = g_shops = g_chalices = false;
        g_enemies = true;
        g_enemy_even = true;
        g_enemy_npcs = false;
        g_enemy_anywhere = false;
        g_enemy_bosses = 0;
        if (const char* seed = std::getenv("BBHOST_COMPOSE_SEED")) g_seed = seed;
    }
    g_token = bb::seed_token(g_seed);"""
    randomizer_changed = randomizer.replace(option_needle, option_replacement)
    bundle_needle = "        build_catalog_locked();\n        write_bundles_locked();"
    if randomizer_changed.count(bundle_needle) != 1:
        raise ValueError("bbhost randomizer AI generation differs from the audited layout")
    randomizer_changed = randomizer_changed.replace(bundle_needle,
        "        if (!std::getenv(\"BBHOST_COMPOSE_RANDOMIZER_MSB\")) {\n"
        "            build_catalog_locked();\n"
        "            write_bundles_locked();\n"
        "        }")
    changes.append((RANDOMIZER_SOURCE, randomizer, randomizer_changed))
    return "".join("".join(difflib.unified_diff(
        before.splitlines(keepends=True), after.splitlines(keepends=True),
        fromfile=f"a/{path.as_posix()}", tofile=f"b/{path.as_posix()}", n=1))
        for path, before, after in changes)


def preflight(overlay_root: Path) -> dict[str, object]:
    """Inspect a verified build. Never infer that a stock bbhost can compose it."""
    overlay = validate_overlay(overlay_root)
    if overlay.identity.get("runtime") != "bbhost":
        raise ValueError("standalone build identity must select the bbhost runtime")
    maps = sorted(record.path for record in overlay.payload if MSB.fullmatch(record.path))
    bosses = overlay.identity.get("options", {}).get("bosses")
    return {
        "bbhost_commit": BBHOST_COMMIT,
        "overlay_identity_sha256": overlay.identity_sha256,
        "overlay_receipt_sha256": overlay.receipt_sha256,
        "map_files": maps,
        "boss_shuffle": bool(isinstance(bosses, dict) and bosses.get("enabled")),
        "stock_bbhost_composition": False if maps else None,
        "source_patch_available": bool(maps),
        "online_supported": False,
        "reason": ("Stock bbhost prioritizes mod MSBs over its randomizer plugin output; "
                   "the enemy shuffle is hidden on these maps. An audited source patch "
                   "can reverse priority for randomizer MSBs only. Multiplayer rules do "
                   "not identify this standalone build or transfer its boss maps."
                   if maps else "No map MSBs in this build; boss map composition does not apply."),
    }


def probe_binary(executable: Path) -> bool:
    """Check the companion build before permitting its special launch mode."""
    executable = Path(executable).resolve(strict=True)
    if not executable.is_file():
        raise ValueError(f"bbhost executable is not a regular file: {executable}")
    result = subprocess.run([str(executable), "--bb-ap-capability"],
                            capture_output=True, text=True, timeout=5, check=False)
    return result.returncode == 0 and result.stdout.strip() == CAPABILITY


def offline_launch_spec(executable: Path, config: Path, overlay_root: Path) -> dict[str, object]:
    """Build an offline launch spec; caller still controls process creation.

    The config must be an isolated file explicitly naming this overlay as
    paths.mods. This routine neither edits a live config nor starts bbhost.
    """
    report = preflight(overlay_root)
    if not probe_binary(executable):
        raise ValueError("bbhost lacks the audited offline composition capability")
    config = Path(config).resolve(strict=True)
    if not config.is_file():
        raise ValueError("bbhost launch config is not a regular file")
    with config.open("rb") as stream:
        settings = tomllib.load(stream)
    raw_mods = settings.get("paths", {}).get("mods")
    actual_mods = (config.parent / raw_mods).resolve() if isinstance(raw_mods, str) else None
    if actual_mods != Path(overlay_root).resolve(strict=True):
        raise ValueError("isolated bbhost config does not point paths.mods to the verified overlay")
    raw_game = settings.get("paths", {}).get("app0")
    raw_eboot = settings.get("paths", {}).get("eboot")
    if not isinstance(raw_game, str) or not isinstance(raw_eboot, str):
        raise ValueError("isolated bbhost config lacks game root or eboot")
    game_root = (config.parent / raw_game).resolve(strict=True)
    eboot = (config.parent / raw_eboot).resolve(strict=True)
    folders = resolve_game_folder(game_root)
    if folders.base != game_root or folders.patch is not None:
        raise ValueError("bbhost requires a merged 1.09 game dump; a separate update folder is unsupported")
    if not eboot.is_file() or _sha256_file(eboot) != EBOOT_SHA256:
        raise ValueError("eboot is not bbhost's supported decrypted 1.09 ELF")
    overlay = validate_overlay(overlay_root)
    _verify_game_sources(game_root, overlay.identity["source_hashes"])
    if settings.get("plugins", {}).get("randomizer") is not True:
        raise ValueError("isolated bbhost config must enable the bbhost randomizer plugin")
    seed = "bbap-" + report["overlay_identity_sha256"][:32]
    if settings.get("randomizer") != _randomizer_options(seed):
        raise ValueError("isolated bbhost randomizer options or seed changed")
    receipt_path = config.parent / PROFILE_RECEIPT
    try:
        receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise ValueError("isolated bbhost profile receipt is missing or invalid") from error
    if receipt.get("format") != PROFILE_FORMAT or receipt.get("config_sha256") != _sha256_file(config):
        raise ValueError("isolated bbhost config changed from its profile receipt")
    if (receipt.get("overlay_identity_sha256") != report["overlay_identity_sha256"]
            or receipt.get("overlay_receipt_sha256") != report["overlay_receipt_sha256"]
            or receipt.get("bbhost_executable_sha256") != _sha256_file(executable)
            or receipt.get("game_root") != str(game_root)
            or receipt.get("eboot_sha256") != EBOOT_SHA256):
        raise ValueError("isolated bbhost profile inputs changed")
    env = dict(os.environ)
    env["BBHOST_COMPOSE_RANDOMIZER_MSB"] = "1"
    env["BBHOST_COMPOSE_SEED"] = seed
    env["BBHOST_CONFIG_DIR"] = str(config.parent)
    return {"argv": [str(Path(executable).resolve()), "--config", str(config)], "env": env,
            "cwd": str(config.parent),
            "overlay_root": str(Path(overlay_root).resolve(strict=True)),
            "mode": "offline-composed", "online_supported": False}


def prepare_offline_run(overlay_root: Path, game_root: Path, eboot: Path,
                        executable: Path, work_root: Path) -> dict[str, object]:
    """Prepare an isolated bbhost profile, then verify its launch capability.

    The caller may launch with returned argv/env/cwd. Existing profile and
    game files are read only. Failure removes the new, empty profile folder.
    """
    overlay_root = Path(overlay_root).resolve(strict=True)
    game_root = Path(game_root).resolve(strict=True)
    eboot = Path(eboot).resolve(strict=True)
    if not (game_root / "dvdroot_ps4").is_dir() or not eboot.is_file():
        raise ValueError("bbhost requires a game dump and a decrypted eboot")
    folders = resolve_game_folder(game_root)
    if folders.base != game_root or folders.patch is not None:
        raise ValueError("bbhost requires a merged 1.09 game dump; a separate update folder is unsupported")
    if _sha256_file(eboot) != EBOOT_SHA256:
        raise ValueError("eboot is not bbhost's supported decrypted 1.09 ELF")
    if not probe_binary(executable):
        raise ValueError("bbhost lacks the audited offline composition capability")
    report = preflight(overlay_root)
    work_root = Path(work_root).resolve(strict=True)
    if not work_root.is_dir():
        raise ValueError("work root must be an existing directory")
    profile = work_root / ("bbhost-offline-" + report["overlay_identity_sha256"][:24])
    first = not profile.exists()
    if first:
        profile.mkdir()
    elif profile.is_symlink() or getattr(profile, "is_junction", lambda: False)() or not profile.is_dir():
        raise ValueError("offline profile path is not a regular directory")
    config = profile / "bbhost-offline.toml"
    effective_overlay = overlay_root
    if not first:
        try:
            with config.open("rb") as stream:
                old_settings = tomllib.load(stream)
            raw_old = old_settings["paths"]["mods"]
            if not isinstance(raw_old, str):
                raise ValueError("invalid mods path")
            old_overlay = (config.parent / raw_old).resolve(strict=True)
            old_build = validate_overlay(old_overlay)
        except (OSError, KeyError, TypeError, tomllib.TOMLDecodeError, ValueError) as error:
            raise ValueError(
                "saved bbhost profile overlay is missing or invalid; preserve the original "
                "build or choose a new work root"
            ) from error
        if (old_build.identity_sha256 != report["overlay_identity_sha256"]
                or old_build.receipt_sha256 != report["overlay_receipt_sha256"]):
            raise ValueError("saved bbhost profile overlay differs from this build identity")
        effective_overlay = old_overlay
    def q(value: Path | str) -> str:
        return json.dumps(str(value).replace("\\", "/"))
    content = (
        "# Isolated standalone randomizer profile; offline composition only.\n"
        "[paths]\n"
        f"app0 = {q(game_root)}\n"
        f"eboot = {q(eboot)}\n"
        f"mods = {q(effective_overlay)}\n"
        f"data = {q(profile / 'data')}\n"
        "\n[online]\n"
        'host = "127.0.0.1"\n'
        'scheme = "http"\n'
        'np_server = "http://127.0.0.1:1"\n'
        'auth_server = "http://127.0.0.1:1"\n'
        'stun_server = "off"\n'
        "require_account = true\n"
        "\n[plugins]\n"
        "randomizer = true\n"
        "join_modded_worlds = false\n"
        "\n[randomizer]\n"
        f"seed = {q('bbap-' + report['overlay_identity_sha256'][:32])}\n"
        "items = false\n"
        "shops = false\n"
        "chalices = false\n"
        "enemies = true\n"
        'enemy_from = "same area"\n'
        'enemy_mix = "evenly"\n'
        "enemy_npcs = false\n"
        'enemy_bosses = "none"\n'
        "\n[update]\n"
        "check = false\n"
    )
    provenance = {
        "format": PROFILE_FORMAT,
        "bbhost_commit": BBHOST_COMMIT,
        "bbhost_executable_sha256": _sha256_file(Path(executable)),
        "game_root": str(game_root),
        "eboot_sha256": EBOOT_SHA256,
        "overlay_identity_sha256": report["overlay_identity_sha256"],
        "overlay_receipt_sha256": report["overlay_receipt_sha256"],
        "config_sha256": hashlib.sha256(content.encode("utf-8")).hexdigest(),
    }
    try:
        if first:
            config.write_text(content, encoding="utf-8", newline="\n")
            (profile / PROFILE_RECEIPT).write_text(
                json.dumps(provenance, sort_keys=True, indent=2) + "\n",
                encoding="utf-8", newline="\n")
        else:
            stored = json.loads((profile / PROFILE_RECEIPT).read_text(encoding="utf-8"))
            if stored != provenance or _sha256_file(config) != provenance["config_sha256"]:
                raise ValueError("saved bbhost offline profile does not match this build; restore it or use a new work root")
        return offline_launch_spec(executable, config, effective_overlay) | {
            "config_path": str(config), "data_root": str(profile / "data"),
            "provenance": provenance}
    except BaseException:
        if first:
            config.unlink(missing_ok=True)
            (profile / PROFILE_RECEIPT).unlink(missing_ok=True)
            profile.rmdir()
        raise


def _randomizer_options(seed: str) -> dict[str, object]:
    return {"seed": seed, "items": False, "shops": False, "chalices": False,
            "enemies": True, "enemy_from": "same area", "enemy_mix": "evenly",
            "enemy_npcs": False, "enemy_bosses": "none"}


def _verify_game_sources(game_root: Path, hashes: dict[str, str]) -> None:
    """A bbhost app0 must contain the exact effective sources used to build."""
    for raw, digest in sorted(hashes.items()):
        relative = PurePosixPath(raw)
        if relative.is_absolute() or ".." in relative.parts or not relative.parts:
            raise ValueError(f"unsafe game source path in build identity: {raw}")
        candidate = game_root
        for part in relative.parts:
            if not candidate.is_dir() or candidate.is_symlink():
                raise ValueError(f"bbhost game dump differs from standalone build source: {raw}")
            direct = candidate / part
            if direct.exists():
                candidate = direct
                continue
            matches = [child for child in candidate.iterdir() if child.name.casefold() == part.casefold()]
            if len(matches) != 1:
                raise ValueError(f"bbhost game dump differs from standalone build source: {raw}")
            candidate = matches[0]
        if not candidate.is_file() or candidate.is_symlink() or _sha256_file(candidate) != digest:
            raise ValueError(f"bbhost game dump differs from standalone build source: {raw}")


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--overlay", type=Path, required=True)
    parser.add_argument("--bbhost-source", type=Path)
    parser.add_argument("--patch-output", type=Path)
    args = parser.parse_args(argv)
    if bool(args.bbhost_source) != bool(args.patch_output):
        parser.error("--bbhost-source and --patch-output must be given together")
    report = preflight(args.overlay)
    if args.bbhost_source:
        patch = composition_patch(args.bbhost_source)
        target = args.patch_output.resolve()
        if target.exists():
            raise ValueError(f"patch output already exists: {target}")
        target.write_text(patch, encoding="utf-8", newline="\n")
        report["patch_output"] = str(target)
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
