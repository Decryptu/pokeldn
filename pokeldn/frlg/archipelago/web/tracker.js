import { installArt, MAP_WIDTH, paintMap, SEVII, TILE } from './art.js';

const PAGES = [['map', 'TOWN MAP'], ['card', 'TRAINER CARD'], ['bag', 'BAG'], ['link', 'WIRELESS']];
const POCKETS = ['ITEMS', 'KEY ITEMS', 'TRAPS'];
const GOALS = { champion: 'CHAMPION', eight_badges: '8 BADGES', pokedex_50: '50 CAUGHT', mewtwo: 'MEWTWO' };
const SEVII_REGION = 'Sevii Islands';

// Region of the checks -> tile of its town on the map.
const TOWNS = {
  'Pallet Town': [5, 13], 'Viridian City': [5, 10], 'Pewter City': [5, 6], 'Cerulean City': [15, 5], 'Vermilion City': [15, 11],
  'Celadon City': [12, 8], 'Saffron City': [15, 8], 'Fuchsia City': [13, 14], 'Cinnabar Island': [5, 16], 'Indigo Plateau': [3, 5],
};
// Every other Kanto place the console reports as its position.
const PLACES = {
  ...TOWNS,
  'Lavender Town': [19, 8], 'Route 1': [5, 12], 'Route 2': [5, 8], 'Route 3': [7, 6], 'Route 4': [12, 5], 'Route 5': [15, 7],
  'Route 6': [15, 10], 'Route 7': [14, 8], 'Route 8': [17, 8], 'Route 9': [17, 5], 'Route 10': [19, 6], 'Route 11': [17, 11],
  'Route 12': [19, 10], 'Route 13': [18, 13], 'Route 14': [16, 13], 'Route 15': [15, 14], 'Route 16': [10, 8], 'Route 17': [8, 11],
  'Route 18': [10, 14], 'Route 19': [13, 15], 'Route 20': [9, 16], 'Route 21': [5, 15], 'Route 22': [4, 10], 'Route 23': [3, 8],
  'Route 24': [15, 4], 'Route 25': [17, 3], 'Viridian Forest': [5, 8], 'Mt. Moon': [10, 5], 'S.S. Anne': [15, 11],
  'Underground Path': [15, 9], 'Diglett’s Cave': [16, 11], 'Victory Road': [3, 6], 'Rocket Hideout': [12, 8], 'Silph Co.': [15, 8],
  'Pokémon Mansion': [5, 16], 'Safari Zone': [13, 14], 'Pokémon League': [3, 5], 'Rock Tunnel': [19, 5], 'Seafoam Islands': [12, 16],
  'Pokémon Tower': [19, 8], 'Cerulean Cave': [14, 5], 'Power Plant': [19, 6], 'Celadon Dept.': [12, 8],
};

const ITEM_ICONS = [
  [/badge/i, null], [/trap|rocket tax/i, 'trap'], [/^gift/i, 'wild'], [/ball/i, 'ball'], [/^(tm|hm)\d/i, 'disc'], [/stone/i, 'stone'],
  [/nugget|dollars|coin/i, 'coin'], [/potion|restore|revive|repel|heal|pp max|candy|leftovers|egg/i, 'potion'],
];
const BADGE_ORDER = ['Boulder', 'Cascade', 'Thunder', 'Rainbow', 'Soul', 'Marsh', 'Volcano', 'Earth'];

const find = (selector) => document.querySelector(selector);
const node = (tag, props = {}, ...children) => {
  const element = Object.assign(document.createElement(tag), props);
  element.append(...children);
  return element;
};
const pairs = (list, entries) => list.replaceChildren(
  ...entries.map(([term, value]) => node('div', {}, node('dt', { textContent: term }), value instanceof Node ? value : node('dd', { textContent: value }))),
);

const screen = find('#screen');
let state = null;
let received = '';
let online = false;
let page = 'map';
let town = null;
let pocket = 0;
let item = null;
let gift = null;
let layout = null;

const iconOf = (name) => {
  const badge = BADGE_ORDER.findIndex((title) => name.startsWith(`${title} Badge`));
  if (badge >= 0) return `var(--badge-${badge})`;
  const match = ITEM_ICONS.find(([pattern, icon]) => icon && pattern.test(name));
  return `var(--item-${match?.[1] ?? 'key'})`;
};

