# Third-party components and notices

The root MIT license covers Sensor's original code and documentation. Dependencies and incorporated third-party material keep their own licenses; the root license does not relicense them.

## Model provider logos

Model provider logos are bundled under `frontend/public/providers`, with source versions recorded in its `README.md`. They use Simple Icons (CC0) or official provider marks, and identify their services; they remain trademarks of their owners.

## Dependencies

The exact versions are recorded in `frontend/package-lock.json`, `backend/uv.lock` and `src-tauri/Cargo.lock`. Major components include React (MIT), Tauri (MIT or Apache-2.0), FastAPI (MIT), LangChain (MIT) and the Inter font (SIL Open Font License). Check the license and notices of the exact resolved versions before distributing a binary.

The desktop app's engine is built with PyInstaller, which is GPL-licensed with an exception that allows distributing applications built with it under other licenses. See [PyInstaller's license explanation](https://pyinstaller.org/en/stable/license.html).
