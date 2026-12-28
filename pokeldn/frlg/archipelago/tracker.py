"""Zero-dependency live HTTP tracker modeled directly on Pokemon FireRed's GBA UI/UX.

Four authentic 3:2 GBA screens (keyboard 1-4, L/R, or Start Menu):
  1. TOWN MAP     - Metallic-bezel Kanto & Sevii Region Map + std.png Check Inspector
  2. TRAINER CARD - Ice-blue FireRed Trainer Card + cream stat bars + 8 Kanto Badges
  3. BAG          - Striped turquoise left + yellow backpack + cream list + cobalt description bar
  4. WIRELESS     - FireRed std.png command windows + iconic rounded sky-blue dialogue box log
"""

from collections import OrderedDict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import threading

from pokeldn.frlg.archipelago import catalog
from pokeldn.frlg.archipelago.protocol import GOAL_NAMES

BADGE_NAMES = ("Boulder", "Cascade", "Thunder", "Rainbow", "Soul", "Marsh", "Volcano", "Earth")

_HTML = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Pokemon FireRed · Archipelago</title>
<style>
@import url('https://fonts.googleapis.com/css2?family=DotGothic16&display=swap');
:root{
  /* Exact FireRed JASC-PAL colors from pokefirered */
  --fr-ink:#484848;        /* text_window std dark charcoal */
  --fr-sh:#d5d5cd;         /* top_bar / bag_window text drop shadow */
  --fr-blue:#1073e6;       /* region_map top_bar.pal #15 */
  --fr-blue-dk:#104898;
  --fr-blue-text:#3152cd;  /* top_bar.pal blue */
  --fr-red:#e60808;        /* top_bar.pal red */
  --fr-green:#209c08;      /* top_bar.pal green */
  --fr-win-bd:#586070;     /* std.png outer frame */
  --fr-win-in:#b8c4d0;     /* std.png inner bevel */
  --fr-dlg-bd:#4878a8;     /* menu_message.png outer blue */
  --fr-dlg-in:#98d0e8;     /* menu_message.png sky rim */
  --font:'DotGothic16','Courier New',ui-monospace,monospace;
}
*{box-sizing:border-box;image-rendering:pixelated}
html,body{height:100%;margin:0}
body{
  background:#14161c;
  display:flex;align-items:center;justify-content:center;
  padding:12px;
  font:400 16px/1.35 var(--font);
  color:var(--fr-ink);
  -webkit-font-smoothing:none;
}

/* Authentic 3:2 GBA Screen (960x640 = 4x 240x160) */
.gba{
  width:min(960px, calc(100vw - 24px), calc((100vh - 24px) * 1.5));
  aspect-ratio:3 / 2;
  background:#000;
  border:4px solid #2b2f3a;
  box-shadow:0 20px 56px rgba(0,0,0,.72), 0 0 0 2px #090a0e;
  display:flex;flex-direction:column;
  position:relative;overflow:hidden;
}

