"""Match Python/Rust annotations and the developer site's public Markdown tables."""

import argparse
import re
from pathlib import Path
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
ORIGIN = "https://developers.hanaw.com/"


def annotations(path, language):
    lines = path.read_text("utf-8").splitlines()
    if language == "rust":
        return [s[4:] for s in lines if s.startswith("//! @")]
    return [
        s
        for s in lines
        if s.startswith("@")
        and s.split()[0] in {"@source", "@field", "@official", "@rule", "@edge"}
    ]


def source(cache, url, refresh):
    # @rule 공식 공개 문서만 참조한다. 시세 API 및 인증 정보와 무관한 검사다.
    if not url.startswith(ORIGIN):
        raise ValueError("Unexpected documentation host")
    route = url.removeprefix(ORIGIN)
    if not re.fullmatch(r"(?:apis|guides)/[a-z0-9-]+(?:/[a-z0-9-]+)*", route):
        raise ValueError("Unexpected documentation path")
    path = cache / (route + ".md")
    if refresh:
        with urlopen(url + ".md", timeout=20) as response:
            document = response.read().decode("utf-8")
        if not document.lstrip().startswith("# "):
            raise ValueError(f"Expected Markdown for {url}")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(document, encoding="utf-8")
    if not path.is_file():
        raise FileNotFoundError(f"Run with --fetch to cache {url}")
    return path.read_text("utf-8")


def check_module(folder, fetch):
    tags = annotations(folder / "python/logic.py", "python")
    rust = annotations(folder / "rust/src/logic.rs", "rust")
    if rust != tags:
        raise ValueError(f"{folder.name}: Python and Rust annotations differ")
    present = {t.split()[0] for t in tags}
    if not {"@source", "@field", "@official", "@rule", "@edge"} <= present:
        raise ValueError(f"{folder.name}: missing required annotations")
    table = []
    field = None
    count = 0
    for line in tags:
        tag, part = line.split(" ", 1)
        if field and tag != "@official":
            raise ValueError(f"{folder.name}: missing comment for {field}")
        if tag == "@source":
            url = part.split()[0]
            doc = fetch(url)
            table = [
                [col.strip() for col in row.strip("|").split("|")]
                for row in doc.splitlines()
                if row.startswith("|")
            ]
        elif tag == "@field":
            field, kind = part.split()
            kind = kind.removeprefix("(").removesuffix(")")
        elif tag == "@official":
            if not field:
                raise ValueError(f"{folder.name}: unpaired @official")
            column = chr(96) + field + chr(96)
            if not any(
                len(row) >= 4
                and row[0] == column
                and row[1] == kind
                and row[3].startswith(part)
                for row in table
            ):
                raise ValueError(f"{folder.name}: verify {field} in {url}")
            count += 1
            field = None
    if field:
        raise ValueError(f"{folder.name}: missing @official")
    return count


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--fetch", action="store_true", help="Refresh the public Markdown cache"
    )
    parser.add_argument("--cache", type=Path, default=ROOT / "target/official-docs")
    args = parser.parse_args()
    docs = {}

    def fetch(url):
        if url not in docs:
            docs[url] = source(args.cache, url, args.fetch)
        return docs[url]

    count = 0
    folders = sorted(ROOT.glob("[0-9][0-9]-*"))
    if not folders:
        parser.error("No modules found")
    for folder in folders:
        count += check_module(folder, fetch)
    print(
        len(folders),
        "modules,",
        len(docs),
        "documents,",
        count,
        "field descriptions matched in both languages",
    )


if __name__ == "__main__":
    main()
