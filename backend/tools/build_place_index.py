"""Build the local India gazetteer from GeoNames IN.zip and admin1CodesASCII.txt."""
import argparse
import io
import sqlite3
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory


def build(source, admins, target):
    states={}
    for line in admins.read_text(encoding="utf-8").splitlines():
        code,name,*_=line.split("\t")
        if code.startswith("IN."):
            states[code[3:]]=name
    with TemporaryDirectory(dir=target.parent) as tmp:
        output=Path(tmp)/"places.sqlite"
        db=sqlite3.connect(output)
        try:
            db.execute("CREATE TABLE places (id INTEGER PRIMARY KEY,name TEXT,search TEXT COLLATE NOCASE,state TEXT,kind TEXT,lat REAL,lon REAL,pop INTEGER)")
            with zipfile.ZipFile(source) as z, z.open("IN.txt") as raw:
                def records():
                    for line in io.TextIOWrapper(raw,encoding="utf-8"):
                        f=line.rstrip("\n").split("\t")
                        yield int(f[0]),f[1],f[2] or f[1],states.get(f[10],"India"),f[7],float(f[4]),float(f[5]),int(f[14] or 0)
                db.executemany("INSERT INTO places VALUES(?,?,?,?,?,?,?,?)",records())
            db.execute("CREATE INDEX place_prefix ON places(search COLLATE NOCASE)")
            db.commit()
            print("Indexed",db.execute("SELECT count(*) FROM places").fetchone()[0],"places")
        finally:
            db.close()
        output.replace(target)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    for arg in ("source","admins","target"):
        p.add_argument(arg,type=Path)
    args=p.parse_args()
    build(args.source,args.admins,args.target)
