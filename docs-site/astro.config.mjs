// @ts-check
import { defineConfig } from 'astro/config';
import starlight from '@astrojs/starlight';
import { menu, REPO, SITE } from './pages.mjs';

export default defineConfig({
  site: SITE,
  redirects: { '/': '/getting-started/' },
  integrations: [
    starlight({
      title: 'woltspace',
      description: 'a place for builders to build',
      favicon: '/favicon.svg',
      head: [
        { tag: 'meta', attrs: { property: 'og:image', content: 'https://woltspace.com/og-image.png' } },
        { tag: 'meta', attrs: { property: 'og:image:width', content: '1200' } },
        { tag: 'meta', attrs: { property: 'og:image:height', content: '630' } },
        { tag: 'meta', attrs: { name: 'twitter:image', content: 'https://woltspace.com/og-image.png' } },
      ],
      // The look is woltspace.com's: keep woltspace.css and Header.astro in step with woltspace/site.
      customCss: ['./src/styles/woltspace.css'],
      components: {
        Header: './src/components/Header.astro',
        Footer: './src/components/Footer.astro',
      },
      routeMiddleware: './src/routeData.ts',
      social: [{ icon: 'github', label: 'GitHub', href: REPO }],
      sidebar: menu.map(({ label, items }) => ({
        label,
        items: items.map((item) => ({ label: item.label, slug: item.page })),
      })),
    }),
  ],
});
