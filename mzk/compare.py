"""Compare geometry dimensions and CAD height annotations for MA 41 sheet 105082."""
from collections import Counter, defaultdict
from pathlib import Path
from osgeo import ogr
import re
import sys
import zipfile

heights = defaultdict(set)
def xyz(g):
	if g.GetGeometryCount():
		for part in g:
			yield from xyz(part)
	else:
		yield from g.GetPoints()

def inspect_vector(path):
	ds = ogr.Open(path)
	if not ds:
		raise ValueError(path)
	for layer in ds:
		values = Counter()
		for f in layer:
			if not f.GetGeometryRef():
				continue
			for x,y,z in xyz(f.GetGeometryRef()):
				values[z] += 1
				if path.endswith(".gpkg"):
					heights[round(x,3),round(y,3)].add(round(z,3))
		print("Z stats",layer.GetName(),sum(values.values()),len(values),min(values),max(values),values.most_common(5))
		layer.ResetReading()
		print(layer.GetName(), layer.GetExtent(), [f.GetName() for f in layer.schema])
		print(Counter(f.GetGeometryRef().GetGeometryName() + str(f.GetGeometryRef().CoordinateDimension()) for f in layer if f.GetGeometryRef()))

def inspect_dxf(data):
	lines = data.decode("cp1252", errors="replace").splitlines()
	counts = Counter()
	samples = defaultdict(list)
	z = Counter()
	tags = Counter()
	matches = Counter()
	attrs = Counter()
	insert = {}
	def flush():
		if insert.get("tag") == "Hoehe" and "value" in insert:
			attrs[insert["value"]] += 1
			try:
				z = float(insert["value"].replace(",","."))
				zs = heights.get((insert[10],insert[20]))
				matches["no XY" if not zs else "same" if min(abs(a-z) for a in zs)<0.011 else "different"] += 1
			except (ValueError, KeyError):
				matches["unparsed"] += 1
	entity = ""
	layer = ""
	for code, value in zip(lines[::2], lines[1::2]):
		code, value = code.strip(), value.strip()
		if code == "0":
			if entity == "ATTRIB":
				flush()
			if value == "INSERT":
				insert = {}
			entity = value
			counts[entity] += 1
			layer = ""
		elif entity == "INSERT" and code in ("10","20"):
			insert[int(code)] = round(float(value),3)
		elif entity == "ATTRIB" and code in ("1","2"):
			insert["tag" if code == "2" else "value"] = value
		elif code == "8":
			layer = value
		elif code in ("30","31","38") and float(value):
			z[entity,code] += 1
			if len(samples["z"]) < 4:
				samples["z"].append((entity,layer,code,value))
		elif code == "2" and entity in ("ATTRIB","INSERT"):
			tags[value] += 1
		elif code in ("1","1000") and re.search(r"[0-9]", value):
			key = (entity,layer,code)
			if len(samples[key]) < 3:
				samples[key].append(value[:64])
	print("DXF heights",matches,attrs.most_common(6),list(attrs)[:6])
	print("Entities", counts.most_common(30), "nonzero Z", z, "tags", tags.most_common(25))
	print("Examples", list(samples.items())[:40])

for path in Path("sample").glob("*"):
	inspect_vector(str(path))
for archive in sys.argv[1:]:
	with zipfile.ZipFile(archive) as src:
		print(archive, src.namelist()[:20])
		for item in src.namelist():
			if item.lower().endswith(".shp"):
				inspect_vector("/vsizip/" + str(Path(archive).resolve()) + "/" + item)
			if item.lower().endswith(".dxf"):
				inspect_dxf(src.read(item))
