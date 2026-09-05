"""Benchmark the import pipeline against a real delivery folder, stage by stage.

Runs against a throwaway data directory, so the live vault and database are untouched. Times
the stages the operator's 4–5 hours could be hiding in, separately, because "the import is
slow" is three different claims until they are measured apart:

    scan            walk the folder and pair the files
    preview         parse every sidecar, read every session, check duplicates
    proxy probe     dial each distinct exit once
    import          copy 2N files into the vault, insert N rows, commit

Usage:  python scripts/bench_import.py <folder> [--limit N]
"""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
import time
from pathlib import Path


def main() -> int:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if not args:
        print(__doc__)
        return 2
    source = Path(args[0])
    limit = 0
    for flag in sys.argv[1:]:
        if flag.startswith("--limit"):
            limit = int(flag.split("=", 1)[1]) if "=" in flag else 0

    scratch = Path(tempfile.mkdtemp(prefix="tgsell-bench-"))
    os.environ["TGSELL_DATA_DIR"] = str(scratch / "data")
    os.environ["TGSELL_PASSPHRASE"] = "bench-passphrase-not-a-real-secret"
    os.environ["TGSELL_WORKER_ENABLED"] = "false"
    os.environ.pop("TGSELL_IMPORT_ALLOWED_ROOTS", None)

    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from app.server import config
    from app.server.infra import db
    from app.server.schema import ensure_schema

    config.reset_settings_cache()
    db.reset_engine()
    config.get_settings().ensure_dirs()
    ensure_schema()

    # The importer encrypts api_hash and the cloud password on the way in, so the vault has to
    # be open or every pair quarantines and the timing measures the failure path.
    from app.server.services import auth

    with db.session_scope() as session:
        auth.autounlock_from_settings(session)

    from app.server.services.importing import Importer, preview, scan

    # If a limit is given, copy that many pairs into a scratch folder so the shape is real
    # but the run is short. Copying is not timed.
    if limit:
        staged = scratch / "source"
        staged.mkdir(parents=True, exist_ok=True)
        pairs = [p for p in sorted(source.glob("*.json")) if not p.name.startswith("._")]
        for sidecar in pairs[:limit]:
            session_file = sidecar.with_suffix(".session")
            if not session_file.is_file():
                continue
            shutil.copy2(sidecar, staged / sidecar.name)
            shutil.copy2(session_file, staged / session_file.name)
        source = staged

    print(f"source     : {source}")
    print(f"scratch    : {scratch}")

    t = time.perf_counter()
    candidates, _warnings = scan(source)
    t_scan = time.perf_counter() - t
    pairs = sum(1 for c in candidates if c.session and c.sidecar)
    print(f"\nscan       : {t_scan:7.2f}s   {len(candidates)} candidates, {pairs} complete pairs")

    t = time.perf_counter()
    report = preview(source, check_proxies=False)
    t_preview = time.perf_counter() - t
    print(f"preview    : {t_preview:7.2f}s   {report.found} found, {report.new} new")

    t = time.perf_counter()
    preview(source, check_proxies=True)
    t_probe = time.perf_counter() - t - t_preview
    print(f"proxy probe: {t_probe:7.2f}s   (on top of preview)")

    t = time.perf_counter()
    result = Importer().run(source, verify_after=False, check_proxies=False)
    t_import = time.perf_counter() - t
    print(
        f"import     : {t_import:7.2f}s   {result.imported} imported, "
        f"{result.quarantined} quarantined, {result.duplicates_skipped} dup"
    )

    n = max(result.imported, 1)
    print("\n--- per account ---")
    print(f"  scan     {t_scan / n * 1000:8.1f} ms")
    print(f"  preview  {t_preview / n * 1000:8.1f} ms")
    print(f"  import   {t_import / n * 1000:8.1f} ms")
    total = t_scan + t_preview + t_import
    print(
        f"  TOTAL    {total / n * 1000:8.1f} ms   ->  {total / n * 1000 * 1000 / 3600000:.2f} h "
        f"for 1000 accounts (excluding verification)"
    )

    shutil.rmtree(scratch, ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
