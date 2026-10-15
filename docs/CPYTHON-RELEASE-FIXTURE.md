# CPython runtime source fixture review

The Linux Python runtime corresponding source contains the original CPython
3.12.3 `Lib/test/testtar.tar` fixture. Its SHA-256 is
`760200dda3cfdff2cd31d8ab6c806794f3770faa465e7eae00a1cb3a2fbcbe3a`
and its size is 435200 bytes.

On 2026-10-15 the copy inside Ubuntu
`python3.12_3.12.3.orig.tar.xz` was compared byte for byte by SHA-256 with
https://raw.githubusercontent.com/python/cpython/v3.12.3/Lib/test/testtar.tar .
Tar headers were reviewed without extracting entries: the special members
`ustar/blktype`, `ustar/chrtype`, and `ustar/fifotype` are zero-byte block,
character and FIFO test records. The rest are ordinary tar-format fixtures,
links, directories and sparse-file test records. They are not game data.

The release guard recognizes only those exact bytes, as it already does for
CPython recursion.tar and other reviewed upstream fixtures. Names and enclosing
archives are not exempt. A changed copy must fail the normal archive scan.

The same upstream source also includes `Lib/test/zipdir_backslash.zip`,
192 bytes, SHA-256
`afdfa1f139c91c2b486f3a4a931bef18e08883fc5f5c81975f5bd19cf92e6d1f`.
It matches https://raw.githubusercontent.com/python/cpython/v3.12.3/Lib/test/zipdir_backslash.zip .
The fixture tests ZIP backslash paths and contains only the empty `a/b/c` file and
the empty `d/e/` directory. It is inspected without extraction. Only the exact hash is
recognized; its unsafe-path shape remains rejected for changed bytes.
