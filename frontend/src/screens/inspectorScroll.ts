/** Pure visibility math for scrolling a selected scene's inspector into view. */

export interface InspectorRect {
  top: number;
  bottom: number;
}

export interface InspectorScrollOptions {
  /** Height reserved by sticky top chrome (header + margin). */
  topOffset?: number;
  /** Height reserved by the sticky action bar (plus breathing room). */
  bottomOffset?: number;
  /** Comfortable minimum visible inspector height before scrolling up. */
  comfortHeight?: number;
}

export const INSPECTOR_TOP_OFFSET = 92;
export const INSPECTOR_BOTTOM_OFFSET = 112;
const INSPECTOR_COMFORT_HEIGHT = 160;

/**
 * True when the inspector is off-screen or too close to the sticky chrome.
 * When the inspector's top already sits comfortably in the viewport, leave the
 * scroll position alone so editing a field never causes unexpected movement.
 */
export function inspectorNeedsScroll(
  rect: InspectorRect,
  viewportHeight: number,
  options: InspectorScrollOptions = {},
): boolean {
  const topOffset = options.topOffset ?? INSPECTOR_TOP_OFFSET;
  const bottomOffset = options.bottomOffset ?? INSPECTOR_BOTTOM_OFFSET;
  const comfort =
    options.comfortHeight ?? Math.min(INSPECTOR_COMFORT_HEIGHT, Math.max(48, viewportHeight - topOffset - bottomOffset));
  const visibleTop = topOffset + 16;
  const visibleBottom = viewportHeight - bottomOffset;
  if (visibleBottom <= visibleTop + 24) return true;
  // Inspector starts under the sticky header or above the viewport.
  if (rect.top < visibleTop) return true;
  // Inspector starts near/below the action bar, leaving too little visible.
  if (rect.top > visibleBottom - comfort) return true;
  return false;
}
