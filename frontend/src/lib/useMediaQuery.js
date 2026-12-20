import { useEffect, useState } from "react";

// The phone layout starts below this width; the CSS in mobile.css uses the same breakpoint.
export const PHONE_QUERY = "(max-width: 760px)";

const matches = query => typeof window !== "undefined" && typeof window.matchMedia === "function" && window.matchMedia(query).matches;

/** True while the media query matches; follows window resizes and phone rotation. */
export function useMediaQuery(query) {
  const [value, setValue] = useState(() => matches(query));
  useEffect(() => {
    if (typeof window.matchMedia !== "function") return undefined;
    const list = window.matchMedia(query), update = () => setValue(list.matches);
    update();
    list.addEventListener?.("change", update);
    return () => list.removeEventListener?.("change", update);
  }, [query]);
  return value;
}
