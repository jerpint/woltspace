import { defineRouteMiddleware } from '@astrojs/starlight/route-data';

// The name in the corner leads to the main website, as it did when the docs lived there.
export const onRequest = defineRouteMiddleware((context) => {
  context.locals.starlightRoute.siteTitleHref = 'https://woltspace.com/';
});
