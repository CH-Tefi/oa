from __future__ import annotations

import time
from pathlib import Path

from oa_core.logbook import LogbookReader, LogbookWriter


def test_logbook_writer_reader_tail_and_filter(tmp_path: Path) -> None:
    path = tmp_path / "events.log"
    writer = LogbookWriter(path, max_lines=100, flush_each_write=True, trim_every=1)

    writer.append(
        {
            "ts": time.time() - 10,
            "level": "INFO",
            "event_type": "module.enabled",
            "module_id": "archiver",
            "message": "enabled",
            "data": {},
        }
    )
    writer.append(
        {
            "ts": time.time() - 5,
            "level": "INFO",
            "event_type": "module.disabled",
            "module_id": "web",
            "message": "disabled",
            "data": {},
        }
    )
    writer.append(
        {
            "ts": time.time(),
            "level": "INFO",
            "event_type": "module.enabled",
            "module_id": "archiver",
            "message": "enabled again",
            "data": {},
        }
    )

    reader = LogbookReader(path)
    tail = reader.tail(2)
    assert len(tail) == 2
    assert tail[-1]["module_id"] == "archiver"

    filtered = reader.tail(10, module_id="archiver")
    assert len(filtered) == 2
    assert all(entry["module_id"] == "archiver" for entry in filtered)
