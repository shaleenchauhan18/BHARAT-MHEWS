// One small line icon for each hazard, drawn on a 24 by 24 grid.
const PATHS = {
  flood: "M4 10.5 12 4l8 6.5M6.5 9v4.5M17.5 9v4.5M3 17c1.5-1.400 3-1.400 4.5 0s3 1.400 4.5 0 3-1.400 4.5 0 3 1.400 4.5 0M3 21c1.5-1.400 3-1.400 4.5 0s3 1.400 4.5 0 3-1.400 4.5 0 3 1.400 4.5 0",
  cyclone: "M12 9.5a2.5 2.5 0 1 0 0 5 2.5 2.5 0 0 0 0-5ZM12 6.5c-4 0-6.5 2.300-6.5 5.5 0 5 4 8.5 9.5 9M12 17.5c4 0 6.5-2.300 6.5-5.5 0-5-4-8.5-9.5-9",
  landslide: "M3 21h18M3 21V6l5-2 4 7 4 3 5 7M15.5 6.5a1.800 1.800 0 1 0 0-3.600 1.800 1.800 0 0 0 0 3.600ZM20 12a1.5 1.5 0 1 0 0-3 1.5 1.5 0 0 0 0 3Z",
  heatwave: "M12 16a4 4 0 1 0 0-8 4 4 0 0 0 0 8ZM12 2.5v2.5M12 19v2.5M2.5 12H5M19 12h2.5M5.300 5.300 7 7M17 17l1.700 1.700M5.300 18.700 7 17M17 7l1.700-1.700",
  earthquake: "M2.5 12H6l2-6 3.5 13 3-10 2 5 1.5-2h3.5",
  wildfire: "M12 21.5c-4 0-6.5-2.600-6.5-6.200 0-4 3.5-5.300 3.5-9.300 2 .8 3.300 2.300 3.600 4.5.8-.6 1.300-1.5 1.400-2.700 2.700 1.900 4.5 4.5 4.5 7.5 0 3.600-2.5 6.200-6.5 6.200Z",
};

const HEART = "M12 20.5S3.500 15.500 3.500 9.300A4.800 4.800 0 0 1 12 6.300a4.800 4.800 0 0 1 8.500 3c0 6.200-8.500 11.200-8.500 11.200Z";

const lineIcon = (shape, name) => {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("class", name);
  svg.setAttribute("aria-hidden", "true");
  const path = document.createElementNS(svg.namespaceURI, "path");
  path.setAttribute("d", shape);
  svg.append(path);
  return svg;
};

export const hazardIcon = (hazard) => lineIcon(PATHS[hazard], "hazard-icon");
export const heartIcon = () => lineIcon(HEART, "heart-icon");