const checksOf = (region) => state.locations.filter((location) => location.region === region);
const regionOf = (place) => {
  if (Object.hasOwn(TOWNS, place)) return place;
  const spot = PLACES[place];
  if (!spot) return state.map_section >= 143 ? SEVII_REGION : null;
  const distance = ([x, y]) => Math.hypot(x - spot[0], y - spot[1]);
  return Object.keys(TOWNS).toSorted((a, b) => distance(TOWNS[a]) - distance(TOWNS[b]))[0];
};
const centerOf = (tile) => (tile
  ? { x: layout.left + tile[0] * TILE + TILE / 2, y: tile[1] * TILE + TILE / 2 }
  : { x: layout.sevii.x + SEVII.width / 2, y: layout.sevii.y + SEVII.height / 2 });
const townCenter = (region) => centerOf(region === SEVII_REGION ? null : TOWNS[region]);

const place = (element, { x, y }, size) => {
  element.style.left = `${x - size / 2}px`;
  element.style.top = `${y - size / 2}px`;
  return element;
};

const renderMap = () => {
  const here = regionOf(state.map_name);
  town ??= here ?? 'Pallet Town';
  const marks = state.regions.map(({ name }) => {
    const checks = checksOf(name);
    const done = checks.filter(({ checked }) => checked).length;
    const progress = done === checks.length ? 'done' : done ? 'some' : '';
    const button = node('button', { className: `${progress} ${name === town ? 'open' : ''}`, ariaLabel: name });
    button.addEventListener('click', () => selectTown(name));
    return place(button, townCenter(name), 14);
  });
  if (here) marks.push(place(node('i'), here === SEVII_REGION ? centerOf(null) : centerOf(PLACES[state.map_name]), 16));
  find('#towns').replaceChildren(...marks);

  const checks = checksOf(town);
  find('#plate b').textContent = town;
  find('#plate span').textContent = `${checks.filter(({ checked }) => checked).length}/${checks.length} CHECKS`;
  find('#checks .scroll').replaceChildren(
    ...checks.map(({ name, checked }) => node('p', { className: checked ? 'done' : '', textContent: name })),
  );
  find('#notice').replaceChildren(
    ...(online ? [
      state.hello_seen ? `${state.player} is at ${state.map_name}.` : 'Waiting for the game to connect…',
      `Checks ${state.checks_done}/${state.checks_total}`,
      state.goal_reached ? 'The goal is complete!' : `Goal: ${GOALS[state.goal] ?? state.goal}`,
      `Items ${state.items_delivered}/${state.items_total}`,
    ] : ['The bridge is not running.', '', 'Start it again to go on.', '']).map((textContent) => node('p', { textContent })),
  );
};

const renderCard = () => {
  find('.card').classList.toggle('gold', state.goal_reached);
  find('#seed').textContent = `IDNo.${state.seed_hash.replace('0x', '')}`;
  const party = node('dd', { className: 'party', ariaLabel: `${state.party_count} of 6` });
  party.append(...Array.from({ length: 6 }, (_, i) => node('b', { className: i < state.party_count ? 'on' : '' })));
  pairs(find('#profile dl'), [
    ['NAME', state.player],
    ['MONEY', `₽${state.money}`],
    ['POKéDEX', `${state.dex_caught}`],
    ['PARTY', party],
    ['CHECKS', `${state.checks_done}/${state.checks_total}`],
    ['GOAL', GOALS[state.goal] ?? state.goal],
    ['PLACE', state.hello_seen ? state.map_name : '-----'],
  ]);
  find('#badges').replaceChildren(...state.telemetry.badges.map(({ name, earned }, i) => {
    const slot = node('li', { className: earned ? 'on' : '', textContent: i + 1, title: `${name} Badge` });
    if (earned) slot.style.backgroundImage = `var(--badge-${i})`;
    return slot;
  }));
};

