from __future__ import annotations

import time
from pathlib import Path

from oa_core.logbook import LogbookReader, LogbookWriter


def test_logbook_retention_max_lines(tmp_path: Path) -> None:
    path = tmp_path / "events.log"
    writer = LogbookWriter(path, max_lines=3, flush_each_write=True, trim_every=1)

    for idx in range(5):
        writer.append(
            {
                "ts": time.time() + idx,
                "level": "INFO",
                "event_type": "module.enabled",
                "module_id": f"m{idx}",
                "message": str(idx),
                "data": {},
            }
        )

    reader = LogbookReader(path)
    entries = reader.tail(10)
    assert len(entries) == 3
    assert [entry["module_id"] for entry in entries] == ["m2", "m3", "m4"]
