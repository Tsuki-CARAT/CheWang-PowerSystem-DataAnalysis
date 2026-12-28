"""Verify downloaded course data and preview database. Requires Python 3 only."""
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def verify():
    manifest = json.loads((ROOT / "data-integrity.json").read_text(encoding="utf-8"))
    total = 0
    failures = []
    for entry in manifest["files"]:
        path = ROOT / entry["path"]
        if not path.is_file():
            failures.append(entry["path"] + " missing")
            continue
        digest = hashlib.sha256()
        size = 0
        if entry.get("text_normalization") == "lf":
            content = path.read_bytes().replace(b"\r\n", b"\n")
            digest.update(content)
            size = len(content)
        else:
            with path.open("rb") as source:
                for block in iter(lambda: source.read(8 * 1024 * 1024), b""):
                    digest.update(block)
                    size += len(block)
        if size != entry["bytes"] or digest.hexdigest() != entry["sha256"]:
            failures.append(entry["path"] + " checksum or size mismatch")
        total += size
    if failures:
        print("\n".join(failures))
        raise SystemExit("Data verification failed. Run git lfs pull and check these files.")
    print(f"Verified {len(manifest['files'])} files, {total:,} bytes.")


if __name__ == "__main__":
    verify()
