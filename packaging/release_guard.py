"""Fail-closed inspection of files proposed for a public release.

Usage: python packaging/release_guard.py PATH [PATH ...]
The JSON report on stdout is intended for release automation. An exit status of
zero means only that the checks implemented here found no prohibited content.
"""

from __future__ import annotations

import bz2
import gzip
import hashlib
import lzma
import json
import os
import posixpath
from pathlib import Path
import stat
import sys
import tarfile
import tempfile
import tomllib
import zipfile
import zlib


SQLITE_MAGIC = b"SQLite format 3\x00"
GAME_SUFFIXES = {
    ".dcx", ".bnd", ".emevd", ".msb", ".tpf", ".hkx", ".bk2",
    ".pkg", ".parambnd", ".anibnd", ".geombnd", ".chrbnd",
    ".ffxbnd", ".mtd", ".flver", ".fmg", ".esd", ".param",
}
UNSUPPORTED_ARCHIVES = {".7z", ".rar", ".gz", ".bz2", ".xz", ".zst", ".tar", ".cab", ".iso"}
# Tarballs the guard opens and inspects member by member. Rust .crate files are
# gzip tarballs; Debian source packages use .tar.xz. Each name must carry the
# matching compression magic, or the file fails closed.
TAR_MODES = (
    (".tar.gz", "r:gz"), (".tgz", "r:gz"), (".crate", "r:gz"),
    (".tar.xz", "r:xz"), (".txz", "r:xz"),
    (".tar.bz2", "r:bz2"), (".tbz2", "r:bz2"),
    (".tar", "r:"),
)
# Single compressed files the guard decompresses and inspects: magic, name
# suffix, opener. zstd is not readable with this Python and stays unsupported.
COMPRESSED_FILES = (
    (b"\x1f\x8b", ".gz", lambda stream: gzip.GzipFile(fileobj=stream, mode="rb")),
    (b"BZh", ".bz2", lambda stream: bz2.BZ2File(stream, mode="rb")),
    (b"\xfd7zXZ\x00", ".xz", lambda stream: lzma.LZMAFile(stream, mode="rb")),
)
# Exact upstream test fixtures inside pinned dependency source archives that
# packages must ship as corresponding source. They resemble prohibited content
# (archive formats Python cannot open, an unrelated ".msb" extension, a test
# SQLite database) but are byte-for-byte upstream files. Matching is by exact
# SHA-256 only; anything else with the same name or shape still fails, and a
# file named bb_inputs.db is never exempt.
MAX_TEST_VECTOR = 2 * 1024 * 1024
MAX_LINK_TARGET = 1024
UPSTREAM_TEST_VECTORS = {
    # facebook/zstd 1.4.5 (b706286adbba780006a47ef92df0ad7a785666b6)
    "46f9f62efa91681b9bcb5cdd390bbe540fb565c0ed0ab2c65a86eb575116d3fc": "zstd tests/golden-compression/huffman-compressed-larger",
    "dd31b3fa6bb8601710cbde2c625660763bf38adc5255501e3d3a681cc0e4e1a4": "zstd tests/golden-decompression/rle-first-block.zst",
    "f17d507a54c6816698890022e7684ac8800a417959e1a243ce296a29659a291d": "zstd tests/gzip/hufts-segv.gz",
    # OpenSSL 3.0.13 (Ubuntu openssl_3.0.13.orig.tar.gz)
    "f68e4a81c51e0749706fd95e59ca6d8b4273870474b9d317e0335e6dd4ef8e20": "openssl test/certs/cyrillic.msb",
    "518fc564ed988ab7b9c846990770c5d8c2e75e1a0b950bfe3de7ed5bf832732b": "openssl test/recipes/25-test_rusext_data/grfc.msb",
    "fd761106ac86b38cd70db7a554bb5f007fbb2b542e415c5da522d813389d9e7a": "openssl test/recipes/90-test_store_data/testrsa.msb",
    # PyInstaller 6.22.2 sdist
    "b68f2593b1cc06ca6efae470803e8f56d39d1535399af18a3a9b7d51671be954": "pyinstaller tests/functional/data/django/db.sqlite3",
    # CPython 3.12.3 (Ubuntu python3.12_3.12.3.orig.tar.xz)
    # Exact upstream tar-format fixture; contains zero-byte device/FIFO test
    # entries, never extracted. See docs/CPYTHON-RELEASE-FIXTURE.md.
    "760200dda3cfdff2cd31d8ab6c806794f3770faa465e7eae00a1cb3a2fbcbe3a": "cpython Lib/test/testtar.tar",
    "afdfa1f139c91c2b486f3a4a931bef18e08883fc5f5c81975f5bd19cf92e6d1f": "cpython Lib/test/zipdir_backslash.zip",
    "d80f55ac66a2570c8a19d2b1dad7c057cf4c944d9c2f8adaf5bf6c8539881e13": "cpython Lib/test/recursion.tar",
    # libarchive OSS-Fuzz seed corpus, vendored in the BBLauncher fork source
    "268e9d73642a80d6bc7611d499768f92a9e227d8c11fa5c0760c880daeb60268": "libarchive contrib/oss-fuzz/corpus.zip",
    # toml11's pinned hugo-book theme: source template, not rendered JSON.
    # Compared byte-for-byte with the source shipped in BBLauncher-AP 1.0.0.
    "454a572c0c3cde7bd954fe72e4a80011a5a0697aa7125cf740b58400ce3dfe3f": "toml11 docs/themes/hugo-book/assets/manifest.json",
}
# Exact XZ and zstd compression-test inputs in the recursive fork source.
# These malformed/unsupported streams were compared with the corresponding
# source already shipped in 1.0.0. Dependency bytes and symlinks are unchanged.
# No filename, directory or archive is exempted: only these exact byte hashes.
UPSTREAM_TEST_VECTORS.update({
    '894d4b6d4ea8657893e9ab1c48162438605537e6ff974ee8ee61903b8eaec55a': 'externals/xz/tests/files/bad-0-backward_size.xz',
    '9de843e125667ecf9b804469889bcea152758585c0e335a7dc15ed243ce83a50': 'externals/xz/tests/files/bad-0-empty-truncated.xz',
    'b7d60be0dd400c8d8b2a04094d297f4bbf563fd33041cf27ef6e9be74f7df829': 'externals/xz/tests/files/bad-0-footer_magic.xz',
    '3adb42fba230b3c09d2277adb7f3ba347f26c1831d4e9514d3068bd3bca9d2a4': 'externals/xz/tests/files/bad-0-header_magic.xz',
    'ece3915eacdc4edc296f593b3cb2617cdd888315eada28dcb366a3fda131590a': 'externals/xz/tests/files/bad-0-nonempty_index.xz',
    'a5995e19c63bdb9d327d514c8e8c9d2971b4cfdbc755ffcb11aee30b8a9787b1': 'externals/xz/tests/files/bad-0pad-empty.xz',
    'c8bc15e7bfb1056d358cbe5f9b6ae86489e277e353f275a79a1c212a09cc56af': 'externals/xz/tests/files/bad-1-block_header-1.xz',
    '3b0de551b66e8ee65abfaed399e1638de2955aebc882b9585e12d5f93eb21146': 'externals/xz/tests/files/bad-1-block_header-2.xz',
    '2a05eb3e61e10b862f09ddaf030ee5a04ca4c875b2dac251ef0529a8ddbb61f3': 'externals/xz/tests/files/bad-1-block_header-3.xz',
    '8ac58b8fade15875213c116bec05ec78fc659d3cda69116d3aa4dc71557b2d1c': 'externals/xz/tests/files/bad-1-block_header-4.xz',
    'a76c17d193405f180c3b84c9047ccaf1b4f0483242dda58e7c5070313898f3e9': 'externals/xz/tests/files/bad-1-block_header-5.xz',
    'f7cc702ce7a2523e9718816b4a5983b05fa8acbb07341df2a5234ce1828731cb': 'externals/xz/tests/files/bad-1-block_header-6.xz',
    '7bb7ebde35677c7187ae590a63bfcae24c622a0fc87d479c43f7095efa38f91e': 'externals/xz/tests/files/bad-1-check-crc32-2.xz',
    '4f2de28e30a05d979c7b2db4ba4f4126e92563e3f591bef1508b0926dcf17fa8': 'externals/xz/tests/files/bad-1-check-crc32.xz',
    'd7218954fd4bd69eb77b545d8b2428ac35a984ff3bb015846b65d88b325ca219': 'externals/xz/tests/files/bad-1-check-crc64.xz',
    'f106a808e57ca48fa4a64b1913042c526c1d777f9eb1622a0857ce18ee34aba3': 'externals/xz/tests/files/bad-1-check-sha256.xz',
    'b99d620ac64188c4af54e88c79404f153642bed63442a31b642942804f1e1785': 'externals/xz/tests/files/bad-1-lzma2-1.xz',
    '439870b79c45cc862f49a7a13e985b620f617924708d7a2de39826e0b2fff1af': 'externals/xz/tests/files/bad-1-lzma2-10.xz',
    '917be0d82e2f4bdc0f00f0f2d9731ba2ea0b8c04c2f2ed21debbc31237d6e926': 'externals/xz/tests/files/bad-1-lzma2-11.xz',
    '91517a1280b5e52ddaa5a327e7c7f5a045d22db94cdc8a2f79781135f461de12': 'externals/xz/tests/files/bad-1-lzma2-2.xz',
    'e063697abf2d7cbb7271eaffb064484095abbc2397268cbe11897dca8af52427': 'externals/xz/tests/files/bad-1-lzma2-3.xz',
    '8777af9f9c9e3ddca331d0671a7753a219ef01f3b87708bc5129cc619e63c6e6': 'externals/xz/tests/files/bad-1-lzma2-4.xz',
    '2e2759a097712c49a3e93446276cd56ecb748315c0cdec1d8603d8740c0a1494': 'externals/xz/tests/files/bad-1-lzma2-5.xz',
    '646cb3043b6aac6da1540af308a78e6504c7708af54d5815f224f27a58f00919': 'externals/xz/tests/files/bad-1-lzma2-6.xz',
    'ddd7b265fe96595408d72a6664ac3693de097c0d887a9419c5aff3a7fee83d5e': 'externals/xz/tests/files/bad-1-lzma2-7.xz',
    '85c49abc062cddf535f41347edb368f702c442241ede7276c4d99b0051f19b0e': 'externals/xz/tests/files/bad-1-lzma2-8.xz',
    'b193319df9c497d1bfa91c3e008cc4dcd27a4a5aef2ba2c27af73ce52381b578': 'externals/xz/tests/files/bad-1-lzma2-9.xz',
    'c65babcb94c3c175f2d8686391d2d0113fbc434fc8dca009e3f5d1ddf7c83d61': 'externals/xz/tests/files/bad-1-stream_flags-1.xz',
    '35ece04169f64180ba2b4fff03f80a3048ba11b3ef4e16a0ce8d9b5c32ce5e9c': 'externals/xz/tests/files/bad-1-stream_flags-2.xz',
    'c59b030817cec49b51d1f1b8e9f06ff2535de25e2c4c07a3f45c197d0e3db949': 'externals/xz/tests/files/bad-1-stream_flags-3.xz',
    'dde033a0281c2326178e23ace66268dddac8f5d7d2e585ce865c6f3b4e7ed7da': 'externals/xz/tests/files/bad-1-vli-1.xz',
    '9eddf417be15f3f7170fdcdadd753c0fe35d22d13377f271319f0c16889b0e4d': 'externals/xz/tests/files/bad-1-vli-2.xz',
    '9cfe1c1e950111e4563d773790073637c3f76d42d586f10e77469844a0c84dd2': 'externals/xz/tests/files/bad-2-compressed_data_padding.xz',
    'ff6b77b8ce16cdb0b6d455c8045029fa6baec1877798a7e7ed7431b9cec83bca': 'externals/xz/tests/files/bad-2-index-1.xz',
    'fa394dea8bedb64ad388a8d44ab324cc0aefe9d5b6d7a78b4dfd610ef78263d0': 'externals/xz/tests/files/bad-2-index-2.xz',
    '62f82cabb391bb98ba87162ad04376e2d839741b56eff0750e93cea822b767c8': 'externals/xz/tests/files/bad-2-index-3.xz',
    '102877780afb8155832afd630e426d2e1456f4da62360e4091bec3524d599cec': 'externals/xz/tests/files/bad-2-index-4.xz',
    '72ac8e7907c092126bfcc999474e44aa17d29feeeabacc50819a0b5a737afdb3': 'externals/xz/tests/files/bad-2-index-5.xz',
    'a8024da54ce96e32497457b8725d5b04558fe2bd31fa2c47e545b8a347278b34': 'externals/xz/tests/files/bad-3-index-uncomp-overflow.xz',
    '6b97fc3c4f6f4a9115377b3dce52caf4e726458ed9dfd68b60f94ccdff3c5f8c': 'externals/xz/tests/files/good-0pad-empty.xz',
    '3eb890ddccd424c05a42f897cb0830c8c766ebd60fb2631dd8f9a12c5b374364': 'externals/xz/tests/files/good-1-arm64-lzma2-1.xz',
    'a8c7b9fa6e170d1c7a01077bcf197b9b1c69960d99367f10b275f1409e02659c': 'externals/xz/tests/files/good-1-arm64-lzma2-2.xz',
    'acf4e10b6f8e885ca80cf27c36187cafd974af46b42f70a761d969f5c0edbcaf': 'externals/xz/tests/files/unsupported-block_header.xz',
    'adb9d23d6645ffa0a4dfd377cb8fb6a01a2622edc1c8bf1ed1ddc91b45b6d5f1': 'externals/xz/tests/files/unsupported-filter_flags-1.xz',
    'e7cd859ba5efd8e238fd4bb44724ee3ee27fa2c993cc8794330e97867d137eff': 'externals/xz/tests/files/unsupported-filter_flags-2.xz',
    '03b202ddc097d5918b808c2de99b37fbf1d138274998911bff2d514d1a04f109': 'externals/xz/tests/files/unsupported-filter_flags-3.xz',
    '144e2f029389c67c361bd3879ac142671592802f01f805a6c0c2b3e564d8022c': 'externals/zstd/tests/golden-decompression-errors/off0.bin.zst',
    'c91a09d8824609d0643291803cbfb04b14213c02c890d5637bc3aed18e8a24f8': 'externals/zstd/tests/golden-decompression-errors/truncated_huff_state.zst',
    '85d7b2010abde2ff96ab8e6798b422d3cb78f8dd2108f83dbdd488da7056a6db': 'externals/zstd/tests/golden-decompression-errors/zeroSeq_extraneous.zst',
    '6a226ab40e6abcfc4a36baa04bf48f7ee56f166b8a26fbe2adb8fe771dceccba': 'externals/zstd/tests/golden-decompression/block-128k.zst',
    'ab5463fa31429bf81ced9f05e99b96b2fe88b1da37235a233f6bc96242332fbc': 'externals/zstd/tests/golden-decompression/empty-block.zst',
    '8505867ac00fb49eb455da1b1e44e7cba5126f03114a72fb195170f7c95f2ca7': 'externals/zstd/tests/golden-decompression/zeroSeq_2B.zst',
})
# Qt 6.10.0 source test streams, source templates and Qt Help documentation.
# All nine enclosing source archives match the official content-addressed lock
# and the archives shipped in 1.0.0. SQLite files are Qt Help/sample databases,
# not extracted game inputs; exact digests remain the only exception.
UPSTREAM_TEST_VECTORS.update({
    '3a28adf0354a8fdb0e6c58e8af1aeb6e2e14b91b13a0116378fb3d01c286c9db': 'Qt 6.10.0 tests/benchmarks/network/access/qdecompresshelper/50mb.txt.zst',
    'e47cdc227eddaf8926e39fe62bfeacb2b9b7e8009eaa9eb923609b4420e62715': 'Qt 6.10.0 tests/benchmarks/corelib/mimetypes/qmimedatabase/files/z',
    '04f6265d8d627539b87e19a7772d03024941b27bf997e7ec99e67ea0393d11a1': 'Qt 6.10.0 tests/auto/sql/kernel/qvfssql/sample.db',
    '86e503deee657e5f20bac43aeceefdeb449f784ccea2e8b42969dbc7cbd77ba5': 'Qt 6.10.0 tests/auto/gui/image/qimagereader/images/corrupt.svgz',
    '5a3236c7430f734fd86e7465818add4c49908bd4f6f5c14bccb3bce07a7ac520': 'Qt 6.10.0 qtdeclarative-7e0ab1d9/src/quickcontrols/imagine/design/9-patch-export.sketchplugin/Contents/Sketch/manifest.json',
    '32b70b6351c4c1dd260488cd54046c0f1ff8977c07e4a4096ba65ff894b299b3': 'Qt 6.10.0 examples/help/contextsensitivehelp/docs/wateringmachine.qch',
    'f24ef75f1f741fd124a3ca255340ea123ac34e361ab846f22473698040797874': 'Qt 6.10.0 examples/help/contextsensitivehelp/docs/wateringmachine.qhc',
    '1d8b950e9fd9b3b6447be320d02b289caa0b251fca0b3e73d099a4a66d2a9cff': 'Qt 6.10.0 examples/assistant/simpletextviewer/documentation/simpletextviewer.qch',
    'be5b7c8be0de184a68aaae6ac105b9e6cb65a494d83a6326272daa5cabb46459': 'Qt 6.10.0 examples/assistant/simpletextviewer/documentation/simpletextviewer.qhc',
    '60017eb582431658da6f9f5309d637d75e8aa620ad19282ee8ac7289b23acbf2': 'Qt 6.10.0 tests/auto/qhelpindexmodel/data/collection.qhc',
    '27e5a68192defd760424f2bbedee8fc59865c018c51d14fda6abfd40ebcf7cd4': 'Qt 6.10.0 tests/auto/qhelpindexmodel/data/collection1.qhc',
    'fbc581db2d329534329cf9f6e986852201d9fd625cf533814dfcec45ec2f8c46': 'Qt 6.10.0 tests/auto/qhelpenginecore/data/linguist-3.3.8.qch',
    '5a238bafd8f1677f9cb46f35dff7c3556c28d3a5465aa6fce590cee7013dfb0c': 'Qt 6.10.0 tests/auto/qhelpenginecore/data/qmake-3.3.8.qch',
    '082a0e7fd0a9a847c66c66b68d7a3ae69b9423746d3e49d413ef1e81fe30d970': 'Qt 6.10.0 tests/auto/qhelpenginecore/data/qmake-4.3.0.qch',
    'f18703a4b0e71e2422794be5375057b7bd9c88584cc38690f1d1274c8c196573': 'Qt 6.10.0 tests/auto/qhelpcontentmodel/data/test.qch',
    '3b62e7f34b2712de59c0da0b1b569e27ad422f6cb2f43396b744d8f1846e925a': 'Qt 6.10.0 tests/auto/qhelpenginecore/data/collection.qhc',
    '7f2387c5dc124c2e1607dbc180ebdad1d1e28d4c4b59ebcb0107b1c0605f5c97': 'Qt 6.10.0 tests/auto/qhelpenginecore/data/collection1.qhc',
    'c380df0a0a9f3ad54fe849f4f708c0d085a480004ca8b1a9dbc308f9f961cd29': 'Qt 6.10.0 tests/auto/qhelpcontentmodel/data/collection.qhc',
    '177ca50fdc305830f80e347afb2c601655a3003b129ec269fbbc0c0f4c9086aa': 'Qt 6.10.0 tests/auto/qhelpcontentmodel/data/qmake-3.3.8.qch',
    '77c68a59ed468ed1c29ec1ca69f8284648e75ecc19caafe5c244e3e3267adcf2': 'Qt 6.10.0 tests/auto/qhelpcontentmodel/data/qmake-4.3.0.qch',
    'a50cf61b62106c64c10a3c9c29258f9607b52b943ce1bbe1e1042ec252bb105a': 'Qt 6.10.0 tests/auto/helpengineplugin/data/qtqml.qch',
})
TRUE_FLAGS = {
    "includes_player_game_files", "includes_game_files",
    "includes_pinned_research_bundle",
}
CHUNK = 1024 * 1024
MAX_DEPTH = 8
MAX_MEMBER = 2 * 1024**3
MAX_EXPANDED = 8 * 1024**3
MAX_ENTRIES = 100_000
MAX_MANIFEST = 8 * 1024**2
MAX_DATA_DOCUMENT = 64 * 1024**2


