// Every picture of the tracker, drawn at one CSS pixel per art pixel. `installArt` hands them to
// tracker.css as custom properties; tracker.js scales the whole screen by a whole number of device pixels.

const canvas = (width, height, paint) => {
  const element = Object.assign(document.createElement('canvas'), { width, height });
  const context = element.getContext('2d');
  paint((x, y, color, w = 1, h = 1) => {
    context.fillStyle = color;
    context.fillRect(x, y, w, h);
  }, context);
  return element;
};

// One character per pixel, "." clear. `mirror` appends each row reversed, `flip` each column.
const sprite = (drawing, palette, { mirror = false, flip = false } = {}) => {
  const half = drawing.trim().split('\n').map((row) => row.trim());
  const wide = mirror ? half.map((row) => row + [...row].reverse().join('')) : half;
  const rows = flip ? [...wide, ...wide.toReversed()] : wide;
  return canvas(rows[0].length, rows.length, (dot) => {
    for (const [y, row] of rows.entries()) {
      for (const [x, key] of [...row].entries()) {
        if (key !== '.') dot(x, y, palette[key]);
      }
    }
  });
};

const window9 = (drawing, palette) => sprite(drawing, palette, { mirror: true, flip: true });

const STD = `
  .bbbb
  bbbbb
  bbcee
  bbeff
  bbeff`;
const BUTTON = `
  ..bbbb
  .bllll
  blffff
  blffff
  blffff
  blffff`;
const PILL = `
  .ff
  fff
  fff`;
const SLOT = `
  .ll
  l..
  l..`;
const DIALOG = `
  .........bbbbb
  .......bcddddd
  .....bcddddddd
  ....bddddeffff
  ...bdddeffffff
  ..bdddffffffff
  .bdddfffffffff
  .cddffffffffff
  bddeffffffffff
  cddfffffffffff
  bddfffffffffff
  bddffggfffffff
  bddfggggffffff
  bddfggggffffff`;
const CARD = `
  ....bbbbbb
  ..bbbbbbbb
  .bbbssssss
  .bbsffffff
  bbsfffffff
  bbsfffffff
  bbsfffffff
  bbsfffffff
  bbsfffffff
  bbsfffffff`;
const SHEET = `
  bbbbbbbbbb
  bbllllllll
  blaaaaaaaa
  blaadddddd
  blaadddfff
  blaaddffff
  blaadfffff
  blaadfffff
  blaadfffff
  blaadfffff`;

const grey = '#6b6b6b';
const slate = '#606070';
const WINDOWS = {
  std: [STD, { b: grey, c: grey, e: '#efe7b5', f: '#ffffd6' }],
  field: [STD, { b: grey, c: grey, e: '#d6d6de', f: '#ffffff' }],
  dialog: [DIALOG, { b: '#4a73a5', c: '#73a5c6', d: '#a5d6e7', e: '#d6e7f7', f: '#ffffff', g: '#e7f7ff' }],
  card: [CARD, { b: slate, s: '#a0a0a0', f: '#f8f8f8' }],
  sheet: [SHEET, { b: grey, l: '#efe7ad', a: '#f7ce73', d: '#d6b552', f: '#ffffce' }],
  green: [BUTTON, { b: '#4a7352', l: '#c5f7a5', f: '#7bce6b' }],
  blue: [BUTTON, { b: '#42638c', l: '#c5deff', f: '#7bade7' }],
  red: [BUTTON, { b: '#843121', l: '#ffc6a5', f: '#e77352' }],
  pill: [PILL, { f: '#d0e0f0' }],
  'pill-gold': [PILL, { f: '#f8f0b8' }],
  key: [PILL, { f: '#ffffff' }],
  slot: [SLOT, { l: '#d0e0f0' }],
  icon: [PILL, { f: '#ffffff' }],
};

const BALL = `
  ....kkkk
  ..kkrrrr
  .krrllrr
  .krllrrr
  krrlrrrr
  krrrrrrr
  kRrrrrkk
  kkRRRkww
  kwkkkkww
  kwwwwwkk
  kwwwwwww
  kWwwwwww
  .kWwwwww
  .kkWWwww
  ..kkWWWW
  ....kkkk`;
