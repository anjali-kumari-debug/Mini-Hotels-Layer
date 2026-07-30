#!/usr/bin/env python3
"""
Download all images for a supplier-A / supplier-B hotel pair for manual
side-by-side verification.

Usage:
    python3 fetch_images.py A-15809 B-32791
    python3 fetch_images.py A-15809 B-32791 --out my_folder

Images land in:
    images/A-15809__B-32791/a/0.jpeg, 1.jpeg, ...
    images/A-15809__B-32791/b/0.jpg,  1.jpg,  ...
"""

import argparse
import csv
import os
import sys
import urllib.request

DATA_DIR = os.path.dirname(os.path.abspath(__file__))


def load_image_urls(csv_path: str) -> dict[str, list[str]]:
    urls = {}
    with open(csv_path, newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            urls[row["id"]] = [u for u in (row["image_urls"] or "").split("|")
                               if u.strip()]
    return urls


def download(url: str, dest: str) -> bool:
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=20) as resp, \
                open(dest, "wb") as out:
            out.write(resp.read())
        return True
    except Exception as e:
        print(f"  FAILED {url}: {e}")
        return False


def fetch_hotel(hotel_id: str, urls_by_id: dict, out_dir: str) -> int:
    urls = urls_by_id.get(hotel_id)
    if urls is None:
        print(f"  {hotel_id}: not found in supplier file")
        return 0
    os.makedirs(out_dir, exist_ok=True)
    ok = 0
    for i, url in enumerate(urls):
        ext = os.path.splitext(url)[1] or ".jpg"
        dest = os.path.join(out_dir, f"{i}{ext}")
        if os.path.exists(dest):
            ok += 1
            continue
        if download(url, dest):
            ok += 1
    print(f"  {hotel_id}: {ok}/{len(urls)} images -> {out_dir}")
    return ok


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("hotel_id_a", help="Supplier A hotel id, e.g. A-15809")
    ap.add_argument("hotel_id_b", help="Supplier B hotel id, e.g. B-32791")
    ap.add_argument("--out", default=None,
                    help="Output folder (default: images/<idA>__<idB>/)")
    args = ap.parse_args()

    if not args.hotel_id_a.startswith("A-") or \
            not args.hotel_id_b.startswith("B-"):
        sys.exit("Expected an A-xxxxx id then a B-xxxxx id.")

    urls_a = load_image_urls(os.path.join(DATA_DIR, "supplier_a.csv"))
    urls_b = load_image_urls(os.path.join(DATA_DIR, "supplier_b.csv"))

    pair_dir = args.out or os.path.join(
        DATA_DIR, "images", f"{args.hotel_id_a}__{args.hotel_id_b}")

    print(f"Downloading pair {args.hotel_id_a} <-> {args.hotel_id_b}")
    fetch_hotel(args.hotel_id_a, urls_a, os.path.join(pair_dir, "a"))
    fetch_hotel(args.hotel_id_b, urls_b, os.path.join(pair_dir, "b"))
    print(f"\nDone. Open the folder to compare:\n  open '{pair_dir}'")


if __name__ == "__main__":
    main()
