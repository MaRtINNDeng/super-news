"use strict";

const fs = require("node:fs");
const assert = require("node:assert/strict");
const { createCipheriv, createDecipheriv, randomBytes } = require("node:crypto");

const [incomingFile, archiveFile] = process.argv.slice(2);
const key = Buffer.from(process.env.SUPER_NEWS_ARCHIVE_KEY ?? "", "base64");
assert.equal(key.length, 32, "The archive needs a 32-byte key.");

function readArchive() {
  if (!fs.existsSync(archiveFile)) return [];
  const { nonce, ciphertext } = JSON.parse(fs.readFileSync(archiveFile, "utf8"));
  const bytes = Buffer.from(ciphertext, "base64");
  const decipher = createDecipheriv("aes-256-gcm", key, Buffer.from(nonce, "base64"));
  decipher.setAuthTag(bytes.subarray(-16));
  return JSON.parse(Buffer.concat([decipher.update(bytes.subarray(0, -16)), decipher.final()]));
}

const previous = readArchive();
const incoming = JSON.parse(fs.readFileSync(incomingFile, "utf8"));
assert(Array.isArray(previous) && Array.isArray(incoming));
const now = Date.now();
const oldest = now - 22 * 86400000;
const records = new Map();
for (const item of [...previous, ...incoming]) {
  const stamp = Date.parse(item.publishedAt);
  if (!(oldest <= stamp && stamp <= now) || !item.category || !item.url) continue;
  const id = item.category + ":" + item.url;
  const existing = records.get(id);
  if (!existing || item.publishedAt < existing.publishedAt) records.set(id, item);
}
const result = [...records.values()].sort((left, right) =>
  left.publishedAt.localeCompare(right.publishedAt) || left.url.localeCompare(right.url));
if (fs.existsSync(archiveFile) && JSON.stringify(result) === JSON.stringify(previous)) {
  console.log("The archive is current.");
  process.exit(0);
}

const nonce = randomBytes(12);
const cipher = createCipheriv("aes-256-gcm", key, nonce);
const ciphertext = Buffer.concat([cipher.update(JSON.stringify(result), "utf8"), cipher.final(), cipher.getAuthTag()]);
fs.writeFileSync(archiveFile + ".tmp", JSON.stringify({
  nonce: nonce.toString("base64"),
  ciphertext: ciphertext.toString("base64"),
}), "utf8");
fs.renameSync(archiveFile + ".tmp", archiveFile);
console.log("Sealed " + result.length + " dated archive records.");
