// 建置之後把 static/assets 裡的 js、css 預先壓成 .br 與 .gz。
// 後端依瀏覽器的 Accept-Encoding 直接送壓好的檔(shells/api/static_files.py),
// 請求進來時不用再壓 —— 在 Lambda 上每個請求都重壓一次,等於把下載時間換成計費的 CPU 時間。
// 用 Node 內建的 zlib,不加套件。
import { readdirSync, readFileSync, statSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { brotliCompressSync, constants, gzipSync } from "node:zlib";

const DIR = fileURLToPath(new URL("../api/static/assets/", import.meta.url));
const TYPES = [".js", ".css", ".svg", ".json"];
const MIN_BYTES = 1024;   // 太小的檔壓了也省不了多少

const kb = (n) => `${(n / 1024).toFixed(0)} KB`;

for (const name of readdirSync(DIR)) {
  const path = join(DIR, name);
  if (!TYPES.some((t) => name.endsWith(t)) || statSync(path).size < MIN_BYTES) continue;
  const raw = readFileSync(path);
  const br = brotliCompressSync(raw, {
    params: { [constants.BROTLI_PARAM_QUALITY]: 11, [constants.BROTLI_PARAM_SIZE_HINT]: raw.length },
  });
  const gz = gzipSync(raw, { level: 9 });
  writeFileSync(`${path}.br`, br);
  writeFileSync(`${path}.gz`, gz);
  console.log(`${name}: ${kb(raw.length)} → br ${kb(br.length)}、gz ${kb(gz.length)}`);
}
