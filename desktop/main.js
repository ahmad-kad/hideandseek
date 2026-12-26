const { app, BrowserWindow, Menu, clipboard, dialog, shell } = require("electron");
const { spawn, spawnSync } = require("child_process");
const fs = require("fs");
const http = require("http");
const path = require("path");

const ROOT = path.resolve(__dirname, "..");
const PORT = Number(process.env.PORT || 8000);
const LOCAL = `http://127.0.0.1:${PORT}`;

function pythonBin() {
  const local = path.join(ROOT, ".venv", "bin", "python");
  if (fs.existsSync(local)) return local;
  const conda = "/Users/ahmadkaddoura/anaconda3/bin/python3";
  if (fs.existsSync(conda)) return conda;
  return "python3";
}

function health() {
  return new Promise((resolve) => {
    const req = http.get(`${LOCAL}/api/health`, (res) => {
      res.resume();
      resolve(res.statusCode === 200);
    });
    req.on("error", () => resolve(false));
    req.setTimeout(1500, () => {
      req.destroy();
      resolve(false);
    });
  });
}

function tailscaleIp() {
  const exe = fs.existsSync("/usr/local/bin/tailscale") ? "/usr/local/bin/tailscale" : "tailscale";
  const run = spawnSync(exe, ["ip", "-4"], { encoding: "utf8", timeout: 5000 });
  if (run.status !== 0) return null;
  const ip = (run.stdout || "").trim().split("\n")[0];
  return ip || null;
}

async function ensureServer() {
  if (await health()) return;
  const log = fs.openSync("/tmp/hideseek-host.log", "a");
  const child = spawn(pythonBin(), ["-m", "hideseek"], {
    cwd: ROOT,
    detached: true,
    stdio: ["ignore", log, log],
  });
  child.unref();
  for (let i = 0; i < 40; i++) {
    if (await health()) return;
    await new Promise((r) => setTimeout(r, 250));
  }
  throw new Error("The game server did not start. See /tmp/hideseek-host.log");
}

function phoneUrl() {
  const ip = tailscaleIp();
  return ip ? `http://${ip}:${PORT}` : null;
}

async function createWindow() {
  await ensureServer();
  const win = new BrowserWindow({
    width: 1280,
    height: 860,
    title: "Hide X Hunt",
    webPreferences: { contextIsolation: true, nodeIntegration: false, sandbox: true },
  });
  await win.loadURL(LOCAL);

  const phone = phoneUrl();
  const menu = Menu.buildFromTemplate([
    { role: "appMenu" },
    {
      label: "Phone",
      submenu: [
        {
          label: phone ? `Copy phone address (${phone})` : "Tailscale address unavailable",
          enabled: Boolean(phone),
          click: () => phone && clipboard.writeText(phone),
        },
        {
          label: "How to open it on the phone",
          click: () => {
            dialog.showMessageBox(win, {
              type: "info",
              message: "Play from the phone",
              detail: phone
                ? `1. Install Tailscale on the phone and sign in to the same tailnet.\n2. Open ${phone}\n\nThis tailnet has HTTPS Serve turned off, so the address is plain HTTP. You can play and drop pins. Live GPS needs HTTPS, which the tailnet admin has to enable.`
                : "Tailscale is not running on this computer, so the phone cannot reach the game yet.",
            });
          },
        },
        { type: "separator" },
        { label: "Open in browser", click: () => shell.openExternal(LOCAL) },
      ],
    },
    { role: "editMenu" },
    { role: "viewMenu" },
    { role: "windowMenu" },
  ]);
  Menu.setApplicationMenu(menu);
}

app.whenReady().then(createWindow).catch((err) => {
  dialog.showErrorBox("Hide X Hunt", String(err.message || err));
  app.quit();
});

app.on("window-all-closed", () => app.quit());