const RED = { k: '#303030', r: '#e73921', l: '#ff9473', R: '#a52118', w: '#f8f8f8', W: '#bdbdc6' };

const ICONS = {
  ball: () => sprite(BALL, RED, { mirror: true }),
  wild: () => sprite(BALL, { ...RED, r: '#7b5ac6', l: '#c6a5f7', R: '#523984' }, { mirror: true }),
  potion: () => sprite(`
    ......kk
    .....kww
    .....kWw
    ....kkkk
    ....kppp
    ...kpppp
    ..kpqqpp
    .kpqqppp
    .kpqpppp
    .kwwwwww
    .kwwwwrr
    .kwwwrrr
    .kwwwwrr
    .kPppppp
    .kPPpppp
    ..kkkkkk`, { k: '#393942', w: '#f8f8f8', W: '#adadbd', p: '#c673de', q: '#efb5ff', P: '#843994', r: '#e73921' }, { mirror: true }),
  key: () => sprite(`
    .....kkkkkk.....
    ....kyyyyyyk....
    ...kyllyyyyYk...
    ...kylkkkkyYk...
    ...kylk..kyYk...
    ...kyykkkkyYk...
    ...kYyyyyyYYk...
    ....kYYyyYYk....
    .....kkyYkk.....
    ......kyYk......
    ......kyYkkk....
    ......kyYyYk....
    ......kyYkkk....
    ......kyYyyYk...
    ......kYYkkkk...
    .......kk.......`, { k: '#634a10', y: '#f7ce42', l: '#fff7b5', Y: '#c68c21' }),
  coin: () => sprite(`
    .....kkk
    ...kkyyy
    ..kyylll
    .kyllyyy
    .kylyyyy
    kylyyYYY
    kylyyYll
    kylyyYll
    kylyyYll
    kylyyYll
    kyyyyYYY
    .kyyyyyy
    .kYyyyyy
    ..kYYyyy
    ...kkYYY
    .....kkk`, { k: '#634a10', y: '#f7ce42', l: '#fff7b5', Y: '#c68c21' }, { mirror: true }),
  stone: () => sprite(`
    .......k
    ......kl
    .....kll
    ....klla
    ...kllaa
    ..kllaaa
    .kllaaaa
    klaaaaaa
    kdaaaaaa
    .kdaaaaa
    ..kdaaaa
    ...kddaa
    ....kdda
    .....kdd
    ......kd
    .......k`, { k: '#214a42', a: '#52c6a5', l: '#c6ffe7', d: '#298473' }, { mirror: true }),
  trap: () => sprite(`
    ....kkkk
    ..kkwwww
    .kwwwwww
    .kwwwwww
    kwwwwwww
    kwkkkwww
    kwkkkkww
    kwkkkkwk
    kwwkkwwk
    .kwwwwww
    ..kkwwww
    ...kwkwk
    ...kwkwk
    ...kWWWW
    ....kkkk
    ........`, { k: '#42215a', w: '#efe7f7', W: '#b59cc6' }, { mirror: true }),
  disc: () => canvas(16, 16, (dot) => {
    for (let y = 0; y < 16; y += 1) {
      for (let x = 0; x < 16; x += 1) {
        const r = Math.hypot(x - 7.5, y - 7.5);
        if (r > 8) continue;
        const shine = Math.abs(x - y) < 3 || Math.abs(x + y - 15) < 2;
        if (r > 7 || (r > 2.2 && r < 3)) dot(x, y, '#4a5a73');
        else if (r < 2.2) dot(x, y, '#ffffff');
        else dot(x, y, shine ? '#d6f7ff' : '#73b5de');
      }
    }
  }),
};

