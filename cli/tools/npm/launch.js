'use strict';

const { spawn } = require('node:child_process');
const { createHash } = require('node:crypto');
const fs = require('node:fs');
const path = require('node:path');

// Pinned when assembling the package. Never execute a helper from PATH.
const images = /* NATIVE_IMAGES */ {};
const windows = process.platform === 'win32';

function target() {
  const name = process.platform + '-' + process.arch;
  if (name === 'win32-x64') return 'windows-x86_64';
  if (process.platform === 'darwin' && Number(require('node:os').release().split('.')[0]) >= 24) {
    if (name === 'darwin-arm64') return 'macos-arm64';
    if (name === 'darwin-x64') return 'macos-x86_64';
  }
  if (name === 'linux-x64') {
    const libc = process.report.getReport().header.glibcVersionRuntime || '';
    const [major, minor] = libc.split('.').map(Number);
    if (major > 2 || (major === 2 && minor >= 39)) return 'linux-x86_64';
  }
  return null;
}

function checked(platform, command) {
  const key = 'native/' + platform + '/' + command + (windows ? '.exe' : '');
  const [size, sha] = images[key];
  const file = path.join(__dirname, key);
  const meta = fs.lstatSync(file);
  if (!meta.isFile() || meta.size !== size ||
      createHash('sha256').update(fs.readFileSync(file)).digest('hex') !== sha) {
    throw new Error('bad native image');
  }
  if (!windows) fs.accessSync(file, fs.constants.X_OK);
  return file;
}

function fail(message) {
  process.stderr.write('trading-openapi-cli: ' + message + '\n');
  process.exitCode = 1;
}

module.exports = function launch(command) {
  const platform = target();
  if (!platform) return fail('unsupported platform');
  try {
    const exe = checked(platform, command);
    if (command === 'trading-openapi-order-check') {
      checked(platform, 'trading-openapi-symbol');
      checked(platform, 'trading-openapi-secure');
    }
    const args = process.argv.slice(2);
    // Replace the launcher on POSIX so the engine keeps its PID and signals.
    if (!windows && typeof process.execve === 'function') {
      process.execve(exe, [exe, ...args], process.env);
      return;
    }
    const child = spawn(exe, args, { stdio: 'inherit', shell: false });
    child.once('error', () => fail('cannot launch native executable'));
    // Windows delivers console Ctrl+C to both processes. Let Rust shut down.
    const forward = signal => {
      if (!windows || signal !== 'SIGINT') child.kill(signal);
    };
    const signals = ['SIGINT', 'SIGTERM', 'SIGHUP'];
    for (const signal of signals) process.on(signal, forward);
    child.once('exit', (code, signal) => {
      for (const name of signals) process.off(name, forward);
      if (signal) process.kill(process.pid, signal);
      else process.exitCode = code;
    });
  } catch {
    fail('native executable missing, modified or not executable');
  }
};
