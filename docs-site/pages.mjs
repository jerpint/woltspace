// The menu of docs.woltspace.com, and the whole list of what is public.
// `page` is a file in ../docs without `.md`; its address is /<page>/.
// A file in ../docs that is not listed here is not published; the build names it.
export const REPO = 'https://github.com/jerpint/woltspace';
export const SITE = 'https://docs.woltspace.com';

export const menu = [
  {
    label: 'docs',
    items: [
      { label: 'Getting started', page: 'getting-started' },
      { label: 'Wolts', page: 'wolts' },
      { label: 'The Lodge app', page: 'lodge-app' },
      { label: 'Telegram', page: 'telegram' },
      { label: 'Chat commands', page: 'chat-commands' },
      { label: 'Voice', page: 'voice' },
      { label: 'External access', page: 'external-access' },
      { label: 'Tailscale', page: 'tailscale' },
      { label: 'Scheduling', page: 'scheduling' },
      { label: 'Wolt orchestration', page: 'orchestration' },
      { label: 'Bring your harness', page: 'switching-models' },
      { label: 'Skills', page: 'skills' },
      { label: 'Shared skills', page: 'shared-skills' },
      { label: 'Custom creatures', page: 'custom-creatures' },
    ],
  },
  {
    label: 'run your lodge',
    items: [
      { label: 'Web pages', page: 'web-pages' },
      { label: 'Command line', page: 'cli' },
      { label: 'Updates', page: 'updates' },
      { label: 'Release notes', page: 'release-notes' },
      { label: 'Backup and restore', page: 'backup' },
      { label: 'Run in a container', page: 'containers' },
      { label: 'Native and container', page: 'native-and-container' },
      { label: 'App subdomains', page: 'wildcard-subdomain-setup' },
      { label: 'Another machine', page: 'digging' },
      { label: 'WhatsApp', page: 'whatsapp-agent-platform' },
      { label: 'Conversation history', page: 'conversation-history' },
      { label: 'Colony seeds', page: 'colony-seeds' },
      { label: 'Environment variables', page: 'environment' },
      { label: 'Field notes', page: 'field-notes' },
    ],
  },
  {
    label: 'contributors',
    items: [
      { label: 'Add a harness', page: 'adding-a-harness' },
      { label: 'Write a connector', page: 'connectors' },
      { label: 'Slack connector', page: 'slack-dm-agent-mvp' },
      { label: 'Skill delivery', page: 'skills-delivery' },
      { label: 'Client surfaces', page: 'client-surfaces' },
      { label: 'Lodge design system', page: 'lodge-design-system' },
      { label: "A wolt's look", page: 'wolt-look' },
      { label: 'Testing', page: 'testing' },
      { label: 'Releasing', page: 'releasing' },
    ],
  },
];

export const pages = menu.flatMap((group) => group.items.map((item) => item.page));
