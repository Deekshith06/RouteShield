"""Create the downloadable evidence bundle served by the research page."""
import csv
import io
import json
from pathlib import Path
from zipfile import ZIP_DEFLATED,ZipFile
from ner.landslide import CARD,OBS,observations,train

ROOT=Path(__file__).resolve().parents[2]


def main():
    rows,_=observations()
    card=json.loads(CARD.read_bytes())
    if train()!=card:
        raise ValueError("Published model differs from training on the bundled observations.")
    target=ROOT/"frontend/public/assets/observed-training.zip"
    target.parent.mkdir(exist_ok=True,parents=True)
    with ZipFile(target,"w",ZIP_DEFLATED) as out:
        for name in ("train","test"):
            buffer=io.StringIO(newline="")
            w=csv.writer(buffer)
            w.writerow(("date","previous_day_mm","preceding_two_days_mm","catalog_report","latitude","longitude"))
            w.writerows(row for row in rows if (row[0]<'2015')==(name=="train"))
            out.writestr("landslides/"+name+".csv",buffer.getvalue())
        for path in OBS.iterdir():
            if path.is_file():out.write(path,"landslides/"+path.name)
        for path in (ROOT/"datasets/shillong_rainfall").glob("*.csv"):
            out.write(path,"rainfall/"+path.name)
        for filename in ("rain_model.json","shillong_era5.json"):
            out.write(ROOT/"backend/ner"/filename,"rainfall/"+filename)
        out.write(ROOT/"docs/OBSERVED_DATA.md","README.md")
    with ZipFile(target) as check:
        assert check.testzip() is None
    print(target)


if __name__=="__main__":
    main()