const BADGES = [
  `
  ........
  .....kkk
  ....klll
  ...kllll
  ..klllll
  .kllmmmm
  .kllmmmm
  .kllmmmm
  .kllmmmm
  .kddmmmm
  .kdddddd
  ..kddddd
  ...kdddd
  ....kddd
  .....kkk
  ........`, `
  .......k
  .......k
  ......kl
  ......kl
  .....kll
  .....klm
  ....klmm
  ...klmmm
  ...klmdd
  ..klmdll
  ..klmdll
  ..klmmdd
  ..kdmmmm
  ...kdddd
  ....kkkk
  ........`, `
  .......k
  ......kl
  ......kl
  ..kkkkll
  ..kllklk
  ..klkkkm
  .kkkkmmm
  kllkmmmm
  kddkmmmm
  .kkkkmmm
  ..kdkkkm
  ..kddkdk
  ..kkkkdd
  ......kd
  ......kd
  .......k`, `
  .....kkk
  ....klll
  ..kkkllm
  .kllkklm
  .klllkkk
  kkllkkll
  klkkklmm
  klmklmmd
  kmmklmmd
  kdkkklmm
  kkddkkll
  .kdddkkk
  .kddkkmd
  ..kkkmdd
  ....kddd
  .....kkk`, `
  ........
  ..kkkk..
  .kllllk.
  klllmmmk
  kllmmmmm
  kllmmmmm
  klmmmmmm
  kmmmmmmm
  .kmmmmmm
  ..kmmmmm
  ...kmmmm
  ....kmmm
  .....kmm
  ......km
  .......k
  ........`, `
  ........
  .....kkk
  ...kklll
  ..klllmm
  .kllmmdd
  .klmmdll
  klmmdlll
  klmmdlll
  klmmdlll
  kmmmdlll
  .kmmmdll
  .kdmmmdd
  ..kddmmm
  ...kkddd
  .....kkk
  ........`, `
  .......k
  ......kl
  ..k...kl
  .klk.kll
  .kllkklm
  klklllmm
  kllllmmm
  kllmmmmd
  klmmmmdd
  kmmmmddk
  kmmmmdkk
  .kmmmdkk
  .kddmmdd
  ..kddddd
  ...kkkkk
  ........`, `
  .......k
  .....kkl
  ...kklll
  ..klkllm
  .kllklmm
  .klmmkmm
  ..kmmmkm
  .kkdmmmk
  klkkddmm
  klmmkkdd
  .kmmmmkk
  ..kkdddm
  ....kkkk
  ......kl
  ......kd
  .......k`];
const METAL = { k: '#000000', l: '#f8f8f8', m: '#c0c0c0', d: '#787878' };

// The right half of a mirrored badge sits in shadow.
const badge = (drawing) => {
  const picture = sprite(drawing, METAL, { mirror: true });
  const context = picture.getContext('2d');
  const shade = { 248: 192, 192: 152, 120: 96 };
  const image = context.getImageData(9, 0, 7, 16);
  for (let i = 0; i < image.data.length; i += 4) {
    const tone = shade[image.data[i]];
    if (tone) image.data.fill(tone, i, i + 3);
  }
  context.putImageData(image, 9, 0);
  return picture;
};

const HEAD = `
  ....kkkk
  ..kkrrrr
  .krrrrrr
  .krrrwww
  krrrwwrr
  kRrrrwww
  kRkkkkkk
  kkwwwwww
  khkkkkkk
  khhsssss
  .kssksss
  .kssksss
  ..kSssss
  ...kkkkk`;

const TRAINER = `
  ........kkkk
  ......kkrrrr
  .....krrlrrr
  ....krrlrrrr
  ....krrrrwww
  ....kRrrwwrr
  ....kRRrrwww
  ....kRkkkkkk
  ...kkwwwwwww
  ..khkkkkkkkk
  ..khhhkssssk
  ...khksskwss
  ....kssskkss
  ....kSssssss
  .....kSsssss
  ......kkSSss
  ....kkrkkkkk
  ...krrrRwwww
  ..krrrrRwwww
  ..knrrrrRwww
  .knnkrrrRwww
  .knnkrrrrRww
  .knk.krrrRww
  .ksk.krrrRww
  .ksk.kRrrRww
  .kssk.kRRkkk
  ..kkk.kyyyyy
  ......kbbbbb
  .....kbjbbbb
  .....kbjbbbk
  .....kbjbbBk
  .....kbjbbk.
  .....kbjbBk.
  ....kbbjbBk.
  ....kbbbbBk.
  ....kbbbBk..
  ....kBBBBk..
  ...kwwrrrk..
  ..krrrrrRk..
  ..kkkkkkkk..`;
