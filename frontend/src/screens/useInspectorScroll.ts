import { useCallback, useEffect, useRef } from "react";
import {
  INSPECTOR_BOTTOM_OFFSET,
  INSPECTOR_TOP_OFFSET,
  inspectorNeedsScroll,
} from "./inspectorScroll";

/**
 * Shared scene/step inspector scrolling for GUI-02 and GUI-03.
 *
 * Returns a ref for the inspector anchor and a `requestScroll` function. The
 * selection effect scrolls when the selected identity changes; click handlers
 * also call `requestScroll` so re-selecting the same scene works. Scrolling is
 * deferred two animation frames so the inspector has rendered after the state
 * update, and only runs when the inspector is not already comfortably visible.
 */
export function useInspectorScroll(selectionKey: number | string | null) {
  const ref = useRef<HTMLDivElement | null>(null);
  const previousKey = useRef<number | string | null>(selectionKey);

  const requestScroll = useCallback(() => {
    const run = () => {
      const element = ref.current;
      if (!element || typeof window === "undefined") return;
      const rect = element.getBoundingClientRect();
      if (
        !inspectorNeedsScroll(rect, window.innerHeight, {
          topOffset: INSPECTOR_TOP_OFFSET,
          bottomOffset: INSPECTOR_BOTTOM_OFFSET,
        })
      ) {
        return;
      }
      element.scrollIntoView({ behavior: "smooth", block: "start" });
    };
    if (typeof window !== "undefined" && typeof window.requestAnimationFrame === "function") {
      window.requestAnimationFrame(() => {
        window.requestAnimationFrame(run);
      });
    } else {
      run();
    }
  }, []);

  useEffect(() => {
    if (previousKey.current === selectionKey) return;
    previousKey.current = selectionKey;
    requestScroll();
  }, [selectionKey, requestScroll]);

  return { ref, requestScroll };
}
