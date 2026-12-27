"""`pennywise web`: open the web page."""

import subprocess
import sys
from importlib.util import find_spec
from pathlib import Path
from typing import Annotated

import typer

from app.cli.problems import show_problems

PAGE = Path(__file__).parent.parent / "web" / "page.py"
# Your figures stay on this computer: no other device can connect and nothing is reported.
PRIVATE = [
    "--server.address=127.0.0.1",
    "--browser.gatherUsageStats=false",
    # Otherwise Streamlit advertises its own tools and may install them for your user.
    "--server.headless=true",
    "--client.toolbarMode=minimal",
]


@show_problems()
def web(
    port: Annotated[int, typer.Option(min=1024, max=65535, help="Port to use.")] = 8501,
) -> None:
    """Show everything on a web page, on this computer only. Open the link it prints."""
    if find_spec("streamlit") is None:
        raise ValueError('The web page needs an extra install. Run: pip install -e ".[web]"')
    typer.echo("Open the link below in your browser. Stop with Ctrl+C.")
    command = [sys.executable, "-m", "streamlit", "run", str(PAGE), f"--server.port={port}"]
    try:
        subprocess.run([*command, *PRIVATE], check=False)
    except KeyboardInterrupt:
        typer.echo("Stopped.")