class InspectionError(Exception):
    pass


class Guard:
    def __init__(self) -> None:
        self.findings: list[dict[str, str]] = []
        self.scanned_files: list[dict[str, str]] = []
        self.entries = 0
        self.expanded = 0

    def finding(self, location: str, reason: str) -> None:
        self.findings.append({"path": location, "reason": reason})

    def count(self, size: int, location: str) -> None:
        self.entries += 1
        if self.entries > MAX_ENTRIES:
            raise InspectionError(f"entry limit exceeded at {location}")
        if size > MAX_MEMBER:
            raise InspectionError(f"member size limit exceeded at {location}")

    def copy_member(self, source, destination, location: str) -> bytes:
        first = b""
        size = 0
        while True:
            chunk = source.read(CHUNK)
            if not chunk:
                break
            if not first:
                first = chunk[:512]
            size += len(chunk)
            self.expanded += len(chunk)
            if size > MAX_MEMBER or self.expanded > MAX_EXPANDED:
                raise InspectionError(f"expanded data limit exceeded at {location}")
            destination.write(chunk)
        destination.seek(0)
        return first

    def inspect_file(self, stream, location: str, name: str, depth: int, size: int | None = None) -> None:
        if depth > MAX_DEPTH:
            raise InspectionError(f"archive nesting limit exceeded at {location}")
        if size is not None:
            self.count(size, location)
        leaf = name.replace("\\", "/").rsplit("/", 1)[-1].lower()
        suffix = Path(leaf).suffix
        if leaf == "bb_inputs.db":
            self.finding(location, "prohibited bb_inputs.db")
        elif self.is_upstream_test_vector(stream):
            return
        if suffix in GAME_SUFFIXES:
            self.finding(location, f"game archive extension {suffix}")
        stream.seek(0)
        head = stream.read(512)
        stream.seek(0)
        if head.startswith(SQLITE_MAGIC):
            self.finding(location, "SQLite database content")

        tar_mode = next((mode for ending, mode in TAR_MODES if leaf.endswith(ending)), None)
        if tar_mode is not None:
            magic = {
                "r:gz": head.startswith(b"\x1f\x8b"),
                "r:xz": head.startswith(b"\xfd7zXZ\x00"),
                "r:bz2": head.startswith(b"BZh"),
                "r:": head[257:262] == b"ustar",
            }[tar_mode]
            if not magic:
                raise InspectionError(f"tar archive does not match its name at {location}")
            self.inspect_tar(stream, location, depth + 1, tar_mode)
            return
        opener = next((open_compressed for magic, ending, open_compressed in COMPRESSED_FILES
                       if head.startswith(magic)), None)
        if opener is not None:
            # A single compressed file (an upstream sample, a gzipped text):
            # decompress it under the expansion limits and inspect the result.
            inner = leaf
            for magic, ending, _open in COMPRESSED_FILES:
                if leaf.endswith(ending):
                    inner = leaf[:-len(ending)]
            member = f"{location}!(decompressed)"
            self.count(0, member)
            try:
                with opener(stream) as source, tempfile.SpooledTemporaryFile(max_size=8 * CHUNK) as tmp:
                    self.copy_member(source, tmp, member)
                    self.inspect_file(tmp, member, inner, depth + 1)
            except (OSError, EOFError, ValueError, lzma.LZMAError, zlib.error) as exc:
                raise InspectionError(f"unreadable compressed file at {location}: {exc}") from exc
            return
        unsupported_magic = (
            head.startswith((b"7z\xbc\xaf\x27\x1c", b"Rar!\x1a\x07", b"BZh", b"\xfd7zXZ\x00", b"\x28\xb5\x2f\xfd", b"MSCF"))
            or head[257:262] == b"ustar"
            or head.startswith(b"\x1f\x8b")
        )
        if suffix in UNSUPPORTED_ARCHIVES or unsupported_magic:
            raise InspectionError(f"unsupported archive format at {location}")
        is_zip = head.startswith((b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08"))
        if suffix in {".zip", ".whl", ".pyz", ".apworld"} or is_zip:
            if not is_zip:
                raise InspectionError(f"malformed ZIP archive at {location}")
            self.inspect_zip(stream, location, depth + 1)
        elif suffix in {".json", ".toml"}:
            self.inspect_manifest(stream, location, suffix)

    @staticmethod
    def is_upstream_test_vector(stream) -> bool:
        """True only for the exact pinned upstream test vectors listed above."""
        stream.seek(0, os.SEEK_END)
        size = stream.tell()
        stream.seek(0)
        if size > MAX_TEST_VECTOR:
            return False
        digest = hashlib.sha256(stream.read()).hexdigest()
        stream.seek(0)
        return digest in UPSTREAM_TEST_VECTORS

    @staticmethod
    def is_safe_zip_name(name: str) -> bool:
        """Reject member paths that can escape or change meaning on extraction."""
        if not name or "\\" in name or "\0" in name or ":" in name or name.startswith("/"):
            return False
        parts = name.split("/")
        return ".." not in parts and posixpath.normpath(name) not in {".", ".."}

    def is_contained_zip_link(
        self, archive: zipfile.ZipFile, item: zipfile.ZipInfo, link_names: set[str]
    ) -> bool:
        """True for a short relative link whose target stays inside the archive."""
        if item.file_size > MAX_LINK_TARGET:
            return False
        try:
            with archive.open(item) as source:
                raw = source.read(MAX_LINK_TARGET + 1)
            if len(raw) > MAX_LINK_TARGET:
                return False
            target = raw.decode("utf-8")
        except (OSError, ValueError, RuntimeError, UnicodeError, zipfile.BadZipFile):
            return False
        self.expanded += len(raw)
        if self.expanded > MAX_EXPANDED:
            raise InspectionError(f"expanded data limit exceeded at {item.filename}")
        return self.link_target_contained(item.filename, target, link_names)

    @staticmethod
    def link_target_contained(name: str, target: str, link_names: set[str]) -> bool:
        """True when a relative link target resolves inside its archive."""
        if (not target or len(target) > MAX_LINK_TARGET or "\\" in target or "\0" in target
                or target.startswith("/") or (len(target) > 1 and target[1] == ":")):
            return False
        parts: list[str] = []
        candidate = f"{posixpath.dirname(name)}/{target}"
        for part in candidate.split("/"):
            if part in {"", "."}:
                continue
            # The OS follows a symlink before processing the next component,
            # so lexical normalization alone cannot prove containment.
            if parts and "/".join(parts) in link_names:
                return False
            if part == "..":
                if not parts:
                    return False
                parts.pop()
            else:
                parts.append(part)
        return bool(parts) and "/".join(parts) not in link_names

    def inspect_manifest(self, stream, location: str, suffix: str) -> None:
        stream.seek(0, os.SEEK_END)
        if stream.tell() > MAX_MANIFEST:
            if "manifest" in Path(location).stem.lower():
                raise InspectionError(f"manifest size limit exceeded at {location}")
            if stream.tell() > MAX_DATA_DOCUMENT:
                raise InspectionError(f"JSON/TOML size limit exceeded at {location}")
        stream.seek(0)
        raw = stream.read()
        try:
            data = json.loads(raw) if suffix == ".json" else tomllib.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeError):
            if "manifest" in Path(location).stem.lower():
                raise InspectionError(f"unreadable manifest at {location}")
            # An unrelated JSON/TOML fixture need not be a valid manifest.
            return

        def visit(value):
            if isinstance(value, dict):
                for key, child in value.items():
                    if key in TRUE_FLAGS and child is True:
                        self.finding(location, f"manifest declares {key}=true")
                    visit(child)
            elif isinstance(value, list):
                for child in value:
                    visit(child)

        visit(data)

    def inspect_zip(self, stream, location: str, depth: int) -> None:
        try:
            with zipfile.ZipFile(stream) as archive:
                items = archive.infolist()
                link_names = {
                    item.filename for item in items
                    if (item.external_attr >> 16) & 0o170000 == stat.S_IFLNK
                }
                for item in items:
                    member = f"{location}!{item.filename}"
                    if not self.is_safe_zip_name(item.orig_filename):
                        raise InspectionError(f"unsafe ZIP member path at {member}")
                    parts = item.filename.rstrip("/").split("/")
                    if any("/".join(parts[:index]) in link_names for index in range(1, len(parts))):
                        raise InspectionError(f"ZIP member below symbolic link at {member}")
                    self.count(item.file_size, member)
                    if (item.external_attr >> 16) & 0o170000 == stat.S_IFLNK:
                        # Upstream source archives (the .NET runtime) carry a few
                        # in-tree relative links; a link holds only its target path.
                        if not self.is_contained_zip_link(archive, item, link_names):
                            raise InspectionError(f"symbolic link in archive at {member}")
                        continue
                    if item.is_dir():
                        continue
                    with archive.open(item) as source, tempfile.SpooledTemporaryFile(max_size=8 * CHUNK) as tmp:
                        self.copy_member(source, tmp, member)
                        self.inspect_file(tmp, member, item.filename, depth)
        except (OSError, RuntimeError, ValueError, NotImplementedError, zipfile.BadZipFile) as exc:
            raise InspectionError(f"unreadable ZIP archive at {location}: {exc}") from exc

    def inspect_tar(self, stream, location: str, depth: int, mode: str = "r:gz") -> None:
        try:
            stream.seek(0)
            with tarfile.open(fileobj=stream, mode=mode) as archive:
                items = archive.getmembers()
                link_names = {item.name.rstrip("/") for item in items if item.issym()}
                seen: set[str] = set()
                for item in items:
                    name = item.name.rstrip("/")
                    member = f"{location}!{item.name}"
                    if not self.is_safe_zip_name(name):
                        raise InspectionError(f"unsafe tar member path at {member}")
                    parts = name.split("/")
                    if any("/".join(parts[:index]) in link_names for index in range(1, len(parts))):
                        raise InspectionError(f"tar member below symbolic link at {member}")
                    if item.issym():
                        # Upstream source tarballs keep in-tree relative links;
                        # a link holds only its target path.
                        if not self.link_target_contained(name, item.linkname, link_names):
                            raise InspectionError(f"symbolic link in archive at {member}")
                        continue
                    if item.islnk():
                        if item.linkname.rstrip("/") not in seen:
                            raise InspectionError(f"hard link in archive at {member}")
                        continue
                    seen.add(name)
                    if item.isdir():
                        continue
                    if not item.isfile():
                        raise InspectionError(f"unsupported tar member at {member}")
                    self.count(item.size, member)
                    source = archive.extractfile(item)
                    if source is None:
                        raise InspectionError(f"unreadable tar member at {member}")
                    with source, tempfile.SpooledTemporaryFile(max_size=8 * CHUNK) as tmp:
                        self.copy_member(source, tmp, member)
                        self.inspect_file(tmp, member, item.name, depth)
        except (OSError, EOFError, ValueError, tarfile.TarError) as exc:
            raise InspectionError(f"unreadable tar archive at {location}: {exc}") from exc

    def inspect_path(self, path: Path) -> dict:
        artifact = {"path": str(path), "sha256": None}
        try:
            if path.is_symlink():
                raise InspectionError(f"symbolic link at {path}")
            if path.is_dir():
                def walk_error(error: OSError) -> None:
                    self.finding(str(error.filename or path), f"unreadable directory: {error}")

                for base, dirs, files in os.walk(path, followlinks=False, onerror=walk_error):
                    for name in dirs + files:
                        child = Path(base) / name
                        if child.is_symlink():
                            self.finding(str(child), "symbolic link")
                    dirs[:] = [name for name in dirs if not (Path(base) / name).is_symlink()]
                    for name in files:
                        child = Path(base) / name
                        if child.is_symlink():
                            continue
                        try:
                            self.inspect_disk_file(child)
                        except (OSError, InspectionError) as exc:
                            self.finding(str(child), str(exc))
            elif path.is_file():
                self.inspect_disk_file(path, artifact)
            else:
                raise InspectionError(f"missing or unsupported path at {path}")
        except (OSError, InspectionError) as exc:
            self.finding(str(path), str(exc))
        return artifact

    def inspect_disk_file(self, path: Path, artifact: dict | None = None) -> str:
        digest = hashlib.sha256()
        try:
            info = path.stat()
            if not stat.S_ISREG(info.st_mode):
                raise InspectionError(f"unsupported file type at {path}")
            if info.st_size > MAX_MEMBER:
                raise InspectionError(f"file size limit exceeded at {path}")
            with path.open("rb") as source, tempfile.SpooledTemporaryFile(max_size=8 * CHUNK) as tmp:
                size = 0
                while chunk := source.read(CHUNK):
                    size += len(chunk)
                    if size > MAX_MEMBER:
                        raise InspectionError(f"file size limit exceeded while reading {path}")
                    digest.update(chunk)
                    tmp.write(chunk)
                if artifact is not None:
                    artifact["sha256"] = digest.hexdigest()
                self.scanned_files.append({"path": str(path), "sha256": digest.hexdigest()})
                tmp.seek(0)
                self.inspect_file(tmp, str(path), path.name, 0, tmp.seek(0, os.SEEK_END))
        except OSError as exc:
            raise InspectionError(f"unreadable file at {path}: {exc}") from exc
        return digest.hexdigest()


def main(argv: list[str] | None = None) -> int:
    paths = sys.argv[1:] if argv is None else argv
    guard = Guard()
    if not paths:
        guard.finding("<arguments>", "at least one path is required")
    artifacts = [guard.inspect_path(Path(name)) for name in paths]
    report = {
        "status": "rejected" if guard.findings else "passed",
        "artifacts": artifacts,
        "scanned_files": guard.scanned_files,
        "entries_scanned": guard.entries,
        "findings": guard.findings,
    }
    print(json.dumps(report, sort_keys=True))
    return 1 if guard.findings else 0


if __name__ == "__main__":
    raise SystemExit(main())
