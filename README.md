# dspkg-pick

Extract individual Mir Korabley and World of Warships resources from remote GameCenter `.dspkg` archives. This Python port of [dspkg-pick](https://github.com/OpenKorabli/dspkg-pick) uses [gamecenter-dl](https://pypi.org/project/gamecenter-dl/) for game manifests.

## Installation

Requires Python 3.10 or later.

```sh
python -m pip install dspkg-pick
```

## Command line

```sh
dspkg-pick mk content/GameParams_py3.data -o GameParams_py3.data
```

Use `mk` for Mir Korabley or `eu`, `asia`, `na`, or `cn` for World of Warships. The command creates a new file and leaves existing files untouched.

## Python

```python
from dspkg_pick import GamePicker

picker = GamePicker.connect("mk")
data = picker.extract_file("content/GameParams_py3.data")
print(len(data), picker.total_stats)
```

Reuse the picker to cache indexes. Pass several paths to `extract_files(paths)` to read shared compression blocks once. Both `extract_files` and `extract_glob(pattern)` return a dictionary of paths to bytes.

Use `list_idx_files()` to inspect available indexes and `list_resources()` to load all resource paths. For direct archive access, pass a list of `(part_name, url)` pairs to `GamePicker`.

## Formats

HTTP Range requests fetch 7z headers, PFS indexes and compressed prefixes through the last requested byte. Files near the end of solid blocks can require large transfers. The reader checks ISFP v2 index checksums and verifies CRC32 after decoding Store, raw DEFLATE, BlockDeflate or Oodle resources.

## License

[GPL-3.0-only](LICENSE). Based on the work of OpenKorabli contributors.
