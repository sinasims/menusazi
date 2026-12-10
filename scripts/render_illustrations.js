/* Render the transparent SVG product illustrations to PNG for demo media. */
const sharp = require('sharp');
const path = require('path');
const fs = require('fs');

const root = path.resolve(__dirname, '..');
const src = path.join(root, 'static', 'src', 'illustrations');
const out = path.join(root, 'media', 'catalog', 'products');
fs.mkdirSync(out, { recursive: true });

const names = ['espresso', 'cappuccino', 'latte', 'cheesecake', 'brownie'];

Promise.all(names.map(async (name) => {
  const target = path.join(out, `${name}.png`);
  await sharp(path.join(src, `${name}.svg`)).resize(720, 720).png({ compressionLevel: 9, palette: false }).toFile(target);
  return `${name}.png -> ${fs.statSync(target).size} bytes`;
})).then((lines) => console.log(lines.join('\n'))).catch((e) => { console.error(e); process.exit(1); });