const renderBag = () => {
  const items = state.received_items.filter((entry) => entry.pocket === POCKETS[pocket]).toReversed();
  const current = items.find(({ index }) => index === item) ?? items[0];
  item = current?.index ?? null;
  find('#pocket-tab h2').textContent = POCKETS[pocket];
  find('#delivered').textContent = `${state.items_delivered}/${state.items_total} IN GAME`;
  find('#items').replaceChildren(...items.map((entry) => {
    const button = node('button', { className: `${entry.delivered ? '' : 'wait'} ${entry === current ? 'open' : ''}` },
      node('i', { className: 'cursor' }), node('span', { textContent: entry.name }),
      node('small', { textContent: entry.delivered ? entry.sender : 'ON ITS WAY' }));
    button.addEventListener('click', () => selectItem(entry.index));
    return button;
  }));
  if (!items.length) find('#items').append(node('p', { className: 'none', textContent: 'Nothing here yet.' }));
  find('#about i').style.backgroundImage = current ? iconOf(current.name) : 'var(--item-ball)';
  find('#about p').textContent = current
    ? `${current.name}, sent by ${current.sender}. ${current.delivered ? 'It is in the game.' : 'It arrives when the game is connected.'}`
    : 'Items the other players send you go in this pocket.';
};

const renderLink = () => {
  pairs(find('#status dl'), [
    ['GAME', state.hello_seen ? 'LINKED' : 'WAITING'],
    ['SERVER', state.ap_connected ? 'ONLINE' : 'OFFLINE'],
    ['SEED', state.seed_hash.replace('0x', '')],
    ['GOAL', GOALS[state.goal] ?? state.goal],
    ['ITEMS', `${state.items_delivered}/${state.items_total}`],
  ]);
  gift ??= state.catalog_items[0];
  find('#gift').textContent = gift;
  const lines = state.log.length ? state.log : ['No messages yet.'];
  find('#log .scroll').replaceChildren(...lines.toReversed().map((textContent) => node('p', { textContent })));
};

const RENDER = { map: renderMap, card: renderCard, bag: renderBag, link: renderLink };

const render = () => {
  const linked = online && state?.hello_seen && state.ap_connected;
  const signal = find('#signal');
  signal.className = linked ? 'on' : online && (state?.hello_seen || state?.ap_connected) ? 'wait' : '';
  signal.ariaLabel = linked ? 'Game and server connected' : 'Not fully connected';
  if (state) RENDER[page]();
};

const reveal = (selector) => find(selector)?.scrollIntoView({ block: 'nearest' });
const selectTown = (name) => {
  town = name;
  find('#checks .scroll').scrollTop = 0;
  render();
};
const selectItem = (index) => {
  item = index;
  render();
  reveal('#items .open');
};
const turnPocket = (step) => {
  pocket = (pocket + step + POCKETS.length) % POCKETS.length;
  item = null;
  render();
};
const openPage = (name) => {
  page = name;
  closePopup();
  find('#title').textContent = PAGES.find(([id]) => id === name)[1];
  for (const element of document.querySelectorAll('.page')) element.classList.toggle('open', element.id === name);
  for (const button of find('#tabs').children) button.classList.toggle('open', button.dataset.page === name);
  render();
};

const popup = find('#popup');
let choose = null;
const closePopup = (choice = null) => {
  popup.hidden = true;
  choose?.(choice);
  choose = null;
};
const ask = (question, options, chosen) => new Promise((resolve) => {
  popup.querySelector('h2').textContent = question;
  const buttons = options.map((option) => {
    const button = node('button', { type: 'button' }, node('i', { className: 'cursor' }), option);
    button.addEventListener('click', () => closePopup(option));
    return button;
  });
  popup.querySelector('.scroll').replaceChildren(...buttons);
  popup.hidden = false;
  choose = resolve;
  buttons[Math.max(options.indexOf(chosen), 0)].focus();
});

const refresh = async () => {
  try {
    const response = await fetch('/api/state');
    const text = await response.text();
    if (online && text === received) return;
    state = JSON.parse(text);
    received = text;
    online = true;
  } catch {
    if (!online) return;
    online = false;
  }
  render();
};

const run = async (cmd) => {
  try {
    await fetch('/api/command', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ cmd }) });
  } finally {
    await refresh();
  }
};

