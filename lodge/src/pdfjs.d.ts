// the legacy build (older Safari) ships no types of its own: it has the same API as the main build's
declare module "pdfjs-dist/legacy/build/pdf.min.mjs" {
  export * from "pdfjs-dist";
}
