import { readFile } from "node:fs/promises";
import path from "node:path";

import { geoArea, geoMercator, geoPath } from "d3-geo";
import type { Feature, FeatureCollection, MultiPolygon, Polygon, Position } from "geojson";

export const MAP_WIDTH = 720;
export const MAP_HEIGHT = 510;

/** One county outline, ready to draw in a MAP_WIDTH x MAP_HEIGHT viewBox. */
export type CountyShape = { code: string; name: string; d: string; center: [number, number] };

type CountyProperties = { code: string; name: string };
type County = Feature<Polygon | MultiPolygon, CountyProperties>;
type Counties = FeatureCollection<Polygon | MultiPolygon, CountyProperties>;

/** d3-geo reads a ring wound the RFC 7946 way as "the whole globe except this county": turn it around. */
function clockwise(feature: County): County {
  if (geoArea(feature) <= 2 * Math.PI) return feature;
  const flip = (rings: Position[][]) => rings.map((ring) => [...ring].reverse());
  const { geometry } = feature;
  return {
    ...feature,
    geometry:
      geometry.type === "Polygon"
        ? { ...geometry, coordinates: flip(geometry.coordinates) }
        : { ...geometry, coordinates: geometry.coordinates.map(flip) },
  };
}

async function load(): Promise<CountyShape[]> {
  const file = path.join(process.cwd(), "public", "geo", "ro_counties.geojson");
  const raw = JSON.parse(await readFile(file, "utf-8")) as Counties;
  const counties: Counties = { type: "FeatureCollection", features: raw.features.map(clockwise) };
  const projection = geoMercator().fitExtent(
    [
      [4, 4],
      [MAP_WIDTH - 4, MAP_HEIGHT - 4],
    ],
    counties
  );
  const draw = geoPath(projection).digits(1);
  return (
    counties.features
      .map((f) => ({
        code: f.properties.code,
        name: f.properties.name,
        d: draw(f) ?? "",
        center: draw.centroid(f),
      }))
      // București lies inside Ilfov's outline: drawn last, so it stays visible and clickable.
      .sort((a, b) => Number(a.code === "B") - Number(b.code === "B"))
  );
}

let shapes: Promise<CountyShape[]> | null = null;

/** County outlines as SVG paths, computed once per server process from the local GeoJSON (no network). */
export function countyShapes(): Promise<CountyShape[]> {
  shapes ??= load().catch((cause: unknown) => {
    shapes = null; // do not keep a failed read for the life of the server
    throw cause;
  });
  return shapes;
}
