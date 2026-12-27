"""Small offline regression for the real pilot entry point and the audit."""
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest

from osgeo import ogr, osr

from tile_audit import audit_tiles, source_rows

PILOT = Path(__file__).with_name("pilot.py").resolve()


class TileConversionTest(unittest.TestCase):
	def test_large_ids_duplicate_oid_and_date(self):
		with tempfile.TemporaryDirectory() as tmp:
			root = Path(tmp)
			sample = root / "sample"
			sample.mkdir()
			gpkg = sample / "test.gpkg"
			srs = osr.SpatialReference()
			srs.ImportFromEPSG(4326)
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
				g.AddPoint_2D(16.37 + fid * .0001, 48.21)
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

			# Audit must reject a rounded/mutated ID even if the row count is unchanged.
			with sqlite3.connect(gpkg) as db:
				db.execute("UPDATE objects SET MZK_OID=3000000000 WHERE fid=2")
			with self.assertRaisesRegex(ValueError, "Changed attributes.*MZK_OID"):
				audit_tiles(gpkg, root / "result/test.mbtiles")


if __name__ == "__main__":
	unittest.main()