const SKIN = {
  k: '#292931', r: '#e74a39', l: '#ff9c84', R: '#a52921', w: '#f8f8f8', h: '#6b4229', s: '#ffce9c', S: '#de9463',
  n: '#39426b', y: '#8c6b39', b: '#4a84bd', j: '#73adde', B: '#295284',
};

const bag = () => canvas(48, 56, (dot) => {
  const paint = (inside, shade) => {
    for (let y = 0; y < 56; y += 1) {
      for (let x = 0; x < 48; x += 1) {
        if (!inside(x, y)) continue;
        const edge = !inside(x - 1, y) || !inside(x + 1, y) || !inside(x, y - 1) || !inside(x, y + 1);
        dot(x, y, edge ? '#5a4a42' : shade(x, y));
      }
    }
  };
  const box = (left, top, right, bottom, r) => (x, y) => {
    if (x < left || x > right || y < top || y > bottom) return false;
    const dx = Math.max(left + r - x, x - right + r, 0);
    const dy = Math.max(top + r - y, y - bottom + r, 0);
    return dx * dx + dy * dy <= r * r + 1;
  };
  // Two tones meet in a checkerboard row, as the games shade a sprite.
  const bands = (stops) => (x, y) => {
    const next = stops.findIndex(([from]) => from > y);
    const [current, following] = next < 0 ? [stops.at(-1)] : [stops[Math.max(next - 1, 0)], stops[next]];
    return following && following[0] - y <= 2 && (x + y) % 2 ? following[1] : current[1];
  };
  const outer = box(10, 0, 37, 60, 13);
  const inner = box(13, 3, 34, 60, 11);
  paint((x, y) => y < 34 && outer(x, y) && !inner(x, y), (x) => (x < 24 ? '#ffe784' : '#d6a542'));
  for (const left of [3, 36]) {
    paint(box(left, 30, left + 8, 48, 4), bands([[0, '#ffe784'], [38, '#efc65a'], [44, '#c69439']]));
  }
  dot(37, 38, '#e76b18', 7, 3);
  dot(37, 41, '#a54210', 7, 1);
  paint(box(7, 26, 40, 54, 6), bands([[0, '#ffe784'], [42, '#f7d663'], [49, '#deb54a']]));
  paint(box(9, 24, 38, 41, 5), bands([[0, '#fff7bd'], [30, '#ffe784'], [36, '#f7d663']]));
  for (let y = -7; y <= 0; y += 1) {
    for (let x = -7; x <= 7; x += 1) {
      const r = Math.hypot(x, y);
      if (r <= 7.3 && r > 3) dot(24 + x, 38 + y, '#ffffff');
    }
  }
  dot(21, 40, '#8c8c9c', 6, 4);
  dot(22, 41, '#ded6de', 4, 2);
});

const arcs = (ring, core) => canvas(88, 80, (dot) => {
  for (let y = 0; y < 80; y += 1) {
    for (let x = 0; x < 88; x += 1) {
      const r = Math.hypot(x - 90, y - 82);
      if (r < 86 && r > 52) dot(x, y, ring);
      if (r < 30) dot(x, y, core);
    }
  }
});

const ARROW = `
  .....kk
  ....koo
  ...kooo
  ..koooo
  .kooook
  koookk.
  kook...
  .kk....`;

const turned = (picture, quarters) => {
  const odd = quarters % 2;
  const [w, h] = odd ? [picture.height, picture.width] : [picture.width, picture.height];
  return canvas(w, h, (_, context) => {
    context.translate(w / 2, h / 2);
    context.rotate((quarters * Math.PI) / 2);
    context.drawImage(picture, -picture.width / 2, -picture.height / 2);
  });
};

