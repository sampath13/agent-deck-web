// Sizing rules for the right-hand side panel (the thread-page design reference).
export const MIN_SIDE = 260; // dragging never goes below this
export const MAX_FRACTION = 0.85; // ...or above this share of the window
export const DEFAULT_FRACTION = 0.46; // the default width, as a share of the thread area
export const DEFAULT_MIN = 340;
export const DEFAULT_MAX = 720;

export const clampSide = (width: number, viewport: number) =>
  Math.min(Math.max(width, MIN_SIDE), Math.max(MIN_SIDE, Math.floor(viewport * MAX_FRACTION)));

// 46% of the thread area, kept between 340 and 720 px.
export const defaultSide = (layoutWidth: number) =>
  Math.min(Math.max(Math.round(layoutWidth * DEFAULT_FRACTION), DEFAULT_MIN), DEFAULT_MAX);
