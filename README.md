# Web of Worlds

X3D 4.0 demos for the web: a calm studio, a full WebGPU arena, and a live transport lab.

| Page | What it is |
|---|---|
| [`index.html`](index.html) | **Studio v11 · Calm.** The X3D document is the single source of truth; edits replicate over a WebRTC DataChannel and BroadcastChannel. The rim colours come from a tiny MLP that runs on WebNN if the browser has it, else on a WebGPU compute shader, else on the CPU, checked against the CPU result. Press **C** to split the screen with the Comms lab. |
| [`studio-v10-cleaned.html`](studio-v10-cleaned.html) | **Arena · WebGPU (v11.0 · show).** three.js r171 WebGPU arena: crisp planar reflections, GTAO, bloom, Rapier physics, a director camera with arena-wide establishing and crowd shots, a jumbotron that cuts to a live FAN CAM, a show rig (eight flame cannons, a 16-beam laser rig and 180 drones that fly a halo, a sphere, the letters X3D and a double helix), a synthesized 124 bpm track with a harmonic pad and lead melody, and a deliberately unhinged PA announcer. |
| [`comms.html`](comms.html) | **Comms lab.** Bidirectional WebRTC (two real peers in the page, reliable and unreliable channels) and WebTransport (datagrams, streams, server push, cross-tab relay), every message drawn and timed. |

## Arena keys

**SHOW** button or `Shift+4` full show · `Shift+1` flames · `Shift+2` lasers · `Shift+3` drones · `Z` crowd: HAnim → classic → off · `1`–`9`, `0` camera shots · `C` director on/off · `J` wave · `E` confetti · `X` explode · `U` music · `A` announcer · `H` UI / clean feed · `?` all keys

The crowd is 2,655 **HAnim LOA-1 humanoids** (humanoid_root, vl5, skullbase, shoulders, elbows) with six rigid segments each, GPU-instanced in 6 draw calls, with joints animated per fan in TSL. They are rigid segments, not skinned meshes.

URL switches for A/B: `?crowd=classic|off` `?refl=0` `?reflblur=1` `?ao=0` `?dpr=2` `?shadow=4096` `?under=0` `?dir=0`

## What works where

| Feature | Local (`localhost`) | GitHub Pages |
|---|---|---|
| WebGPU arena, WebGL2 studio | yes | yes |
| WebRTC (two peers in one page) | yes | yes: no server needed |
| WebTransport | yes, with the local relay below | **no server on Pages.** Pages is static hosting and cannot run HTTP/3/QUIC. Run the relay on your own machine (the browser may ask for local-network access) or point the box at your own endpoint. |
| WebNN | only if the browser exposes `navigator.ml` | same |

**WebNN status (Dec 2026):** flag-only in Chrome and Edge stable (`chrome://flags/#web-machine-learning-neural-network`); both origin trials have closed; no support in Safari or Firefox. Both `localhost` and `*.github.io` are secure contexts, so hosting is not the blocker. Without WebNN the demo falls back to WebGPU compute, then CPU. Source: [webmachinelearning/webnn#964](https://github.com/webmachinelearning/webnn/issues/964).

## Run locally

```bash
python3 -I server/serve.py --port 8976 --dir .
```

WebTransport relay (HTTP/3 via aioquic; it mints a fresh 10-day ECDSA certificate on each start and serves its SHA-256 at `http://127.0.0.1:4433/hash` for `serverCertificateHashes`):

```bash
python3 -m venv .venv && .venv/bin/pip install aioquic
.venv/bin/python -I server/wt_server.py --port 4433
```

Open two tabs of `comms.html` to watch the relay pass datagrams between sessions.
