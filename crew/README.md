# crew

Turns scattered files into one database you can trust. This is the new XP ARC. It shares nothing with the older `xp_arc` package in this repo.

**What works today (stage 1):** it lists every file in a folder, looks inside zip and tar archives, and proves none was missed. It uses no AI and never goes online.

## Try it

You need Python 3.11 or newer. In Terminal, from this folder:

```bash
python3 -m crew add ~/Desktop/my-export --name "My export" --kind computer
```

`--kind` says where the files came from: `zo`, `computer`, `hermes` or `google`.

It prints a short summary and the location of the full report, which opens in your browser. The first line tells you whether every file is accounted for. Next to the report is `files.csv`, the complete list.

Running the same command again is safe. It only reads what changed and never lists a file twice. To check a folder without scanning it again:

```bash
python3 -m crew report "My export"
```

## What it does to your files

- It only reads them. It never changes, moves or deletes one.
- Everything it makes goes in `~/.xparc-crew`: the database, the reports, and unpacked copies of archives. That folder can hold private material, so don't share it. To start over, delete it.
- Downloaded code libraries and git history are counted as a group instead of listed one by one. The report shows each one.
- Files that exist only in iCloud are counted but not downloaded. The report says how to download them.

## What it can't tell you

It accounts for what is in the folder. It can't know what the old service left out of an export.

## For developers

```bash
pip install -e ".[dev]"
python -m pytest
```
