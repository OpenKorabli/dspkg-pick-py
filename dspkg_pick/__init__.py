"""Pick resources from remote GameCenter archives."""
import re
from collections import defaultdict
from fnmatch import fnmatchcase

from gamecenter_dl import Client

from .archive import Archive, Remote
from .pfs import decode, parse_index

TARGETS = {
    "mk": ("lgc", "MK.RU.PRODUCTION"),
    "cn": ("cn360", "WOWS.CN.PRODUCTION"),
    **{region: (backend, "WOWS.WW.PRODUCTION")
       for region, backend in zip(("eu", "asia", "na"), ("wgc", "wgc-asia", "wgc-na"))},
}


def normalize(path):
    return path.replace("\\", "/").strip("/").lower()


class GamePicker:
    @classmethod
    def connect(cls, target="mk", *, parts=None, client_type=None, **options):
        backend, app = TARGETS[target] if isinstance(target, str) else target
        manifest = Client(backend).manifest(app, client_type)
        files = [(p["part"], f["url"], f["size"]) for p in manifest["patches"]
                 if parts is None or p["part"] in parts
                 for f in p["files"] if f["name"].lower().endswith(".dspkg") and f["url"]]
        picker = cls(files, **options)
        picker.manifest = manifest
        return picker

    def __init__(self, parts, *, build=None, verify_crc32=True, chunk_size=1048576):
        """Open (part name, URL[, archive size]) tuples in ascending size order."""
        self.manifest = None
        self.verify = verify_crc32
        self.sources = []
        self.indices, self.loose, self.volumes, self.packed = {}, {}, {}, {}
        self.loaded = {}
        candidates = []
        for part, url, *sizes in sorted(parts, key=lambda row: row[2] if len(row) > 2 else 0):
            source = Remote(url, sizes[0] if sizes else 0, chunk_size)
            self.sources.append(source)
            archive = Archive(source)
            for path in archive.files:
                key = normalize(path)
                match = re.match(r"bin/(\d+)/(.*)", key)
                if match:
                    candidates.append((int(match[1]), match[2], archive, path))
                elif key.startswith("res_packages/"):
                    self.volumes[key[13:]] = archive, path
                elif key.endswith(".idx"):
                    self.indices[path] = archive
                elif not key.startswith("bin/"):
                    self.loose[key] = archive, path
        if not self.sources:
            raise ValueError("No matching .dspkg archives")
        self.build = build if build is not None else max((c[0] for c in candidates), default=None)
        for number, key, archive, path in candidates:
            if number == self.build:
                if key.endswith(".idx"):
                    self.indices[path] = archive
                elif key.startswith("res/"):
                    self.loose[key[4:]] = archive, path

    @property
    def total_stats(self):
        return dict(http_requests=sum(s.requests for s in self.sources),
                    bytes_downloaded=sum(s.downloaded for s in self.sources))

    def list_idx_files(self):
        return list(self.indices)

    def _load(self, path):
        if path not in self.loaded:
            archive = self.indices[path]
            size = archive.files[path][-1]
            data = archive.read([(path, path, 0, size)])[path]
            entries = {normalize(name): entry for name, entry in parse_index(data)}
            self.packed.update(entries)
            self.loaded[path] = entries.keys()
        return self.loaded[path]

    def list_resources(self, idx_filter="*"):
        names = set(self.loose) if idx_filter == "*" else set()
        for path in self.indices:
            if fnmatchcase(normalize(path).split("/")[-1], idx_filter.lower()):
                names.update(self._load(path))
        return sorted(names)

    def extract_file(self, path):
        return self.extract_files([path])[path]

    def extract_glob(self, pattern):
        return self.extract_files(p for p in self.list_resources() if fnmatchcase(p, normalize(pattern)))

    def extract_files(self, paths):
        names = {p: normalize(p) for p in paths}
        missing = set(names.values()) - self.loose.keys() - self.packed.keys()
        preferred = {p.split("/")[0] for p in missing}
        for p in missing:
            if p.startswith(("content/gameparams", "content/uiparams")) or "/" not in p:
                preferred.add("basecontent")
            if p.startswith("spaces/"):
                preferred.add("spaces_" + p.split("/")[1])

        def priority(idx):
            stem = normalize(idx).split("/")[-1][:-4]
            rank = 0 if stem in preferred else 1 if stem in ("basecontent", "gui") else 2
            return rank, self.indices[idx].files[idx][-1]

        for idx in sorted(self.indices, key=priority):
            if not missing:
                break
            self._load(idx)
            missing.difference_update(self.packed)
        if missing:
            raise FileNotFoundError(min(missing))
        jobs = defaultdict(list)
        for key in set(names.values()):
            if key in self.loose:
                archive, path = self.loose[key]
                jobs[archive].append((key, path, 0, archive.files[path][-1]))
            else:
                entry = self.packed[key]
                volume = normalize(entry.volume).removeprefix("res_packages/")
                if volume not in self.volumes:
                    raise FileNotFoundError(volume)
                archive, path = self.volumes[volume]
                jobs[archive].append((key, path, entry.offset, entry.compressed))
        data = {}
        for archive, requests in jobs.items():
            for key, raw in archive.read(requests).items():
                data[key] = raw if key in self.loose else decode(raw, self.packed[key], self.verify)
        return {p: data[key] for p, key in names.items()}
