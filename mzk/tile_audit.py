"""Audit encoded MVT attributes, source rows and point positions."""
import gzip
import math
import sqlite3

from osgeo import gdal, ogr, osr


SOURCE_EPSG = 31256
TARGET_EPSG = 3857
EXTENT = 16384
WORLD_WIDTH = 2 * math.pi * 6378137


def spatial_reference(epsg):
	srs = osr.SpatialReference()
	srs.ImportFromEPSG(epsg)
	srs.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
	return srs


def validate_mzk_crs(srs):
	"""Verify the projected grid before overriding the incomplete MA41 datum.

	The city's product specification identifies EPSG:31256 (GK M34).
	Some GeoPackages declare the same grid/ellipsoid without its datum shift.
	Reject genuinely different/unknown grids instead of blindly assigning EPSG.
	"""
	expected = spatial_reference(SOURCE_EPSG)
	if not srs or not srs.IsProjected() or srs.GetAttrValue("PROJECTION") != expected.GetAttrValue("PROJECTION"):
		raise ValueError("Unexpected MZK source CRS (expected GK M34)")
	params = ("latitude_of_origin", "central_meridian", "scale_factor", "false_easting", "false_northing")
	pairs = [(srs.GetProjParm(p), expected.GetProjParm(p)) for p in params]
	pairs += [(srs.GetSemiMajor(), expected.GetSemiMajor()),
		(srs.GetInvFlattening(), expected.GetInvFlattening()),
		(srs.GetLinearUnits(), expected.GetLinearUnits()),
		(float(srs.GetAttrValue("PRIMEM", 1)), float(expected.GetAttrValue("PRIMEM", 1))),
		(srs.GetAngularUnits(), expected.GetAngularUnits())]
	if not all(math.isclose(a, b, rel_tol=0, abs_tol=1e-7) for a, b in pairs):
		raise ValueError("Unexpected MZK source CRS parameters (expected EPSG:31256 grid)")


def validate_source_crs(gpkg):
	gdal.UseExceptions()
	source = ogr.Open(str(gpkg))
	if source is None:
		raise ValueError(f"Cannot open {gpkg}")
	for layer in source:
		validate_mzk_crs(layer.GetSpatialRef())


def point_references(gpkg):
	"""Transform original point FIDs using the authoritative CRS, not embedded WKT."""
	source = ogr.Open(str(gpkg))
	transform = osr.CoordinateTransformation(spatial_reference(SOURCE_EPSG), spatial_reference(TARGET_EPSG))
	refs = {}
	for layer in source:
		points = {}
		for feature in layer:
			g = feature.GetGeometryRef()
			if g is not None and not g.IsEmpty() and ogr.GT_Flatten(g.GetGeometryType()) == ogr.wkbPoint:
				xy = transform.TransformPoint(g.GetX(), g.GetY())[:2]
				if not all(math.isfinite(v) for v in xy):
					raise ValueError(f"Invalid source point position in {layer.GetName()}")
				points[feature.GetFID()] = xy
		refs[layer.GetName()] = points
	return refs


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


def audit_tiles(gpkg, mbtiles, minzoom=16, maxzoom=18, extent=EXTENT):
	"""Require exact properties, point positions and full FID coverage at maxzoom.

	Source FIDs are only sheet/layer-local; MZK_OID itself is not always unique.
	Clipped copies in neighbouring tiles are deduplicated by FID for coverage.
	Lower zoom loss due to quantization is reported, not silently ignored.
	"""
	validate_source_crs(gpkg)
	expected = source_rows(gpkg)
	points = point_references(gpkg)
	seen = {z: {name: set() for name in expected} for z in range(minzoom, maxzoom + 1)}
	point_errors = {z: {name: 0.0 for name in expected} for z in seen}
	point_seen = {z: {name: set() for name in expected} for z in seen}
	# Half of one quantized grid cell diagonal, in EPSG:3857 metres; tiny numeric slack.
	tolerance = {z: math.sqrt(2) * WORLD_WIDTH / (2 ** z * extent * 2) + 1e-5 for z in seen}
	path = "/vsimem/mzk-audit.mvt"
	with sqlite3.connect(mbtiles.resolve().as_uri() + "?mode=ro", uri=True) as db:
		for z, x, y, blob in db.execute("SELECT zoom_level,tile_column,tile_row,tile_data FROM tiles"):
			gdal.FileFromMemBuffer(path, gzip.decompress(blob) if blob[:2] == b"\x1f\x8b" else blob)
			tile = None
			try:
				# MBTiles uses TMS rows; GDAL MVT X/Y/Z expects XYZ.
				tile = gdal.OpenEx(path, gdal.OF_VECTOR, allowed_drivers=["MVT"],
					open_options=["CLIP=NO", f"X={x}", f"Y={2**z-1-y}", f"Z={z}"])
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
						if fid in points[name]:
							g = feature.GetGeometryRef()
							if g is None or g.IsEmpty() or ogr.GT_Flatten(g.GetGeometryType()) != ogr.wkbPoint:
								raise ValueError(f"Invalid encoded point in {name} FID {fid}")
							error = math.dist((g.GetX(), g.GetY()), points[name][fid])
							if not math.isfinite(error) or error > tolerance[z]:
								raise ValueError(f"Point position mismatch in {name} FID {fid}, tile {z}/{x}/{y}: {error:.6f} m EPSG:3857")
							point_seen[z][name].add(fid)
							point_errors[z][name] = max(point_errors[z][name], error)
						seen[z][name].add(fid)
			finally:
				tile = None
				gdal.Unlink(path)
	report = []
	for z, layers in seen.items():
		for name, fids in layers.items():
			missing = expected[name].keys() - fids
			report.append(dict(zoom=z, layer=name, source_rows=len(expected[name]),
				encoded_rows=len(fids), missing_rows=len(missing),
				point_fids_checked=len(point_seen[z][name]),
				max_point_error_web_mercator_m=point_errors[z][name] if point_seen[z][name] else None,
				point_tolerance_web_mercator_m=tolerance[z]))
			if z == maxzoom and missing:
				raise ValueError(f"Missing {len(missing)} source rows in {name} at z{z}: {sorted(missing)[:10]}")
	return report
