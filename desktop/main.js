// A window around the game. tools/host_game.py starts the server and finds the phone address.
const { app, BrowserWindow, Menu, clipboard, dialog, shell } = require("electron");
const { execFile } = require("child_process");
const fs = require("fs");
const path = require("path");

const ROOT = path.resolve(__dirname, "..");
const VENV_PYTHON = path.join(ROOT, ".venv", process.platform === "win32" ? "Scripts/python.exe" : "bin/python");
const PYTHON = process.env.PYTHON || (fs.existsSync(VENV_PYTHON) ? VENV_PYTHON : "python3");

const PHONE_HELP = (phone) => phone
  ? `1. Install Tailscale on the phone and sign in to the same network.\n2. Open ${phone}\n\nThis address is plain HTTP: map pins work, but live GPS needs HTTPS (see the README).`
  : "Tailscale is not running on this computer, so the phone cannot reach the game yet.";

function hostGame() {
  return new Promise((resolve, reject) => {
    execFile(PYTHON, ["-m", "tools.host_game", "--json"], { cwd: ROOT }, (err, stdout, stderr) =>
      err ? reject(new Error(stderr.trim() || err.message)) : resolve(JSON.parse(stdout)));
  });
}

async function createWindow() {
  const { local, phone } = await hostGame();
  const win = new BrowserWindow({
    width: 1280,
    height: 860,
    title: "Hide X Hunt",
    webPreferences: { contextIsolation: true, nodeIntegration: false, sandbox: true },
  });
  Menu.setApplicationMenu(Menu.buildFromTemplate([
    { role: "appMenu" },
    {
      label: "Phone",
      submenu: [
        { label: phone ? `Copy phone address (${phone})` : "Tailscale address unavailable", enabled: Boolean(phone), click: () => clipboard.writeText(phone) },
        { label: "How to open it on the phone", click: () => dialog.showMessageBox(win, { type: "info", message: "Play from the phone", detail: PHONE_HELP(phone) }) },
        { type: "separator" },
        { label: "Open in browser", click: () => shell.openExternal(local) },
      ],
    },
    { role: "editMenu" },
    { role: "viewMenu" },
    { role: "windowMenu" },
  ]));
  await win.loadURL(local);
}

app.whenReady().then(createWindow).catch((err) => {
  dialog.showErrorBox("Hide X Hunt", String(err.message || err));
  app.quit();
});

app.on("window-all-closed", () => app.quit());
