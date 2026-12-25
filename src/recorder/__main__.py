"""Allow starting the desktop application with ``python -m recorder``."""

from __future__ import annotations

from recorder.app import main

raise SystemExit(main())
