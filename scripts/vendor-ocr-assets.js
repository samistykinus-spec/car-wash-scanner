const fs = require("node:fs");
const path = require("node:path");

const root = path.resolve(__dirname, "..");
const destination = path.join(root, "assets", "ocr");

const assets = [
  ["node_modules/tesseract.js/dist/tesseract.min.js", "tesseract.min.js"],
  ["node_modules/tesseract.js/LICENSE.md", "LICENSE-tesseract.js.md"],
  ["node_modules/tesseract.js/dist/tesseract.min.js.LICENSE.txt", "LICENSE-tesseract.js.txt"],
  ["node_modules/tesseract.js/dist/worker.min.js", "worker.min.js"],
  ["node_modules/tesseract.js/dist/worker.min.js.LICENSE.txt", "LICENSE-worker.txt"],
  ["node_modules/tesseract.js-core/tesseract-core.wasm.js", "tesseract-core.wasm.js"],
  ["node_modules/tesseract.js-core/tesseract-core-simd.wasm.js", "tesseract-core-simd.wasm.js"],
  ["node_modules/tesseract.js-core/LICENSE", "LICENSE-tesseract.js-core"],
  ["node_modules/@tesseract.js-data/eng/4.0.0_best_int/eng.traineddata.gz", "eng.traineddata.gz"],
  ["node_modules/@tesseract.js-data/eng/README.md", "ATTRIBUTION-eng-data.md"],
];

fs.mkdirSync(destination, { recursive: true });
for (const [source, target] of assets) {
  fs.copyFileSync(path.join(root, source), path.join(destination, target));
}

console.log(`Copied ${assets.length} OCR assets to ${path.relative(root, destination)}.`);
