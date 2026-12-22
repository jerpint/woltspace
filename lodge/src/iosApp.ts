// The iPhone's home-screen app: its own edge swipe goes back through the browser's history, on top of the page's own
// swipe back (useSwipeBack). Both at once draw two screens sliding apart, one of them an old snapshot. There, the page
// keeps no history steps of its own and its swipe is the only one.
export const iosApp = typeof navigator !== "undefined" && (navigator as { standalone?: boolean }).standalone === true;
