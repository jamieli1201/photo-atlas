"use strict";

// No URLs, attribution markup or executable styles from archive metadata.
function packStyle(pack) {
  const css = getComputedStyle(document.documentElement);
  const color = key => css.getPropertyValue("--" + key).trim();
  const url = "pmtiles://" + new URL("./packs/" + pack.id, location.href).href;
  const source = {url, attribution: pack.name === "synthetic-valley" ?
    "Synthetic demo" : "Local map · © OpenStreetMap contributors"};
  const layers = [{id:"paper", type:"background", paint:{"background-color":color("map-paper")}}];
  const style = {version:8, sources:{region:source}, layers};
  if (pack.kind !== "vector") {
    Object.assign(source, {type:"raster", tileSize:256});
    layers.push({id:"tiles", type:"raster", source:"region"});
    return style;
  }
  source.type = "vector";
  style.sprite = new URL("./offline/marker", location.href).href;
  style.glyphs = new URL("./offline/fonts/", location.href).href + "{fontstack}/{range}.pbf";
  const names = pack.layers.length ? pack.layers :
    ["landcover","landuse","earth","water","waterway","roads","transportation","buildings","places","place"];
  const labels = [];
  function add(name, type, paint, filter, layout = {}, minzoom = 0) {
    const layer = {id:"region-"+(layers.length + labels.length), source:"region", type,
      "source-layer":name, layout, paint, minzoom, filter:["==",["geometry-type"],filter]};
    (type === "symbol" ? labels : layers).push(layer);
    return layer;
  }
  const width = (a,b) => ["interpolate",["linear"],["zoom"],5,a,16,b];
  for (const name of names) {
    const water = /water|river|lake|ocean|stream/i.test(name);
    const green = /park|landcover|landuse|forest|wood|green|natural/i.test(name);
    const buildings = /building/i.test(name);
    const roads = /road|transport|street|trail|path|rail/i.test(name);
    const boundary = /boundar|admin/i.test(name);
    const place = /place|settlement|town|cities|country|locality/i.test(name);
    const base = /^(earth|land|ocean)$/i.test(name);
    const fill = water ? "map-water" : green ? "map-green" : buildings ? "map-stone" :
      base ? "map-paper" : "map-area";
    add(name, "fill", {"fill-color":color(fill), "fill-opacity":water || base ? 1 : .76}, "Polygon");
    const kind = ["to-string",["coalesce",["get","class"],["get","kind"],["get","highway"],["get","type"],""]];
    const trail = /trail|path/i.test(name) ? true : ["any",
      ["in",kind,["literal",["path","footway","track","bridleway","cycleway","trail","pedestrian","steps"]]],
      ["==",["get","name"],"Trail"]];
    const major = ["in",kind,["literal",["motorway","trunk","primary","highway","major_road"]]];
    if (roads) {
      const line = (paint,filter,min=0) => {
        const layer = add(name,"line",paint,"LineString",{"line-cap":"round","line-join":"round"},min);
        layer.filter = ["all",layer.filter,filter];
      };
      line({"line-color":color("map-edge"),"line-width":width(.8,6.7)},["!",trail]);
      line({"line-color":["case",major,color("road"),color("bg")],"line-width":width(.5,5)},["!",trail]);
      line({"line-color":color("trail"),"line-width":width(.6,2.1),"line-dasharray":[2,2]},trail,9);
    } else {
      const contour = /contour|elevation|hillshade|terrain|relief/i.test(name);
      if (contour) Object.assign(layers.at(-1).paint,{"fill-color":color("hill"),"fill-opacity":.17});
      const line = {"line-color":color(water ? "map-river" : contour ? "hill" : "map-edge"),
        "line-width":width(.5,water ? 2.6 : 1.3),"line-opacity":contour ? .35 : .91};
      if (boundary) line["line-dasharray"] = [3,3];
      add(name,"line",line,"LineString",{},contour?10:0);
    }
    add(name, "circle", {"circle-radius":2.1,"circle-color":color("map-edge")}, "Point", {}, place ? 0 : 13);
    const text = {"text-color":color("ink"), "text-halo-color":color("bg"), "text-halo-width":2};
    const layout = {"text-field":["to-string",["coalesce",["get","name:en"],["get","name_en"],
      ["get","name"],["get","label"],""]], "text-font":["Noto Sans Regular"], "text-size":place ? width(12,17) : 12,
      "text-max-width":10, "text-padding":5};
    add(name, "symbol", text, "Point", {...layout, "icon-image":"place-pin", "icon-size":place ? .8 : .6,
      "text-anchor":"top","text-offset":[0,.7],"icon-optional":true}, place ? 0 : 14);
    if (roads || water) add(name,"symbol",text,"LineString",{...layout,"symbol-placement":"line"},13);
  }
  const order = l => l.type === "background" ? -1 : l.type !== "fill" ? 4 :
    /^(earth|land|ocean)$/i.test(l["source-layer"]) ? 0 : /water/i.test(l["source-layer"]) ? 3 : 1;
  layers.sort((a,b) => order(a)-order(b));
  layers.push(...labels);
  return style;
}

