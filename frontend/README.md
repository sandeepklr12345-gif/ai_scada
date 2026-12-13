# AI-SCADA dashboard

The React dashboard reads simulated plant state and historical replay data from separate services. Follow the [project setup](../README.md#quick-start) to start the simulator and create an operator account.

## Development

Run these commands inside `frontend/` with Node.js 24.

```powershell
npm ci
npm run dev
```

Open [Home](http://127.0.0.1:5173/#/home). The simulator defaults to `http://127.0.0.1:8001` and the optional Research API to `http://127.0.0.1:8000`. To change them, set `VITE_SIM_BASE_URL` or `VITE_API_BASE_URL` before starting Vite. These values are visible to the browser. Keep credentials out of them.

## Where to make changes

- [Navigation](src/app/route.ts) defines the hash routes, titles and data sources. The [shell](src/app/Shell.tsx) loads secondary pages on demand and gates Research behind the passcode.
- [Home](src/home/HomeView.tsx) shows the current unit state, recent power history, alarms and machine service estimates.
- [Simulation](src/sim/) uses the shared [simulator client](src/sim/client.ts) for readings and authenticated commands. [Research](src/views/) uses the [replay client](src/api/client.ts).
- [3D equipment](src/components/plant/) loads when a scene is opened. Grid tables remain available without WebGL.
- [Design guidance](DESIGN.md) covers components and themes. After changing `design/tokens.json`, run `npm run tokens` to regenerate CSS.

## Checks

```powershell
node --test tests/dashboard.test.mjs
npm run lint
npm run tokens:check
npm run tokens:contrast
npm run build
```

For a manual check, open Home and use the arrow keys on the power chart. On Controls, check that AUTO keeps the output reading visible and MANUAL reveals the output editor. Confirm that Research asks for its passcode and that returning to the simulator locks Research again.
