"""Install only the six verified AccioJob files; do not extract arbitrary ZIP paths."""
import argparse
import hashlib
import io
from pathlib import Path
from urllib.request import urlopen
import zipfile

URL="https://d2ufls9ug2ki79.cloudfront.net/uploaded/1797832421911-twiggy_genie_v1.zip"
SHA256="c05d33d4d9099778d618b759b38c6c995690047e83b50cb12ba56ad35ce5c68f"
FILES={
    "README.md":"15ee2593a9cf02bf73914b46c2cd5a4428fb03dbbb85daa2b59443a3c3c320b2",
    "dishes.csv":"ed8fe10bc0f576be5444e81fe093d5c9e68ee53c09640669550bb54640b92f95",
    "dishes.json":"c83e1dea36bc499cc46e5b01205694a7c3315d16720ab6caea08b3ed15b15c23",
    "intents.json":"9135aee90a94cc974c912253203610d96d07e3c94f9afa4b1b42bd012df0a2bc",
    "restaurants.csv":"49dd90a100c5cab710b88e5e828d7276fa050f7d9f3ebf842f0caca1d6814dd8",
    "restaurants.json":"4b5456c2fc5d90e8f641a93bf0ed376503597e3eab25f3b7b5b1142235eaed08",
}

def sha(content): return hashlib.sha256(content).hexdigest()

def main():
    p=argparse.ArgumentParser(description=__doc__)
    group=p.add_mutually_exclusive_group()
    group.add_argument("--zip",type=Path,help="use the original organizer ZIP")
    group.add_argument("--from-dir",type=Path,help="use organizer files already extracted")
    p.add_argument("--output",type=Path,default=Path(__file__).resolve().parents[1]/"data")
    a=p.parse_args()
    limit=2_000_000
    if a.from_dir:
        files={f:(a.from_dir/f).read_bytes() for f in FILES}
    else:
        if a.zip:
            if a.zip.stat().st_size>limit: raise SystemExit("Dataset archive exceeds size limit.")
            raw=a.zip.read_bytes()
        else:
            with urlopen(URL,timeout=25) as response:raw=response.read(limit+1)
        if len(raw)>limit or sha(raw)!=SHA256:
            raise SystemExit("Archive did not match the validated organizer ZIP.")
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            files={f:z.read(f"twiggy_genie_v1/{f}") for f in FILES}
    for name,data in files.items():
        if sha(data)!=FILES[name]:raise SystemExit(f"Unexpected contents: {name}")
    a.output.mkdir(parents=True,exist_ok=True)
    for name,data in files.items():
        (a.output/name).write_bytes(data)
    print("Verified and installed six organizer files.")

if __name__=="__main__":main()
