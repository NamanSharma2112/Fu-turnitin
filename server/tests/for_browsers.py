"""Runs the whole app for the browser tests in web/tests: the built pages, the API and the worker, with an empty
database and stand-ins for the outside services.

    npm --prefix web run build
    uv run python server/tests/for_browsers.py --port 8124 --samples web/test-samples

Needs THESIS_TEST_DATABASE_URL, like the other tests. Sign in as ann@example.org, "correct horse battery".
"""

from __future__ import annotations

import argparse
import asyncio
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).parents[2]
sys.path.append(str(ROOT / "engine" / "tests"))

import uvicorn  # noqa: E402
from backstage import (  # noqa: E402
    BEES,
    COLD,
    INVENTED,
    TURTLES,
    WRONG_YEAR,
    Backstage,
    temporary_database,
    thesis,
)
from thesis_checker import pipeline  # noqa: E402
from thesis_checker.services import base  # noqa: E402
from thesis_server.settings import Settings  # noqa: E402

BODY = "Stings are dangerous (Maltz, 2000), and turtles are slow (Wei, 2004; Okafor, 1999). Cold is bad (Frost, 2015)."
SAMPLES = {
    "thesis.docx": thesis(BEES, WRONG_YEAR, COLD, INVENTED, body=BODY),
    "thesis, second draft.docx": thesis(BEES, TURTLES, INVENTED, body=BODY.replace("2004", "2011")),
    "broken.docx": b"This isn't a Word file.",
    "library.bib": b"@article{bees, title={Optic neuropathy after a bee sting}, author={Maltz, Ann}, year={2000}}",
}


FASTER = 10  # nobody needs to go easy on stand-ins


def hurry() -> None:
    for module in (base, pipeline):
        setattr(module, "monotonic", lambda: time.monotonic() * FASTER)  # noqa: B010
    setattr(base, "sleep", lambda seconds: asyncio.sleep(seconds / FASTER))  # noqa: B010


def write_samples(folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    for name, content in SAMPLES.items():
        (folder / name).write_bytes(content)


async def main(port: int) -> None:
    hurry()
    with temporary_database() as url, TemporaryDirectory() as files:
        settings = Settings(
            database_url=url,  # type: ignore[arg-type]
            public_url=f"http://localhost:{port}",
            files=Path(files),
            web=ROOT / "web" / "dist",
            largest_upload=1024 * 1024,
        )
        async with Backstage.open(settings) as backstage:
            for email in ("ann@example.org", "bo@example.org", "cy@example.org"):
                await backstage.add_user(email)
            server = uvicorn.Server(uvicorn.Config(backstage.app, port=port, lifespan="off", log_level="warning"))
            worker = asyncio.create_task(backstage.app.state.services.jobs.run(backstage.worker))
            # Only one of the two hears about Ctrl+C, so each one stops the other.
            worker.add_done_callback(lambda _: setattr(server, "should_exit", True))
            await server.serve()
            worker.cancel()
            await asyncio.gather(worker, return_exceptions=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8124)
    parser.add_argument("--samples", type=Path, default=ROOT / "web" / "test-samples")
    options = parser.parse_args()
    write_samples(options.samples)
    asyncio.run(main(options.port))