/* ==================== FRLG BLUE TOP HELP BAR (top_bar.pal) ==================== */
.fr-topbar{
  height:36px;flex:0 0 36px;
  background:linear-gradient(180deg, #2888f8 0 3px, var(--fr-blue) 3px 32px, var(--fr-blue-dk) 32px 100%);
  padding:0 10px;
  display:flex;align-items:center;justify-content:space-between;gap:8px;
  color:#fff;text-shadow:2px 2px 0 #0c3878;
  user-select:none;
}
.fr-title{font-size:17px;letter-spacing:.5px;white-space:nowrap}
.fr-help{display:flex;align-items:center;gap:6px;flex-wrap:nowrap}
.cap-btn{
  display:inline-flex;align-items:center;gap:5px;
  background:transparent;border:none;padding:2px 6px;cursor:pointer;
  font:400 14px var(--font);color:#fff;text-shadow:2px 2px 0 #0c3878;
  white-space:nowrap;border-radius:3px;
}
.cap-btn:hover{background:rgba(255,255,255,.16)}
.cap-btn.active{background:rgba(255,255,255,.26)}
.cap-btn .cap{
  display:inline-block;padding:0 5px;min-width:20px;text-align:center;
  background:#f8f8f8;color:#303848;text-shadow:none;
  border:2px solid #283858;border-radius:4px;
  font-size:12px;line-height:16px;
  box-shadow:inset 0 -2px 0 #c8d0dc;
}
.cap-btn.active .cap{background:#ffe858;border-color:#583800;color:#302000;box-shadow:inset 0 -2px 0 #d8a818}
.fr-rfu{
  display:inline-flex;align-items:center;gap:5px;
  background:#0c4490;border:2px solid #082c60;border-radius:4px;
  padding:1px 7px;font-size:13px;white-space:nowrap;
}
.rfu-dot{width:8px;height:8px;border-radius:50%;background:#f04030;border:1px solid #200}
.rfu-dot.ok{background:#68f040;box-shadow:0 0 4px #68f040}
.rfu-dot.warn{background:#f8c830}

/* Authentic FireRed std.png Beveled White Window */
.std-win{
  background:#ffffff;
  border:3px solid var(--fr-win-bd);
  border-radius:5px;
  box-shadow:inset 0 0 0 2px var(--fr-win-in), inset 0 0 0 3px #eef2f6, 2px 2px 0 rgba(0,0,0,.18);
  color:var(--fr-ink);
  text-shadow:1px 1px 0 var(--fr-sh);
}

/* Authentic FireRed menu_message.png Rounded Sky-Blue Dialogue Box */
.dlg-win{
  background:#ffffff;
  border:4px solid var(--fr-dlg-bd);
  border-radius:16px;
  box-shadow:inset 0 0 0 4px var(--fr-dlg-in), 0 3px 0 rgba(0,0,0,.22);
  position:relative;
  padding:12px 26px;
  color:var(--fr-ink);
  text-shadow:1px 1px 0 var(--fr-sh);
}
.dlg-win::before,.dlg-win::after{
  content:"";position:absolute;top:16px;bottom:16px;width:6px;
  background:#d0ecfa;border-radius:4px;
}
.dlg-win::before{left:9px}.dlg-win::after{right:9px}

/* FireRed Start Menu Overlay */
.start-menu{
  position:absolute;top:44px;right:12px;width:196px;z-index:40;
  display:none;padding:8px 6px;
}
.start-menu.open{display:block}
.sm-item{
  display:flex;align-items:center;gap:6px;width:100%;
  background:none;border:none;padding:7px 10px;cursor:pointer;
  font:400 17px var(--font);color:var(--fr-ink);text-shadow:1px 1px 0 var(--fr-sh);
  text-align:left;
}
.sm-item:hover,.sm-item.sel{background:#edf4fc}
.sm-arrow{width:14px;display:inline-block;color:var(--fr-ink)}

/* Screen container */
.screen{flex:1;min-height:0;display:none;position:relative}
.screen.active{display:flex}

/* ==================== SCREEN 1: KANTO TOWN MAP ==================== */
.map-screen{
  width:100%;height:100%;
  /* Authentic region_map/background.png warm gray metallic tile grid */
  background-color:#c8ccb8;
  background-image:
    linear-gradient(90deg, rgba(140,144,132,.38) 2px, transparent 2px),
    linear-gradient(0deg, rgba(140,144,132,.38) 2px, transparent 2px);
  background-size:24px 24px;
  display:grid;grid-template-columns:1.42fr 1fr;gap:10px;padding:10px;
}
.map-left{display:flex;flex-direction:column;gap:8px;min-height:0}
.map-bezel{
  flex:1;min-height:0;
  background:#808890;
  border:3px solid #404850;
  box-shadow:inset 0 0 0 3px #e8ece4, inset 0 0 0 6px #707880;
  padding:6px;display:flex;
}
.map-svg{width:100%;height:100%;display:block;background:#5294d5}
.city-hit{cursor:pointer}
.city-hit:hover .city-sq{filter:brightness(1.15)}
.cursor-pulse{animation:cpulse .65s steps(2) infinite}
@keyframes cpulse{0%{transform:scale(1)}50%{transform:scale(1.14)}}
.red-blink{animation:rblink 1s steps(2) infinite}
@keyframes rblink{0%{opacity:1}50%{opacity:.55}}

.map-nameplate{
  padding:6px 12px;
  display:flex;justify-content:space-between;align-items:center;
  font-size:17px;
}
.np-loc{color:var(--fr-blue-text)}
.np-here{font-size:14px;color:var(--fr-green)}

.map-right{display:flex;flex-direction:column;gap:8px;min-height:0}
.chk-header{
  padding:8px 12px;
  display:flex;justify-content:space-between;align-items:center;
}
.chk-header .cname{font-size:18px}
.chk-header .ccnt{font-size:16px;color:var(--fr-blue-text)}
.chk-box{flex:1;min-height:0;overflow-y:auto;padding:6px 8px}
.chk-item{
  display:flex;align-items:center;gap:8px;
  padding:5px 6px;border-bottom:1px dashed #d4d8dc;
  font-size:14px;color:#686c70;
}
.chk-item.done{color:#1d7818}
.chk-item:last-child{border-bottom:none}
.chk-foot{
  padding:6px 12px;font-size:14px;
  display:flex;justify-content:space-between;align-items:center;
}

/* ==================== SCREEN 2: TRAINER CARD (blue.pal) ==================== */
.tc-screen{
  width:100%;height:100%;
  background-color:#4c80b4;
  background-image:repeating-linear-gradient(-45deg, rgba(255,255,255,.08) 0 12px, transparent 12px 24px);
  display:flex;align-items:center;justify-content:center;padding:18px 26px;
}
.tc-card{
  width:100%;height:100%;
  background:linear-gradient(180deg, #e6f6f6 0%, #d5e6f6 58%, #c5d5e6 100%);
  border:4px solid #39739c;
  border-radius:10px;
  box-shadow:inset 0 0 0 4px #6aa4de, inset 0 0 0 7px #f4faff, 4px 5px 0 rgba(0,0,0,.32);
  padding:16px 22px;
  display:flex;flex-direction:column;justify-content:space-between;
}
.tc-head{
  display:flex;justify-content:space-between;align-items:center;
  background:linear-gradient(90deg, #6aa4de 0%, #8bc0eb 65%, #d5e6f6 100%);
  border:2px solid #39739c;border-radius:6px;
  padding:6px 14px;
}
.tc-head h2{margin:0;font-size:21px;font-weight:400;color:#fff;text-shadow:2px 2px 0 #285078;letter-spacing:1px}
.tc-id{
  background:#fff;border:2px solid #587898;border-radius:4px;
  padding:2px 10px;font-size:16px;color:var(--fr-ink);text-shadow:1px 1px 0 var(--fr-sh);
}
.tc-mid{display:grid;grid-template-columns:1.25fr 1fr;gap:14px;align-items:center;margin:8px 0}
.tc-rows{display:flex;flex-direction:column;gap:8px}
.tc-row{
  background:#fff6bd;
  border:2px solid #c8a860;
  border-radius:6px;
  box-shadow:inset 0 -2px 0 #f0d080;
  padding:5px 12px;
  display:flex;justify-content:space-between;align-items:center;
  font-size:16px;text-shadow:1px 1px 0 #e0d4a0;
}
.tc-row .k{color:#686048}
.tc-side{
  background:rgba(255,255,255,.58);
  border:2px solid #88acc8;border-radius:8px;
  padding:12px;display:flex;flex-direction:column;align-items:center;gap:8px;
  text-align:center;
}
.party-balls{display:flex;gap:6px;margin-top:2px}
.tc-badges{
  background:#7c96b0;
  border:3px solid #395878;border-radius:8px;
  box-shadow:inset 0 3px 0 #506c88, inset 0 -2px 0 #a8c0d8;
  padding:8px 12px 10px;
}
.tc-bhead{
  display:flex;justify-content:space-between;
  color:#fff;text-shadow:1px 1px 0 #283c54;font-size:14px;margin-bottom:6px;
}
.tc-bgrid{display:grid;grid-template-columns:repeat(8,1fr);gap:8px}
.bslot{
  background:#587088;border:2px solid #304458;border-radius:5px;
  box-shadow:inset 0 2px 4px rgba(0,0,0,.35);
  padding:6px 2px 4px;display:flex;flex-direction:column;align-items:center;gap:3px;
}
.bslot.on{background:#d8ecfa;border-color:#e8b020;box-shadow:inset 0 0 0 2px #fff8c8}
.bslot svg{width:30px;height:30px;opacity:.22;filter:grayscale(1) brightness(.6)}
.bslot.on svg{opacity:1;filter:drop-shadow(1px 1px 0 rgba(0,0,0,.35))}
.bslot span{font-size:11px;color:#c8d8e8}
.bslot.on span{color:#283848}

/* ==================== SCREEN 3: FIRERED BAG (item_menu/bg.png) ==================== */
.bag-screen{
  width:100%;height:100%;
  display:flex;flex-direction:column;
}
.bag-top{
  flex:1;min-height:0;
  display:grid;grid-template-columns:280px 1fr;
  /* Authentic FireRed horizontal turquoise stripes on left */
  background-color:#44bca8;
  background-image:repeating-linear-gradient(0deg, #58d0bc 0 4px, #3cb4a0 4px 8px);
}
.bag-left{
  padding:16px 14px;
  display:flex;flex-direction:column;align-items:center;justify-content:space-between;
}
.bag-pocket-pill{
  width:100%;background:#889098;
  border:3px solid #485058;border-radius:8px;
  box-shadow:inset 0 2px 0 #b8c0c8, 0 3px 0 rgba(0,0,0,.22);
  padding:5px 10px;
  display:flex;align-items:center;justify-content:space-between;
  color:#fff;text-shadow:2px 2px 0 #384048;font-size:16px;
}
.bag-pocket-pill .arr{color:#ff5840;text-shadow:1px 1px 0 #581008}
.bag-count-pill{
  background:#fffce0;border:3px solid #585858;border-radius:6px;
  padding:4px 12px;font-size:14px;color:var(--fr-ink);text-shadow:1px 1px 0 var(--fr-sh);
}
.bag-right-wrap{
  padding:12px 14px 12px 6px;display:flex;min-height:0;
}
.bag-sheet{
  flex:1;min-height:0;overflow-y:auto;
  /* Authentic FireRed golden-tan framed cream list sheet */
  background:#fffce0;
  border:4px solid #585858;border-radius:8px;
  box-shadow:inset 0 0 0 5px #f0c870, inset 0 0 0 7px #c89840;
  padding:12px 14px;
}
.bag-row{
  display:flex;align-items:center;justify-content:space-between;gap:8px;
  padding:6px 8px;border-bottom:1px dashed #d8cca0;cursor:pointer;
  font-size:16px;color:var(--fr-ink);text-shadow:1px 1px 0 var(--fr-sh);
}
.bag-row:hover,.bag-row.sel{background:#fff0a0}
.bag-cur{display:inline-block;width:14px;color:#383838}
.bag-meta{display:flex;align-items:center;gap:8px;font-size:13px}
.bstat{padding:1px 7px;border-radius:4px;border:2px solid #404850;font-size:12px;text-shadow:none}
.bstat.got{background:#78e068;color:#103810}
.bstat.wait{background:#ffd050;color:#482800}

/* Authentic FireRed Cobalt Blue Bottom Description Bar */
.bag-descbar{
  height:92px;flex:0 0 92px;
  background:linear-gradient(180deg, #1888d8 0 4px, #0070c0 4px 100%);
  border-top:4px solid #004078;
  padding:10px 16px;
  display:flex;align-items:center;gap:14px;
  color:#fff;text-shadow:2px 2px 0 #003868;
}
.bag-icon-box{
  width:62px;height:62px;flex:0 0 62px;
  background:#fff;border:3px solid #405878;border-radius:8px;
  box-shadow:inset 0 0 0 2px #c0dcf4;
  display:flex;align-items:center;justify-content:center;
}
.bag-desc-txt{flex:1;font-size:16px;line-height:1.4}

/* ==================== SCREEN 4: WIRELESS CLUB & DIALOGUE LOG ==================== */
.link-screen{
  width:100%;height:100%;
  background-color:#5894b0;
  background-image:repeating-linear-gradient(0deg, rgba(255,255,255,.08) 0 4px, transparent 4px 8px);
  padding:12px 14px;
  display:flex;flex-direction:column;gap:12px;
}
.link-top{flex:1;min-height:0;display:grid;grid-template-columns:1.35fr 1fr;gap:12px}
.cmd-win{padding:12px 14px;display:flex;flex-direction:column;justify-content:space-between;gap:8px}
.cmd-row{display:flex;align-items:center;gap:8px}
.cmd-row label{width:88px;flex:0 0 88px;font-size:14px;color:var(--fr-blue-text)}
.cmd-row select,.cmd-row input{
  flex:1;font:400 15px var(--font);color:var(--fr-ink);
  background:#f8fafc;border:2px solid var(--fr-win-bd);border-radius:4px;
  padding:5px 8px;outline:none;
}
.cmd-row select:focus,.cmd-row input:focus{background:#fffce0;border-color:var(--fr-blue)}
.fr-btn{
  font:400 14px var(--font);cursor:pointer;
  padding:5px 12px;border-radius:4px;
  border:2px solid #303848;color:#fff;text-shadow:1px 1px 0 rgba(0,0,0,.45);
  box-shadow:inset 0 2px 0 rgba(255,255,255,.35), inset 0 -2px 0 rgba(0,0,0,.22);
  white-space:nowrap;
}
.fr-btn.blue{background:#2878d8}
.fr-btn.green{background:#289838}
.fr-btn.red{background:#d83028}
.fr-btn:hover{filter:brightness(1.08)}

.stat-win{padding:12px 14px;display:flex;flex-direction:column;justify-content:space-between}
.sline{display:flex;justify-content:space-between;padding:4px 0;border-bottom:1px dashed #d0d8e0;font-size:15px}
.sline:last-child{border-bottom:none}

.log-dlg{
  height:146px;flex:0 0 146px;
  overflow-y:auto;
}
.log-entry{font-size:16px;padding:3px 0;display:flex;gap:8px}
.log-entry .tri-cur{color:var(--fr-red)}
.tri-bob{
  position:absolute;right:20px;bottom:10px;color:var(--fr-red);font-size:14px;
  animation:bob .7s steps(2) infinite;
}
@keyframes bob{0%{transform:translateY(0)}50%{transform:translateY(3px)}}
</style></head><body>
<div class="gba">
  <!-- AUTHENTIC FIRERED BLUE TOP HELP BAR -->
  <header class="fr-topbar">
    <div class="fr-title" id="screenTitle">KANTO TOWN MAP</div>
    <nav class="fr-help">
      <button class="cap-btn active" data-tab="map" onclick="setTab('map')"><span class="cap">1</span>MAP</button>
      <button class="cap-btn" data-tab="card" onclick="setTab('card')"><span class="cap">2</span>CARD</button>
      <button class="cap-btn" data-tab="bag" onclick="setTab('bag')"><span class="cap">3</span>BAG</button>
      <button class="cap-btn" data-tab="link" onclick="setTab('link')"><span class="cap">4</span>LINK</button>
      <button class="cap-btn" onclick="toggleStartMenu()"><span class="cap">START</span>MENU</button>
      <span class="fr-rfu"><i class="rfu-dot" id="rfuDot"></i><span id="rfuLabel">--</span></span>
    </nav>
  </header>

  <!-- AUTHENTIC FIRERED START MENU POPUP -->
  <div class="std-win start-menu" id="startMenu">
    <button class="sm-item" onclick="setTab('map');toggleStartMenu(false)"><span class="sm-arrow">▶</span>TOWN MAP</button>
    <button class="sm-item" onclick="setTab('card');toggleStartMenu(false)"><span class="sm-arrow"> </span>TRAINER CARD</button>
    <button class="sm-item" onclick="setTab('bag');toggleStartMenu(false)"><span class="sm-arrow"> </span>BAG</button>
    <button class="sm-item" onclick="setTab('link');toggleStartMenu(false)"><span class="sm-arrow"> </span>WIRELESS</button>
    <button class="sm-item" onclick="toggleStartMenu(false)"><span class="sm-arrow"> </span>EXIT</button>
  </div>

  <!-- 1. KANTO TOWN MAP -->
  <main class="screen active" id="scr-map">
    <div class="map-screen">
      <div class="map-left">
        <div class="map-bezel">
          <svg class="map-svg" viewBox="0 0 320 220" id="kantoSvg">
            <!-- FireRed Ocean horizontal wave stripes -->
            <g fill="#5aace6" opacity=".45">
              <rect x="0" y="16" width="320" height="8"/><rect x="0" y="48" width="320" height="8"/>
              <rect x="0" y="80" width="320" height="8"/><rect x="0" y="112" width="320" height="8"/>
              <rect x="0" y="144" width="320" height="8"/><rect x="0" y="176" width="320" height="8"/>
              <rect x="0" y="208" width="320" height="8"/>
            </g>
            <!-- Shallow-water light-blue coastal halo (#9cd5ff from region_map.pal) -->
            <path d="M26,22 H92 V14 H232 V26 H268 V142 H250 V162 H208 V178 H148 V162 H130 V148 H106 V162 H66 V142 H26 Z"
                  fill="#9cd5ff"/>
            <rect x="66" y="172" width="36" height="28" fill="#9cd5ff"/>
            <rect x="122" y="178" width="24" height="18" fill="#9cd5ff"/>
            <!-- Kanto Landmass (#52cd08 grass + #188308 coast border from region_map.pal) -->
            <path d="M32,28 H96 V20 H226 V32 H262 V136 H244 V156 H202 V172 H154 V156 H136 V142 H100 V156 H72 V136 H32 Z"
                  fill="#52cd08" stroke="#188308" stroke-width="2.5"/>
            <!-- Highland / Forest shading (#39ac08 & #73e620) -->
            <path d="M36,32 H66 V72 H36 Z M116,26 H166 V48 H116 Z M214,38 H254 V70 H214 Z" fill="#39ac08"/>
            <path d="M98,64 H186 V128 H98 Z" fill="#73e620" opacity=".45"/>
            <!-- Seafoam & Cinnabar Islands -->
            <rect x="126" y="182" width="16" height="10" fill="#52cd08" stroke="#188308" stroke-width="2"/>
            <rect x="70" y="176" width="28" height="20" fill="#52cd08" stroke="#188308" stroke-width="2.5"/>
            <!-- Sevii Islands inset -->
            <rect x="242" y="166" width="66" height="44" fill="#5294d5" stroke="#188308" stroke-width="2.5"/>
            <rect x="245" y="169" width="60" height="38" fill="none" stroke="#9cd5ff" stroke-width="2"/>
            <rect x="252" y="176" width="13" height="10" fill="#52cd08" stroke="#188308" stroke-width="1.5"/>
            <rect x="269" y="182" width="12" height="9" fill="#52cd08" stroke="#188308" stroke-width="1.5"/>
            <rect x="285" y="190" width="13" height="10" fill="#52cd08" stroke="#188308" stroke-width="1.5"/>
            <!-- Sea Routes (#9cd5ff) -->
            <path d="M84,146 V186 H148 V168" stroke="#9cd5ff" stroke-width="6" fill="none"/>
            <!-- Land Routes (#e6a400 border + #f6d552 path from region_map.pal) -->
            <g stroke="#b88410" stroke-width="8" stroke-linecap="square" fill="none">
              <path d="M84,146 V54 H196 V132 H148 V166"/>
              <path d="M50,48 V106 H84"/>
              <path d="M136,94 H238 V142 H170"/>
              <path d="M196,54 H238 V94"/>
              <path d="M196,94 H170 V132"/>
            </g>
            <g stroke="#f6d552" stroke-width="5" stroke-linecap="square" fill="none">
              <path d="M84,146 V54 H196 V132 H148 V166"/>
              <path d="M50,48 V106 H84"/>
              <path d="M136,94 H238 V142 H170"/>
              <path d="M196,54 H238 V94"/>
              <path d="M196,94 H170 V132"/>
            </g>
            <!-- City blocks, animated cursor, and Red head icon -->
            <g id="mapNodes"></g>
          </svg>
        </div>
        <div class="std-win map-nameplate">
          <span class="np-loc" id="mapHover">Cerulean City</span>
          <span class="np-here" id="curMapFoot">Player: Viridian City</span>
        </div>
      </div>

      <aside class="map-right">
        <div class="std-win chk-header">
          <span class="cname" id="selCityName">Cerulean City</span>
          <span class="ccnt" id="selCityCount">0 / 0</span>
        </div>
        <div class="std-win chk-box" id="selCityChecks"></div>
        <div class="std-win chk-foot">
          <span id="totalProgress">Checks: 0 / 120</span>
          <span id="goalFoot">Goal: Champion</span>
        </div>
      </aside>
    </div>
  </main>

  <!-- 2. AUTHENTIC ICE-BLUE TRAINER CARD -->
  <main class="screen" id="scr-card">
    <div class="tc-screen">
      <div class="tc-card">
        <div class="tc-head">
          <h2>TRAINER CARD</h2>
          <div class="tc-id" id="tcSeed">IDNo. 00000000</div>
        </div>
        <div class="tc-mid">
          <div class="tc-rows" id="tcStats"></div>
          <div class="tc-side">
            <!-- Pixel Trainer Silhouette / Red Emblem -->
            <svg width="72" height="72" viewBox="0 0 16 16" aria-hidden="true">
              <rect x="4" y="1" width="8" height="4" fill="#e63020" stroke="#282828" stroke-width="1"/>
              <rect x="5" y="3" width="6" height="2" fill="#fff"/>
              <rect x="4" y="5" width="8" height="4" fill="#f8c898" stroke="#282828" stroke-width="1"/>
              <rect x="6" y="6" width="1" height="2" fill="#202020"/><rect x="9" y="6" width="1" height="2" fill="#202020"/>
              <rect x="3" y="9" width="10" height="6" fill="#e63020" stroke="#282828" stroke-width="1"/>
              <rect x="6" y="9" width="4" height="6" fill="#fff"/>
            </svg>
            <div style="font-size:15px" id="tcGoal">Goal: Champion</div>
            <div class="party-balls" id="tcPartyBalls"></div>
          </div>
        </div>
        <div class="tc-badges">
          <div class="tc-bhead"><span>KANTO BADGES</span><span id="tcBadgeCnt">0 / 8</span></div>
          <div class="tc-bgrid" id="tcBadges"></div>
        </div>
      </div>
    </div>
  </main>

  <!-- 3. AUTHENTIC FIRERED BAG -->
  <main class="screen" id="scr-bag">
    <div class="bag-screen">
      <div class="bag-top">
        <div class="bag-left">
          <div class="bag-pocket-pill">
            <span class="arr">◀</span><span>ARCHIPELAGO</span><span class="arr">▶</span>
          </div>
          <!-- Authentic Yellow/Tan FireRed Male Backpack (bag_male.png colors) -->
          <svg width="118" height="118" viewBox="0 0 32 32" aria-hidden="true">
            <!-- Straps -->
            <rect x="6" y="3" width="5" height="9" fill="#f8e888" stroke="#383840" stroke-width="1.5"/>
            <rect x="21" y="3" width="5" height="9" fill="#f8e888" stroke="#383840" stroke-width="1.5"/>
            <!-- Main yellow body -->
            <rect x="7" y="9" width="18" height="17" fill="#f8e888" stroke="#383840" stroke-width="1.5"/>
            <rect x="7" y="20" width="18" height="6" fill="#d8b454"/>
            <!-- Top flap -->
            <rect x="8" y="6" width="16" height="7" fill="#fff4a8" stroke="#383840" stroke-width="1.5"/>
            <!-- Grey buckle + grey base -->
            <rect x="13" y="10" width="6" height="4" fill="#80848c" stroke="#383840" stroke-width="1.2"/>
            <rect x="7" y="24" width="18" height="4" fill="#70747c" stroke="#383840" stroke-width="1.5"/>
            <!-- Side pockets (right one has FireRed's signature orange stripe!) -->
            <rect x="4" y="15" width="4" height="9" fill="#f8e888" stroke="#383840" stroke-width="1.5"/>
            <rect x="24" y="15" width="4" height="9" fill="#f8e888" stroke="#383840" stroke-width="1.5"/>
            <rect x="24.5" y="18" width="3" height="2.5" fill="#d85820"/>
          </svg>
          <div class="bag-count-pill" id="bagSummary">0 / 0 Delivered</div>
        </div>
        <div class="bag-right-wrap">
          <div class="bag-sheet" id="bagList"></div>
        </div>
      </div>
      <div class="bag-descbar">
        <div class="bag-icon-box">
          <svg width="36" height="36" viewBox="0 0 16 16" aria-hidden="true">
            <circle cx="8" cy="8" r="6.5" fill="#fff" stroke="#303840" stroke-width="1.5"/>
            <path d="M1.5 8a6.5 6.5 0 0 1 13 0z" fill="#e63020"/>
            <rect x="1.5" y="7.2" width="13" height="1.6" fill="#303840"/>
            <circle cx="8" cy="8" r="2.2" fill="#fff" stroke="#303840" stroke-width="1.2"/>
          </svg>
        </div>
        <div class="bag-desc-txt" id="bagDescText">Select an item in your Archipelago Bag to inspect its delivery status.</div>
      </div>
    </div>
  </main>

  <!-- 4. WIRELESS CLUB & AUTHENTIC DIALOGUE BOX LOG -->
  <main class="screen" id="scr-link">
    <div class="link-screen">
      <div class="link-top">
        <div class="std-win cmd-win">
          <div class="cmd-row">
            <label>Give Item</label>
            <select id="itemSel"></select>
            <button class="fr-btn green" onclick="sendGive()">Give</button>
          </div>
          <div class="cmd-row">
            <label>Toast</label>
            <input id="toastIn" maxlength="29" placeholder="In-game popup (29 chars)...">
            <button class="fr-btn blue" onclick="sendToast()">Show</button>
          </div>
          <div class="cmd-row">
            <label>AP Chat</label>
            <input id="sayIn" placeholder="!hint HM03 Surf">
            <button class="fr-btn blue" onclick="sendSay()">Send</button>
          </div>
          <div class="cmd-row">
            <label>DeathLink</label>
            <span style="flex:1;font-size:14px;color:#687078">Test incoming wipe on console</span>
            <button class="fr-btn red" onclick="sendDeath()">Trigger</button>
          </div>
        </div>

        <div class="std-win stat-win" id="linkStats"></div>
      </div>

      <!-- Authentic FireRed Rounded Sky-Blue Dialogue Box (matches menu_message.png!) -->
      <div class="dlg-win log-dlg" id="logBox">
        <span class="tri-bob">▼</span>
      </div>
    </div>
  </main>
</div>

<script>
const CITIES = [
  {id:"Pallet Town",     x:84,  y:146, keys:["Pallet Town","Route 1","Oak"]},
  {id:"Viridian City",   x:84,  y:106, keys:["Viridian","Route 2","Route 22","Pokedex - 80"]},
  {id:"Pewter City",     x:84,  y:54,  keys:["Pewter","Mt. Moon","Museum"]},
  {id:"Cerulean City",   x:196, y:54,  keys:["Cerulean","Sea Cottage","Power Plant","Kanto Item Check #9","Kanto Item Check #10","Kanto Item Check #11","Kanto Item Check #12","Pokedex - 20"]},
  {id:"Vermilion City",  x:196, y:132, keys:["Vermilion","S.S. Anne","Diglett","Snorlax","Route 11","Route 12","Fishing Guru","Pokedex - 40"]},
  {id:"Celadon City",    x:136, y:94,  keys:["Celadon","Rocket Hideout","Game Corner","Dept. Store","Eevee","Pokedex - 30"]},
  {id:"Saffron City",    x:196, y:94,  keys:["Saffron","Silph","Fighting Dojo","Pokemon Tower","Lavender","Mr. Fuji","Pokedex - 50"]},
  {id:"Fuchsia City",    x:148, y:166, keys:["Fuchsia","Safari Zone","Warden","Pokedex - 60"]},
  {id:"Cinnabar Island", x:84,  y:186, keys:["Cinnabar","Pokemon Mansion","Seafoam","Articuno","Pokedex - 70"]},
  {id:"Indigo Plateau",  x:50,  y:48,  keys:["Indigo","Elite Four","Champion","Victory Road","Mewtwo","Cerulean Cave"]},
  {id:"Sevii Islands",   x:274, y:188, keys:["One Island","Two Island","Three Island","Four Island","Five Island","Six Island","Seven Island","Sevii","Mt. Ember","Moltres","Berry Forest","Icefall","Lostelle","Lorelei","Ruby","Sapphire","Dotted Hole","Rocket Warehouse"]}
];

const BADGE_SVGS = [
  '<polygon points="8,1 14,5 14,11 8,15 2,11 2,5" fill="#b8b0a0" stroke="#282828" stroke-width="1.2"/><polygon points="8,3 12,6 12,10 8,13 4,10 4,6" fill="#e0d8c8"/>',
  '<path d="M8,1 C12,6 14,9 14,11 A6,6 0 1,1 2,11 C2,9 4,6 8,1 Z" fill="#48a8f0" stroke="#282828" stroke-width="1.2"/><circle cx="7" cy="11" r="2" fill="#c0ecff"/>',
  '<polygon points="8,1 10,5 15,6 11,9 12,14 8,11 4,14 5,9 1,6 6,5" fill="#f8d830" stroke="#282828" stroke-width="1.2"/><circle cx="8" cy="8" r="2.2" fill="#ff9820"/>',
  '<circle cx="8" cy="8" r="6" fill="#48b848" stroke="#282828" stroke-width="1.2"/><circle cx="8" cy="4" r="2.1" fill="#f85050"/><circle cx="11.5" cy="6.5" r="2.1" fill="#f8c830"/><circle cx="10.5" cy="11" r="2.1" fill="#58a8f8"/><circle cx="5.5" cy="11" r="2.1" fill="#c060e8"/><circle cx="4.5" cy="6.5" r="2.1" fill="#f89030"/><circle cx="8" cy="8" r="2" fill="#fff098"/>',
  '<path d="M8,14 L2,8 A3.5,3.5 0 0,1 8,4.5 A3.5,3.5 0 0,1 14,8 Z" fill="#e85898" stroke="#282828" stroke-width="1.2"/>',
  '<circle cx="8" cy="8" r="6.2" fill="#f8d840" stroke="#282828" stroke-width="1.2"/><circle cx="8" cy="8" r="3.4" fill="#d09820" stroke="#282828" stroke-width="1"/>',
  '<path d="M8,1 C11,4 14,7 13,11 C12,14 4,14 3,11 C2,7 5,4 8,1 Z" fill="#f04828" stroke="#282828" stroke-width="1.2"/><path d="M8,6 C9.5,8 10.5,10 8,12 C5.5,10 6.5,8 8,6 Z" fill="#ffe040"/>',
  '<path d="M8,1 L12,6 L10,6 L13,11 L9.5,11 L9.5,15 L6.5,15 L6.5,11 L3,11 L6,6 L4,6 Z" fill="#48a840" stroke="#282828" stroke-width="1.2"/>'
];

const TITLES = {map:'KANTO TOWN MAP', card:'TRAINER CARD', bag:'ARCHIPELAGO BAG', link:'WIRELESS CLUB'};
let state = null, currentTab = 'map', selCity = 'Cerulean City', selBagIdx = 0;

function esc(s){return String(s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));}

function setTab(t){
  currentTab = t;
  document.getElementById('screenTitle').textContent = TITLES[t] || 'FIRERED';
  document.querySelectorAll('.cap-btn[data-tab]').forEach(b=>b.classList.toggle('active', b.dataset.tab===t));
  document.querySelectorAll('.screen').forEach(s=>s.classList.remove('active'));
  document.getElementById('scr-'+t).classList.add('active');
}

function toggleStartMenu(force){
  const m = document.getElementById('startMenu');
  if(typeof force === 'boolean') m.classList.toggle('open', force);
  else m.classList.toggle('open');
}

document.addEventListener('keydown', e=>{
  if(e.target.tagName==='INPUT' || e.target.tagName==='SELECT') return;
  if(e.key==='1') setTab('map');
  else if(e.key==='2') setTab('card');
  else if(e.key==='3') setTab('bag');
  else if(e.key==='4') setTab('link');
  else if(e.key==='Escape') toggleStartMenu();
});

function cityForLoc(loc){
  const n = loc.name || '';
  for(const c of CITIES){ if(c.keys.some(k=>n.includes(k))) return c.id; }
  return 'Pallet Town';
}
function playerCityId(mapName){
  const m = (mapName || '').toLowerCase();
  for(const c of CITIES){
    if(m.includes(c.id.toLowerCase().split(' ')[0])) return c.id;
  }
  return null;
}

function renderMap(d){
  const groups = {};
  CITIES.forEach(c=>groups[c.id]=[]);
  for(const loc of d.locations){ groups[cityForLoc(loc)].push(loc); }
  const curId = playerCityId(d.map_name);

  let svg = '';
  for(const c of CITIES){
    const list = groups[c.id] || [];
    const done = list.filter(x=>x.checked).length;
    const tot = list.length;
    const fill = tot===0 ? '#9098a0' : done===tot ? '#52cd08' : done>0 ? '#ffac10' : '#ff3910';
    const isSel = c.id === selCity;
    svg += `<g class="city-hit" onclick="selectCity('${c.id}')">
      <rect class="city-sq" x="${c.x-7}" y="${c.y-7}" width="14" height="14" fill="${fill}" stroke="#282828" stroke-width="2"/>
      <rect x="${c.x-5}" y="${c.y-5}" width="10" height="2" fill="rgba(255,255,255,.45)"/>
      ${isSel ? `<g class="cursor-pulse" style="transform-origin:${c.x}px ${c.y}px">
        <path d="M${c.x-11},${c.y-6} V${c.y-11} H${c.x-6} M${c.x+6},${c.y-11} H${c.x+11} V${c.y-6} M${c.x-11},${c.y+6} V${c.y+11} H${c.x-6} M${c.x+6},${c.y+11} H${c.x+11} V${c.y+6}"
              fill="none" stroke="#ffffff" stroke-width="2.5" stroke-linecap="square"/>
      </g>` : ''}
      ${curId===c.id ? `<g class="red-blink" transform="translate(${c.x+3},${c.y-14})">
        <rect x="0" y="0" width="12" height="5" fill="#e63020" stroke="#202020" stroke-width="1.2"/>
        <rect x="2" y="2" width="8" height="2.5" fill="#ffffff"/>
        <rect x="1" y="5" width="10" height="5" fill="#f8c898" stroke="#202020" stroke-width="1.2"/>
        <rect x="3" y="6.5" width="1.5" height="2" fill="#202020"/>
        <rect x="7.5" y="6.5" width="1.5" height="2" fill="#202020"/>
      </g>` : ''}
    </g>`;
  }
  document.getElementById('mapNodes').innerHTML = svg;

  const list = groups[selCity] || [];
  const done = list.filter(x=>x.checked).length;
  document.getElementById('selCityName').textContent = selCity;
  document.getElementById('selCityCount').textContent = `${done} / ${list.length}`;
  document.getElementById('mapHover').textContent = `${selCity} (${done}/${list.length})`;
  document.getElementById('curMapFoot').textContent = `Player: ${d.map_name || '--'}`;
  document.getElementById('totalProgress').textContent = `Checks: ${d.checks_done} / ${d.checks_total}`;
  document.getElementById('goalFoot').textContent = `Goal: ${d.goal}`;

  document.getElementById('selCityChecks').innerHTML = list.map(loc=>{
    const ball = loc.checked
      ? '<svg width="14" height="14" viewBox="0 0 16 16" style="flex:0 0 14px"><circle cx="8" cy="8" r="6.5" fill="#fff" stroke="#303840" stroke-width="1.5"/><path d="M1.5 8a6.5 6.5 0 0 1 13 0z" fill="#e63020"/><rect x="1.5" y="7.2" width="13" height="1.6" fill="#303840"/><circle cx="8" cy="8" r="2" fill="#fff" stroke="#303840" stroke-width="1"/></svg>'
      : '<svg width="14" height="14" viewBox="0 0 16 16" style="flex:0 0 14px"><circle cx="8" cy="8" r="6" fill="none" stroke="#a0a8b0" stroke-width="1.5"/><line x1="2" y1="8" x2="14" y2="8" stroke="#a0a8b0" stroke-width="1.5"/></svg>';
    return `<div class="chk-item ${loc.checked?'done':''}">${ball}<span>${esc(loc.name)}</span></div>`;
  }).join('') || '<div class="chk-item">No checks in this area.</div>';
}

function selectCity(id){ selCity = id; if(state) renderMap(state); }

function renderCard(d){
  document.getElementById('tcSeed').textContent = `IDNo. ${d.seed_hash}`;
  document.getElementById('tcGoal').textContent = `Goal: ${d.goal}`;
  document.getElementById('tcStats').innerHTML = [
    ['NAME', 'RED'],
    ['MONEY', `¥${Number(d.money).toLocaleString()}`],
    ['POKéDEX', `${d.dex_caught} / 151`],
    ['CHECKS', `${d.checks_done} / ${d.checks_total}`],
    ['LOCATION', d.map_name || '--'],
  ].map(([k,v])=>`<div class="tc-row"><span class="k">${k}</span><span>${esc(v)}</span></div>`).join('');

  let balls = '';
  for(let i=0;i<6;i++){
    const on = i < d.party_count;
    balls += `<svg width="18" height="18" viewBox="0 0 16 16"><circle cx="8" cy="8" r="6.5" fill="${on?'#fff':'#c0ccd8'}" stroke="#384858" stroke-width="1.4"/>${on?'<path d="M1.5 8a6.5 6.5 0 0 1 13 0z" fill="#e63020"/>':''}<line x1="1.5" y1="8" x2="14.5" y2="8" stroke="#384858" stroke-width="1.4"/><circle cx="8" cy="8" r="2" fill="#fff" stroke="#384858" stroke-width="1"/></svg>`;
  }
  document.getElementById('tcPartyBalls').innerHTML = balls;

  document.getElementById('tcBadgeCnt').textContent = `${d.badges.length} / 8`;
  document.getElementById('tcBadges').innerHTML = d.all_badges.map((b,i)=>{
    const on = (d.badges_mask & (1<<i)) !== 0;
    return `<div class="bslot ${on?'on':''}"><svg viewBox="0 0 16 16">${BADGE_SVGS[i]}</svg><span>${b}</span></div>`;
  }).join('');
}

function renderBag(d){
  const items = d.received_items.slice().reverse();
  document.getElementById('bagSummary').textContent = `${d.items_delivered} / ${d.items_total} Delivered`;
  if(selBagIdx >= items.length) selBagIdx = 0;
  document.getElementById('bagList').innerHTML = items.map((it,idx)=>`
    <div class="bag-row ${idx===selBagIdx?'sel':''}" onclick="selectBag(${idx})">
      <span><span class="bag-cur">${idx===selBagIdx?'▶':''}</span>${esc(it.name)}</span>
      <span class="bag-meta"><span>${esc(it.sender)}</span><span class="bstat ${it.delivered?'got':'wait'}">${it.delivered?'GOT':'WAIT'}</span></span>
    </div>`).join('') || '<div class="bag-row">No items received from Archipelago yet.</div>';
  const cur = items[selBagIdx];
  document.getElementById('bagDescText').textContent = cur
    ? `${cur.name} — sent by ${cur.sender}. ${cur.delivered ? 'Delivered directly to your FireRed Bag!' : 'Queued for delivery over RFU wireless link.'}`
    : 'Items sent by other Archipelago players appear in this pocket.';
}
function selectBag(i){ selBagIdx = i; if(state) renderBag(state); }

function renderLink(d){
  document.getElementById('linkStats').innerHTML = [
    ['RFU Link', d.rfu_state],
    ['AP Server', d.ap_connected ? 'Connected' : 'Offline'],
    ['Seed ID', d.seed_hash],
    ['Goal', d.goal],
    ['Delivered', `${d.items_delivered} / ${d.items_total}`],
  ].map(([k,v])=>`<div class="sline"><span style="color:#3152cd">${k}</span><span>${esc(v)}</span></div>`).join('');

  const lines = d.log.slice(-8).reverse().map(l=>`<div class="log-entry"><span class="tri-cur">▶</span><span>${esc(l)}</span></div>`).join('');
  document.getElementById('logBox').innerHTML = (lines || '<div class="log-entry">Waiting for Wireless Club activity...</div>') + '<span class="tri-bob">▼</span>';
}

async function refresh(){
  try{
    const r = await fetch('/api/state');
    const d = await r.json();
    state = d;
    const dot = document.getElementById('rfuDot');
    const ok = d.rfu_state === 'UNI';
    dot.className = 'rfu-dot ' + (ok ? 'ok' : (d.rfu_state==='IDLE'?'':'warn'));
    document.getElementById('rfuLabel').textContent = `${d.rfu_state} · ${d.ap_connected?'AP':'OFF'}`;

    const sel = document.getElementById('itemSel');
    if(!sel.options.length){
      d.catalog_items.forEach(n=>{const o=document.createElement('option');o.value=n;o.textContent=n;sel.appendChild(o);});
    }
    renderMap(d); renderCard(d); renderBag(d); renderLink(d);
  }catch(e){}
}

async function postCmd(cmd){
  await fetch('/api/command',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({cmd})});
  refresh();
}
function sendGive(){ const v=document.getElementById('itemSel').value; if(v) postCmd('give '+v); }
function sendToast(){ const el=document.getElementById('toastIn'); if(el.value.trim()){ postCmd('toast '+el.value.trim()); el.value=''; } }
function sendSay(){ const el=document.getElementById('sayIn'); if(el.value.trim()){ postCmd('say '+el.value.trim()); el.value=''; } }
function sendDeath(){ postCmd('death'); }

refresh();
setInterval(refresh, 1200);
</script></body></html>
"""


def build_state_snapshot(bridge) -> dict:
    """Serialize live bridge + engine + telemetry state for the web tracker."""
    eng = bridge.engine
    rfu_state = bridge.session.rfu.state if bridge.session else "IDLE"
    recv_idx = eng.console_recv_idx or 0
    goal_id = getattr(eng, "goal_id", getattr(eng, "goal", 0))
    badges = [name for i, name in enumerate(BADGE_NAMES) if eng.badges_mask & (1 << i)]
    badge_flags = [{"name": name, "earned": bool(eng.badges_mask & (1 << i))} for i, name in enumerate(BADGE_NAMES)]
    locations = [
        {
            "bit": loc.bit,
            "ap_id": loc.ap_id,
            "name": loc.name,
            "checked": loc.bit in eng.checked_bits,
        }
        for loc in catalog.LOCATIONS
    ]
    received_items = []
    for qi in eng.received_items:
        lbl = qi.label or f"Item #{qi.wire_id}"
        name, sender = lbl, "Archipelago"
        if lbl.endswith(")") and " (" in lbl:
            name, rest = lbl.rsplit(" (", 1)
            sender = rest[:-1]
        received_items.append({
            "index": qi.index,
            "name": name,
            "sender": sender,
            "label": lbl,
            "delivered": qi.index < recv_idx,
        })
    regions = [{"name": "Kanto"}, {"name": "Sevii Islands"}]
    events = list(getattr(bridge, "event_log", [])[-50:])
    return {
        "rfu_state": rfu_state,
        "ap_connected": eng.ap_connected,
        "hello_seen": eng.hello_seen,
        "goal": GOAL_NAMES.get(goal_id, f"goal#{goal_id}"),
        "goal_reached": bool(getattr(eng, "goal_reported", False)),
        "seed_hash": f"0x{eng.seed_hash:08X}",
        "map_section": eng.map_section,
        "map_name": eng.map_name,
        "party_count": eng.party_count,
        "badges_mask": eng.badges_mask,
        "badges": badges,
        "all_badges": list(BADGE_NAMES),
        "dex_caught": eng.dex_caught,
        "money": eng.money,
        "checks_done": len(eng.checked_bits),
        "checks_total": len(catalog.LOCATIONS),
        "total_locations": len(catalog.LOCATIONS),
        "items_delivered": recv_idx,
        "items_total": len(eng.received_items),
        "locations": locations,
        "received_items": received_items,
        "items": received_items,
        "regions": regions,
        "telemetry": {
            "map_section": eng.map_section,
            "map_name": eng.map_name,
            "party_count": eng.party_count,
            "badges": badge_flags,
            "dex_caught": eng.dex_caught,
            "money": eng.money,
        },
        "catalog_items": list(OrderedDict.fromkeys(it.name for it in catalog.ITEMS)),
        "log": events,
        "events": events,
    }


class TrackerServer:
    """Background HTTP server hosting the live Archipelago tracker dashboard."""

    def __init__(self, bridge, host: str = "127.0.0.1", port: int = 8765):
        self.bridge = bridge
        self.host = host
        self.port = port
        self._httpd: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    def start(self) -> str:
        bridge = self.bridge

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, fmt, *args):
                return

            def _send(self, code: int, body: bytes, ctype: str):
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                if self.path in ("/", "/index.html"):
                    self._send(200, _HTML.encode("utf-8"), "text/html; charset=utf-8")
                elif self.path == "/api/state":
                    data = json.dumps(build_state_snapshot(bridge)).encode("utf-8")
                    self._send(200, data, "application/json")
                else:
                    self._send(404, b"not found", "text/plain")

            def do_POST(self):
                if self.path != "/api/command":
                    self._send(404, b"not found", "text/plain")
                    return
                length = int(self.headers.get("Content-Length", "0") or "0")
                raw = self.rfile.read(min(length, 4096))
                try:
                    payload = json.loads(raw.decode("utf-8"))
                    cmd = str(payload.get("cmd", "")).strip()
                    result = bridge.handle_command(cmd)
                    self._send(200, json.dumps({"ok": True, "result": result}).encode("utf-8"),
                               "application/json")
                except Exception as exc:
                    self._send(400, json.dumps({"ok": False, "error": str(exc)}).encode("utf-8"),
                               "application/json")

        self._httpd = ThreadingHTTPServer((self.host, self.port), Handler)
        self.port = self._httpd.server_address[1]
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)
        self._thread.start()
        return self.url

    @property
    def url(self) -> str:
        return f"http://{self.host}:{self.port}"

    def stop(self):
        if self._httpd:
            self._httpd.shutdown()
            self._httpd.server_close()
            self._httpd = None
