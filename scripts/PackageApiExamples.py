"""Package the selected API examples and licence without local settings or Git history."""

from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[1]
MONITOR = "python/recorder-monitor"
FILES = (
    ".gitignore", "LICENSE", "README.md", "scripts/PackageApiExamples.py", "powershell/Test-RecorderHealth.ps1",
    "curl/README.md", "prometheus/prometheus.yml",
)
MONITOR_FILES = (
    ".dockerignore", ".env.example", "Dockerfile", "compose.yaml", "compose.live.yaml", "compose.demo.yaml",
    "README.md", "install.py", "StartDemo.cmd", "requirements.txt", "index.html",
    "main.py", "monitoring.py", "recorder.py", "test_monitor.py", "test_monitoring.py",
)


def package():
    paths = {name: ROOT / name for name in FILES}
    for name in MONITOR_FILES:
        paths[f"{MONITOR}/{name}"] = ROOT / MONITOR / name

    output = ROOT / "dist" / "myriad-logging-api-examples.zip"
    output.parent.mkdir(exist_ok=True)
    with ZipFile(output, "w", compression=ZIP_DEFLATED) as archive:
        for name, source in paths.items():
            if source.resolve() != source:
                raise ValueError(f"Unexpected linked file: {source}")
            archive.writestr(name, source.read_bytes())
    print(output)


if __name__ == "__main__":
    package()
