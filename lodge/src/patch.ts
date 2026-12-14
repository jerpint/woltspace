import type { Msg } from "./room";

// A late field for an already-shown message: a page card's new version, a voice note's words once
// heard (arrives after the bubble, from chat_lodge's optional transcribed hook), or an audio url.
export function applyPatch(msg: Msg, patch: Msg): Msg {
  return {
    ...msg,
    ...(patch.page ? { page: patch.page } : patch.text !== undefined ? { text: patch.text } : { audio: patch.audio }),
  };
}
