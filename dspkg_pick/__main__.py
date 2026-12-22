import argparse
from pathlib import Path

from . import GamePicker, TARGETS


def main():
    parser = argparse.ArgumentParser(description="Extract a GameCenter resource")
    parser.add_argument("target", choices=TARGETS)
    parser.add_argument("path")
    parser.add_argument("-o", "--output", type=Path)
    parser.add_argument("--part", action="append")
    parser.add_argument("--build", type=int)
    args = parser.parse_args()
    output = args.output or Path(Path(args.path).name)
    try:
        picker = GamePicker.connect(args.target, parts=args.part, build=args.build)
        data = picker.extract_file(args.path)
        with output.open("xb") as stream:
            stream.write(data)
        print(f"{output} ({len(data)} bytes)")
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
