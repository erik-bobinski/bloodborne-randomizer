"""Compile the exact patched overlay_layers body against minimal host globals.

Run on Windows with Visual Studio 2022 Community C++ tools installed:
    python tests/run_bbhost_overlay_harness.py
This tests ordering only; it does not build or run bbhost.
"""
from __future__ import annotations

import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1]))
from tools.bbhost_compat import _AFTER


VC = Path(r"C:\Program Files\Microsoft Visual Studio\2022\Community\VC")
VCVARS = VC / "Auxiliary/Build/vcvars64.bat"
CL_CANDIDATES = sorted((VC / "Tools/MSVC").glob("*/bin/Hostx64/x64/cl.exe"))


def main() -> int:
    if sys.platform != "win32" or not VCVARS.is_file() or not CL_CANDIDATES:
        raise RuntimeError("Visual Studio 2022 Community C++ tools are required")
    cl = CL_CANDIDATES[-1]
    source = r'''#include <algorithm>
#include <array>
#include <atomic>
#include <cassert>
#include <cctype>
#include <cstdlib>
#include <string>
#include <vector>

std::string g_mods = "mods";
std::string g_generated = "generated";
constexpr int kMaxPluginLayers = 32;
constexpr int kMaxGeneratedLayers = 4;
std::array<std::string, kMaxPluginLayers> g_plugin_layers;
std::atomic<int> g_plugin_layer_count{0};
std::array<std::string, kMaxGeneratedLayers> g_generated_more;
std::atomic<int> g_generated_more_count{0};
thread_local bool t_without_plugins = false;
''' + _AFTER + r'''
int main() {
    g_plugin_layers[0] = "plugin-overlays/randomizer";
    g_plugin_layers[1] = "plugin-overlays/other";
    g_plugin_layer_count.store(2);
    const char* map = "dvdroot_ps4/map/MapStudio/m24_01_00_00.msb.dcx";
    const char* script = "dvdroot_ps4/script/a24_01_00_00.luabnd.dcx";
    _putenv_s("BBHOST_COMPOSE_RANDOMIZER_MSB", "");
    assert(overlay_layers(map)[0] == &g_mods);
    _putenv_s("BBHOST_COMPOSE_RANDOMIZER_MSB", "1");
    auto composed = overlay_layers(map);
    assert(composed[0] == &g_plugin_layers[0]);
    assert(composed[1] == &g_mods);
    assert(composed[2] == &g_plugin_layers[1]);
    assert(overlay_layers(script)[0] == &g_mods);
    t_without_plugins = true;
    auto base = overlay_layers(map);
    assert(base[0] == &g_mods);
    for (const auto* layer : base) assert(layer != &g_plugin_layers[0] && layer != &g_plugin_layers[1]);
    return 0;
}
'''
    with tempfile.TemporaryDirectory(prefix="bbhost-overlay-harness-") as tmp:
        root = Path(tmp)
        (root / "harness.cpp").write_text(source, encoding="utf-8")
        (root / "run.cmd").write_text(
            f'@echo off\r\ncall "{VCVARS}" >nul\r\n'
            'if errorlevel 1 exit /b 1\r\n'
            f'"{cl}" /nologo /EHsc /std:c++20 /Fe:harness.exe harness.cpp\r\n'
            'if errorlevel 1 exit /b 1\r\n'
            'harness.exe\r\n', encoding="utf-8", newline="")
        result = subprocess.run(["cmd.exe", "/d", "/c", "run.cmd"], cwd=root,
                                capture_output=True, text=True, check=False)
        if result.returncode:
            raise RuntimeError(result.stdout + result.stderr)
    print("bbhost overlay ordering harness passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
