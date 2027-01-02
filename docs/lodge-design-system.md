# Lodge design system

The Lodge app UI lives in `lodge/` and its shared component primitives and
styling conventions are documented in [`lodge/src/ui/README.md`](../lodge/src/ui/README.md).

## Rules of the trail

1. Prefer shared primitives from `lodge/src/ui/` before adding a screen-specific
   style or component.
2. Keep mutations narrow and explicit. Show saving, saved, and error states,
   revert optimistic controls on failure, and announce feedback with live regions.
3. Every control needs a label and keyboard focus. Do not encode state using
   color alone.
4. Build narrow-screen behavior first so every screen stays usable on a phone as
   well as desktop.
