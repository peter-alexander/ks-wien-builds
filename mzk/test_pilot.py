"""Small offline regression for the real pilot entry point and the audit."""
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest

from osgeo import ogr, osr

from tile_audit import audit_tiles, source_rows, validate_mzk_crs, spatial_reference

PILOT = Path(__file__).with_name("pilot.py").resolve()


class TileConversionTest(unittest.TestCase):
	def test_large_ids_duplicate_oid_and_date(self):
		with tempfile.TemporaryDirectory() as tmp:
			root = Path(tmp)
			sample = root / "sample"
			sample.mkdir()
			gpkg = sample / "test.gpkg"
			srs = osr.SpatialReference()
			# Simulate MA41 embedded grid with incomplete datum definition.
			srs.ImportFromProj4("+proj=tmerc +lat_0=0 +lon_0=16.33333333 +k=1 +x_0=0 +y_0=-5000000 +ellps=bessel +units=m +no_defs")
			ds = ogr.GetDriverByName("GPKG").CreateDataSource(str(gpkg))
			layer = ds.CreateLayer("objects", srs, ogr.wkbPoint, options=["SPATIAL_INDEX=NO"])
			oid = ogr.FieldDefn("MZK_OID", ogr.OFTReal)
			oid.SetSubType(ogr.OFSTFloat32)
			layer.CreateField(oid)
			layer.CreateField(ogr.FieldDefn("LU_DATE", ogr.OFTDate))
			layer.CreateField(ogr.FieldDefn("NOTE", ogr.OFTString))
			for fid in (1, 2, 3):
				f = ogr.Feature(layer.GetLayerDefn())
				f.SetFID(fid)
				f.SetField("MZK_OID", 3000000000)
				f.SetField("LU_DATE", 2026, 11, 30, 0, 0, 0, 0)
				if fid != 2:
					f.SetField("NOTE", "prüfen")
				g = ogr.Geometry(ogr.wkbPoint)
				g.AddPoint_2D(2564 + fid * 10, 341047)
				f.SetGeometry(g)
				self.assertEqual(layer.CreateFeature(f), 0)
			f = layer = ds = None
			# Match the city's FLOAT declaration with double-precision SQLite values.
			# OGR writing a Float32 subtype may otherwise round the fixture itself.
			with sqlite3.connect(gpkg) as db:
				db.execute("UPDATE objects SET MZK_OID=3000000001 WHERE fid IN (2,3)")
			original = source_rows(gpkg)["objects"]
			self.assertEqual([original[i]["MZK_OID"] for i in (1, 2, 3)],
				[3000000000, 3000000001, 3000000001])
			subprocess.run([sys.executable, str(PILOT), str(sample)], cwd=root, check=True,
				stdout=subprocess.DEVNULL)
			audit = json.loads((root / "result/tile-audit.json").read_text())
			self.assertEqual([entry["encoded_rows"] for entry in audit], [3, 3, 3])
			self.assertEqual([entry["point_fids_checked"] for entry in audit], [3, 3, 3])
			for entry in audit:
				self.assertLessEqual(entry["max_point_error_web_mercator_m"], entry["point_tolerance_web_mercator_m"])

			# Omitting the override preserves IDs but introduces a datum shift.
			wrong = root / "wrong-position.mbtiles"
			subprocess.run(["ogr2ogr", "-f", "MVT", str(wrong), str(gpkg),
				"-dsco", "FORMAT=MBTILES", "-dsco", "MINZOOM=16", "-dsco", "MAXZOOM=18",
				"-dsco", "EXTENT=16384", "-mapFieldType", "Real(Float32)=Real,Date=String", "-preserve_fid"], check=True)
			with self.assertRaisesRegex(ValueError, "Point position mismatch"):
				audit_tiles(gpkg, wrong)

			# Audit must reject a rounded/mutated ID even if the row count is unchanged.
			with sqlite3.connect(gpkg) as db:
				db.execute("UPDATE objects SET MZK_OID=3000000000 WHERE fid=2")
			with self.assertRaisesRegex(ValueError, "Changed attributes.*MZK_OID"):
				audit_tiles(gpkg, root / "result/test.mbtiles")

	def test_unexpected_grid_rejected(self):
		with self.assertRaisesRegex(ValueError, "Unexpected MZK source CRS"):
			validate_mzk_crs(spatial_reference(4326))
		with self.assertRaisesRegex(ValueError, "Unexpected MZK source CRS"):
			validate_mzk_crs(spatial_reference(31255))
		validate_mzk_crs(spatial_reference(31256))


if __name__ == "__main__":
	unittest.main()
