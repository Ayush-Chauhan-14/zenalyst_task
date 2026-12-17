"""Command line entry point: run --input <folder> --output <folder>."""
import argparse
import csv
import json
import os
import shutil
import sqlite3
import sys

from misrecon.ingest import ingest_all, init_db
from misrecon.dashboard import build_dashboard
from misrecon.exceptions import COLUMNS as EXCEPTION_COLUMNS, build_exceptions
from misrecon.mis import compute_mis, unfamiliar_types
from misrecon.reconcile import reconcile, write_matches

DB_NAME = "mis.sqlite"
DELIVERABLES = ["matches.csv", "exceptions.csv", "mis_summary.json", "dashboard.html"]


def build_files(conn, tmp):
    """Reconcile, then write every deliverable to the temporary paths in `tmp` (name -> path)."""
    reconcile(conn)
    write_matches(conn, tmp["matches.csv"])
    rows = build_exceptions(conn)
    with open(tmp["exceptions.csv"], "w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(EXCEPTION_COLUMNS)
        writer.writerows(rows)
    mis = compute_mis(conn)
    with open(tmp["mis_summary.json"], "w", encoding="utf-8") as fh:
        json.dump(mis, fh, indent=2)
    with open(tmp["dashboard.html"], "w", encoding="utf-8") as fh:
        fh.write(build_dashboard(conn, mis, rows))
    return mis


def run(input_dir, output_dir, keep_db=False):
    """Ingest the input folder into SQLite and write the deliverables; nothing is left half-written on failure."""
    if not os.path.isdir(input_dir):
        raise ValueError("input folder not found: %s" % input_dir)
    os.makedirs(output_dir, exist_ok=True)
    final = {name: os.path.join(output_dir, name) for name in DELIVERABLES + [DB_NAME]}
    tmp = {name: path + ".tmp" for name, path in final.items()}
    for path in tmp.values():
        if os.path.exists(path):
            os.remove(path)
    if keep_db and os.path.exists(final[DB_NAME]):
        shutil.copyfile(final[DB_NAME], tmp[DB_NAME])
    done = False
    try:
        conn = init_db(tmp[DB_NAME])
        try:
            counts = ingest_all(conn, input_dir)
            build_files(conn, tmp)
        finally:
            conn.close()
        for name in final:
            os.replace(tmp[name], final[name])
        done = True
    finally:
        if not done:
            for path in tmp.values():
                if os.path.exists(path):
                    os.remove(path)
    return counts


def main(argv=None):
    parser = argparse.ArgumentParser(prog="run", description="Mini MIS reconciliation")
    parser.add_argument("--input", required=True, help="folder with the three CSVs and opening_balances.json")
    parser.add_argument("--output", required=True, help="folder for the output files (created if missing)")
    parser.add_argument("--keep-db", action="store_true",
                        help="keep <output>/mis.sqlite and add to it (default: rebuild from scratch)")
    args = parser.parse_args(argv)
    try:
        counts = run(args.input, args.output, args.keep_db)
    except FileNotFoundError as exc:
        print("error: missing file: %s" % (exc.filename or exc), file=sys.stderr)
        return 1
    except (ValueError, OSError, sqlite3.Error) as exc:
        print("error: %s" % " ".join(str(exc).split()), file=sys.stderr)
        return 1
    print("ingested %s; outputs written to %s" % (counts, args.output))
    return 0


if __name__ == "__main__":
    sys.exit(main())
