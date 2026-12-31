/**
 * Shared scrolling math for bounded collections (workflow steps, scenes,
 * verification steps and future repeated-content lists).
 *
 * Keeping the math pure makes it testable and keeps every caller using the
 * same "only move when the selected item is actually out of view" rule, so
 * selecting a visible item never causes a surprise scroll.
 */

export type CollectionAxis = "vertical" | "horizontal";

export interface CollectionRect {
  top: number;
  bottom: number;
  left: number;
  right: number;
}

/**
 * Distance the collection should scroll so the item is visible with a small
 * breathing margin. Returns 0 when the item is already comfortably visible.
 * Negative values scroll back towards the start; positive towards the end.
 */
export function collectionScrollDelta(
  container: CollectionRect,
  item: CollectionRect,
  axis: CollectionAxis,
  margin = 8,
): number {
  const containerStart = axis === "vertical" ? container.top : container.left;
  const containerEnd = axis === "vertical" ? container.bottom : container.right;
  const itemStart = axis === "vertical" ? item.top : item.left;
  const itemEnd = axis === "vertical" ? item.bottom : item.right;

  if (itemStart < containerStart + margin) {
    return itemStart - (containerStart + margin);
  }
  if (itemEnd > containerEnd - margin) {
    return itemEnd - (containerEnd - margin);
  }
  return 0;
}

/**
 * Reveal the selected child inside its own scroll container without moving the
 * page. Only the collection itself scrolls, and only when needed.
 */
export function revealCollectionItem(
  container: HTMLElement | null,
  selector: string,
  axis: CollectionAxis,
): void {
  if (!container) return;
  const item = container.querySelector<HTMLElement>(selector);
  if (!item) return;
  const itemRect = item.getBoundingClientRect();
  if (itemRect.width === 0 && itemRect.height === 0) return;
  const containerRect = container.getBoundingClientRect();
  const delta = collectionScrollDelta(containerRect, itemRect, axis);
  if (delta === 0) return;
  const reduceMotion =
    typeof window.matchMedia === "function" &&
    window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  const behavior: ScrollBehavior = reduceMotion ? "auto" : "smooth";
  if (axis === "horizontal") {
    container.scrollBy({ left: delta, behavior });
  } else {
    container.scrollBy({ top: delta, behavior });
  }
}
