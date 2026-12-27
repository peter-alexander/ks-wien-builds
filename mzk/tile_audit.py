"""Audit encoded MVT attributes and source rows, not just distinct MZK_OIDs."""
import gzip
import sqlite3

from osgeo import gdal, ogr


def source_rows(gpkg):
	gdal.UseExceptions()
	source = ogr.Open(str(gpkg))
	if source is None:
		raise ValueError(f"Cannot open {gpkg}")
	return {
		layer.GetName(): {
			feature.GetFID(): nonnull_fields(feature)
			for feature in layer
		}
		for layer in source
	}


def nonnull_fields(feature):
	# MVT has no null value type; GDAL omits null-valued properties.
	return {name: value for name, value in feature.items().items() if value is not None}


def audit_tiles(gpkg, mbtiles, minzoom=16, maxzoom=18):
	"""Require exact properties on each encoded feature and full FID coverage at maxzoom.

	Source FIDs are only sheet/layer-local; MZK_OID itself is not always unique.
	Clipped copies in neighbouring tiles are deduplicated by FID for coverage.
	Lower zoom loss due to quantization is reported, not silently ignored.
	"""
	expected = source_rows(gpkg)
	seen = {z: {name: set() for name in expected} for z in range(minzoom, maxzoom + 1)}
	path = "/vsimem/mzk-audit.mvt"
	with sqlite3.connect(mbtiles.resolve().as_uri() + "?mode=ro", uri=True) as db:
		for z, x, y, blob in db.execute("SELECT zoom_level,tile_column,tile_row,tile_data FROM tiles"):
			gdal.FileFromMemBuffer(path, gzip.decompress(blob) if blob[:2] == b"\x1f\x8b" else blob)
			tile = None
			try:
				tile = gdal.OpenEx(path, gdal.OF_VECTOR, allowed_drivers=["MVT"], open_options=["CLIP=NO"])
				if tile is None:
					raise ValueError(f"Cannot decode MVT {z}/{x}/{y} (TMS)")
				for layer in tile:
					name = layer.GetName()
					if name not in expected:
						raise ValueError(f"Unexpected MVT layer: {name}")
					for feature in layer:
						props = nonnull_fields(feature)
						fid = props.pop("mvt_id", None)
						if fid not in expected[name]:
							raise ValueError(f"Unknown source FID {fid} in {name}, tile {z}/{x}/{y}")
						original = expected[name][fid]
						if props != original:
							differences = sorted(k for k in props.keys() | original.keys()
								if props.get(k) != original.get(k))
							raise ValueError(f"Changed attributes for {name} FID {fid}, tile {z}/{x}/{y}: {differences}")
						seen[z][name].add(fid)
			finally:
				tile = None
				gdal.Unlink(path)
	report = []
	for z, layers in seen.items():
		for name, fids in layers.items():
			missing = expected[name].keys() - fids
			report.append(dict(zoom=z, layer=name, source_rows=len(expected[name]),
				encoded_rows=len(fids), missing_rows=len(missing)))
			if z == maxzoom and missing:
				raise ValueError(f"Missing {len(missing)} source rows in {name} at z{z}: {sorted(missing)[:10]}")
	return report
