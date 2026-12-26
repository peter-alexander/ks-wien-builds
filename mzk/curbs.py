"""Cross sections of Vienna MZK curbs in native GK coordinates, lengths in metres."""
import csv
import math
import sys
from collections import Counter, defaultdict
from pathlib import Path
from osgeo import ogr

# Follow the GPKG labels, which reverse the SHP documentation on the pilot sheets.
UP, DOWN = 300404, 300403

def segments(path):
	ds = ogr.Open(str(path))
	if not ds:
		raise ValueError(path)
	edges = defaultdict(list)
	counts = Counter()
	for layer in ds:
		if "_L_" not in layer.GetName().upper():
			continue
		for f in layer:
			code = int(f["CODE"] or 0)
			if code // 100 != 3004:
				continue
			if code in (UP, DOWN) and not f["CODE_TXT"].lower().endswith("oben" if code == UP else "unten"):
				raise ValueError(f"Check curb semantics: {code} {f['CODE_TXT']}")
			counts[code, f["CODE_TXT"], f["QUELLE"]] += 1
			g = f.GetGeometryRef().GetLinearGeometry()
			if g.GetGeometryName() != "LINESTRING" or g.CoordinateDimension() != 3:
				raise ValueError(g.GetGeometryName())
			points = g.GetPoints()
			for a,b in zip(points,points[1:]):
				d = math.dist(a[:2],b[:2])
				if d:
					edges[code].append((a,b,d,f.GetFID()))
	print(path.name, "inventory", dict(counts), "metres", {k:round(sum(s[2] for s in v),2) for k,v in edges.items()})
	return edges

def index(edges):
	grid = defaultdict(list)
	for e in edges:
		a,b,_,_ = e
		for i in range(math.floor(min(a[0],b[0])),math.floor(max(a[0],b[0]))+1):
			for j in range(math.floor(min(a[1],b[1])),math.floor(max(a[1],b[1]))+1):
				grid[i,j].append(e)
	return grid

def candidates(grid,p,ref,radius):
	x,y,_ = p
	u,v,length,_ = ref
	for i in range(math.floor(x-radius),math.floor(x+radius)+1):
		for j in range(math.floor(y-radius),math.floor(y+radius)+1):
			for e in grid.get((i,j),()):
				a,b,d,_ = e
				dx,dy = b[0]-a[0],b[1]-a[1]
				t = ((x-a[0])*dx+(y-a[1])*dy)/(d*d)
				if not 0 <= t <= 1:
					continue
				if abs(dx*(v[0]-u[0])+dy*(v[1]-u[1])) < math.cos(math.radians(15))*d*length:
					continue
				q = tuple(h+t*(k-h) for h,k in zip(a,b))
				if math.dist(p[:2],q[:2]) <= radius:
					yield e,q

def audit(edges,radius,writer):
	upper,lower = index(edges[UP]),index(edges[DOWN])
	status = Counter()
	rows = []
	for edge in edges[DOWN]:
		a,b,d,fid = edge
		n = math.ceil(d)
		for i in range(n):
			p = tuple(x+(y-x)*(i+0.5)/n for x,y in zip(a,b))
			found = dict(candidates(upper,p,edge,radius))
			if len(found)!=1:
				status["ambiguous" if found else "missing"] += d/n
				continue
			other,q = next(iter(found.items()))
			if {e for e,_ in candidates(lower,q,other,radius)} != {edge}:
				status["reverse_failed"] += d/n
				continue
			dz = round(100*(q[2]-p[2]),3)
			status["matched"] += d/n
			rows.append((dz,d/n,math.dist(p[:2],q[:2]),other[3],fid))
			if writer:
				writer.writerow([other[3],fid,*q,*p,dz,d/n])
	print(radius, "lengths", {k:round(v,2) for k,v in status.items()}, "samples",len(rows))
	if rows:
		print("negative/zero metres",round(sum(w for z,w,*_ in rows if z<0),3),round(sum(w for z,w,*_ in rows if z==0),3))
		def quantile(col,fraction):
			total = 0
			for r in sorted(rows,key=lambda r:r[col]):
				total += r[1]
				if total >= fraction*status["matched"]:
					return round(r[col],3)
		print("distinct upper/lower",len({r[3] for r in rows}),len({r[4] for r in rows}),"cm p05/50/95",[quantile(0,p) for p in (.05,.5,.95)],"median gap m",quantile(2,.5),"metres by cm",[(lo,hi,round(sum(w for z,w,*_ in rows if lo<=z<hi),2)) for lo,hi in zip([-math.inf,0,3,6,10,15,20,30],[0,3,6,10,15,20,30,math.inf])])

def main(path):
	edges = segments(path)
	with (Path("result")/(path.stem+"-curbs.csv")).open("w") as stream:
		writer = csv.writer(stream)
		writer.writerow("upper_fid lower_fid ux uy uz lx ly lz height_cm length_m".split())
		for r in (.1,.25,.5):
			audit(edges,r,writer if r==.25 else None)

if __name__ == "__main__":
	for path in sorted(Path(sys.argv[1]).glob("*.gpkg")):
		main(path)