const signal = (bars, color) => canvas(11, 9, (dot) => {
  for (let i = 0; i < 4; i += 1) dot(i * 3, 6 - i * 2, i < bars ? color : '#0c4a9c', 2, 3 + i * 2);
});

const marker = (light, base, dark) => sprite(`
  .kwwwwk.
  kwllbbwk
  wlwlbbdg
  wllbbbdg
  wbbbbddg
  wbbbdddg
  kgddddgk
  .kggggk.`, { k: '#636363', w: '#ffffff', l: light, b: base, d: dark, g: '#cecece' });

export const installArt = () => {
  const arrow = sprite(ARROW, { k: '#842100', o: '#ff5200' }, { mirror: true });
  const pictures = {
    ...Object.fromEntries(Object.entries(WINDOWS).map(([name, args]) => [name, window9(...args)])),
    ...Object.fromEntries(Object.entries(ICONS).map(([name, draw]) => [`item-${name}`, draw()])),
    ...Object.fromEntries(BADGES.map((drawing, i) => [`badge-${i}`, badge(drawing)])),
    up: arrow, right: turned(arrow, 1), down: turned(arrow, 2), left: turned(arrow, 3),
    todo: marker('#ffad10', '#ff3910', '#940000'),
    some: marker('#ffffb5', '#ffce21', '#a56b00'),
    done: marker('#c6ff9c', '#42bd31', '#106b10'),
    head: sprite(HEAD, SKIN, { mirror: true }),
    trainer: sprite(TRAINER, SKIN, { mirror: true }),
    bag: bag(),
    arcs: arcs('rgba(56, 104, 168, .26)', 'rgba(104, 160, 216, .3)'),
    'arcs-gold': arcs('rgba(216, 184, 40, .4)', 'rgba(240, 208, 64, .3)'),
    'signal-off': signal(1, '#ff5a42'),
    'signal-wait': signal(2, '#ffde31'),
    'signal-on': signal(4, '#94f75a'),
    cursor: sprite('k.....\nkk....\nkkk...\nkkkk..\nkkkkk.\nkkkk..\nkkk...\nkk....\nk.....', { k: '#636363' }),
    more: sprite('kkkkkkk\n.kkkkk.\n..kkk..\n...k...', { k: '#e70808' }),
    target: sprite(`
      .wwwwww.
      wwwwwww.
      www.....
      ww......
      ww......
      ww......
      ww......
      ........`, { w: '#ffffff' }, { mirror: true, flip: true }),
    slant: canvas(12, 16, (dot) => {
      for (let y = 0; y < 15; y += 1) dot(0, y, '#ffad6b', 11 - Math.floor(y / 1.5), 1);
    }),
    small: sprite('.kkkkk.\nkrrrrrk\nkrrrrrk\nkkkwkkk\nkwwwwwk\nkwwwwwk\n.kkkkk.', RED),
    empty: sprite('.kkkkk.\nk.....k\nk.....k\nkkkkkkk\nk.....k\nk.....k\n.kkkkk.', { k: '#b5ad94' }),
  };
  for (const [name, picture] of Object.entries(pictures)) {
    document.documentElement.style.setProperty(`--${name}`, `url(${picture.toDataURL()})`);
  }
};

// The Kanto map is drawn on the games' 8-pixel grid, 24 tiles wide.
export const TILE = 8;
export const MAP_WIDTH = 24 * TILE;

const blob = (points) => {
  const path = new Path2D();
  const middle = ([ax, ay], [bx, by]) => [(ax + bx) / 2, (ay + by) / 2];
  path.moveTo(...middle(points.at(-1), points[0]));
  for (const [i, point] of points.entries()) path.quadraticCurveTo(...point, ...middle(point, points[(i + 1) % points.length]));
  return path;
};
const oval = (x, y, rx, ry) => {
  const path = new Path2D();
  path.ellipse(x, y, rx, ry, 0, 0, 7);
  return path;
};

