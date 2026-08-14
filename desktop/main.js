const { app, BrowserWindow, dialog } = require('electron');
const path = require('path');
const { spawn, execFile } = require('child_process');
const http = require('http');

const JARVIS_URL = process.env.JARVIS_URL || 'http://127.0.0.1:8787';
const JARVIS_PORT = Number(process.env.JARVIS_PORT || 8787);
const START_TIMEOUT_MS = Number(process.env.JARVIS_START_TIMEOUT_MS || 45000);

let jarvisProcess = null;
let mainWindow = null;

function wait(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

function canConnect(url) {
  return new Promise((resolve) => {
    const req = http.get(url, (res) => {
      res.resume();
      resolve(res.statusCode >= 200 && res.statusCode < 500);
    });

    req.setTimeout(1500, () => {
      req.destroy();
      resolve(false);
    });

    req.on('error', () => resolve(false));
  });
}

async function waitForServer(url, timeoutMs) {
  const started = Date.now();
  while (Date.now() - started < timeoutMs) {
    if (await canConnect(url)) {
      return true;
    }
    await wait(500);
  }
  return false;
}

function stopExistingServerListener(port) {
  if (process.platform === 'win32') {
    const command = [
      '-NoProfile',
      '-Command',
      `Get-NetTCPConnection -LocalPort ${port} -State Listen -ErrorAction SilentlyContinue | ` +
        'Select-Object -ExpandProperty OwningProcess -Unique | ' +
        'ForEach-Object { Stop-Process -Id $_ -Force -ErrorAction SilentlyContinue }',
    ];

    return new Promise((resolve) => {
      execFile('powershell.exe', command, { windowsHide: true }, () => {
        setTimeout(() => resolve(true), 1500);
      });
    });
  }

  // Linux / macOS: kill process listening on the port via fuser or lsof
  return new Promise((resolve) => {
    execFile('fuser', ['-k', `${port}/tcp`], (err) => {
      if (!err) {
        setTimeout(() => resolve(true), 1500);
        return;
      }
      // fuser not available — try lsof
      execFile('lsof', ['-ti', `:${port}`], (err2, stdout) => {
        if (!err2 && stdout && stdout.trim()) {
          const pids = stdout.trim().split('\n');
          pids.forEach((pid) => {
            try { process.kill(Number(pid), 'SIGTERM'); } catch (_) { /* ignore */ }
          });
          setTimeout(() => resolve(true), 1500);
        } else {
          resolve(false);
        }
      });
    });
  });
}

function getPythonLaunchCommand() {
  const custom = process.env.JARVIS_PYTHON;
  if (custom && custom.trim()) {
    return { command: custom.trim(), args: [] };
  }

  if (process.platform === 'win32') {
    return { command: 'py', args: ['-3'] };
  }
  return { command: 'python3', args: [] };
}

function startJarvisBackend() {
  const rootDir = path.resolve(__dirname, '..');
  const scriptPath = path.join(rootDir, 'anora.py');
  const launch = getPythonLaunchCommand();

  const args = [...launch.args, scriptPath];
  jarvisProcess = spawn(launch.command, args, {
    cwd: rootDir,
    env: {
      ...process.env,
      JARVIS_DESKTOP_MODE: '1',
      // GUI mode: the desktop app IS the interface + voice, so tell Anora not to
      // start the host wake-word mic listener or speak its own prompts. Prevents
      // the host from fighting the app's audio (mic feedback / double voice).
      ANORA_GUI_MODE: '1',
      // Local desktop app: serve HTTP on localhost (secure context for mic/
      // location) to avoid the self-signed-cert warning.
      ANORA_SERVER_HTTPS: '0',
      PYTHONUNBUFFERED: '1',
      JARVIS_SERVER_PORT: String(JARVIS_PORT),
    },
    windowsHide: true,
    stdio: 'pipe',
    shell: false,
  });

  jarvisProcess.stdout.on('data', (chunk) => {
    process.stdout.write(`[jarvis] ${String(chunk)}`);
  });

  jarvisProcess.stderr.on('data', (chunk) => {
    process.stderr.write(`[jarvis:error] ${String(chunk)}`);
  });

  jarvisProcess.on('exit', (code, signal) => {
    const reason = signal ? `signal ${signal}` : `code ${code}`;
    process.stdout.write(`[jarvis] Backend exited with ${reason}\n`);
  });
}

async function createMainWindow() {
  mainWindow = new BrowserWindow({
    width: 1360,
    height: 900,
    minWidth: 980,
    minHeight: 700,
    autoHideMenuBar: true,
    title: 'Anora',
    webPreferences: {
      preload: path.join(__dirname, 'preload.js'),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
    },
  });

  await mainWindow.loadURL(JARVIS_URL);
}

async function bootstrap() {
  const alreadyRunning = await canConnect(JARVIS_URL);
  if (alreadyRunning) {
    await stopExistingServerListener(JARVIS_PORT);
  }

  startJarvisBackend();

  const ready = await waitForServer(JARVIS_URL, START_TIMEOUT_MS);
  if (!ready) {
    dialog.showErrorBox(
      'Anora Startup Error',
      'Anora backend did not become ready in time.\n\n' +
        `Expected URL: ${JARVIS_URL}\n` +
        'Check Python, dependencies, and anora.py startup logs.'
    );
    app.quit();
    return;
  }

  await createMainWindow();
}

app.whenReady().then(bootstrap);

app.on('window-all-closed', () => {
  if (process.platform !== 'darwin') {
    app.quit();
  }
});

app.on('before-quit', () => {
  if (jarvisProcess && !jarvisProcess.killed) {
    jarvisProcess.kill();
  }
});

app.on('activate', async () => {
  if (BrowserWindow.getAllWindows().length === 0) {
    await createMainWindow();
  }
});
