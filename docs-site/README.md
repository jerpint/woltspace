# docs.woltspace.com

This folder builds the public docs from the Markdown in [`../docs`](../docs). Those files are the only copy: edit
them there. They need no frontmatter, only a `# Title` on the first line, and ordinary relative links.

- **Publish a page:** add it to `pages.mjs`, which is the menu. A page that is not listed stays off the site, and the
  build prints its name.
- **Preview:** `npm ci`, then `npm run dev` in this folder. Run `npm run sync` after editing a page in `../docs`.
- **Note boxes:** write GitHub's `> [!NOTE]`; the site draws its own box.

`sync.mjs` writes the pages to `src/content/docs`, which is not in git. The look (`woltspace.css`, `Header.astro`) is the
one of woltspace.com, kept in [woltspace/site](https://github.com/woltspace/site), which also serves the carousel's videos.