// Each height is painted over the one below it: [terrain, the same terrain under a road].
const HEIGHTS = [
  ['#188408', '#e7a500', () => [
    blob([[-30, -30], [138, -30], [137, 2], [130, 10], [128, 20], [143, 22], [147, 30], [163, 31], [170, 40], [164, 50], [163, 70],
      [170, 80], [158, 86], [154, 98], [160, 104], [166, 112], [156, 123], [140, 121], [122, 128], [100, 125], [97, 116], [106, 110],
      [120, 104], [121, 96], [116, 88], [122, 78], [112, 74], [102, 76], [106, 84], [98, 90], [92, 84], [96, 78], [84, 74], [62, 74],
      [54, 80], [50, 92], [56, 104], [50, 116], [34, 118], [30, 106], [36, 96], [20, 90], [0, 104], [-30, 110]]),
    oval(44.5, 132.5, 6, 6.5), oval(91, 132, 4.5, 3), oval(105, 132.5, 4, 3)]],
  ['#39ad08', '#efbd39', () => [
    blob([[-30, -30], [124, -30], [124, 8], [118, 24], [120, 40], [104, 54], [90, 62], [66, 66], [50, 74], [46, 92], [24, 84], [-30, 98]]),
    oval(152, 38, 13, 8), oval(118, 116, 13, 6), oval(138, 96, 9, 8), oval(44.5, 107, 6, 7), oval(44.5, 132, 4, 4)]],
  ['#52ce08', '#f7d652', () => [
    blob([[-30, -30], [116, -30], [114, 6], [104, 28], [86, 46], [64, 54], [44, 70], [34, 80], [8, 78], [-30, 84]]),
    oval(154, 37, 9, 5.5), oval(120, 116, 7, 3.5), oval(139, 95, 5, 5)]],
  ['#73e721', '#efe773', () => [
    blob([[-10, 14], [14, 26], [34, 24], [54, 36], [68, 14], [74, -30], [102, -30], [100, 12], [86, 34], [66, 44], [52, 58], [38, 64],
      [18, 68], [2, 58]]),
    oval(155, 37, 6, 3.5)]],
  ['#adf739', '#f7ef8c', () => [oval(27, 40, 12, 9), oval(78, 34, 9, 5)]],
];

const ROADS = [
  [3, 5, 1, 6], [4, 10, 2, 1], [5, 6, 1, 8], [6, 6, 4, 1], [9, 5, 11, 1], [15, 3, 1, 9], [16, 3, 2, 1], [19, 6, 1, 8], [8, 8, 12, 1],
  [16, 11, 3, 1], [16, 13, 3, 1], [13, 14, 4, 1], [8, 9, 1, 6], [9, 14, 4, 1],
];
const CROSSINGS = [[5, 14, 1, 2], [6, 16, 8, 1], [13, 15, 1, 1]];
const LANDMARKS = [[3, 6], [5, 8], [10, 5], [16, 11], [19, 5], [19, 6], [19, 8], [17, 3], [12, 16]];

const drawSea = (dot, x, y, width, height) => {
  for (let row = 0; row < height; row += 1) dot(x, y + row, row % 2 ? '#a5b5ff' : '#9cd6ff', width);
};

const drawLand = (left) => canvas(left + MAP_WIDTH, 18 * TILE, (dot, context) => {
  const covers = (areas, x, y) => areas.some(([c, r, w, h]) => x >= c * TILE && x < (c + w) * TILE && y >= r * TILE && y < (r + h) * TILE);
  const heights = HEIGHTS.map(([ground, road, shapes]) => ({ ground, road, shapes: shapes() }));
  for (let y = 0; y < 18 * TILE; y += 1) {
    for (let x = -left; x < MAP_WIDTH; x += 1) {
      const terrain = heights.findLast(({ shapes }) => shapes.some((shape) => context.isPointInPath(shape, Math.max(x, 0) + .5, y + .5)));
      const road = covers(ROADS, x, y);
      if (terrain) dot(left + x, y, road ? terrain.road : terrain.ground);
      else if (road) dot(left + x, y, y % 2 ? '#cece94' : '#e7dea5');
      else if (covers(CROSSINGS, x, y)) dot(left + x, y, y % 2 ? '#5294d6' : '#5aade7');
    }
  }
  for (const [column, row] of LANDMARKS) {
    const [x, y] = [left + column * TILE + 1, row * TILE + 1];
    dot(x, y, '#5a6bb5', 6, 6);
    dot(x, y, '#ffffff', 5, 5);
    dot(x + 1, y + 1, '#5a84f7', 4, 4);
    dot(x + 2, y + 2, '#8cceff', 2, 2);
  }
});

