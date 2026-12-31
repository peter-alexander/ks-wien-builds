"""Inspect MA 41 GeoPackages and build a disposable MVT sample."""
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys

from tile_audit import audit_tiles, validate_source_crs, SOURCE_EPSG, TARGET_EPSG, EXTENT

def quote(name):
	return '"' + name.replace('"', '""') + '"'

out = Path("result")
out.mkdir(exist_ok=True)
report = []
tile_report = []
for gpkg in sorted(Path(sys.argv[1]).glob("*.gpkg")):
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
	if not any(layer["file"] == gpkg.name for layer in report):
		raise ValueError(f"Missing geometry layers in {gpkg.name}")
	validate_source_crs(gpkg)
	target = out / (gpkg.stem + ".mbtiles")
	# FLOAT MZK_OID values in the source are billions-scale: Float32 would
	# silently merge neighbouring IDs. Dates become OGR date strings (YYYY/MM/DD).
	# Preserve native source FIDs as the MVT feature IDs, including duplicate OIDs.
	subprocess.run(["ogr2ogr", "-f", "MVT", str(target), str(gpkg), "-dsco", "FORMAT=MBTILES",
		"-dsco", "MINZOOM=16", "-dsco", "MAXZOOM=18", "-dsco", "SIMPLIFICATION=0",
		"-dsco", f"EXTENT={EXTENT}", "-s_srs", f"EPSG:{SOURCE_EPSG}", "-t_srs", f"EPSG:{TARGET_EPSG}", "-mapFieldType", "Real(Float32)=Real,Date=String",
		"-preserve_fid"], check=True)
	with sqlite3.connect(target) as tiles:
		stats = tiles.execute("SELECT zoom_level,count(*),max(length(tile_data)) FROM tiles GROUP BY 1 ORDER BY 1").fetchall()
		print("Zoom, tiles, largest compressed tile (bytes):", stats)
		if [row[0] for row in stats] != [16,17,18]:
			raise ValueError("Missing zoom level")
	audit = audit_tiles(gpkg, target)
	tile_report.extend(dict(file=gpkg.name, **entry) for entry in audit)
	print("FID, property and point position audit:", json.dumps(audit, ensure_ascii=False), flush=True)
if not any(layer["features"] for layer in report):
	raise ValueError("No features")
(out / "layers.json").write_text(json.dumps(report, ensure_ascii=False, indent=2))
(out / "tile-audit.json").write_text(json.dumps(tile_report, ensure_ascii=False, indent=2))
if "GITHUB_STEP_SUMMARY" in os.environ:
	with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as summary:
		print("Datenquelle: Stadt Wien – data.wien.gv.at (CC BY 4.0)\n", file=summary)
		for layer in report:
			print("- {layer} ({geometry}, GPKG srs_id {srs_id}): {features}".format(**layer), file=summary)
		print(f"\nMVT extent {EXTENT}; EPSG:{SOURCE_EPSG} → EPSG:{TARGET_EPSG}; attributes, sheet-local FIDs and point positions validated:", file=summary)
		for entry in tile_report:
			print("- z{zoom} {layer}: {encoded_rows}/{source_rows} source rows ({missing_rows} missing)".format(**entry), file=summary)
