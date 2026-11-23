#!/usr/bin/env python3
"""
Link the CMS's existing datasets to their GeoNetwork records, once, after
deploying the version that keeps a stable record UUID per dataset (8.1.0).

Run inside the CMS container, from /var/www/html/frontend:

    python3 iso_uuid_backfill.py                 # dry run: table + CSV, nothing changed
    python3 iso_uuid_backfill.py --apply         # link the datasets marked "link"

For every dataset XML it prints what it found (see iso_uuid.plan_dataset):

    linked         already in the CMS database, nothing to do
    metadata_link  metadata_link points to a record of this GeoNetwork  -> link
    found          exactly one GN record of its own links the dataset   -> link
    shared         only records shared with other datasets: it gets its own
                   record at the first export (the shared one stays)
    none           no GN record links it: new record at the first export.
                   "maybe" lists records with a similar title (records made
                   by hand, without the ERDDAP link) - check them: if one is
                   really this dataset's, set metadata_link to it on the edit
                   page and run the script again
    ambiguous      several records of its own: set metadata_link by hand
    error          GeoNetwork could not be searched: run again later

--apply writes datasets.iso_uuid and the dataset attribute metadata_link (only
when it is empty or points to another record of this GeoNetwork; a link to
another catalog is left alone). ERDDAP shows metadata_link after the next
Publish/Reload: nothing is reloaded here. Only public GN records are visible.
"""
import argparse
import csv
import os
import sys

import xmltodict

LINK_STATUSES = ("metadata_link", "found")


def global_attribute(dataset, name):
    atts = (dataset.get("addAttributes") or {}).get("att") or []
    atts = atts if isinstance(atts, list) else [atts]
    for att in atts:
        if isinstance(att, dict) and att.get("@name") == name:
            return att.get("#text") or ""
    return ""


def read_datasets(xmldir):
    for filename in sorted(os.listdir(xmldir)):
        if not filename.endswith(".xml"):
            continue
        path = os.path.join(xmldir, filename)
        try:
            with open(path, encoding="utf-8") as f:
                dataset = xmltodict.parse(f.read())["dataset"]
        except Exception as e:
            print(f"  ! {filename}: not readable ({e})", file=sys.stderr)
            continue
        yield path, dataset


def describe(plan):
    status = plan["status"]
    if status == "shared":
        return "; ".join(f"{u} {t}" for u, t in plan["shared"])
    if status == "ambiguous":
        return ", ".join(plan["records"])
    if status == "error":
        return plan["error"]
    return ""


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--apply", action="store_true",
                        help="link the datasets marked 'link' (default: dry run)")
    parser.add_argument("--csv", default="/tmp/iso_uuid_backfill.csv",
                        help="where to write the table (default: %(default)s)")
    args = parser.parse_args()

    from main import app
    import multiauth
    import utils
    import iso_uuid

    geonetwork_url = os.environ["GEONETWORK_URL"]
    erddap_base_url = utils.ERDDAP_BASE_URL
    rows = []
    with app.app_context():
        for path, dataset in read_datasets(utils.xmldir):
            dataset_id = dataset.get("@datasetID")
            title = global_attribute(dataset, "title") or dataset_id
            info_url = global_attribute(dataset, "infoUrl")
            link = global_attribute(dataset, "metadata_link")
            plan = iso_uuid.plan_dataset(
                multiauth.get_dataset_iso_uuid(dataset_id), link, geonetwork_url,
                lambda: iso_uuid.find_gn_records(geonetwork_url, erddap_base_url, dataset_id,
                                                 info_url, title))
            maybe = []
            if plan["status"] in ("none", "shared"):
                try:
                    maybe = iso_uuid.find_title_candidates(geonetwork_url, title, erddap_base_url, dataset_id)
                except iso_uuid.GeoNetworkUnavailable:
                    pass
                shared = {u for u, _ in plan.get("shared", [])}
                maybe = [(u, t) for u, t in maybe if u not in shared]
            action = "link" if plan["status"] in LINK_STATUSES else ""
            done = ""
            if args.apply and action:
                multiauth.set_dataset_iso_uuid(dataset_id, plan["uuid"])
                done = "db"
                link_uuid = iso_uuid.uuid_from_metadata_link(link, geonetwork_url)
                if link_uuid != plan["uuid"] and not (link.strip() and link_uuid is None):
                    try:
                        with open(path, encoding="utf-8") as f:
                            text = f.read()
                        text = iso_uuid.set_metadata_link(
                            text, iso_uuid.metadata_link_url(geonetwork_url, plan["uuid"]))
                        with open(path, "w", encoding="utf-8") as f:
                            f.write(text)
                        done = "db+metadata_link"
                    except ValueError:   # *FromErddap: no attributes of its own
                        pass
            rows.append({
                "dataset_id": dataset_id,
                "status": plan["status"],
                "action": action,
                "uuid": plan.get("uuid", ""),
                "detail": describe(plan),
                "maybe": "; ".join(f"{u} {t}" for u, t in maybe),
                "title": title,
                "applied": done,
            })

    with open(args.csv, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]) if rows else ["dataset_id"])
        writer.writeheader()
        writer.writerows(rows)

    for row in rows:
        line = f"{row['status']:<13} {row['dataset_id']:<45} {row['uuid'] or '':<36}"
        if row["applied"]:
            line += f"  [{row['applied']}]"
        print(line)
        if row["detail"]:
            print(f"{'':<14}{row['detail']}")
        if row["maybe"]:
            print(f"{'':<14}maybe: {row['maybe']}")
    counts = {}
    for row in rows:
        counts[row["status"]] = counts.get(row["status"], 0) + 1
    print("\n" + ", ".join(f"{k}: {v}" for k, v in sorted(counts.items())))
    print(f"table: {args.csv}")
    if not args.apply:
        to_link = sum(1 for r in rows if r["action"])
        print(f"dry run: nothing changed. --apply would link {to_link} dataset(s).")


if __name__ == "__main__":
    main()
