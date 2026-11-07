export type Box = { x: number; y: number; w: number; h: number };
export type Guide = { orientation: "vertical" | "horizontal"; position: number; start: number; end: number };

const EDGES = [0, 0.5, 1];

export function snapBox(moving: Box, others: Box[], threshold = 12): { x: number; y: number; guides: Guide[] } {
  const guides: Guide[] = [];
  let x = moving.x;
  let y = moving.y;
  let bestX: { delta: number; guide: Guide } | null = null;
  let bestY: { delta: number; guide: Guide } | null = null;
  for (const other of others) {
    for (const from of EDGES) {
      const movingX = moving.x + moving.w * from;
      const movingY = moving.y + moving.h * from;
      for (const to of EDGES) {
        const targetX = other.x + other.w * to;
        const targetY = other.y + other.h * to;
        const deltaX = targetX - movingX;
        const deltaY = targetY - movingY;
        if (Math.abs(deltaX) <= threshold && (!bestX || Math.abs(deltaX) < Math.abs(bestX.delta))) {
          bestX = {
            delta: deltaX,
            guide: {
              orientation: "vertical",
              position: targetX,
              start: Math.min(moving.y, other.y) - 16,
              end: Math.max(moving.y + moving.h, other.y + other.h) + 16,
            },
          };
        }
        if (Math.abs(deltaY) <= threshold && (!bestY || Math.abs(deltaY) < Math.abs(bestY.delta))) {
          bestY = {
            delta: deltaY,
            guide: {
              orientation: "horizontal",
              position: targetY,
              start: Math.min(moving.x, other.x) - 16,
              end: Math.max(moving.x + moving.w, other.x + other.w) + 16,
            },
          };
        }
      }
    }
  }
  if (bestX) {
    x += bestX.delta;
    guides.push({ ...bestX.guide, end: bestX.guide.end });
  }
  if (bestY) {
    y += bestY.delta;
    guides.push(bestY.guide);
  }
  return { x, y, guides };
}
