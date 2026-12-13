#!/usr/bin/env node
/**
 * Contrôle préalable avant build / serve.
 *
 * Vérifie que la version de Node est compatible et que les dépendances
 * critiques sont bien installées. Sans ce contrôle, l'erreur
 *   [ERROR] Could not resolve "firebase/app"
 * ne dit rien sur la cause réelle (node_modules obsolète ou absent).
 */

const path = require('path');

const MIN_NODE_MAJOR = 20;
const MIN_NODE_MINOR = 19;

const REQUIRED_MODULES = [
  '@angular/core',
  '@angular/common',
  '@angular/forms',
  '@angular/router',
  '@angular/material',
  'firebase/app',
  'firebase/auth',
  'rxjs',
];

function fail(message, hint) {
  console.error('\n\x1b[31m✗ ' + message + '\x1b[0m');
  if (hint) {
    console.error('\n' + hint + '\n');
  }
  process.exit(1);
}

// --- Node ---------------------------------------------------------------
const [major, minor] = process.versions.node.split('.').map(Number);
if (major < MIN_NODE_MAJOR || (major === MIN_NODE_MAJOR && minor < MIN_NODE_MINOR)) {
  fail(
    `Node ${process.versions.node} est trop ancien (Node >= ${MIN_NODE_MAJOR}.${MIN_NODE_MINOR} requis par Angular 21 et Firebase 12).`,
    'Mettre à jour Node : https://nodejs.org  (ou nvm install 22 && nvm use 22)',
  );
}

// --- Dépendances --------------------------------------------------------
const missing = [];
for (const moduleName of REQUIRED_MODULES) {
  try {
    require.resolve(moduleName, { paths: [path.join(__dirname, '..')] });
  } catch {
    missing.push(moduleName);
  }
}

if (missing.length > 0) {
  fail(
    `Dépendances manquantes : ${missing.join(', ')}`,
    [
      'Le dossier node_modules est absent, incomplet ou obsolète.',
      '',
      'Pour tout réinstaller proprement :',
      '    rm -rf node_modules package-lock.json && npm install',
      'ou, plus rapide (reprise du lockfile) :',
      '    npm ci',
      '',
      'Un cache Angular obsolète peut aussi poser problème :',
      '    ./clean-install.sh',
    ].join('\n'),
  );
}

console.log(
  `\x1b[32m✓\x1b[0m Node ${process.versions.node} · dépendances OK (${REQUIRED_MODULES.length} modules critiques)`,
);