async function setupMaps(api, data) {
  const packs = data.packs;
  const choice = el("basemap");
  const note = el("map-status");
  const cover = el("coverage");
  const contains = (pack, lon, lat) => {
    const [w,s,e,n] = pack.bounds;
    return w <= lon && lon <= e && s <= lat && lat <= n;
  };
  const score = pack => places.reduce((n,p) => n + Number(contains(pack,p.lon,p.lat)),0);
  const ranked = packs.map(p => [p, score(p)]).sort((a,b) => b[1]-a[1]);
  for (const [p] of ranked) {
    const suffix = packs.some(q => p.name === q.name && p.id !== q.id) ? " · " + p.id.slice(0,6) : "";
    choice.add(new Option("Local · " + p.name + suffix,p.id));
  }
  if (!data.offline) choice.add(new Option("Online · OpenFreeMap","online"));
  choice.add(new Option("Coordinates","grid"));
  choice.value = ranked[0]?.[0].id || (data.offline ? "grid" : "online");
  let current, request;
  let registered = false;
  let failed = false;
  function status() {
    if (failed) return;
    note.hidden = !current;
    if (!current) return;
    const center = map.getCenter().wrap();
    const hint = !contains(current, center.lng, center.lat) ? " · Outside region" :
      map.getZoom() < current.low ? " · Zoom in for tiles" : "";
    note.textContent = "Offline · " + current.kind + " · z" + current.low + "–" + current.high + hint;
  }
  function error() {
    failed = offline = true;
    note.hidden = false;
    note.textContent = current ? "Map unavailable. Check this pack or switch maps." :
      "Online map unavailable. Pins still work.";
    schedulePins();
  }
  async function change() {
    request?.abort();
    request = new AbortController();
    const signal = request.signal;
    current = packs.find(p => p.id === choice.value);
    failed = false;
    note.hidden = true;
    cover.hidden = !current;
    offline = true;
    map.setStyle({version:8, sources:{}, layers:[]}, {diff:false});
    try {
      if (current) {
        if (!registered) {
          const {Protocol} = await import("./offline/pmtiles.mjs");
          if (signal.aborted) return;
          api.addProtocol("pmtiles", new Protocol().tile);
          registered = true;
        }
        map.setStyle(packStyle(current), {diff:false});
        offline = false;
      } else if (choice.value === "online") {
        await onlineMap(signal);
      }
      if (signal.aborted) return;
      status();
      refreshMap();
    } catch {
      if (!signal.aborted) error();
    }
  }
  cover.onclick = () => {
    if (!current) return;
    pauseJourney();
    overview = false;
    const [w,s,e,n] = current.bounds;
    map.fitBounds([[w,mercator(s)],[e,mercator(n)]],{padding:30,animate:false,maxZoom:current.high});
  };
  map.on("moveend", status);
  map.on("error", e => { if (current && (!e.sourceId || e.sourceId === "region")) error(); });
  choice.onchange = change;
  el("basemap-label").hidden = false;
  await change();
  satelliteControl(map,el("map-shell"));
}