const drawCover = (dot, height) => {
  const [middle, reach] = [Math.floor(height / 2), Math.floor(height * .28)];
  for (let y = 0; y < height; y += 1) {
    const end = Math.min(y, height - 1 - y);
    for (let x = 0; x < 16; x += 1) {
      const slope = end + Math.floor((x - 15) / 4);
      if (slope < 0) dot(x, y, '#1073e7');
      else if (slope < 1) dot(x, y, '#393942');
      else if (slope < 4) dot(x, y, '#d6d6de');
      else if (slope < 5 || x === 15) dot(x, y, '#393942');
      else if (x === 14) dot(x, y, '#636363');
      else {
        const seam = Math.abs(y - middle) - reach - Math.min(Math.floor(x / 3), 3);
        const grip = Math.hypot((x - 17) / 7, (y - middle) / (height * .13));
        if (seam > 1) dot(x, y, slope < 7 || x === 13 ? '#ad8c21' : '#e7bd29');
        else if (seam > -1) dot(x, y, '#393942');
        else dot(x, y, grip < 1 ? '#393942' : grip < 1.45 ? '#a54a29' : '#d66329');
      }
    }
  }
};

const ISLES = [[7, 8, 2, 3], [13, 13, 2.5, 2], [8, 20, 2, 2], [22, 9, 2.5, 2], [24, 17, 2, 2.5], [17, 27, 3, 2], [25, 28, 2, 2]];
export const SEVII = { width: 32, height: 36 };

/** Paints the open Town Map into `element`; returns where Kanto and the Sevii inset landed. */
export const paintMap = (element, width, height) => {
  const left = Math.floor((width - MAP_WIDTH) / 2);
  const sevii = { x: width - 24 - SEVII.width - 1, y: height - SEVII.height - 1 };
  const picture = canvas(width, height, (dot, context) => {
    dot(0, 0, '#ffffff', width, height);
    drawSea(dot, 24, 0, width - 48, height);
    context.drawImage(drawLand(left - 24), 24, 0);
    dot(sevii.x, sevii.y, '#393942', SEVII.width, SEVII.height);
    dot(sevii.x + 1, sevii.y + 1, '#ffffff', SEVII.width - 2, SEVII.height - 2);
    drawSea(dot, sevii.x + 2, sevii.y + 2, SEVII.width - 4, SEVII.height - 4);
    const isles = ISLES.map(([x, y, rx, ry]) => [oval(x, y, rx + 1, ry + 1), oval(x, y, rx - .5, ry - .5)]);
    const image = Array.from({ length: SEVII.height }, (_, y) => Array.from({ length: SEVII.width }, (_, x) => {
      if (isles.some(([, top]) => context.isPointInPath(top, x + .5, y + .5))) return '#efbd39';
      return isles.some(([shore]) => context.isPointInPath(shore, x + .5, y + .5)) ? '#188408' : null;
    }));
    for (const [y, row] of image.entries()) {
      for (const [x, color] of row.entries()) if (color) dot(sevii.x + x, sevii.y + y, color);
    }
    const cover = canvas(16, height, (paint) => drawCover(paint, height));
    context.drawImage(cover, 0, 0);
    context.translate(width, 0);
    context.scale(-1, 1);
    context.drawImage(cover, 0, 0);
  });
  Object.assign(element, { width, height });
  element.getContext('2d').drawImage(picture, 0, 0);
  return { left, sevii };
};
