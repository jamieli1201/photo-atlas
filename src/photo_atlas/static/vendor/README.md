# MapLibre GL JS 6.17.0

This directory holds the pinned MapLibre ES module, worker, stylesheet and upstream BSD-3-Clause license. Keep all four files in the published repo. The server allowlists only the three map assets here.

For a source snapshot missing these files, the setuptools build step fetches the exact npm distribution at installation and checks its SHA-512 integrity. To prepare a checkout before building, run `python -c "import setup; setup.vendor()"` from the root with setuptools installed. No npm executable is required. Once the files are present, builds reuse them offline.
