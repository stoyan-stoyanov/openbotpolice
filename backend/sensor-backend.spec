# PyInstaller: the engine and its Python runtime, kept beside each other inside the app.
from pathlib import Path

from PyInstaller.utils.hooks import collect_all, copy_metadata

project_dir = Path(SPEC).parent

# Packages that go in whole, every module and data file, whether or not an import names them, by
# distribution name; the import name is the same with `_`. True: their metadata goes in too, for
# code that reads a version through `importlib.metadata`.
DISTRIBUTIONS = {
    "langchain-core": True,  # imports its parts by name when they're first used
    "langchain-openai": True,  # the model providers, imported when a model is picked
    "langchain-anthropic": True,
    "langchain-google-genai": True,  # reads its own version from its metadata
    "langchain-ollama": True,
    "ollama": False,  # the client langchain-ollama talks to Ollama with
    "pydantic": True,  # imports its parts by name when they're first used
    "uvicorn": False,  # imports its event loop and protocols by name
}

datas, hiddenimports = [], []
for distribution in DISTRIBUTIONS:
    package = distribution.replace("-", "_")
    package_datas, _, package_imports = collect_all(package, include_py_files=False)
    datas += package_datas
    hiddenimports += package_imports
for distribution, metadata in DISTRIBUTIONS.items():
    if metadata:
        datas += copy_metadata(distribution)

analysis = Analysis(
    [str(project_dir / "src" / "sensor" / "__main__.py")],
    pathex=[str(project_dir / "src")],
    datas=datas,
    hiddenimports=hiddenimports,
    excludes=["pytest", "ruff", "pygments", "setuptools", "_distutils_hack", "pkg_resources", "watchfiles", "tkinter"],
    noarchive=False,
)
pyz = PYZ(analysis.pure)
executable = EXE(
    pyz,
    analysis.scripts,
    [],
    exclude_binaries=True,
    contents_directory="_internal",
    name="sensor-backend",
    console=True,
    upx=False,
)
COLLECT(executable, analysis.binaries, analysis.datas, strip=False, upx=False, name="sensor-backend")
