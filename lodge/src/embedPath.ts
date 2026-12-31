// Whether this page is the small chat (/lodge-embed), which an app or a site page may frame, and not the whole Lodge.
// Decoded, as the server reads it: spelled another way (/%6Codge-embed) it is still the chat, never the Lodge in a frame.
export function isEmbedPath(pathname: string): boolean {
  try {
    return /^\/lodge-embed\/?$/.test(decodeURIComponent(pathname));
  } catch {
    return false; // a broken escape: the server has no such page
  }
}
