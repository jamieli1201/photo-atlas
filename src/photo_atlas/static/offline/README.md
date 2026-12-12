# Local map assets

- `pmtiles.mjs` is the self-contained browser distribution from [pmtiles 4.5.0](https://registry.npmjs.org/pmtiles/-/pmtiles-4.5.0.tgz). The source map reference is removed and an ES module export for PMTiles and Protocol appended. See `pmtiles.txt` for BSD-3-Clause and `fflate.txt` for the bundled MIT decompressor.
- Glyph ranges come from [Noto Sans Regular in Protomaps basemaps-assets](https://github.com/protomaps/basemaps-assets/tree/main/fonts). See `OFL.txt`. The subset covers common scripts and punctuation. Missing ranges never trigger remote requests.
- Photo Atlas supplies the marker sprites and the style in `../offline.js`. Raster packs carry their own labels.
- Regional downloads use the [free Coalition catalog](https://download.tiles.coalition.space/bundles/) and [OpenStreetMap data](https://www.openstreetmap.org/copyright). User-imported packs remain subject to their own terms. No regional map data is distributed in this repository.

Keep this directory private to the local app. The publisher copies only the shared MapLibre files from the separate vendor directory.
