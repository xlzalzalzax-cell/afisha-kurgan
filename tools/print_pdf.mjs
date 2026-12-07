/* Печать HTML в PDF через DevTools Protocol.
   node tools/print_pdf.mjs <input.html> <output.pdf> */
import { writeFileSync } from 'node:fs';
import { pathToFileURL } from 'node:url';
import { resolve } from 'node:path';
import { launch, sleep } from 'file:///D:/Projects/afisha-kurgan/tools/lib/cdp.mjs';

const [, , input, output] = process.argv;
if (!input || !output) {
  console.error('использование: node tools/print_pdf.mjs <input.html> <output.pdf>');
  process.exit(2);
}

const app = await launch({ port: 9354, width: 794, height: 1123 });
const { cdp } = app;
try {
  await cdp.send('Page.navigate', { url: pathToFileURL(resolve(input)).href });
  await sleep(1200);
  const { data } = await cdp.send('Page.printToPDF', {
    printBackground: true,
    format: 'A4',
    marginTop: 0.6,
    marginBottom: 0.6,
    marginLeft: 0.6,
    marginRight: 0.6,
  });
  writeFileSync(output, Buffer.from(data, 'base64'));
  console.log('PDF готов:', output);
} finally {
  app.close();
}