const submit = async (event) => {
  event.preventDefault();
  const { command } = event.target.dataset;
  const input = event.target.querySelector('input');
  if (command === '/death') {
    if (await ask('Make the party faint?', ['NO', 'YES']) === 'YES') await run(command);
    return;
  }
  const text = command === '/give' ? gift : input.value.trim();
  if (!text) return;
  if (input) input.value = '';
  await run(`${command} ${text}`.trim());
};

const stepTown = (dx, dy) => {
  const from = townCenter(town);
  const ahead = state.regions.map(({ name }) => {
    const { x, y } = townCenter(name);
    const along = (x - from.x) * dx + (y - from.y) * dy;
    const aside = Math.abs((x - from.x) * dy) + Math.abs((y - from.y) * dx);
    return { name, along, cost: along + aside * 4 };
  }).filter(({ along }) => along > 0);
  if (ahead.length) selectTown(ahead.reduce((best, next) => (next.cost < best.cost ? next : best)).name);
};
const stepItem = (step) => {
  const rows = [...find('#items').querySelectorAll('button')];
  rows[rows.findIndex((row) => row.classList.contains('open')) + step]?.click();
};

const ARROWS = { ArrowUp: [0, -1], ArrowDown: [0, 1], ArrowLeft: [-1, 0], ArrowRight: [1, 0] };
const onKey = (event) => {
  if (event.target instanceof HTMLInputElement || event.ctrlKey || event.metaKey || event.altKey) return;
  const arrow = ARROWS[event.key];
  if (!popup.hidden) {
    if (event.key === 'Escape') closePopup();
    if (!arrow) return;
    event.preventDefault();
    const { activeElement } = document;
    (arrow[1] < 0 ? activeElement.previousElementSibling : activeElement.nextElementSibling)?.focus();
    return;
  }
  const number = PAGES[Number.parseInt(event.key, 10) - 1];
  if (number) openPage(number[0]);
  if (!arrow || !state) return;
  if (page === 'map') stepTown(...arrow);
  else if (page === 'bag' && arrow[0]) turnPocket(arrow[0]);
  else if (page === 'bag') stepItem(arrow[1]);
  else return;
  event.preventDefault();
};

// The art scale is a whole number of device pixels, so no art pixel is wider than its neighbour.
const fit = () => {
  const ratio = window.devicePixelRatio;
  const [width, height] = [Math.floor(window.innerWidth * ratio), Math.floor(window.innerHeight * ratio)];
  const tall = height > width * .9;
  const [minWidth, minHeight, maxWidth, maxHeight] = tall ? [240, 320, 320, 640] : [360, 200, 480, 270];
  const scale = Math.max(1, Math.floor(Math.min(width / minWidth, height / minHeight)));
  const across = Math.min(maxWidth, Math.floor(width / scale));
  const down = Math.min(maxHeight, Math.floor(height / scale));
  screen.classList.toggle('tall', tall);
  Object.assign(screen.style, {
    width: `${across}px`,
    height: `${down}px`,
    left: `${Math.floor((width - across * scale) / 2) / ratio}px`,
    top: `${Math.floor((height - down * scale) / 2) / ratio}px`,
    transform: `scale(${scale / ratio})`,
  });
  layout = tall ? paintMap(find('#atlas canvas'), across, 176) : paintMap(find('#atlas canvas'), MAP_WIDTH + 48, down - 16 - 42);
  render();
};

installArt();
find('#tabs').append(...PAGES.map(([name, title], i) => {
  const button = node('button', { title }, node('kbd', { textContent: i + 1 }), name.toUpperCase());
  button.dataset.page = name;
  button.addEventListener('click', () => openPage(name));
  return button;
}));
find('#pocket-tab .left').addEventListener('click', () => turnPocket(-1));
find('#pocket-tab .right').addEventListener('click', () => turnPocket(1));
find('#gift').addEventListener('click', async () => {
  gift = await ask('Give which item?', state.catalog_items, gift) ?? gift;
  render();
});
popup.addEventListener('click', (event) => {
  if (event.target === popup) closePopup();
});
for (const form of document.querySelectorAll('.plank')) form.addEventListener('submit', submit);
document.addEventListener('keydown', onKey);
window.addEventListener('resize', fit);
fit();
openPage(page);
await refresh();
setInterval(refresh, 1200);
