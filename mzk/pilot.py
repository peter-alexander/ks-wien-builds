"""Inspect MA 41 GeoPackages and build a disposable MVT sample."""
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys

def quote(name):
	return '"' + name.replace('"', '""') + '"'

out = Path("result")
out.mkdir(exist_ok=True)
report = []
for gpkg in sorted(Path(sys.argv[1]).glob("*")):
	with sqlite3.connect(gpkg.resolve().as_uri() + "?mode=ro", uri=True) as db:
		if db.execute("PRAGMA quick_check").fetchone()[0] != "ok":
			raise ValueError("Invalid SQLite file")
		for name, geom, crs in db.execute("SELECT table_name, geometry_type_name, srs_id FROM gpkg_geometry_columns"):
			table = quote(name)
			count = db.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
			fields = dict(db.execute("SELECT name,type FROM pragma_table_info(?)", (name,)))
			entry = dict(file=gpkg.name, layer=name, geometry=geom, srs_id=crs, features=count, fields=fields)
			print(json.dumps(entry, ensure_ascii=False), flush=True)
			entry["crs"] = db.execute("SELECT srs_name, organization, organization_coordsys_id, definition FROM gpkg_spatial_ref_sys WHERE srs_id=?", (crs,)).fetchone()
			print("CRS:", entry["crs"], flush=True)
			report.append(entry)
			for field in fields:
				if field.upper() in ("CODE", "LAYER", "CATEGORY", "SOURCE", "ENTRANCE", "MARK_1", "KATEGORIE", "QUELLE", "EINGANG", "MERKMAL_1"):
					key = quote(field)
					entry[field.upper()+"_counts"] = db.execute(f"SELECT {key}, count(*) FROM {table} GROUP BY 1 ORDER BY 2 DESC").fetchall()
	if not report:
		raise ValueError("Missing geometry layers")
	target = out / (gpkg.stem + ".mbtiles")
	subprocess.run(["ogr2ogr", "-f", "MVT", str(target), str(gpkg), "-dsco", "FORMAT=MBTILES",
		"-dsco", "MINZOOM=16", "-dsco", "MAXZOOM=18", "-dsco", "SIMPLIFICATION=0"], check=True)
	with sqlite3.connect(target) as tiles:
		stats = tiles.execute("SELECT zoom_level,count(*),max(length(tile_data)) FROM tiles GROUP BY 1 ORDER BY 1").fetchall()
		print("Zoom, tiles, largest compressed tile (bytes):", stats)
		if [row[0] for row in stats] != [16,17,18]:
			raise ValueError("Missing zoom level")
if not any(layer["features"] for layer in report):
	raise ValueError("No features")
(out / "layers.json").write_text(json.dumps(report, ensure_ascii=False, indent=2))
if "GITHUB_STEP_SUMMARY" in os.environ:
	with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as summary:
		print("Datenquelle: Stadt Wien – data.wien.gv.at (CC BY 4.0)\n", file=summary)
		for layer in report:
			print("- {layer} ({geometry}, GPKG srs_id {srs_id}): {features}".format(**layer), file=summary)
